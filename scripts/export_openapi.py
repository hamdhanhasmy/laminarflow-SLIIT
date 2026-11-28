"""Export contracts without creating a database or starting an HTTP server."""

import json
from pathlib import Path

from app.main import app

root = Path(__file__).resolve().parents[1]
(root / "docs/openapi.json").write_text(
    json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8"
)
print("Exported docs/openapi.json")
