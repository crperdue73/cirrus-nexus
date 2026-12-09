#!/usr/bin/env python3
"""Check that the code the SERVICE ACTUALLY RUNS matches the code in this repo.

Why this exists: on 2026-11-24 19:00 the running product was measured two weeks
behind its own repository. The systemd unit serves /opt/aegis; every fix for a
fortnight had been committed to the git tree and never installed. The live server
therefore answered a no-such-node submit with a reason but WITHOUT the "this is
not a verdict about your configuration" reassurance that had been in the repo
since 2026-11-22, and both shipped graders were missing the 2026-11-15
`_switch_not_examinable` guard. Two labs still graded clean, so nothing looked
wrong. "Committed" was silently passing for "shipped".

What this asks: for every deployment-relevant file, is the copy on disk under the
unit's WorkingDirectory byte-identical to the repo copy? A divergence is not a
style opinion -- it means a student is being served code nobody reviewed in the
tree, or a fix the tree says exists is not actually live.

Second question (added 2026-11-26): every `startup-config:` path a DEPLOYED topology
names -- exist it, and does its content match the repo? Those assets are how a switch
knows what to boot, and until now they were the one class of file this check reported
as a harmless NOTE. Stale is worse than missing: missing is refused at startup, stale
boots and grades against expectations the tree no longer holds.

Exit 0 = the deployed tree matches the repo for every compared file.
Exit 1 = at least one file differs, is missing from the deployment, or the
         deployment path could not be determined / read.

Usage, from the repo root:
    python3 tools/check_deploy_sync.py
    python3 tools/check_deploy_sync.py --deploy-root /opt/aegis
    python3 tools/check_deploy_sync.py --unit /etc/systemd/system/aegis.service

The deploy root is resolved from the unit's WorkingDirectory, then ExecStart's
script path, then the AEGIS_DEPLOY_ROOT environment variable. Nothing is assumed:
if the unit cannot be read and no root is given, this FAILS rather than skipping,
because a sync check that cannot find the deployment is the exact blind spot it
was written to close.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_UNIT = Path("/etc/systemd/system/aegis.service")

# Files whose content changes what a student receives. Deliberately explicit:
# a glob would silently stop covering a file that gets renamed, and then the
# check would keep passing while that file drifted.
DEPLOY_PATHS = [
    "backend/main.py",
    "lab-definitions/grader_demo_01_srl.py",
    "lab-definitions/grader_demo_02.py",
    "start_server.py",
    "requirements.txt",
]

# Trees that must be compared whole, not file-by-file. `install.sh` copies all of
# lab-definitions/ (lab guides, topologies, per-lab assets), and a student reads
# every bit of it -- a stale lab .md that still says "IRBs arrive pre-configured"
# is exactly as wrong as a stale grader. Listing individual files here is how the
# 2026-11-24 drift hid: the two graders matched while three lab-doc/topology files
# did not. Extensions that are never product content are skipped.
DEPLOY_TREES = [
    "lab-definitions",
]
SKIP_SUFFIXES = (".pyc",)
SKIP_DIRS = {"__pycache__", ".git"}

def _is_skipped(p: Path) -> bool:
    if any(part in SKIP_DIRS for part in p.parts):
        return True
    if p.name.endswith(SKIP_SUFFIXES):
        return True
    # editor/operator backups are not product content
    return ".bak-" in p.name

failures: list[str] = []
passes = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global passes
    if ok:
        passes += 1
        print(f"PASS  {name}")
    else:
        failures.append(f"{name}{(' :: ' + detail) if detail else ''}")
        print(f"FAIL  {name}{(' :: ' + detail) if detail else ''}")


def _digest(p: Path) -> str | None:
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return None


def resolve_deploy_root(unit: Path, explicit: str | None) -> tuple[Path | None, str]:
    """Return (root, how_it_was_found). Never guesses silently."""
    if explicit:
        return Path(explicit), "--deploy-root"
    env = os.environ.get("AEGIS_DEPLOY_ROOT")
    if env:
        return Path(env), "AEGIS_DEPLOY_ROOT"
    try:
        text = unit.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return None, f"unit unreadable ({e.__class__.__name__})"
    m = re.search(r"^WorkingDirectory=(.+)$", text, re.MULTILINE)
    if m:
        return Path(m.group(1).strip()), f"{unit} WorkingDirectory"
    m = re.search(r"^ExecStart=.*?(/\S+\.py)", text, re.MULTILINE)
    if m:
        # ExecStart runs <root>/backend/main.py -> the deployment root is the
        # directory two levels up from the script, not the script's parent.
        script = Path(m.group(1).strip())
        return script.parent.parent, f"{unit} ExecStart"
    return None, f"no WorkingDirectory/ExecStart in {unit}"


def _tree_files(root: Path, rel: str) -> dict[str, str]:
    """rel-path -> sha256 for every product file under root/rel."""
    base = root / rel
    out: dict[str, str] = {}
    if not base.is_dir():
        return out
    for p in base.rglob("*"):
        if not p.is_file() or _is_skipped(p.relative_to(root)):
            continue
        digest = _digest(p)
        if digest is not None:
            out[str(p.relative_to(root))] = digest
    return out


def _check_tree(deploy: Path, rel: str) -> None:
    """Compare a whole deployed tree against the repo, both directions.

    Two failure shapes matter and neither is cosmetic:
      - differing content  -> a student is served an older/other version
      - repo-only file     -> a file the repo ships was never installed
    Deploy-only files are NOT failed: operators may drop local assets there on
    purpose. They are reported as a note so they are visible, not punished.
    """
    if not (ROOT / rel).is_dir():
        check(f"repo has {rel}/", False, "listed in DEPLOY_TREES but absent")
        return
    repo_files = _tree_files(ROOT, rel)
    dep_files = _tree_files(deploy, rel)
    if not dep_files:
        check(f"{rel}/ is deployed", False, f"nothing found under {deploy / rel}")
        return

    differing = sorted(k for k in repo_files.keys() & dep_files.keys()
                       if repo_files[k] != dep_files[k])
    missing = sorted(repo_files.keys() - dep_files.keys())
    extra = sorted(dep_files.keys() - repo_files.keys())

    check(
        f"every file in {rel}/ matches the repo ({len(repo_files)} compared)",
        not differing,
        ", ".join(differing[:6]) + (" ..." if len(differing) > 6 else ""),
    )
    check(
        f"every repo file in {rel}/ is deployed",
        not missing,
        ", ".join(missing[:6]) + (" ..." if len(missing) > 6 else ""),
    )
    if extra:
        print(f"NOTE  {len(extra)} deploy-only file(s) under {rel}/ (not a failure, "
              f"just not in the repo): {', '.join(extra[:6])}"
              + (" ..." if len(extra) > 6 else ""))


_STARTUP_CONFIG_RE = re.compile(
    r"^[ \t]*startup-config:[ \t]*(\S+)", re.MULTILINE)


def _startup_configs(topo: Path) -> list[str]:
    """Every startup-config path a topology names, relative to the topology's dir.

    Mirrors install.sh's own post-install verification deliberately (grep, not YAML)
    so the check and the installer cannot disagree about what "present" means.
    """
    try:
        text = topo.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return _STARTUP_CONFIG_RE.findall(text)


def _check_startup_configs(deploy: Path, repo: Path) -> None:
    """Every startup-config a deployed topology names must exist AND match the repo.

    Existence alone is not enough. The backend refuses a lab whose startup-config is
    missing, so a MISSING file is loud -- but a PRESENT, STALE one is silent: the lab
    starts, the switch boots the wrong config, and the student is graded against
    expectations the tree no longer holds. Assets were exactly the gap the 2026-10-24
    installer fix closed for installation; this is the same gap for drift.
    """
    topo_files = _tree_files(deploy, "lab-definitions")
    named = 0
    for rel in sorted(topo_files):
        if not rel.endswith(".yml"):
            continue
        base = Path(rel).parent
        for cfg in _startup_configs(deploy / rel):
            named += 1
            target_rel = base / cfg
            target = deploy / target_rel
            if not target.is_file():
                check(
                    f"startup-config {cfg} named by {rel} exists in the deployment",
                    False,
                    f"missing at {target} (that lab is refused at startup)",
                )
                continue
            repo_target = repo / target_rel
            if not repo_target.is_file():
                check(
                    f"startup-config {cfg} named by {rel} is in the repo",
                    False,
                    f"deployed but absent from the repo at {repo_target} -- "
                    f"a config the tree does not ship cannot be reviewed or restored",
                )
                continue
            r, d = _digest(repo_target), _digest(target)
            check(
                f"startup-config {cfg} named by {rel} matches the repo",
                r is not None and r == d,
                f"repo {(r or '?')[:12]} != deployed {(d or '?')[:12]} (stale asset: "
                f"the switch boots the wrong config)",
            )
    if named:
        print(f"      {named} startup-config path(s) named by deployed topologies, checked")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--deploy-root", default=None)
    ap.add_argument("--unit", default=str(DEFAULT_UNIT))
    args = ap.parse_args()

    deploy, how = resolve_deploy_root(Path(args.unit), args.deploy_root)
    if deploy is None:
        # Cannot locate the deployment => cannot prove it is in sync.
        check("deployment root is discoverable", False, how)
    else:
        check("deployment root is discoverable", True)
        check("deployment root exists", deploy.is_dir(), str(deploy))
        print(f"      deploy root: {deploy}  (via {how})")

        for rel in DEPLOY_PATHS:
            repo_f = ROOT / rel
            dep_f = deploy / rel
            if not repo_f.is_file():
                # A listed file missing from the repo is a defect in this check's
                # own list, and says so rather than silently comparing nothing.
                check(f"repo has {rel}", False, "listed in DEPLOY_PATHS but absent")
                continue
            if not dep_f.is_file():
                check(f"{rel} is deployed", False, f"missing at {dep_f}")
                continue
            r, d = _digest(repo_f), _digest(dep_f)
            if r is None or d is None:
                check(f"{rel} is readable on both sides", False)
                continue
            check(
                f"{rel} matches the repo",
                r == d,
                f"repo {r[:12]} != deployed {d[:12]} (deployed tree is stale; "
                f"the service is NOT running the code in this commit)",
            )

    for tree in DEPLOY_TREES:
        _check_tree(deploy, tree)

    if deploy is not None and deploy.is_dir():
        _check_startup_configs(deploy, ROOT)

    print()
    if failures:
        print(f"{passes} PASS, {len(failures)} FAIL -- the deployed tree is out of sync:")
        for f in failures:
            print(f"  - {f}")
        print(
            "\nFix: back up the deployed files, install the repo versions, restart\n"
            "the unit, then re-run this check. Committed is not shipped."
        )
        return 1
    print(f"{passes} PASS, 0 FAIL -- deployed tree matches this repo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
