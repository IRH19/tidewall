"""The memory budget and exposure rules in docs/adr/0004-local-stack.md."""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from setup_env import NAMES

ROOT = Path(__file__).parents[1]
MIB = 2**20
# Agreed limit for a part that a later phase adds: the load tester.
RESERVED_MIB = 256


@pytest.fixture(scope="module")
def services():
    env = {**os.environ, **dict.fromkeys(NAMES, "x"), "COMPOSE_ENV_FILES": "config/product.env"}
    command = ["docker", "compose", "--profile", "*", "config", "--format", "json"]
    result = subprocess.run(command, cwd=ROOT, env=env, check=True, capture_output=True)
    return json.loads(result.stdout)["services"]


def test_full_stack_fits_the_budget(services):
    limits = {name: int(s.get("mem_limit", 0)) for name, s in services.items()}
    assert all(limits.values()), limits
    assert sum(limits.values()) / MIB + RESERVED_MIB <= 8 * 1024


def test_nothing_is_reachable_from_the_network(services):
    ports = [p for s in services.values() for p in s.get("ports", [])]
    assert ports
    assert {p.get("host_ip") for p in ports} == {"127.0.0.1"}


def test_images_are_pinned_by_version_and_digest(services):
    ours = {name for name, service in services.items() if service["image"].startswith("tidewall-")}
    assert ours == {"migrate", "api", "relay", "alert-worker", "history-worker", "simulator", "web"}
    images = {name: s["image"] for name, s in services.items() if name not in ours}
    for path in ("Dockerfile", "web/Dockerfile"):
        lines = re.findall(r"^FROM (\S+)", (ROOT / path).read_text(encoding="utf-8"), re.MULTILINE)
        images |= {f"{path} {n}": line for n, line in enumerate(lines)}
    for name, image in images.items():
        assert re.search(r":v?\d+\.\d+[^@]*@sha256:[0-9a-f]{64}$", image), name


def test_profiles(services):
    members = {
        profile: {n for n, s in services.items() if profile in s["profiles"]}
        for profile in ("core", "full", "obs", "tools")
    }
    apps = {"migrate", "api", "relay", "alert-worker", "history-worker", "web"}
    assert members["core"] == {"postgres", "valkey", "redpanda", "keycloak"} | apps
    assert members["full"] == members["core"] | members["obs"] | {"neo4j"}
    assert set(services) == members["full"] | members["tools"]


def test_scoring_does_not_depend_on_the_graph_or_the_queue(services):
    """Neo4j or Redpanda may be down, and payments are still decided."""
    api = services["api"]
    assert set(api["depends_on"]) == {"migrate"}
    assert not [name for name in api["environment"] if "NEO4J" in name]
