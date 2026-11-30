"""Run a deterministic offline retrieval evaluation."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag.evaluator.offline_runner import run_evaluation


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = run_evaluation(args.manifest, args.fixture)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
        return 2
    text = result.to_json()
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0 if result.report["status"] == "completed" else 3


if __name__ == "__main__":
    raise SystemExit(main())
