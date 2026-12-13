# Homelab Web App Index

A single self-contained webapp that indexes every web service running across the
homelab — **G9**, **Framework Desktop**, **BLKNode**, **MediaVault**, and the
**Jetson Orin Nano** — with live reachability status.

**→ http://192.168.2.144:8080/**

---

## What it does

- **Live status probe.** Every ~30s (and on demand) the server probes all 39 HTTP
  endpoints in parallel and classifies each as `up`, `auth` (reachable but
  login-gated), or `down`. Results render as colored LED dots on each card.
- **One card per service.** Name, port, plain-English description, the underlying
  tech, the systemd unit / container that runs it, and its auth posture.
- **Client-side filter.** Type to filter by name, host, port, description, or tech.
  Hosts with no matching services auto-hide. Press `/` anywhere to jump to the box.
- **Zero external dependencies.** No CDNs, no fonts, no frameworks — the HTML, CSS,
  and JS are all inline in `server.py`. Works on an airgapped LAN.
- **Exportable.** `/api/sites` is a JSON catalog other tools can consume.

## Endpoints

| Path | Method | Purpose |
|---|---|---|
| `/` | GET | The dashboard (self-contained HTML) |
| `/api/sites` | GET | The service catalog (JSON) |
| `/api/status` | GET | Cached reachability results (≤20s old) |
| `/api/refresh` | POST | Force a fresh probe of every endpoint |
| `/health` | GET | `{"ok": true}` |

`/api/status` keys each result by `host:port:name` — for example
`g9:8009:Hermes File Share`. The row name is part of the key because one port can
carry more than one catalog row (`g9:8009` holds both the homelab map and the file
share); keying on `host:port` alone silently collapsed those rows into one. Each
value carries `host`, `name`, `port`, `state`, and `detail` so a consumer never has
to parse the key.

Tests: `python3 -m unittest discover -s tests -v`

## Files

| Path | Role |
|---|---|
| `/opt/homelab-index/server.py` | The whole application (server + page) |
| `/opt/homelab-index/sites.json` | The catalog — **edit this to add/remove services** |
| `/etc/systemd/system/homelab-index.service` | systemd unit |

## Managing it

```bash
sudo systemctl status homelab-index
sudo systemctl restart homelab-index     # after editing sites.json or server.py
sudo journalctl -u homelab-index -f
```

## Adding a service

Append to the right host's `services` array in `sites.json`, then restart:

```json
{
  "name": "My New App",
  "port": 9000,
  "url": "http://192.168.2.144:9000/",
  "proto": "http",
  "desc": "What this thing actually does, in plain English.",
  "tech": "FastAPI / uvicorn",
  "unit": "my-app.service",
  "auth": "none",
  "health": "http://192.168.2.144:9000/"
}
```

Notes:
- Set `"url": null` for non-HTTP services (SMB, NFS) — they render as `n/a` and the
  card is not clickable.
- `health` is the path probed for status. Use it to point at a cheap endpoint
  (e.g. `/health`) rather than the heavy page root when one exists.
- `"auth"` is free text shown as a badge; the convention used here is
  `none`, `login`, `API key`, or `Bearer token`.

---

## Bugs found and fixed while building this

This index was built by probing each host directly rather than trusting a written
inventory. Two real faults surfaced immediately:

### 1. G9 nginx `:443` was serving 502 to every visitor

`/etc/nginx/conf.d/g9-local.conf` proxied `location /` to `127.0.0.1:8080`, but
**nothing has listened on 8080 since shelly-dash moved to 8088.** The public HTTPS
entry point for G9 was broken; only the direct `:8088` URL worked.

- **Symptom:** `https://192.168.2.144/` → HTTP 502; `http://192.168.2.144:8088/` → 200
- **Cause:** stale `proxy_pass` upstream after a port change
- **Fix:** repointed `proxy_pass` to `127.0.0.1:8088`
- **Backup of original:** `/etc/nginx/conf.d/g9-local.conf.bak.YYYYMMDD`
- **Verified:** `https://192.168.2.144/` → **HTTP 200**

### 2. `g9:8091` (dune-interactive) hung the connection on every request

A `python3 -m http.server 8091` process had been running for **38 days** as an
orphan. It accepted TCP connections and read the request fine, then died silently
mid-response.

Diagnosed with `strace`:

```
recvfrom(4, "GET / HTTP/1.1\r\nHost: 127.0.0.1:8091\r\n...") = 78
...
write(2, "127.0.0.1 - - [28/Sep] \"GET / HTTP/1.1\" 200 -\n", 60) = -1 EPIPE (Broken pipe)
2409709 --- SIGPIPE ---
```

