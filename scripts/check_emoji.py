"""Fail if an emoji or an emoji-style symbol is in the repo's files or commit messages."""

import re
import subprocess
import sys
from pathlib import Path

# Code points as numbers, so this file passes its own check.
BANNED = [
    (0x20E3, 0x20E3),  # keycap
    (0x231A, 0x231B),  # watch, hourglass
    (0x23E9, 0x23FA),  # media and clock symbols
    (0x25A0, 0x27BF),  # shapes, stars, warning signs, ticks, crosses
    (0x2B00, 0x2BFF),  # stars, large shapes
    (0xFE0F, 0xFE0F),  # emoji presentation selector
    (0x1F000, 0x1FAFF),  # all pictographic blocks
]
RAW = "[" + "".join(f"{chr(a)}-{chr(b)}" for a, b in BANNED) + "]"
# The same characters written as escapes, or as GitHub shortcodes in Markdown.
ESCAPED = (
    r"\\U0001[fF][0-9a-fA-F]{3}|\\u\{1[fF][0-9a-fA-F]{3}\}|\\u[dD]83[cCdDeE]|&#[xX]1[fF][0-9a-fA-F]{3};"
    r"|&#12[789]\d{3};|:(?:rocket|sparkles|warning|white_check_mark|heavy_check_mark|x|star|fire|tada):"
)
PATTERN = re.compile(f"{RAW}|{ESCAPED}")


def find(text: str) -> list[tuple[int, str]]:
    return [
        (number, ascii(match.group()))
        for number, line in enumerate(text.splitlines(), 1)
        for match in PATTERN.finditer(line)
    ]


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def main() -> int:
    # Ignored files (dependencies, local third-party skills) are left out by git itself.
    names = git("ls-files", "-z", "--cached", "--others", "--exclude-standard").decode().split("\0")
    problems = []
    for name in filter(None, names):
        path = Path(name)
        if path.is_file() and b"\0" not in (data := path.read_bytes()):
            problems += [f"{name}:{n}: {hit}" for n, hit in find(data.decode("utf-8", "replace"))]
    if git("rev-list", "-n", "1", "--all"):
        messages = git("log", "--format=%h %B").decode("utf-8", "replace")
        problems += [f"commit message: {hit}" for _, hit in find(messages)]
    print("\n".join(problems) or "No emojis found.")
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main())
