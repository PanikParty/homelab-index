#!/usr/bin/env python3
"""
Homelab Index — single-page index of every web app across G9, Framework, BLKNode, MediaVault.

- Serves a self-contained dashboard (no external assets, works offline).
- /api/sites   -> the catalog (sites.json)
- /api/status  -> live reachability probe of every service, run in parallel
- /api/refresh -> force a fresh probe

Reads sites.json from its own directory. Config via env:
  INDEX_PORT (default 8080), SITES_FILE, PROBE_TIMEOUT
"""
import concurrent.futures
import json
import os
import socket
import ssl
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
SITES_FILE = Path(os.environ.get("SITES_FILE", BASE / "sites.json"))
INDEX_PORT = int(os.environ.get("INDEX_PORT", "8080"))
PROBE_TIMEOUT = float(os.environ.get("PROBE_TIMEOUT", "4"))
CACHE_TTL = float(os.environ.get("CACHE_TTL", "20"))

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE

_cache = {"at": 0.0, "data": None}


def load_sites():
    with open(SITES_FILE, "r", encoding="utf-8") as fh:
        return json.load(fh)


def probe(url):
    """Return (state, detail). state in up|auth|redirect|down|n/a."""
    if not url:
        return "n/a", "no HTTP endpoint"
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "homelab-index/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=PROBE_TIMEOUT, context=_SSL) as resp:
            code = resp.status
            if code == 401 or code == 403:
                return "auth", f"HTTP {code} (login required)"
            if code == 200:
                return "up", "HTTP 200"
            if 300 <= code < 400:
                return "redirect", f"HTTP {code}"
            return "up", f"HTTP {code}"
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return "auth", f"HTTP {exc.code} (login required)"
        if 300 <= exc.code < 400:
            return "redirect", f"HTTP {exc.code}"
        if exc.code >= 500:
            return "down", f"HTTP {exc.code}"
        return "up", f"HTTP {exc.code}"  # 404 on a bare path still means the server answers
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return "down", f"{type(reason).__name__}: {reason}"[:120]
    except Exception as exc:  # noqa: BLE001
        return "down", f"{type(exc).__name__}: {exc}"[:120]


def service_key(host_id, svc):
    """Unique identity for one catalog row.

    (host, port) alone is not unique - g9:8009 carries both the homelab map and
    the file share - so keying on it silently merged two rows: whichever probe
    finished last won, and the export under-reported its own row count.
    """
    return f"{host_id}:{svc.get('port')}:{svc.get('name', '')}"


def collect_status(force=False):
    now = time.time()
    if not force and _cache["data"] and (now - _cache["at"]) < CACHE_TTL:
        return _cache["data"]

    sites = load_sites()
    jobs = []
    for host in sites:
        for svc in host["services"]:
            jobs.append((host["id"], svc))

    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        fut = {pool.submit(probe, s.get("health") or s.get("url")): (hid, s) for hid, s in jobs}
        for f in concurrent.futures.as_completed(fut):
            hid, svc = fut[f]
            try:
                state, detail = f.result()
            except Exception as exc:  # noqa: BLE001
                state, detail = "down", str(exc)[:120]
            results[service_key(hid, svc)] = {
                "host": hid,
                "name": svc.get("name"),
                "port": svc.get("port"),
                "state": state,
                "detail": detail,
            }

    data = {"generated": now, "results": results}
    _cache["at"], _cache["data"] = now, data
    return data


