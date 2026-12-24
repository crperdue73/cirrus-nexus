"""
AEGIS — DEMO Lab 02 Grader: Two Switches and a Router
Lab: Demo 2 — Two Switches and a Router 🖥️🔀📡🔀🖥️

Dad's spec, verbatim:
  "pc-a -> sw1 -> ROUTER -> sw2 -> pc-b. Two real switches, one real router
   between them. This is a CAPABILITY PROBE: we need to know what actually
   deploys and grades before lab packs can be built."

Topology / expected config:
  pc-a : 10.0.1.1/24 on eth1, route 10.0.2.0/24 via 10.0.1.253
  sw1  : REAL switch (SR Linux) — IRB 10.0.1.254/24 (mac-vrf-1 + ip-vrf-1)
  r1   : 10.0.1.253/24 (eth1), 10.0.2.253/24 (eth2), ip_forward=1
  sw2  : REAL switch (SR Linux) — IRB 10.0.2.254/24 (mac-vrf-1 + ip-vrf-1)
  pc-b : 10.0.2.1/24 on eth1, route 10.0.1.0/24 via 10.0.2.253

Grading model (per node):
  pc-a : must have 10.0.1.1/24 up AND reach sw1 IRB (10.0.1.254),
         r1 (10.0.1.253), AND pc-b (10.0.2.1) end-to-end.
  pc-b : must have 10.0.2.1/24 up AND reach pc-a (10.0.1.1) end-to-end.
  sw1  : must be a REAL switch with IRB 10.0.1.254/24 up (sr_cli).
  sw2  : must be a REAL switch with IRB 10.0.2.254/24 up (sr_cli).
  r1   : must have both interfaces addressed and IP forwarding ON.

Design rules:
  - NO fallback grading. If a check cannot run, it REFUSES (passed=False,
    feedback names the reason).
  - The switch check confirms a REAL switch (SR Linux sr_cli), not a Linux
    bridge — Dad's explicit requirement. It reads the IRB via `sr_cli`, not
    `ip addr`, so a Linux-PC fake cannot pass.
  - Checks the facts Dad named, not proxy facts.

Capability-probe note (2026-09-21): this grader ran green against a cold
`containerlab deploy` of the lab: pc-a<->pc-b 0% loss, 2-hop path via r1.
"""

import json
import subprocess
import time


EXPECTED = {
    "pc-a": {"ip": "10.0.1.1", "dev": "eth1"},
    "pc-b": {"ip": "10.0.2.1", "dev": "eth1"},
}

# SR Linux switches: node -> expected IRB address on irb0.0
SWITCHES = {
    "sw1": "10.0.1.254",
    "sw2": "10.0.2.254",
}

# Each switch's access ports must be in its L2 bridge-domain (mac-vrf-1), alongside
# irb0.0; a port that is not in the bridge cannot carry the lab's traffic and the
# lab is broken even though the IRB address still reads correctly (measured 2026-12-14:
# sw1 with ethernet-1/2.0 removed from mac-vrf-1 still graded 1.0 while ping failed).
SWITCH_BRIDGE_PORTS = {
    "sw1": ["ethernet-1/1.0", "ethernet-1/2.0", "irb0.0"],
    "sw2": ["ethernet-1/1.0", "ethernet-1/2.0", "irb0.0"],
}

# Router r1: node -> list of (dev, expected ip)
ROUTERS = {
    "r1": [("eth1", "10.0.1.253"), ("eth2", "10.0.2.253")],
}

# End-to-end reachability the lab is defined by.
# (source node, target) — each must be reachable for the lab to pass.
END_TO_END = [
    ("pc-a", "10.0.2.1"),   # pc-a -> pc-b across the routed boundary
    ("pc-b", "10.0.1.1"),   # and back
]

# The specific static route each student host must install (instruction line 1/2).
# Measured 2026-12-14: a /32 host route to the far PC (not the /24) passed the
# ping-based check, and the grader credited "Static routing" for a route nobody
# verified. The route destination+mask is part of the lab; read it and say so.
REQUIRED_ROUTES = {
    "pc-a": {"dest": "10.0.2.0", "prefixlen": 24, "via": "10.0.1.253"},
    "pc-b": {"dest": "10.0.1.0", "prefixlen": 24, "via": "10.0.2.253"},
}

