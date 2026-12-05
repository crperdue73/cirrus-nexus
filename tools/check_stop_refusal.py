#!/usr/bin/env python3
"""Witness: a failed teardown must NEVER report the session "stopped".

WHY THIS EXISTS
===============
`stop_session` (backend/main.py) is the End Lab button. Before 2026-11-29 (RUN 209) it popped the
session FIRST, wrapped teardown in `except Exception: pass`, and skipped teardown entirely when the
lab definition was missing -- all three produced the same lie: HTTP 200 {"status":"destroyed"}
while the containers kept running. Measured live with 3 containers left behind.

The fix inverts the order: tear the lab down FIRST, surface a failure as HTTP 500 *without* removing
the session, and pop the session only once the lab is really gone. That state machine had NO unit.
Every tool that witnesses a refusal elsewhere (switch refusals, grader refusals) does not touch the
stop path. Drop the `raise` on a non-zero destroy, or move the `SESSIONS.pop` above the try, and
students get a green "Ended" while their containers leak -- and no checker notices.

WHAT THIS CHECKS
================
Two axes: does teardown succeed, and does a lab definition exist. Driven by stubbing `destroy_lab`
and the name-based `docker rm -f` path, so no container is touched and no image is needed.

  destroy raises            -> HTTPException 500, session STILL in SESSIONS   (the defect class)
  no lab + docker rm fails  -> HTTPException 500, session STILL in SESSIONS   (the other skip path)
  destroy succeeds          -> {"status":"destroyed"}, session POPPED           (control: really stop)
  no lab + docker rm ok     -> {"status":"destroyed"}, session POPPED           (control: name-based)

The two "control" rows matter as much as the refusals: they prove the checker still stops a lab
normally instead of refusing everything. `backend/` is imported exactly as the app imports it.

Usage:  python3 tools/check_stop_refusal.py        # rc=0 when every assertion holds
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


def _seed_session(main, session_id: str, lab_id: str | None) -> None:
    """Register a minimal session with one node and a ttyd entry, then clear all state."""
    main.SESSIONS.clear()
    main.TTYD_PROCS.clear()
    main.SESSIONS[session_id] = {
        "lab_id": lab_id,
        "nodes": {"r1": "clab-lab-r1-" + session_id},
        "ttyd": {"r1": {"port": 8900}},
        "ttyd_ports": [8900],
        "status": "running",
        "runtime_digest": "sha256:deadbeef",
    }


def _reset(main) -> None:
    main.SESSIONS.clear()
    main.TTYD_PROCS.clear()


def run_case(main, label, *, have_lab, destroy_raises, docker_rm_rc=0):
    """Drive stop_session with the given controls and return (raised_exc, session_present, status)."""
    sid = "abcd1234"
    _seed_session(main, sid, "demo-lab" if have_lab else None)

    # A Lab object is only consulted for its topology_file; _prepare_topology is stubbed away.
    lab = None
    if have_lab:
        lab = main.LabDef(
            id="demo-lab", name="Demo", description="", difficulty="easy",
            duration_min=10, competencies=[], topology_file="demo/topo.yml",
            grader_module="grader_demo",
        )

    orig_get_lab = main._get_lab
    orig_destroy = main.destroy_lab
    orig_prepare = main._prepare_topology
    orig_remove = main._remove_clean_copy
    orig_run = subprocess.run

    # Stub the lab lookup so have_lab is exactly what we asked for.
    main._get_lab = lambda lab_id: (lab if have_lab else None)

    def fake_destroy(_lab, _sid):
        if destroy_raises:
            raise RuntimeError("containerlab destroy exited 1: teardown blew up")

    main.destroy_lab = fake_destroy
    # _prepare_topology / _remove_clean_copy only touch the filesystem; neutralise them.
    main._prepare_topology = lambda l, s: (Path("/tmp/none"), "x")
    main._remove_clean_copy = lambda *a, **k: None

    def fake_run(cmd, *a, **k):
        class R:
            returncode = docker_rm_rc
            stdout = ""
            stderr = "" if docker_rm_rc == 0 else "Error: No such container"

        # The no-lab path shells out to `docker rm -f`; answer with docker_rm_rc.
        return R()

    subprocess.run = fake_run

    raised = None
    status = None
    try:
        try:
            import contextlib
            import io

            # stop_session prints the traceback of the refusal it surfaces; that is the product's
            # behaviour, not ours to grade -- swallow it so the witness output stays readable.
            with contextlib.redirect_stderr(io.StringIO()):
                out = main.stop_session(sid)
            status = out.get("status") if isinstance(out, dict) else out
        except main.HTTPException as e:
            raised = e
    finally:
        main._get_lab = orig_get_lab
        main.destroy_lab = orig_destroy
        main._prepare_topology = orig_prepare
        main._remove_clean_copy = orig_remove
        subprocess.run = orig_run

    present = sid in main.SESSIONS
    _reset(main)
    return raised, present, status


def main() -> int:
    import main as app  # noqa: E402  -- backend/main.py

    # Row 1: destroy fails -> 500, session stays (retryable). THE defect class.
    raised, present, status = run_case(app, "destroy-raises", have_lab=True, destroy_raises=True)
    ok = (
        isinstance(raised, app.HTTPException)
        and raised.status_code == 500
        and present is True
        and status is None
    )
    detail = (
        "exc=%s code=%s session_present=%s status=%r"
        % (type(raised).__name__, getattr(raised, "status_code", None), present, status)
    )
    check("destroy-raises -> 500, session kept (retryable)", ok, detail)

    # The 500 detail must tell the student the containers may still be running (not a silent error).
    if isinstance(raised, app.HTTPException):
        msg = (raised.detail or "").lower()
        has_advice = "could not be torn down" in msg and "still be running" in msg and "end lab" in msg
    else:
        has_advice = False
    check("destroy-raises -> 500 detail names the leak + remedy", has_advice,
          ("detail=%r" % (getattr(raised, "detail", None),))[:120])

    # Row 2: no lab definition AND docker rm fails -> must still refuse, session stays.
    raised2, present2, status2 = run_case(
        app, "no-lab-rm-fails", have_lab=False, destroy_raises=False, docker_rm_rc=1
    )
    ok2 = (
        isinstance(raised2, app.HTTPException)
        and raised2.status_code == 500
        and present2 is True
        and status2 is None
    )
    detail2 = (
        "exc=%s code=%s session_present=%s status=%r"
        % (type(raised2).__name__, getattr(raised2, "status_code", None), present2, status2)
    )
    check("no-lab + docker-rm-fails -> 500, session kept", ok2, detail2)

    # Row 3 (control): destroy succeeds -> destroyed, session popped.
    raised3, present3, status3 = run_case(app, "destroy-ok", have_lab=True, destroy_raises=False)
    ok3 = raised3 is None and status3 == "destroyed" and present3 is False
    detail3 = "exc=%s status=%r session_present=%s" % (
        type(raised3).__name__, status3, present3
    )
    check("destroy-ok -> destroyed, session popped", ok3, detail3)

    # Row 4 (control): no lab, docker rm succeeds -> destroyed via name-based path, session popped.
    raised4, present4, status4 = run_case(
        app, "no-lab-rm-ok", have_lab=False, destroy_raises=False, docker_rm_rc=0
    )
    ok4 = raised4 is None and status4 == "destroyed" and present4 is False
    detail4 = "exc=%s status=%r session_present=%s" % (
        type(raised4).__name__, status4, present4
    )
    check("no-lab + docker-rm-ok -> destroyed, session popped", ok4, detail4)

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
