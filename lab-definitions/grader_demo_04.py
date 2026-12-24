"""
AEGIS — DEMO Lab 04 Grader (REAL SWITCHES): Trunking — Carry Two VLANs Between Two Switches
Lab: Demo 4 — Trunking: Carry Two VLANs Between Two Switches (SR Linux) 🖥️🔀🔀🖥️

Pass condition:
  - pc-a (10.0.10.1), pc-b (10.0.10.2) — VLAN 10
  - pc-c (10.0.20.1), pc-d (10.0.20.2) — VLAN 20
  - pc-a reaches pc-b (same VLAN, across the trunk) and does NOT reach pc-d
  - pc-c reaches pc-d (same VLAN, across the trunk) and does NOT reach pc-b
  - sw1 and sw2 are REAL SR Linux switches and the inter-switch link (e1-5) is a
    TRUNK carrying BOTH VLANs as TAGGED sub-interfaces:
        vlan10 has an e1-5 sub-interface tagged vlan-id 10 and that sub-interface
        is in network-instance vlan10; the same for vlan20/20 on both switches.

Design rules (inherited from the hardened demo-01/02/03 graders):
  - NO fallback grading. If a check cannot run, it REFUSES (status="refused");
    a refusal is never a verdict about the student's configuration.
  - A stopped node / missing link is a REFUSAL, not "wrong config".
  - The switch check reads the switch's own config tree via sr_cli (so a Linux
    fake cannot pass) AND the pings prove the trunk actually carries traffic.
  - Prefix length MATTERS.

Grading model (per node):
  pc-a : 10.0.10.1/24 up AND can ping pc-b (10.0.10.2) AND cannot ping pc-d (10.0.20.2)
  pc-b : 10.0.10.2/24 up
  pc-c : 10.0.20.1/24 up AND can ping pc-d (10.0.20.2) AND cannot ping pc-b (10.0.10.2)
  pc-d : 10.0.20.2/24 up
  sw1  : REAL SR Linux switch, e1-5 trunk carries tagged vlan10 + vlan20 into
         network-instances vlan10/vlan20
  sw2  : the same, on its own side
"""

import json
import subprocess
import time


EXPECTED = {
    "pc-a": {"ip": "10.0.10.1", "dev": "eth1"},
    "pc-b": {"ip": "10.0.10.2", "dev": "eth1"},
    "pc-c": {"ip": "10.0.20.1", "dev": "eth1"},
    "pc-d": {"ip": "10.0.20.2", "dev": "eth1"},
}

# node -> (positive ping targets, negative ping targets)
PINGS = {
    "pc-a": {"must_reach": ["10.0.10.2"], "must_not_reach": ["10.0.20.2"]},
    "pc-c": {"must_reach": ["10.0.20.2"], "must_not_reach": ["10.0.10.2"]},
}

# The trunk: per switch, which VNIs the e1-5 tagged sub-interfaces must feed.
SWITCH_TRUNK = {
    "sw1": {"vlan10": 10, "vlan20": 20},
    "sw2": {"vlan10": 10, "vlan20": 20},
}

TRUNK_PORT = "ethernet-1/5"

ADVICE = (" Re-checking will NOT rebuild the link: restart the lab (End Lab, then Start Lab) "
          "and reconfigure.")


def _exec(container, cmd, timeout=20):
    try:
        r = subprocess.run(
            ["docker", "exec", container, "sh", "-c", cmd],
            capture_output=True, text=True, timeout=timeout,
        )
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except FileNotFoundError:
        return 127, "", "docker not available"


# A link read that could not be READ is retried, a "does not exist" answer is not.
# Added 2026-12-24 (RUN 265): the iface-missing guard was one-shot.  Its
# `rc != 0 or not out` fallback could not tell "the link is really gone" from
# "the read timed out", so a busy daemon at grade time produced the refusal
# "eth1 does not exist on this node — its link is gone (a switch or peer was
# stopped...)" — an assertion about the node built from a read that produced
# NO answer, and one that tells the student to restart a perfectly good lab.
LINK_READ_ATTEMPTS = 3
LINK_READ_SETTLE_SECONDS = 2.0


