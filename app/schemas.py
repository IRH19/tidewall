"""Puts every version of the event schemas in Redpanda's registry, which refuses a breaking one."""

import json
import os
from pathlib import Path

import httpx

FOLDER = Path(__file__).parent / "event_schemas"


def versions(topic: str) -> list[dict]:
    files = sorted((FOLDER / topic).glob("*.json"), key=lambda path: int(path.stem))
    return [json.loads(path.read_text(encoding="utf-8")) for path in files]


def register(topic: str, schemas: list[dict]) -> None:
    """Registering the same schema again changes nothing."""
    subject = f"{topic}-value"
    with httpx.Client(base_url=os.environ["SCHEMA_REGISTRY_URL"], timeout=10) as client:
        # A new version must be able to read every event that is already stored.
        client.put(
            f"/config/{subject}", json={"compatibility": "BACKWARD_TRANSITIVE"}
        ).raise_for_status()
        for schema in schemas:
            client.post(
                f"/subjects/{subject}/versions",
                json={"schemaType": "JSON", "schema": json.dumps(schema)},
            ).raise_for_status()