- **Cause:** the process was launched from a `bash -lic` session whose pipe had
  long since been abandoned. `fd 1` and `fd 2` both pointed at `pipe:[4448963]`
  with **no reader anywhere on the system**. The very first write of the access
  log — which `http.server` emits *before* sending the body — raised `SIGPIPE`
  and killed the handler thread, so the client got an empty reply while the
  parent process kept polling happily.
- **Why it went unnoticed:** the process was alive, the port was listening, and
  `ss -tlnp` looked completely healthy. Only an actual HTTP request exposed it.
- **Fix:** killed the orphan and replaced it with a real systemd unit
  (`/etc/systemd/system/dune-interactive.service`) using
  `--directory /root/dune-interactive` and `StandardError=journal`, so stdout is
  owned by the journal and can never become a dangling pipe again.
- **Verified:** `/` and `/player/index.html` → **HTTP 200**, LAN-reachable.

**Lesson:** a listening socket is not a working service. Probe with a request,
not with `ss`.

---

## Known-good state at build time

43 services indexed · 35 up · 1 auth-gated · 3 down · 4 non-HTTP

*(Re-verified 2026-12-12 after the `host:port:name` key fix restored the second
`g9:8009` row that the old key scheme was merging away — the 35th `up` is that
recovered row.)*

All three `down` rows are BLKNode ports where nothing is accepting a TCP
connection from G9. Verified on the host itself (`ssh blknode`, 2026-12-12) —
each is dormant, none is a probe fault or caused by this index:

| Row | Port | Verified state |
|---|---|---|
| Ollama (BLKNode) | 11434 | `LISTEN 127.0.0.1:11434` — bound to loopback, unreachable from the LAN **by design** |
| Transmission | 9091 | No listener. `transmission-daemon.service` is `disabled` + `inactive` — installed, never enabled |
| Geolocation Webapp | 3000 | No listener. Code extracted at `/opt/geolocation-webapp` but there is **no systemd unit** (`geolocation*.service` not found) — it was only ever run by hand |

Bringing the last two up is a decision for Alex, not a side effect of this fix.

| Host | IP | Services | Notes |
|---|---|---|---|
| G9 | 192.168.2.144 | 12 | Primary Hermes host; serves this index |
| Framework Desktop | 192.168.2.197 | 9 | Image/video gen — family-shared, not always-on |
| BLKNode | 192.168.2.155 | 9 | Hermes agents (Gurney, Irulan) + storage |
| MediaVault | 192.168.2.129 | 6 | OpenMediaVault NAS — Docker + Podman |
| Jetson Orin Nano | 192.168.2.180 | 6 | Edge AI — OCR, upscaling, transcription, camera |
| media03 | 192.168.2.210 | 1 | VM 103 on proxmox1 — Iris Xe VAAPI video workhorse |

### Endpoints with no browser UI

Four entries have `"url": null` and render as non-clickable `n/a` cards. They are
in the index on purpose — you want to know they exist — but you reach them with a
client, not a browser:

| Service | How to reach it |
|---|---|
| `blknode:445` / `mediavault:445` | SMB share — mount it (`smb://192.168.2.155`) |
| `orin1:3389` | GNOME Remote Desktop — any RDP client |
| `media03:0` | ffmpeg VAAPI — SSH only, no network service (GPU passthrough target) |

### Notes on the Orin services

- **Orin OCR (`:8090`)** returns `404` at `/` and `405` at `/ocr` — that is correct
  behaviour, not a fault. It is a POST-only API taking a multipart `file` field.
  Its `health` entry points at `/docs` so the probe reports green.
- **Orin Camera (`:8080`)** serves a raw `multipart/x-mixed-replace` MJPEG stream
  with no HTML wrapper. It displays fine in a browser tab, but it will *hold the
  connection open indefinitely* — that is the nature of MJPEG.
- The Orin has only ~2 GB of unified memory free. Its GPU services are
  memory-bound, so run one heavy job (whisper / upscale) at a time.

## Security note

The index is **unauthenticated** on the LAN, consistent with the rest of the
trusted-LAN setup. It exposes only the *existence* and *port* of services — no
credentials, no content proxying, no admin functions. If that ever becomes
undesirable, put it behind the existing nginx TLS vhost with a basic-auth block
rather than moving it off the LAN.

## Managed hosts

Six hosts are indexed. To add another, add a host object to `sites.json` — the
page renders whatever is in the catalog with no code changes.