def _iface_missing(container, dev):
    """True if `dev` is ANSWERED as absent; None if the read could not be made.

    A missing device cannot be caused by misconfiguring it (you cannot delete
    eth1 with `ip`), so it is never a verdict about the student's work — the
    refusal text says so (RUN 179). But an unreadable `ip link show` (rc 124 /
    empty stdout, a busy docker daemon during a deploy) is NOT an answer that
    the device is absent. Same three-state shape as _node_ip_ok: True = the
    answer says absent, False = the link was seen, None = no answer (the
    caller refuses with "could not read", not a claim that the link is gone).
    """
    err = ""
    for attempt in range(LINK_READ_ATTEMPTS):
        rc, out, err = _exec(container, f"ip link show {dev} 2>&1 || true")
        blob = f"{out} {err}".lower()
        if "does not exist" in blob or "can't find device" in blob or "cannot find device" in blob:
            return True
        if rc == 0 and out:
            return False
        if _node_stopped(container):
            return None
        if attempt + 1 < LINK_READ_ATTEMPTS:
            time.sleep(LINK_READ_SETTLE_SECONDS)
    return None


def _node_stopped(container):
    """True if `container` itself is not running, so NOTHING can be read from it."""
    rc, out, err = _exec(container, "true")
    blob = f"{out} {err}".lower()
    if rc == 0:
        return False
    for phrase in ("is not running", "no such container", "container not found",
                   "cannot exec", "is restarting", "is paused", "is dead"):
        if phrase in blob:
            return True
    return False


def _refuse_node_stopped(node, container):
    return {
        "passed": False,
        "score": 0,
        "status": "refused",
        "feedback": [
            f"\u26a0\ufe0f {node}: the node is not running, so it could not be examined "
            f"({container}). This is not a verdict about your configuration \u2014 a stopped "
            f"node accepts no commands and cannot be reconfigured back to life. "
            f"Restart the lab (End Lab, then Start Lab) and reconfigure."
        ],
        "competencies": [],
    }


def _refuse_missing_link(node, detail):
    return {
        "passed": False, "score": 0, "status": "refused",
        "feedback": [f"\u26a0\ufe0f {node}: {detail}"],
        "competencies": [],
    }


# An address read that could not be READ is retried, a measured answer is not.
# Added 2026-12-24 (RUN 264): the last one-shot read of the grade-too-soon family.
NODE_IP_ATTEMPTS = 3
NODE_IP_SETTLE_SECONDS = 2.0

def _node_ip_ok(container, ip, dev, prefixlen=24):
    """True if `ip/prefixlen` is configured on `dev` (linux node).

    Prefix length MATTERS: a wrong mask is a failed verdict, not a pass.
    (Before 2026-09-28 the mask was thrown away with split("/")[0], so a /32
    read as a /24 and scored full credit. A grader may not claim a mask it did
    not verify. Live-caught 2026-09-28, run 49.)

    BusyBox `ip` (the Alpine host image) does NOT support `-j`/JSON, so we try
    JSON first (iproute2 hosts), then fall back to a plain `ip addr show`.

    An address read that could NOT be READ is retried, a measured answer is not.
    (RUN 264, 2026-12-24: the last one-shot read of the grade-too-soon family.
    One `ip addr` read whose exec timed out or came back empty printed
    "could not read eth1 ... : timeout" as a FAILED address check -- a verdict
    about the student built from a read that produced no answer. Same shape as
    _route_ok / _ip_forward_ok / the SR Linux reads: settle, retry, and if it
    is still unreadable return ok=None (a REFUSAL, "not a verdict about your
    configuration") rather than False.)
    """
    # RUN 179: a MISSING interface is not a configuration verdict. Report it as a refusal
    # (the route renders refusals as 409 "Cannot grade") instead of "not found on <dev>".
    if _node_stopped(container):
        return None, "the node is not running"
    missing = _iface_missing(container, dev)
    if missing is None:
        return None, (f"could not read {dev} on {container} \u2014 the link check got no "
                      f"answer. This is not a verdict about your configuration.")
    if missing:
        return None, (f"{dev} does not exist on this node \u2014 its link is gone (a switch or "
                      f"peer was stopped, or the lab was torn down). Nothing can be read from "
                      f"it, so this is not a verdict about your configuration." + ADVICE)
    want = f"{ip}/{prefixlen}"
    err = ""
    for attempt in range(NODE_IP_ATTEMPTS):
        rc, out, err = _exec(container, f"ip -j addr show {dev} 2>/dev/null || true")
        if rc == 0 and out and out.lstrip().startswith(("[", "{")):
            try:
                data = json.loads(out)
            except json.JSONDecodeError:
                data = None
            if data is not None:
                for iface in data:
                    for addr in iface.get("addr_info", []):
                        if addr.get("local") == ip:
                            got = addr.get("prefixlen")
                            if got == prefixlen:
                                return True, f"{dev} has {want}"
                            return False, f"{dev} has {ip}/{got}, expected {want}"
                return False, f"{ip} not found on {dev}"

        # Fallback: plain text output (BusyBox ip). Match the address INCLUDING mask.
        rc, out, err = _exec(container, f"ip addr show {dev} 2>&1 || true")
        if rc == 0 and out:
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0] in ("inet", "inet6"):
                    spec = parts[1]
                    if spec == want:
                        return True, f"{dev} has {want}"
                    if spec.split("/")[0] == ip:
                        return False, f"{dev} has {spec}, expected {want}"
            return False, f"{ip} not found on {dev}"

        # Neither read produced an answer: this is not a verdict. Settle and retry.
        if _node_stopped(container):
            return None, "the node is not running"
        if attempt + 1 < NODE_IP_ATTEMPTS:
            time.sleep(NODE_IP_SETTLE_SECONDS)
    return None, f"could not read {dev} on {container}: {err or 'no output'}"


