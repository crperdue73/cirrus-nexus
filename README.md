# AEGIS — Networking Labs for the Classroom

[![License: Apache 2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![status: v0.2.0 — early release](https://img.shields.io/badge/status-v0.2.0%20early%20release-yellow.svg)](#release-status)
[![release notes: v0.3.0 not published](https://img.shields.io/badge/release%20notes-v0.3.0%20draft%2C%20unpublished-lightgrey.svg)](#release-status)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Powered by ContainerLab](https://img.shields.io/badge/powered%20by-containerlab-orange.svg)
![API: FastAPI](https://img.shields.io/badge/API-FastAPI-009688.svg)
[![CI](https://github.com/crperdue73/cirrus-nexus/actions/workflows/ci.yml/badge.svg)](https://github.com/crperdue73/cirrus-nexus/actions/workflows/ci.yml)

**AEGIS** turns a single Linux host into a small, self-contained networking lab bench. Students get
**real** routers and switches — the same FRR and Nokia SR Linux images a network engineer would
touch — in a browser tab, with an **automated grader** that scores their configuration against the
live devices.

Built for **high school Cisco Networking (Net Eng I)**. No cloud account, no per-seat service, one
install command.

---

## What this is — and what it is **not**

**It is:** a static-routing and L2-switching teaching lab. IPv4/IPv6 addressing, interface bring-up,
L2 bridging, switch IRB/SVI gateways, static routes, end-to-end ping and traceroute, and basic device
security — graded automatically.

**It is not:** a dynamic-routing platform. **No OSPF. No BGP. No EVPN. No VPNs.** Those daemons are
disabled in the shipped substrate on purpose. If you need them, this isn't the tool.

---

## The shipping labs

This release ships **four** labs. All use **Nokia SR Linux** switches.

| Lab | ID | Topology | Difficulty | Time | Guide |
|-----|----|----------|-----------|------|-------|
| **Demo 1 — Two PCs and a Real Switch** | `demo-01-two-pcs-and-a-real-switch-unsolved` | 2 Alpine PCs + 1 SR Linux switch, bridged | Beginner | 25 min | [guide](lab-definitions/srl-demo-unsolved/demo-01-two-pcs-and-a-real-switch-unsolved.md) |
| **Demo 2 — Two Switches and One Router** | `demo-02-two-switches-one-router-unsolved` | 2 Alpine PCs + 2 SR Linux switches + 1 FRR router, routed | Intermediate | 35 min | [guide](lab-definitions/srl-demo2-unsolved/demo-02-two-switches-one-router-unsolved.md) |
| **Demo 3 — VLAN Segmentation on a Real Switch** | `demo-03-vlan-segmentation-on-a-real-switch-unsolved` | 4 Alpine PCs + 1 SR Linux switch, two VLANs sharing a subnet | Beginner | 30 min | [guide](lab-definitions/srl-demo3-vlan/demo-03-vlan-segmentation-on-a-real-switch-unsolved.md) |
| **Demo 4 — Trunking: Carry Two VLANs Between Two Switches** | `demo-04-trunk-and-vlan-carriage-unsolved` | 4 Alpine PCs + 2 SR Linux switches joined by one inter-switch link (trunk) | Intermediate | 40 min | [guide](lab-definitions/srl-demo4-trunk/demo-04-trunk-and-vlan-carriage-unsolved.md) |

Each lab is a YAML topology plus a Markdown **student guide** (objective, topology, step-by-step
instructions) in the same directory, alongside its Python grader. The guides linked above are the ones
shipped in this tree.

> **Reading a guide in the browser:** the **Lab Guide** button opens the served copy at
> `/api/labs/{id}/guide`. That endpoint answers `Content-Type: text/markdown`, which browsers display
> inconsistently (Firefox renders it; Chrome and Safari typically download it instead). Open the
> downloaded file in a text editor or Markdown viewer, or read the linked file on GitHub. This release
> ships **no in-app Markdown renderer** — the frontend is a single `fetch()`-driven page (`frontend/index.html`)
> and the guide opens in a new tab.

The other topologies are **not** part of this release and are **not in this tree**. They were pulled out
of `lab-definitions/` on 2026-09-30 and held in a sibling quarantine directory until 2026-10-30, when
that directory was archived out of the repository entirely. Nothing in this tree references them; see
the Archive section of [`docs/OPERATIONS.md`](docs/OPERATIONS.md) for what remains (`10-archive/`).

---

## How it works

The full component breakdown and the lab lifecycle are in
[`docs/architecture.md`](docs/architecture.md). The diagram below is the component diagram from that
document, rendered straight out of its `mermaid` block — it is a build of the source diagram, not a
mock-up:

![AEGIS component diagram: student browser → FastAPI backend → containerlab, ttyd, and live lab
containers](docs/assets/architecture-components.png)

The same shape in text, for terminals and diffs:

```
        student browser
              │  HTTP  (:8000)
              ▼
   ┌─────────────────────────┐
   │  backend/main.py        │   FastAPI + uvicorn
   │  • lab catalog + guides │   loads lab-definitions/*.yml once, caches them
   │  • session lifecycle    │
   │  • grader runner        │──────────────┐
   └───────────┬─────────────┘              │ docker exec / vtysh / sr_cli
               │ containerlab deploy/destroy │
               ▼                             ▼
   ┌─────────────────────────┐   ┌──────────────────────────────────┐
   │  containerlab topology  │   │  live lab containers             │
   │  (lab-definitions/*.yml)│   │  alpine · aegis/frr · srlinux    │
   └─────────────────────────┘   └──────────────────────────────────┘
               │ ttyd
               ▼
   in-browser terminals per node (frontend/index.html)
```

- **Backend:** a single FastAPI app (`backend/main.py`) — lab catalog, session start/stop, terminal
  wiring, and the grader runner.
- **Frontend:** one static page (`frontend/index.html`) that talks to the API and embeds a `ttyd`
  terminal per node.
- **Lab definitions** are plain YAML (`lab-definitions/**/*.yml`) plus a Python grader
  (`lab-definitions/grader_*.py`) per lab. Adding a lab is adding a YAML file and a grader.
- **Substrate:** `aegis/frr:latest` — Alpine + FRR with only `zebra` and `staticd` enabled.

---

## Quick start

**Prerequisites:** a clean **Debian** host with `apt` (see the first note below for why that word is
narrower than it sounds), a `python3` of **3.10 or newer** from that `apt` — Ubuntu 24.04 does; 22.04
ships 3.10 as well, and 25.04+ ship newer — `sudo`, internet access (to pull the SR Linux image), and
**at least 4 GB free disk** (the figure and how it was derived are in the last note below).
`install.sh` does not check the Python version it gets from `apt`.
**No image ships in the repo:** the router image (`aegis/frr:latest`) is built locally from
`Dockerfile.frr`, and the switch image is pulled at install.

Five things you should know before you start, because they are **not pinned or checked in this tree**:

- **A stock Ubuntu host will not get Docker from `install.sh`.** Step 2 adds only the **Debian**
  repository (`https://download.docker.com/linux/debian`, suite chosen from `lsb_release -cs`), and only
  when `docker` is not already on `PATH`. There is no `VERSION_ID`/`ID_LIKE` check and no fallback to
  Ubuntu's own packages, so on a host without Docker where that repository has no suite matching the
  release codename, `apt-get install` fails before any step that builds or pulls an image. Installing
  Docker from your distribution (or from Docker's Ubuntu repository) before running `install.sh` is the
  way around it. (Static reading of Step 2 — no cold install on an Ubuntu host was performed here.)

- **The base images are tags, not digests.** `Dockerfile.frr` is `FROM alpine:latest`; the shipped
  topologies bind `aegis/srlinux:latest` for the switches and `alpine:latest` for the PCs. `install.sh`
  pre-pulls `ghcr.io/nokia/srlinux:latest` and `alpine:latest` (Step 7c) and then **builds**
  `aegis/srlinux:latest` from `Dockerfile.srlinux` on top of that base (Step 7d), so the tag the
  topologies actually use is a locally built image, not the upstream one. The upstream base and
  `alpine:latest` are still unpinned by digest — so a build today and a build next month are not
  guaranteed to be the same bits. "Latest" of a third-party image is a moving target; pin it if you
  need reproducibility.
  (The locally built router image *is* tracked: `assets/frr-image.pin` records a Dockerfile fingerprint
  and a rootfs layer-chain hash, and `install.sh` verifies both — see [Known
  limitations](#known-limitations-read-these-before-you-rely-on-it).)
- **The host architecture is assumed, not checked.** Nothing in `install.sh` tests the CPU architecture
  for the labs themselves. It *reads* `uname -m` for `ttyd` (Step 4: `x86_64`/`aarch64`/`armv7l` get a
  prebuilt binary, anything else builds a 4th package from source via `cmake`), and `Dockerfile.frr` is a
  plain `FROM alpine:latest` with no `--platform`, so Docker picks whatever the host is. But the switch
  nodes are `kind: nokia_srlinux` with **`ghcr.io/nokia/srlinux:latest`** and no architecture override in
  the topology. Nokia's own docs describe the SR Linux container image as ARM64-native *in preview* and
  unqualified, and upstream containerlab says arm64 gets selected automatically only from SR Linux 24.10.1
  onward — which a floating `:latest` does not guarantee. The FRR/Alpine images are multi-arch and fine
  either way. So: **x86-64 is the architecture this tree is built and checked on; on arm64 hosts, treat
  the switch nodes as untested here** (that is a statement about this repo's testing, not a claim about
  Nokia's image). See [Known
  limitations](#known-limitations-read-these-before-you-rely-on-it).
- **`requirements.txt` ships no version constraints.** It lists three packages — `fastapi`, `uvicorn`,
  `pyyaml` — and `install.sh` installs from that file (`pip3 install --break-system-packages -r
  requirements.txt`, with a plain `pip3 install -r` fallback). It reads the file rather than a
  hardcoded list, and exits if the file is missing, so a dependency added there cannot be silently
  absent on a fresh host. The file is also copied into the install directory so the deployed tree
  can be audited against the repo (`tools/check_deploy_sync.py`).
  The backend also imports `pydantic`, but only for two `BaseModel` subclasses (no validators, no
  `Field`), and it is not named in either file. Nothing here fixes *which* FastAPI you get.
- **Disk: the "4 GB free" figure is derived. The compressed size below was measured; the on-disk total
  was not measured by a working install here.** The switch image
  `ghcr.io/nokia/srlinux:latest` is a **single layer of 752,789,048 bytes (≈0.75 GB) compressed**, per
  its registry manifest; `alpine:latest` is ≈4 MB, and `aegis/frr:latest` is a local build on top of it.
  Demo 2 runs two switch nodes, and each container gets its own writable layer on top of that image, so
  the image plus two containers plus Docker, the `ttyd` binary and the Python packages is on the order of
  1.5–2 GB before anything else. The exact total depends on the Docker storage driver and on how much
  you write inside the labs.

  **Compressed is not on-disk.** When that 0.75 GB image was pulled on the host this repository is
  maintained on (Docker Engine 29.9.3, overlayfs), `docker images` reported **3.2 GB** of disk usage and
  `docker system df` **3.276 GB** across all three images — with build cache making `/var/lib/docker`
  **2.4 GB**. The two numbers count different things (compressed layer vs. uncompressed bytes on the
  storage driver), so if your host reports the pulled image as ~3 GB rather than ~0.75 GB, nothing is
  wrong — but the 4 GB floor above is built on the smaller number and is the tighter of the two. That is
  a measurement on this one host, not a guarantee for yours.

  **This note used to say "~2.35 GB pull", and that number was wrong.** Measured against the registry
  on 2026-10-31, the amd64 and arm64 manifests are 752.8 MB and 708.2 MB — there is no 2.35 GB the image
  could be describing. 2.35 GB is close to **3×** the real figure, which is exactly what you get if a
  single-layer pull is counted once per switch node (Demo 2 has two) rather than once for the image;
  whether that is how the number was produced is unknown, and is not asserted here. The same stale
  figure had been repeated in `docs/OPERATIONS.md`, `docs/SELF-CONTAINED.md`, `docs/architecture.md`
  and a comment in `install.sh`; all four are corrected as of this date.
- **The Python floor is 3.10.** The `python-3.10+` badge above states it, and
  `tools/check_readme_badges.py` now *derives* the floor from the annotations in `backend/` and
  `lab-definitions/` on every run and fails if the badge disagrees with them, in either direction
  (as of 2026-11-21 — before that the badge was compared to a note recording "3.10" and to one
  regex over `backend/main.py` alone, so it was held by a note, not by the code). Note the limit of
  that: `install.sh` still installs whatever `python3` `apt` gives the host and never checks the
  version, so the floor is *enforced against the README*, not against the installer. The floor
  comes from *runtime* behaviour, not grammar: `backend/main.py` does **not** start with
  `from __future__ import annotations`, so CPython evaluates every function signature and class-body
  annotation at definition time, and FastAPI and pydantic then evaluate the pydantic model fields. Two
  forms in that file break on older interpreters, in that order:
  - **builtin generics (3.9+).** The pydantic models use `competencies: list[str]`, and there are return
    types like `list[tuple[str, str, str]]`, `set[str]` and `dict[str, bool]`. On 3.8 these raise
    `TypeError: 'type' object is not subscriptable` (PEP 585 landed in 3.9).
  - **`X | None` unions (3.10+).** Six annotations are written that way — `dict | None` (line 431),
    `LabDef | None` (710), `str | None` (858), `dict[str, bool] | None` and `str | None` (1279), and
    `str | None` (1324) — and PEP 604 landed in **3.10**. On 3.9 the import dies with
    `TypeError: unsupported operand type(s) for |: 'type' and 'NoneType'`, before the app serves a request.
    (The six sites were re-measured on 2026-11-21: parsed out of the file with `ast`, the count and the
    forms still match, and the line numbers had drifted again as the file grew — the numbers above are
    the ones a reader lands on at this commit. `tools/check_readme_badges.py` checks the *count and
    forms* by derivation; it does not pin these line numbers, because a number in prose is exactly the
    kind of claim that rots quietly.)

  Grammar is not a sufficient test: `ast.parse(..., feature_version=(3, 8))` accepts this file, and so
  does an `ast.parse(..., feature_version=(3, 9))`, because both forms are valid *syntax* there and fail
  only when evaluated. **How this was established:** by reading the annotations with `ast` and counting
  the sites above, and by evaluating each distinct annotation form against the versions that define it.

  **3.10 itself has since been executed** (2026-11-02), by standalone interpreter rather than by an
  install: CPython 3.10.15 (`python-build-standalone`, x86_64) with `fastapi`, `uvicorn`, `pyyaml` and
  `httpx` in a throwaway venv, run against a clean `git clone` of this repository.
  `py_compile backend/main.py` passes, the module imports, and a `TestClient` answers `GET /api` with
  `{"service": "NEXUS", "version": "0.3.0", "labs_count": 2}` — the two shipped labs load, and
  `GET /openapi.json` lists the same 11 routes the API section below documents. So the 3.10 *floor* is
  now measured, not merely derived. What is still **not** measured: a 3.10 **install** — no `install.sh`,
  no Docker, no lab deployed — and no interpreter older than 3.10 was executed here at all, so the
  3.8/3.9 failure modes above remain reasoned from the language versions, not observed.

Those are the requirements, not a tested matrix — 3.10 and 3.13 are the two versions anyone here has
actually run. **CI does not pin a Python version:**
`.github/workflows/ci.yml` asks
`actions/setup-python` for `python-version: "3.x"`, so each CI run uses whatever the newest 3.x on the
runner is. No Ubuntu version is pinned in `install.sh` either — it installs what `apt` offers.

**The HTTP layer on 3.10 was measured with today's packages, not with a pinned set.** The run above
used `fastapi` 0.162.0, `starlette` 1.7.0, `pydantic` 2.14.2 and `httpx` 0.28.1 as pip resolved them on
2026-11-02. `requirements.txt` and `install.sh` pin none of them, so that is one sample of "a 3.10 host
that installed today", not a floor on the dependency side.

**CI does not test the floor, either.** Because `"3.x"` resolves to the newest release, CI has never
run the `py_compile` check on 3.10 — the version this README calls the minimum. What the job proves is
that the file compiles under whatever 3.x was newest on that run. A regression that broke a 3.10 host
while staying fine on the newest interpreter would pass every CI check (it would not have passed
the one-off 2026-11-02 run above, which nobody repeats automatically). The
fix is a matrix (`3.10` alongside `3.x`) **not applied**: the maintainer's automation token is refused on
workflow paths, so the change needs someone with `workflow` scope (see
[`CONTRIBUTING.md`](CONTRIBUTING.md#changing-ci)). Until that lands, treat 3.10 support as derived
from the annotations above and the one-off 3.10 run, rather than exercised by CI.

```bash
git clone https://github.com/crperdue73/cirrus-nexus.git aegis
cd aegis
./install.sh
```

**Run it as root, or via `sudo` — the two are not the same install.** `install.sh` only checks
`$EUID`, so `sudo ./install.sh` from a normal account and `./install.sh` from a root shell both pass
that check; but the step that adds the *invoking* user to the `docker` and `clab_admins` groups reads
`$SUDO_USER`, which is set only on the `sudo` path. On a root shell that step is skipped, and a later
hand-run backend cannot `docker inspect` and sees an empty lab list (the failure recorded in
`install.sh`'s own comment at line 256, found live 2026-09-19). If you are installing from a normal
account, **use `sudo`**; if you are already root, the plain `./install.sh` above is complete.

`install.sh` installs Docker, ContainerLab, `ttyd`, and the Python deps
(`fastapi`, `uvicorn`, `pyyaml`), copies the app to `/opt/aegis`, builds the FRR router image from
`Dockerfile.frr` (this tree ships no prebuilt FRR tarball), pre-pulls the switch image, and installs a
systemd service.

Each lab's switch startup config lives in `lab-definitions/<lab>/assets/`, and both shipped topologies
reference it by a path inside their own directory (`startup-config: assets/sw1.cfg`). The installer
copies those per-lab `assets/` folders explicitly and then verifies that **every** `startup-config:` a
shipped topology names actually landed in `/opt/aegis`. If one is missing it says so by name at install
time — because the backend refuses a lab whose startup config it cannot find (the correct behaviour, but
it means one missing folder serves **zero** labs, with the UI coming up empty).

```bash
sudo systemctl start aegis     # start the server
sudo systemctl enable aegis    # start on boot
sudo systemctl status aegis    # check
```

(Drop the `sudo` if you are already root, as in the install step above.)

The UI is at `http://localhost:8000/`; the API at `http://localhost:8000/api`.

> **Service names:** the installer registers **`aegis.service`**. The *product* is named NEXUS —
> the API's own health card says `"service": "NEXUS"` — so you will see both names in the product,
> the docs, and this repository (which is `cirrus-nexus`). Everything you type is `aegis`.

---

## Grading — three honest outcomes

A grade is a **verdict only when the node could actually be examined.** The grader returns one of:

| outcome | meaning | on the wire |
|---------|---------|-------------|
| **pass / fail** | the node was examined and the configuration met / didn't meet the lab's criteria | `200`, `passed` true/false |
| **refused** | the system could not make a truthful statement (node down, substrate changed since start, no grader module) — **never** a silent pass | `409` |
| **error** | the grader module itself raised — void, not a verdict on the student | `200`, `status: "error"` |

That last rule matters: a student should never be told "wrong" when the truth is "nobody looked."
The full vocabulary, including what each refusal sentence says, is in
[`docs/GRADING-MODEL.md`](docs/GRADING-MODEL.md).

---

## API

The table below is the complete route set exposed by `backend/main.py` (11 routes). Parameters are
**query parameters** — the `start` and `submit` handlers read them from the query string, which is
exactly how the shipped UI calls them.

| Method | Route | Parameters | Purpose |
|--------|-------|------------|---------|
| `GET` | `/api` | — | service card: `{"service": "NEXUS", "version": "0.3.0", "labs_count"}` (the version is the API's own, not the release tag's — see [Release status](#release-status)) |
| `GET` | `/api/labs` | — | the served lab catalog |
| `GET` | `/api/labs/{id}` | — | one lab's definition |
| `GET` | `/api/labs/{id}/guide` | — | the lab's Markdown student guide (served raw) |
| `GET` | `/api/labs/{id}/topology` | — | the lab's rendered topology diagram |
| `POST` | `/api/labs/reload` | — | re-read lab definitions and clear the grader cache |
| `POST` | `/api/sessions/start` | `lab_id` (required), `student_name` (default `Student`) | deploy a lab and open a session |
| `GET` | `/api/sessions` | — | running sessions, newest first |
| `GET` | `/api/sessions/{id}` | — | one session's status (used by *Reconnect*) |
| `POST` | `/api/sessions/{id}/submit` | `node` (required) | grade one node |
| `POST` | `/api/sessions/{id}/stop` | — | tear down a session |

Per-route detail — parameters, response fields, the digest fields on a session, and the status-code
contract — is in [`docs/API.md`](docs/API.md). Example: start, grade, stop (the same three calls the UI
makes):

```bash
# 1. deploy a lab; the response carries session_id and a per-node ttyd URL
curl -X POST 'http://localhost:8000/api/sessions/start?lab_id=demo-01-two-pcs-and-a-real-switch-unsolved&student_name=Ada'

# 2. grade one node
curl -X POST 'http://localhost:8000/api/sessions/<session_id>/submit?node=sw1'

# 3. tear it down
curl -X POST 'http://localhost:8000/api/sessions/<session_id>/stop'
```

### Interactive API docs

FastAPI generates these three pages from the routes above — they are served by the app itself, not
written by hand, so they cannot drift from the code:

| page | what it is |
|------|------------|
| `/docs` | Swagger UI — every route and its parameters, with a *Try it out* button |
| `/redoc` | the same document as reference documentation |
| `/openapi.json` | the raw OpenAPI 3 document |

**The OpenAPI document carries the routes and their parameters, but not their responses.**
Measured on this tree: all 11 operations declare a `200` whose schema is empty `{}`, and the only
schemas in `components` are `HTTPValidationError` and `ValidationError` — FastAPI generates nothing
else because no route declares a `response_model`. So *Try it out* works and the parameter lists are
right, but a client generated from this document will type every response as "anything", and the
`grade` payload below is described by this README rather than advertised by the schema. The status
table in [`docs/API.md`](docs/API.md) has the same standing: it is read out of the handler bodies,
not out of the document.

```
http://localhost:8000/docs
```

They are **only readable from where the server is reachable.** Unlike the student UI, the API has no
login and no per-session token (see *Binds to every interface* below), so on a shared network `/docs`
is open to anyone who can hit port 8000 — bind the server to localhost (or put it behind your own
auth) if that is not what you want.

**Responses.** A grade returns `{session_id, node, grade}` where `grade` carries `passed`, `score`,
`feedback`, `competencies`, the in-band `status` (`graded` / `error` / `refused`) and the
`runtime_digest` it was taken against.

One reading of that payload is easy to get wrong: **`score` is not a grade.** It is the share of
that node's graded checks that succeeded, and `passed` does not depend on it — a correct address
with no reachability scores `0.5` and still fails. A refusal or an error carries `score: 0.0`
because nothing was measured, not because nothing was right. The field-by-field accounting,
including how the two shipped graders weight their checks differently, is in
[`docs/GRADING-MODEL.md`](docs/GRADING-MODEL.md#what-score-and-passed-actually-mean-here).

A **refusal** is HTTP `409` with the reason in `detail` — the same three-outcome rule as the
grading model above. Status codes, measured against this tree:

| code | when |
|------|------|
| `200` | the request was answered truthfully — a **failure** is a `200` with `passed: false`, and so is a grader **error** (`status: "error"`); only a *refusal* is a non-`200` |
| `404` | an unknown lab, session, or **session record** — including `submit` on a session id that does not exist |
| `409` | a **refusal**: the system could not make a truthful statement. Covers a node the *lab* does not have (the detail carries the node list), a node that is not running, a substrate that changed since start, and no grader module |
| `422` | a required query parameter is missing (`lab_id` on `start`, `node` on `submit`). FastAPI's own validation, returned before any handler runs |
| `500` | a deploy failed, or a teardown could not complete (a failed teardown leaves the session listed and retryable, and says so in `detail`) |

The distinction that matters: a node the *lab* does not have is a `409`, not a `404`. You asked a
well-formed question and the answer is "that node isn't here" — which is a refusal, not a missing
record. A session id that does not exist *is* a `404`.

---

## Development

**Lab definitions are cached in memory.** Editing a grader or topology will not take effect until you
reload:

```bash
curl -X POST http://localhost:8000/api/labs/reload
```

**The shipping model is a git clone plus `install.sh`** — no prebuilt bundle is committed to this
tree (`find . -name '*.tar.gz'` returns nothing outside `.git/`). Earlier revisions of
[`docs/OPERATIONS.md`](docs/OPERATIONS.md) described rebuilding a `frontend/nexus-release.tar.gz`
bundle; that path is kept there as *historical* because a `nexus-release.tar.gz` no longer ships.

---

## Release status

**v0.2.0 — early release, one release behind `main`.** The tree is a working, installable teaching
platform for its two shipped labs; it is not a finished product. What that means concretely:

- **`v0.2.0` is the newest numbered release.** Tagged 2026-10-25 and published as a GitHub Release;
  see [`docs/RELEASE-NOTES-v0.2.0.md`](docs/RELEASE-NOTES-v0.2.0.md). There is **no** release for
  anything after it: no `v0.2.1`, no `v0.3.0`, no `v0.3.1`, no tag and no GitHub Release. The release
  notes for what came next exist only as drafts in this tree —
  [`docs/RELEASE-NOTES-v0.3.0-draft.md`](docs/RELEASE-NOTES-v0.3.0-draft.md) for the week of 2026-10-30 and
  [`docs/RELEASE-NOTES-v0.3.1-draft.md`](docs/RELEASE-NOTES-v0.3.1-draft.md) for the week of 2026-11-06,
  which changed no shipped behaviour — and are explicitly **not published**.
- **So `v0.2.0` and `main` are not the same product, and the difference is not cosmetic.** Two paths
  left the tree after the tag: the 46 files under `lab-definitions-quarantine-2026-09-30/` and
  `Dockerfile.frr-bgp` (47 deletions). `backend/main.py`, `start_server.py`, `install.sh`,
  `assets/frr-image.pin`, `.gitignore` and the two GitHub templates also changed behaviour or text.
  Nothing in those deletions is reachable from a shipped lab — the quarantine directory was never in
  `lab-definitions/`, and nothing shipped references `Dockerfile.frr-bgp` — but **what a reader sees in the
  repository is not what an installer from `v0.2.0` gets.** That gap is the reason this bullet exists.
- **Which one to install is your call, stated plainly.** `git checkout v0.2.0` before `./install.sh`
  gives you the exact tree the release notes describe and the two labs that release validated.
  Installing from `main` gives you the current tree, which includes the installer and `start_server.py`
  fixes listed in the linked changelog but has **no release notes and no tag behind it**. Do not read
  `main` as "more tested" — neither path has been through a release gate for the work after `v0.2.0`,
  because there has not been one.
- **`v0.1.0` is not moved.** It was cut 2026-10-09 and is now behind the tip; it is left in place as
  a record of what shipped then rather than force-pushed forward. Four behaviour fixes landed
  between it and `v0.2.0` (`scripts/clab-reaper.sh` twice, `tools/lint_lab_pack.py`, `install.sh`,
  plus Demo 2's prerequisite id), so anyone installing from `v0.1.0` gets the older behaviour. Tag
  position is deliberately not given as a commit count here — a count goes stale with every push.
  Measure it with `git describe --tags`.
- **No screenshots in this README.** Every capture would have to come from a live install; none has
  been taken yet, and none is faked here.
- **Two labs only, static routing only** (see below).

## Known limitations (read these before you rely on it)

- **Static routing only** — see "what this is not," above.
- **A host reboot loses running labs.** Student containers are not restored on boot.
- **Re-running `install.sh` over an existing install nests the app tree.** Step 6 is
  `cp -r "${SCRIPT_DIR}/backend" "${AEGIS_DIR}/backend"` (and likewise for `frontend/`
  and `lab-definitions/`). GNU `cp -r` copies *into* a destination directory that already exists, so on
  a second run the source directory lands one level deeper — `${AEGIS_DIR}/backend/backend/main.py` —
  instead of replacing the old copy. The service still starts (its `ExecStart` names the top-level
  `main.py`, which is updated normally), so the failure is silent: what you get is a stale duplicate
  rather than a broken install. There is no idempotence check in the installer and no `rm -rf` before
  the copy, so the only reliable reinstall today is `rm -rf /opt/aegis` first, or a fresh host. Observed
  as the directory layout on the maintenance host (files dated 2026-11-04, the run's own date), not
  reproduced from a cold host.
- **A missing lab asset fails the whole catalog, not one lab's switch.** The backend refuses a lab whose
  `startup-config` it cannot find, and that refusal is per-lab — but if every lab is refused the UI
  comes up with no labs at all. `install.sh` now verifies those files exist after installing and warns
  by name; it cannot repair a clone that never had them.
- **Binds to every interface, with no authentication.** The server listens on `0.0.0.0:8000`
  (`AEGIS_HOST` / `AEGIS_PORT` override that, and `install.sh` prints the LAN URL), and every route —
  including `start`, `stop`, and `/docs` — is unauthenticated. That is deliberate for a classroom's
  own network and is **not** safe exposed to the internet. The in-browser terminals (ttyd, ports
  `8765`–`9765`) are similarly open, which is why those ports ship bound to all interfaces too.
- **The SR Linux image is a ~0.75 GB compressed pull that expands to roughly that much uncompressed**
  (see the *Disk* note under Quick start for the digest and the measurement method); each switch node
  runs a full instance of it. Keep to **one session per student per lab**; use *Reconnect* for a
  returning student rather than Start.
- **Architecture is not tested beyond x86-64.** The topologies request
  `ghcr.io/nokia/srlinux:latest` with no `--platform` override and `install.sh` never checks
  `uname -m` for the labs (it reads it only to choose a prebuilt `ttyd` binary). x86-64 is what this
  tree is built and checked on; arm64 switch nodes are untested here. The `ttyd` arm64 path itself is
  at least not broken in the obvious way: `ttyd.aarch64` exists as a 1,280,368-byte asset on the pinned
  `1.7.4` release, so Step 4's `curl` would fetch something rather than 404. That is a check of the
  download URL, measured 2026-11-02 — not a run on arm64.
- **A known image-pin drift:** `Dockerfile.frr` hashes differently from `assets/frr-image.pin`. No
  pinned FRR image tarball ships in this tree (`assets/` tracks only `frr-image.pin`;
  `installed-image-id.txt` exists locally but is git-ignored, so it does not ship), so `install.sh`
  takes its build-from-source fallback and builds
  `aegis/frr:latest` locally from `Dockerfile.frr`. That build is self-consistent but will not match
  the pin's `layers_sha256`. Since 2026-10-27 `install.sh` also prints a warning whenever the pinned
  `dockerfile_sha256` disagrees with the shipped `Dockerfile.frr`, so the drift is stated at install
  time instead of being discovered later; it warns, it does not fail, because the build-from-source
  path is the correct one here. Details in [`docs/OPERATIONS.md`](docs/OPERATIONS.md).

---

## Documentation

| doc | contents |
|-----|----------|
| [`docs/API.md`](docs/API.md) | all 11 routes with their parameters, the two ways people call them wrong, the status-code contract (`404` / `409` / `500`), a three-call walkthrough, exposure, and how to re-check the page against the app |
| [`docs/architecture.md`](docs/architecture.md) | components, diagrams, the lab lifecycle, the grading path, substrates, scope boundaries |
| [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | stopping a session (what a failed stop means), bundle rebuild, runtime digests, concurrency, running without the service, substrate details, known drift |
| [`docs/ADDING-A-LAB.md`](docs/ADDING-A-LAB.md) | what a lab is, the metadata schema, the load-time validation the loader refuses by name, the grader interface |
| [`docs/GRADING-MODEL.md`](docs/GRADING-MODEL.md) | pass / fail / refused, what `score` and `passed` actually mean, per-node vs lab verdict, the digest gate, the refusal vocabulary |
| [`docs/SELF-CONTAINED.md`](docs/SELF-CONTAINED.md) | what "self-contained" means here, the CI check that enforces it, and exactly what a cold install pulls |
| [`docs/RELEASE-NOTES-v0.2.0.md`](docs/RELEASE-NOTES-v0.2.0.md) | release notes for the current release, `v0.2.0` — **published** |
| [`docs/RELEASE-NOTES-v0.1.0-draft.md`](docs/RELEASE-NOTES-v0.1.0-draft.md) | release notes for `v0.1.0` — **historical draft**; the tag exists, its GitHub Release was never published (see `v0.2.0`) |
| [`CONFERENCE.md`](CONFERENCE.md) | booth-operator cheat sheet (install, ports, troubleshooting, reset) — **draft / not maintained**; install & lab-catalog sections corrected to this tree |
| [`HANDOFF-2026-09-22.md`](HANDOFF-2026-09-22.md) | dated handoff note from a 2026-09-22 demo drive — **historical / not maintained**; counts and lab names in it describe a wider tree than this release (see the banner in the file) |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | the ground rules, and the checks to run before pushing (four run in CI, 55 are claim checkers run by hand) |
| [`SECURITY.md`](SECURITY.md) | how to report a vulnerability privately, the threat model (unauthenticated by design), what's in scope, and the automated checks that exist (four in CI, ten by hand, and no more) |
| [`CHANGELOG.md`](CHANGELOG.md) | what changed, newest first |
| [`10-archive/topology-audit-2026-06-09.md`](10-archive/topology-audit-2026-06-09.md) | dated 2026-06-09 topology audit — **historical**, describes a pre-release layout (see `docs/OPERATIONS.md` → Archive). Renamed from `SUMMARY-for-Dad.md` on 2026-10-30 |
| [`lab-guides/lab-03-lock-it-down.md`](lab-guides/lab-03-lock-it-down.md) | a single student guide for `lab-03-lock-it-down` — **historical / not a shipping lab** (the only file in `lab-guides/`; its lab definition is quarantined); cited by `docs/OPERATIONS.md` as the in-tree source for the capstone's point numbers |
| [`10-archive/`](10-archive/) | an older archive (not the rest of it): `tier-03-bgp-simplified.yml` (an older BGP topology — **not shipped, not deployable here**, since BGP is disabled in the substrate), the two FRR configs it binds under `frr-configs/`, and `topology-audit-2026-06-09.md` (provenance, below) |
| [`docs/GITHUB-PLAN.md`](docs/GITHUB-PLAN.md) | internal, dated maintainer worklog of the repo's documentation-hardening passes — **not product documentation and not a reader's guide** (see below) |
| [`.nexus/`](.nexus/) | internal engineering audit trail — **not required to install or run AEGIS**, and not product documentation (see below) |

### About `.nexus/`

`.nexus/` is this project's **internal working record**, committed here rather than kept private. It is
**not** part of the product and nothing in it is needed to install, run, or grade a lab: a cold clone
installs and runs from `install.sh` and the shipped source alone. Its contents are:

- `.nexus/proofs/` — dated evidence files (cold-install runs, reproductions, audit notes) that several
  documents cite by name (e.g. [`CHANGELOG.md`](CHANGELOG.md) and [`docs/ADDING-A-LAB.md`](docs/ADDING-A-LAB.md)
  point at `.nexus/proofs/`);
- dated status and decision notes (`STATUS.md`, `DECISION-NEEDED-*.md`), which are **historical** — they
  record what was true on their date, not the current state;
- `.nexus/deck-view/` — rendered slide images used while making a deck, kept here for reference.

Read it as a lab notebook: entries are dated, some are superseded, and a stale entry is not a claim
about today. Where a `.nexus/` note and the shipped code disagree, **the code and the docs above win.**

The same reading rule applies to [`docs/GITHUB-PLAN.md`](docs/GITHUB-PLAN.md): it is the maintainer's
run-by-run record of what each documentation pass measured and changed. It sits in `docs/` because
that is where the trail lives, not because it describes how to use the product — nothing in the
install, lab, grading or operations path points into it, and it names internal hosts and dated
evidence that only make sense next to the proof files. Start from this README, not from that file.

---

## Contributing & changelog

The one rule that matters is that **everything in this repo must be true** — see
[`CONTRIBUTING.md`](CONTRIBUTING.md) for the ground rules and the exact checks to run before pushing.
Notable changes are recorded in [`CHANGELOG.md`](CHANGELOG.md). CI (`.github/workflows/ci.yml`) runs
those checks on every push and pull request.

---

## Repository metadata

The description, the nine topics and the license shown on the repository's landing page are set in
GitHub's UI or API — they are not files in this repo, so nothing here can contradict them and nothing in
this repo could ever notice them going stale. They are written down in
[`tools/check_repo_metadata.json`](tools/check_repo_metadata.json) with a stated reason per topic, and
[`tools/check_repo_metadata.py`](tools/check_repo_metadata.py) reads this tree and reports every claim
in that record that is no longer true of it (a topic the tree doesn't back, a verified topic the record
has dropped, a description that re-adds OSPF/BGP/EVPN/VPNs the substrate disables, a description that
calls the project finished or carries a count that goes stale, or a license that isn't the one in
`LICENSE`):

```bash
python3 tools/check_repo_metadata.py    # 0 = every claim still holds, 1 = one is false, 2 = it couldn't run
```

The script checks the **record against the tree**, not what GitHub is serving today. To compare the
live values (no token needed for a public repo):

```bash
curl -s https://api.github.com/repos/crperdue73/cirrus-nexus | jq -r '.description'
curl -s -H 'Accept: application/vnd.github+json' \
  https://api.github.com/repos/crperdue73/cirrus-nexus/topics | jq -r '.names | join(", ")'
curl -s https://api.github.com/repos/crperdue73/cirrus-nexus | jq -r '.license.spdx_id'
```

Change a claim in the tree and change the JSON in the same commit. Unlike
`tools/check_self_contained.py`, this tool is **not** yet a CI step: the `ci.yml` diff that adds it (and
the other local-only claim checkers — `tools/check_prerequisites.py` for this README's Prerequisites
block, `tools/check_install_narrative.py` for the paragraph after it, `tools/check_lab_assets.py` for
the per-lab startup-config promise, `tools/check_repo_metadata.py` for the repository's GitHub-side
description, topics and license above, `tools/check_api_doc.py` for the route table in
`docs/API.md`, `tools/check_api_exposure.py` for the parts of `docs/API.md` that the OpenAPI document
cannot carry (the ttyd port range and its allocator, the bind address and the `/docs` pages, the
`graded`/`error`/`refused` sub-status vocabulary, and the Host-rewritten terminal URL),
`tools/check_operations_doc.py` for `docs/OPERATIONS.md`, `tools/check_ci_doc.py`
for the count of CI steps stated here, in `CONTRIBUTING.md` and in `SECURITY.md`, and
`tools/check_pyc_staleness.py` for the `__pycache__` behaviour `docs/OPERATIONS.md` describes,
`tools/check_canary_pack.py` for the canary list and verdicts in `tools/canaries/lab-pack/README.txt`,
`tools/check_release_notes.py` for the release-notes claims withdrawn on 2026-11-10,
`tools/check_grading_doc.py` for the lab-verdict rules in `docs/GRADING-MODEL.md` and
`docs/ADDING-A-LAB.md` (coverage, result identity, and that neither page still carries the
retracted "coverage is only checked on pass" claim),
`tools/check_grader_refusals.py` for the refusal rule in `docs/GRADING-MODEL.md` (a node that cannot be
examined is refused, never reported as a failed configuration, and a running node is still graded),
`tools/check_lab_instructions.py` for each shipped lab's `metadata.instructions` against its own
`startup-config` (a lab that says a node arrives pre-configured must ship the file that configures it),
`tools/check_architecture_doc.py` for the canary-pack row in `docs/architecture.md` (its file and verdict
counts, and that it no longer claims a one-file-per-verdict mapping the pack does not have),
and
`tools/check_self_contained_doc.py` for `docs/SELF-CONTAINED.md`,
and `tools/check_readme_badges.py` for the badge block at the top of this file — the status badge
against the newest tag in the tree, the "v0.3.0 draft, unpublished" badge against the draft notes and
the tag list, the Python floor, containerlab, FastAPI, the CI workflow path, and the license),
and `tools/check_adding_a_lab_doc.py` for `docs/ADDING-A-LAB.md`'s grader contract (that a shipped
grader exports `grade` and `grade_all`, that `grade()` returns exactly the result keys the doc names
— including the three-state `status` — and that the loader's skip rules and grader lookup directories
match the source), `tools/check_deploy_sync.py` for the tree the running unit serves against this repo
(every deployment-relevant file and all of `lab-definitions/`, so a fix present here but never installed
fails loudly instead of passing as "shipped"), and `tools/check_substrate_pin.py` for the substrate
digest the grader accepts against the image docker actually has loaded (`assets/installed-image-id.txt`
vs the live layer chain of `aegis/frr:latest`, hashed the same byte-for-byte way `install.sh` and
`backend/main.py` hash it, so a rebuild that missed the install record is caught before a session starts
and refuses to grade), and `tools/check_switch_refusals.py` for the demo-02/demo-03/demo-04 switch paths (a
stopped or absent SR Linux switch is refused as `status: "refused"`, a running-but-wrong one is still a
real configuration verdict, and a running-correct one still passes — so neither a dead switch scored red
nor a blanket-refuse-everything regression can hide), and `tools/check_ghost_reap_classification.py` for
the ghost-reaper's split (a session with no live container is dropped, a session with some containers
but a missing node is marked degraded and that node pruned, a healthy lab is untouched), and
`tools/check_abandoned_session_reap.py` for the abandoned-session TTL reaper (a running lab whose
client vanished mid-start and never POSTed /stop is reclaimed once inactive past the TTL — keyed off
`last_active_at`, so a session being actively graded is never reaped), and
`tools/check_clab_mgmt_subnet.py` for the shared `clab` network's subnet (containerlab reuses one
`clab` network forever, so a stale one left on the old 172.20.20.0/24 default is removed before deploy
and recreated on the lab's pinned `mgmt.ipv4-subnet` 172.31.20.0/24 — otherwise the pin is silently
ignored on any reused classroom host; a matching or absent network is left alone, and a failed removal
refuses the deploy rather than running on the wrong subnet), and
`tools/check_list_sessions_snapshot.py` for GET /api/sessions under concurrent registry churn (the
handler snapshots `SESSIONS` before iterating, so a background reaper pop cannot raise
`dictionary changed size during iteration` and 500 a client mid-request), and
`tools/check_lab_guide_commands.py` for the answer key a lab guide tells the student to paste (the
`sr_cli` block is a committed candidate — `commit now` present, `vlan-tagging true` before any
`single-tagged` sub-interface, no `vlan encap untagged false` which SR Linux rejects as a parse
error — and it is the same set of `set` lines `tools/e2e_labs.py` measured live, so the guide cannot
drift away from the config that was proven), and
`tools/check_refused_lab_verdict.py` for a refused node in the lab verdict (one node refused makes
the verdict uncomputable — `None`, session stays `running` — instead of a `False` that reads as "your
config is wrong"; a clean pass and a clean fail keep their verdicts), and
`tools/check_missing_node_refusal.py` for a node missing from the session registry (all four graders refuse it — `status: \"refused\"` with "not a verdict about your configuration" — instead of returning `passed: False` with "not found in session", so RUN 250's uncomputable-verdict rule reaches the path the ghost reaper creates; a node the lab does not define at all ("Unknown node") is refused the same way, not a `passed: False` verdict; `grader_demo_02.grade_all` now names the refused nodes in its summary like demo-01/03/04 already did; a clean fail is still a `False` verdict), and
`tools/check_degraded_status_survives_grade.py` for a grade in a DEGRADED session (a switch whose startup-config failed to apply, or a node the ghost reaper pruned) not erasing the degraded verdict: `status` stays `degraded`, `degraded_nodes` is preserved, the node result is still returned, while a clean session still becomes `submitted` on a passing lab and `running` on a failing one), and
`tools/check_e2e_teardown_guarantee.py` for the e2e driver spending the one stop it owes the box: a killed or failing `tools/e2e_labs.py` run stops the session it holds (a `finally` plus a SIGTERM/SIGINT handler, the held-session slot cleared so the stop is not spent twice, KEEP=1 respected by the `finally`) — measured 2026-12-20: a SIGTERMed all-labs run leaked 3 sessions and 16 clab containers), and
`tools/check_ping_retry.py` for the graders' reachability probe (`_ping_from`): a ping that misses once and then answers is reported reachable instead of a false fail — the 2026-12-09 lab sweep's grade-too-soon race, where pc-a read "cannot ping the switch" while sw1 graded 1.0 in the same run; a pass is still one ping with no settle, and a target that never answers is still unreachable after exactly PING_ATTEMPTS bounded tries), and
`tools/check_isolation_settle.py` for the graders' must-not-reach probes (the same grade-too-soon race, the opposite way round: a miss on a target that should be blocked IS the pass, so one miss read as "correctly isolated" for a lab that was never segmented; `_ping_isolated` now settles — ISO_ATTEMPTS bounded tries with a short settle before isolation is reported, any single answer is a measured hit, and the positive probe still returns on the first answer), `tools/check_one_grade_per_submit.py` for the double grading a submit used to do (grade_config graded the requested node and then `grade_all` graded the whole lab again — the same node twice; one demo-03 pc-a submit measured 15 ping execs and 10 settle cycles = 20s of sleep; `known` hands `grade_all` the result it already has, so one submit is 6 cycles = 12s and the other nodes are still graded), and
`tools/check_route_settle.py` for demo-02's routing-table read (`_route_ok`): one `ip route` read, so a grade that landed before the table finished settling was reported as "no 10.0.2.0/24 route via 10.0.1.253" — the same grade-too-soon race the ping probe had; an unreadable/empty table is now retried ROUTE_SETTLE_ATTEMPTS times with a short settle, while a table that WAS read with the wrong mask or no such route is still a fast verdict (no retry, no sleep), a stopped node is refused without sleeping, and a correct table is one read), `tools/check_srl_read_settle.py` for the SR Linux switch reads across demo-01 and demo-02 (`_srl_irb_ok` / `_srl_bridge_ok`), demo-03 (`_srl_vlans_ok` / `_srl_vlan_mac_isolation_ok`) and demo-04 (`_sr_json` / `_trunk_ok`): one `sr_cli` look each, so a switch that was up but had not finished applying its IRB read as "10.0.1.254 not found on irb0.0" — the same grade-too-soon race the ping probe and the route read had; an empty/unreadable answer is now retried SRL_READ_ATTEMPTS times with a short settle, while a read answer missing the address or a bridge port is still an immediate verdict (no retry, no sleep), an irb0.0-down answer stays immediate, a stopped switch is refused without sleeping, `tools/check_container_kind_settle.py` for the graders' `_container_kind` node-kind inspect (`docker inspect` in demo-01/02/03/04): one inspect answered "" on any exception, and "" is also what a container with no kind label returns, so a timed-out inspect became the verdict "not a real SR Linux switch (clab-node-kind=absent)" — a failed verdict about the student's lab built from a read that produced no answer; an unreadable inspect is now retried KIND_INSPECT_ATTEMPTS times with a short settle and becomes None, which the switch check refuses as "could not read the node kind" instead of "not a real SR Linux switch", while an ANSWERED empty label or "No such object" is still an immediate "", a read kind is one inspect, and an answered non-SRL kind still fails, `tools/check_digest_once.py` for the session record's live-digest fields (`GET /api/sessions` and `GET /api/sessions/{id}`): `runtime_digest_live` and `runtime_digest_matches` each ran `_resolve_runtime_digest_once` separately, so a 3-node session cost 1213ms on the list endpoint with every docker read done twice, and a substrate swap landing between the two calls could make live and matches contradict each other in one response; the resolver now runs once per session and that one value feeds both fields (a differing pinned digest is still `matches` False with the live value beside it), `tools/check_image_read_memo.py` for the session record's per-request image reads: with two sessions up `GET /api/sessions` measured 1310ms (the list pays the sum of each session's resolve) while one resolve re-inspects the same image for every node that runs it (5-node demo-02 = 17 docker calls, 3-node demo-01 = 15, for 3 distinct images); image-level reads are now memoized per image within one request and shared across nodes and sessions, container->image reads are not memoized, and scope-less paths are unchanged, `tools/check_iface_missing_settle.py` for the graders' `_iface_missing` link guard (`ip link show` in demo-01/02/03/04, and demo-02's `_route_ok`): one read decided, and its `rc != 0 or not out` fallback could not tell "the link is really gone" from "the read timed out", so a busy daemon at grade time produced the refusal "eth1 does not exist on this node — its link is gone (a switch or peer was stopped...)" — an assertion about the node built from a read that produced no answer, telling the student to restart a good lab; an unreadable link read is now retried LINK_READ_ATTEMPTS times with a short settle and becomes None (the caller refuses with "could not read", not "the link is gone"), while an ANSWERED "does not exist" is still an immediate refusal with no retry and no sleep, a link that is seen is one read, and a stopped node is refused without sleeping, `tools/check_node_ip_settle.py` for the graders' `_node_ip_ok` address read (`ip addr show` in demo-01/02/03/04): one read decided, so an exec that timed out or came back empty was printed as "expected 10.0.1.1/24 on eth1 — could not read eth1 ...: timeout" — a verdict about the student built from a read that produced no answer; an unreadable read is now retried NODE_IP_ATTEMPTS times with a short settle and, if it never becomes readable, is a REFUSAL (status refused) rather than a failed address check, while a READ address with the wrong mask or absent fails immediately with no sleep, a stopped node is refused without sleeping, and a right address on the first read is one read, `tools/check_ip_forward_settle.py` for demo-02's r1 `ip_forward` read (`_ip_forward_ok`): one `cat` decided, so an exec that timed out (rc != 0, no output) was printed as "IP forwarding OFF" — a verdict about the student built from a read that produced no answer; an unreadable read is now retried IP_FORWARD_ATTEMPTS times with a short settle and, if it never becomes readable, is a REFUSAL (status refused) rather than a failed verdict, a measured 0 still fails immediately with no sleep, a stopped node is refused without sleeping, and a 1 on the first read is one read), and
`tools/check_ttyd_port_allocator.py` for the ttyd port allocator (a port held by a live ttyd
process or claimed in a session's map is never reissued, the counter wraps to base past the top,
and a full range refuses with an error naming it — the RUN 212 bug where a rolling counter handed
out a socket two sessions fought over), and `tools/check_runtime_digest.py` for the runtime substrate
identity a grade is cited against (a substrate node in the installer's pin set is cited by its
layer-chain digest, a lab with no substrate gets a deterministic `aegis-less:` identity, and a foreign,
ambiguous or unreadable substrate is refused `""` rather than cited — the branch whose regressions
silently misattribute or permanently un-grade a lab), and `tools/check_stop_refusal.py` for the End-Lab
teardown (a failed `containerlab destroy`, or a failed name-based `docker rm` when the definition is
gone, returns HTTP 500 with the session still registered so End Lab stays retryable — a successful
stop is the only path that reports `destroyed` and pops the session — the RUN 209 bug that reported
`{"status":"destroyed"}` with 3 containers left running), and `tools/check_partial_deploy.py` for
the start failure path (a deploy that raises partway, an unresolved digest, or a ttyd that fails to
bind registers NO session and calls destroy to reap the containers deploy_lab already created, while
a capability refusal is a 409 with no session and a healthy start still registers and returns — the
2026-10-01 bug where a failed start abandoned 5 running containers with no session and no trace), and
`tools/check_topology_nodes.py` for the node set `deploy_lab` polls for (every shipped and synthetic
topology yields all its declared nodes with no truncation, a missing file raises rather than returning a
silent empty list, a node-less file yields `[]`, and each shipped topology's parsed nodes equal its
`gradeable_nodes` — so a parser that drops a node cannot let the deploy poll wait for fewer nodes than
the topology has and pass a half-built lab as ready), and `tools/check_ttyd_liveness.py` for the ttyd
map every read surface advertises (a ttyd whose process provably ended is dropped from the advertised
map so a dead terminal is never offered, while an entry that cannot be judged — an unknown port or a
non-dict value — is left alone, so a still-reachable terminal is never hidden; the precision pair behind
the RUN 66 dead-terminal report), and `tools/check_capability_refusal.py` for the FRR-daemon gate at
deploy time (a lab that requires a daemon the substrate does not enable — or whose capability cannot be
read at all — is refused with a reason, while a lab whose daemons are all present is never refused, and
a lab that requires nothing is a no-op; the fail-open/fail-closed precision pair behind the 2026-09-20
lab-04-vs-`bgpd=no` red-grades), and `tools/check_substrate_daemons.py` for the READ side of that gate
(`_substrate_daemons` parses `/etc/frr/daemons` from a throwaway container: `yes`→True and `no`→False,
comments, blank lines and `<name>_options` lines are not daemons, a docker error or a file with no daemon
lines yields `None` ("unknown", never an empty `{}` that would read as "enables nothing"), and the
watchfrr core zebra/staticd/mgmtd are forced on so a minimal file cannot under-report capability — the
read path the capability gate trusts), and `tools/check_srlinux_startup_apply.py` for the SR Linux
startup-config apply (`_apply_srlinux_startup_config` re-applies the switch config via `sr_cli` because
containerlab's own apply fails silently on this host; `sr_cli` exits 0 even on an apply error, so the
function's string heuristic — `Parsing error`/`failed` → reported as errors, else applied — is the only
signal that a switch is dead, and the checker pins it: an apply error is never classified "applied", a
clean commit is never flagged, the config's own `enter candidate`/`commit now` lines are stripped so the
outer candidate is driven exactly once, success logs to stderr alongside the error/timeout logs rather
than polluting stdout, and the function returns True/False), `tools/check_deploy_collects_cfg_failures.py`
for the wiring that turns that bool into a list (`deploy_lab` appends exactly the nodes whose startup-
config apply returned False to the `failed_startup_configs` it returns — a non-srlinux node is never named
because the loop skips it before applying), and `tools/check_start_degraded_config.py` for what
`start_lab` does with that list (a start with any failed switch config registers the session
`status="degraded"` with those nodes in `degraded_nodes` and a message telling the student to reconfigure
— the same shape `reconcile_sessions` uses for lost nodes — instead of advertising a clean `running` lab
whose switch boots with its ports down; the session is still registered and is NOT torn down, because a
failed switch config is not a failed start), and `tools/check_session_degraded_serialized.py` for the
read side of that same record (both `GET /api/sessions` and `GET /api/sessions/{id}` carry
`degraded_nodes` beside `status`, so the live-sessions panel can name the misconfigured switch instead of
only colouring the row; a clean session carries an empty list), and `tools/check_missing_guide_surface.py`
for a lab that serves but ships no guide (the id is named in the `missing_guide` list of `GET /api/labs`,
and `POST /api/labs/reload` reports "reloaded with warnings" when one is missing and a clean "reloaded"
when every served lab has a guide — the stderr warning the unit cannot surface, made visible to an
operator), and `tools/check_demo_three_guide_served.py` for the guide the recovered `.md` brings back
(demo-03's guide resolves to a real file and `GET /api/labs/{demo-03}/guide` serves non-empty markdown
instead of a 404, while a lab with no guide still 404s) is written, applies cleanly
to `main`, and is not pushed, because
this repo's automation token is refused on workflow paths, so it needs a human with `workflow` scope
(re-measured 2026-11-05; as of that date the token cannot push the patch and nothing in CI invokes this
tool). Until then this is a manual re-check for
whoever touches the repo's front page — run the commands above.

A grade also may not SETTLE a session that is degraded: `tools/check_degraded_status_survives_grade.py` pins that grading a node in a session marked `degraded` (a switch whose startup-config failed to apply, or a node the ghost reaper pruned) leaves `status: "degraded"` and its `degraded_nodes` intact instead of overwriting them with `submitted`/`running`; a clean session still becomes `submitted` on a passing lab and `running` on a failing one.

---

## License

[Apache-2.0](LICENSE).
