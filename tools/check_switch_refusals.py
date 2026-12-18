#!/usr/bin/env python3
"""Witness: an SR Linux switch that cannot be examined must be REFUSED, never scored.

WHY THIS EXISTS
===============
`tools/check_grader_refusals.py` witnessed demo-01's switch refusal. Demo-02 and demo-03
carry the same `_srl_irb_ok` / `_srl_vlans_ok` shape (kind gate -> exec -> empty-output
fallback), each with its own copy of the "is the container even examinable" probe. Coverage
of one lab pinned one copy. A regression in demo-02's copy (e.g. dropping the
`_switch_not_examinable` fallback when the kind label is still readable but the container is
stopped) ships green.

Demo-04 (trunking, added 2026-12-17) is a THIRD copy of that shape with a different read:
`_trunk_ok` runs `_container_kind` -> `_sr_json(show interface ethernet-1/5)` and answers
`(None, detail)` when the switch cannot be examined, `(False, ...)` when it can. Nothing
witnessed it. Its own rows are below (`witness_demo_04`), reading `sw1` (the trunk path).

Demo-04 was written to the same contract but has a separate defect class that is NOT a
refusal at all: e1-5 on the shipped switch is admin-UP and in NO VLAN, so a config that is
merely missing the trunk must be a verdict, not a refusal. That is the RUNNING-wrong control
row here — its output is a real `show interface` object with no vlan-10/vlan-20
subinterfaces, which is exactly what the shipped cfg produces.

WHAT THIS CHECKS
================
For demo-02 (sw1 irb0 10.0.1.254) and demo-03 (sw1 vlan10 + vlan20) it asserts the *shape*
of the verdict across the states the switch can be in:

  examinable but unlabelled/non-SRL -> passed False, NO "refused", feedback says not a real
                                       SR Linux switch        (a real, honest verdict)
  labelled SRL + STOPPED            -> passed False, status "refused", names the lab not the
                                       student                         (the defect class)
  labelled SRL + GONE (ABSENT)      -> passed False, status "refused"
  labelled SRL + RUNNING, WRONG     -> passed False, NO "refused", a configuration verdict
  labelled SRL + RUNNING, CORRECT   -> passed True                    (control: not blanket-refuse)

The RUNNING-CORRECT and RUNNING-WRONG rows are the controls that matter: they prove the
checker still grades a live switch instead of turning every non-pass into a refusal.

For demo-04 the correct row is a `show interface ethernet-1/5` JSON object carrying BOTH
tagged subinterfaces (vlan-id 10 -> vlan10, vlan-id 20 -> vlan20, both up, both bridged);
the wrong row is the shipped-cfg answer: e1-5 present, no tagged subinterfaces at all.

How the states are produced WITHOUT docker: both graders call `subprocess.run` for every
host-side read (docker exec / docker inspect). This script swaps `subprocess.run` for a stub
that answers as docker would in each state, then restores it. No container is touched; no
image is needed. Graders are imported from `lab-definitions/`, the same files the app loads.

Usage:  python3 tools/check_switch_refusals.py        # rc=0 when every assertion holds
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lab-definitions"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


# ---------------------------------------------------------------------------
# Fake docker: answer as `docker inspect` / `docker exec` would per state.
# ---------------------------------------------------------------------------

SRCLI_IRB_OK = """\
irb0 is up
  | 10.0.1.254/24 |        | up      |
    irb0.0 is up
"""

SRCLI_VLANS_OK = """\
network-instance summary
  default   default   ok
  vlan10    default   ok
  vlan20    default   ok