# A failing ping is retried, a passing one is not: see _ping_from.
PING_ATTEMPTS = 3
PING_SETTLE_SECONDS = 2.0


def _ping_from(container, target):
    """(reachable, output) for `target` from `container` — retried, not a one-shot.

    Measured 2026-12-09 (lab sweep) and root-caused there: a grade that lands a
    few seconds after the lab is deployed could read a MISS on the switch IRB
    while the switch itself graded 1.0 in the same run. The SR Linux IRB and
    its ARP are not ready yet; the student's ping was correct and the grader
    called it a wrong config. The sweep cleared on a retry with a 10s settle.

    So a FAIL is not a verdict after one try: retry a bounded number of times
    with a short settle between. A PASS returns immediately and is unchanged
    — the retry can only turn a false miss into a measured hit, it cannot make
    a dead link answer, so the wrong-config control still fails.

    A stopped/absent container is answered by `_node_ip_ok` before this is
    reached, so a retry here is a retry of a live host, not of a dead one.
    """
    out = ""
    for attempt in range(PING_ATTEMPTS):
        rc, out, err = _exec(container, f"ping -c 2 -W 2 {target}")
        if rc == 0:
            return True, (out or err)
        if attempt + 1 < PING_ATTEMPTS:
            time.sleep(PING_SETTLE_SECONDS)
    return False, (out or "")


# A miss is not isolation — see grader_demo_03._ping_isolated for the measured
# reasoning. For a MUST-NOT-REACH target a miss IS the pass, so a single miss
# during the grade-too-soon window (2026-12-09 sweep) is a false PASS: the host
# has not answered yet, not that the VLAN is segmented. The negative probe
# settles: it must miss ISO_ATTEMPTS times with ISO_SETTLE_SECONDS between
# before reporting isolation; any one answer is a measured hit and is NOT
# isolated. A target with no link yet is caught by the address check before
# this runs, so a retry here is a retry of an addressed host.
ISO_ATTEMPTS = 3
ISO_SETTLE_SECONDS = 2.0


def _ping_isolated(container, target):
    """(isolated, output) for a MUST-NOT-REACH target — a miss is settled, not a verdict."""
    out = ""
    for attempt in range(ISO_ATTEMPTS):
        hit, out = _ping_from_one(container, target)
        if hit:
            return False, (out or "")
        if attempt + 1 < ISO_ATTEMPTS:
            time.sleep(ISO_SETTLE_SECONDS)
    return True, (out or "")


def _ping_from_one(container, target):
    """One `ping` exec — the un-retried probe the negative check settles around."""
    rc, out, err = _exec(container, f"ping -c 2 -W 2 {target}")
    if rc == 0:
        return True, (out or err)
    return False, (out or "")


# A node-kind inspect that could not be READ is retried; an answered kind is not.
# Added 2026-12-24 (RUN 266): `_container_kind` was one-shot and returned "" on ANY
# exception (timeout, docker daemon busy during a deploy).  "" is also what a
# container whose kind label is absent returns, so the caller printed
# "❌ sw1: not a real SR Linux switch (clab-node-kind=absent)" — a failed verdict about
# the student's lab built from an inspect that produced no answer.  Same family as
# _node_ip_ok (RUN 264) and _iface_missing (RUN 265).
KIND_INSPECT_ATTEMPTS = 3
KIND_INSPECT_SETTLE_SECONDS = 2.0


