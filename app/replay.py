"""Sends dead events back to their topic, after the cause was fixed.

Only the worker that gave up on an event handles it again. Otherwise one bad event, refused by two
workers, would double with every replay.
"""

import json
import logging

from confluent_kafka import OFFSET_INVALID, KafkaException, TopicPartition

from app import consumer
from app.consumer import DEAD
from app.models import PAYMENTS_SCORED


def replay() -> int:
    """Stops at the end of the topic as it is now, so an event that dies again is not repeated."""
    source, producer = consumer.make_consumer("replay"), consumer.make_producer()
    try:
        partitions = [
            TopicPartition(DEAD, p) for p in source.list_topics(DEAD, 10).topics[DEAD].partitions
        ]
        count = 0
        for partition in source.committed(partitions, 10):
            low, high = source.get_watermark_offsets(partition, 10)
            start = low if partition.offset == OFFSET_INVALID else max(low, partition.offset)
            source.assign([TopicPartition(DEAD, partition.partition, start)])
            while start < high:
                message = source.poll(10)
                if message is None or message.error():
                    raise KafkaException(message.error() if message else "no answer from Redpanda")
                headers = dict(message.headers() or [])
                headers["only-group"] = headers.pop("dead-group")
                del headers["dead-reason"]
                consumer.deliver(producer, PAYMENTS_SCORED, message, headers)
                source.commit(message, asynchronous=False)
                start = message.offset() + 1
                count += 1
        return count
    finally:
        source.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps({"replayed": replay()}))
