#!/usr/bin/env python3
"""Witness: deploy_lab collects the nodes whose startup-config FAILED into its return.

WHY THIS EXISTS
===============
`_apply_srlinux_startup_config` returns a bool (applied vs failed). That bool is
only useful if `deploy_lab` actually reads it: the loop over a lab's startup
configs must append a node's name to `failed_startup_configs` exactly when the
apply returned False, and leave it out when the apply succeeded. `start_lab`
then turns that list into a `degraded` session. If the loop swallows the bool
(`_apply_...(…)` without checking, or appends on success), a real switch-config
failure is silently lost again -- the exact bug the degraded path exists to fix.

This drives the REAL `deploy_lab` with everything around it stubbed -- container
deploy, docker inspect, iproute2 install, topology parsing/prep, capability gate
-- so only the startup-config collection logic is under test. The per-node apply
outcome is controlled by patching `_apply_srlinux_startup_config` to return True
or False. No docker, no container, no real topology file.

WHAT THIS CHECKS (each assertion must hold)
===========================================
  1. one srlinux node, apply returns False -> failed_startup_configs == [that node]
  2. one srlinux node, apply returns True  -> failed_startup_configs == []
  3. two srlinux nodes, apply False for one / True for the other -> only the failing one is named
  4. a non-srlinux node is never named, even if its (skipped) apply would fail -- it never runs
  5. deploy_lab returns a 2-tuple (containers, failed_startup_configs) in every case

Usage:  python3 tools/check_deploy_collects_cfg_failures.py     # rc=0 when every assertion holds
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


class _Proc:
    def __init__(self, returncode=0, stdout=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = ""


def _lab(main):
    return main.LabDef(
        id="demo-lab", name="Demo", description="", difficulty="easy",
        duration_min=10, competencies=[], topology_file="demo/topo.yml",
        grader_module="grader_demo",
    )


def run_case(main, *, nodes, apply_result_map, srlinux_nodes=None):
    """Drive deploy_lab. `nodes` is the ordered node list; `apply_result_map` maps
    node -> True/False for the apply outcome. `srlinux_nodes` (default: all) is the
    set whose docker labels report nokia_srlinux; others skip the apply entirely.
    Returns (containers, failed, ok_tuple)."""
    orig = {k: getattr(main, k) for k in (
        "_capability_refusal", "_parse_topology_nodes", "_prepare_topology",
        "_remove_clean_copy", "_startup_config_paths", "_apply_srlinux_startup_config",
        "subprocess", "time", "LABS_DIR",
    )}

    # Real topology file must exist (deploy_lab checks). Use a temp LABS_DIR.
    tmpdir = Path(tempfile.mkdtemp())
    (tmpdir / "demo").mkdir(parents=True, exist_ok=True)
    (tmpdir / "demo" / "topo.yml").write_text("name: demo\ntopology:\n  nodes: {}\n")
    main.LABS_DIR = tmpdir

    main._capability_refusal = lambda lab: None  # no refusal
    main._parse_topology_nodes = lambda topo: list(nodes)
    main._prepare_topology = lambda lab, sid: (Path("/tmp/none"), "uniq")
    main._remove_clean_copy = lambda *a, **k: None
    # Every node has a startup-config referencing a fake path.
    main._startup_config_paths = lambda topo: {n: "cfg/%s.cfg" % n for n in nodes}

    def fake_apply(container_name, cfg_path):
        # container_name is clab-<uniq>-<node>; recover the node name.
        node = container_name.rsplit("-", 1)[-1]
        return apply_result_map.get(node, True)

    main._apply_srlinux_startup_config = fake_apply

    srlinux_set = set(nodes) if srlinux_nodes is None else set(srlinux_nodes)

    # subprocess.run stand-in: containerlab deploy ok; docker inspect -> running +
    # json labels (nokia_srlinux for srlinux nodes, alpine otherwise); apk/exec -> ok.
    def fake_run(cmd, *a, **k):
        j = " ".join(str(c) for c in cmd)
        if "containerlab" in j and "deploy" in j:
            return _Proc(0, "deployed")
        if "inspect" in j and "State.Status" in j:
            return _Proc(0, "running")
        if "inspect" in j and "Config.Labels" in j:
            # container_name is the 3rd argv element (after docker inspect); the
            # --format template is last, so recover the node from argv[2].
            container = str(cmd[2]) if len(cmd) > 2 else j.rsplit("-", 1)[-1]
            node = container.rsplit("-", 1)[-1]
            kind = "nokia_srlinux" if node in srlinux_set else "linux"
            return _Proc(0, '{"clab-node-kind":"%s"}' % kind)
        return _Proc(0, "")

    main.subprocess = type("S", (), {"run": staticmethod(fake_run),
                                     "TimeoutExpired": __import__("subprocess").TimeoutExpired})()

    # time: make the poll loop succeed immediately (len(containers)==len(nodes) on first pass).
    class _T:
        @staticmethod
        def time():
            return 0.0

        @staticmethod
        def sleep(_s):
            pass
    main.time = _T

    try:
        with contextlib.redirect_stderr(io.StringIO()):
            out = main.deploy_lab(_lab(main), "sid")
    finally:
        for k, v in orig.items():
            setattr(main, k, v)

    is_tuple = isinstance(out, tuple) and len(out) == 2
    if is_tuple:
        containers, failed = out
    else:
        containers, failed = out, None
    return containers, failed, is_tuple


def main() -> int:
    import main as app  # noqa: E402

    # 1. one srlinux node, apply False -> named.
    _c, failed, is_tuple = run_case(app, nodes=["sw1"], apply_result_map={"sw1": False})
    check("apply False -> failed_startup_configs == ['sw1']",
          failed == ["sw1"], "failed=%r" % (failed,))
    check("deploy_lab returns (containers, failed) tuple", is_tuple, "is_tuple=%r" % (is_tuple,))

    # 2. one srlinux node, apply True -> not named.
    _c, failed, _t = run_case(app, nodes=["sw1"], apply_result_map={"sw1": True})
    check("apply True -> failed_startup_configs == []", failed == [], "failed=%r" % (failed,))

    # 3. two nodes, one fails -> only that one named.
    _c, failed, _t = run_case(app, nodes=["sw1", "sw2"],
                              apply_result_map={"sw1": True, "sw2": False})
    check("two nodes, one fails -> only ['sw2']", failed == ["sw2"], "failed=%r" % (failed,))

    # 4. a non-srlinux node (a PC) is never named even if apply_result_map says False:
    #    the loop `continue`s on a non-srlinux label BEFORE applying, so the PC's entry
    #    never runs and cannot be added.
    _c, failed, _t = run_case(app, nodes=["pc1", "sw1"],
                              apply_result_map={"pc1": False, "sw1": False},
                              srlinux_nodes=["sw1"])
    check("non-srlinux node (pc1) never named even if map says fail",
          failed == ["sw1"], "failed=%r" % (failed,))

    n_fail = 0
    for ok_i, name, detail_i in RESULTS:
        print(("PASS " if ok_i else "FAIL ") + name + ("" if ok_i else "  :: " + detail_i))
        n_fail += 0 if ok_i else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
