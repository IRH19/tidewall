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
# Agreed limits for parts that later phases add: scoring API, workers, web, simulator, load tester.
RESERVED_MIB = 512 + 768 + 512 + 256 + 256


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
    for name, service in services.items():
        assert re.search(r":v?\d+\.\d+[^@]*@sha256:[0-9a-f]{64}$", service["image"]), name


def test_profiles(services):
    members = {
        profile: {n for n, s in services.items() if profile in s["profiles"]}
        for profile in ("core", "full", "obs")
    }
    assert members["core"] == {"postgres", "valkey", "redpanda", "keycloak"}
    assert members["full"] == set(services) == members["core"] | members["obs"] | {"neo4j"}
