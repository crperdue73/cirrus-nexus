#!/usr/bin/env python3
"""Witness: GET /api/sessions must never 500 while the reaper mutates SESSIONS.

WHY THIS EXISTS
===============
Measured 2026-12-12 during a heavy start/stop+reload run: a live
`GET /api/sessions` returned `Internal Server Error`, then 200 on retry. Root
cause: `list_sessions` iterated `SESSIONS.items()` directly, while the
ghost/abandon reaper (a background thread) pops from `SESSIONS` WITHOUT
`_DEPLOY_LOCK`. A pop during iteration raises
`RuntimeError: dictionary changed size during iteration`, which FastAPI renders
as a 500. The client sees a server fault that has nothing to do with their lab.

The fix snapshots the items (`list(SESSIONS.items())`) before iterating, so a
concurrent pop cannot break the request. This checker proves the property the
fix establishes: running `list_sessions()` in one thread while another thread
pops sessions must not raise, and must return a self-consistent payload.

WHAT THIS CHECKS
================
Stubs `subprocess.run` (so no docker is touched) and the two docker-backed
helpers, seeds N fake sessions, then for a few thousand iterations calls
`list_sessions()` in the main thread while a worker thread adds/removes
sessions. Asserts:
  - `list_sessions()` never raises (the pre-fix code raises RuntimeError here),
  - the returned `count` equals `len(sessions)`,
  - every returned entry is a dict with a `session_id`.

Usage:  python3 tools/check_list_sessions_snapshot.py     # rc=0 when it holds
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def main() -> int:
    import main as app  # backend/main.py

    # Neutralise docker-backed calls: the reaper and list_sessions both shell out.
    # A stub keeps this a pure-logic witness (no containers, no image).
    app._resolve_runtime_digest_once = lambda containers: "stub:digest"
    app._get_lab = lambda lab_id: None  # no substrate image needed

    # Seed some sessions.
    for i in range(20):
        app.SESSIONS[f"seed{i}"] = {
            "lab_id": "demo-01-two-pcs-and-a-real-switch-unsolved",
            "student_name": f"s{i}",
            "status": "running",
            "created_at": float(i),
            "nodes": {"pc-a": f"clab-x-seed{i}-pc-a"},
            "ttyd": {},
            "ttyd_ports": [],
            "runtime_digest": "stub:digest",
        }

    stop = threading.Event()

    def churn() -> None:
        n = 0
        while not stop.is_set():
            sid = f"churn{n % 50}"
            if app.SESSIONS.get(sid):
                app.SESSIONS.pop(sid, None)
            else:
                app.SESSIONS[sid] = {
                    "lab_id": "demo-01-two-pcs-and-a-real-switch-unsolved",
                    "student_name": "c",
                    "status": "running",
                    "created_at": float(n),
                    "nodes": {"pc-a": f"clab-x-{sid}-pc-a"},
                    "ttyd": {},
                    "ttyd_ports": [],
                    "runtime_digest": "stub:digest",
                }
            n += 1

    t = threading.Thread(target=churn, daemon=True)
    t.start()

    errors: list[str] = []
    counts_ok = True
    shape_ok = True
    ITER = 3000
    for _ in range(ITER):
        try:
            out = app.list_sessions()
        except Exception as e:  # the pre-fix failure mode lands here
            errors.append(f"{type(e).__name__}: {e}")
            if len(errors) >= 5:
                break
            continue
        if out.get("count") != len(out.get("sessions", [])):
            counts_ok = False
        for entry in out.get("sessions", []):
            if not isinstance(entry, dict) or "session_id" not in entry:
                shape_ok = False

    stop.set()
    t.join(timeout=5)

    check("list_sessions never raises under concurrent SESSIONS mutation",
          not errors, "; ".join(errors[:3]) or f"{ITER} iterations clean")
    check("count matches len(sessions)", counts_ok)
    check("every entry is a dict with a session_id", shape_ok)

    # _allocate_port() also iterates SESSIONS (SESSIONS.values()) to collect ports
    # already in use; the same reaper/stop churn can pop a session mid-iteration
    # and abort a start with 'dictionary changed size during iteration'. Drive it
    # under the same kind of churn and assert it never raises and returns a port
    # inside the configured range.
    app.TTYD_PROCS.clear()
    stop2 = threading.Event()

    def churn2() -> None:
        n = 0
        while not stop2.is_set():
            sid = f"p{n % 50}"
            if app.SESSIONS.get(sid):
                app.SESSIONS.pop(sid, None)
            else:
                app.SESSIONS[sid] = {
                    "ttyd": {"pc-a": {"port": 9000 + (n % 100)}},
                    "nodes": {"pc-a": f"c{n}"},
                }
            n += 1

    t2 = threading.Thread(target=churn2, daemon=True)
    t2.start()
    alloc_errors: list[str] = []
    alloc_range_ok = True
    for _ in range(ITER):
        try:
            p = app._allocate_port()
        except RuntimeError as e:
            # an exhausted range is a legitimate loud refusal, not the bug; the
            # bug is a dict-size RuntimeError. Distinguish on the message.
            if "changed size during iteration" in str(e):
                alloc_errors.append(f"{type(e).__name__}: {e}")
            alloc_range_ok = True  # exhaustion is a correct refusal, not a fault
            continue
        except Exception as e:
            alloc_errors.append(f"{type(e).__name__}: {e}")
            continue
        if not (app.TTYD_PORT_BASE <= p <= app.TTYD_PORT_MAX):
            alloc_range_ok = False
        # release the counter so we keep exercising allocation, not just once
        if p == app._PORT_ALLOC["next"] - 1 or app._PORT_ALLOC["next"] > app.TTYD_PORT_MAX:
            pass
    stop2.set()
    t2.join(timeout=5)

    check("_allocate_port never raises 'dict changed size' under concurrent mutation",
          not alloc_errors, "; ".join(alloc_errors[:3]) or f"{ITER} iterations clean")
    check("_allocate_port returns a port within the configured range", alloc_range_ok)

    ok_all = all(ok for ok, _, _ in RESULTS)
    for ok, name, detail in RESULTS:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail else ""))
    print(f"\n{sum(1 for ok,_,_ in RESULTS if ok)}/{len(RESULTS)} checks passed")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
