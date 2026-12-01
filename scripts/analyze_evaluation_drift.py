"""Analyze offline retrieval-quality drift."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag.evaluator.drift import analyze_drift, compare_history
from rag.evaluator.monitoring import load_json
from rag.evaluator.promotion import load_policy


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output exists; choose a new path")
    try:
        reports = [load_json(path) for path in args.reports]
        policy = load_policy(args.policy)
        result = (
            analyze_drift(reports[0], reports[1], policy)
            if len(reports) == 2
            else compare_history(reports, policy)
        )
        args.output.write_text(
            json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    return {"STABLE": 0, "REGRESSION": 1, "INSUFFICIENT_DATA": 2, "BLOCKED": 3}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
