"""Thirty authored defects, materialized outside the application working source.

Ground truth stays in this evaluation module, never in indexed fixture repositories.
Ten development cases (variant 0) and twenty held-out cases (variants 1/2).
"""
import json
from pathlib import Path


def cases():
    python = [
        ("zero_division", "def solve(x):\n    return 12 / x\n", "def solve(x):\n    return 12 / x if x else 0\n", "solve(0)", "0", "Zero input must return zero"),
        ("missing_key", "def solve(x):\n    return x['role']\n", "def solve(x):\n    return x.get('role', 'guest')\n", "solve({})", "'guest'", "Missing roles must resolve to guest"),
        ("empty_collection", "def solve(x):\n    return x[0]\n", "def solve(x):\n    return x[0] if x else None\n", "solve([])", "None", "Empty collections must return None"),
        ("off_by_one", "def solve(x):\n    return list(range(x + 1))\n", "def solve(x):\n    return list(range(x))\n", "solve(3)", "[0, 1, 2]", "Return integers from zero up to but excluding the limit"),
        ("nullable_input", "def solve(x):\n    return x.strip()\n", "def solve(x):\n    return x.strip() if x is not None else ''\n", "solve(None)", "''", "Nullable input must normalize to an empty string"),
    ]
    node = [
        ("zero_division", "exports.solve = x => 12 / x;\n", "exports.solve = x => x === 0 ? 0 : 12 / x;\n", "solve(0)", "0", "Zero input must return zero"),
        ("missing_key", "exports.solve = x => x.role;\n", "exports.solve = x => x.role ?? 'guest';\n", "solve({})", "'guest'", "Missing roles must resolve to guest"),
        ("empty_collection", "exports.solve = x => x[0];\n", "exports.solve = x => x.length ? x[0] : null;\n", "solve([])", "null", "Empty collections must return null"),
        ("off_by_one", "exports.solve = x => Array.from({length: x + 1}, (_, i) => i);\n", "exports.solve = x => Array.from({length: x}, (_, i) => i);\n", "solve(3)", "[0,1,2]", "Return integers from zero up to but excluding the limit"),
        ("nullable_input", "exports.solve = x => x.trim();\n", "exports.solve = x => x == null ? '' : x.trim();\n", "solve(null)", "''", "Nullable input must normalize to an empty string"),
    ]
    for language, templates in (("python", python), ("node", node)):
        for category, buggy, fixed, expression, expected, summary in templates:
            for variant in range(3):
                # Distinct symbol names exercise identifier retrieval; categories intentionally overlap across splits.
                symbol = f"compute_{variant}"
                yield {"id": f"{language}-{category}-{variant}", "language": language, "category": category,
                       "split": "development" if variant == 0 else "held_out", "buggy": buggy.replace("solve", symbol),
                       "fixed": fixed.replace("solve", symbol), "expression": expression.replace("solve", symbol),
                       "symbol": symbol, "expected": expected, "summary": summary}


def materialize(case, root):
    root = Path(root)
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    if case["language"] == "python":
        (root / "src/app.py").write_text(case["buggy"], encoding="utf-8")
        (root / "tests/test_regression.py").write_text(
            f"from src.app import {case['symbol']}\n\ndef test_regression():\n    assert {case['expression']} == {case['expected']}\n", encoding="utf-8")
        (root / "requirements.txt").write_text("pytest==9.1.1\n", encoding="utf-8")
    else:
        (root / "src/app.js").write_text(case["buggy"], encoding="utf-8")
        (root / "tests/regression.test.js").write_text(
            f"const {{test}} = require('node:test');\nconst assert = require('node:assert/strict');\nconst {{{case['symbol']}}} = require('../src/app');\ntest('regression', () => assert.deepEqual({case['expression']}, {case['expected']}));\n", encoding="utf-8")
        (root / "package.json").write_text(json.dumps({"name": "repair-fixture", "version": "1.0.0", "private": True,
                                                     "scripts": {"test": "node --test tests/*.test.js"}}), encoding="utf-8")
    (root / "README.md").write_text(case["summary"], encoding="utf-8")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("destination")
    args = parser.parse_args()
    for case in cases():
        materialize(case, Path(args.destination) / case["id"])
    print("Materialized 30 defect repositories; each has an intentionally failing regression test.")
