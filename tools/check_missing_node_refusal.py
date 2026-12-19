#!/usr/bin/env python3
"""Witness: a node the session has NO record of is a REFUSAL, never a failed configuration.

WHY THIS EXISTS
===============
Found 2026-12-19 by reading the four shipped graders against the session registry.
`grade(session, node)` starts:

    nodes = session.get("nodes", {})
    container = nodes.get(node)
    if not container:
        return {"passed": False, "score": 0,
                "feedback": ["❌ Node '<node>' not found in session."], ...}

`passed: False` with no `status`, i.e. a verdict. That sentence is what a student sees when a
node is missing from the registry — which happens for real: the ghost reaper `pop()`s a dead
node out of `session["nodes"]` and marks the session `degraded` (backend/main.py ~1205). The
node was not examined; the student was told their configuration was wrong.

RUN 250 made `_lab_verdict_passed` treat `status == "refused"` as UNCOMPUTABLE (None), which
covers the stopped-container path the graders already refused. This branch had no status, so
RUN 250 never saw it: `grade_all()` returned that node as a plain False and the lab verdict
came out False — a verdict nobody measured.

THE FIX UNDER TEST (RUN 251)
============================
The `not container` branch in all four graders returns

    {"passed": False, "score": 0, "status": "refused",
     "feedback": ["⚠️ <node>: this node is not in the session, so it could not be examined
                   — this is not a verdict about your configuration. ..."], ...}

and `grader_demo_02.grade_all` — the ONE grader that had no lab-level refusal summary — now
names the refused nodes in its summary the way demo-01/03/04 already did.

WHAT THIS CHECKS
================
  (1) every shipped grader refuses a node absent from session["nodes"] (status == "refused",
      passed False, feedback says it is not a verdict about the configuration)
  (2) the lab verdict is UNCOMPUTABLE (None), not False, when the registry lost a node —
      the RUN 250 rule now actually reaches this path
  (3) demo-02's lab summary names the refused node instead of saying "not yet complete"
  (4) CONTROL: a genuine wrong-config verdict still returns False (the fix must not turn
      every non-pass into a refusal)

No docker is needed: the graders are called with sessions whose node names point at
containers that do not exist (the same path as a gone lab) or are absent from the registry.

Usage:  python3 tools/check_missing_node_refusal.py    # rc=0 when every assertion holds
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

PAIRS = [
    ("grader_demo_01_srl", "demo-01-two-pcs-and-a-real-switch-unsolved"),
    ("grader_demo_02", "demo-02-two-switches-one-router-unsolved"),
    ("grader_demo_03", "demo-03-vlan-segmentation-on-a-real-switch-unsolved"),
    ("grader_demo_04", "demo-04-trunk-and-vlan-carriage-unsolved"),
]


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


def _flat(res):
    return " | ".join(res.get("feedback") or [])


def missing_node_checks():
    """(1) each grader refuses a node that is absent from the session registry."""
    for mod_name, lab_id in PAIRS:
        mod = _load_grader(mod_name)
        lab = main._get_lab(lab_id)
        nodes = list(getattr(lab, "gradeable_nodes", None) or [])
        r = mod.grade({"nodes": {}}, nodes[0])
        claim(r.get("status") == "refused",
              f"{mod_name}: a node absent from the registry is refused",
              f"status={r.get('status')!r} feedback={_flat(r)[:80]}")
        claim(r.get("passed") is False,
              f"{mod_name}: an absent node is not passed", _flat(r)[:80])
        claim("not a verdict about your configuration" in _flat(r).lower(),
              f"{mod_name}: the refusal says it is not a verdict about the configuration",
              _flat(r)[:80])


def verdict_checks():
    """(2) the RUN 250 rule now reaches this path: lab verdict is None, not False."""
    for mod_name, lab_id in PAIRS:
        mod = _load_grader(mod_name)
        lab = main._get_lab(lab_id)
        nodes = list(getattr(lab, "gradeable_nodes", None) or [])
        # the registry lost the LAST node; everything else points at dead containers
        sess = {"lab_id": lab_id,
                "nodes": {n: f"clab-nonexistent-x-{n}" for n in nodes[:-1]}}
        got = main._lab_verdict_passed(mod, sess)
        claim(got is None,
              f"{mod_name}: a lab whose registry lost a node is UNCOMPUTABLE (None)",
              f"got={got!r} err={main._LAB_VERDICT_ERROR!r}")
        claim("refused" in (main._LAB_VERDICT_ERROR or ""),
              f"{mod_name}: _LAB_VERDICT_ERROR names the refusal",
              f"err={main._LAB_VERDICT_ERROR!r}")


def demo02_summary_check():
    """(3) demo-02's lab summary must name the refused node."""
    mod = _load_grader("grader_demo_02")
    lab = main._get_lab("demo-02-two-switches-one-router-unsolved")
    nodes = list(getattr(lab, "gradeable_nodes", None) or [])
    sess = {"lab_id": lab.id,
            "nodes": {n: f"clab-nonexistent-x-{n}" for n in nodes[:-1]}}
    v = mod.grade_all(sess)
    refusal = "could not be graded" in (v.get("summary") or "").lower()
    claim(refusal, "demo-02: grade_all's summary says the lab could not be graded",
          v.get("summary", "")[:100])
    claim(nodes[-1] in (v.get("summary") or ""),
          "demo-02: the summary names the node that was not examined",
          v.get("summary", "")[:100])


