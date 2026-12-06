#!/usr/bin/env python3
"""Witness: _substrate_daemons reads a substrate's FRR daemons honestly.

WHY THIS EXISTS
===============
`_substrate_daemons` is the READ side of the capability gate: it runs a throwaway
container and parses `/etc/frr/daemons` into a `{daemon: enabled}` map, or returns
`None` when the substrate cannot be read. `_capability_refusal` trusts its map
absolutely -- it refuses a requiring lab when the map says a daemon is off, and
deploys when the map says it is on. A read path that silently returns a wrong
map (a docker error read as "nothing enabled", an empty/corrupt file read as a
valid empty substrate, context-free lines invented as daemons) makes the gate
either refuse good labs or deploy onto bad ones.

The rule it encodes, and what is easy to get wrong:
  * docker cannot run / errors / non-zero rc  -> `None` ("unknown"), NEVER {}.
    {} would read as "substrate enables nothing", refusing every requiring lab;
    None is the honest "I could not look".
  * the file parses to no daemon lines at all   -> `None` (same reason).
  * `name=yes`  -> True; `name=no`/anything-not-yes -> False.
  * commented / blank / no-`=` lines are skipped, NOT turned into daemons.
  * `<name>_options` lines are FRR's option strings for `<name>`, not a separate
    daemon, and must NOT be emitted as a daemon.
  * the implicit-on watchfrr core (zebra/staticd/mgmtd) is FORCED on even when the
    file has no line for it -- a minimal file must not under-report capability
    (the 2026-09-20 under-report that refused a good lab). An EXPLICIT `no` in the
    file for one of those still wins (setdefault respects the file).

WHAT THIS CHECKS (each assertion must hold)
===========================================
  1. normal file: `bgpd=yes` -> True, `ospfd=no` -> False
  2. commented line is skipped, not a daemon
  3. blank / whitespace lines are skipped
  4. a line without `=` is skipped (not a daemon, no crash)
  5. `<name>_options=...` is NOT emitted as its own daemon
  6. a minimal file (no zebra/staticd/mgmtd lines) has them forced ON
  7. an EXPLICIT `zebra=no` in the file stays False (setdefault honours the file)
  8. docker non-zero rc -> None (not {})
  9. docker OSError/Timeout -> None (not {})
 10. a file with no daemon lines -> None (not {})
 11. daemon name with surrounding whitespace and a `value = yes` with spaces -> True
 12. case: `bgpd=YES` and `bgpd=TRUE`? -- only literal `yes` is on; `TRUE` -> False
     (FRR writes `yes`/`no`; we do not invent other truthy spellings)

`subprocess.run` is patched with a fake; no docker is invoked, no container is
started, no socket is opened.

Usage:  python3 tools/check_substrate_daemons.py        # rc=0 when every assertion holds
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


class _FakeProc:
    def __init__(self, returncode: int = 0, stdout: str = ""):
        self.returncode = returncode
        self.stdout = stdout


def _run_with(stdout: str = "", returncode: int = 0, raise_exc: Exception | None = None):
    """Return a subprocess.run stand-in that yields a fixed result or raises."""
    def _f(*a, **k):
        if raise_exc is not None:
            raise raise_exc
        return _FakeProc(returncode, stdout)
    return _f


def main() -> int:
    import main as app  # noqa: E402

    orig = subprocess.run

    try:
        # 1. normal file.
        app.subprocess.run = _run_with("bgpd=yes\nospfd=no\n")
        m = app._substrate_daemons("aegis/frr:latest")
        ok = (m is not None and m.get("bgpd") is True and m.get("ospfd") is False)
        check("normal: yes->True, no->False", ok, "m=%r" % (m,))

        # 2. commented line skipped.
        app.subprocess.run = _run_with("# bgpd=yes\nzebra=yes\n")
        m = app._substrate_daemons("x")
        ok = m is not None and "bgpd" not in m
        check("commented line not a daemon", ok, "m=%r" % (m,))

        # 3/4. blank and no-'=' lines skipped, no crash.
        app.subprocess.run = _run_with("\n   \nnot a daemon line\nzebra=yes\n")
        m = app._substrate_daemons("x")
        check("blank + no-'=' lines skipped, no crash",
              m is not None and m.get("zebra") is True, "m=%r" % (m,))

        # 5. _options line not a daemon.
        app.subprocess.run = _run_with("bgpd=yes\nbgpd_options=--log\nzebra=yes\n")
        m = app._substrate_daemons("x")
        ok = m is not None and "bgpd_options" not in m and "bgpd" in m
        check("_options line is not a daemon", ok, "m=%r" % (m,))

        # 6. minimal file -> implicit-on forced.
        app.subprocess.run = _run_with("bgpd=yes\n")
        m = app._substrate_daemons("x")
        ok = (m is not None and m.get("bgpd") is True
              and m.get("zebra") is True and m.get("staticd") is True
              and m.get("mgmtd") is True)
        check("minimal file -> zebra/staticd/mgmtd forced ON", ok, "m=%r" % (m,))

        # 7. explicit no for an implicit-on daemon stays False.
        app.subprocess.run = _run_with("zebra=no\nbgpd=yes\n")
        m = app._substrate_daemons("x")
        ok = m is not None and m.get("zebra") is False and m.get("staticd") is True
        check("explicit zebra=no stays False, staticd still forced ON",
              ok, "m=%r" % (m,))

        # 8. docker non-zero rc -> None (never {}).
        app.subprocess.run = _run_with("bgpd=yes\n", returncode=125)
        m = app._substrate_daemons("x")
        check("non-zero rc -> None (not {})", m is None, "m=%r" % (m,))

        # 9. docker OSError / Timeout -> None.
        app.subprocess.run = _run_with(raise_exc=OSError("no docker"))
        check("OSError -> None", app._substrate_daemons("x") is None, "")
        app.subprocess.run = _run_with(raise_exc=subprocess.TimeoutExpired("docker", 30))
        check("Timeout -> None", app._substrate_daemons("x") is None, "")

        # 10. file with no daemon lines -> None.
        app.subprocess.run = _run_with("# only comments\n\nnot-a-daemon\n")
        m = app._substrate_daemons("x")
        check("no daemon lines -> None (not {})", m is None, "m=%r" % (m,))

        # 11. whitespace tolerance: ' bgpd = yes ' -> True.
        app.subprocess.run = _run_with("  bgpd = yes  \n")
        m = app._substrate_daemons("x")
        ok = m is not None and m.get("bgpd") is True
        check("whitespace around name/value tolerated", ok, "m=%r" % (m,))

        # 12. only literal 'yes' is on; 'TRUE' is not.
        app.subprocess.run = _run_with("bgpd=TRUE\nospfd=yes\n")
        m = app._substrate_daemons("x")
        ok = m is not None and m.get("bgpd") is False and m.get("ospfd") is True
        check("only literal 'yes' is ON; TRUE is OFF", ok, "m=%r" % (m,))

        # image default: with no image arg the pinned base is read.
        captured = {}
        def _cap(*a, **k):
            captured["argv"] = a[0] if a else None
            return _FakeProc(0, "bgpd=yes\n")
        app.subprocess.run = _cap
        app._substrate_daemons(None)
        ok = (captured.get("argv") and app.AEGIS_SUBSTRATE_IMAGE in captured["argv"])
        check("None image reads the pinned base image", bool(ok), "argv=%r" % (captured.get("argv"),))
    finally:
        app.subprocess.run = orig

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
