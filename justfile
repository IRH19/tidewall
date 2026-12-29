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
    npm ci --prefix web --no-fund --no-audit

# Start the stack: core, full (with tracing) or obs
up profile="core": (_up profile if profile == "core" { "true" } else { "false" })

_up profile $OTEL_SDK_DISABLED:
    docker compose --profile {{ profile }} up --detach --build --wait --wait-timeout 300

# Send sample payments, for example: just seed 5, or: just seed 3 --ordinary
seed count="1" *flags: (_seed (if `docker ps --quiet --filter label=com.docker.compose.service=otel-collector` == "" { "true" } else { "false" }) count flags)

_seed $OTEL_SDK_DISABLED count flags:
    @docker compose run --rm --no-deps simulator python -m app.simulator --count {{ count }} {{ flags }}

# Run a live world for some seconds, for example: just live 120, or: just live 120 --speed 7200 --seed 7
live seconds="120" *flags: (_live (if `docker ps --quiet --filter label=com.docker.compose.service=otel-collector` == "" { "true" } else { "false" }) seconds flags)

_live $OTEL_SDK_DISABLED seconds flags:
    @docker compose run --rm --no-deps simulator python -m app.simulator --live {{ seconds }} {{ flags }}

# Send events that a worker could not process back to it, after the cause was fixed
replay:
    @docker compose exec alert-worker python -m app.replay

# Build the simulated data set in data/simulated, then check it and write docs/data
data *flags:
    uv run python -m ml.dataset {{ flags }}
    uv run python -m ml.report

# Train the scam model and register it as a candidate in data/mlflow
train *flags:
    uv run python -m ml.scam {{ flags }}

# Compare the scam model with the rules and write docs/models
evaluate *flags:
    uv run python -m ml.evaluate {{ flags }}

# Download IBM AMLworld HI-Small with your own Kaggle sign-in, then check it
amlworld:
    uv run python -m ml.amlworld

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

# Run the browser tests. Needs a running full stack and, once, `npx --prefix web playwright install chromium`
e2e:
    npm run --prefix web e2e

# Regenerate the API schema and the web client's types from the code
api-types:
    uv run python scripts/export_openapi.py
    npm run --prefix web types

# Check style, types and the no-emoji rule
lint:
    uv run ruff check .
    uv run ruff format --check .
    uv run python scripts/check_emoji.py
    npm run --prefix web lint
    npm run --prefix web types -- --check

# Run every security scan and write reports/sbom.cdx.json
scan: scan-secrets scan-code scan-dependencies scan-config scan-images sbom

scan-secrets:
    docker run --rm {{ mount }} {{ gitleaks }} git --redact --no-banner .

scan-code:
    docker run --rm {{ mount }} {{ semgrep }} semgrep scan --config p/default --config p/python --severity ERROR --error --metrics off

# Exception, 2026-12-29: a crafted image can crash Pillow's ImageMath. Moderate, no fix yet. Only the
# offline charts use Pillow, and they open no images. It ends by itself when a fix is out.
# Exception, 2026-12-29: a crafted model file can make LightGBM write out of bounds. High, no fix yet.
# `just train` only compares LightGBM on our own data. It never loads a model file and is not served.
scan-dependencies:
    uv audit --locked --ignore-until-fixed GHSA-rr9w-vmjp-9cg9 --ignore-until-fixed GHSA-fhjh-xqqj-cjf5
    npm audit --prefix web --audit-level high

# Trivy walks every ignored folder even when told to skip it, so it gets the committed files only
_source:
    git archive --output .git/source.tar HEAD

# Known vulnerabilities are covered by scan-dependencies and scan-images
scan-config: _source
    docker run --rm {{ mount }} -v trivy-cache:/root/.cache --entrypoint sh {{ trivy }} -c 'mkdir /s && tar xf .git/source.tar -C /s && trivy fs --no-progress --scanners misconfig --severity HIGH,CRITICAL --exit-code 1 /s'

scan-images:
    docker compose --profile core build migrate web
    docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v trivy-cache:/root/.cache {{ trivy }} image --no-progress --ignore-unfixed --severity HIGH,CRITICAL --exit-code 1 tidewall-app
    docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v trivy-cache:/root/.cache {{ trivy }} image --no-progress --ignore-unfixed --severity HIGH,CRITICAL --exit-code 1 tidewall-web

sbom: _source
    docker run --rm {{ mount }} -v '{{ justfile_directory() }}/reports:/reports' --entrypoint sh {{ trivy }} -c 'mkdir /s && tar xf .git/source.tar -C /s && trivy fs --no-progress --format cyclonedx --output /reports/sbom.cdx.json /s'
