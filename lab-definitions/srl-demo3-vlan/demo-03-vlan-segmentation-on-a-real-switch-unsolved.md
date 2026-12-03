# Demo 3 (UNSOLVED) — VLAN Segmentation on a Real Switch (SR Linux) 🖥️🔀🖥️🖥️🔀🖥️

## Objective
Four computers on **one real Nokia SR Linux switch**, all in the **same IP subnet**
(`10.0.0.0/24`) but deliberately split across **two VLANs**:

- **VLAN 10** — ports `e1-1`, `e1-2` → `pc-a`, `pc-b`
- **VLAN 20** — ports `e1-3`, `e1-4` → `pc-c`, `pc-d`

The hosts ship unconfigured — your job is to address them and prove the segmentation holds.
A switch is *supposed* to stop traffic that a flat L2 would carry. Your proof is a ping that
**must succeed within a VLAN** and a ping that **must fail across VLANs** even though both hosts
sit in the same subnet.

> ⚠️ **Read this before you conclude you misconfigured something.** The VLANs and bridge-domains
> are applied by the switch's own start-up commit, so they are only there if that commit
> succeeded. On some hosts the switch boots but rejects every commit — including the start-up
> one — with `Unacceptable syslog configuration` / `Applications have failed: log_mgr`. When that
> happens the VLANs never come up and no answer you give can pass. That is a host condition, not
> your config. See **startup commit** below.

## Topology
```
        VLAN 10                 VLAN 20
pc-a ── e1-1 ┐           ┌ e1-3 ── pc-c
             ├─ sw1 ─────┤
pc-b ── e1-2 ┘           └ e1-4 ── pc-d
```
- **sw1** (SR Linux): VLAN 10 (`e1-1`,`e1-2`), VLAN 20 (`e1-3`,`e1-4`) — **already configured**.
- **pc-a / pc-b / pc-c / pc-d**: you must address them. Same subnet, different VLANs.

| Host | VLAN | IP | Port |
|------|------|----|------|
| pc-a | 10 | 10.0.0.1/24 | e1-1 |
| pc-b | 10 | 10.0.0.2/24 | e1-2 |
| pc-c | 20 | 10.0.0.3/24 | e1-3 |
| pc-d | 20 | 10.0.0.4/24 | e1-4 |

## Instructions (this is the work)

1. **PC-A** (VLAN 10):
   ```
   ip addr add 10.0.0.1/24 dev eth1
   ip link set eth1 up
   ```
2. **PC-B** (VLAN 10):
   ```
   ip addr add 10.0.0.2/24 dev eth1
   ip link set eth1 up
   ```
3. **PC-C** (VLAN 20):
   ```
   ip addr add 10.0.0.3/24 dev eth1
   ip link set eth1 up
   ```
4. **PC-D** (VLAN 20):
   ```
   ip addr add 10.0.0.4/24 dev eth1
   ip link set eth1 up
   ```

## Verification
The **silence is the proof**. A flat switch would carry all four; the VLANs are what stop
cross-VLAN traffic.

From **PC-A**:
```
ping 10.0.0.2     # PC-B — SAME VLAN 10. MUST reply.
ping 10.0.0.3     # PC-C — same subnet, OTHER VLAN 20. MUST NOT reply.
```
From **PC-C**:
```
ping 10.0.0.4     # PC-D — SAME VLAN 20. MUST reply.
ping 10.0.0.1     # PC-A — same subnet, OTHER VLAN 10. MUST NOT reply.
```

If the cross-VLAN ping replies, the segmentation is not working — check that the switch's
start-up commit succeeded (VLANs/bridge-domains are configured there, not by you).

Optional, on the switch:
```
sr_cli 'show network-instance vlan10 bridge-table mac-table all'
sr_cli 'show network-instance vlan20 bridge-table mac-table all'
```
Each VLAN should have learned only the MACs of its own hosts.

## What you are learning
- VLANs and **bridge-domains** on a real switch
- **Access-port** VLAN assignment
- **L2 segmentation**: two hosts in one subnet, isolated by VLANs
- IP addressing within a shared subnet
- Ping verification — positive *within* a VLAN, negative *across* VLANs
