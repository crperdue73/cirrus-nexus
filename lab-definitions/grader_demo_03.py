"""
AEGIS — DEMO Lab 03 Grader (REAL SWITCH): VLAN Segmentation on a Nokia SR Linux Switch
Lab: Demo 3 — VLAN Segmentation on a Real Switch (SR Linux) 🖥️🔀🖥️🖥️🔀🖥️

Pass condition:
  - all four hosts addressed in 10.0.0.0/24 (pc-a .1, pc-b .2, pc-c .3, pc-d .4);
    pc-a and pc-b are VLAN 10, pc-c and pc-d are VLAN 20 (enforced by the switch commit).
  - pc-a can ping pc-b and pc-c can ping pc-d (intra-VLAN reachability).
  - Cross-VLAN traffic is BLOCKED: pc-a cannot reach pc-c, and pc-c cannot reach pc-a.
  - sw1 is a REAL SR Linux switch carrying bridge-domain vlan10 and vlan20.

Design rules (inherited from the hardened demo-01 grader):
  - NO fallback grading. If a check cannot run, it REFUSES (status="refused"), and a
    refusal is never a verdict about the student's configuration.
  - A MISSING link (eth1 gone because a peer/switch stopped) is a refusal, not "wrong config".
  - Prefix length MATTERS: a wrong mask must not be credited.
  - The switch check reads identity from the containerlab kind label AND from sr_cli, so a
    Linux-PC fake cannot pass.

Grading model (per node):
  pc-a : 10.0.0.1/24 up AND can ping pc-b (10.0.0.2) AND CANNOT ping pc-c (10.0.0.3)
  pc-b : 10.0.0.2/24 up
  pc-c : 10.0.0.3/24 up AND can ping pc-d (10.0.0.4) AND CANNOT ping pc-a (10.0.0.1)
  pc-d : 10.0.0.4/24 up
  sw1  : REAL SR Linux switch with network-instance vlan10 and vlan20 both enabled

All four hosts sit in the SAME subnet (10.0.0.0/24) so the cross-VLAN 'must not reach'
check is real: on a flat switch pc-a would ping pc-c; only VLAN segmentation blocks it.
"""

import json
import subprocess
import time


EXPECTED = {
    "pc-a": {"ip": "10.0.0.1", "dev": "eth1"},
    "pc-b": {"ip": "10.0.0.2", "dev": "eth1"},
    "pc-c": {"ip": "10.0.0.3", "dev": "eth1"},
    "pc-d": {"ip": "10.0.0.4", "dev": "eth1"},
}

# node -> (positive ping targets, negative ping targets)
PINGS = {
    "pc-a": {"must_reach": ["10.0.0.2"], "must_not_reach": ["10.0.0.3"]},
    "pc-c": {"must_reach": ["10.0.0.4"], "must_not_reach": ["10.0.0.1"]},
}

SWITCH_VLAN_NETS = ["vlan10", "vlan20"]
# Expected access-port membership per VLAN (e1-1/e1-2 -> vlan10, e1-3/e1-4 -> vlan20).
# A switch that merely NAMES the VLANs but has a port in the wrong bridge-domain is
# misconfigured: the VLANs would not be isolated and the lab's whole point is false.
SWITCH_VLAN_PORTS = {
    "vlan10": ["ethernet-1/1.0", "ethernet-1/2.0"],
    "vlan20": ["ethernet-1/3.0", "ethernet-1/4.0"],
}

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
    """True if `container` itself is not running, so NOTHING can be read from it.

    Measured 2026-12-16 (Selina): a stopped host was reported as "eth1 does not exist on
    this node -- its link is gone (a switch or peer was stopped, or the lab was torn
    down)" -- the link-gone story. That is the wrong story: the whole node is stopped,
    and the honest refusal is "the node is not running". `docker exec true` is the
    question; a stopped container answers "is not running" / "no such container".

    The switch path already had this refusal (`_switch_not_examinable`); the Linux
    hosts and the FRR router did not.
    """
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
    """A refused grade whose reason is that the NODE is stopped, not its link."""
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


