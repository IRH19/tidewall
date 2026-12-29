"""Real PostgreSQL and Redpanda for the integration tests, at the versions in compose.yaml."""

import os
import re
import time
from pathlib import Path
from types import SimpleNamespace

import jwt
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import rsa
from testcontainers.community.kafka import RedpandaContainer
from testcontainers.community.postgres import PostgresContainer

ROOT = Path(__file__).parents[1]
ISSUER = "http://issuer.test/realms/app"


def image(name: str) -> str:
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    return re.search(rf"image: ({re.escape(name)}:\S+)", compose).group(1)


def alembic(*args: str) -> None:
    getattr(command, args[0])(Config(ROOT / "alembic.ini"), *args[1:])


@pytest.fixture(scope="session")
def postgres():
    with PostgresContainer(
        image("postgres"), username="app", password="owner", dbname="app"
    ) as box:
        os.environ.update(
            PGHOST=box.get_container_host_ip(),
            PGPORT=str(box.get_exposed_port(5432)),
            PGDATABASE="app",
            PGUSER="app",
            PGPASSWORD="owner",
            SERVICE_DB_PASSWORD="service",
            ACCOUNT_TOKEN_KEY="test-key",
            OIDC_ISSUER=ISSUER,
            OIDC_JWKS_URL="http://127.0.0.1:1/unused",
            OTEL_SDK_DISABLED="true",
        )
        owner = f"host={os.environ['PGHOST']} port={os.environ['PGPORT']} user=app password=owner"
        os.chdir(ROOT)
        yield owner


@pytest.fixture(scope="session")
def service_db(postgres):
    """A migrated database. From here on PG* logs in as the low-privilege service role."""
    alembic("upgrade", "head")
    os.environ.update(PGUSER="service", PGPASSWORD="service")
    return postgres


@pytest.fixture
def db(service_db):
    with psycopg.connect(f"{service_db} dbname=app", autocommit=True) as owner:
        owner.execute("TRUNCATE alerts, outbox, decisions RESTART IDENTITY")
        yield owner


@pytest.fixture(scope="session")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def token(signing_key, monkeypatch):
    """Makes signed tokens, and gives the API the matching public key."""
    from app import auth

    found = SimpleNamespace(key=signing_key.public_key())
    monkeypatch.setattr(
        auth, "keys", lambda: SimpleNamespace(get_signing_key_from_jwt=lambda _: found)
    )

    def make(*roles: str, key=signing_key, algorithm="RS256", **claims) -> str:
        body = {
            "iss": ISSUER,
            "aud": "api",
            "azp": "simulator",
            "exp": int(time.time()) + 60,
            "realm_access": {"roles": roles},
            **claims,
        }
        return jwt.encode(body, key, algorithm)

    return make


@pytest.fixture
def client(db, token):
    from fastapi.testclient import TestClient

    from app import api

    # A closed pool cannot be opened again, so each test gets a new one.
    api.pool = type(api.pool)(open=False, min_size=1, max_size=10, timeout=2)
    with TestClient(api.app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def redpanda():
    with RedpandaContainer(image("redpandadata/redpanda")) as box:
        os.environ["KAFKA_BROKERS"] = box.get_bootstrap_server()
        yield box
