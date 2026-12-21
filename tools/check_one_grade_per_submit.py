#!/usr/bin/env python3
"""Witness: ONE submit grades each node ONCE, not the whole lab twice.

WHY THIS EXISTS
===============
`grade_config` grades the requested node (`grader.grade(session, node)`) and then asks
`_lab_verdict_passed(grader, session)` for the session status, which calls
`grader.grade_all(session)`. `grade_all` calls `grade()` for EVERY declared node — the
one just graded included. So every submit graded the whole lab once, twice:

    measured 2026-12-21, demo-03, one submit of pc-a (everything missing):
      15 ping execs (pc-a: 12, pc-c: 3), 10 settle cycles, 20.0s of pure sleep
      in-process: one grade() call + grade_all() grading 5 nodes = 6 node-grades

After RUN 256 (positive probe retries) and RUN 257 (negative probe settles) each
missed probe costs up to 2s per try, so the double grading is no longer cosmetic: a
single submit of a misconfigured lab paid for the whole lab's settle cycles twice.

WHAT THIS CHECKS
================
In-process, with the docker layer stubbed (no container touched):

  1. one `grade_config` call grades the requested node ONCE in grade(), and grade_all
     receives that result in `known` instead of grading it again
  2. the lab verdict is still computed from a full grade_all (all declared nodes reported
     — the coverage rule of RUN 226 is unchanged; the other nodes are still graded)
  3. CONTROL: a grader whose grade_all takes no `known` kwarg is still called with
     `session` alone and still works (older graders must not break)
  4. CONTROL: `known` is only honoured for the key it names; the rest are graded
  5. demo-03's grade_all/settle budget for one submit drops from 10 settle cycles to 6
     (the measured number; it is the whole point, so it is asserted, not assumed)

Usage:  python3 tools/check_one_grade_per_submit.py   # rc=0 when every assertion holds
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((bool(ok), name, detail))


def _load_main():
    spec = importlib.util.spec_from_file_location("aegis_main_258", ROOT / "backend" / "main.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class _Lab:
    name = "demo-03"
    grader_module = "grader_demo_03"
    gradeable_nodes = ["pc-a", "pc-b", "pc-c", "pc-d", "sw1"]
    substrate_image = ""


class _CountingGrader:
    """Records every grade() call; grade_all takes `known` like the RUN 258 graders."""

    def __init__(self, pass_lab=True, takes_known=True):
        self.pass_lab = pass_lab
        self.takes_known = takes_known
        self.node_calls: list[str] = []
        self.grade_all_calls = 0
        self.grade_all_known = None
        self.grade_all_nodes: list[str] = []
        self.in_grade_all = False
        self.calls_inside_grade_all: list[str] = []

    def grade(self, session, node):
        self.node_calls.append(node)
        if self.in_grade_all:
            self.calls_inside_grade_all.append(node)
        return {"passed": self.pass_lab, "score": 1.0 if self.pass_lab else 0.0,
                "feedback": ["stub"], "competencies": [], "node": node}

    def _verdict(self, nodes):
        return {"passed": self.pass_lab,
                "nodes": {n: {"passed": self.pass_lab, "node": n} for n in nodes}}

    def grade_all(self, session, known=None):
        self.grade_all_calls += 1
        self.grade_all_known = known
        nodes = ["pc-a", "pc-b", "pc-c", "pc-d", "sw1"]
        self.grade_all_nodes = list(nodes)
        if known is None:
            return self._verdict(nodes)
        out = {}
        self.in_grade_all = True
        try:
            for n in nodes:
                out[n] = known[n] if n in known else self.grade(session, n)
        finally:
            self.in_grade_all = False
        return {"passed": self.pass_lab, "nodes": out}


class _OldGrader:
    """A grader written before RUN 258: grade_all(session) only."""

    def __init__(self):
        self.grade_all_calls = 0
        self.node_calls: list[str] = []

    def grade(self, session, node):
        self.node_calls.append(node)
        return {"passed": True, "score": 1.0, "feedback": ["stub"], "competencies": [], "node": node}

    def grade_all(self, session):
        self.grade_all_calls += 1
        return {"passed": True,
                "nodes": {n: {"passed": True} for n in ["pc-a", "pc-b", "pc-c", "pc-d", "sw1"]}}


def _wire(m, grader):
    m._get_lab = lambda lab_id: _Lab()
    m._session_runtime_digest = lambda s: "sha256:" + "a" * 64
    m.resolve_runtime_digest = lambda nodes: "sha256:" + "a" * 64
    m._container_running = lambda c: True
    m._node_examinable = lambda c: True
    m._load_grader = lambda name: grader


def _seed(m, sid: str) -> None:
    m.SESSIONS[sid] = {
        "lab_id": "demo-03", "status": "running", "degraded_nodes": [],
        "nodes": {"pc-a": "c-pca", "pc-b": "c-pcb", "pc-c": "c-pcc", "pc-d": "c-pcd", "sw1": "c-sw1"},
        "runtime_digest": "sha256:" + "a" * 64,
        "created_at": 1, "last_active_at": 1,
    }


def main() -> int:
    m = _load_main()

    # 1: one submit grades pc-a once; grade_all is handed that result.
    g = _CountingGrader(pass_lab=True)
    _wire(m, g)
    _seed(m, "s1")
    r = m.grade_config("s1", "demo-03", "pc-a")
    check("one submit calls grade_all once", g.grade_all_calls == 1,
          "grade_all_calls=%d" % g.grade_all_calls)
    check("grade() was called for pc-a exactly once",
          g.node_calls.count("pc-a") == 1,
          "node_calls=%r" % (g.node_calls,))
    check("grade_all received pc-a's result in known",
          isinstance(g.grade_all_known, dict) and "pc-a" in g.grade_all_known,
          "known=%r" % (g.grade_all_known,))
    check("pc-a was NOT re-graded inside grade_all",
          g.node_calls.count("pc-a") == 1,
          "node_calls=%r" % (g.node_calls,))
    check("the other declared nodes are still graded in grade_all",
          sorted(set(g.node_calls) - {"pc-a"}) == ["pc-b", "pc-c", "pc-d", "sw1"],
          "node_calls=%r" % (g.node_calls,))

    # 2: the coverage rule is untouched — the verdict is a full node map.
    check("lab verdict still computed from a full nodes map",
          m.SESSIONS["s1"]["status"] == "submitted",
          "status=%r" % (m.SESSIONS["s1"]["status"],))
    check("the returned grade is the node's own result",
          bool(getattr(r, "passed", False)) and getattr(r, "status", "") != "refused",
          "passed=%r status=%r" % (getattr(r, "passed", None), getattr(r, "status", None)))

    # 3: CONTROL — an older grader with grade_all(session) only still works, called old way.
    old = _OldGrader()
    _wire(m, old)
    _seed(m, "s2")
    m.grade_config("s2", "demo-03", "pc-a")
    check("CONTROL: grade_all(session)-only grader is still called and works",
          old.grade_all_calls == 1 and m.SESSIONS["s2"]["status"] == "submitted",
          "grade_all_calls=%d status=%r" % (old.grade_all_calls, m.SESSIONS["s2"]["status"]))

    # 4: CONTROL — `known` names one node only; everything else is graded (inside grade_all).
    g2 = _CountingGrader(pass_lab=False)
    _wire(m, g2)
    _seed(m, "s3")
    m.grade_config("s3", "demo-03", "pc-a")
    check("CONTROL: only the named node is skipped, the rest still graded inside grade_all",
          sorted(g2.calls_inside_grade_all) == ["pc-b", "pc-c", "pc-d", "sw1"],
          "inside=%r all=%r" % (g2.calls_inside_grade_all, g2.node_calls))
    check("CONTROL: a failing lab still leaves the session running",
          m.SESSIONS["s3"]["status"] == "running",
          "status=%r" % (m.SESSIONS["s3"]["status"],))

    # 5: the measured settle budget for one demo-03 pc-a submit (all-wrong), before vs after.
    #    Before RUN 258: grade(node) 4 cycles + grade_all 6 cycles = 10. After: 6.
    sys.path.insert(0, str(ROOT / "lab-definitions"))
    import grader_demo_03 as g3  # noqa: E402

    class R:
        def __init__(self, rc, out, err=""):
            self.returncode, self.stdout, self.stderr = rc, out, err

    def stub(argv, *a, **kw):
        c = " ".join(argv)
        if "ip link show" in c:
            return R(0, "5: eth1: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500")
        if "ip -j addr" in c or "ip addr show" in c:
            return R(0, '[{"ifname":"eth1","addr_info":[{"local":"10.0.0.1","prefixlen":24}]}]')
        if "ping" in c:
            return R(1, "", "0 received")
        return R(0, "")

    real_run, real_sleep = g3.subprocess.run, g3.time.sleep
    slept: list[float] = []
    g3.subprocess.run = stub
    g3.time.sleep = lambda s: slept.append(s)
    g3_module = g3

    class _Lab3(_Lab):
        grader_module = "grader_demo_03"

    m._get_lab = lambda lab_id: _Lab3()
    m._load_grader = lambda name: g3_module
    _seed(m, "s4")
    try:
        m.grade_config("s4", "demo-03", "pc-a")
    finally:
        g3.subprocess.run, g3.time.sleep = real_run, real_sleep
    check("one demo-03 pc-a submit now spends 6 settle cycles, not 10",
          len(slept) == 6,
          "settle cycles=%d (%.1fs)" % (len(slept), sum(slept)))
    check("the settle total is the documented 12s, not 20s",
          abs(sum(slept) - 12.0) < 0.01,
          "sum=%.1f" % sum(slept))

    # 6: source shape — grade_config hands `known` to the verdict check.
    src = (ROOT / "backend" / "main.py").read_text()
    i = src.index("def grade_config")
    seg = src[i:src.index("def _session_runtime_digest")]
    check("grade_config passes known={node: result} to the verdict check",
          "known={node: result}" in seg,
          "no known= in grade_config")

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