"""

# The kind label a node carries while stopped/running. Containerlab keeps it on a stopped
# container, which is exactly why the kind gate alone cannot stand in for "is it running".
KIND_SRL = "nokia_srlinux"
KIND_LINUX = "linux"

_STOPPED_BLOB = "Error response from daemon: container abc is not running"
_GONE_BLOB = "Error response from daemon: No such container: abc"


class _Result:
    def __init__(self, rc: int, out: str = "", err: str = ""):
        self.returncode, self.stdout, self.stderr = rc, out, err


# The 2026-12-14 graders read PORT MEMBERSHIP as a second sr_cli call:
#   demo-02: sr_cli --output-format json 'show network-instance mac-vrf-1 interfaces'
#   demo-03: sr_cli --output-format json 'show network-instance vlan10|vlan20 interfaces'
# The stub below answers those with the shipped-cfg topology (assets/sw1.cfg,
# sw2.cfg): demo-02's mac-vrf-1 binds e1-1.0/e1-2.0/irb0.0 plus the unused e1-3.0
# (inert per the grader); demo-03's vlan10 = e1-1.0/e1-2.0, vlan20 = e1-3.0/e1-4.0.
_JSON_INTERFACES = {
    "mac-vrf-1": ["ethernet-1/1.0", "ethernet-1/2.0", "irb0.0", "ethernet-1/3.0"],
    "vlan10": ["ethernet-1/1.0", "ethernet-1/2.0"],
    "vlan20": ["ethernet-1/3.0", "ethernet-1/4.0"],
}


# demo-04 reads the TRUNK, not a network-instance summary:
#   sr_cli --output-format json 'show interface ethernet-1/5'
# Correct = both tagged subinterfaces present, up, bridged, bound to vlan10/vlan20.
_SRL_TRUNK_OK = {
    "interfaces": [{
        "name": "ethernet-1/5",
        "subinterfaces": [
            {"index": 10, "encapsulation": "vlan-id 10", "oper-state": "up",
             "interface type": "bridged",
             "network-instance": [{"name": "vlan10"}]},
            {"index": 20, "encapsulation": "vlan-id 20", "oper-state": "up",
             "interface type": "bridged",
             "network-instance": [{"name": "vlan20"}]},
        ],
    }]
}

# Shipped cfg (assets/sw1.cfg): e1-5 is admin up and in no VLAN, so no subinterfaces.
_SRL_TRUNK_WRONG = {"interfaces": [{"name": "ethernet-1/5", "subinterfaces": []}]}


def _json_interfaces_for(joined: str) -> str | None:
    """Return the stubbed `show network-instance <ni> interfaces` JSON, or None."""
    import json as _json
    for ni, ports in _JSON_INTERFACES.items():
        if "show network-instance %s interfaces" % ni in joined:
            return _json.dumps({
                "Network Interfaces": [{"Interface": p} for p in ports]
            })
    return None


# demo-03 also reads the mac-table (added 2026-12-16):
#   sr_cli --output-format json 'show network-instance <vlan> bridge-table mac-table all'
# A correctly configured switch has no cross-VLAN port entries in its mac-tables.
_MAC_TABLE_EMPTY = '{"Network": [{"Mac table": []}]}'


def _mac_table_for(joined: str) -> str | None:
    """Return the stubbed mac-table JSON for a VLAN read, or None."""
    if "bridge-table mac-table all" in joined:
        return _MAC_TABLE_EMPTY
    return None


def make_stub(kind: str, state: str, show_output: str | None):
    """Return a `subprocess.run` replacement for one switch state.

    kind: label reported by `docker inspect` ("nokia_srlinux", "linux", "" for absent/labelled-gone).
    state: "running" | "stopped" | "gone".
    show_output: stdout the `sr_cli 'show ...'` read returns when the node is running.
    """
    def stub(cmd, *args, **kwargs):
        is_inspect = len(cmd) >= 2 and cmd[0] == "docker" and cmd[1] == "inspect"
        if is_inspect:
            if state == "gone":
                return _Result(1, "", _GONE_BLOB)
            return _Result(0, kind, "")
        # docker exec ...
        if cmd[:2] != ["docker", "exec"]:
            # anything unexpected -> behave like a missing binary so a real bug is visible
            return _Result(127, "", "stub: unexpected command %r" % (cmd,))
        if state == "gone":
            return _Result(1, "", _GONE_BLOB)
        if state == "stopped":
            return _Result(1, "", _STOPPED_BLOB)
        # running
        joined = " ".join(cmd)
        if joined.endswith(" true"):
            return _Result(0, "", "")
        if "show interface irb0" in joined:
            return _Result(0, show_output if show_output is not None else "", "")
        if "show network-instance summary" in joined:
            return _Result(0, show_output if show_output is not None else "", "")
        if "show interface ethernet-1/5" in joined:
            return _Result(0, show_output if show_output is not None else "", "")
        json_ifaces = _json_interfaces_for(joined)
        if json_ifaces is not None:
            # The wrong-config rows must not accidentally PASS on port membership:
            # they carry a bad IRB/VLAN summary, so the grader never reaches this
            # read. A correct row needs the real membership JSON.
            return _Result(0, json_ifaces, "")
        mac_table = _mac_table_for(joined)
        if mac_table is not None:
            # Reached only after a passing membership read (a wrong config is
            # already a verdict by then), so this answers only for a correct row.
            return _Result(0, mac_table, "")
        return _Result(0, "", "")
    return stub


def run_grade(grader_mod, session_nodes, node):
    return grader_mod.grade({"nodes": session_nodes}, node)


def witness(mod_name: str, show_ok: str, wrong_output: str):
    """Run the five-state matrix against one grader module's switch path."""
    mod = __import__(mod_name)
    container = "clab-lab-sw1"
    orig = subprocess.run

    rows = [
        # (label, kind, state, show_output, expect_passed, expect_refused, feedback_must)
        ("unlabelled-but-examinable", KIND_LINUX, "running", wrong_output,
         False, False, "real SR Linux switch"),
        ("labelled-SRL-STOPPED", KIND_SRL, "stopped", None,
         False, True, "not running"),
        ("labelled-SRL-GONE", KIND_SRL, "gone", None,
         False, True, "not running"),
        ("labelled-SRL-RUNNING-wrong", KIND_SRL, "running", wrong_output,
         False, False, None),
        ("labelled-SRL-RUNNING-correct", KIND_SRL, "running", show_ok,
         True, False, None),
    ]
    for label, kind, state, output, exp_pass, exp_refused, must in rows:
        subprocess.run = make_stub(kind, state, output)
        try:
            res = run_grade(mod, {"sw1": container}, "sw1")
        finally:
            subprocess.run = orig
        got_pass = bool(res.get("passed"))
        got_refused = res.get("status") == "refused"
        blob = " ".join(res.get("feedback") or []).lower()
        ok = got_pass == exp_pass and got_refused == exp_refused
        if must is not None:
            ok = ok and must.lower() in blob
        detail = f"passed={got_pass} refused={got_refused} fb={blob[:90]!r}"
        check(f"{mod_name}/sw1/{label}", ok, detail)


def witness_demo_04():
    """The five-state matrix against demo-04's TRUNK read (sw1).

    Same shape as `witness`, but the grader's success/failure payload is the
    `show interface ethernet-1/5` JSON object, not an irb0 or vlan summary.
    """
    import json as _json
    witness("grader_demo_04", _json.dumps(_SRL_TRUNK_OK), _json.dumps(_SRL_TRUNK_WRONG))


def main() -> int:
    witness("grader_demo_02", SRCLI_IRB_OK, "irb0.0 is down\n  | 10.0.9.9/24 |")
    witness("grader_demo_03", SRCLI_VLANS_OK, "network-instance summary\n  default   default   ok")
    witness_demo_04()

    n_fail = 0
    for ok, name, detail in RESULTS:
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  :: " + detail))
        n_fail += 0 if ok else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
