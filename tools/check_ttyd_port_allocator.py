#!/usr/bin/env python3
"""Witness: the ttyd port allocator must never hand out a port a live terminal holds.

WHY THIS EXISTS
===============
RUN 212 (2026-10-05) fixed `_allocate_port`: it used to be a bare rotating counter over
8765..9765 that never checked availability, so once it wrapped it could hand a LIVE session's
ttyd socket to a second session (two terminals on one port). Measured then: three start/stop
cycles advanced 8776->8779->8782 with nothing released and no free-check.

The fix — skip ports in use (by a session's `ttyd` map or a tracked `TTYD_PROCS`) and refuse
loudly on exhaustion — has no unit. A regression (dropping the skip, bungling the wrap, or
silently returning a taken port) would ship green and only surface as two sessions fighting one
socket, or a session with no terminal at all.

WHAT THIS CHECKS (function driven with injected globals; no docker, no ttyd spawned):
  1. skip a port held by a tracked ttyd process   -> allocator never returns it
  2. skip a port claimed in a session's ttyd map  -> allocator never returns it
  3. wrap-around: next past the top wraps to base  -> still returns a VALID free in-range port
  4. exhaustion: every port in range in use        -> raises RuntimeError naming the range
  5. fresh allocation                              -> an in-range port not in use

Assertion 4 is the control that matters for safety: the fix's whole point is to REFUSE rather
than loop or reuse. A version that returned anything under full load would fail here.

Usage:  python3 tools/check_ttyd_port_allocator.py     # rc=0 when every assertion holds
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


class _Saved:
    """Context manager: swap main's module-level allocator state, restore on exit."""

    def __init__(self, main, sessions, procs, next_port):
        self.main = main
        self.new = (sessions, procs, {"next": next_port})

    def __enter__(self):
        m = self.main
        self.old = (m.SESSIONS, m.TTYD_PROCS, m._PORT_ALLOC)
        m.SESSIONS, m.TTYD_PROCS, m._PORT_ALLOC = self.new
        return m

    def __exit__(self, *exc):
        m = self.main
        m.SESSIONS, m.TTYD_PROCS, m._PORT_ALLOC = self.old
        return False


def main() -> int:
    import main as m  # backend/main.py
    BASE, TOP = m.TTYD_PORT_BASE, m.TTYD_PORT_MAX
    alloc = m._allocate_port

    # --- 1. skip a port held by a tracked ttyd process ---
    held = BASE
    with _Saved(m, sessions={}, procs={held: object()}, next_port=held) as mm:
        got = mm._allocate_port()
    check("skips a port held by a tracked ttyd process",
          got != held and BASE <= got <= TOP, f"got={got} (held={held})")

    # --- 2. skip a port claimed in a session's ttyd map ---
    held = BASE + 1
    sessions = {"s": {"ttyd": {"pc-a": {"port": held}}}}
    with _Saved(m, sessions=sessions, procs={}, next_port=held) as mm:
        got = mm._allocate_port()
    check("skips a port claimed in a session's ttyd map",
          got != held and BASE <= got <= TOP, f"got={got} (claimed={held})")

    # --- 3. wrap-around: counter at the top -> wraps to base, returns a valid free port ---
    # Hold TOP so the counter's first pick (TOP) is skipped and it must wrap to BASE.
    with _Saved(m, sessions={}, procs={TOP: object()}, next_port=TOP) as mm:
        got = mm._allocate_port()
        after = mm._PORT_ALLOC["next"]
    check("wrap-around returns a valid in-range port",
          BASE <= got <= TOP and got != TOP, f"got={got}")
    check("wrap-around advanced the counter to (base+1) after wrapping",
          after == BASE + 1, f"next={after}")

    # --- 4. exhaustion -> refuse, not reuse (CONTROL) ---
    everything = {p: object() for p in range(BASE, TOP + 1)}
    raised = None
    with _Saved(m, sessions={}, procs=everything, next_port=BASE) as mm:
        try:
            mm._allocate_port()
        except RuntimeError as e:
            raised = str(e)
    check("full range in use -> raises RuntimeError naming the range",
          raised is not None and f"{BASE}-{TOP}" in raised, f"raised={raised!r}")

    # --- 5. fresh allocation is in-range and not in use ---
    with _Saved(m, sessions={}, procs={}, next_port=BASE) as mm:
        got = mm._allocate_port()
    check("fresh allocation is in-range and free",
          got == BASE, f"got={got}")

    n_fail = 0
    for ok, name, detail in RESULTS:
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  :: " + detail))
        n_fail += 0 if ok else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
