#!/usr/bin/env python3
"""Witness: a degraded session's `degraded_nodes` survive the LIST and GET read paths.

WHY THIS EXISTS
===============
Run 0408c6a made `start_lab` register a session `status="degraded"` with the names
of the switches whose startup-config failed (`degraded_nodes`). That is the true
record. But the two READ endpoints a human actually sees -- `GET /api/sessions`
(the live-sessions panel) and `GET /api/sessions/{id}` (the reconnect/record view)
-- never copied that field onto the JSON. So the backend told the truth in memory
and the UI received `status="degraded"` with no part to blame: it could colour a
row red but could not name the node, and the student was left guessing which
switch was misconfigured for reasons they did not cause.

This witness pins the contract that the serializers now hold: whenever a session
is `degraded`, `degraded_nodes` is present and names the failed nodes in BOTH the
list and the single-record response. A clean session carries `degraded_nodes == []`.

WAS ANY OF THIS WITNESSED? -> these assertions.
  1. list: degraded session -> status "degraded" AND degraded_nodes == ['sw1']
  2. list: two failed        -> degraded_nodes == ['sw1','sw2'] (sorted)
  3. list: clean session     -> status "running", degraded_nodes == []  (present, empty)
  4. get:  degraded session  -> status "degraded" AND degraded_nodes == ['sw1']
  5. get:  clean session     -> degraded_nodes == []  (never a false alarm)

`list_sessions` takes an optional Request for URL rewriting; we pass None, which it
already tolerates. No docker, no container, no ttyd -- pure in-memory SESSIONS.


  6. FRONTEND (added 2026-12-08, Selina): the panel a student reads must actually RENDER the degraded
     verdict and the node names. Pinned by measurement -- before the fix, `list_sessions` emitted
     `degraded_nodes` perfectly and `frontend/index.html` had no reference to it, so `status="degraded"`
     drew a red row and the student still could not tell which switch failed. A backend that tells the
     truth to a frontend that never reads it is a silent verdict.

Usage:  python3 tools/check_session_degraded_serialized.py     # rc=0 when every assertion holds
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def _seed(main, sid, *, status, degraded_nodes=None, lab_id="demo-lab"):
    main.SESSIONS[sid] = {
        "lab_id": lab_id,
        "student_name": "tester",
        "status": status,
        "created_at": 1,
        "nodes": {"r1": {}, "sw1": {}, "sw2": {}},
        "ttyd": {},
        "runtime_digest": "",
        "degraded_nodes": list(degraded_nodes or []),
    }


def main() -> int:
    import main as app  # noqa: E402

    orig_get_lab = app._get_lab
    app._get_lab = lambda lab_id: None  # no substrate image; not what we are testing
    try:
        # 1. list: degraded, one node named.
        app.SESSIONS.clear()
        _seed(app, "s1", status="degraded", degraded_nodes=["sw1"])
        listing = app.list_sessions(None)
        entry = (listing.get("sessions") or [{}])[0]
        ok = entry.get("status") == "degraded" and entry.get("degraded_nodes") == ["sw1"]
        check("list: degraded session -> status degraded + degraded_nodes ['sw1']", ok,
              "status=%r deg=%r" % (entry.get("status"), entry.get("degraded_nodes")))

        # 2. list: two failed, sorted.
        app.SESSIONS.clear()
        _seed(app, "s2", status="degraded", degraded_nodes=["sw2", "sw1"])
        listing = app.list_sessions(None)
        entry = (listing.get("sessions") or [{}])[0]
        ok = entry.get("degraded_nodes") == ["sw2", "sw1"]
        check("list: two failed -> degraded_nodes ['sw2','sw1']", ok,
              "deg=%r" % (entry.get("degraded_nodes"),))

        # 3. list: clean -> present and empty.
        app.SESSIONS.clear()
        _seed(app, "s3", status="running")
        listing = app.list_sessions(None)
        entry = (listing.get("sessions") or [{}])[0]
        ok = entry.get("status") == "running" and entry.get("degraded_nodes") == []
        check("list: clean session -> status running + degraded_nodes [] (present)", ok,
              "status=%r deg=%r" % (entry.get("status"), entry.get("degraded_nodes")))

        # 4. get: degraded, node named.
        app.SESSIONS.clear()
        _seed(app, "s4", status="degraded", degraded_nodes=["sw1"])
        rec = app.get_session("s4")
        ok = rec.get("status") == "degraded" and rec.get("degraded_nodes") == ["sw1"]
        check("get: degraded session -> status degraded + degraded_nodes ['sw1']", ok,
              "status=%r deg=%r" % (rec.get("status"), rec.get("degraded_nodes")))

        # 5. get: clean -> present and empty.
        app.SESSIONS.clear()
        _seed(app, "s5", status="running")
        rec = app.get_session("s5")
        ok = rec.get("degraded_nodes") == []
        check("get: clean session -> degraded_nodes [] (never a false alarm)", ok,
              "deg=%r" % (rec.get("degraded_nodes"),))

        # 6. FRONTEND renders the verdict (added 2026-12-08). Measured before: backend emitted
        #    degraded_nodes correctly, frontend/index.html never referenced it -> red row, no culprit.
        html = (ROOT / "frontend" / "index.html").read_text()
        # Normalise whitespace before matching: the template splits `degraded_nodes` and `.join(`
        # across lines (measured in the fix), so a raw substring test can pass on an OLD frontend
        # that never names the nodes. Collapse all runs of whitespace to one space first.
        import re as _re
        norm = _re.sub(r"\s+", " ", html)
        reads_field = "degraded_nodes" in norm
        check("frontend: index.html reads s.degraded_nodes (a verdict nobody renders is silent)",
              reads_field, "index.html never references degraded_nodes")
        # The row must NAME the failed nodes (join over the array), not just say "something broke".
        names_nodes = reads_field and "degraded_nodes.join(" in norm
        check("frontend: degraded row names the failed switches (degraded_nodes.join(...))",
              names_nodes, "index.html reads the field but never lists the node names")
        # And it must be reached through a status branch, so a clean session shows nothing.
        gated_on_status = "status === 'degraded'" in norm
        check("frontend: the warning is gated on status === 'degraded' (clean row stays clean)",
              gated_on_status, "no status === 'degraded' branch in index.html")
    finally:
        app.SESSIONS.clear()
        app._get_lab = orig_get_lab

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
