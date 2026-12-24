"""
AEGIS — DEMO Lab 01 Grader (REAL SWITCH): Two PCs and a Nokia SR Linux Switch
Lab: Demo — Two PCs and a Real Switch (SR Linux) 🖥️🔀🖥️

Dad's pass condition, verbatim:
  "when PC 1 can ping BOTH the switch and PC 2, then the lab works."
Dad's correction (2026-09-21): the switch must be a REAL switch, not a Linux
  PC running a bridge. PC-to-PC alone does NOT count.

Expected config:
  pc-a : 10.0.1.1/24   on eth1
  pc-b : 10.0.1.2/24   on eth1
  sw1  : REAL SR Linux switch — IRB 10.0.1.254/24 on irb0.0
         (member of BOTH mac-vrf-1 and ip-vrf-1)

Grading model (per node):
  pc-a : must have 10.0.1.1/24 up AND reach sw1 IRB (10.0.1.254) AND pc-b
         (10.0.1.2).
  pc-b : must have 10.0.1.2/24 up.
  sw1  : must be a REAL switch (sr_cli) with IRB 10.0.1.254/24 up.

Design rules:
  - NO fallback grading. If a check cannot run, it REFUSES (passed=False,
    feedback names the reason).
  - The switch check reads the IRB via `sr_cli`, so a Linux-PC fake cannot
    pass — Dad's explicit requirement.
  - BusyBox `ip` on the Alpine hosts has no JSON mode; parse plain output.
"""

import json
import subprocess
import time


EXPECTED = {
    "pc-a": {"ip": "10.0.1.1", "dev": "eth1"},
    "pc-b": {"ip": "10.0.1.2", "dev": "eth1"},
}

# Real switch: node -> expected IRB address on irb0.0
SWITCH_IP = {"sw1": "10.0.1.254"}

# sw1's access ports must be in its L2 bridge-domain (mac-vrf-1) alongside irb0.0.
# Measured 2026-12-14 on demo-02: an IRB-only check passes a switch that has lost a
# port from the bridge while ping is dead. Same defect class; same fix.
SWITCH_BRIDGE_PORTS = {
    "sw1": ["ethernet-1/1.0", "ethernet-1/2.0", "irb0.0"],
}

# From pc-a the student must reach BOTH of these (Dad's pass condition).
PING_TARGETS = ["10.0.1.254", "10.0.1.2"]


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


