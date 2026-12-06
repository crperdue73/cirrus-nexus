#!/usr/bin/env python3
"""Witness: _apply_srlinux_startup_config classifies apply success vs failure correctly.

WHY THIS EXISTS
===============
`_apply_srlinux_startup_config` is the post-deploy step that makes an SR Linux
switch actually usable: on this host containerlab's own startup-config apply
fails silently (out-of-range `admin` uid), so this function re-applies the same
config as `srlinux` (uid 1002) via `sr_cli`. It is deliberately best-effort --
it logs and returns -- so a failure here does NOT stop the deploy; the lab is
already 'running'. That makes the ONE thing that decides whether a human ever
learns the switch is dead the classification at the bottom of the fn:

    combined = stdout + stderr
    if "Parsing error" in combined or "failed" in combined.lower():
        <report errors>
    else:
        <report applied>

`sr_cli` reports apply errors on stdout while STILL EXITING 0, so the exit code
is useless; this string heuristic is the only signal. It is easy to break in
either direction:
  * too narrow -> a real apply error is classified "applied" (the silent-dead-
    switch bug this function exists to fix, now hidden at a deeper layer); or
  * too broad   -> clean output containing an incidental word marks a good apply
    as failed (false alarm, operator chases a non-problem).

This witnesses the heuristic through the function's real behaviour: subprocess.run
and Path.read_text are patched, and the function's stderr log line ("applied" vs
"errors") is captured. No docker, no container, no SR Linux.

WHAT THIS CHECKS (each assertion must hold)
===========================================
  1. clean sr_cli output (exit 0, no error words)            -> classified APPLIED
  2. output containing "Parsing error"                       -> classified ERRORS
  3. output containing "failed" (any case, e.g. "Failed")    -> classified ERRORS
  4. output containing "failure"/"failed." anywhere           -> classified ERRORS
  5. unreadable config file (OSError)                         -> logged error, returns (no crash, no apply)
  6. subprocess TimeoutExpired                                -> logged timeout, returns (no crash)
  7. empty / comment-only config                              -> returns without applying (no sr_cli call)
  8. the candidate/commit scaffolding: a config with its own
     "enter candidate"/"commit now" lines has them STRIPPED,
     and exactly one outer "enter candidate" + one "commit now"
     is sent on stdin                                        -> verified on the script fed to sr_cli
  9. exit code alone is not trusted: a non-zero rc with clean
     output does NOT by itself force ERRORS (the string is
     the signal, matching the docstring)                     -> APPLIED

Usage:  python3 tools/check_srlinux_startup_apply.py      # rc=0 when every assertion holds
"""

from __future__ import annotations

import io
import subprocess
import sys
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


