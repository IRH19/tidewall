"""Print measured memory per container. Fails if one is unhealthy, unlimited or over budget."""

import json
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime

BUDGET_MIB = 8 * 1024
UNITS = {"B": 1 / 1024**2, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}
# These images have no shell for a container health check, so ask them from the host.
READY_URLS = {
    "otel-collector": "http://127.0.0.1:13133",
    "prometheus": "http://127.0.0.1:9090/-/ready",
    "tempo": "http://127.0.0.1:3200/ready",
    "loki": "http://127.0.0.1:3100/ready",
    "grafana": "http://127.0.0.1:3001/api/health",
}


def docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    ).stdout


def to_mib(size: str) -> float:
    unit = size.lstrip("0123456789.")
    return float(size.removesuffix(unit)) * UNITS[unit]


def is_ready(url: str, seconds: int = 60) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3):  # noqa: S310
                return True
        except OSError:
            time.sleep(2)
    return False


def main() -> int:
    ids = docker("compose", "--profile", "*", "ps", "--all", "--quiet").split()
    if not ids:
        print("The stack is not running. Start it with: just up")
        return 1
    stats = [json.loads(s) for s in docker("stats", "--no-stream", "--format", "json").splitlines()]
    used = {s["ID"]: to_mib(s["MemUsage"].split(" / ")[0]) for s in stats}
    commit = subprocess.run(
        ["git", "describe", "--always", "--dirty"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    host = json.loads(docker("info", "--format", "json"))
    print(f"Measured {datetime.now(UTC):%Y-%m-%d %H:%M} UTC at commit {commit or 'none'}")
    print(
        f"Docker {host['ServerVersion']}, {host['NCPU']} CPUs, {host['MemTotal'] / 2**30:.1f} GiB\n"
    )

    problems, total_used, total_limit = [], 0.0, 0.0
    print(f"{'service':<16}{'used MiB':>10}{'limit MiB':>11}  state")
    for box in sorted(json.loads(docker("inspect", *ids)), key=lambda b: b["Name"]):
        name = box["Config"]["Labels"]["com.docker.compose.service"]
        state = box["State"].get("Health", box["State"])["Status"]
        if name in READY_URLS and state == "running":
            state = "healthy" if is_ready(READY_URLS[name]) else "not ready"
        limit = box["HostConfig"]["Memory"] / 2**20
        mib = used.get(box["Id"][:12], 0.0)
        total_used, total_limit = total_used + mib, total_limit + limit
        if state == "exited" and box["State"]["ExitCode"] == 0:
            state = "finished"
        if state not in ("healthy", "finished"):
            problems.append(f"{name} is {state}")
        if box["State"]["OOMKilled"]:
            problems.append(f"{name} was killed for running out of memory")
        if not limit:
            problems.append(f"{name} has no memory limit")
        print(f"{name:<16}{mib:>10.0f}{limit:>11.0f}  {state}")
    print(f"{'total':<16}{total_used:>10.0f}{total_limit:>11.0f}")
    if total_limit > BUDGET_MIB:
        problems.append(f"limits add up to {total_limit:.0f} MiB, over the {BUDGET_MIB} MiB budget")
    print("\n" + ("\n".join(f"FAIL: {p}" for p in problems) or f"OK: within {BUDGET_MIB} MiB"))
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main())
