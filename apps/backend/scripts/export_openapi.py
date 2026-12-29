"""Writes openapi.json, the exact description of the API for the app developers.

uv run python -m scripts.export_openapi           (after changing the API)
uv run python -m scripts.export_openapi --check   (used by GitHub)
"""

import json
import sys
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "openapi.json"

if __name__ == "__main__":
    from main import app

    text = json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
    if "--check" not in sys.argv:
        FILE.write_text(text, encoding="utf-8", newline="\n")
        print("Saved", FILE.name)
    elif not FILE.exists() or FILE.read_text(encoding="utf-8") != text:
        sys.exit(
            "The API changed but openapi.json did not. "
            "Run: uv run python -m scripts.export_openapi"
        )
    else:
        print("openapi.json is up to date")
