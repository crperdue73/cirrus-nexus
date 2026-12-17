#!/usr/bin/env python3
"""AEGIS product regression checks -- stdlib only, no pytest, no new deps.

Run:  python3 tests/test_api.py              (uses AEGIS_URL, default http://127.0.0.1:8000)
      AEGIS_URL=http://127.0.0.1:8000 python3 tests/test_api.py

WHY stdlib unittest: the backend has no test suite and requirements.txt is
runtime-only (fastapi/uvicorn/pyyaml). pytest is not installed and must not be a
silent new dependency. These checks hit the LIVE product the way a caller does,
so a regression in the API contract fails here, not in a student's browser.

These are the checks that, if they regress, fail SILENTLY in production:
  - a lab that loads but ships no guide (the 'Lab Guide' 404 class)
  - /api/labs changing shape / dropping labs
  - /api/labs/reload no longer reporting skips/missing-guides

Kept intentionally small. Add a case only for a real, previously-broken behavior.
"""
import json
import os
import sys
import unittest
import urllib.request
import urllib.error

BASE = os.environ.get("AEGIS_URL", "http://127.0.0.1:8000").rstrip("/")


def _get(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        raw = r.read().decode()
        ctype = r.headers.get("Content-Type", "")
        if "json" in ctype:
            return r.status, json.loads(raw)
        return r.status, raw  # e.g. /guide serves text/markdown

def _get_text(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return r.status, r.read().decode()


def _post(path):
    req = urllib.request.Request(BASE + path, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, json.loads(r.read().decode())


class TestLabsAPI(unittest.TestCase):
    def test_labs_endpoint_lists_labs(self):
        status, body = _get("/api/labs")
        self.assertEqual(status, 200)
        self.assertIn("labs", body, "/api/labs must return a 'labs' key")
        self.assertIsInstance(body["labs"], list)
        # The three shipping demos must be served.
        self.assertGreaterEqual(len(body["labs"]), 3,
                                "expected at least the 3 demo labs to load")

    def test_labs_reports_missing_guide_key(self):
        # RUN 249 (Selina): 'missing_guide' must always be present (empty list when
        # every lab has a guide), so a caller can trust it without a KeyError.
        status, body = _get("/api/labs")
        self.assertEqual(status, 200)
        self.assertIn("missing_guide", body,
                      "/api/labs must report 'missing_guide' (empty list is a valid answer)")
        self.assertIsInstance(body["missing_guide"], list)

    def test_every_shipping_lab_has_a_guide(self):
        # The invariant the missing_guide surface exists to protect: the demos we
        # actually ship must all serve a guide (else 'Lab Guide' 404s for a student).
        status, body = _get("/api/labs")
        self.assertEqual(status, 200)
        self.assertEqual(
            body.get("missing_guide", []), [],
            "a shipped lab is missing its guide: %r" % (body.get("missing_guide"),),
        )
        for lab in body["labs"]:
            st, text = _get_text("/api/labs/%s/guide" % lab["id"])
            self.assertEqual(st, 200, "guide 404s for lab %s" % lab["id"])
            self.assertTrue(text.strip(), "guide is empty for lab %s" % lab["id"])

    def test_inlab_commands_are_readable_on_each_node(self):
        # DEFECT FOUND LIVE 2026-12-02 (Selina): demo-03's instructions told the student to run
        # `sr_cli 'show network-instance vlan10 bridge-table mac-learning'`. The real SR Linux
        # switch rejects it ("Unknown token 'mac-learning'"; the path is `mac-table all`), so a
        # student following the guide hits a parse error. Instructions are product surface.
        #
        # This test does the cheap half of that proof WITHOUT deploying anything: every
        # `sr_cli '<words>'` referenced in a lab's instructions must name a valid top-level
        # subtree of SR Linux's show tree, checked against a known-good table. It cannot prove
        # the command returns data (that needs a live switch -- see the round-trip), but it
        # catches an invented/misspelled token, which is how the defect got in.
        #
        # KNOWN_GOOD is measured from `sr_cli show ... ?` on aegis/srlinux:latest, not guessed.
        # Extend it only with a token you have actually seen the switch accept.
        import re
        KNOWN_GOOD = {
            "show network-instance": {"vlan10", "vlan20"},
        }
        VALID_SHOW_TREES = {"network-instance", "interface", "system", "version", "platform"}

        def _bad_srl_cli(cmd):
            m = re.match(r"sr_cli\s+'?show\s+([a-z-]+)", cmd.strip())
            if not m:
                return None  # not a show command we can judge cheaply
            tree = m.group(1)
            if tree not in VALID_SHOW_TREES:
                return "show %s is not a valid SR Linux show subtree" % tree
            ni = re.match(
                r"sr_cli\s+'?show\s+network-instance\s+(\S+)\s+bridge-table\s+([a-z-]+)",
                cmd.strip())
            if ni:
                if ni.group(2) not in ("mac-table", "endpoint"):
                    return ("network-instance ... bridge-table %s is not a valid SR Linux "
                            "option (have: mac-table, endpoint)" % ni.group(2))
            return None

        _, body = _get("/api/labs")
        for lab in body["labs"]:
            for text in lab.get("instructions") or []:
                # An instruction may embed sr_cli in a sentence; find every quoted command.
                for cmd in re.findall(r"sr_cli '[^']+'", text):
                    why = _bad_srl_cli(cmd.lower())
                    self.assertIsNone(
                        why, "lab %s instructs an invalid switch command (%s): %s"
                        % (lab["id"], why, cmd))

    def test_reload_reports_status_and_count(self):
        status, body = _post("/api/labs/reload")
        self.assertEqual(status, 200)
        self.assertIn("status", body)
        self.assertIn("count", body)
        self.assertIsInstance(body["count"], int)
        # count must match what /api/labs actually serves (reload really rebuilt them).
        _, labs_body = _get("/api/labs")
        self.assertEqual(body["count"], len(labs_body["labs"]),
                         "reload count disagrees with /api/labs")


class TestGraderReadsWhatItCredits(unittest.TestCase):
    """A competency is credited only if the grader READ the thing it names.

    WHY: three times on 2026-12-14 the same defect surfaced in different clothes --
    a grader returned score 1.0 (and named a competency) while the state it
    claimed to judge was wrong: a flat switch whose VLANs were named but whose
    ports had been moved (demo-03), a switch whose bridge port was removed
    (demo-02, demo-01), and a PC whose "static route" was a /32 host route
    instead of the instructed /24 (demo-02). In every case the PING still worked,
    so the ping-based check passed and the competency was credited for a check
    that never happened.

    These tests are static: they load the grader modules by path (no server, no
    docker) and assert the grader carries the ground truth it needs -- the port
    membership table and the required route -- so the checks cannot silently be
    dropped again. The live negative tests (wrong config must FAIL) run in the
    round-trip suite.
    """
    def _load(self, name):
        import importlib.util, os
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(here, "..", "lab-definitions", name)
        spec = importlib.util.spec_from_file_location("g_" + name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_demo02_requires_the_instructed_route(self):
        # Measured live 2026-12-14: pc-a with 10.0.2.1/32 via 10.0.1.253 pinged
        # pc-b fine and scored 1.0 with "Static routing" in competencies. The
        # grader now carries REQUIRED_ROUTES and _route_ok reads `ip route`.
        g = self._load("grader_demo_02.py")
        self.assertTrue(hasattr(g, "REQUIRED_ROUTES"),
                        "demo-02 grader lost REQUIRED_ROUTES: the static-route "
                        "check regressed to ping-only")
        self.assertTrue(hasattr(g, "_route_ok"),
                        "demo-02 grader lost _route_ok: nothing reads the route table")
        for node in ("pc-a", "pc-b"):
            self.assertIn(node, g.REQUIRED_ROUTES,
                          "demo-02 REQUIRED_ROUTES is missing %s" % node)
            r = g.REQUIRED_ROUTES[node]
            self.assertEqual(r["prefixlen"], 24,
                             "%s route must be a /24, not a host route" % node)
            self.assertIn("via", r, "%s route needs a next-hop" % node)

    def test_demo01_checks_bridge_port_membership(self):
        # Same blind spot as demo-02's switch check, fixed same day: an IRB-only
        # check passed a switch whose port had been removed from mac-vrf-1 while
        # ping was dead.
        g = self._load("grader_demo_01_srl.py")
        self.assertTrue(hasattr(g, "SWITCH_BRIDGE_PORTS"),
                        "demo-01 grader lost SWITCH_BRIDGE_PORTS: ports are unread")
        self.assertTrue(hasattr(g, "_srl_bridge_ok"),
                        "demo-01 grader lost _srl_bridge_ok")
        self.assertIn("sw1", g.SWITCH_BRIDGE_PORTS)

    def test_demo03_checks_vlan_port_membership(self):
        # demo-03's switch check must name the exact ports per VLAN; the original
        # check only looked for VLAN NAMES and scored a flat switch 1.0.
        g = self._load("grader_demo_03.py")
        self.assertTrue(hasattr(g, "SWITCH_VLAN_PORTS"),
                        "demo-03 grader lost SWITCH_VLAN_PORTS: VLAN port "
                        "membership is unread")
        self.assertEqual(
            sorted(g.SWITCH_VLAN_PORTS.get("vlan10", [])),
            ["ethernet-1/1.0", "ethernet-1/2.0"],
            "demo-03 vlan10 port membership changed unexpectedly")
        self.assertEqual(
            sorted(g.SWITCH_VLAN_PORTS.get("vlan20", [])),
            ["ethernet-1/3.0", "ethernet-1/4.0"],
            "demo-03 vlan20 port membership changed unexpectedly")

    def test_demo03_mac_table_isolation_is_a_biting_check(self):
        # Added 2026-12-16 (Selina): port membership names which ports are in a VLAN,
        # but not that the switch's FORWARDING TABLE is segmented. A mac-vrf with a
        # static-mac (or a leaked learnt MAC) pointing at a port outside the VLAN
        # is isolation broken in the same VLAN/same subnet shape as the lab -- and
        # port membership alone would score it 1.0. The check must be able to say
        # NO: feed it a synthetic mac-table with a cross-VLAN entry and require the
        # failure string to name the port.
        g = self._load("grader_demo_03.py")
        self.assertTrue(hasattr(g, "_srl_vlan_mac_isolation_ok"),
                        "demo-03 grader lost its mac-table isolation check")

        def fake_exec(container, cmd, timeout=20):
            if "mac-table all" in cmd:
                # vlan10 entry landing on ethernet-1/4.0 (a vlan20 port)
                return 0, ('{"Network": [{"Name": "vlan10", "Mac table": ['
                           '{"Address": "AA:BB", "Destination": "ethernet-1/4.0", '
                           '"Type": "static"}]}]}'), ""
            return 0, "", ""

        orig = g._exec
        g._exec = fake_exec
        try:
            ok, detail = g._srl_vlan_mac_isolation_ok("fake-sw1")
        finally:
            g._exec = orig
        self.assertFalse(ok, "a cross-VLAN mac-table entry must fail the isolation check")
        self.assertIn("ethernet-1/4.0", detail,
                      "the failure must name the misbound port")

    def test_failing_nodes_credit_no_competencies(self):
        # Measured 2026-12-16 (Selina): the UI renders grade.competencies as
        # "Competencies Earned" -- and every failing node came back with the
        # FULL badge list under a red "Not yet". demo-03 pc-a with the wrong
        # address (10.0.0.99) and pings failing scored 0.2 and still earned
        # "L2 segmentation" off a ping that could not have proved anything
        # (an unaddressed host cannot reach anything). A competency is a claim
        # that a check was READ and PASSED, so a node that did not pass must
        # carry no earned badge.
        cases = [
            ("grader_demo_01_srl.py", "pc-a"),
            ("grader_demo_01_srl.py", "sw1"),
            ("grader_demo_02.py", "pc-a"),
            ("grader_demo_02.py", "r1"),
            ("grader_demo_02.py", "sw1"),
            ("grader_demo_03.py", "pc-a"),
            ("grader_demo_03.py", "sw1"),
        ]
        for name, node in cases:
            g = self._load(name)
            # Every probe returns nothing: the node is unconfigured.
            g._exec = lambda container, cmd, timeout=20: (0, "", "")
            res = g.grade({"nodes": {node: "c-" + node}}, node)
            self.assertFalse(res.get("passed"),
                             "%s:%s unconfigured must not pass" % (name, node))
            self.assertEqual(
                res.get("competencies"), [],
                "%s:%s failed (score %r) but credited %r -- a failed check "
                "cannot earn a competency" % (name, node,
                                              res.get("score"),
                                              res.get("competencies")),
            )
        # And the negative half: the passing path must still credit its badges.
        g3 = self._load("grader_demo_03.py")

        def fake_pass(container, cmd, timeout=20):
            if "ip link show" in cmd:
                return 0, "2: eth1: <BROADCAST,MULTICAST,UP> mtu 1500", ""
            if "-j addr" in cmd:
                return 0, '[{"addr_info":[{"local":"10.0.0.1","prefixlen":24}]}]', ""
            if "ping" in cmd:
                if "10.0.0.2" in cmd:
                    return 0, "2 received", ""
                return 1, "", ""
            return 0, "", ""

        g3._exec = fake_pass
        res = g3.grade({"nodes": {"pc-a": "c-pc-a"}}, "pc-a")
        self.assertTrue(res.get("passed"))
        self.assertIn("L2 segmentation", res.get("competencies"))
        self.assertIn("Ping verification", res.get("competencies"))

    def test_stopped_node_is_refused_as_stopped_not_as_a_lost_link(self):
        # Measured 2026-12-16 (Selina): with a host's container STOPPED, all three
        # graders answered "eth1 does not exist on this node -- its link is gone (a
        # switch or peer was stopped, or the lab was torn down)". That is the wrong
        # story and points the student at the switch: the node itself is stopped, and
        # no configuration can change that. The switch path had its own refusal for
        # this; the Linux hosts and the router did not.
        stopped = lambda c, cmd, timeout=20: (
            1, "", "Error response from daemon: Container xyz is not running")
        for name, node in [("grader_demo_01_srl.py", "pc-a"),
                           ("grader_demo_02.py", "pc-a"),
                           ("grader_demo_02.py", "r1"),
                           ("grader_demo_03.py", "pc-a"),
                           ("grader_demo_03.py", "pc-c")]:
            g = self._load(name)
            g._exec = stopped
            res = g.grade({"nodes": {node: "c-" + node}}, node)
            self.assertEqual(res.get("status"), "refused", name + ":" + node)
            fb = " ".join(res.get("feedback") or [])
            self.assertIn("not running", fb,
                          "%s:%s: a stopped node must say it is not running"
                          % (name, node))
            self.assertNotIn("link is gone", fb,
                             "%s:%s: a stopped node must not be blamed on a lost link"
                             % (name, node))
            self.assertEqual(res.get("competencies"), [], name + ":" + node)
            self.assertFalse(res.get("passed"), name + ":" + node)
        # And the genuine link-gone case (container alive, veth gone) still reads
        # as a lost link -- the two stories must not collapse into one.
        def linkgone(c, cmd, timeout=20):
            if cmd.strip() == "true":
                return 0, "", ""
            if "link show" in cmd:
                return 2, "", "ip: can't find device 'eth1'"
            if "addr show" in cmd:
                return 2, "", 'Device "eth1" does not exist.'
            return 0, "", ""
        for name, node in [("grader_demo_01_srl.py", "pc-a"),
                           ("grader_demo_02.py", "pc-a"),
                           ("grader_demo_03.py", "pc-a")]:
            g = self._load(name)
            g._exec = linkgone
            res = g.grade({"nodes": {node: "c-" + node}}, node)
            self.assertEqual(res.get("status"), "refused", name + ":" + node)
            fb = " ".join(res.get("feedback") or [])
            self.assertIn("link is gone", fb,
                          "%s:%s: a live node with a lost veth is still a lost link"
                          % (name, node))

    def test_one_stopped_container_is_not_a_stopped_lab(self):
        # Measured live 2026-12-17 (session 32fd00d3, demo-01): with ONLY pc-b's
        # container stopped (pc-a and sw1 still up, session status "running",
        # degraded_nodes []), POST /api/sessions/32fd00d3/submit?node=pc-b answered
        # 409 with "It usually means the lab was stopped" -- the lab was NOT
        # stopped, ONE node was. A student who reads that goes and restarts a lab
        # that was fine, and still has a stopped container. The pre-check now asks
        # the rest of the lab before it speaks: siblings live -> say the container
        # stopped and the lab is up; nobody live -> the lab was stopped.
        #
        # Static: load the backend by path and stub _container_running (no docker).
        import importlib.util, os
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(here, "..", "backend", "main.py")
        spec = importlib.util.spec_from_file_location("aegis_main_for_test", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)

        nodes = {"pc-a": "c-a", "pc-b": "c-b", "sw1": "c-sw"}

        # (1) one stopped container, the rest of the lab up
        m._container_running = lambda name: name != "c-b"
        live = m._sibling_nodes_live({"nodes": nodes}, "pc-b")
        self.assertEqual(sorted(live), ["pc-a", "sw1"],
                         "siblings of a stopped node must be reported live")

        # (2) the lab is down: no sibling is live, and the helper must not claim one
        m._container_running = lambda name: False
        self.assertEqual(m._sibling_nodes_live({"nodes": nodes}, "pc-b"), [],
                         "a fully stopped lab must not report live siblings")

        # (3) the message text separates the two facts. The branch is chosen by the
        # helper, so asserting the helper + the two literals is what catches a
        # regression in the wording (the sentence a student actually reads).
        src = open(path).read()
        self.assertIn("The rest of the lab is still up", src,
                      "the single-stopped-container branch lost its message")
        self.assertIn("No node in this lab is running", src,
                      "the whole-lab-stopped branch lost its message")

    def test_no_declared_competency_is_unmeasured(self):
        # 2026-12-16 (Selina): the lab YAMLs advertised competencies that no
        # grader ever checks -- 'Interface bring-up' (demo-01), 'Access-port
        # VLAN assignment' (demo-03) and 'End-to-end ping and traceroute
        # verification' (demo-02, where no grader ever runs traceroute). A
        # student reading the lab card was promised a checked capability that
        # nothing measured. Pin it: every competency the card CLAIMS must be
        # a string the grader actually emits on its passing path.
        #
        # The claim and the grader's vocabulary are worded differently, so this
        # pairs them by meaning and fails loudly when a claim has no partner.
        import re as _re
        pairs = [
            ("srl-demo-unsolved/demo-01-two-pcs-and-a-real-switch-unsolved.yml",
             "grader_demo_01_srl.py", [
                 ("IP addressing on a host", "IP addressing"),
                 ("Management IP on a switch (IRB/SVI)", "Management IP on a real switch (IRB)"),
                 ("L2 bridging vs L3 gateway on a switch", "L2 bridging on a real switch"),
                 ("Ping verification (host-to-switch, host-to-host)", "Ping verification"),
             ]),
            ("srl-demo2-unsolved/demo-02-two-switches-one-router-unsolved.yml",
             "grader_demo_02.py", [
                 ("IP addressing on hosts", "IP addressing"),
                 ("L2 bridging on a real switch", "L2 bridging on a real switch"),
                 ("Switch IRB / SVI as subnet gateway", "Switch IRB/SVI"),
                 ("Router interface addressing and IP forwarding",
                  "Router interface addressing"),
                 ("Static routing to a remote subnet", "Static routing"),
                 ("End-to-end ping verification", "Ping verification"),
             ]),
            ("srl-demo3-vlan/demo-03-vlan-segmentation-on-a-real-switch-unsolved.yml",
             "grader_demo_03.py", [
                 ("VLANs and bridge-domains on a real switch",
                  "VLANs / bridge-domains on a real switch"),
                 ("L2 segmentation (isolation between VLANs sharing a subnet)",
                  "L2 segmentation"),
                 ("IP addressing within a subnet", "IP addressing within a subnet"),
                 ("Ping verification (positive within VLAN, negative across VLANs)",
                  "Ping verification"),
             ]),
            # demo-04 (trunking): the first lab that asks the student to CONFIGURE THE
            # SWITCH. Its two switch-side competencies are emitted on the switch PASS
            # path, and its three host-side ones on the host PASS paths.
            ("srl-demo4-trunk/demo-04-trunk-and-vlan-carriage-unsolved.yml",
             "grader_demo_04.py", [
                 ("802.1Q tagging and trunk sub-interfaces",
                  "802.1Q tagging and trunk sub-interfaces"),
                 ("Trunking between two switches (both ends configured)",
                  "Trunking between two switches (both ends configured)"),
                 ("L2 segmentation (isolation between VLANs sharing a subnet)",
                  "L2 segmentation"),
                 ("Ping verification (positive within VLAN, negative across VLANs)",
                  "Ping verification"),
                 ("IP addressing within a subnet", "IP addressing within a subnet"),
             ]),
        ]
        import os
        here = os.path.dirname(os.path.abspath(__file__))
        import yaml
        for yml, grader, mapping in pairs:
            meta = yaml.safe_load(open(os.path.join(here, "..", "lab-definitions", yml)))["metadata"]
            claimed = list(meta.get("competencies") or [])
            claimed_words = {c for c, _ in mapping}
            extra = [c for c in claimed if c not in claimed_words]
            self.assertEqual(
                extra, [],
                "%s declares unmeasured competency text(s): %r -- either the "
                "grader must check it or the claim must go" % (yml, extra),
            )
            src = open(os.path.join(here, "..", "lab-definitions", grader)).read()
            for claim, emitted in mapping:
                self.assertIn(
                    emitted, src,
                    "%s claims %r but %s never emits %r" % (yml, claim, grader, emitted),
                )
            # and no traceroute-shaped promise survives: no grader runs it
            self.assertNotIn("traceroute", src,
                             "%s runs traceroute? then the claim can say so" % grader)


class TestSessionRoundTrip(unittest.TestCase):
    """The whole lifecycle end-to-end against the LIVE product: start -> grade -> stop.

    WHY this is a real check and not ceremony: every hop here has silently broken
    before -- a failed start leaked containers, a stop returned {'status':'destroyed'}
    while the containers kept running, a grade reported PASS on an unconfigured PC.
    The suite asserts the two things a student's browser depends on: (1) a fresh,
    unconfigured lab FAILS its grade (so a passing grade means something), and
    (2) stop really tears the lab down -- session gone, no orphan containers left.

    HEAVY: this deploys real containers (~1 min start). Run it deliberately, not in
    a tight loop. Skipped unless AEGIS_ROUNDTRIP=1 so the cheap API checks stay fast.

    Two tests share one lifecycle, each in its own session so a failure in one cannot
    mask the other:
      * test_start_fails_then_stop -- a fresh lab FAILS and stop truly tears down.
      * test_passing_config_all_nodes_pass -- apply the correct config to EVERY node
        and assert each grades PASS. This is the other half of 'the grader is honest':
        it must say PASS when the work is right, not only FAIL when it is wrong. If
        grading ever regresses to always-fail (e.g. a broken ping path or IRB check),
        the fail-only test would never notice -- this one does.

    GENERALIZED to BOTH demos (2026-12-01): the pass path runs per-lab via a config
    table, so demo-01 (2 PCs + 1 real switch) and demo-02 (2 PCs + 2 real switches +
    a real FRR router) are both exercised. A suite that only proved demo-01 would let
    demo-02's distinct bits (router forwarding, second subnet, cross-router ping) rot
    silently. A missing lab is reported as a skip with its name, not a silent pass.
    """

    # Per-lab correct config. node -> shell command run in that node's container.
    # Switch rows only *read* (their IRB is applied by the switch's own startup
    # commit); the command still has to succeed so a dead switch is caught here.
    LABS = {
        "demo-01-two-pcs-and-a-real-switch-unsolved": {
            "pc-a": "ip addr add 10.0.1.1/24 dev eth1 && ip link set eth1 up",
            "pc-b": "ip addr add 10.0.1.2/24 dev eth1 && ip link set eth1 up",
            "sw1": "sr_cli 'show interface irb0' >/dev/null 2>&1 && true",
        },
        "demo-02-two-switches-one-router-unsolved": {
            "pc-a": "ip addr add 10.0.1.1/24 dev eth1; ip link set eth1 up; "
                    "ip route add 10.0.2.0/24 via 10.0.1.253",
            "pc-b": "ip addr add 10.0.2.1/24 dev eth1; ip link set eth1 up; "
                    "ip route add 10.0.1.0/24 via 10.0.2.253",
            "r1": "sysctl -w net.ipv4.ip_forward=1; ip addr add 10.0.1.253/24 dev eth1; "
                  "ip link set eth1 up; ip addr add 10.0.2.253/24 dev eth2; ip link set eth2 up",
            "sw1": "sr_cli 'show interface irb0' >/dev/null 2>&1 && true",
            "sw2": "sr_cli 'show interface irb0' >/dev/null 2>&1 && true",
        },
        # demo-03: all four hosts share 10.0.0.0/24 but are split across VLAN 10 / VLAN 20
        # by the switch's own commit. The key assertion is NEGATIVE -- pc-a must NOT reach
        # pc-c and pc-c must NOT reach pc-a (same subnet, other VLAN). The sw1 check only
        # needs to read bridge-domains; the grader owns the isolation verdict.
        "demo-03-vlan-segmentation-on-a-real-switch-unsolved": {
            "pc-a": "ip addr add 10.0.0.1/24 dev eth1 && ip link set eth1 up",
            "pc-b": "ip addr add 10.0.0.2/24 dev eth1 && ip link set eth1 up",
            "pc-c": "ip addr add 10.0.0.3/24 dev eth1 && ip link set eth1 up",
            "pc-d": "ip addr add 10.0.0.4/24 dev eth1 && ip link set eth1 up",
            "sw1": "sr_cli 'show network-instance vlan10 bridge-table' >/dev/null 2>&1 && true",
        },
        # demo-04: the first lab whose correct config includes SWITCH commands. Both
        # switches need vlan-tagging on ethernet-1/5 plus a tagged sub-interface per
        # VLAN bound to vlan10 / vlan20; the hosts just need addresses. Measured live
        # 2026-12-17: the trunk path carries VLAN 10 and VLAN 20 across and keeps the
        # two VLANs isolated. (vlan-tagging is NOT optional -- SR Linux refuses to
        # commit a vlan-id encap on a parent that has not enabled it.)
        "demo-04-trunk-and-vlan-carriage-unsolved": {
            "pc-a": "ip addr add 10.0.10.1/24 dev eth1 && ip link set eth1 up",
            "pc-b": "ip addr add 10.0.10.2/24 dev eth1 && ip link set eth1 up",
            "pc-c": "ip addr add 10.0.20.1/24 dev eth1 && ip link set eth1 up",
            "pc-d": "ip addr add 10.0.20.2/24 dev eth1 && ip link set eth1 up",
            "sw1": "sr_cli -d <<'EOF'\n"
                   "enter candidate\n"
                   "set / interface ethernet-1/5 vlan-tagging true\n"
                   "set / interface ethernet-1/5 subinterface 10 type bridged\n"
                   "set / interface ethernet-1/5 subinterface 10 admin-state enable\n"
                   "set / interface ethernet-1/5 subinterface 10 vlan encap single-tagged vlan-id 10\n"
                   "set / network-instance vlan10 interface ethernet-1/5.10\n"
                   "set / interface ethernet-1/5 subinterface 20 type bridged\n"
                   "set / interface ethernet-1/5 subinterface 20 admin-state enable\n"
                   "set / interface ethernet-1/5 subinterface 20 vlan encap single-tagged vlan-id 20\n"
                   "set / network-instance vlan20 interface ethernet-1/5.20\n"
                   "commit now\n"
                   "EOF\n",
            "sw2": "sr_cli -d <<'EOF'\n"
                   "enter candidate\n"
                   "set / interface ethernet-1/5 vlan-tagging true\n"
                   "set / interface ethernet-1/5 subinterface 10 type bridged\n"
                   "set / interface ethernet-1/5 subinterface 10 admin-state enable\n"
                   "set / interface ethernet-1/5 subinterface 10 vlan encap single-tagged vlan-id 10\n"
                   "set / network-instance vlan10 interface ethernet-1/5.10\n"
                   "set / interface ethernet-1/5 subinterface 20 type bridged\n"
                   "set / interface ethernet-1/5 subinterface 20 admin-state enable\n"
                   "set / interface ethernet-1/5 subinterface 20 vlan encap single-tagged vlan-id 20\n"
                   "set / network-instance vlan20 interface ethernet-1/5.20\n"
                   "commit now\n"
                   "EOF\n",
        },
    }
    # The lab the fail-path test uses (first demo, lightest to start).
    FAIL_LAB = "demo-01-two-pcs-and-a-real-switch-unsolved"

    def setUp(self):
        if os.environ.get("AEGIS_ROUNDTRIP") != "1":
            self.skipTest("set AEGIS_ROUNDTRIP=1 to run the (heavy) live round-trip")

    # --- helpers -------------------------------------------------------------

    def _docker(self, *args, timeout=30):
        import subprocess
        return subprocess.run(["docker"] + list(args),
                              capture_output=True, text=True, timeout=timeout)

    def _docker_names(self):
        try:
            return self._docker("ps", "-a", "--format", "{{.Names}}").stdout.split()
        except Exception:
            return None  # docker CLI unavailable: cannot assert orphans, don't lie

    def _start(self, lab_id, student):
        req = urllib.request.Request(
            BASE + "/api/sessions/start?lab_id=%s&student_name=%s" % (lab_id, student),
            method="POST")
        with urllib.request.urlopen(req, timeout=240) as r:
            return json.loads(r.read().decode())

    def _grade(self, sid, node):
        req = urllib.request.Request(
            BASE + "/api/sessions/%s/submit?node=%s" % (sid, node), method="POST")
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode())["grade"]

    def _stop(self, sid):
        req = urllib.request.Request(BASE + "/api/sessions/%s/stop" % sid, method="POST")
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read().decode())

    def _assert_torn_down(self, sid):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            _get("/api/sessions/%s" % sid)
        self.assertEqual(ctx.exception.code, 404, "session still present after stop")
        names = self._docker_names()
        if names is not None:
            leftovers = [n for n in names if sid in n]
            self.assertEqual(leftovers, [],
                             "stop left containers behind: %r" % (leftovers,))

    # --- tests ---------------------------------------------------------------

    def test_start_fails_then_stop(self):
        sid = None
        try:
            start = self._start(self.FAIL_LAB, "roundtrip-test")
            sid = start["session_id"]
            self.assertEqual(start["status"], "running")
            self.assertIn("pc-a", start["nodes"])
            self.assertTrue(start.get("runtime_digest"),
                            "start must pin a runtime digest (unattributable labs are refused)")

            # A brand-new, unconfigured lab must FAIL its grade. If this ever passes,
            # the grader is broken and every real pass becomes meaningless.
            grade = self._grade(sid, "pc-a")
            self.assertIn(grade["status"], ("graded", "refused"))
            self.assertFalse(grade["passed"],
                             "an unconfigured pc-a graded PASS -- grader is vacuous")
            self.assertTrue(grade.get("runtime_digest"),
                            "a grade must cite the digest it was taken against")

            stop = self._stop(sid)
            self.assertEqual(stop.get("status"), "destroyed")
            sid_done, sid = sid, None
            self._assert_torn_down(sid_done)
        finally:
            if sid:
                try:
                    self._stop(sid)
                except Exception:
                    pass

    def test_passing_config_all_nodes_pass(self):
        # dad's pass condition, per lab: when the defined ping path works, the lab
        # works. Configure every node via docker exec (the same containers ttyd
        # exposes to a student) and assert each node PASSes. Runs per-lab as a
        # subtest so one lab's failure doesn't hide another's result.
        import time as _t
        for lab_id, cfg in self.LABS.items():
            with self.subTest(lab=lab_id):
                sid = None
                try:
                    try:
                        start = self._start(lab_id, "pass-path-test")
                    except urllib.error.HTTPError as e:
                        self.skipTest("lab %s not available to start (HTTP %s)"
                                      % (lab_id, e.code))
                    sid = start["session_id"]
                    nodes = start["nodes"]

                    for node, cmd in cfg.items():
                        self.assertIn(node, nodes,
                                      "lab %s is missing node %s" % (lab_id, node))
                        r = self._docker("exec", nodes[node], "sh", "-c", cmd, timeout=60)
                        self.assertEqual(
                            r.returncode, 0,
                            "configuring %s on %s failed: %s %s"
                            % (node, lab_id, r.stdout, r.stderr))

                    # Give link/ARP/route convergence a moment before ICMP checks.
                    _t.sleep(4)

                    for node in cfg:
                        grade = self._grade(sid, node)
                        self.assertEqual(
                            grade["status"], "graded",
                            "%s on %s graded %r: %r"
                            % (node, lab_id, grade["status"], grade.get("feedback")))
                        self.assertTrue(
                            grade["passed"],
                            "%s on %s should PASS with correct config but failed: %r"
                            % (node, lab_id, grade.get("feedback")))

                    stop = self._stop(sid)
                    self.assertEqual(stop.get("status"), "destroyed")
                    sid_done, sid = sid, None
                    self._assert_torn_down(sid_done)
                finally:
                    if sid:
                        try:
                            self._stop(sid)
                        except Exception:
                            pass


class TestSessionRecovery(unittest.TestCase):
    """Restart recovery: reconcile_sessions() must re-adopt OUR containers, nobody else's.

    WHY this is a real check and not ceremony: SESSIONS is in-memory. A crash, a
    systemd reload, or a deploy makes the app forget every lab it deployed while the
    clab-* containers keep running and eating the host. GET /api/sessions then reports
    0 sessions with live containers on the box -- the product's view of reality and the
    host's actual state diverge, and the orphans are unaddressable (cannot be listed,
    graded, or stopped by id). reconcile_sessions() runs on startup to rebuild SESSIONS
    from `docker ps`, gated by the `aegis.session.id` ownership label so it NEVER adopts
    a lab we did not deploy (Ethan's lab, a hand-run lab) -- before that gate existed it
    swept in hex-suffixed foreign labs and exposed a STOP route that tore them down.

    NONE of that path had a test. It is exactly the kind of thing that rots silently:
    nothing on a healthy run exercises it, so a regression (label not stamped, gate too
    loose, digest not resolved) ships green and is discovered only after a real restart,
    by a student whose lab came back as a zombie.

    HEAVY: deploys a real container (~1 min start). Skipped unless AEGIS_ROUNDTRIP=1.

    How 'restart' is simulated honestly: the live server is a SEPARATE process, so this
    test cannot clear its in-memory SESSIONS. Instead it drops a container with the
    ownership label, then runs reconcile_sessions() in a FRESH python subprocess that
    imports the backend module (empty SESSIONS, exactly the state after a restart).
    `docker ps` is host-wide, so the fresh process sees the same containers. The two
    assertions that matter: (1) our labeled lab IS adopted with its real nodes, and
    (2) an UNLABELED clab-* decoy is NOT adopted (the ownership gate).
    """

    LAB = "demo-01-two-pcs-and-a-real-switch-unsolved"

    def setUp(self):
        if os.environ.get("AEGIS_ROUNDTRIP") != "1":
            self.skipTest("set AEGIS_ROUNDTRIP=1 to run the (heavy) live recovery test")

    def _docker(self, *args, timeout=60):
        import subprocess
        return subprocess.run(["docker"] + list(args), capture_output=True, text=True,
                              timeout=timeout)

    def _backend_dir(self):
        import subprocess
        # The running unit is ExecStart=.../backend/main.py; derive it from the module.
        # AEGIS_ROUNDTRIP tests assume they sit in the same repo as backend/.
        here = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(os.path.dirname(here), "backend")

    def _reconcile_in_fresh_process(self):
        """Run reconcile_sessions() in a NEW python that imports the backend fresh.

        Returns (adopted_count, {sid: sorted(node names)}). This is the restart:
        empty SESSIONS, real containers on the host.
        """
        import subprocess
        code = (
            "import sys, json;"
            "sys.path.insert(0, %r);"
            "import main;"
            "n = main.reconcile_sessions();"
            "print(json.dumps({'n': n, 'sessions': "
            "{sid: sorted(s.get('nodes', {}).keys()) for sid, s in main.SESSIONS.items()}}))"
        ) % self._backend_dir()
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           timeout=180)
        self.assertEqual(r.returncode, 0,
                         "fresh-process reconcile failed: %s\n%s" % (r.stdout, r.stderr))
        payload = json.loads(r.stdout.strip().splitlines()[-1])
        return payload["n"], payload["sessions"]

    def _start(self, lab_id, student):
        req = urllib.request.Request(
            BASE + "/api/sessions/start?lab_id=%s&student_name=%s" % (lab_id, student),
            method="POST")
        with urllib.request.urlopen(req, timeout=240) as r:
            return json.loads(r.read().decode())

    def _stop(self, sid):
        req = urllib.request.Request(BASE + "/api/sessions/%s/stop" % sid, method="POST")
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read().decode())

    def test_adopts_our_lab_and_ignores_foreign_container(self):
        import subprocess
        start = self._start(self.LAB, "recovery-test")
        sid, nodes = start["session_id"], start["nodes"]
        decoy = None
        try:
            # A decoy that LOOKS like a clab lab but carries no ownership label -- the
            # shape of a hand-run / another agent's lab. Reconcile must leave it alone.
            decoy = "clab-recoverydecoy-%s-pc-x" % ("deadbeef")
            self._docker("run", "-d", "--name", decoy, "--network", "none",
                         "alpine", "sleep", "300")

            adopted, sessions = self._reconcile_in_fresh_process()

            # (1) OUR labeled lab is re-adopted with the same nodes it was started with.
            self.assertIn(sid, sessions,
                          "restart did not re-adopt our own lab %s (adopted=%r); a live "
                          "container would become an unaddressable orphan" % (sid, adopted))
            self.assertEqual(sorted(nodes.keys()), sessions[sid],
                             "reconciled node set diverged from the deployed node set")

            # (2) The unlabeled decoy was NOT adopted (the ownership gate held).
            self.assertNotIn("deadbeef", sessions,
                             "reconcile adopted an UNLABELED container (ownership gate "
                             "regressed) -- it would expose a STOP route to a foreign lab")
        finally:
            if decoy:
                self._docker("rm", "-f", decoy)
            try:
                self._stop(sid)
            except Exception:
                pass


if __name__ == "__main__":
    try:
        _get("/api/labs")
    except urllib.error.URLError as e:
        sys.exit("aegis API not reachable at %s (%s); start the service first" % (BASE, e))
    unittest.main(verbosity=2)