def _container_kind(container):
    """The containerlab node KIND label for `container` (host-side docker inspect).

    Identity, not output. A node's kind is stamped by containerlab at creation and cannot be
    changed from inside the container, so it distinguishes a real SR Linux switch from a plain
    container that merely *prints* switch-like text. (Added 2026-10-02: the switch check was
    output-only and could be satisfied by faking sr_cli output.)

    Returns the kind string, "" when docker ANSWERED (rc 0, label absent — e.g. the
    container is gone: "No such object"), or None when the inspect produced no answer
    at all (timeout / rc != 0 with nothing useful) after KIND_INSPECT_ATTEMPTS reads.
    None means "could not examine the node", never "not a real switch".
    """
    for attempt in range(KIND_INSPECT_ATTEMPTS):
        try:
            r = subprocess.run(
                ["docker", "inspect", "-f", '{{ index .Config.Labels "clab-node-kind" }}', container],
                capture_output=True, text=True, timeout=15,
            )
        except Exception as err:
            out = ""
            rc = 124
            errtext = str(err)
        else:
            out = (r.stdout or "").strip()
            rc = r.returncode
            errtext = (r.stderr or "")
        if rc == 0 and out:
            return out
        blob = (out + " " + errtext).lower()
        if "no such" in blob or "no such object" in blob or "no such container" in blob:
            return ""
        if rc == 0:
            # docker answered; the label is empty / the template matched nothing
            return ""
        if attempt + 1 < KIND_INSPECT_ATTEMPTS:
            time.sleep(KIND_INSPECT_SETTLE_SECONDS)
    return None


def _switch_not_examinable(container):
    rc, out, err = _exec(container, "true")
    blob = f"{out} {err}".lower()
    if rc == 0:
        return False
    for phrase in ("is not running", "no such container", "container not found",
                   "cannot exec", "is restarting", "is paused", "is dead"):
        if phrase in blob:
            return True
    return True


def _refuse_switch_unreadable(node, detail):
    return {
        "passed": False, "score": 0, "status": "refused",
        "feedback": [
            f"\u26a0\ufe0f {node}: the switch is not running, so it could not be examined "
            f"({detail}). This is not a verdict about your configuration \u2014 a stopped "
            f"switch accepts no commands and cannot be reconfigured back to life. "
            f"Restart the lab (End Lab, then Start Lab) and reconfigure."
        ],
        "competencies": [],
    }


# A switch read that has not settled yet is retried, not called a wrong config.
# Added 2026-12-22 (RUN 261): _sr_json runs sr_cli ONCE, so a grade landing a few
# seconds after deploy can read the switch before SR Linux has finished applying
# its config -- the grade-too-soon window RUN 256/257/259/260 closed for the ping,
# isolation, route and demo-01 switch reads.  Only an UNREADABLE (empty) answer is
# retried; a read answer is a verdict and returns immediately.
SRL_READ_ATTEMPTS = 3
SRL_READ_SETTLE_SECONDS = 2.0


def _sr_json(container, query):
    """Run an sr_cli --output-format json query; returns (blob_or_None, detail)."""
    out, err, rc = "", "", 0
    for attempt in range(SRL_READ_ATTEMPTS):
        rc, out, err = _exec(container, "sr_cli --output-format json %s 2>&1" % query)
        if rc == 127 or out:
            break
        if _switch_not_examinable(container):
            break
        if attempt + 1 < SRL_READ_ATTEMPTS:
            time.sleep(SRL_READ_SETTLE_SECONDS)
    if rc == 127:
        return "not_srlinux", "sr_cli not available \u2014 node is not an SR Linux switch"
    if not out:
        if _switch_not_examinable(container):
            return None, (err or "no output from sr_cli").strip()
        return False, f"no output from sr_cli: {err}"
    if "sr_cli: not found" in out or "command not found" in out:
        return "not_srlinux", "sr_cli not available \u2014 node is not an SR Linux switch"
    try:
        return json.loads(out), "ok"
    except Exception:
        return False, f"sr_cli output was not parseable JSON: {out[:120]}"