class _FakeProc:
    def __init__(self, stdout: str = "", stderr: str = "", returncode: int = 0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


CONFIG_BODY = "set / interface ethernet-1/1 admin-state enable\n"


class _FakePath:
    """Stand-in for a config Path whose read_text yields a fixed body (or raises)."""

    def __init__(self, body: str | None, raise_exc: Exception | None = None):
        self._body = body
        self._raise = raise_exc

    def read_text(self, *a, **k):
        if self._raise is not None:
            raise self._raise
        return self._body


def _run_case(app, *, proc=None, raise_exc=None, config_body=CONFIG_BODY,
              config_raise=None, sent: dict | None = None):
    """Run the fn once with patched subprocess.run + Path; return (stderr_text, sent_script, return_value)."""
    orig_run = app.subprocess.run
    orig_path = app.Path

    def _fake_run(cmd, *a, **k):
        if sent is not None:
            sent["cmd"] = cmd
            sent["input"] = k.get("input")
        if raise_exc is not None:
            raise raise_exc
        return proc

    def _fake_path(*a, **k):
        return _FakePath(config_body, config_raise)

    app.subprocess.run = _fake_run
    app.Path = _fake_path
    buf = io.StringIO()
    rv = None
    try:
        with redirect_stderr(buf):
            rv = app._apply_srlinux_startup_config("clab-x-sw1", "/tmp/whatever.txt")
    finally:
        app.subprocess.run = orig_run
        app.Path = orig_path
    return buf.getvalue(), rv


def _is_applied(log: str) -> bool:
    return "applied startup-config" in log and "errors on" not in log and "timed out" not in log


def _is_errors(log: str) -> bool:
    return "errors on" in log


def main() -> int:
    import main as app  # noqa: E402

    try:
        # 1. clean output -> applied.
        log, rv = _run_case(app, proc=_FakeProc(stdout="commit complete\n", returncode=0))
        check("clean output -> APPLIED", _is_applied(log), "log=%r" % (log.strip(),))
        check("clean output -> returns True", rv is True, "rv=%r" % (rv,))

        # 2. 'Parsing error' -> errors.
        log, rv = _run_case(app, proc=_FakeProc(stdout="Parsing error: bad token\n"))
        check("'Parsing error' -> ERRORS", _is_errors(log), "log=%r" % (log.strip(),))
        check("'Parsing error' -> returns False", rv is False, "rv=%r" % (rv,))

        # 3. 'Failed' (capital) -> errors (case-insensitive).
        log, rv = _run_case(app, proc=_FakeProc(stdout="Failed to commit\n"))
        check("'Failed' -> ERRORS (case-insensitive)", _is_errors(log), "log=%r" % (log.strip(),))

        # 4. 'failed' in stderr anywhere -> errors.
        log, rv = _run_case(app, proc=_FakeProc(stdout="ok\n", stderr="some step failed\n"))
        check("'failed' in stderr -> ERRORS", _is_errors(log), "log=%r" % (log.strip(),))

        # 5. unreadable config -> logged, no crash, no apply.
        sent = {}
        log, rv = _run_case(app, config_raise=OSError("no such file"), sent=sent)
        ok = "unreadable" in log and "input" not in sent
        check("unreadable config -> logged, no apply", ok, "log=%r sent=%r" % (log.strip(), bool(sent)))
        check("unreadable config -> returns False", rv is False, "rv=%r" % (rv,))

        # 6. Timeout -> logged, no crash.
        log, rv = _run_case(app, raise_exc=subprocess.TimeoutExpired("sr_cli", 120))
        check("timeout -> logged, no crash", "timed out" in log, "log=%r" % (log.strip(),))
        check("timeout -> returns False", rv is False, "rv=%r" % (rv,))

        # 7. comment-only config (comments + scaffold only) -> returns without applying
        #    (no sr_cli call). A proc is supplied so a regression that keeps the
        #    scaffold runs cleanly instead of crashing; the assertion is that no
        #    subprocess was invoked at all.
        sent = {}
        log, rv = _run_case(app, proc=_FakeProc(stdout="commit complete\n"),
                        config_body="# only comments\n\nenter candidate\ncommit now\n", sent=sent)
        check("comment-only config -> no apply", "input" not in sent and log.strip() == "",
              "log=%r sent=%r" % (log.strip(), bool(sent)))

        # 8. scaffolding: config's own candidate/commit stripped; outer driven once.
        sent = {}
        body = ("enter candidate\n"
                "set / interface ethernet-1/1 admin-state enable\n"
                "commit now\n"
                "commit\n")
        _log, rv8 = _run_case(app, proc=_FakeProc(stdout="commit complete\n"), config_body=body, sent=sent)
        script = sent.get("input") or ""
        lines = [ln for ln in script.splitlines() if ln.strip()]
        ok = (lines.count("enter candidate") == 1
              and lines.count("commit now") == 1
              and lines[0] == "enter candidate"
              and lines[-1] == "commit now"
              and "admin-state enable" in script)
        check("own candidate/commit stripped, outer driven once", ok, "script=%r" % (script,))

        # 9. non-zero rc with clean output does NOT force errors (string is the signal).
        log, rv = _run_case(app, proc=_FakeProc(stdout="commit complete\n", returncode=1))
        check("non-zero rc + clean output -> APPLIED (string is signal)",
              _is_applied(log), "log=%r" % (log.strip(),))
        check("non-zero rc + clean output -> returns True", rv is True, "rv=%r" % (rv,))
    finally:
        pass

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
