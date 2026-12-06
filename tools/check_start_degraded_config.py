#!/usr/bin/env python3
"""Witness: a start whose switch startup-config FAILED is registered degraded, not clean-running.

WHY THIS EXISTS
===============
`_apply_srlinux_startup_config` re-applies an SR Linux switch's startup-config,
because containerlab's own apply fails silently on this host (out-of-range
`admin` uid). When that apply fails, the switch container is still UP but boots
with every front-panel port admin-disabled and no irb0 -- a lab graded against it
comes back red for reasons the student did not cause.

Before this change the failure was invisible: `deploy_lab` discarded the apply
result and `start_lab` registered the session `status="running"` with a dead
switch. The student saw a green "ready", opened a terminal, and got a broken
lab; the only trace was a stderr line nobody reads. That is the same class of
lie as a dead ttyd advertised as live.

The fix reuses the existing `degraded` / `degraded_nodes` shape that
`reconcile_sessions` uses for lost nodes: `deploy_lab` returns the names of nodes
whose startup-config failed, and `start_lab` registers the session `degraded`
with those nodes named (and says so in the response message) instead of a clean
`running`.

WHAT THIS CHECKS (each assertion must hold)
===========================================
  1. all configs applied (no failures)      -> 200, session status "running", no degraded_nodes
  2. one switch config failed               -> 200, session status "degraded", degraded_nodes == [that node]
  3. the response body reflects it           -> status "degraded", degraded_nodes named, message mentions
                                                the failed switch and tells the student to reconfigure
  4. two switches failed                    -> degraded_nodes names BOTH (sorted)
  5. a degraded session is still REGISTERED (not torn down): containers kept, destroy NOT called --
     a failed config is not a failed start
  6. the clean path's message is the plain "ready" one (no false alarm on a healthy deploy)

`deploy_lab`, `resolve_runtime_digest`, `start_ttyd_process`, `destroy_lab`,
`_prepare_topology`, `_remove_clean_copy` and `uuid` are stubbed; no docker, no
container, no ttyd, no filesystem writes.

Usage:  python3 tools/check_start_degraded_config.py     # rc=0 when every assertion holds
"""

from __future__ import annotations

import contextlib
import io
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


def run_case(main, *, cfg_failures=()):
    """Drive start_lab with deploy_lab reporting cfg_failures; return (status_code, session, out, destroys)."""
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
        "_prepare_topology": main._prepare_topology,
        "_remove_clean_copy": main._remove_clean_copy,
    }
    destroys = {"n": 0}

    main._get_lab = lambda lab_id: lab

    def fake_deploy(_lab, sid):
        sid_holder["sid"] = sid
        # Two-node lab; deploy_lab returns (containers, failed_startup_configs).
        return ({"r1": "clab-x-r1-" + sid, "sw1": "clab-x-sw1-" + sid,
                 "sw2": "clab-x-sw2-" + sid}, list(cfg_failures))

    main.deploy_lab = fake_deploy
    main.resolve_runtime_digest = lambda _c: "aegis-less:deadbeefcafe"
    main.start_ttyd_process = lambda port, container: {
        "port": port, "container": container, "url": "http://x:%d" % port, "pid": 1234}

    def fake_destroy(_lab, _sid):
        destroys["n"] += 1
    main.destroy_lab = fake_destroy
    main._prepare_topology = lambda l, s: (Path("/tmp/none"), "uniq")
    main._remove_clean_copy = lambda *a, **k: None

    class _U:
        @staticmethod
        def uuid4():
            class _X:
                hex = "abcd1234deadbeef"
            return _X()
    main.uuid = _U

    status_code = None
    out = None
    sid = None
    try:
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                out = main.start_lab("demo-lab")
            status_code = 200
            sid = out.get("session_id")
        except main.HTTPException as e:
            status_code = e.status_code
            sid = sid_holder.get("sid", "abcd1234")
    finally:
        for k, v in orig.items():
            setattr(main, k, v)

    session = main.SESSIONS.get(sid) if sid else None
    main.SESSIONS.clear()
    main.TTYD_PROCS.clear()
    return status_code, session, out, destroys["n"]


def main() -> int:
    import main as app  # noqa: E402

    # 1. clean: no failures -> running, no degraded_nodes.
    code, sess, out, _d = run_case(app, cfg_failures=())
    ok = (code == 200 and sess is not None and sess.get("status") == "running"
          and not sess.get("degraded_nodes"))
    check("clean deploy -> status running, no degraded_nodes", ok,
          "code=%r sess_status=%r deg=%r" % (code, sess.get("status") if sess else None,
                                             sess.get("degraded_nodes") if sess else None))

    # 6. clean message is the plain ready one.
    ok = out is not None and "is ready" in (out.get("message") or "") \
        and "failed" not in (out.get("message") or "").lower()
    check("clean deploy -> plain 'ready' message, no false alarm", ok,
          "msg=%r" % (out.get("message") if out else None,))

    # 2. one switch failed -> degraded, that node named.
    code, sess, out, _d = run_case(app, cfg_failures=("sw1",))
    ok = (code == 200 and sess is not None and sess.get("status") == "degraded"
          and sess.get("degraded_nodes") == ["sw1"])
    check("one config failed -> status degraded, degraded_nodes == ['sw1']", ok,
          "code=%r status=%r deg=%r" % (code, sess.get("status") if sess else None,
                                        sess.get("degraded_nodes") if sess else None))

    # 3. response body reflects it.
    ok = (out is not None and out.get("status") == "degraded"
          and out.get("degraded_nodes") == ["sw1"]
          and "sw1" in (out.get("message") or "")
          and "reconfigure" in (out.get("message") or "").lower())
    check("response body: degraded + names sw1 + tells student to reconfigure", ok,
          "out_status=%r deg=%r msg=%r" % (out.get("status") if out else None,
                                           out.get("degraded_nodes") if out else None,
                                           out.get("message") if out else None))

    # 4. two failed -> both named, sorted.
    code, sess, out, _d = run_case(app, cfg_failures=("sw2", "sw1"))
    ok = sess is not None and sess.get("degraded_nodes") == ["sw1", "sw2"]
    check("two configs failed -> degraded_nodes == ['sw1','sw2'] (sorted)", ok,
          "deg=%r" % (sess.get("degraded_nodes") if sess else None,))

    # 5. degraded session still REGISTERED, containers kept, destroy NOT called.
    code, sess, out, destroys = run_case(app, cfg_failures=("sw1",))
    ok = (sess is not None and sess.get("nodes")
          and destroys == 0 and code == 200)
    check("degraded session is registered, not torn down (destroy not called)", ok,
          "sess=%r nodes=%r destroys=%r code=%r"
          % (bool(sess), bool(sess.get("nodes")) if sess else None, destroys, code))

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
