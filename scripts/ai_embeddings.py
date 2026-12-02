"""Build/refresh optional embeddings for the published catalog and directions.
Використання ШІ: Codex додав CLI; перевірка: pytest та --help/disabled run.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.ai.semantic import refresh_embeddings  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--deadline-seconds", type=int, default=60)
    args = parser.parse_args()
    if not 1 <= args.limit <= 5000 or not 1 <= args.deadline_seconds <= 3600:
        parser.error("limit must be 1..5000 and deadline-seconds 1..3600")
    result = refresh_embeddings(limit=args.limit, deadline_seconds=args.deadline_seconds)
    print(json.dumps(result))
    return 1 if result["status"] == "unavailable" else 0


if __name__ == "__main__":
    raise SystemExit(main())
