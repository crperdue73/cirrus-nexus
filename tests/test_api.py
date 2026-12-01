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
    """
    LAB = "demo-01-two-pcs-and-a-real-switch-unsolved"

    def setUp(self):
        if os.environ.get("AEGIS_ROUNDTRIP") != "1":
            self.skipTest("set AEGIS_ROUNDTRIP=1 to run the (heavy) live round-trip")

    def _docker_names(self):
        try:
            import subprocess
            out = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"],
                                 capture_output=True, text=True, timeout=30)
            return out.stdout.split()
        except Exception:
            return None  # docker CLI unavailable: cannot assert orphans, don't lie

    def test_start_grade_stop_leaves_nothing_behind(self):
        sid = None
        try:
            req = urllib.request.Request(
                BASE + "/api/sessions/start?lab_id=%s&student_name=roundtrip-test" % self.LAB,
                method="POST")
            with urllib.request.urlopen(req, timeout=180) as r:
                start = json.loads(r.read().decode())
            sid = start["session_id"]

            self.assertEqual(start["status"], "running")
            self.assertIn("pc-a", start["nodes"])
            self.assertTrue(start.get("runtime_digest"),
                            "start must pin a runtime digest (unattributable labs are refused)")

            # A brand-new, unconfigured lab must FAIL its grade. If this ever passes,
            # the grader is broken and every real pass becomes meaningless.
            req = urllib.request.Request(
                BASE + "/api/sessions/%s/submit?node=pc-a" % sid, method="POST")
            with urllib.request.urlopen(req, timeout=120) as r:
                grade = json.loads(r.read().decode())["grade"]
            self.assertIn(grade["status"], ("graded", "refused"))
            self.assertFalse(grade["passed"],
                             "an unconfigured pc-a graded PASS -- grader is vacuous")
            self.assertTrue(grade.get("runtime_digest"),
                            "a grade must cite the digest it was taken against")

            # Stop must really tear down: 200 destroyed, session gone, no orphans.
            req = urllib.request.Request(BASE + "/api/sessions/%s/stop" % sid, method="POST")
            with urllib.request.urlopen(req, timeout=180) as r:
                stop = json.loads(r.read().decode())
            self.assertEqual(stop.get("status"), "destroyed")

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                _get("/api/sessions/%s" % sid)
            self.assertEqual(ctx.exception.code, 404, "session still present after stop")
            sid_done = sid
            sid = None

            names = self._docker_names()
            if names is not None:
                leftovers = [n for n in names if sid_done in n]
                self.assertEqual(leftovers, [],
                                 "stop left containers behind: %r" % (leftovers,))
        finally:
            # Best-effort cleanup so a failed assertion can't leak a running lab.
            if sid:
                try:
                    req = urllib.request.Request(BASE + "/api/sessions/%s/stop" % sid, method="POST")
                    urllib.request.urlopen(req, timeout=180).close()
                except Exception:
                    pass


if __name__ == "__main__":
    try:
        _get("/api/labs")
    except urllib.error.URLError as e:
        sys.exit("aegis API not reachable at %s (%s); start the service first" % (BASE, e))
    unittest.main(verbosity=2)
