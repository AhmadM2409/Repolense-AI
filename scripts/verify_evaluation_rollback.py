"""Verify a rejected-candidate to approved-reference rollback drill."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rag.evaluator.drift import verify_rollback
from rag.evaluator.manifest import _canonical
from rag.evaluator.monitoring import load_json
from rag.evaluator.promotion import load_policy


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("approved", type=Path)
    parser.add_argument("rejected", type=Path)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output exists; choose a new path")
    try:
        result = verify_rollback(
            load_json(args.approved), load_json(args.rejected), load_policy(args.policy)
        )
        args.output.write_text(
            json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        blocked = {
            "rollback_schema_version": 1,
            "status": "BLOCKED",
            "reason_codes": ["verification_blocked"],
            "reason": "rollback verification requirements were not satisfied",
            "production_action": "none",
        }
        blocked["rollback_id"] = hashlib.sha256(_canonical(blocked).encode()).hexdigest()
        try:
            args.output.write_text(
                json.dumps(blocked, sort_keys=True, indent=2) + "\n", encoding="utf-8"
            )
        except OSError:
            parser.error("blocked rollback result could not be written")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
