#!/usr/bin/env python3
"""Witness: a REFUSED node must not become a lab-level VERDICT.

WHY THIS EXISTS
===============
Measured 2026-12-18 against the shipped graders and `backend/main.py` as it stood:
call any shipped `grade_all()` on a session whose containers are gone and it returns

    {"passed": False,
     "nodes": {"pc-a": {"status": "refused", ...}, ...},
     "summary": "Demo lab 4 could not be graded — pc-a, ... could not be examined, so
                 nothing here is a verdict about your configuration."}

`_lab_verdict_passed` then returned plain `False`, because it only looked at
`verdict["passed"]` (plus the coverage/identity checks). False means "the lab did not
pass" — a verdict on the student's configuration. So the one function that decides
`session["status"]` could not tell "nobody looked" from "your config is wrong", even
though the refusal was sitting in the very dict it had just read. A stopped lab read as
a failed lab.

THE FIX UNDER TEST (RUN 250)
============================
Any refused node in `verdict["nodes"]` makes the lab verdict UNCOMPUTABLE — `None`,
exactly like a coverage shortfall. The session stays `running` and the student gets the
"system fault, not your configuration" note instead of a verdict nobody measured.

WHAT THIS CHECKS
================
  (1) all four shipped graders really do return a refusal on a gone lab (the premise —
      if this stops being true the fix would be chasing a phantom)
  (2) `_lab_verdict_passed` returns None for that verdict (not False)
  (3) a verdict with NO refusals and passed=True still returns True  (control)
  (4) a verdict with NO refusals and passed=False still returns False (control — the
      fix must not turn every non-pass into a refusal)
  (5) `_LAB_VERDICT_ERROR` names the refused nodes so the student's note has a reason

No docker is needed: the graders are called with a session whose node names point at
containers that do not exist, which is the same path as `grade()` seeing a stopped lab.
The `_lab_verdict_passed` payloads for (3)/(4) are synthetic verdict dicts handed to the
real function through a stand-in grader object.

Usage:  python3 tools/check_refused_lab_verdict.py   # rc=0 when every assertion holds
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import main  # noqa: E402

_ok = 0
_fail = 0
_failures: list[str] = []


def claim(cond, name, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print(f"  PASS {name}" + (f" -- {detail}" if detail else ""))
    else:
        _fail += 1
        _failures.append(name)
        print(f"  FAIL {name}" + (f" -- {detail}" if detail else ""))


def _load_grader(name):
    path = ROOT / "lab-definitions" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Grader:
    """Stand-in whose grade_all() returns a fixed verdict dict."""

    def __init__(self, verdict):
        self._verdict = verdict

    def grade_all(self, session):
        return self._verdict


class _GraderRaises:
    def grade_all(self, session):
        raise RuntimeError("boom")


def shipped_refusal():
    """(1) Call each shipped grader's grade_all on a lab whose containers are gone."""
    pairs = [
        ("grader_demo_01_srl", "demo-01-two-pcs-and-a-real-switch-unsolved"),
        ("grader_demo_02", "demo-02-two-switches-one-router-unsolved"),
        ("grader_demo_03", "demo-03-vlan-segmentation-on-a-real-switch-unsolved"),
        ("grader_demo_04", "demo-04-trunk-and-vlan-carriage-unsolved"),
    ]
    verdicts = {}
    for mod_name, lab_id in pairs:
        mod = _load_grader(mod_name)
        lab = main._get_lab(lab_id)
        nodes = list(getattr(lab, "gradeable_nodes", None) or [])
        session = {
            "lab_id": lab_id,
            "nodes": {n: f"clab-nonexistent-x-{n}" for n in nodes},
        }
        v = mod.grade_all(session)
        refused = sorted(k for k, r in v["nodes"].items()
                         if isinstance(r, dict) and r.get("status") == "refused")
        claim(bool(refused) and v["passed"] is False,
              f"{mod_name}: grade_all on a gone lab refuses every node",
              f"passed={v['passed']} refused={refused}")
        verdicts[lab_id] = v
    return verdicts


def main_checks(verdicts):
    # (2) the real backend function, on the real verdicts
    for mod_name, lab_id in (
        ("grader_demo_01_srl", "demo-01-two-pcs-and-a-real-switch-unsolved"),
        ("grader_demo_02", "demo-02-two-switches-one-router-unsolved"),
        ("grader_demo_03", "demo-03-vlan-segmentation-on-a-real-switch-unsolved"),
        ("grader_demo_04", "demo-04-trunk-and-vlan-carriage-unsolved"),
    ):
        mod = _load_grader(mod_name)
        lab = main._get_lab(lab_id)
        nodes = list(getattr(lab, "gradeable_nodes", None) or [])
        session = {"lab_id": lab_id,
                   "nodes": {n: f"clab-nonexistent-x-{n}" for n in nodes}}
        got = main._lab_verdict_passed(mod, session)
        claim(got is None,
              f"{mod_name}: a refused verdict is UNCOMPUTABLE (None), not False",
              f"got={got!r} err={main._LAB_VERDICT_ERROR!r}")
        claim("refused" in (main._LAB_VERDICT_ERROR or ""),
              f"{mod_name}: _LAB_VERDICT_ERROR names the refusal",
              f"err={main._LAB_VERDICT_ERROR!r}")

    # (3)/(4) controls: clean pass and clean fail must keep their verdicts
    lab_id = "demo-01-two-pcs-and-a-real-switch-unsolved"
    nodes = list(getattr(main._get_lab(lab_id), "gradeable_nodes", None) or [])
    session = {"lab_id": lab_id, "nodes": {}}

    def _clean(passed):
        return {"passed": passed,
                "nodes": {n: {"passed": passed, "node": n, "score": 1.0 if passed else 0.0}
                          for n in nodes}}

    claim(main._lab_verdict_passed(_Grader(_clean(True)), session) is True,
          "control: a clean all-passed verdict still returns True")
    claim(main._lab_verdict_passed(_Grader(_clean(False)), session) is False,
          "control: a clean all-failed verdict still returns False (not a refusal)")

    # (5) a refusal buried among passing nodes also makes the verdict uncomputable
    mixed = _clean(True)
    mixed["nodes"][nodes[0]] = dict(mixed["nodes"][nodes[0]], status="refused", passed=False)
    claim(main._lab_verdict_passed(_Grader(mixed), session) is None,
          "one refused node among passing ones makes the verdict uncomputable",
          f"err={main._LAB_VERDICT_ERROR!r}")

    # (6) a grader that raises is still None (regression guard on the except path)
    claim(main._lab_verdict_passed(_GraderRaises(), session) is None,
          "a grader that raises is still None (not False)",
          f"err={main._LAB_VERDICT_ERROR!r}")


if __name__ == "__main__":
    print("refused lab verdict witness")
    verdicts = shipped_refusal()
    main_checks(verdicts)
    print(f"\n{_ok} PASS, {_fail} FAIL")
    if _fail:
        print("failed: " + "; ".join(_failures))
        sys.exit(1)
    sys.exit(0)
