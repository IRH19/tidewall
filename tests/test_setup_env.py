from setup_env import NAMES, add_missing


def values(env):
    return dict(line.split("=", 1) for line in env.read_text().splitlines())


def test_creates_unique_passwords(tmp_path):
    env = tmp_path / ".env"
    assert add_missing(env) == NAMES
    assert len(set(values(env).values())) == len(NAMES)
    assert min(map(len, values(env).values())) >= 32
    assert add_missing(env) == []


def test_keeps_existing_values_and_adds_new_names(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OWN=1\nPOSTGRES_PASSWORD=keep")  # no newline at the end
    assert "POSTGRES_PASSWORD" not in add_missing(env)
    assert values(env)["POSTGRES_PASSWORD"] == "keep"
    assert values(env)["OWN"] == "1"
    assert set(NAMES) < set(values(env))
