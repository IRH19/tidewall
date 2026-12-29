"""Create .env with random local passwords, or add the missing ones. Never changes a value."""

import secrets
from pathlib import Path

NAMES = [
    "POSTGRES_PASSWORD",
    "SERVICE_DB_PASSWORD",
    "KEYCLOAK_DB_PASSWORD",
    "KEYCLOAK_ADMIN_PASSWORD",
    "VALKEY_PASSWORD",
    "NEO4J_PASSWORD",
    "GRAFANA_ADMIN_PASSWORD",
    "ACCOUNT_TOKEN_KEY",
    "SESSION_SECRET",
    "WEB_CLIENT_SECRET",
    "SIMULATOR_CLIENT_SECRET",
    "DEMO_PASSWORD",
]


def add_missing(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    present = {line.split("=", 1)[0] for line in text.splitlines()}
    missing = [name for name in NAMES if name not in present]
    if missing:
        separator = "" if not text or text.endswith("\n") else "\n"
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(separator + "".join(f"{n}={secrets.token_urlsafe(24)}\n" for n in missing))
    return missing


if __name__ == "__main__":
    added = add_missing(Path(__file__).parents[1] / ".env")
    print(f"Added to .env: {', '.join(added)}" if added else ".env is complete.")
