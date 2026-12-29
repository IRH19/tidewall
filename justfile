set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

export COMPOSE_ENV_FILES := "config/product.env,.env"

trivy := "aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"
gitleaks := "zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f"
semgrep := "semgrep/semgrep:1.190.0@sha256:7addb2e70ff1a67e571b3b5ace219c6148b3cb0ba533008a6e1cf5d6ef164402"
mount := "-v '" + justfile_directory() + ":/src:ro' -w /src"

# List the commands
default:
    @just --list

# Install Python tools and create .env with random passwords
setup:
    uv sync --locked
    uv run python scripts/setup_env.py

# Start the stack: core, full or obs
up profile="core":
    docker compose --profile {{ profile }} up --detach --wait --wait-timeout 300

# Stop everything and keep the data
down:
    docker compose --profile '*' down

# Stop everything and delete all local data
[confirm("Delete all local Tidewall data? (y/N)")]
reset:
    docker compose --profile '*' down --volumes

# Measure memory per container and check it against the budget
stats:
    uv run python scripts/stack_stats.py

# Run the tests
test:
    uv run pytest -q

# Check style and the no-emoji rule
lint:
    uv run ruff check .
    uv run ruff format --check .
    uv run python scripts/check_emoji.py

# Run every security scan and write reports/sbom.cdx.json
scan: scan-secrets scan-code scan-dependencies scan-config sbom

scan-secrets:
    docker run --rm {{ mount }} {{ gitleaks }} git --redact --no-banner .

scan-code:
    docker run --rm {{ mount }} {{ semgrep }} semgrep scan --config p/default --config p/python --severity ERROR --error --metrics off

scan-dependencies:
    uv audit --locked

scan-config:
    docker run --rm {{ mount }} -v trivy-cache:/root/.cache {{ trivy }} fs --no-progress --scanners vuln,misconfig --severity HIGH,CRITICAL --exit-code 1 --skip-dirs .venv --skip-dirs .claude .

sbom:
    docker run --rm {{ mount }} -v '{{ justfile_directory() }}/reports:/reports' {{ trivy }} fs --no-progress --format cyclonedx --output /reports/sbom.cdx.json .