def _switch_not_examinable(container):
    """True if a command cannot run in `container` at all (stopped/gone).

    Found live 2026-11-15 on this host: the shipped demo-01 lab was deployed with `sw1`
    exited (143, a clean SIGTERM six days earlier). Grading that session returned

        ❌ sw1: expected real switch IRB 10.0.1.254/24 — no output from sr_cli: Error
           response from daemon: ... is not running

    which reads to a student as "you configured the switch wrong." They cannot have: a
    stopped container ignores every command, and no reconfiguration brings it back. The two
    Linux hosts in that same session already refused correctly (the RUN 179 path: "its link
    is gone ... this is not a verdict about your configuration") — the switch path never got
    that treatment.

    `docker exec` is the actual question the grader asks. Note the kind label is NOT a
    substitute: containerlab keeps `clab-node-kind` on a stopped container, so `_container_kind`
    still answers "nokia_srlinux" for one that is not running.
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


def _refuse_switch_unreadable(node, detail):
    """A refused switch grade whose reason is that nothing could be read from it."""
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


SRL_READ_ATTEMPTS = 3
SRL_READ_SETTLE_SECONDS = 2.0


def _srl_irb_ok(container, ip):
    """True if `container` is a REAL SR Linux switch with `ip` on irb0.0.

    Returns (ok, detail). `ok` is None when the switch could not be examined at all (it is
    stopped or gone) -- the caller must REFUSE rather than report a failed configuration.

    Re-reads an UNREADABLE switch, never a wrong one (added 2026-12-22, RUN 260).
    The read below is the switch's own state and it is not instant: a grade that lands in
    the first seconds after deploy can read the IRB before SR Linux has finished applying
    it -- the same grade-too-soon window RUN 256/257 pinned for the ping and isolation
    probes. On the 2026-12-09 sweep that read as "10.0.1.254 not found on irb0.0" for a
    switch that graded 1.0 on the retry with a settle.

    So: a read that RETURNED and does not carry the address is a verdict -- a real
    "not found" must fail immediately, no sleep. Only an unreadable answer (empty output)
    is retried, bounded by SRL_READ_ATTEMPTS. A switch that cannot be examined is refused
    on the FIRST look with no sleep.
    """
    kind = _container_kind(container)
    if kind is None:
        return None, ("could not read the node kind of %s \u2014 the inspect got no "
                      "answer, so this is not a verdict about your configuration." % container)
    if kind != "nokia_srlinux":
        # An ABSENT container returns empty output from inspect, so `kind` is "" -- the same
        # thing a genuinely non-SR-Linux node would produce if its label were unreadable.
        # Distinguish them: if docker will not run a command in there, nothing was examined and
        # there is no verdict to give. (2026-11-15; a fake switch still fails the line below.)
        if _switch_not_examinable(container):
            return None, "the container for this switch does not exist or is not running"
        return False, ("not a real SR Linux switch "
                       f"(clab-node-kind={kind or 'absent'})")

    out = ""
    for attempt in range(SRL_READ_ATTEMPTS):
        rc, out, err = _exec(container, "sr_cli 'show interface irb0' 2>&1")
        if rc == 127:
            return False, "sr_cli not available \u2014 node is not an SR Linux switch"
        if out:
            if "sr_cli: not found" in out or "command not found" in out:
                return False, "sr_cli not available \u2014 node is not an SR Linux switch"
            if ip in out and "irb0.0 is up" in out:
                return True, f"SR Linux irb0.0 up with {ip}"
            if ip in out:
                return False, f"{ip} present but irb0.0 not reported up"
            return False, f"{ip} not found on irb0.0"
        # Empty output is ambiguous: either there is nothing to read (node down) or the
        # switch answered with nothing. Ask docker whether it can run a command in there.
        if _switch_not_examinable(container):
            return None, (err or "no output from sr_cli").strip()
        if attempt + 1 < SRL_READ_ATTEMPTS:
            time.sleep(SRL_READ_SETTLE_SECONDS)
    return False, f"no output from sr_cli: {err}"


def _srl_bridge_ok(container, node):
    """True if the node's access ports are in the L2 bridge mac-vrf-1.
    Returns (ok, detail); ok is None when the switch could not be examined.

    Same retry rule as _srl_irb_ok (RUN 260): an empty/unreadable answer is re-read,
    a read answer is a verdict (missing ports fail immediately, no sleep).
    """
    out = ""
    for attempt in range(SRL_READ_ATTEMPTS):
        rc, out, err = _exec(
            container,
            "sr_cli --output-format json 'show network-instance mac-vrf-1 interfaces' 2>&1")
        if rc == 127:
            return False, "sr_cli not available \u2014 node is not an SR Linux switch"
        if out:
            break
        if _switch_not_examinable(container):
            return None, (err or "no output from sr_cli").strip()
        if attempt + 1 < SRL_READ_ATTEMPTS:
            time.sleep(SRL_READ_SETTLE_SECONDS)
    if not out:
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
    # (assets/sw1.cfg) deliberately binds ethernet-1/3.0 to mac-vrf-1 though
    # no cable uses it (measured 2026-12-14 on demo-02's sw1: it is "down /
    # subif-down"; same cfg pattern in demo-01). Only a MISSING required port
    # breaks the lab.
    return True, "access ports bound to mac-vrf-1"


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

    # --- Real switch ------------------------------------------------------
    if node in SWITCH_IP:
        ip = SWITCH_IP[node]
        ok, detail = _srl_irb_ok(container, ip)
        if ok is None:
            return _refuse_switch_unreadable(node, detail)
        if ok:
            ok, detail = _srl_bridge_ok(container, node)
            if ok is None:
                return _refuse_switch_unreadable(node, detail)
        return {
            "passed": ok,
            "score": 1.0 if ok else 0.0,
            "feedback": [
                f"✅ {node}: real SR Linux switch, {detail}" if ok
                else f"❌ {node}: expected real switch IRB {ip}/24 — {detail}"
            ],
            "competencies": (
                ["Management IP on a real switch (IRB)",
                 "L2 bridging on a real switch"] if ok else []
            ),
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
        feedback.append(f"✅ {node}: {detail}")
        # pc-a has TWO graded parts (address + reachability), so its address check
        # is worth 0.5 and the pings make up the other 0.5. pc-b has only ONE
        # graded part, so a correct pc-b is worth its FULL 1.0, not 0.5. Before
        # 2026-09-28 both nodes credited 0.5 for the address, which meant a
        # student who configured pc-b exactly as the guide says saw
        # "✅ Passed! 50%" - a correct node reading as a half-finished one.
        # The credit MUST stay inside this `if ok:` branch: awarding it
        # unconditionally gives a failing pc-b a score of 1.0 (caught live
        # 2026-09-28 on the first attempt at this fix).
        if node == "pc-a":
            score += 0.5
        else:
            score += 1.0
    else:
        feedback.append(
            f"❌ {node}: expected {spec['ip']}/24 on {spec['dev']} — {detail}"
        )

    passed = ok

    if node == "pc-a":
        reached = 0
        for target in PING_TARGETS:
            good, out = _ping_from(container, target)
            label = "the switch" if target == "10.0.1.254" else "PC-B"
            if good:
                feedback.append(f"✅ pc-a can ping {label} ({target})")
                reached += 1
            else:
                feedback.append(f"❌ pc-a cannot ping {label} ({target})")
        score += 0.5 * (reached / len(PING_TARGETS))
        passed = ok and reached == len(PING_TARGETS)

    return {
        "passed": passed,
        "score": round(score, 3),
        "feedback": feedback,
        # Credited only when the check named ran and passed (2026-12-16, Selina):
        # a failing node used to carry the badge under a red "Not yet".
        "competencies": (
            (["IP addressing"] if ok else [])
            + (["Ping verification"]
               if node == "pc-a" and ok and reached == len(PING_TARGETS) else [])
        ),
    }


def grade_all(session, known=None):
    """Lab-level pass = Daddy's pass condition: pc-a reaches BOTH the real
    switch IRB and PC-B.

    `known` (RUN 258): {node: result} already graded by the caller, so a node is
    not graded a second time in the same submit.
    """
    known = known or {}
    results = {}
    for node in ["pc-a", "pc-b", "sw1"]:
        results[node] = known[node] if node in known else grade(session, node)
    lab_passed = results["pc-a"]["passed"] and results["sw1"]["passed"]
    # A refusal is not a verdict. Saying "not yet complete" over a session where the switch
    # was never running invites the student to keep configuring a lab that has no switch in
    # it. Say which it is. (2026-11-15: the per-node refusal shape already existed for the
    # hosts; this makes the lab-level summary tell the same story.)
    refused = [n for n, r in results.items() if r.get("status") == "refused"]
    if refused:
        summary = (
            "Demo lab 1 could not be graded \u2014 %s could not be examined, so nothing here is "
            "a verdict about your configuration. Restart the lab (End Lab, then Start Lab) and "
            "reconfigure." % ", ".join(sorted(refused))
        )
    else:
        summary = (
            "Demo lab 1 PASSES \u2014 pc-a reaches both the real switch and PC-B."
            if lab_passed
            else "Demo lab 1 is not yet complete \u2014 see per-node feedback."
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