PAGE = r"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Homelab — Web App Index</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🛰️</text></svg>">
<style>
:root{
  --bg:#0b0f14; --panel:#131a23; --panel2:#182231; --line:#243040;
  --fg:#e8eef6; --dim:#8ba0b8; --dim2:#5f7386;
  --acc:#4fd1c5; --acc2:#7aa2f7;
  --up:#3fb950; --auth:#d29922; --down:#f85149; --redir:#8b949e;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{
  background:
    radial-gradient(1200px 600px at 15% -10%, #17293a 0%, transparent 60%),
    radial-gradient(900px 500px at 95% 0%, #1b2438 0%, transparent 55%),
    var(--bg);
  color:var(--fg);
  font:15px/1.5 ui-sans-serif,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  min-height:100vh; padding:28px 22px 70px;
}
a{color:inherit;text-decoration:none}
.wrap{max-width:1280px;margin:0 auto}

header{display:flex;align-items:flex-end;justify-content:space-between;gap:20px;flex-wrap:wrap;margin-bottom:6px}
h1{margin:0;font-size:27px;letter-spacing:-.4px;font-weight:650}
h1 .dot{color:var(--acc)}
.sub{color:var(--dim);font-size:13.5px;margin-top:5px}
.controls{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
button{
  background:var(--panel2);color:var(--fg);border:1px solid var(--line);
  padding:8px 14px;border-radius:8px;cursor:pointer;font-size:13.5px;font-weight:500;
}
button:hover{border-color:var(--acc);color:var(--acc)}
button:disabled{opacity:.5;cursor:default}
#stamp{color:var(--dim);font-size:12.5px;min-width:130px;text-align:right}

.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:12px;margin:22px 0 26px}
.tile{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.tile .k{color:var(--dim);font-size:11.5px;text-transform:uppercase;letter-spacing:.7px}
.tile .v{font-size:23px;font-weight:660;margin-top:3px}
.tile .v small{font-size:13px;color:var(--dim);font-weight:400}

.searchbar{position:relative;margin-bottom:20px}
#q{
  width:100%;padding:12px 15px 12px 42px;border-radius:10px;
  background:var(--panel);border:1px solid var(--line);color:var(--fg);font-size:15px;outline:none;
}
#q:focus{border-color:var(--acc2);box-shadow:0 0 0 3px rgba(122,162,247,.13)}
.searchbar svg{position:absolute;left:14px;top:50%;transform:translateY(-50%);opacity:.45}

.host{margin-bottom:30px}
.host-h{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap;padding:0 2px 10px;border-bottom:1px solid var(--line);margin-bottom:14px}
.host-h h2{margin:0;font-size:19px;font-weight:640}
.host-h .ip{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;color:var(--acc);background:rgba(79,209,197,.09);padding:2px 8px;border-radius:5px;border:1px solid rgba(79,209,197,.22)}
.host-h .role{color:var(--dim);font-size:13px}
.host-h .specs{margin-left:auto;color:var(--dim);font-size:12.5px;font-family:ui-monospace,Menlo,monospace}
.host-note{color:var(--dim);font-size:12.5px;padding:0 2px;margin:-6px 0 12px}

.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}
.card{
  display:block;background:var(--panel);border:1px solid var(--line);border-radius:11px;
  padding:14px 15px;transition:.14s border-color,.14s transform,.14s background;position:relative;overflow:hidden;
}
.card:hover{border-color:var(--acc2);background:var(--panel2);transform:translateY(-2px)}
.card.down{opacity:.62}
.card .top{display:flex;align-items:center;gap:9px;margin-bottom:7px}
.card .nm{font-weight:600;font-size:15px;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.port{font-family:ui-monospace,Menlo,monospace;font-size:11.5px;color:var(--acc2);background:rgba(122,162,247,.1);padding:2px 7px;border-radius:5px;border:1px solid rgba(122,162,247,.2);white-space:nowrap}
.led{width:9px;height:9px;border-radius:50%;flex:0 0 auto;background:var(--redir);box-shadow:0 0 8px currentColor}
.led.up{background:var(--up);color:var(--up)}
.led.auth{background:var(--auth);color:var(--auth)}
.led.down{background:var(--down);color:var(--down)}
.led.redirect{background:var(--redir);color:var(--redir)}
.card .ds{color:var(--dim);font-size:13px;min-height:38px}
.card .meta{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;padding-top:9px;border-top:1px solid var(--line);font-size:11.5px;color:var(--dim)}
.tag{background:var(--panel2);border:1px solid var(--line);padding:1.5px 7px;border-radius:5px}
.tag.warn{color:var(--auth);border-color:rgba(210,153,34,.35)}
.tag.ok{color:var(--up);border-color:rgba(63,185,80,.3)}
.tag.no{color:var(--down);border-color:rgba(248,81,73,.35)}
.url{font-family:ui-monospace,Menlo,monospace;font-size:11.5px;color:var(--dim);margin-top:9px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pill{font-size:11.5px;color:var(--dim)}
footer{margin-top:40px;padding-top:18px;border-top:1px solid var(--line);color:var(--dim);font-size:12.5px;display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap}
.empty{color:var(--dim);padding:34px;text-align:center}
.hidden{display:none !important}
@media (max-width:560px){ body{padding:18px 13px 60px} h1{font-size:22px} .host-h .specs{margin-left:0} }
</style>
</head>
<body>
<div class="wrap">

  <header>
    <div>
      <h1>Homelab <span class="dot">/</span> Web App Index</h1>
      <div class="sub" id="subtitle">every service across five hosts</div>
    </div>
    <div class="controls">
      <span id="stamp"></span>
      <button id="refresh">↻ Recheck</button>
    </div>
  </header>

  <div class="tiles" id="tiles"></div>

  <div class="searchbar">
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
    <input id="q" type="search" placeholder="Filter by name, host, port, or description…" autocomplete="off">
  </div>

  <div id="app"></div>

  <footer>
    <span id="foot-left"></span>
    <span id="foot-right">probes run server-side · 4s timeout</span>
  </footer>
</div>

<script>
let CATALOG = [], STATUS = {}, allCards = [];

const stateRank = {up:0, auth:1, redirect:2, "n/a":3, down:4};

function esc(s){return String(s??"").replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}

function key(hid,svc){
  // Must mirror service_key() on the server: host:port:name. Port alone is not
  // unique - g9:8009 carries two catalog rows (map + file share).
  return hid+":"+svc.port+":"+(svc.name||"");
}

function build(catalog, status){
  CATALOG = catalog; STATUS = status;
  const app = document.getElementById("app");
  app.innerHTML = "";
  allCards = [];

  catalog.forEach(host=>{
    const hostWrap = document.createElement("section");
    hostWrap.className = "host";
    hostWrap.dataset.host = host.id;

    // host header
    const hd = document.createElement("div");
    hd.className = "host-h";
    hd.innerHTML =
      `<h2>${esc(host.label)}</h2>` +
      `<span class="ip">${esc(host.host)}</span>` +
      `<span class="role">${esc(host.role)}</span>` +
      `<span class="specs">${esc(host.specs)}</span>`;
    hostWrap.appendChild(hd);

    if (host.note){
      const nn = document.createElement("div");
      nn.className = "host-note";
      nn.textContent = host.note;
      hostWrap.appendChild(nn);
    }

    const grid = document.createElement("div");
    grid.className = "grid";

    (host.services || []).forEach(svc=>{
      try {
      const st = status[key(host.id, svc)] || {state:"down", detail:"not probed"};
      const card = document.createElement("a");
      card.className = "card" + (st.state === "down" ? " down" : "");
      card.href = svc.url || "#";
      if (svc.url){ card.target = "_blank"; card.rel = "noopener"; }
      else { card.style.cursor = "default"; card.addEventListener("click", e=>e.preventDefault()); }

      const authCls = svc.auth && svc.auth.startsWith("none") ? "ok"
                    : (svc.auth && svc.auth.startsWith("login") || (svc.auth||"").includes("key") || (svc.auth||"").includes("token") ? "warn" : "");
      const tagCls = st.state === "down" ? "no" : (st.state === "auth" ? "warn" : "");

      // Defensive proto: a service may legitimately have url=null AND proto=null
      // (e.g. a shell-only tool). Never call a method on a falsy proto - doing so
      // throws inside the render loop and blanks the ENTIRE index.
      const protoLabel = svc.proto ? String(svc.proto).toUpperCase() : "NO HTTP ENDPOINT";
      const urlLabel = svc.url || (protoLabel + " — no browser endpoint");

      card.innerHTML =
        `<div class="top">
           <span class="led ${esc(st.state)}" title="${esc(st.detail)}"></span>
           <span class="nm">${esc(svc.name)}</span>
           <span class="port">:${esc(svc.port)}</span>
         </div>
         <div class="ds">${esc(svc.desc)}</div>
         <div class="meta">
           <span class="tag ${tagCls}">${esc(st.detail)}</span>
           <span class="tag ${authCls}">auth: ${esc(svc.auth)}</span>
           <span class="tag">${esc(svc.tech)}</span>
         </div>
         <div class="url">${esc(urlLabel)}</div>`;

      card.dataset.search = [svc.name, host.label, host.host, svc.port, svc.desc, svc.tech, svc.url||"", svc.auth].join(" ").toLowerCase();
      grid.appendChild(card);
      allCards.push({el: card, host: host.id, state: st.state});
      } catch (e) {
        // Isolate: one malformed service must not take down the whole index.
        console.error("failed to render service", host.id, svc && svc.name, e);
        const bad = document.createElement("div");
        bad.className = "card down";
        bad.innerHTML = `<div class="top"><span class="led down"></span>
             <span class="nm">${esc((svc && svc.name) || "unnamed service")}</span>
             <span class="port">:${esc(svc && svc.port)}</span></div>
           <div class="ds">This entry could not be rendered.</div>`;
        grid.appendChild(bad);
      }
    });

    hostWrap.appendChild(grid);
    app.appendChild(hostWrap);
  });
}

function renderTiles(status, catalog){
  let up=0, auth=0, down=0, redir=0, total=0;
  Object.values(status).forEach(s=>{
    total++;
    if(s.state==="up") up++;
    else if(s.state==="auth") auth++;
    else if(s.state==="down") down++;
    else if(s.state==="redirect") redir++;
  });
  const httpTotal = catalog.reduce((n,h)=>n + h.services.filter(s=>s.url).length, 0);
  const hosts = catalog.length;
  const tiles = [
    {k:"Reachable", v:up, s:`of ${total} probed`},
    {k:"Login required", v:auth, s:"reachable, auth-gated"},
    {k:"Unreachable", v:down, s:"down or not bound"},
    {k:"Hosts indexed", v:hosts, s:`${httpTotal} HTTP endpoints`},
  ];
  document.getElementById("tiles").innerHTML = tiles.map(t=>
    `<div class="tile"><div class="k">${t.k}</div><div class="v">${t.v} <small>${t.s}</small></div></div>`
  ).join("");
}

function applyFilter(){
  const q = document.getElementById("q").value.trim().toLowerCase();
  let shown = 0;
  allCards.forEach(c=>{
    const ok = !q || c.el.dataset.search.includes(q);
    c.el.classList.toggle("hidden", !ok);
    if(ok) shown++;
  });
  document.querySelectorAll(".host").forEach(h=>{
    const any = h.querySelectorAll(".card:not(.hidden)").length > 0;
    h.classList.toggle("hidden", !any);
  });
  document.getElementById("subtitle").textContent =
    q ? `${shown} of ${allCards.length} services match “${q}”`
      : `every service across ${CATALOG.length} hosts`;
}

async function load(force){
  const btn = document.getElementById("refresh");
  btn.disabled = true; btn.textContent = "probing…";
  // Relative to the current document so the app works at "/" AND behind a
  // subpath reverse proxy (e.g. nginx /index/). Never use a leading slash here.
  const base = location.pathname.replace(/[^/]*$/, "");
  try{
    if(force) await fetch(base + "api/refresh", {method:"POST"});
    const cat = await (await fetch(base + "api/sites")).json();
    const st  = await (await fetch(base + "api/status")).json();
    if(!Array.isArray(cat)) throw new Error("catalog is not an array — /api/sites did not return JSON (wrong base path?)");
    build(cat, st.results);
    renderTiles(st.results, cat);
    applyFilter();
    const d = new Date(st.generated*1000);
    document.getElementById("stamp").textContent = "checked " + d.toLocaleTimeString();
    document.getElementById("foot-left").textContent =
      `${allCards.length} services · catalog: sites.json · exporter: /api/sites`;
  }catch(err){
    document.getElementById("app").innerHTML = `<div class="empty">Failed to load: ${esc(err.message)}</div>`;
  }finally{
    btn.disabled = false; btn.textContent = "↻ Recheck";
  }
}

document.getElementById("q").addEventListener("input", applyFilter);
document.getElementById("refresh").addEventListener("click", ()=>load(true));
document.addEventListener("keydown", e=>{
  if(e.key === "/" && document.activeElement !== document.getElementById("q")){
    e.preventDefault(); document.getElementById("q").focus();
  }
});
load(false);
setInterval(()=>load(false), 30000);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "homelab-index/1.0"

    def log_message(self, fmt, *args):  # keep the journal quiet
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif path == "/api/sites":
            try:
                self._send(200, json.dumps(load_sites()))
            except Exception as exc:  # noqa: BLE001
                self._send(500, json.dumps({"error": str(exc)}))
        elif path == "/api/status":
            self._send(200, json.dumps(collect_status()))
        elif path in ("/health", "/healthz"):
            self._send(200, json.dumps({"ok": True}))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/refresh":
            self._send(200, json.dumps(collect_status(force=True)))
        else:
            self._send(404, json.dumps({"error": "not found"}))


def main():
    srv = ThreadingHTTPServer(("0.0.0.0", INDEX_PORT), Handler)
    print(f"homelab-index serving on 0.0.0.0:{INDEX_PORT} (sites={SITES_FILE})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