**Schema requirement:** every service object must give `proto` a **non-empty
string** (`"http"`, `"smb"`, `"ssh"`, …) and must include a `url` key (use
`null` for non-HTTP services). A service with `url: null` **and** a null/absent
`proto` used to throw inside the render loop and blank the **entire page** —
see the changelog below. The renderer is now defensive, but keep the schema
clean anyway.

---

## Repo notes

This is the source of truth for the index served at
`http://192.168.2.144:8080/` (also reachable via the nginx TLS proxy at
`https://192.168.2.144/index/`).

**Not included in this repo:** the `sites.json.bak.*` snapshots written by hand
during edits. They are gitignored — this repo now provides the history they were
substituting for.

**Deploying a change:**

```bash
install -m 0644 server.py  /opt/homelab-index/server.py
install -m 0644 sites.json /opt/homelab-index/sites.json
systemctl restart homelab-index.service
```

Editing `sites.json` alone needs **no restart** — `/api/sites` reads the file
per request. Only probe results are cached, with a 20s TTL.

---

## Changelog

### 2026-12-12 — fix: shared-port rows silently collapsed in `/api/status`

**Symptom.** `/api/status` returned **42** result rows for a catalog containing
**43** services. The page's own tile read `Reachable 35 of 42 probed` while the
footer on the same screen read `43 services`.

**Cause.** `collect_status()` keyed every probe result as `host:port`. Two catalog
rows share `g9:8009` — *HOMELAB MAP (resource guide)* and *Hermes File Share* — so
both probes raced into a single dict slot: whichever future completed last won, and
the other row vanished from the export entirely. The loss was invisible because the
surviving state happened to be `up` for both. The frontend mirrored the same
`host:port` key, so a second row on a shared port would have rendered the *other*
service's LED.

**Fix, both layers.** Keys are now `host:port:name`, built by a single
`service_key()` helper on the server and mirrored in the page's `key()` function.
Each result value also carries `host`, `name`, and `port`, so a consumer never has
to parse the key. The export contract is documented under **Endpoints**.

**Verified.** `tests/test_status_keys.py` (3 stdlib unittests, `probe` stubbed, no
network) — passes on the fix, and fails on the previous `server.py` with
`42 != 43` and `0 != 2`. Deployed: `/api/status` returns `43 2 True`; classification
counts unchanged for every other row (`up 35, n/a 4, down 3, auth 1` — the 35th `up`
being the previously-lost second 8009 row); in the browser, 43 cards render, both
8009 cards show a green LED, and **no** card shows the `not probed` tag that would
signal a client/server key mismatch.

**Lesson.** A status map keyed on anything less than the catalog row's full identity
silently loses rows the moment two rows share that key — and a count derived from
`Object.keys(status).length` then under-reports the very catalog it claims to cover.

### 2026-10-12 — fix: one malformed service row blanked the entire index

**Symptom.** `http://192.168.2.144:8080/` returned **HTTP 200** and `/api/sites`
returned valid JSON, but the page rendered **zero cards** and displayed only
`Failed to load: Cannot read properties of null (reading 'toUpperCase')`.

**Cause.** The `media03` catalog entry (a shell-only ffmpeg/VAAPI target) carried
`"url": null` **and** `"proto": null`. The card template computed its fallback
label as `svc.url || svc.proto.toUpperCase() + " — no browser endpoint"`. With
`url` falsy the `||` falls through to `svc.proto.toUpperCase()`, which throws on
`null`. That throw happened **inside the `host.services.forEach` loop with no
try/catch**, so it aborted `build()` — every host and every service disappeared.
One bad row took down the whole view.

**Fix, both layers:**

- **Data** — `proto` is now normalized to a non-empty string for every service
  (`"ssh"` for the port-0 shell tool), and the `url` key is always present.
- **Renderer** — defensive `proto` handling
  (`svc.proto ? String(svc.proto).toUpperCase() : "NO HTTP ENDPOINT"`), a
  **per-service `try/catch`** so a malformed row degrades to a single visible
  error card instead of aborting the loop, and a guarded
  `(host.services || []).forEach`.

**Verified.** 42 cards across 6 hosts render; browser console reports zero JS
errors. Fault isolation was proven by calling the real renderer with
`url: null` + `proto: null` data and asserting the page survives (it renders a
degraded card and stays intact, rather than blanking). Note that the server was
never unhealthy — `NRestarts=0`, `ExecMainStatus=0` throughout; the fault was
entirely client-side, so an HTTP-status-only check would have missed it.

**Lesson.** A green HTTP code on an SPA is not evidence the page works. Load it
in a browser and read the DOM (and the console) before concluding a service is
healthy.
