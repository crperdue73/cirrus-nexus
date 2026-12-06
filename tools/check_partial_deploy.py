#!/usr/bin/env python3
"""Witness: a start that fails AFTER deploy_lab must not leave a half-built session.

WHY THIS EXISTS
===============
`start_lab` (backend/main.py) deploys containers, resolves the substrate digest, starts a ttyd per
node, and only then registers the session. Any of those can raise after `deploy_lab` already created
containers. Before 2026-10-01 there was NO failure path: a transient digest failure deployed 5
containers, raised, and abandoned them -- running, with no session and no traceback (see
findings/2026-10-01-failed-start-leaks-containers.md). `_teardown_failed_start` fixed that by
destroying the partial deploy. Its two contracts had NO unit:

  1. a failed start registers NO session (so nothing half-built is listable or gradeable), and
  2. it DOES call destroy_lab to reap the containers deploy_lab already created.

Drop the `_teardown_failed_start` call on the failed path, or move the `SESSIONS[session_id] = {...}`
registration ABOVE the digest/ttyd steps, and a broken start leaks containers or lists a half-built
session -- and every other tool stays green.

WHAT THIS CHECKS
================
`deploy_lab` is stubbed; `resolve_runtime_digest`, `start_ttyd_process` and `destroy_lab` are counted
stubs, so no container and no image is touched. `backend/` is imported exactly as the app imports it.

  deploy raises (partial deploy)              -> non-2xx, session NOT registered, destroy called 1x
  deploy ok, digest unresolved                -> non-2xx (500), session NOT registered, destroy 1x
  deploy ok, ttyd start raises                -> non-2xx (500), session NOT registered, destroy 1x
  capability refusal (raises at the top of deploy_lab)  -> 409, session NOT registered
  full healthy start                          -> 2xx, session IS registered (control)

The capability-refusal row is the precision control: a refusal is a 409 (operator-actionable) with no
session, distinct from the 500 server-fault rows. (The best-effort destroy may still fire there, but on
a not-deployed topology that is a harmless no-op.) The healthy row is the control that proves the
checker still starts a lab normally instead of refusing everything.

Usage:  python3 tools/check_partial_deploy.py        # rc=0 when every assertion holds
"""

from __future__ import annotations

import io
import contextlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


def _lab(main):
    return main.LabDef(
        id="demo-lab", name="Demo", description="", difficulty="easy",
        duration_min=10, competencies=[], topology_file="demo/topo.yml",
        grader_module="grader_demo",
    )


def run_case(main, *, deploy_raises=False, digest_empty=False, ttyd_raises=False,
             capability_refusal=False):
    """Drive start_lab with the given controls; return (raised, status_code, session_present, destroys)."""
    main.SESSIONS.clear()
    main.TTYD_PROCS.clear()
    sid_holder = {}

    lab = _lab(main)
    orig = {
        "_get_lab": main._get_lab,
        "deploy_lab": main.deploy_lab,
        "resolve_runtime_digest": main.resolve_runtime_digest,
        "start_ttyd_process": main.start_ttyd_process,
        "destroy_lab": main.destroy_lab,
        "uuid": main.uuid,
        "_capability_refusal": main._capability_refusal,
        "_prepare_topology": main._prepare_topology,
        "_remove_clean_copy": main._remove_clean_copy,
    }

    destroys = {"n": 0}

    main._get_lab = lambda lab_id: lab

    def fake_deploy(_lab, sid):
        sid_holder["sid"] = sid
        if capability_refusal:
            # The real gate lives at the TOP of deploy_lab: refuse before any container is created.
            raise main.CapabilityRefusal("substrate cannot run this lab")
        if deploy_raises:
            raise RuntimeError(
                "ContainerLab deploy did not bring up all nodes within 60s; "
                "missing or not-running: ['sw2']"
            )
        return {"r1": "clab-x-r1-" + sid, "sw2": "clab-x-sw2-" + sid}, []

    main.deploy_lab = fake_deploy

    def fake_digest(_containers):
        return "" if digest_empty else "aegis-less:deadbeefcafe"

    main.resolve_runtime_digest = fake_digest

    def fake_ttyd(port, container):
        if ttyd_raises:
            raise RuntimeError("ttyd failed to bind port %d" % port)
        return {"port": port, "container": container, "url": "http://x:%d" % port, "pid": 1234}

    main.start_ttyd_process = fake_ttyd

    def fake_destroy(_lab, _sid):
        destroys["n"] += 1

    main.destroy_lab = fake_destroy

    # _prepare_topology / _remove_clean_copy touch the filesystem; neutralise them.
    main._prepare_topology = lambda l, s: (Path("/tmp/none"), "uniq")
    main._remove_clean_copy = lambda *a, **k: None

    # Deterministic session id so we can assert registration by id.
    class _U:
        @staticmethod
        def uuid4():
            class _X:
                hex = "abcd1234deadbeef"

            return _X()

    main.uuid = _U

    raised = None
    status_code = None
    try:
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                out = main.start_lab("demo-lab")
            status_code = 200
            sid = out.get("session_id")
        except main.HTTPException as e:
            raised = e
            status_code = e.status_code
            sid = sid_holder.get("sid", "abcd1234")
    finally:
        for k, v in orig.items():
            setattr(main, k, v)

    present = sid in main.SESSIONS if sid else False
    main.SESSIONS.clear()
    main.TTYD_PROCS.clear()
    return raised, status_code, present, destroys["n"]


def main() -> int:
    import main as app  # noqa: E402

    # 1. Partial deploy (raises in deploy_lab) -> non-2xx, no session, destroy called once.
    raised, code, present, destroys = run_case(app, deploy_raises=True)
    ok = code is not None and code >= 400 and present is False and destroys == 1
    check("deploy-raises -> non-2xx, no session, destroy reaps partial deploy", ok,
          "code=%s present=%s destroys=%d" % (code, present, destroys))

    # 2. Deploy ok but digest unresolved -> 500, no session, destroy called once.
    raised, code, present, destroys = run_case(app, digest_empty=True)
    ok = code == 500 and present is False and destroys == 1
    check("digest-unresolved -> 500, no session, containers reaped", ok,
          "code=%s present=%s destroys=%d" % (code, present, destroys))

    # 3. Deploy ok, ttyd start raises -> 500, no session, destroy called once.
    raised, code, present, destroys = run_case(app, ttyd_raises=True)
    ok = code == 500 and present is False and destroys == 1
    check("ttyd-raises -> 500, no session, containers reaped", ok,
          "code=%s present=%s destroys=%d" % (code, present, destroys))

    # 4. Capability refusal (raised at the top of deploy_lab, BEFORE any container) -> 409, no session.
    #    destroy_lab MAY be called by _teardown_failed_start (best-effort, wrapped in try/except pass);
    #    on a non-deployed topology that is a harmless no-op. What matters is the 409 and no session.
    raised, code, present, destroys = run_case(app, capability_refusal=True)
    ok = code == 409 and present is False
    check("capability-refusal -> 409, no session", ok,
          "code=%s present=%s destroys=%d" % (code, present, destroys))

    # 5. Control: a healthy start registers the session.
    raised, code, present, destroys = run_case(app)
    ok = code == 200 and present is True and destroys == 0
    check("healthy-start -> 200, session registered, nothing destroyed", ok,
          "code=%s present=%s destroys=%d" % (code, present, destroys))

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
