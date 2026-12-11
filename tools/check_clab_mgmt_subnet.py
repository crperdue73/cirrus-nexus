#!/usr/bin/env python3
"""Witness: a stale shared `clab` docker network is corrected before deploy.

WHY THIS EXISTS
===============
Measured on dept-dragon-tech, 2026-12-11. containerlab creates ONE shared docker
network named `clab` on first deploy and REUSES it forever after. `--reconfigure`
rebuilds containers but never touches that network's subnet. So once a host has a
`clab` network -- e.g. left by an earlier install using the OLD default
172.20.20.0/24 -- a lab whose topology pins `mgmt.ipv4-subnet: 172.31.20.0/24`
deploys its containers onto the STALE 172.20.20.0/24 anyway. Proven by hand:
pre-created `clab` on 172.20.20.0/24, started demo-01 (pinned to 172.31.20.0/24),
containers came up on 172.20.20.x. The pin in the YAML was silently ignored, so the
original "Pool overlaps wiki-net" bug the pin was meant to fix returned on any
reused classroom host.

`_ensure_clab_mgmt_subnet(clean_path)` fixes it: read the pinned subnet from the
topology about to be deployed; if a `clab` network already exists with a different
subnet, `docker network rm clab` so containerlab recreates it on the pinned subnet;
if the subnet matches or the net is absent, do nothing.

WAS ANY OF THIS WITNESSED? -> these assertions (pure: fake subprocess.run + temp YAML):
  1. stale net (different subnet) -> `docker network rm clab` IS called
  2. stale net (different subnet) -> clab exists -> rm -> does not raise
  3. matching net -> NO rm called (leave a correct net alone)
  4. absent net (inspect fails)-> NO rm called (containerlab creates it itself)
  5. topology with no mgmt pin  -> NO rm called (nothing to enforce)
  6. mismatched subnet, rm FAILS (containers attached) -> raises RuntimeError
     (refuse to deploy onto the wrong subnet rather than silently doing so)

No docker, no container -- subprocess.run is monkeypatched.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import main as aegis  # noqa: E402


class FakeRun:
    """Records every docker command; replies per a scripted clab state."""

    def __init__(self, inspect_stdout="", inspect_rc=0, rm_rc=0, rm_stderr=""):
        self.inspect_stdout = inspect_stdout
        self.inspect_rc = inspect_rc
        self.rm_rc = rm_rc
        self.rm_stderr = rm_stderr
        self.calls = []

    def __call__(self, cmd, *a, **kw):
        self.calls.append(list(cmd))

        class R:
            pass

        r = R()
        if cmd[:3] == ["docker", "network", "inspect"]:
            r.returncode = self.inspect_rc
            r.stdout = self.inspect_stdout
            r.stderr = "" if self.inspect_rc == 0 else "no such network"
            return r
        if cmd[:3] == ["docker", "network", "rm"]:
            r.returncode = self.rm_rc
            r.stdout = ""
            r.stderr = self.rm_stderr
            return r
        r.returncode = 0
        r.stdout = ""
        r.stderr = ""
        return r

    def rm_called(self):
        return any(c[:3] == ["docker", "network", "rm"] for c in self.calls)


def write_topo(subnet):
    data = "name: aegis-demo-01-srl-switch\ntopology:\n  nodes: {}\n"
    if subnet is not None:
        data += f"mgmt:\n  network: clab\n  ipv4-subnet: {subnet}\n"
    fd = tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False)
    fd.write(data)
    fd.close()
    return Path(fd.name)


def main():
    saved = aegis.subprocess.run
    results = []
    try:
        # 1 & 2: stale net on old default, lab pins the new one -> rm clab, no raise.
        fake = FakeRun(inspect_stdout="172.20.20.0/24 ")
        aegis.subprocess.run = fake
        topo = write_topo("172.31.20.0/24")
        aegis._ensure_clab_mgmt_subnet(topo)  # must not raise
        results.append(("stale subnet -> rm called", fake.rm_called() is True))
        topo.unlink()

        # 3: matching net -> leave it alone.
        fake = FakeRun(inspect_stdout="172.31.20.0/24 ")
        aegis.subprocess.run = fake
        topo = write_topo("172.31.20.0/24")
        aegis._ensure_clab_mgmt_subnet(topo)
        results.append(("matching subnet -> rm NOT called", fake.rm_called() is False))
        topo.unlink()

        # 4: absent net -> inspect fails, do nothing.
        fake = FakeRun(inspect_rc=1)
        aegis.subprocess.run = fake
        topo = write_topo("172.31.20.0/24")
        aegis._ensure_clab_mgmt_subnet(topo)
        results.append(("absent net -> rm NOT called", fake.rm_called() is False))
        topo.unlink()

        # 5: no mgmt pin -> nothing to enforce, do nothing.
        fake = FakeRun(inspect_stdout="172.20.20.0/24 ")
        aegis.subprocess.run = fake
        topo = write_topo(None)
        aegis._ensure_clab_mgmt_subnet(topo)
        results.append(("no mgmt pin -> rm NOT called", fake.rm_called() is False))
        topo.unlink()

        # 6: mismatch but rm fails -> refuse with RuntimeError, do not silently deploy.
        fake = FakeRun(inspect_stdout="172.20.20.0/24 ", rm_rc=1,
                       rm_stderr="network has active endpoints")
        aegis.subprocess.run = fake
        topo = write_topo("172.31.20.0/24")
        raised = False
        try:
            aegis._ensure_clab_mgmt_subnet(topo)
        except RuntimeError:
            raised = True
        results.append(("mismatch + rm fails -> raises RuntimeError", raised is True))
        topo.unlink()
    finally:
        aegis.subprocess.run = saved

    ok = 0
    for name, passed in results:
        print(f"  {'PASS' if passed else 'FAIL'} {name}")
        ok += 1 if passed else 0
    print()
    if ok == len(results):
        print(f"OK: {ok}/{len(results)} assertion(s) hold")
        return 0
    print(f"FAIL: {ok}/{len(results)} hold")
    return 1


if __name__ == "__main__":
    sys.exit(main())
