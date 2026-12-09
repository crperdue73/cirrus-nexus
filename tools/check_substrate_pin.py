#!/usr/bin/env python3
"""Check that the substrate image the PRODUCT WOULD ACCEPT is the one DOCKER ACTUALLY HAS.

Why this exists: the grading gate does not trust a tag. `_resolve_runtime_digest_once()`
(backend/main.py) builds a live layer-chain digest for the AEGIS substrate, then accepts
it ONLY if it is in `_pinned_substrate_digests()` -- the set install.sh published into
`assets/installed-image-id.txt`. If the live digest is not in that set, resolution returns
"" and every session on that substrate refuses to grade.

That set is an install-time snapshot. Docker is not. Anything that changes the image under
the tag after install -- a rebuild that missed the record, a hand `docker pull`, a rebuilt
aegis/srlinux, an operator deleting and re-pulling -- leaves the tag present and the pin
stale. Nothing in this repo compared the two, so the failure mode was: labs start, and every
submit refuses, hours later, with a message about a runtime digest that sounds like a code
bug. Measured 2026-11-26: this host agrees; the check exists so the NEXT host cannot disagree
silently.

What it compares, and how the values are computed:
  install.sh computes layers_sha256 as `printf '%s' "$(docker image inspect ... '{{range .RootFS.Layers}}{{.}} {{end}}' | tr -d ' ')"` | sha256sum,
  i.e. the RootFS layer digests CONCATENATED WITH NO SEPARATOR (the `tr -d ' '` deletes the
  spaces the format inserts; command substitution strips the trailing newline). This tool
  reproduces that byte-for-byte rather than "equivalently" -- a hash computed a slightly
  different way is a different hash, and would cry wolf forever. (2026-11-27: it did exactly
  that -- the earlier version joined layers with spaces and reported a healthy install as
  stale. Fixed to join with '' matching `tr -d ' '`.)

Substrates checked: every `sha256:<layers>` in installed_substrate_digests (the key
_pinned_substrate_digests() actually reads), plus the legacy installed_layers_sha256 when the
set key is absent, matching main.py's own fallback. Which docker image is being asked about is
decided by the deployment itself: the substrate tag comes from backend/main.py's
AEGIS_SUBSTRATE_IMAGE plus any aegis/* image the installed pin claims; the pin cannot be
tested without knowing which image it is supposed to describe.

Exit 0 = every digest the pin accepts is reachable: at least one live image matches each, and
         no pinned digest is unmatched.
Exit 1 = a pinned digest matches no local image (the pin is stale: the product would refuse
         to grade), or the pin names no digest at all (nothing to verify), or docker is
         unreadable (cannot verify is not verified).

Usage, from the repo root:
    python3 tools/check_substrate_pin.py
    python3 tools/check_substrate_pin.py --pin /opt/aegis/assets/installed-image-id.txt
    python3 tools/check_substrate_pin.py --json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PIN = Path("/opt/aegis/assets/installed-image-id.txt")
DEFAULT_MAIN = Path("/opt/aegis/backend/main.py")

failures: list[str] = []
passes = 0
notes: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global passes
    if ok:
        passes += 1
        print(f"PASS  {name}")
    else:
        failures.append(f"{name}{(' :: ' + detail) if detail else ''}")
        print(f"FAIL  {name}{(' :: ' + detail) if detail else ''}")


def layers_sha(layers: list[str]) -> str:
    """Reproduce install.sh's layers_sha256 EXACTLY: digests CONCATENATED, no separator.

    install.sh does `docker image inspect ... --format '{{range .RootFS.Layers}}{{.}} {{end}}'`
    (which emits each digest followed by one space) into $(...), then pipes through
    `tr -d ' '` (deletes the spaces) before sha256sum. Command substitution strips the
    trailing newline. Net effect: sha256 over the digests joined with NO separator.

    2026-11-27: this function used to join with one space per layer, which is NOT what the
    product computes -- it made a healthy install report as a stale pin (false FAIL).
    backend/main.py:_image_layers_sha documents the same trap (a pipeline appends a
    newline and disagrees with the installer). Mirrored here byte-for-byte, `tr -d ' '`
    semantics reproduced as join(''): spaces deleted, nothing inserted.
    """
    blob = "".join(layers)
    return hashlib.sha256(blob.encode("utf-8", "surrogateescape")).hexdigest()


def parse_pin(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def accepted_digests(pin: dict[str, str]) -> set[str]:
    """The set main.py accepts, built the same way _pinned_substrate_digests() builds it.

    A literal `UNPINNED` (as frr-image.pin uses) is NOT a digest -- it is a marker meaning
    "never measured". Folding it in would make the check blame docker for a value that was
    never a hash, so it is dropped here and surfaces as "names no digest" instead. Backend
    parity is unaffected: a real install record never contains `UNPINNED`, and if one did,
    no live chain could equal it, so the product would refuse either way.
    """
    digests: set[str] = set()
    for raw in (pin.get("installed_substrate_digests", "").split()
                + [pin.get("installed_layers_sha256", "")]):
        d = raw.strip()
        if not d or d.upper() == "UNPINNED":
            continue
        digests.add(d if d.startswith("sha256:") else f"sha256:{d}")
    return digests


def substrate_tag(main_py: Path) -> str:
    """The tag the backend treats as the pinned AEGIS substrate. Never guessed silently."""
    try:
        text = main_py.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r'^AEGIS_SUBSTRATE_IMAGE\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    return m.group(1) if m else ""


def docker(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60)


def image_layers(ref: str) -> list[str] | None:
    p = docker(["image", "inspect", ref, "--format", "{{json .RootFS.Layers}}"])
    if p.returncode != 0:
        return None
    try:
        layers = json.loads(p.stdout or "null")
    except json.JSONDecodeError:
        return None
    return [str(x) for x in layers] if isinstance(layers, list) else None


def label(ref: str, key: str) -> str:
    p = docker(["image", "inspect", ref, "--format", f'{{{{index .Config.Labels "{key}"}}}}'])
    return p.stdout.strip() if p.returncode == 0 else ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pin", default=str(DEFAULT_PIN))
    ap.add_argument("--main", default=str(DEFAULT_MAIN))
    args = ap.parse_args()

    if docker(["version", "--format", "{{.Server.Version}}"]).returncode != 0:
        check("docker daemon is reachable", False,
              "cannot verify an image pin without asking docker what it has")
        print("\n1 PASS, %d FAIL" % len(failures))
        return 1
    check("docker daemon is reachable", True)

    pin_path = Path(args.pin)
    if not pin_path.is_file():
        check("install record exists", False,
              f"{pin_path} absent -- no session on a pinned substrate can grade")
        print(f"\n{passes} PASS, {len(failures)} FAIL")
        return 1
    check("install record exists", True, "")
    pin = parse_pin(pin_path)
    print(f"      pin: {pin_path}")

    accepted = accepted_digests(pin)
    if not accepted:
        check("install record names at least one digest", False,
              "no installed_substrate_digests and no installed_layers_sha256 (empty or UNPINNED)")
        print(f"\n{passes} PASS, {len(failures)} FAIL")
        return 1
    check("install record names at least one digest", True,
          f"{len(accepted)} digest(s) accepted")

    tag = substrate_tag(Path(args.main))
    if not tag:
        check("backend names its pinned substrate tag", False,
              f"no AEGIS_SUBSTRATE_IMAGE in {args.main}")
        print(f"\n{passes} PASS, {len(failures)} FAIL")
        return 1
    check("backend names its pinned substrate tag", True, tag)
    print(f"      substrate tag: {tag}")

    # Every candidate image that could be the one the pin describes: the backend's tag,
    # and any aegis/* image the record itself implies. Extra images only add chances to
    # match; they can never make a stale pin pass, because each accepted digest must still
    # be matched by a real layer chain.
    candidates = [tag]
    for extra in ("aegis/srlinux:latest",):
        if extra not in candidates:
            candidates.append(extra)

    live: dict[str, str] = {}
    for ref in candidates:
        layers = image_layers(ref)
        if layers is None:
            notes.append(f"{ref} not present locally")
            continue
        sha = layers_sha(layers)
        live[ref] = sha
        print(f"      live {ref}: {len(layers)} layer(s), layers_sha256 {sha[:16]}...")
        img_dockerfile = label(ref, "aegis.frr.dockerfile.sha256")
        pinned_dockerfile = pin.get("installed_dockerfile_sha256", "")
        if img_dockerfile and pinned_dockerfile:
            check(
                f"{ref} was built from the Dockerfile the record names",
                img_dockerfile == pinned_dockerfile,
                f"image label {img_dockerfile[:12]} != record {pinned_dockerfile[:12]} "
                f"(image was rebuilt from different source than the record describes)",
            )

    if not live:
        check("at least one substrate image exists locally", False,
              f"none of {candidates} present -- labs cannot start")
        print(f"\n{passes} PASS, {len(failures)} FAIL")
        return 1
    check("at least one substrate image exists locally", True)

    live_set = set(live.values())
    stale = sorted(d for d in accepted if d[len("sha256:"):] not in live_set)
    check(
        "every digest the product accepts is the layer chain docker actually has",
        not stale,
        "; ".join(
            f"pinned {d[:20]}... matches no local image -- sessions on this substrate will "
            f"start and then REFUSE to grade (re-run install.sh to republish the record)"
            for d in stale
        ),
    )

    print()
    if notes:
        for n in notes:
            print(f"NOTE  {n}")
    if failures:
        print(f"{passes} PASS, {len(failures)} FAIL -- the install record and docker disagree:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"{passes} PASS, 0 FAIL -- the record the grader trusts describes the image docker has.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