def _trunk_ok(container, node):
    """True if this switch's e1-5 is a TRUNK carrying both VLANs as tagged traffic.

    Reads the switch's OWN interface state via sr_cli (so a Linux box in the
    middle cannot pass) and requires, for each VLAN:
      - a subinterface on ethernet-1/5 whose encapsulation is `vlan-id <N>`,
      - oper-state up (i.e. vlan-tagging is enabled on the parent, which SR Linux
        refuses to commit without),
      - bridged, and attached to the matching network-instance (vlan10 / vlan20).
    Returns (ok, detail) or (None, detail) when the switch could not be examined.
    """
    kind = _container_kind(container)
    if kind is None:
        return None, ("could not read the node kind of %s \u2014 the inspect got no "
                      "answer, so this is not a verdict about your configuration." % container)
    if kind != "nokia_srlinux":
        if _switch_not_examinable(container):
            return None, "the container for this switch does not exist or is not running"
        return False, f"not a real SR Linux switch (clab-node-kind={kind or 'absent'})"

    blob, detail = _sr_json(container, "'show interface ethernet-1/5'")
    if blob == "not_srlinux":
        return False, detail
    if blob is None:
        return None, detail
    if blob is False:
        return False, detail
    if not isinstance(blob, dict):
        return False, "unexpected interface output"
    ifaces = blob.get("interfaces") or []
    if not ifaces:
        return False, "the switch listed no ethernet-1/5 interface"
    iface = ifaces[0]
    subs = iface.get("subinterfaces") or []

    wants = SWITCH_TRUNK.get(node, {})
    missing = []
    for vni, tag in wants.items():
        want_encap = "vlan-id %d" % tag
        match = None
        for s in subs:
            if not isinstance(s, dict):
                continue
            if s.get("encapsulation") != want_encap:
                continue
            match = s
            break
        if match is None:
            missing.append(f"no subinterface on ethernet-1/5 encapsulated {want_encap} "
                           f"(is the port a trunk, and is vlan-tagging enabled on it?)")
            continue
        if match.get("oper-state") != "up":
            missing.append(f"ethernet-1/5.{tag} is {match.get('oper-state')} (subinterface down)")
            continue
        if match.get("interface type") != "bridged":
            missing.append(f"ethernet-1/5.{tag} is not a bridged subinterface "
                           f"(type={match.get('interface type')})")
            continue
        nis = [n.get("name") for n in (match.get("network-instance") or [])
               if isinstance(n, dict)]
        if vni not in nis:
            missing.append(f"ethernet-1/5.{tag} is not bound to network-instance {vni} "
                           f"(bound to: {', '.join(nis) or 'nothing'})")

    if missing:
        return False, "; ".join(missing)
    return True, ("ethernet-1/5 is a trunk: tagged subinterfaces for vlan 10 and vlan 20, "
                  "both up and bound to network-instances vlan10 / vlan20")


