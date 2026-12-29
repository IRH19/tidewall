"""Real PostgreSQL, Valkey and Redpanda for the tests, at the versions in compose.yaml."""

import os
import re
import time
from datetime import UTC, datetime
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
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

ROOT = Path(__file__).parents[1]
ISSUER = "http://issuer.test/realms/app"


def image(name: str) -> str:
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    return re.search(rf"image: ({re.escape(name)}:\S+)", compose).group(1)


def alembic(*args: str) -> None:
    getattr(command, args[0])(Config(ROOT / "alembic.ini"), *args[1:])


@pytest.fixture(scope="session")
def world():
    from app.sim.world import World

    return World(seed=3, people=1_200, days=120)


@pytest.fixture(scope="session")
def tables(world):
    from ml.dataset import build

    return build(world)


@pytest.fixture(scope="session")
def split(world):
    from ml.dataset import splits

    return {name: datetime.fromtimestamp(at, UTC) for name, at in splits(world).items()}


@pytest.fixture(scope="session")
def rows(tables):
    from ml import checks

    return checks.app_payments(tables)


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
        owner.execute("TRUNCATE alerts, outbox, decisions, mule_risks RESTART IDENTITY")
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


@pytest.fixture(scope="session")
def valkey_server():
    box = DockerContainer(image("valkey/valkey")).with_exposed_ports(6379)
    with box.waiting_for(LogMessageWaitStrategy("Ready to accept connections")):
        os.environ["VALKEY_HOST"] = box.get_container_host_ip()
        os.environ["VALKEY_PORT"] = str(box.get_exposed_port(6379))
        yield box


@pytest.fixture
def store(valkey_server):
    """An empty history that is ready for use."""
    from app import history

    connection = history.connect(timeout=5)
    connection.flushall()
    connection.set(history.READY, 1)
    return connection


@pytest.fixture
def client(db, token, store):
    from fastapi.testclient import TestClient

    from app import api

    # A closed pool cannot be opened again, so each test gets a new one.
    api.pool = type(api.pool)(open=False, min_size=1, max_size=10, timeout=2)
    api.reader = api.Reader()
    # The real time limit of 50 ms would only make a busy test machine fail.
    api.reader.client = store
    api.scorer = api.Scorer(timeout=5)
    with TestClient(api.app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def redpanda():
    with RedpandaContainer(image("redpandadata/redpanda")) as box:
        os.environ["KAFKA_BROKERS"] = box.get_bootstrap_server()
        os.environ["SCHEMA_REGISTRY_URL"] = box.get_schema_registry_address()
        yield box
