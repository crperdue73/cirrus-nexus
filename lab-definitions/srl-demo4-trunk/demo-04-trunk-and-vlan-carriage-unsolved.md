# Demo 4 (UNSOLVED) — Trunking: Carry Two VLANs Between Two Switches (SR Linux) 🖥️🔀🔀🖥️

## Objective
Two real Nokia SR Linux switches, joined by **one inter-switch link**. Each switch already
serves two VLANs on its access ports:

- **VLAN 10** — `pc-a` on sw1, `pc-b` on sw2 (10.0.10.0/24)
- **VLAN 20** — `pc-c` on sw1, `pc-d` on sw2 (10.0.20.0/24)

The link between the switches (`ethernet-1/5` on each) is **up but in no VLAN at all**. So a
host on sw1 cannot reach its twin on sw2 — the VLANs stop at the switch boundary.

Your job: **turn that link into a trunk** — a tagged sub-interface for each VLAN on BOTH
switches, each bound into the matching network-instance — then prove the two VLANs ride the
trunk and still stay isolated from each other.

> ⚠️ Same host-condition caveat as demo-03: the switches' access ports and VLANs are applied by
> their own start-up commits. On some hosts the switch boots but rejects every commit with
> `Unacceptable syslog configuration` / `Applications have failed: log_mgr`. If that happens the
> VLANs never come up and nothing you configure will pass — that is a host condition, not your
> config. See **startup commit** in the demo-03 guide.

## Topology
```
   pc-a (VLAN 10) ── e1-1 ┐                    ┌ e1-1 ── pc-b (VLAN 10)
                          ├─ sw1 ── e1-5 ═════ e1-5 ── sw2 ┤
   pc-c (VLAN 20) ── e1-2 ┘                    └ e1-2 ── pc-d (VLAN 20)
```
| Host | Switch | Port | VLAN | IP |
|------|--------|------|------|-----|
| pc-a | sw1 | e1-1 | 10 | 10.0.10.1/24 |
| pc-b | sw2 | e1-1 | 10 | 10.0.10.2/24 |
| pc-c | sw1 | e1-2 | 20 | 10.0.20.1/24 |
| pc-d | sw2 | e1-2 | 20 | 10.0.20.2/24 |

## Instructions (this is the work)

### 1. Address the four hosts
**PC-A** (VLAN 10):
```
ip addr add 10.0.10.1/24 dev eth1
ip link set eth1 up
```
**PC-B** (VLAN 10):
```
ip addr add 10.0.10.2/24 dev eth1
ip link set eth1 up
```
**PC-C** (VLAN 20):
```
ip addr add 10.0.20.1/24 dev eth1
ip link set eth1 up
```
**PC-D** (VLAN 20):
```
ip addr add 10.0.20.2/24 dev eth1
ip link set eth1 up
```

### 2. Turn `ethernet-1/5` into a trunk — on sw1

What a trunk means on SR Linux: a **tagged sub-interface per VLAN** on the one physical
port, and each sub-interface added to the VLAN's network-instance.

```
sr_cli
enter candidate
# Turn on 802.1Q tagging on the port. REQUIRED: without it SR Linux refuses a
# second sub-interface on the same port ("only allowed 1 subinterface when not
# vlan-tagged") and the trunk never comes up.
set / interface ethernet-1/5 vlan-tagging true
# VLAN 10 tagged sub-interface on the trunk port
set / interface ethernet-1/5 subinterface 10 admin-state enable
set / interface ethernet-1/5 subinterface 10 type bridged
set / interface ethernet-1/5 subinterface 10 vlan encap single-tagged vlan-id 10
set / network-instance vlan10 interface ethernet-1/5.10
# VLAN 20 tagged sub-interface on the same port
set / interface ethernet-1/5 subinterface 20 admin-state enable
set / interface ethernet-1/5 subinterface 20 type bridged
set / interface ethernet-1/5 subinterface 20 vlan encap single-tagged vlan-id 20
set / network-instance vlan20 interface ethernet-1/5.20
commit now
```

> `vlan encap single-tagged vlan-id <N>` is the whole encapsulation statement: the
> sub-interface is tagged, so it needs no separate "untagged false" line (that name is
> YANG/JSON-leaf vocabulary, not CLI — the CLI rejects the literal `false`).

### 3. The same trunk on sw2
A trunk with only one end configured carries nothing. Repeat the block above on **sw2**
(its own `sr_cli`, its own `ethernet-1/5`) — including the `vlan-tagging true` line.

## Verification
A trunk is a two-ended promise; the proof is the ping crossing the link.

From **PC-A**:
```
ping 10.0.10.2     # PC-B — same VLAN 10, OTHER SWITCH. MUST reply.
ping 10.0.20.2     # PC-D — other VLAN, seen through the trunk. MUST NOT reply.
```
From **PC-C**:
```
ping 10.0.20.2     # PC-D — same VLAN 20, other switch. MUST reply.
ping 10.0.10.2     # PC-B — other VLAN. MUST NOT reply.
```

If the same-VLAN ping fails, one end is not a trunk yet (or the tag numbering does not
match the peer's). If the cross-VLAN ping replies, the trunk is dumping both VLANs together —
check the encapsulation.

Optional, on either switch:
```
sr_cli 'show network-instance vlan10 bridge-table mac-table all'
sr_cli 'show network-instance vlan20 bridge-table mac-table all'
```
Each VLAN's table should now hold MACs learned from **both** switches — that is what the
trunk just made possible.

## What you are learning
- **802.1Q tagging** — a VLAN id carried inside the ethernet frame
- **Trunk ports** — one physical link carrying many VLANs, one tagged sub-interface each
- Why a trunk must be configured on **both** ends
- VLAN isolation preserved **across** a trunk (tagged traffic never mixes)
- MAC learning across a trunk, seen in the switch's bridge table
