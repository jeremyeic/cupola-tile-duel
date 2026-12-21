#!/usr/bin/env python3
"""Build the standalone site from the single source file, like the other games.
Writes the site next to this script (GitHub Pages serves the repo root): index.html, sw.js, manifest.webmanifest.
The cache name in sw.js changes on every build so phones pick up new versions."""
import hashlib, json, os, time

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, 'src', 'cupola.src.html')
OUT = ROOT

src = open(SRC, encoding='utf-8').read()
digest = hashlib.sha256(src.encode()).hexdigest()[:8]
version = os.environ.get('CU_VERSION') or time.strftime('%Y%m%d-%H%M') + '-' + digest
html = src.replace('@@VERSION@@', version)
open(os.path.join(OUT, 'index.html'), 'w', encoding='utf-8').write(html)

LIB = 'https://cdn.jsdelivr.net/npm/ggwave@0.4.0/ggwave.js'
sw = f"""// Cupola service worker. Pages: network first (so updates arrive), everything else: cache first.
const CACHE = 'cupola-{version}';
const LIB = '{LIB}';
const CORE = ['./', 'index.html', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'apple-touch-icon.png'];
self.addEventListener('install', e => {{
  e.waitUntil(caches.open(CACHE).then(async c => {{
    await c.addAll(CORE);
    try {{ const r = await fetch(LIB, {{mode: 'cors'}}); if (r.ok) await c.put(LIB, r); }} catch (_) {{}}
  }}).then(() => self.skipWaiting()));
}});
self.addEventListener('activate', e => {{
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
}});
self.addEventListener('fetch', e => {{
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.hostname.endsWith('ntfy.sh') || url.hostname.startsWith('game-relay.')) return;   // live relay and alerts: never cache
  if (req.mode === 'navigate') {{
    e.respondWith(fetch(req).then(r => {{ if (r.ok) {{ const copy = r.clone(); caches.open(CACHE).then(c => c.put('index.html', copy)); }} return r; }})
      .catch(() => caches.match('index.html', {{ignoreSearch: true}})));
    return;
  }}
  e.respondWith(caches.open(CACHE).then(async c => {{
    const hit = await c.match(req, {{ignoreSearch: url.origin === location.origin}});
    if (hit) return hit;
    try {{ const r = await fetch(req); if (r.ok || r.type === 'opaque') c.put(req, r.clone()); return r; }}
    catch (_) {{ return url.origin === location.origin ? c.match('index.html') : Response.error(); }}
  }}));
}});
"""
open(os.path.join(OUT, 'sw.js'), 'w').write(sw)

# Same id and scope as before, so phones that added Cupola to the Home Screen keep it.
manifest = {
    "id": "./", "name": "Cupola Tile Duel", "short_name": "Cupola",
    "description": "A two-player tile-drafting duel. Play the computer, pass one phone, or play on two phones online or by sound.",
    "start_url": "./", "scope": "./", "display": "standalone",
    "background_color": "#2638c0", "theme_color": "#2638c0",
    "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}],
    "launch_handler": {"client_mode": ["navigate-existing", "auto"]},
    "handle_links": "preferred"}
open(os.path.join(OUT, 'manifest.webmanifest'), 'w').write(json.dumps(manifest, indent=2) + '\n')
print('Built', version)