def grade(session, node):
    nodes = session.get("nodes", {})
    container = nodes.get(node)

    if not container:
        # A node the session has no record of was NOT examined. Saying passed=False with a
        # verdict-shaped line makes a lost node read as a wrong configuration (RUN 251).
        return {
            "passed": False, "score": 0,
            "status": "refused",
            "feedback": [
                f"\u26a0\ufe0f {node}: this node is not in the session, so it could not be "
                f"examined \u2014 this is not a verdict about your configuration. A node "
                f"missing from the registry means the lab lost a container partway through; "
                f"restart the lab (End Lab, then Start Lab) and reconfigure."
            ],
            "competencies": [],
        }

    if node in ("sw1", "sw2"):
        ok, detail = _trunk_ok(container, node)
        if ok is None:
            return _refuse_switch_unreadable(node, detail)
        if not ok:
            return {
                "passed": False,
                "score": 0.0,
                "feedback": [
                    f"\u274c {node}: expected a trunk on {TRUNK_PORT} carrying both VLANs "
                    f"\u2014 {detail}"
                ],
                "competencies": [],
            }
        return {
            "passed": True,
            "score": 1.0,
            "feedback": [f"\u2705 {node}: real SR Linux switch, {detail}"],
            "competencies": ["802.1Q tagging and trunk sub-interfaces",
                             "Trunking between two switches (both ends configured)"],
        }

    spec = EXPECTED.get(node)
    if not spec:
        # The lab does not define this node, so there is nothing here to examine: it is not a
        # verdict about the student's configuration. Refuse (RUN 252) instead of passed=False.
        return {
            "passed": False, "score": 0,
            "status": "refused",
            "feedback": [
                f"\u26a0\ufe0f {node}: this lab has no node of that name, so there is nothing "
                f"to examine \u2014 this is not a verdict about your configuration."
            ],
            "competencies": [],
        }

    feedback = []
    score = 0.0
    ok, detail = _node_ip_ok(container, spec["ip"], spec["dev"])
    if ok is None:
        if "not running" in detail:
            return _refuse_node_stopped(node, container)
        return _refuse_missing_link(node, detail)

    if ok:
        feedback.append(f"\u2705 {node}: {detail}")
        score += 0.4 if node in PINGS else 1.0
    else:
        feedback.append(f"\u274c {node}: expected {spec['ip']}/24 on {spec['dev']} \u2014 {detail}")

    passed = ok
    reach_measured = reach_ok = reach_total = 0
    iso_measured = iso_ok = False

    if node in PINGS:
        p = PINGS[node]
        reach_total = len(p["must_reach"])
        reach_ok = 0
        for target in p["must_reach"]:
            good, _ = _ping_from(container, target)
            if good:
                feedback.append(f"\u2705 {node} can ping {target} (same VLAN, across the trunk)")
                reach_ok += 1
            else:
                feedback.append(f"\u274c {node} cannot ping {target} (same VLAN across the "
                                f"trunk \u2014 should reply; is the trunk configured on BOTH "
                                f"switches?)")
        reach_measured = reach_total
        score += 0.4 * (reach_ok / reach_total) if reach_total else 0
        iso_measured = bool(ok)
        iso_ok = False
        if iso_measured:
            iso_ok = True
            for target in p["must_not_reach"]:
                isolated, _ = _ping_isolated(container, target)
                if not isolated:
                    feedback.append(f"\u274c {node} CAN reach {target} \u2014 the VLANs are NOT "
                                    f"isolated across the trunk")
                    iso_ok = False
                else:
                    feedback.append(f"\u2705 {node} cannot reach {target} (other VLAN \u2014 "
                                    f"correctly isolated across the trunk)")
            if iso_ok:
                score += 0.2
        else:
            for target in p["must_not_reach"]:
                feedback.append(f"\u26a0\ufe0f {node}: isolation not measured \u2014 no address on "
                                f"{spec['dev']}, so a failed ping to {target} proves nothing "
                                f"about the trunk.")
        passed = ok and reach_ok == reach_total and iso_ok

    if node in PINGS:
        creds = []
        if ok:
            creds.append("IP addressing within a subnet")
        if reach_measured and reach_ok == reach_total:
            creds.append("Ping verification")
        if iso_measured and iso_ok:
            creds.append("L2 segmentation")
    else:
        creds = ["IP addressing within a subnet"] if ok else []

    return {
        "passed": passed,
        "score": round(score, 3),
        "feedback": feedback,
        "competencies": creds,
    }


def grade_all(session, known=None):
    """Lab-level verdict for demo-04.

    `known` (RUN 258): {node: result} already graded by the caller, so a node is
    not graded a second time in the same submit.
    """
    known = known or {}
    results = {}
    for node in ["pc-a", "pc-b", "pc-c", "pc-d", "sw1", "sw2"]:
        results[node] = known[node] if node in known else grade(session, node)
    lab_passed = (
        results["pc-a"]["passed"]
        and results["pc-b"]["passed"]
        and results["pc-c"]["passed"]
        and results["pc-d"]["passed"]
        and results["sw1"]["passed"]
        and results["sw2"]["passed"]
    )
    refused = [n for n, r in results.items() if r.get("status") == "refused"]
    if refused:
        summary = ("Demo lab 4 could not be graded \u2014 %s could not be examined, so nothing "
                   "here is a verdict about your configuration. Restart the lab (End Lab, then "
                   "Start Lab) and reconfigure." % ", ".join(sorted(refused)))
    else:
        summary = (
            "Demo lab 4 PASSES \u2014 the inter-switch link is a trunk carrying VLAN 10 and "
            "VLAN 20, each isolated across the trunk, on real switches."
            if lab_passed
            else "Demo lab 4 is not yet complete \u2014 see per-node feedback."
        )
    return {"passed": lab_passed, "nodes": results, "summary": summary}


if __name__ == "__main__":
    import sys
    s = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    print(json.dumps(grade_all(s), indent=2))


def _self_identifying(fn):
    def _wrapped(session, node):
        res = fn(session, node)
        if isinstance(res, dict):
            res.setdefault("node", node)
        return res
    return _wrapped


grade = _self_identifying(grade)