# From pc-a, the student must also reach its local switch IRB and the router.
PC_A_LOCAL_TARGETS = ["10.0.1.254", "10.0.1.253"]


def _exec(container, cmd, timeout=20):
    """Run a shell command in a container. Returns (rc, stdout, stderr)."""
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


ADVICE = (" Re-checking will NOT rebuild the link: restart the lab (End Lab, then Start Lab) "
          "and reconfigure.")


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
    """A refused grade whose reason is a MISSING LINK, not a wrong configuration."""
    return {
        "passed": False,
        "score": 0,
        "status": "refused",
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


# A routing table that cannot be read yet is retried, a WRONG route is not:
# see _route_ok.  Added 2026-12-22 (RUN 259).
ROUTE_SETTLE_ATTEMPTS = 3
ROUTE_SETTLE_SECONDS = 2.0


def _read_route_table(container):
    """(rc, out, err) for one `ip route` read -- no settle, one exec."""
    return _exec(container, "ip route 2>&1 || true")


def _route_verdict(out, want):
    """(state, detail) for one routing-table read, given the required route.

    state is 'ok' when the exact dest/prefixlen/via route is present, 'wrong'
    when the table was read and the route is absent or different (a verdict
    about the configuration), 'unreadable' when there is no table to judge.
    """
    if not out:
        return "unreadable", "no output"
    same_dest_wrong_mask = None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        if parts[0] == "default":
            continue
        if "/" in parts[0]:
            d, plen = parts[0].split("/", 1)
        else:
            d, plen = parts[0], "32"
        via = None
        if "via" in parts:
            i = parts.index("via")
            if i + 1 < len(parts):
                via = parts[i + 1]
        if d == want["dest"]:
            if plen == str(want["prefixlen"]) and via == want["via"]:
                return "ok", f"route {want['dest']}/{want['prefixlen']} via {want['via']}"
            same_dest_wrong_mask = f"{d}/{plen}" + (f" via {via}" if via else "")
    if same_dest_wrong_mask:
        return "wrong", (f"route to {want['dest']} is {same_dest_wrong_mask}, expected "
                          f"{want['dest']}/{want['prefixlen']} via {want['via']}")
    return "wrong", (f"no {want['dest']}/{want['prefixlen']} route via {want['via']} "
                     f"(the table has: {'; '.join(l.strip() for l in out.splitlines()[:6])})")


def _route_ok(container, node):
    """True if the node has exactly the required static route (dest/prefix via gateway).

    Reads the kernel routing table (`ip route`), not the ping. Returns (ok, detail);
    ok is None when the table cannot be read at all (missing link / stopped node).

    A MISS IS RETRIED, A WRONG ROUTE IS NOT (RUN 259). The same grade-too-soon
    race the ping probe had (notes/lab-sweep-summary.md): a grade that lands a
    few seconds after deploy can read an empty/not-yet-populated routing table
    on a node whose configuration is correct, and the one-shot read called that
    "you have no route". So an unreadable table (or no output at all) is retried
    ROUTE_SETTLE_ATTEMPTS times with ROUTE_SETTLE_SECONDS between; a routing
    table that WAS read and simply does not contain the route (or has the wrong
    mask/next-hop) is a real verdict and returns immediately.
    """
    want = REQUIRED_ROUTES.get(node)
    if not want:
        return True, "no route required"
    out = ""
    err = ""
    state = "unreadable"
    detail = ""
    for attempt in range(ROUTE_SETTLE_ATTEMPTS):
        rc, out, err = _read_route_table(container)
        if rc == 0 and out:
            state, detail = _route_verdict(out, want)
            if state == "ok":
                return True, detail
            if state == "wrong":
                # The table was read and the route is absent or different: that
                # is a verdict about the configuration, not a settling race.
                break
        # An unreadable table is ambiguous: the node may be stopped, its link
        # may be gone, or it may simply not have finished settling.  A stopped
        # node or a missing link is not a settling race -- refuse on the first
        # read instead of sleeping on a node that can never answer.
        if _node_stopped(container):
            return None, "the node is not running"
        missing = _iface_missing(container, "eth1")
        if missing is None:
            return None, ("could not read eth1 on %s \u2014 the link check got no answer. "
                          "This is not a verdict about your configuration." % container)
        if missing:
            return None, ("eth1 does not exist on this node \u2014 its link is gone. "
                          "Nothing can be read from it, so this is not a verdict "
                          "about your configuration." + ADVICE)
        if attempt + 1 < ROUTE_SETTLE_ATTEMPTS:
            time.sleep(ROUTE_SETTLE_SECONDS)
    if state == "wrong":
        return False, detail
    if state == "ok":
        return True, detail
    return False, f"could not read the routing table: {err or 'no output'}"


# An ip_forward read that could not be READ is retried, a measured 0 is not.
# Added 2026-12-23 (RUN 263): the same grade-too-soon family as _route_ok.
IP_FORWARD_ATTEMPTS = 3
IP_FORWARD_SETTLE_SECONDS = 2.0


def _ip_forward_ok(container):
    """(ok, detail) for r1's ip_forward -- (None, reason) when it cannot be read.

    One `cat` used to decide: rc != 0 (a timeout, a busy daemon) returned
    False, "could not read ip_forward: ...", and grade() printed
    "IP forwarding OFF" -- a verdict about the student built from a read that
    produced no answer. Same race family as _route_ok: an unreadable answer is
    retried a bounded number of times with a short settle; if it never becomes
    readable the answer is a REFUSAL (None), not a failed verdict. A file that
    WAS read is a verdict either way: "0" fails immediately with no sleep.
    """
    if _node_stopped(container):
        return None, "the node is not running"
    out = ""
    err = ""
    for attempt in range(IP_FORWARD_ATTEMPTS):
        rc, out, err = _exec(container, "cat /proc/sys/net/ipv4/ip_forward")
        if rc == 0 and out.strip() != "":
            return out.strip() == "1", f"ip_forward={out.strip()}"
        if _node_stopped(container):
            return None, "the node is not running"
        if attempt + 1 < IP_FORWARD_ATTEMPTS:
            time.sleep(IP_FORWARD_SETTLE_SECONDS)
    return None, f"could not read ip_forward: {err or 'no output'}"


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


# A switch read that has not settled yet is retried, not called a wrong config.
# Added 2026-12-22 (RUN 262): the reads below run sr_cli ONCE, so a grade landing in
# the first seconds after deploy can read the switch before SR Linux has finished
# applying its config -- the grade-too-soon window RUN 256/257/259/260/261 closed for
# the ping, isolation, route, demo-01 and demo-03/demo-04 switch reads. Only an
# UNREADABLE (empty) answer is retried; a read answer is a verdict.
SRL_READ_ATTEMPTS = 3
SRL_READ_SETTLE_SECONDS = 2.0


def _srl_read(container, cmd):
    """Run one sr_cli read, retrying ONLY an empty/unreadable answer.

    Returns (rc, out, err). Stops the first time the switch answers with output, or
    when the container is not examinable (the caller's probe turns that into a
    refusal); bounded by SRL_READ_ATTEMPTS with SRL_READ_SETTLE_SECONDS between tries.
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


def _srl_irb_ok(container, ip):
    """True if `container` is a REAL SR Linux switch with `ip` on irb0.0.

    Uses sr_cli, so a Linux bridge masquerading as a switch cannot pass.
    Refuses (not a soft-fail) if sr_cli is missing — that means the node is
    not a real switch, which is exactly what we must report.
    """
    kind = _container_kind(container)
    if kind is None:
        return None, ("could not read the node kind of %s \u2014 the inspect got no "
                      "answer, so this is not a verdict about your configuration." % container)
    if kind != "nokia_srlinux":
        # An ABSENT container returns empty output from inspect, so `kind` is "" — the same
        # thing a genuinely non-SR-Linux node would produce if its label were unreadable.
        # Distinguish them: if docker will not run a command in there, nothing was examined and
        # there is no verdict to give. (2026-11-15; a fake switch still fails the line below.)
        if _switch_not_examinable(container):
            return None, "the container for this switch does not exist or is not running"
        return False, ("not a real SR Linux switch "
                       f"(clab-node-kind={kind or 'absent'})")
    rc, out, err = _srl_read(container, "sr_cli 'show interface irb0' 2>&1")
    if rc == 127:
        return False, "sr_cli not available — node is not an SR Linux switch"
    if not out:
        # Empty output is ambiguous: nothing to read (node down) vs. a switch that answered
        # with nothing. Ask docker whether it can run a command in there at all.
        if _switch_not_examinable(container):
            return None, (err or "no output from sr_cli").strip()
        return False, f"no output from sr_cli: {err}"
    if "sr_cli: not found" in out or "command not found" in out:
        return False, "sr_cli not available — node is not an SR Linux switch"
    if ip in out and "irb0.0 is up" in out:
        return True, f"SR Linux irb0.0 up with {ip}"
    if ip in out:
        return False, f"{ip} present but irb0.0 not reported up"
    return False, f"{ip} not found on irb0.0"


def _srl_bridge_ok(container, node):
    """True if the node's access ports are in the L2 bridge-domain mac-vrf-1.

    Same defect class as demo-03 (measured live 2026-12-14): the IRB address can be
    correct while a port has been removed from the bridge, in which case the lab
    does not work. ok is None when the switch could not be examined at all.
    Returns (ok, detail).
    """
    rc, out, err = _srl_read(
        container,
        "sr_cli --output-format json 'show network-instance mac-vrf-1 interfaces' 2>&1")
    if rc == 127:
        return False, "sr_cli not available — node is not an SR Linux switch"
    if not out:
        if _switch_not_examinable(container):
            return None, (err or "no output from sr_cli").strip()
        return False, f"no output from sr_cli: {err}"
    try:
        blob = json.loads(out)
        entries = blob.get("Network Interfaces", []) if isinstance(blob, dict) else []
        got = [e.get("Interface") for e in entries if isinstance(e, dict)]
    except Exception:
        got = [line.strip() for line in out.splitlines()]
    want = SWITCH_BRIDGE_PORTS.get(node, [])
    missing = [p for p in want if p not in got]
    if missing:
        return False, "L2 bridge mac-vrf-1 missing port(s): " + ", ".join(missing)
    # Extra ports in the bridge are NOT a verdict: the shipped switch config
    # (assets/sw1.cfg, sw2.cfg) deliberately binds ethernet-1/3.0 to mac-vrf-1
    # though no cable uses it (measured 2026-12-14: its oper state is "down /
    # subif-down"). Only a MISSING required port breaks the lab.
    return True, "access ports bound to mac-vrf-1"


def _srl_irb_ok_full(container, node, ip):
    """IRB check + bridge membership check. Returns (ok, detail) or (None, detail)."""
    ok, detail = _srl_irb_ok(container, ip)
    if ok is None:
        return None, detail
    if not ok:
        return False, detail
    ok2, detail2 = _srl_bridge_ok(container, node)
    if ok2 is None:
        return None, detail2
    if not ok2:
        return False, detail2
    return True, f"{detail}; {detail2}"

def _switch_not_examinable(container):
    """True if a command cannot run in `container` at all (stopped/gone).

    Same defect as Demo 1, measured live 2026-11-15: a stopped SR Linux node produced
    "expected real switch IRB 10.0.2.254/24 — no output from sr_cli: ... is not running",
    a verdict about a configuration nobody read. The kind label cannot stand in for this:
    containerlab keeps `clab-node-kind` on a stopped container, so `_container_kind` still
    answers "nokia_srlinux" for one that is not running.
    """
    rc, out, err = _exec(container, "true")
    blob = f"{out} {err}".lower()
    if rc == 0:
        return False
    for phrase in ("is not running", "no such container", "container not found",
                   "cannot exec", "is restarting", "is paused", "is dead"):
        if phrase in blob:
            return True
    # Unknown failure: fail safe. An unreadable switch is absence of evidence, not a verdict.
    return True


def grade(session, node):
    """Grade one node's configuration."""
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

    feedback = []

    # --- Real switches ---------------------------------------------------
    if node in SWITCHES:
        ip = SWITCHES[node]
        ok, detail = _srl_irb_ok_full(container, node, ip)
        if ok is None:
            return {
                "passed": False,
                "score": 0,
                "status": "refused",
                "feedback": [
                    f"\u26a0\ufe0f {node}: the switch is not running, so it could not be examined "
                    f"({detail}). This is not a verdict about your configuration \u2014 a stopped "
                    f"switch accepts no commands and cannot be reconfigured back to life. "
                    f"Restart the lab (End Lab, then Start Lab) and reconfigure."
                ],
                "competencies": [],
            }
        if ok:
            return {
                "passed": True,
                "score": 1.0,
                "feedback": [f"✅ {node}: real SR Linux switch, {detail}"],
                "competencies": ["Switch IRB/SVI", "L2 bridging on a real switch"],
            }
        return {
            "passed": False,
            "score": 0.0,
            "feedback": [f"❌ {node}: expected real switch IRB {ip}/24 — {detail}"],
            "competencies": [],
        }

    # --- Router ----------------------------------------------------------
    if node in ROUTERS:
        score = 0.0
        passed = True
        addr_ok = True
        fwd_ok = False
        for dev, ip in ROUTERS[node]:
            ok, detail = _node_ip_ok(container, ip, dev)
            if ok is None:
                if "not running" in detail:
                    return _refuse_node_stopped(node, container)
                return _refuse_missing_link(node, detail)
            if ok:
                feedback.append(f"✅ r1: {detail}")
                score += 0.4
            else:
                feedback.append(f"❌ r1: expected {ip}/24 on {dev} — {detail}")
                addr_ok = False
                passed = False
        fwd_ok, fwd_detail = _ip_forward_ok(container)
        if fwd_ok is None:
            if "not running" in fwd_detail:
                return _refuse_node_stopped(node, container)
            return {
                "passed": False,
                "score": 0,
                "status": "refused",
                "feedback": [
                    f"\u26a0\ufe0f {node}: ip_forward could not be read ({fwd_detail}), so "
                    f"IP forwarding is not getting a verdict — this is not a verdict "
                    f"about your configuration. Re-check in a moment."
                ],
                "competencies": [],
            }
        if fwd_ok:
            feedback.append(f"✅ r1: IP forwarding ON ({fwd_detail})")
            score += 0.2
        else:
            feedback.append(f"❌ r1: IP forwarding OFF ({fwd_detail})")
            passed = False
        return {
            "passed": passed,
            "score": round(score, 3),
            "feedback": feedback,
            "competencies": (
                (["Router interface addressing"] if addr_ok else [])
                + (["IP forwarding"] if fwd_ok else [])
            ),
        }

    # --- Hosts -----------------------------------------------------------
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

    score = 0.0
    ok, detail = _node_ip_ok(container, spec["ip"], spec["dev"])
    if ok is None:
        if "not running" in detail:
            return _refuse_node_stopped(node, container)
        return _refuse_missing_link(node, detail)
    if ok:
        feedback.append(f"✅ {node}: {detail}")
        score += 0.4
    else:
        feedback.append(
            f"❌ {node}: expected {spec['ip']}/24 on {spec['dev']} — {detail}"
        )

    route_ok, route_detail = _route_ok(container, node)
    if route_ok is None:
        if "not running" in route_detail:
            return _refuse_node_stopped(node, container)
        return _refuse_missing_link(node, route_detail)
    if route_ok:
        feedback.append(f"\u2705 {node}: {route_detail}")
        score += 0.2
    else:
        feedback.append(f"\u274c {node}: {route_detail}")

    # End-to-end reachability that this host must demonstrate.
    targets = []
    for src, tgt in END_TO_END:
        if src == node:
            targets.append(tgt)
    if node == "pc-a":
        targets = PC_A_LOCAL_TARGETS + targets

    reached = 0
    for target in targets:
        good, out = _ping_from(container, target)
        label = {
            "10.0.1.254": "sw1 (the left switch)",
            "10.0.1.253": "r1 (the router)",
            "10.0.2.1": "pc-b (across the router)",
            "10.0.1.1": "pc-a (across the router)",
        }.get(target, target)
        if good:
            feedback.append(f"✅ {node} can ping {label} ({target})")
            reached += 1
        else:
            feedback.append(f"❌ {node} cannot ping {label} ({target})")

    if targets:
        score += 0.4 * (reached / len(targets))
        passed = ok and route_ok and reached == len(targets)
    else:
        passed = ok and route_ok

    return {
        "passed": passed,
        "score": round(score, 3),
        "feedback": feedback,
        # Credited only what was measured and right (2026-12-16, Selina): a
        # failing node used to carry all three competency badges under a red
        # "Not yet" -- a competency named for a check that failed.
        "competencies": (
            (["IP addressing"] if ok else [])
            + (["Static routing"] if route_ok else [])
            + (["Ping verification"] if targets and reached == len(targets) else [])
        ),
    }


def grade_all(session, known=None):
    """Grade every gradeable node and summarize.

    Lab-level pass = the routing path works end-to-end in both directions:
    pc-a reaches pc-b AND pc-b reaches pc-a. That is the capability this lab
    exists to prove.

    `known` (RUN 258): {node: result} already graded by the caller, so a node is
    not graded a second time in the same submit.
    """
    known = known or {}
    results = {}
    for node in ["pc-a", "pc-b", "sw1", "sw2", "r1"]:
        results[node] = known[node] if node in known else grade(session, node)

    # Lab-level pass must require EVERY gradeable node, not just the hosts.
    # DEFECT FIXED 2026-09-21: this used to gate only on pc-a/pc-b, so a lab
    # with a Linux-PC FAKE in place of a real switch graded as PASSED as long
    # as the hosts pinged. Per-node sw1/sw2 correctly refused the fake, but
    # the lab verdict ignored them. Dad's pass condition requires REAL
    # switches, so the lab verdict must consult the real-switch checks too.
    e2e = results["pc-a"]["passed"] and results["pc-b"]["passed"]
    real_switches = results["sw1"]["passed"] and results["sw2"]["passed"]
    router_ok = results["r1"]["passed"]
    lab_passed = e2e and real_switches and router_ok
    # A refusal is not a verdict. Demo 1/3/4 already say so at the lab level; Demo 2 did not,
    # so a gone lab read as "not yet complete" — an invitation to keep configuring a lab with
    # nothing in it. (RUN 251)
    refused = [n for n, r in results.items() if isinstance(r, dict) and r.get("status") == "refused"]
    if refused:
        summary = (
            "Demo lab 2 could not be graded \u2014 %s could not be examined, so nothing here is "
            "a verdict about your configuration. Restart the lab (End Lab, then Start Lab) and "
            "reconfigure." % ", ".join(sorted(refused))
        )
    else:
        summary = (
            "Demo lab 2 PASSES — pc-a <-> pc-b end-to-end through sw1, r1, sw2 "
            "(both switches real, router forwarding)."
            if lab_passed
            else "Demo lab 2 is not yet complete — see per-node feedback."
        )
    return {
        "passed": lab_passed,
        "nodes": results,
        "summary": summary,
    }


if __name__ == "__main__":
    import sys
    s = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    print(json.dumps(grade_all(s), indent=2))


# RUN 227 (2026-10-06): stamp every per-node result with the node that was ACTUALLY GRADED -- here, at
# the point of grading, not at the call site. Stamping at the call site would let a mislabelled caller
# stamp itself consistent; stamping the graded node means the caller (backend/main.py) can compare the
# name a result claims against the key it was filed under and refuse a mismatch.
def _self_identifying(fn):
    def _wrapped(session, node):
        res = fn(session, node)
        if isinstance(res, dict):
            res.setdefault("node", node)
        return res
    return _wrapped


grade = _self_identifying(grade)
