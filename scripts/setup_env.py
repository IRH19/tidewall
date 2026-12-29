"""Create .env with random local passwords. Never overwrites an existing file."""

import secrets
from pathlib import Path

NAMES = [
    "POSTGRES_PASSWORD",
    "KEYCLOAK_DB_PASSWORD",
    "KEYCLOAK_ADMIN_PASSWORD",
    "VALKEY_PASSWORD",
    "NEO4J_PASSWORD",
    "GRAFANA_ADMIN_PASSWORD",
]


def write_env(path: Path) -> bool:
    try:
        with path.open("x", encoding="utf-8", newline="\n") as f:
            f.writelines(f"{name}={secrets.token_urlsafe(24)}\n" for name in NAMES)
    except FileExistsError:
        return False
    return True


if __name__ == "__main__":
    created = write_env(Path(__file__).parents[1] / ".env")
    print("Created .env with random passwords." if created else "Kept the existing .env.")
