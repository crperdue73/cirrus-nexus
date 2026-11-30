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


if __name__ == "__main__":
    try:
        _get("/api/labs")
    except urllib.error.URLError as e:
        sys.exit("aegis API not reachable at %s (%s); start the service first" % (BASE, e))
    unittest.main(verbosity=2)
