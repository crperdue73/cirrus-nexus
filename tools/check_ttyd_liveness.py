#!/usr/bin/env python3
"""Witness: _ttyd_entries_live advertises only terminals it can judge to be alive.

WHY THIS EXISTS
===============
A session's `ttyd` map is a CLAIM -- "this terminal is running at :port". The process can die (crash /
OOM / kill), leaving the claim false and the advertised URL pointing at a dead socket; live-caught on
run 66 where a killed ttyd stayed in GET /api/sessions while :8851 refused everything. `_ttyd_entries_live`
is the filter every read surface (start response, list, get) runs the map through before advertising it.

The rule it encodes is a precision pair that is easy to get wrong in either direction:
  * a ttyd whose process PROVABLY ENDED (`proc.poll()` is not None) must be DROPPED -- never advertise a
    dead terminal; but
  * an entry we CANNOT judge must be LEFT ALONE. An unknown port (no TTYD_PROCS entry) or a non-dict
    entry is not evidence of death -- hiding it would make a terminal a student can still reach vanish
    from the UI, which is its own lie. Only positively-proven death drops an entry.

A regression that (a) never drops a dead ttyd hides a dead terminal (run 66), or (b) drops an entry
whose port it merely does not know, hides a live one. Neither has a unit; this adds it.

WHAT THIS CHECKS (each assertion must hold)
===========================================
  1. running process (poll() is None)                 -> entry KEPT
  2. provably dead process (poll() returns a code)    -> entry DROPPED
  3. unknown port (no TTYD_PROCS entry)               -> entry KEPT (not judgeable, never hidden)
  4. non-dict entry                                   -> entry KEPT (not judgeable)
  5. mixed map                                        -> only the proven-dead entry dropped, rest kept
  6. empty / None map                                 -> returned as-is (empty), no crash
  7. an entry whose process is dead does NOT leak into the result under a different key

TTYD_PROCS is patched with fake processes; no ttyd is spawned and no socket is opened.

Usage:  python3 tools/check_ttyd_liveness.py        # rc=0 when every assertion holds
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


class _FakeProc:
    """Minimal stand-in for a subprocess.Popen: only poll() is consulted by the filter."""

    def __init__(self, returncode):
        self._rc = returncode

    def poll(self):
        return self._rc


def main() -> int:
    import main as app  # noqa: E402

    orig = app.TTYD_PROCS
    try:
        # 1. running process -> kept.
        app.TTYD_PROCS = {8801: _FakeProc(None)}
        m = {"r1": {"port": 8801, "container": "c1", "url": "http://h:8801"}}
        out = app._ttyd_entries_live(m)
        check("running ttyd kept", set(out) == {"r1"}, "out=%r" % (list(out),))

        # 2. provably dead process -> dropped.
        app.TTYD_PROCS = {8802: _FakeProc(137)}
        m = {"r1": {"port": 8802}}
        out = app._ttyd_entries_live(m)
        check("provably-dead ttyd dropped", out == {}, "out=%r" % (out,))

        # 3. unknown port (not in TTYD_PROCS) -> kept (not judgeable, never hidden).
        app.TTYD_PROCS = {}
        m = {"r1": {"port": 9999}}
        out = app._ttyd_entries_live(m)
        check("unknown-port ttyd kept (not judgeable)", set(out) == {"r1"}, "out=%r" % (list(out),))

        # 4. non-dict entry -> kept (port unreadable, not judgeable).
        app.TTYD_PROCS = {8803: _FakeProc(1)}
        m = {"r1": "not-a-dict"}
        out = app._ttyd_entries_live(m)
        check("non-dict entry kept", set(out) == {"r1"}, "out=%r" % (list(out),))

        # 5. mixed: only the proven-dead entry dropped, everything else kept.
        app.TTYD_PROCS = {8810: _FakeProc(None), 8811: _FakeProc(137)}
        m = {
            "alive": {"port": 8810},
            "dead": {"port": 8811},
            "unknown": {"port": 7777},
            "nodict": "x",
        }
        out = app._ttyd_entries_live(m)
        check("mixed map drops only the proven-dead entry",
              set(out) == {"alive", "unknown", "nodict"},
              "out=%r" % (sorted(out),))

        # 6. empty / None map returned as-is, no crash.
        app.TTYD_PROCS = {}
        check("empty map -> empty", app._ttyd_entries_live({}) == {}, "")
        check("None map -> empty/falsey, no crash",
              not app._ttyd_entries_live(None), "got=%r" % (app._ttyd_entries_live(None),))

        # 7. a dead entry does not reappear under another key (no key-mangling).
        app.TTYD_PROCS = {8820: _FakeProc(2)}
        m = {"only": {"port": 8820}}
        out = app._ttyd_entries_live(m)
        check("dead entry absent under every key", out == {}, "out=%r" % (out,))
    finally:
        app.TTYD_PROCS = orig

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