def unknown_node_checks():
    """(5) a node the LAB does not define ("Unknown node") is a refusal, not a verdict.

    Distinct from (1): here the node IS in session["nodes"] (a container exists) but the grader's
    EXPECTED/SWITCH tables have no such name. Reached by a lab definition whose gradeable_nodes
    names a node the grader does not know, or by a direct grade() call for a bogus name.
    """
    for mod_name, _lab_id in PAIRS:
        mod = _load_grader(mod_name)
        r = mod.grade({"nodes": {"ghost9": "clab-x-ghost9"}}, "ghost9")
        claim(r.get("status") == "refused",
              f"{mod_name}: a node the lab does not define is refused",
              f"status={r.get('status')!r} feedback={_flat(r)[:80]}")
        claim(r.get("passed") is False,
              f"{mod_name}: an undefined node is not passed", _flat(r)[:80])
        claim("not a verdict about your configuration" in _flat(r).lower(),
              f"{mod_name}: the undefined-node refusal says it is not a verdict about the configuration",
              _flat(r)[:80])


def control_check():
    """(4) CONTROL: a genuine wrong-config verdict still returns False, not None."""
    lab_id = "demo-01-two-pcs-and-a-real-switch-unsolved"
    nodes = list(getattr(main._get_lab(lab_id), "gradeable_nodes", None) or [])

    class _Grader:
        def __init__(self, passed):
            self._passed = passed

        def grade_all(self, session):
            return {"passed": self._passed,
                    "nodes": {n: {"passed": self._passed, "node": n,
                                  "score": 1.0 if self._passed else 0.0}
                              for n in nodes}}

    sess = {"lab_id": lab_id, "nodes": {}}
    claim(main._lab_verdict_passed(_Grader(True), sess) is True,
          "control: a clean all-passed verdict still returns True")
    claim(main._lab_verdict_passed(_Grader(False), sess) is False,
          "control: a clean all-failed verdict still returns False (not a refusal)")


if __name__ == "__main__":
    print("missing-node refusal witness")
    missing_node_checks()
    unknown_node_checks()
    verdict_checks()
    demo02_summary_check()
    control_check()
    print(f"\n{_ok} PASS, {_fail} FAIL")
    if _fail:
        print("failed: " + "; ".join(_failures))
        sys.exit(1)
    sys.exit(0)
