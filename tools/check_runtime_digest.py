#!/usr/bin/env python3
"""Witness: `_resolve_runtime_digest_once` attributes exactly the substrate a grade cites.

WHY THIS EXISTS
===============
`resolve_runtime_digest` / `_resolve_runtime_digest_once` decide *what identity a grade is cited
against*. `grade_config` refuses to grade when the live digest differs from the session's pinned
digest, so a wrong answer here is either a grade cited against the wrong substrate or a good lab
that can never be graded. The decision tree is several branches over docker reads:

  * node runs the pinned `aegis/frr` tag (or carries its label) -> its layer-chain digest is the id
  * NO substrate node in the lab                                -> `aegis-less:<sha256>` over all nodes
  * TWO different substrate digests in one lab                  -> "" (genuinely ambiguous)
  * one substrate, not in the installer's published set         -> "" (unattributable, e.g. stale image)
  * one substrate, in the published set                         -> that digest
  * a substrate node whose digest cannot be read                -> "" (refuse, not a pass)
  * no installer pin on this host                               -> "" (unattributable)

None of this had a unit. It is the highest-value path: the identity the whole grading contract rests on.

WHAT THIS CHECKS (fake docker + stubbed _installed_pin; no real container, no image):
  1. one substrate node matching the pin            -> returns that digest
  2. one substrate node NOT in the pin set          -> "" (refuse: stale/foreign image)
  3. no substrate (two alpine PCs)                  -> aegis-less:<sha256>, deterministic, order-indep.
  4. one substrate node whose digest is unreadable  -> "" (refuse, NOT an aegis-less fallthrough)
  5. two DISTINCT substrate digests in one lab      -> "" (ambiguous)
  6. no installer pin on the host                   -> "" (unattributable)

Assertions 2, 4, 5, 6 are the honesty controls: a foreign, unreadable or ambiguous substrate must
REFUSE, never be cited or silently downgraded to aegis-less. Assertion 3 proves the aegis-less hash is
stable content identity, not iteration order.

Usage:  python3 tools/check_runtime_digest.py     # rc=0 when every assertion holds
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))


class _Result:
    def __init__(self, rc: int, out: str = "", err: str = ""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _layers_sha(chain: str) -> str:
    """Reproduce main._image_layers_sha for a given raw RootFS.Layers stdout string."""
    return hashlib.sha256(chain.replace(" ", "").rstrip("\n").encode()).hexdigest()


class FakeDocker:
    """Answers the docker reads `_resolve_runtime_digest_once` makes.

    images: tag -> {"chain": <RootFS.Layers stdout> or None (unreadable), "substrate": bool}
    A container maps to an image by `containers` (container -> tag). Two containers may share a tag
    (same digest) or use distinct tags (distinct digests) to exercise the ambiguous branch.
    """

    def __init__(self, containers: dict[str, str], images: dict[str, dict]):
        self.containers = containers          # container -> tag
        self.images = images                  # tag -> {"chain":..., "substrate":...}

    def __call__(self, cmd, *a, **kw):
        c = list(cmd)
        if c[:2] == ["docker", "inspect"]:
            container = c[2]
            tag = self.containers.get(container)
            if tag is None:
                return _Result(1, "", "no such container")
            return _Result(0, f"id::{tag}", "")     # .Image -> "id::<tag>"
        if c[:3] == ["docker", "image", "inspect"]:
            iid = c[3]
            fmt = c[c.index("--format") + 1] if "--format" in c else ""
            tag = iid.split("id::", 1)[-1] if iid.startswith("id::") else iid
            spec = self.images.get(tag, {})
            substrate = spec.get("substrate", False)
            if "RepoTags" in fmt:
                return _Result(0, f'["{tag}"]', "")
            if "RepoDigests" in fmt:
                return _Result(0, "[]", "")          # local-only image
            if "aegis.frr.dockerfile.sha256" in fmt:
                return _Result(0, ("deadbeef" if substrate else "<no value>"), "")
            if "RootFS.Layers" in fmt:
                chain = spec.get("chain")
                if chain is None:
                    return _Result(1, "", "unreadable")
                return _Result(0, chain, "")
            return _Result(0, "", "")
        return _Result(127, "", f"stub: unexpected {c!r}")


def run(containers_pairs, images, pin_record):
    import main as m
    orig_run, orig_pin = subprocess.run, m._installed_pin
    subprocess.run = FakeDocker(dict(containers_pairs), images)
    m._installed_pin = lambda: pin_record
    try:
        # `containers` maps node-name -> CONTAINER name (what _container_image inspects).
        # The node name and container name are the same string in this witness.
        node_to_container = {name: name for name in containers_pairs}
        return m._resolve_runtime_digest_once(node_to_container)
    finally:
        subprocess.run = orig_run
        m._installed_pin = orig_pin


def main() -> int:
    SUB_CHAIN = "sha256:aaa sha256:bbb "          # spaces stripped, trailing ws trimmed by the code
    SUB_DIGEST = "sha256:" + _layers_sha(SUB_CHAIN)
    pin_ok = {"installed_layers_sha256": SUB_DIGEST}
    pin_foreign = {"installed_layers_sha256": "sha256:" + "0" * 64}
    sub_img = {"chain": SUB_CHAIN, "substrate": True}

    # --- 1. one substrate node matching the pin -> that digest ---
    got = run({"sw1": "aegis/frr:latest"}, {"aegis/frr:latest": sub_img}, pin_ok)
    check("substrate node matching the pin -> its digest", got == SUB_DIGEST, f"got={got}")

    # --- 2. substrate node NOT in the pin set -> refuse (CONTROL) ---
    got = run({"sw1": "aegis/frr:latest"}, {"aegis/frr:latest": sub_img}, pin_foreign)
    check("substrate not in the installer pin set -> refuse ''", got == "", f"got={got}")

    # --- 3. no substrate (two alpine PCs) -> aegis-less, deterministic, order-independent ---
    alpine = {"chain": "layer-alpine ", "substrate": False}
    got1 = run({"pc-a": "alpine:latest", "pc-b": "alpine:latest"},
               {"alpine:latest": alpine}, pin_ok)
    got2 = run({"pc-b": "alpine:latest", "pc-a": "alpine:latest"},
               {"alpine:latest": alpine}, pin_ok)
    check("no substrate -> aegis-less identity",
          got1.startswith("aegis-less:") and len(got1) > len("aegis-less:"), f"got={got1}")
    check("aegis-less is deterministic (same content, same hash)", got1 == got2, f"{got1} vs {got2}")

    # --- 4. substrate node whose digest is unreadable -> refuse (CONTROL) ---
    got = run({"sw1": "aegis/frr:latest"},
              {"aegis/frr:latest": {"chain": None, "substrate": True}}, pin_ok)
    check("substrate digest unreadable -> refuse '' (not aegis-less)", got == "", f"got={got}")

    # --- 5. two distinct substrate digests -> "" (ambiguous) ---
    # Two tags, each substrate, each with a DIFFERENT layer chain -> two distinct digests.
    # Put BOTH digests in the pin set, so the ONLY reason to refuse is the ambiguity itself --
    # otherwise the pin-membership check would mask a missing ambiguity check.
    d1 = "sha256:" + _layers_sha("sha256:aaa ")
    d2 = "sha256:" + _layers_sha("sha256:zzz ")
    got = run({"sw1": "aegis/frr:latest", "sw2": "aegis/frr:alt"},
              {"aegis/frr:latest": {"chain": "sha256:aaa ", "substrate": True},
               "aegis/frr:alt":    {"chain": "sha256:zzz ", "substrate": True}},
              {"installed_substrate_digests": f"{d1} {d2}"})
    check("two distinct substrate digests -> refuse '' (ambiguous)", got == "", f"got={got}")

    # --- 6. no installer pin -> "" (unattributable) ---
    got = run({"sw1": "aegis/frr:latest"}, {"aegis/frr:latest": sub_img}, {})
    check("no installer pin -> refuse ''", got == "", f"got={got}")

    n_fail = 0
    for ok, name, detail in RESULTS:
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  :: " + detail))
        n_fail += 0 if ok else 1
    print(f"\n{len(RESULTS) - n_fail}/{len(RESULTS)} assertions hold")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