# A miss is not isolation. The same grade-too-soon race that made a positive
# probe read a false FAIL (see _ping_from) makes a NEGATIVE probe read a false
# PASS: a target that is supposed to be unreachable (other VLAN) answers late,
# the one-shot miss reports "correctly isolated" for a flat L2 the student never
# segmented. Measured by the 2026-12-09 sweep's same failure mode; added
# 2026-12-21. A negative verdict therefore re-probes a missing answer until the
# isolation answer settles (bounded), and if the target answers at any point
# the isolation is FALSE -- a control that comes up late cannot pass.
ISO_ATTEMPTS = 3
ISO_SETTLE_SECONDS = 2.0


def _ping_isolated(container, target):
    """(isolated, output) for a MUST-NOT-REACH target -- a miss is re-probed, not a verdict.

    `_ping_from` retries a FAIL because a miss can be a not-yet-ready host. A
    negative reachability check asks the same link the opposite question: a miss
    is the PASS, and a transient miss is then a FALSE PASS. So the negative probe
    settles: it must miss ISO_ATTEMPTS times with ISO_SETTLE_SECONDS between
    before it reports isolation; any single answer is a measured hit and returns
    False immediately. A genuinely isolated target misses every try and is
    isolated; a target that answers -- even late -- fails.

    The positive probe is NOT reused here on purpose: its retry would turn a
    late answer into a positive verdict, which is the wrong direction for this
    check.
    """
    out = ""
    for attempt in range(ISO_ATTEMPTS):
        hit, out = _ping_from_one(container, target)
        if hit:
            return False, (out or "")
        if attempt + 1 < ISO_ATTEMPTS:
            time.sleep(ISO_SETTLE_SECONDS)
    return True, (out or "")


def _ping_from_one(container, target):
    """One `ping` exec -- the un-retried probe the negative check settles around."""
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
# Added 2026-12-22 (RUN 261): the reads below run sr_cli ONCE. A grade that lands a
# few seconds after deploy can read the switch before SR Linux has finished
# applying its network-instances -- the same grade-too-soon window RUN 256/257/259/260
# closed for the ping, isolation, route and demo-01 switch reads.  Only an UNREADABLE
# (empty) answer is retried; a read answer is a verdict and returns immediately.
SRL_READ_ATTEMPTS = 3
SRL_READ_SETTLE_SECONDS = 2.0


def _srl_read(container, cmd):
    """Run one sr_cli read, retrying ONLY an empty/unreadable answer.

    Returns (rc, out, err).  Stops the first time the switch answers with output or
    the container is not examinable (None is returned in `err` by the caller's probe);
    bounded by SRL_READ_ATTEMPTS with SRL_READ_SETTLE_SECONDS between tries.
    """
    out, err, rc = "", "", 0
    for attempt in range(SRL_READ_ATTEMPTS):
        rc, out, err = _exec(container, cmd)
        if rc == 127 or out:
            return rc, out, err
        if _switch_not_examinable(container):
            return rc, out, err
        if attempt + 1 < SRL_READ_ATTEMPTS:
            time.sleep(SRL_READ_SETTLE_SECONDS)
    return rc, out, err


def _srl_vlans_ok(container):
    """True if `container` is a REAL SR Linux switch with both VLAN network-instances enabled.
    ok is None when the switch could not be examined at all."""
    kind = _container_kind(container)
    if kind is None:
        return None, ("could not read the node kind of %s \u2014 the inspect got no "
                      "answer, so this is not a verdict about your configuration." % container)
    if kind != "nokia_srlinux":
        if _switch_not_examinable(container):
            return None, "the container for this switch does not exist or is not running"
        return False, f"not a real SR Linux switch (clab-node-kind={kind or 'absent'})"
    rc, out, err = _srl_read(container, "sr_cli 'show network-instance summary' 2>&1")
    if rc == 127:
        return False, "sr_cli not available \u2014 node is not an SR Linux switch"
    if not out:
        if _switch_not_examinable(container):
            return None, (err or "no output from sr_cli").strip()
        return False, f"no output from sr_cli: {err}"
    if "sr_cli: not found" in out or "command not found" in out:
        return False, "sr_cli not available \u2014 node is not an SR Linux switch"
    missing = [v for v in SWITCH_VLAN_NETS if v not in out]
    if missing:
        return False, f"missing network-instance(s): {', '.join(missing)}"
    # Verify port membership, not just the VLAN names: a port bound to the wrong
    # bridge-domain breaks the isolation and must not be credited.
    import json as _json
    for vlan, want in SWITCH_VLAN_PORTS.items():
        rc2, out2, err2 = _srl_read(
            container,
            "sr_cli --output-format json 'show network-instance %s interfaces' 2>&1" % vlan)
        if rc2 == 127:
            return False, "sr_cli not available \u2014 node is not an SR Linux switch"
        if not out2:
            if _switch_not_examinable(container):
                return None, (err2 or "no output from sr_cli").strip()
            return False, "no output from sr_cli: %s" % err2
        try:
            blob = _json.loads(out2)
            entries = blob.get("Network Interfaces", []) if isinstance(blob, dict) else []
            got = [e.get("Interface") for e in entries if isinstance(e, dict)]
        except Exception:
            got = [line.strip() for line in out2.splitlines()]
        missing_ports = [p for p in want if p not in got]
        extra_ports = [p for p in got if p.startswith("ethernet-1/") and p not in want]
        if missing_ports or extra_ports:
            detail = []
            if missing_ports:
                detail.append("%s missing port(s): %s" % (vlan, ", ".join(missing_ports)))
            if extra_ports:
                detail.append("%s has wrong port(s): %s" % (vlan, ", ".join(extra_ports)))
            return False, "VLAN port membership is wrong \u2014 " + "; ".join(detail)
    return True, "SR Linux switch carries bridge-domains vlan10 and vlan20 with correct port membership"


