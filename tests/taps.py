#!/usr/bin/env python3
"""Play whole games by tapping only: random visible game controls, clicked with the mouse at their place on the
screen (so a control hidden under another one is never reached). Catches dead ends a player could tap into:
the game must keep moving and reach the end with no page errors.

Run:  <venv with playwright>/bin/python tests/taps.py [chrome|webkit] [bot|local] [seed]
      (default: chrome and webkit, bot and local, seed 1)"""
import glob, os, random, sys, threading, time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
_site = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=ROOT)); _site.daemon_threads = True
threading.Thread(target=_site.serve_forever, daemon=True).start()
URL = 'http://127.0.0.1:%d/index.html' % _site.server_address[1]

# controls a player uses to play (menus, settings and leaving the game are left out)
GAME = ['sun', 'moon', 'disp', 'drawn', 'draw', 'drawmore', 'pile', 'slot', 'rotate', 'place', 'cancel', 'line', 'tile',
        'tcell', 'tline', 'tdone', 'tchip', 'chip', 'takechip', 'usechips', 'keep', 'opick', 'ook', 'oreset', 'plate',
        'sug', 'close', 'recapok', 'toastok', 'roundok', 'wnext', 'wback', 'wskip', 'walkagain', 'closeover',
        'confirmok', 'scrim', 'board', 'log', 'showround', 'undo', 'undook']
RARE = {'undo': .03, 'undook': .5, 'cancel': .25, 'walkagain': .1, 'wback': .3, 'board': .05, 'log': .05, 'showround': .1, 'scrim': .2}

PICK = """(seed) => {
  const ok = new Set(%s), rare = %s;
  let r = seed; const rnd = () => (r = (r * 1103515245 + 12345) %% 2147483648) / 2147483648;
  const scrims = document.querySelectorAll('#layer .scrim'), front = scrims[scrims.length - 1] || document;   // a sheet is open: tap inside it
  const cands = [...front.querySelectorAll('[data-act]')].concat(front === document ? [] : [front]).filter(e => ok.has(e.dataset.act) && !e.disabled &&
     !e.closest('[disabled]') && e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden');
  const picked = !!document.querySelector('[data-act=tchip].sel');      // chips that finish nothing: a person soon puts them back
  const w = cands.map(e => picked && e.dataset.act === 'cancel' ? 1.5 : rare[e.dataset.act] ?? 1);
  let tot = w.reduce((a, b) => a + b, 0); if (!tot) return null;
  let x = rnd() * tot, i = 0; while (i < w.length - 1 && (x -= w[i]) > 0) i++;
  const e = cands[i];
  e.scrollIntoView({block: 'center', inline: 'center'});
  const b = e.getBoundingClientRect(); const cx = b.left + b.width / 2, cy = b.top + b.height / 2;
  const top = document.elementFromPoint(cx, cy);
  return {act: e.dataset.act, x: cx, y: cy, hit: !!top && (top === e || e.contains(top)), n: cands.length};
}""" % (repr(GAME).replace("'", '"'), str(RARE).replace("'", '"'))

# Random taps can go hundreds without a move (an order sheet reset again and again, chips that finish nothing), so a game
# only counts as stuck when a player who means it can't move either: these, first come first, always with real taps.
SURE = ['toastok', 'recapok', 'roundok', 'wskip', 'ook', 'opick', 'tline', 'tcell', 'place', 'takechip', 'slot', 'line', 'keep', 'tdone', 'cancel', 'close', 'sun', 'moon', 'chip', 'disp', 'drawn', 'draw']
NEXT = """([sure, skip]) => {
  const scrims = document.querySelectorAll('#layer .scrim'), front = scrims[scrims.length - 1] || document;
  const free = e => !e.disabled && !e.closest('[disabled]') && e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  for (const act of sure) {
    const es = [...front.querySelectorAll('[data-act=' + act + ']')].filter(free); if (!es.length) continue;
    const e = es[skip % es.length]; e.scrollIntoView({block: 'center', inline: 'center'});
    const b = e.getBoundingClientRect(); return {act, x: b.left + b.width / 2, y: b.top + b.height / 2};
  }
  return null;
}"""

# a player waits for the page to stop scrolling before the next tap
SETTLE = """async () => { let y = -1, same = 0; for (let i = 0; i < 40 && same < 2; i++) {
  await new Promise(r => requestAnimationFrame(() => setTimeout(r, 16))); if (scrollY === y) same++; else { same = 0; y = scrollY; } } }"""

def launch(pw, which):
    if which == 'chrome': return pw.chromium.launch(channel='chrome', headless=True)
    try: return pw.webkit.launch(headless=True)
    except Exception:
        exe = sorted(glob.glob(os.path.expanduser('~/Library/Caches/ms-playwright/webkit-*/pw_run.sh')))
        return pw.webkit.launch(headless=True, executable_path=exe[-1])

