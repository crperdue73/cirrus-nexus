#!/usr/bin/env python3
"""Witness: a killed or failing e2e_labs.py run must not leave a lab running.

WHY THIS EXISTS
===============
Measured 2026-12-20: the all-labs e2e driver was killed mid-run (a 3-minute
timeout during the heartbeat) and left 3 sessions and 16 clab containers behind.
Nothing in the driver spent the one stop it owed the box. A driver that is the
proof that "a lab starts and grades clean" cannot itself be the reason a lab
leaks.

The fix: run_lab holds the session id in _LIVE_SID from the moment the start
response names it, and stops it in a `finally` — so an exception mid-config or
mid-grade still stops the lab. SIGTERM/SIGINT go through _on_signal, which
stops the held session and clears the slot so the `finally` does not spend a
second stop on a session that is already gone (measured as a spurious 404).

WHAT THIS CHECKS
================
Static shape (no container touched):

  1. e2e_labs.py defines a teardown helper and a signal handler
  2. a signal handler is installed for SIGTERM and for SIGINT
  3. run_lab assigns the held-session slot right after the start response,
     before any docker exec (so a mid-config kill still knows what to stop)
  4. run_lab has a `finally` that stops the held session
  5. the clean-stop path clears the slot before the `finally` runs (no double stop)
  6. the signal handler clears the slot before exiting (no double stop)
  7. KEEP=1 is respected: the guarantee does not stop a session we were told
     to leave running

Usage:  python3 tools/check_e2e_teardown_guarantee.py   # rc=0 when all hold
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
E2E = ROOT / "tools" / "e2e_labs.py"

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def main() -> int:
    src = E2E.read_text()
    lines = src.splitlines()

    check("teardown helper exists",
          "def _stop_quiet(" in src, "searched for def _stop_quiet(")
    check("signal handler exists",
          "def _on_signal(" in src, "searched for def _on_signal(")
    check("SIGTERM handler installed",
          "signal.signal(signal.SIGTERM, _on_signal)" in src, "")
    check("SIGINT handler installed",
          "signal.signal(signal.SIGINT, _on_signal)" in src, "")

    # 3: the slot is assigned after the start response, before any docker exec.
    try:
        i_start = src.index("started = api(\"POST\", f\"/api/sessions/start")
        i_slot = src.index("_LIVE_SID = sid", i_start)
        i_exec = src.index("subprocess.run([\"docker\", \"exec\"", i_slot)
        check("held-session slot assigned after start, before first docker exec",
              i_start < i_slot < i_exec,
              "offsets start=%d slot=%d exec=%d" % (i_start, i_slot, i_exec))
    except ValueError as e:
        check("held-session slot assigned after start, before first docker exec",
              False, str(e))

    # 4: a finally block stops the held session.
    i_try = src.index("    try:\n        for node, cmds in spec[\"hosts\"].items():")
    i_fin = src.index("    finally:", i_try)
    tail = src[i_fin:]
    check("run_lab finally stops the held session",
          "_stop_quiet(sid)" in tail.split("def main")[0], "searched finally tail")

    # 5: clean-stop path clears the slot (no double stop on the happy path).
    i_clean = src.index("api(\"POST\", f\"/api/sessions/{sid}/stop\")")
    check("clean-stop path clears the held-session slot",
          "_LIVE_SID = None" in src[i_clean:i_clean + 200], "")

    # 6: the signal handler clears the slot before raising SystemExit.
    i_sig = src.index("def _on_signal(")
    i_raise = src.index("raise SystemExit", i_sig)
    sig_body = src[i_sig:i_raise + 40]
    # either `_LIVE_SID = None` or the tuple form `sid, _LIVE_SID = _LIVE_SID, None`
    clears = "_LIVE_SID = None" in sig_body or "_LIVE_SID = _LIVE_SID, None" in sig_body
    check("signal handler clears the slot (no double stop)",
          clears and "raise SystemExit" in sig_body, "")

    # 7: KEEP=1 respected by both the finally and the signal handler.
    check("finally respects KEEP=1",
          "not KEEP" in src[i_fin:src.index("def main", i_fin)],
          "searched finally for 'not KEEP'")
    # handler has no KEEP guard: a SIGTERM mid-KEEP run still stops. That is
    # the intent: KEEP is for a run that completes, not for a killed one.
    check("signal handler stops even when KEEP=1 (a killed run owes a stop)",
          "KEEP" not in sig_body, "")

    for ok, name, detail in RESULTS:
        print(("PASS " if ok else "FAIL ") + name + ((" — " + detail) if detail and not ok else ""))
    bad = sum(1 for ok, _, _ in RESULTS if not ok)
    print(f"\n{len(RESULTS) - bad}/{len(RESULTS)} hold")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
