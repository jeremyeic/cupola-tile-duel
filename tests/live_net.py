#!/usr/bin/env python3
"""Two simulated phones play Cupola online through the REAL game relay (localhost is an allowed origin there).
Run: <venv>/bin/python tests/live_net.py [URL]   (default: serve this repo on a free localhost port)
tests/e2e.py covers much more against a local stand-in; this one checks the deployed relay itself."""
import functools, http.server, os, socketserver, sys, threading, time
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def serve():
    class Q(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    s = socketserver.ThreadingTCPServer(('127.0.0.1', 0), functools.partial(Q, directory=ROOT)); s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return 'http://localhost:%d/' % s.server_address[1]

URL = sys.argv[1] if len(sys.argv) > 1 else serve()
fails = []
def check(c, m): print(('ok   ' if c else 'FAIL ') + m); c or fails.append(m)
def cu(pg, expr): return pg.evaluate('() => { const c = window.__CU; return ' + expr + '; }')
def wait(cond, timeout=15):
    t = time.time()
    while time.time() - t < timeout:
        if cond(): return True
        time.sleep(0.2)
    return cond()
with sync_playwright() as p:
    b = p.chromium.launch(channel='chrome', headless=True)
    errs = []
    def page(name):
        c = b.new_context(viewport={'width': 390, 'height': 844}, service_workers='block')
        c.add_init_script('window.__NOSW=1;')
        pg = c.new_page(); pg.on('console', lambda m: m.type == 'error' and errs.append(name + ': ' + m.text[:160]))
        pg.on('pageerror', lambda e: errs.append(name + ' PAGEERROR ' + str(e)[:200]))
        pg.goto(URL); pg.wait_for_timeout(800); return pg
    A, B = page('A'), page('B')
    A.fill('#myname', 'Ann'); A.click('[data-act=hostnet]'); A.wait_for_timeout(300)
    if A.locator('.scrim [data-act=close]').count(): A.locator('.scrim [data-act=close]').first.click()
    code = cu(A, 'c.G.gid')
    check(wait(lambda: cu(A, 'c.NET.status') == 'online'), 'host connected to the relay')
    B.fill('#myname', 'Ben'); B.click('[data-act=joinnet]'); B.fill('#jcode', code); B.click('[data-act=joingo]')
    t0 = time.time()
    check(wait(lambda: cu(B, 'c.G && c.G.mySeat') == 'B'), 'guest joined %s in %.1fs' % (code, time.time() - t0))
    check(wait(lambda: cu(A, 'c.G.names.B') == 'Ben'), 'host sees the guest')
    def mv(pg): return pg.evaluate("() => { const c = window.__CU; if (!c.canAct()) return false; c.act(c.suggestion()); return true; }")
    for i in range(10):
        n = cu(A, 'c.G.moves.length')
        if not (mv(A) or mv(B)): time.sleep(0.3); continue
        wait(lambda: cu(A, 'c.G.moves.length') == cu(B, 'c.G.moves.length'), 10)
    ma, mb = cu(A, 'c.G.moves.length'), cu(B, 'c.G.moves.length')
    check(ma >= 8 and ma == mb, 'both phones have the same moves: %d / %d' % (ma, mb))
    check(cu(A, 'c.P.stateHash(c.S)') == cu(B, 'c.P.stateHash(c.S)'), 'same game check on both')
    B.reload(); B.wait_for_timeout(2500)
    check(wait(lambda: cu(B, 'c.G && c.G.moves.length') == ma, 8), 'guest still in step after a reload')
    check(not errs, 'no page errors ' + str(errs[:4]))
    b.close()
print('FAILED: %d' % len(fails) if fails else 'ALL PASSED')
sys.exit(1 if fails else 0)