def run(pw, which, mode, seed):
    b = launch(pw, which); errs = []
    ctx = b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=(which == 'webkit'), has_touch=(which == 'webkit'))
    ctx.add_init_script('window.__NOSW=1;')
    pg = ctx.new_page()
    pg.on('pageerror', lambda e: errs.append('PAGEERROR ' + str(e)[:300]))
    pg.on('console', lambda m: m.type == 'error' and errs.append(m.text[:200]))
    pg.goto(URL); pg.wait_for_timeout(400)
    pg.fill('#myname', 'Tapper'); pg.click('[data-act=%s]' % mode); pg.wait_for_timeout(300)
    hist = []
    rng = random.Random(seed); taps = misses = 0; last_moves, last_change = 0, 0; seen = {}
    st = lambda: pg.evaluate("() => { const c = window.__CU; return c.S ? {ph: c.S.phase, r: c.S.round, m: c.G.moves.length, sheet: c.ui.sheet && c.ui.sheet.k} : null }")
    t0 = time.time(); stalled = None
    while time.time() - t0 < 600:
        s = st()
        if s and s['ph'] == 'over': break
        p = pg.evaluate(PICK, rng.randrange(1, 2**30))
        if not p: pg.wait_for_timeout(120); continue
        taps += 1; seen[p['act']] = seen.get(p['act'], 0) + 1
        if not p['hit']: misses += 1
        pg.mouse.click(p['x'], p['y']); pg.wait_for_timeout(25)
        pg.evaluate(SETTLE)
        hist.append((p['act'], p['hit'], pg.evaluate("() => { const u = window.__CU.ui; return JSON.stringify(u.sel) + ' ' + (u.sheet ? u.sheet.k : '') + ' m' + (window.__CU.G ? window.__CU.G.moves.length : '') }")))
        del hist[:-30]
        if s and s['m'] != last_moves: last_moves, last_change = s['m'], taps
        if taps - last_change > 400:
            m0, tried = pg.evaluate("() => window.__CU.G.moves.length"), []
            for k in range(60):                      # one deliberate move
                p = pg.evaluate(NEXT, [SURE, k // 6])
                if not p: pg.wait_for_timeout(200); continue
                tried.append(p['act']); pg.mouse.click(p['x'], p['y']); pg.wait_for_timeout(60); pg.evaluate(SETTLE)
                if pg.evaluate("() => window.__CU.G.moves.length") > m0: break
            if pg.evaluate("() => window.__CU.G.moves.length") > m0:
                print('     after 400 random taps without a move, a deliberate one took %d: %s' % (len(tried), ' '.join(tried))); last_change = taps; continue
            stalled = {'tried': ' '.join(tried), 'state': s, 'visible': pg.evaluate("() => [...document.querySelectorAll('[data-act]')].filter(e=>e.getClientRects().length).map(e=>e.dataset.act).join(' ')"),
                       'ui': pg.evaluate("() => { const u = window.__CU.ui; return JSON.stringify({sheet: u.sheet, sel: u.sel, hint: u.hint, home: u.home}).slice(0, 400); }"),
                       'layer': pg.evaluate("() => document.querySelector('#layer').innerHTML.replace(/<svg[\\s\\S]*?<\\/svg>/g,'').slice(0, 700)"),
                       'cur': pg.evaluate("() => { const c = window.__CU; return {cur: c.S.cur, can: c.canAct(), view: c.viewSeat && c.viewSeat()}; }")}
            pg.screenshot(path=os.path.join(os.environ.get('SHOTS', '/tmp'), 'stall-%s-%s-%d.png' % (which, mode, seed)))
            break
    s = st()
    ok = s and s['ph'] == 'over' and not stalled and not errs
    print(('ok   ' if ok else 'FAIL ') + '%s %s seed %d: %s after %d taps (%d moves, %.0fs), %d taps landed on something else'
          % (which, mode, seed, s and s['ph'], taps, s and s['m'], time.time() - t0, misses))
    if stalled:
        print('     stalled:', stalled)
        for h in hist: print('       ', h)
    if errs: print('     errors:', errs[:5])
    print('     taps by control:', ' '.join('%s %d' % kv for kv in sorted(seen.items(), key=lambda kv: -kv[1])))
    unused = [a for a in GAME if a not in seen]
    print('     never tapped:', ' '.join(unused))
    b.close()
    return ok

if __name__ == '__main__':
    args = sys.argv[1:]
    browsers = [a for a in args if a in ('chrome', 'webkit')] or ['chrome', 'webkit']
    modes = [a for a in args if a in ('bot', 'local')] or ['bot', 'local']
    seeds = [int(a) for a in args if a.isdigit()] or [1]
    with sync_playwright() as pw:
        res = [run(pw, w, m, s) for w in browsers for m in modes for s in seeds]
    print('ALL PASSED' if all(res) else 'FAILED')
    sys.exit(0 if all(res) else 1)