def _srl_vlan_mac_isolation_ok(container):
    """Switch-side isolation evidence: each VLAN's bridge table learns only its own ports.

    Why this exists (added 2026-12-16): the port-membership check above verifies NAMES
    and MEMBERSHIP but not that the switch's forwarding table is actually segregated.
    A mac-vrf with a stray static-mac binding, or a mac-table that has leaked a MAC
    across VLANs, would not be caught by membership alone. The host-side ping check
    is the real proof; this is the switch's own account of the same fact.

    SR Linux: `show network-instance <ni> bridge-table mac-table all` -> JSON has
    Network[0]['Mac table'][*] with Address/Destination/Type. Any entry whose
    Destination is an ethernet-1/x.y port outside the VLAN's expected set is a
    leak. Returns (ok, detail) or (None, detail) when the table could not be read.
    """
    import json as _json
    for vlan, want in SWITCH_VLAN_PORTS.items():
        rc, out, err = _srl_read(
            container,
            "sr_cli --output-format json 'show network-instance %s bridge-table mac-table all' 2>&1" % vlan)
        if rc == 127:
            return False, "sr_cli not available \u2014 node is not an SR Linux switch"
        if not out:
            if _switch_not_examinable(container):
                return None, (err or "no output from sr_cli").strip()
            return False, "no output from sr_cli: %s" % err
        try:
            blob = _json.loads(out)
            nets = blob.get("Network", []) if isinstance(blob, dict) else []
            entries = []
            for n in nets:
                entries.extend(n.get("Mac table", []) or [])
        except Exception:
            return None, "mac-table output was not parseable JSON"
        bad = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            dest = e.get("Destination", "")
            if dest.startswith("ethernet-1/") and dest not in want:
                bad.append("%s on %s (%s)" % (e.get("Address", "?"), dest, e.get("Type", "?")))
        if bad:
            return False, ("%s mac-table has entries on ports outside its VLAN: %s"
                           % (vlan, ", ".join(bad)))
        # A mac-vrf with an IRB or a static-mac is not by itself wrong, but a
        # static-mac is an explicit binding the student did not need; report it as
        # a leak only when it points outside the VLAN (handled above).
    return True, "mac-tables are VLAN-local (no cross-VLAN port entries)"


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

    if node == "sw1":
        ok, detail = _srl_vlans_ok(container)
        if ok is None:
            return _refuse_switch_unreadable(node, detail)
        if not ok:
            return {
                "passed": False,
                "score": 0.0,
                "feedback": [
                    f"\u274c {node}: expected real switch with vlan10 + vlan20 \u2014 {detail}"
                ],
                "competencies": [],
            }
        iso_ok, iso_detail = _srl_vlan_mac_isolation_ok(container)
        if iso_ok is None:
            return _refuse_switch_unreadable(node, iso_detail)
        if not iso_ok:
            return {
                "passed": False,
                "score": 0.0,
                "feedback": [
                    f"\u274c {node}: {iso_detail}"
                ],
                "competencies": [],
            }
        return {
            "passed": True,
            "score": 1.0,
            "feedback": [
                f"\u2705 {node}: real SR Linux switch, {detail}; {iso_detail}"
            ],
            "competencies": ["VLANs / bridge-domains on a real switch"],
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
        # Nodes with ping checks (pc-a, pc-c) carry 0.4 for the address; address-only
        # nodes (pc-b, pc-d) carry their full 1.0 (a correct pc-b must not read as half done).
        score += 0.4 if node in PINGS else 1.0
    else:
        feedback.append(f"\u274c {node}: expected {spec['ip']}/24 on {spec['dev']} \u2014 {detail}")

    passed = ok
    # What was actually MEASURED, so a competency is credited only if its check ran
    # and passed. Measured 2026-12-16 (Selina): a pc-a with the WRONG address
    # (10.0.0.99) and both pings failing scored 0.2 and still read
    # "Competencies Earned: VLANs and bridge-domains / Ping verification / L2
    # segmentation" -- the badge showed under a red "Not yet". A negative-ping
    # "isolation" check only measures anything when the host is addressed so it
    # could reach anything at all; crediting it from an unconfigured host claims a
    # reading nobody took.
    reach_measured = reach_ok = reach_total = 0
    iso_measured = iso_ok = False

    if node in PINGS:
        p = PINGS[node]
        reach_total = len(p["must_reach"])
        reach_ok = 0
        for target in p["must_reach"]:
            good, _ = _ping_from(container, target)
            if good:
                feedback.append(f"\u2705 {node} can ping {target} (same VLAN)")
                reach_ok += 1
            else:
                feedback.append(f"\u274c {node} cannot ping {target} (same VLAN \u2014 should reply)")
        reach_measured = reach_total
        # positive reachability = 0.4
        score += 0.4 * (reach_ok / reach_total) if reach_total else 0
        # negative reachability (isolation) = 0.2; must NOT reach the other VLAN.
        # A negative result only means something when the host got its address:
        # an unaddressed host cannot reach anything (so "isolation" reads as
        # "correct" for the wrong reason -- same defect class as 2026-09-28).
        iso_measured = bool(ok)
        iso_ok = False
        if iso_measured:
            iso_ok = True
            for target in p["must_not_reach"]:
                isolated, _ = _ping_isolated(container, target)
                if not isolated:
                    feedback.append(f"\u274c {node} CAN reach {target} \u2014 the VLANs are NOT "
                                    f"isolated (same subnet + shared switch = flat L2)")
                    iso_ok = False
                else:
                    feedback.append(f"\u2705 {node} cannot reach {target} (other VLAN \u2014 correctly "
                                    f"isolated)")
            if iso_ok:
                score += 0.2
        else:
            for target in p["must_not_reach"]:
                feedback.append(f"\u26a0\ufe0f {node}: isolation not measured \u2014 no address on "
                                f"{spec['dev']}, so a failed ping to {target} proves nothing "
                                f"about the VLANs.")
        passed = ok and reach_ok == reach_total and iso_ok

    if node in PINGS:
        # Credited only what was measured and right.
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
    """Lab-level verdict for demo-03.

    `known` (RUN 258): {node: result} already graded by the caller, so a node is
    not graded a second time in the same submit.
    """
    known = known or {}
    results = {}
    for node in ["pc-a", "pc-b", "pc-c", "pc-d", "sw1"]:
        results[node] = known[node] if node in known else grade(session, node)
    # Lab passes when both VLANs work internally AND cross-VLAN is blocked AND switch is real.
    lab_passed = (
        results["pc-a"]["passed"]
        and results["pc-b"]["passed"]
        and results["pc-c"]["passed"]
        and results["pc-d"]["passed"]
        and results["sw1"]["passed"]
    )
    refused = [n for n, r in results.items() if r.get("status") == "refused"]
    if refused:
        summary = ("Demo lab 3 could not be graded \u2014 %s could not be examined, so nothing "
                   "here is a verdict about your configuration. Restart the lab (End Lab, then "
                   "Start Lab) and reconfigure." % ", ".join(sorted(refused)))
    else:
        summary = (
            "Demo lab 3 PASSES \u2014 VLAN 10 and VLAN 20 each work internally and are isolated "
            "from each other, on a real switch."
            if lab_passed
            else "Demo lab 3 is not yet complete \u2014 see per-node feedback."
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
