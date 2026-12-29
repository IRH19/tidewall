"""The loop every worker shares: at least once, with a place for events that cannot be processed."""

import logging
import time
from collections.abc import Callable

import psycopg
import valkey
from confluent_kafka import Consumer, KafkaException, Message, Producer
from opentelemetry.trace import SpanKind
from pydantic import ValidationError

from app import kafka, telemetry
from app.models import PAYMENTS_SCORED, PaymentScored

log = logging.getLogger("app.consumer")
DEAD = f"{PAYMENTS_SCORED}.dead"
RETRY_SECONDS = 1
# Trying these again cannot help: the event itself is wrong.
HOPELESS = (ValidationError, LookupError, psycopg.DataError, psycopg.IntegrityError)
Handler = Callable[[PaymentScored], None]


def make_consumer(group: str) -> Consumer:
    return Consumer(
        kafka.config(
            **{
                "group.id": group,
                "enable.auto.commit": False,
                "auto.offset.reset": "earliest",
                # How long a killed worker blocks its replacement. The default is 45 seconds.
                "session.timeout.ms": 10_000,
            }
        )
    )


def make_producer() -> Producer:
    # Messages give up before flush does, so a failed batch never lingers in the producer.
    return Producer(kafka.config(**{"enable.idempotence": True, "message.timeout.ms": 8000}))


def deliver(producer: Producer, topic: str, message: Message, headers: dict) -> None:
    """Copies a message to another topic and returns only once it is stored there."""
    errors = []
    producer.produce(
        topic,
        key=message.key(),
        value=message.value(),
        headers=headers,
        on_delivery=lambda error, _: errors.append(error) if error else None,
    )
    if producer.flush(10) or errors:
        raise KafkaException(errors[0] if errors else "delivery timed out")


def process(message: Message, group: str, handle: Handler, producer: Producer) -> None:
    headers = dict(message.headers() or [])
    if headers.get("only-group", group.encode()) != group.encode():
        return  # replayed for another worker
    with telemetry.tracer.start_as_current_span(
        f"process {message.topic()}",
        context=telemetry.context_from(headers.get("traceparent", b"").decode()),
        kind=SpanKind.CONSUMER,
    ):
        try:
            handle(PaymentScored.model_validate_json(message.value() or b""))
        except HOPELESS as error:
            # Only the kind of error. Its text may quote the event.
            why = type(error).__name__
            log.error("%s: event moved to %s: %s", group, DEAD, why)
            deliver(producer, DEAD, message, headers | {"dead-group": group, "dead-reason": why})


def run(group: str, handle: Handler, before: Callable[[], None] = lambda: None) -> None:
    """Runs until stopped. After a lost connection it starts again with `before`."""
    producer = make_producer()
    while True:
        consumer = make_consumer(group)
        try:
            before()
            consumer.subscribe([PAYMENTS_SCORED])
            while True:
                kafka.beat()
                message = consumer.poll(1)
                if message is None:
                    continue
                if message.error():
                    if message.error().fatal():
                        raise KafkaException(message.error())
                    log.warning("consumer: %s", message.error())
                    continue
                process(message, group, handle, producer)
                # Only after the work is stored, so a crash repeats the event instead of losing it.
                consumer.commit(message, asynchronous=False)
        except (psycopg.OperationalError, valkey.ValkeyError, KafkaException) as error:
            log.warning("%s: %s, trying again", group, type(error).__name__)
            time.sleep(RETRY_SECONDS)
        finally:
            consumer.close()
