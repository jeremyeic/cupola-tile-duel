#!/usr/bin/env python3
"""A phone that has the old Cupola (git aaf541a, the version before the rebuild) installed, with its saves and its
service worker, gets the new build: the page and the new service worker must take over, every file the worker
keeps for offline play must be there, it must work offline, and the old games must show up and open.

Run:  <venv with playwright>/bin/python tests/upgrade.py [old-commit]      (needs git; Chrome)"""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD = sys.argv[1] if len(sys.argv) > 1 else 'aaf541a'
tmp = tempfile.mkdtemp(prefix='cupola-upgrade-')
old_dir = os.path.join(tmp, 'old'); os.makedirs(old_dir)
subprocess.run('git -C "%s" archive %s | tar -x -C "%s"' % (ROOT, OLD, old_dir), shell=True, check=True)
SERVE = {'dir': old_dir}

class H(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def translate_path(self, path):
        p = super().translate_path(path)
        return os.path.join(SERVE['dir'], os.path.relpath(p, os.getcwd()))
    def end_headers(self):
        self.send_header('Cache-Control', 'no-cache'); super().end_headers()
srv = ThreadingHTTPServer(('127.0.0.1', 0), H); srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = 'http://127.0.0.1:%d/' % srv.server_address[1]

NEW_BUILD = re.search(r'<meta name="build" content="([^"]+)"', open(os.path.join(ROOT, 'index.html')).read()).group(1)
CORE = re.search(r"const CORE = (\[[^\]]*\])", open(os.path.join(ROOT, 'sw.js')).read()).group(1).replace("'", '"')

FAILS = []
def check(name, cond, detail=''):
    print(('ok   ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(detail)), flush=True)
    if not cond: FAILS.append(name)

with sync_playwright() as pw:
    b = pw.chromium.launch(channel='chrome', headless=True)
    ctx = b.new_context(viewport={'width': 390, 'height': 844}, service_workers='allow')
    pg = ctx.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append('PAGEERROR ' + str(e)[:300]))
    pg.on('console', lambda m: m.type == 'error' and 'ntfy' not in m.text and errs.append(m.text[:200]))
    # 1. the old version, installed, with its saves
    pg.goto(URL); pg.wait_for_timeout(500)
    print('     old page loaded', flush=True)
    pg.evaluate("() => navigator.serviceWorker.register('sw.js')")    # the old page registers only on https; do what it does there
    ready = pg.evaluate("() => Promise.race([navigator.serviceWorker.ready.then(() => 'ready'), new Promise(r => setTimeout(() => r('timeout'), 20000))])")
    print('     old worker:', ready, flush=True)
    old_keys = pg.evaluate("() => caches.keys()")
    check('old version installed its service worker', bool(old_keys) and pg.evaluate("() => !!navigator.serviceWorker.controller") in (True, False), old_keys)
    fx = os.path.join(ROOT, 'tests', 'fixtures')
    loc = open(os.path.join(fx, 'old_local.json')).read(); sl = open(os.path.join(fx, 'old_slgame_host.json')).read()
    pg.evaluate("([a,b]) => { localStorage.setItem('cupola.local', a); localStorage.setItem('cupola.slgame', b); localStorage.setItem('cupola.name', 'Jeremy'); }", [loc, sl])
    pg.reload(); pg.wait_for_timeout(800)
    check('old page is controlled by the old worker', pg.evaluate("() => !!navigator.serviceWorker.controller"))
    errs.clear()
    # 2. the new build goes live
    SERVE['dir'] = ROOT
    pg.reload(); pg.wait_for_timeout(1500)
    build = pg.evaluate("() => (document.querySelector('meta[name=build]')||{}).content")
    check('first reload after the deploy shows the new build', build == NEW_BUILD, build)
    t = time.time()
    while time.time() - t < 15:
        keys = pg.evaluate("() => caches.keys()")
        if keys == ['cupola-' + NEW_BUILD]: break
        pg.wait_for_timeout(300)
    check('new worker installed, old cache removed', keys == ['cupola-' + NEW_BUILD], keys)
    pg.reload(); pg.wait_for_timeout(1000)
    sw = pg.evaluate("() => navigator.serviceWorker.controller && navigator.serviceWorker.controller.scriptURL")
    st = pg.evaluate("async () => { const r = await navigator.serviceWorker.getRegistration(); return r && r.active && r.active.state; }")
    check('page controlled by the new worker', bool(sw) and st == 'activated', (sw, st))
    got = pg.evaluate("async (core) => { const c = await caches.open('cupola-%s'); return Promise.all(core.map(async u => { const r = await c.match(u); return [u, r ? r.status : null]; })); }" % NEW_BUILD, json.loads(CORE))
    check('every file kept for offline play is cached (200)', all(s == 200 for u, s in got), got)
    lib = pg.evaluate("async () => { const c = await caches.open('cupola-%s'); return !!(await c.match('https://cdn.jsdelivr.net/npm/ggwave@0.4.0/ggwave.js')); }" % NEW_BUILD)
    print('     (sound library cached: %s; it needs the internet at install time)' % lib)
    # 3. old games
    gids = pg.evaluate("() => Object.keys(window.__CU.games)")
    old = json.loads(loc); oldsl = json.loads(sl)
    check('both old games in Your games', old['ll']['gid'] in gids and oldsl['gid'] in gids, gids)
    check('home lists them', pg.locator('[data-act=gopen][data-g=%s]' % old['ll']['gid']).count() == 1 and pg.locator('[data-act=gopen][data-g=%s]' % oldsl['gid']).count() == 1)
    pg.click('[data-act=gopen][data-g=%s]' % oldsl['gid']); pg.wait_for_timeout(400)
    g = pg.evaluate("() => { const G = window.__CU.G; return {seat: G.mySeat, role: G.role, host: G.hostSeat, net: G.net, joined: G.joined, names: G.names}; }")
    check('old two-phone game: host, seat A, internet, waiting for the other phone',
          g['seat'] == 'A' and g['role'] == 'host' and g['host'] == 'A' and g['net']['internet'] and not g['joined'], g)
    check('it shows the game code to join', pg.locator('.bar2 .code').count() == 1)
    pg.evaluate("() => window.__CU.goHome()"); pg.wait_for_timeout(200)
    pg.click('[data-act=gopen][data-g=%s]' % old['ll']['gid']); pg.wait_for_timeout(400)
    g = pg.evaluate("() => { const c = window.__CU; return {m: c.G.moves.length, bot: c.G.bot, role: c.G.role, ph: c.S.phase}; }")
    check('old game against the computer opens where it was', g['m'] == len(old['ll']['moves']) and g['bot'] and g['role'] == 'local', g)
    # 4. offline
    ctx.set_offline(True)
    pg.reload(); pg.wait_for_timeout(1200)
    build = pg.evaluate("() => (document.querySelector('meta[name=build]')||{}).content")
    check('opens offline with the new build', build == NEW_BUILD, build)
    check('the open game is still there offline', pg.evaluate("() => !!(window.__CU.G && window.__CU.S)"))
    ctx.set_offline(False)
    check('no page errors', not errs, errs[:5])
    b.close()
shutil.rmtree(tmp, ignore_errors=True)
print('FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED')
sys.exit(1 if FAILS else 0)
