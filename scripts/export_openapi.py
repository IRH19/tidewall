"""Write the API schema that the web client's types are generated from."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
TARGET = ROOT / "web" / "openapi.json"


def schema() -> str:
    sys.path.insert(0, str(ROOT))
    from app.api import app

    return json.dumps(app.openapi(), indent=2) + "\n"


if __name__ == "__main__":
    TARGET.write_text(schema(), encoding="utf-8", newline="\n")
