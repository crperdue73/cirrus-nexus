#!/usr/bin/env python3
"""Witness: a DEGRADED session must keep its degraded verdict when a node is graded.

WHY THIS EXISTS
===============
A session is marked `degraded` with `degraded_nodes: ['sw1']` when the switch's
startup-config failed to apply (its front-panel ports are admin-down and it has no
irb0) — or when the ghost reaper pruned a dead node. That is the honest verdict:
the lab cannot be graded clean because one node will grade wrong for reasons the
student did not cause.

Measured 2026-12-19 (RUN 253, in-process): after the degraded verdict was set,
grading pc-a — a node that was present, running, and whose digest still matched —
fell through to the tail of `grade_config`:

    session["status"] = "submitted" if _verdict else "running"

and ERASED the degraded state. `degraded_nodes` still named sw1 while `status`
said "submitted": the list panel (which keys its warning off `status == 'degraded'`)
lost the warning, and a student was told the lab passed on a lab that cannot.

`docs/API.md` already promises: "Grading a lost or unapplied node is a `refused`
sub-status carrying the node name ... never a `passed: false` about the student's
configuration." Nothing pinned that a grade in a degraded session cannot SETTLE
the session.

WHAT THIS CHECKS
================
In-process, with a stubbed grader/digest/docker layer (no container touched):

  1. degraded session + all-passed grade -> status STILL "degraded"
  2. its degraded_nodes are preserved (may not be blanked by a grade)
  3. the node result is still returned untouched (a real result is not suppressed)
  4. CONTROL: a clean "running" session whose lab passes -> status "submitted"
     (the fix must not freeze every session as "running")
  5. CONTROL: a clean session whose lab fails -> status "running"
  6. the source no longer assigns status on the degraded path before the degraded
     guard (the code shape that caused this is gone)

Usage:  python3 tools/check_degraded_status_survives_grade.py   # rc=0 when all hold
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def _load_main():
    spec = importlib.util.spec_from_file_location("aegis_main_deg", ROOT / "backend" / "main.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class _Lab:
    name = "demo-01"
    grader_module = "grader_demo_01_srl"
    gradeable_nodes = ["pc-a"]
    substrate_image = ""


class _Grader:
    def __init__(self, pass_lab: bool):
        self.pass_lab = pass_lab

    def grade(self, session, node):
        return {"passed": self.pass_lab, "score": 1.0 if self.pass_lab else 0.0,
                "feedback": ["stub"], "competencies": []}

    def grade_all(self, session):
        return {"passed": self.pass_lab,
                "nodes": {"pc-a": {"passed": self.pass_lab}}}


def _wire(m, pass_lab: bool):
    """Stub every host-facing read so no docker/grader/digest lookup is needed."""
    m._get_lab = lambda lab_id: _Lab()
    m._session_runtime_digest = lambda s: "sha256:" + "a" * 64
    m.resolve_runtime_digest = lambda nodes: "sha256:" + "a" * 64
    m._container_running = lambda c: True
    m._node_examinable = lambda c: True
    m._load_grader = lambda name: _Grader(pass_lab)


def _seed(m, sid: str, status: str, degraded_nodes=None) -> None:
    m.SESSIONS[sid] = {
        "lab_id": "demo-01", "status": status,
        "degraded_nodes": list(degraded_nodes or []),
        "nodes": {"pc-a": "c-pca"},
        "runtime_digest": "sha256:" + "a" * 64,
        "created_at": 1, "last_active_at": 1,
    }


def main() -> int:
    m = _load_main()

    # 1-3: degraded session, everything passes for the graded node.
    _wire(m, pass_lab=True)
    _seed(m, "deg1", "degraded", ["sw1"])
    r = m.grade_config("deg1", "demo-01", "pc-a")
    check("degraded session stays degraded after an all-passed grade",
          m.SESSIONS["deg1"]["status"] == "degraded",
          "status=%r" % (m.SESSIONS["deg1"]["status"],))
    check("degraded_nodes preserved by a grade",
          m.SESSIONS["deg1"].get("degraded_nodes") == ["sw1"],
          "degraded_nodes=%r" % (m.SESSIONS["deg1"].get("degraded_nodes"),))
    check("the graded node's result is still returned",
          bool(getattr(r, "passed", False)) is True and getattr(r, "status", "") != "refused",
          "status=%r passed=%r" % (getattr(r, "status", None), getattr(r, "passed", None)))

    # 4: CONTROL — a clean session whose lab passes still becomes submitted.
    _wire(m, pass_lab=True)
    _seed(m, "clean1", "running", [])
    m.grade_config("clean1", "demo-01", "pc-a")
    check("CONTROL: clean session with a passing lab -> submitted",
          m.SESSIONS["clean1"]["status"] == "submitted",
          "status=%r" % (m.SESSIONS["clean1"]["status"],))

    # 5: CONTROL — a clean session whose lab fails stays running.
    _wire(m, pass_lab=False)
    _seed(m, "clean2", "running", [])
    m.grade_config("clean2", "demo-01", "pc-a")
    check("CONTROL: clean session with a failing lab -> running",
          m.SESSIONS["clean2"]["status"] == "running",
          "status=%r" % (m.SESSIONS["clean2"]["status"],))

    # 6: source shape — the degraded guard precedes the status write.
    src = (ROOT / "backend" / "main.py").read_text()
    i = src.index("def grade_config")
    seg = src[i:src.index("def _session_runtime_digest")]
    gi = seg.find('session.get("status") == "degraded"')
    si = seg.find('session["status"] = "submitted" if _verdict else "running"')
    check("the degraded guard precedes the submitted/running status write",
          gi != -1 and si != -1 and gi < si,
          "guard=%d write=%d" % (gi, si))

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
