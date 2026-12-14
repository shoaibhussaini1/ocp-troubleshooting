#!/usr/bin/env python3
"""Deterministic stand-in for `oc`, driven by JSON fixture rules in tests."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> int:
    args = sys.argv[1:]
    log_path = os.environ.get("FAKE_OC_LOG")
    if log_path:
        path = Path(log_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(args) + "\n")

    rules_path = os.environ.get("FAKE_OC_RULES")
    rules = json.loads(Path(rules_path).read_text(encoding="utf-8")) if rules_path else []
    command = " ".join(args)
    for rule in rules:
        if all(str(needle) in command for needle in rule.get("match", [])):
            sys.stdout.write(rule.get("stdout", ""))
            sys.stderr.write(rule.get("stderr", ""))
            return int(rule.get("rc", 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
