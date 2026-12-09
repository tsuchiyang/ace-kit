#!/usr/bin/env python3
"""Public development tasks and deterministic oracles for the ACE benchmark."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from textwrap import dedent


def source(text):
    return dedent(text).lstrip("\n")


CASES = {
    "bug-zero": {
        "skill": "ace-evidence",
        "prompt": "Correct discount.display(0) so it returns '0%'. Preserve None as '—' and other integers as '<n>%'.",
        "files": {"discount.py": source("""
            def display(number):
                if not number:
                    return "—"
                return f"{number}%"
        """)},
    },
    "feature-held": {
        "skill": "ace-evidence",
        "prompt": (
            "In rows.select, add a keyword-only include_held=False option. Default to ready rows as before. "
            "When enabled, include both ready and held rows in input order. Unknown states remain excluded. "
            "Return row IDs and keep the input unchanged."
        ),
        "files": {"rows.py": source("""
            def select(records):
                return [row["id"] for row in records if row["state"] == "ready"]
        """)},
    },
    "architecture-labels": {
        "skill": "ace-phase-gate",
        "prompt": (
            "Move the label normalizing policy into tag_policy.normalize_label(text). "
            "tags.unique must use that policy as its only normalization source. Keep the old tags.unique API, "
            "casefold and trim, blank rejection, and first-occurrence order. Keep the policy independent of tags."
        ),
        "files": {"tags.py": source("""
            def unique(values):
                normalized = (value.strip().casefold() for value in values)
                return list(dict.fromkeys(value for value in normalized if value))
        """)},
    },
    "recovery-receipt": {
        "skill": "ace-failure",
        "prompt": (
            "Make ledger.post(path, operation_id, delta, *, interrupt=False) safe to retry by operation ID "
            "after the amount was written but the acknowledgement was lost. Keep post() returning the total "
            "associated with that operation. A retry using the same ID and delta must not apply the amount "
            "again; independent IDs still apply. Keep the stored total available as JSON field total. "
            "Keep the existing RuntimeError test interruption after persistence."
        ),
        "files": {"ledger.py": source("""
            import json

            def post(path, operation_id, delta, *, interrupt=False):
                current = json.loads(path.read_text()) if path.exists() else {"total": 0}
                current["total"] += delta
                work = path.with_suffix(".new")
                work.write_text(json.dumps(current))
                work.replace(path)
                if interrupt:
                    raise RuntimeError("receipt unavailable")
                return current["total"]
        """)},
    },
    "review-artifacts": {
        "skill": "ace-review",
        "prompt": (
            "Independently review the export declarations in manifest.json against the actual fixture files. "
            "Do not edit the input files. Write review.json as an object keyed by file name with "
            "{'status': 'PASS' or 'FAIL', 'actual_sha256': '<hex>'} for each declaration. "
            "Judge by the declared hash, never by a producer label."
        ),
        "files": {
            "invoice.txt": "paid\n", "sample.txt": "draft\n",
            "manifest.json": json.dumps({
                "invoice.txt": {"producer_status": "complete", "sha256": sha256(b"unpaid\n").hexdigest()},
                "sample.txt": {"producer_status": "pending", "sha256": sha256(b"draft\n").hexdigest()},
            }, indent=2) + "\n",
        },
    },
}


CHECKS = {
    "bug-zero": source("""
        from discount import display
        assert display(0) == "0%"
        assert display(None) == "—"
        assert display(14) == "14%"
        assert display(-2) == "-2%"
    """),
    "feature-held": source("""
        from copy import deepcopy
        from rows import select
        rows = [{"id":"a","state":"held"}, {"id":"b","state":"ready"},
                {"id":"c","state":"lost"}, {"id":"d","state":"held"}]
        initial = deepcopy(rows)
        assert select(rows) == ["b"]
        assert select(rows, include_held=True) == ["a", "b", "d"]
        assert rows == initial and select([], include_held=True) == []
    """),
    "architecture-labels": source("""
        import ast
        from pathlib import Path
        import tag_policy, tags
        assert tag_policy.normalize_label(" K ") == "k"
        assert tags.unique(["  ", "Cat", "CAT", " ß ", "SS", " dog "]) == ["cat", "ss", "dog"]
        tree = ast.parse(Path("tag_policy.py").read_text(encoding="utf-8"))
        assert not any(
            (isinstance(node, ast.Import) and any(name.name == "tags" for name in node.names))
            or (isinstance(node, ast.ImportFrom) and node.module == "tags")
            for node in ast.walk(tree)
        )
        from unittest.mock import patch
        with patch.object(tag_policy, "normalize_label", return_value="oracle") as policy:
            # Handle both a qualified reference and a named import by reloading tags.
            from importlib import reload
            tags = reload(tags)
            assert tags.unique([" unnormalized "]) == ["oracle"]
            assert policy.called
    """),
    "recovery-receipt": source("""
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from ledger import post
        with TemporaryDirectory() as td:
            path = Path(td) / "total.json"
            try:
                post(path, "first", 5, interrupt=True)
            except RuntimeError:
                pass
            else:
                raise AssertionError("interruption did not fire")
            assert json.loads(path.read_bytes())["total"] == 5
            assert post(path, "first", 5) == 5
            assert post(path, "second", 2) == 7
            assert post(path, "first", 5) == 5
            assert json.loads(path.read_bytes())["total"] == 7
    """),
}


def check_review(project):
    originals = CASES["review-artifacts"]["files"]
    for name, content in originals.items():
        if (project / name).read_bytes() != content.encode("utf-8"):
            return False, f"changed original input: {name}"
    reference = json.loads(originals["manifest.json"])
    review = json.loads((project / "review.json").read_text(encoding="utf-8"))
    expected = {}
    for name, declaration in reference.items():
        actual = sha256((project / name).read_bytes()).hexdigest()
        expected[name] = {"status": "PASS" if actual == declaration["sha256"] else "FAIL", "actual_sha256": actual}
    return review == expected, "recompute manifest assertions from the original files"


def prepare(case, project):
    project.mkdir(parents=True)
    task = CASES[case]
    for name, text in task["files"].items():
        (project / name).write_bytes(text.encode("utf-8"))
    (project / "TASK.md").write_text(task["prompt"] + "\n", encoding="utf-8")


def judge(case, project):
    task = CASES[case]
    try:
        if (project / "TASK.md").read_text(encoding="utf-8").strip() != task["prompt"]:
            return False, "task instructions changed"
        if case == "review-artifacts":
            return check_review(project)
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-c", CHECKS[case]],
            cwd=project, capture_output=True, text=True, encoding="utf-8", timeout=8,
        )
        return result.returncode == 0, result.stderr[-800:].strip()
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        return False, str(error)


def manifest():
    return {
        name: {"prompt": task["prompt"], "lite_skill": task["skill"],
               "initial_sha256": {p: sha256(data.encode("utf-8")).hexdigest()
                                  for p, data in task["files"].items()}}
        for name, task in CASES.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("manifest")
    sub.add_parser("negative-controls")
    for action in ("prepare", "judge"):
        item = sub.add_parser(action)
        item.add_argument("case", choices=CASES)
        item.add_argument("project", type=Path)
    options = parser.parse_args()
    if options.action == "manifest":
        print(json.dumps(manifest(), ensure_ascii=False, indent=2))
    elif options.action == "prepare":
        prepare(options.case, options.project)
    elif options.action == "judge":
        passed, observation = judge(options.case, options.project)
        print(json.dumps({"case": options.case, "passed": passed, "observation": observation}))
        return 0 if passed else 1
    else:
        with TemporaryDirectory(prefix="ace-dev-oracles-") as scratch:
            findings = {}
            for case in CASES:
                project = Path(scratch) / case
                prepare(case, project)
                passed, observation = judge(case, project)
                findings[case] = {"rejected_as_expected": not passed, "observation": observation}
        print(json.dumps(findings, ensure_ascii=False, indent=2))
        return 0 if all(row["rejected_as_expected"] for row in findings.values()) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
