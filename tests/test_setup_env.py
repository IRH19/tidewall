from setup_env import NAMES, write_env


def test_creates_unique_passwords_and_never_overwrites(tmp_path):
    env = tmp_path / ".env"
    assert write_env(env)
    first = env.read_text()
    values = dict(line.split("=", 1) for line in first.splitlines())
    assert list(values) == NAMES
    assert len(set(values.values())) == len(NAMES)
    assert min(map(len, values.values())) >= 32

    assert not write_env(env)
    assert env.read_text() == first
