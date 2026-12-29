import subprocess
import sys
from pathlib import Path

import pytest
from check_emoji import find

SCRIPT = Path(__file__).parents[1] / "scripts" / "check_emoji.py"
ROCKET = chr(0x1F680)


@pytest.mark.parametrize(
    "text",
    [
        ROCKET,
        chr(0x2713),  # text tick
        chr(0x26A0),  # warning sign
        chr(0x2B50),  # star
        chr(0x25CF),  # filled circle
        "1" + chr(0xFE0F) + chr(0x20E3),  # keycap one
        chr(0x1F1F2) + chr(0x1F1FE),  # flag
        "\\" + "u{1F680}",
        "\\" + "ud83d",
        "&#" + "128640;",
        ":" + "rocket:",
    ],
)
def test_catches_emoji(text):
    assert find(f"fine\nbad {text}")[0][0] == 2


def test_allows_normal_text():
    assert find("RM 1,250.00 at 10:30:45, caf\u00e9, \u4e2d\u6587, a -> b, \u2264 5%, \u00a9") == []


def run_in_repo(path):
    return subprocess.run([sys.executable, SCRIPT], cwd=path, capture_output=True, text=True)


def test_fails_on_planted_file_and_commit_message(tmp_path):
    def git(*args):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", *identity, *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    planted = tmp_path / "copy.md"
    planted.write_text(f"Payment sent {ROCKET}", encoding="utf-8")
    result = run_in_repo(tmp_path)
    assert result.returncode == 1
    assert "copy.md:1" in result.stdout

    planted.write_text("Payment sent", encoding="utf-8")
    assert run_in_repo(tmp_path).returncode == 0

    git("add", ".")
    git("commit", "-m", f"feat: launch {ROCKET}")
    result = run_in_repo(tmp_path)
    assert result.returncode == 1
    assert "commit message" in result.stdout
