"""Shared Kafka setup for the relay and the workers."""

import os
import signal
import sys
import time
from pathlib import Path

from confluent_kafka import KafkaError, KafkaException
from confluent_kafka.admin import AdminClient, NewTopic

HEARTBEAT = Path("/tmp/alive")  # noqa: S108


def config(**extra) -> dict:
    return {"bootstrap.servers": os.environ["KAFKA_BROKERS"], **extra}


def ensure_topic(name: str) -> None:
    topic = NewTopic(name, num_partitions=3, replication_factor=1)
    admin = AdminClient(config())  # named, because the request is cancelled if it is collected
    try:
        admin.create_topics([topic])[name].result(timeout=30)
    except KafkaException as error:
        if error.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
            raise


def exit_on_stop() -> None:
    """Turn a stop request into a normal exit, so consumers leave their group at once."""
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))


def beat() -> None:
    """The container health check fails when this file gets old."""
    HEARTBEAT.write_text(str(time.time()))
