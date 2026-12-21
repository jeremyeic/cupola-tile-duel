#!/usr/bin/env python3
"""Two simulated phones play Cupola online through the real game relay (localhost is an allowed origin).
Run: <venv>/bin/python tests/live_net.py [URL]   (default: serve this repo on a free localhost port)"""
import functools, http.server, os, socketserver, sys, threading, time
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def serve():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=ROOT)
    class Q(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    h = functools.partial(Q, directory=ROOT)
    s = socketserver.ThreadingTCPServer(('127.0.0.1', 0), h); s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return 'http://localhost:%d/' % s.server_address[1]

URL = sys.argv[1] if len(sys.argv) > 1 else serve()
fails = []
def check(c, m): print(('ok   ' if c else 'FAIL ') + m); c or fails.append(m)
with sync_playwright() as p:
    b = p.chromium.launch(channel='chrome', headless=True)
    errs = []
    def page(name):
        c = b.new_context(viewport={'width': 390, 'height': 844}, service_workers='block')
        pg = c.new_page(); pg.on('console', lambda m: m.type == 'error' and errs.append(name + ': ' + m.text[:160]))
        pg.on('pageerror', lambda e: errs.append(name + ' PAGEERROR ' + str(e)[:200]))
        pg.goto(URL); pg.wait_for_timeout(1200); return pg
    A, B = page('A'), page('B')
    A.fill('#slName', 'Ann'); A.click('#nlHost'); A.wait_for_timeout(1500)
    code = A.locator('p.code').first.text_content().strip()
    A.get_by_text('Done').click()
    B.fill('#slName', 'Ben'); B.fill('#nlCode', code); B.click('#nlJoin')
    t0 = time.time()
    while time.time() - t0 < 20 and B.locator('#jNet').count(): B.wait_for_timeout(300)
    check(not B.locator('#jNet').count(), 'guest joined %s in %.1fs' % (code, time.time() - t0))
    A.wait_for_timeout(1500)
    sa, sb = A.locator('#status').text_content(), B.locator('#status').text_content()
    print('   A:', sa[:90]); print('   B:', sb[:90])
    # play: whoever's turn it is clicks offered targets until the move count goes up on both
    def moves(pg): return pg.evaluate("JSON.parse(localStorage.getItem('cupola.slgame')||'{}').moves?.length||0")
    import random; random.seed(1)
    sel = '#game [data-sun],#game [data-moon],#game [data-chip],#game [data-disp],#game [data-drawn],#game [data-slot],#game [data-line],#game [data-tcell],#game [data-tline],[data-act=place],[data-act=chip],[data-act=tdone]'
    for step in range(200):
        if moves(A) >= 2 and moves(B) >= 2: break
        for pg in (A, B):
            vis = [x for x in pg.locator(sel).all() if x.is_visible()]
            if vis:
                try: random.choice(vis).click(timeout=500)
                except Exception: pass
        A.wait_for_timeout(150)
    A.wait_for_timeout(2500)
    ma, mb = moves(A), moves(B)
    check(ma >= 2 and ma == mb, 'both phones have the same moves: %d / %d' % (ma, mb))
    ha = A.evaluate("JSON.parse(localStorage.getItem('cupola.slgame')).moves.join(',')"); hb = B.evaluate("JSON.parse(localStorage.getItem('cupola.slgame')).moves.join(',')")
    check(ha == hb, 'same move list on both')
    # reload the guest: it catches up from the relay
    B.reload(); B.wait_for_timeout(2500)
    check(moves(B) == ma, 'guest still in step after a reload: %d' % moves(B))
    check(not errs, 'no page errors ' + str(errs[:4]))
    b.close()
print('FAILED: %d' % len(fails) if fails else 'ALL PASSED')
sys.exit(1 if fails else 0)
