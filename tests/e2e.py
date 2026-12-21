#!/usr/bin/env python3
"""Cupola end-to-end tests. Two (or three) browser contexts = two phones.
tests/mock_relay.py stands in for the game relay (POST + WebSocket) and records turn alerts (POST /alert).
Moves are made through the page's own act() with the coach's suggestion (window.__CU), so the tests are quick and
the rules engine decides what is legal; a few steps tap the real buttons.

Run:  <venv with playwright>/bin/python tests/e2e.py            (all)
      <venv>/bin/python tests/e2e.py online seat                (some)"""
import json, os, random, shutil, struct, sys, tempfile, threading, time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mock_relay import RELAY, serve_relay

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
_site = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=ROOT)); _site.daemon_threads = True
threading.Thread(target=_site.serve_forever, daemon=True).start()
_relay = serve_relay(0)
URL = 'http://127.0.0.1:%d/index.html' % _site.server_address[1]
INIT = "window.__RELAY='http://127.0.0.1:%d'; window.__NOSW=1;" % _relay.server_address[1]

FAILS = []
def check(name, cond, detail=''):
    print(('ok   ' if cond else 'FAIL ') + name + ('' if cond else '  ' + str(detail)))
    if not cond: FAILS.append(name)

def phone(browser, name, errs):
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block')
    ctx.add_init_script(INIT)
    pg = ctx.new_page()
    pg.on('pageerror', lambda e: errs.append(name + ' PAGEERROR ' + str(e)[:300]))
    pg.on('console', lambda m: m.type == 'error' and errs.append(name + ': ' + m.text[:200]))
    pg.goto(URL); pg.wait_for_timeout(300)
    return pg

def cu(pg, expr): return pg.evaluate('() => { const c = window.__CU; return ' + expr + '; }')
def moves(pg): return cu(pg, 'c.G ? c.G.moves.length : -1')
def shash(pg): return cu(pg, 'c.S ? c.P.stateHash(c.S) : null')
def wait(cond, timeout=10, step=0.1):
    t = time.time()
    while time.time() - t < timeout:
        if cond(): return True
        time.sleep(step)
    return cond()

def host_online(pg, name):
    pg.fill('#myname', name); pg.click('[data-act=hostnet]'); pg.wait_for_timeout(200)
    if pg.locator('.scrim [data-act=close]').count(): pg.locator('.scrim [data-act=close]').first.click()
    return cu(pg, 'c.G.gid')

def join_online(pg, name, code):
    pg.fill('#myname', name); pg.click('[data-act=joinnet]'); pg.fill('#jcode', code); pg.click('[data-act=joingo]')

def move_once(pg):
    """The phone whose turn it is plays the coach's suggestion. True if it moved."""
    return pg.evaluate("""() => { const c = window.__CU; if (!c.S || !c.canAct()) return false;
      const a = c.suggestion(); if (!a) return false; const n = c.G.moves.length; c.act(a); return c.G.moves.length > n; }""")

def play(phones, n, timeout=60):
    """Alternate between phones until n more moves have been made (each move must reach every phone)."""
    start = moves(phones[0]); t = time.time()
    while moves(phones[0]) < start + n and time.time() - t < timeout:
        if cu(phones[0], "c.S.phase") == 'over': break
        did = False
        for pg in phones:
            if move_once(pg):
                did = True; m = moves(pg)
                wait(lambda: all(moves(q) >= m for q in phones), 8)
                break
        if not did: time.sleep(0.05)
    return moves(phones[0]) - start

def same(name, *pgs):
    ms = [moves(p) for p in pgs]; hs = [shash(p) for p in pgs]
    check(name + ': same moves and game check on every phone', len(set(ms)) == 1 and len(set(hs)) == 1, (ms, hs))

# ---------------------------------------------------------------- tests
def t_online(browser):
    errs = []; A = phone(browser, 'A', errs); B = phone(browser, 'B', errs)
    code = host_online(A, 'Ann')
    check('host shows the code banner', A.locator('.bar2 .code').count() == 1)
    join_online(B, 'Ben', code)
    check('guest joins as seat B', wait(lambda: cu(B, 'c.G && c.G.mySeat') == 'B'), cu(B, 'c.G && c.G.mySeat'))
    check('host learns the guest name', wait(lambda: cu(A, 'c.G.names.B') == 'Ben'), cu(A, 'c.G.names'))
    check('host banner gone once joined', wait(lambda: A.locator('.bar2 .code').count() == 0))
    check('names match on both', cu(A, 'JSON.stringify(c.G.names)') == cu(B, 'JSON.stringify(c.G.names)'))
    n = play([A, B], 14)
    check('14 moves made', n >= 14, n)
    same('after 14 moves', A, B)
    # take-back by the player who just moved
    mover = A if cu(A, 'c.canUndo()') else B
    other = B if mover is A else A
    before = moves(mover)
    if cu(mover, 'c.canUndo()'):
        mover.evaluate("() => window.__CU.act({t:'undo'})")
        wait(lambda: moves(other) == before + 1, 6)
        check('take-back reaches the other phone', moves(other) == before + 1 and cu(other, "c.G.moves[c.G.moves.length-1]") == 'z')
        same('after a take-back', A, B)
    else: check('someone can take back', False)
    play([A, B], 6); same('after more moves', A, B)
    # the guest reloads: it catches up from the relay and stays in step
    play([A, B], 2)
    B.reload(); B.wait_for_timeout(1500)
    check('guest reopens the game after a reload', cu(B, 'c.G && c.G.gid') == code)
    play([A, B], 4); same('after the reload', A, B)
    # a move made while the other phone is closed arrives when it opens again
    t = time.time()                             # get to A's turn first, then close B
    while not cu(A, 'c.canAct()') and time.time() - t < 10:
        if not move_once(B): time.sleep(0.05)
    wait(lambda: moves(A) == moves(B), 5)
    m0 = moves(A)
    closed = B.context; closed.close()
    t = time.time()
    while moves(A) == m0 and time.time() - t < 10:
        if not move_once(A): time.sleep(0.05)
    B2 = phone(browser, 'B2', errs)            # a fresh page has no save: an alert link brings the game back
    check('a move while B was away', moves(A) > m0)
    B2.goto(URL + '?g=%s&s=B&h=A&t=S&a=Ann&b=Ben' % code); B2.wait_for_timeout(2000)
    check('alert link rebuilds the game and catches up', wait(lambda: moves(B2) == moves(A), 8), (moves(B2), moves(A)))
    same('after catching up from a link', A, B2)
    # finish the game: both phones show the same final score
    play([A, B2], 400, timeout=240)
    check('the game ends', cu(A, 'c.S.phase') == 'over' and cu(B2, 'c.S.phase') == 'over', (cu(A, 'c.S.phase'), cu(B2, 'c.S.phase')))
    fa, fb = cu(A, 'JSON.stringify(c.S.final.players.map(p=>p.total))'), cu(B2, 'JSON.stringify(c.S.final.players.map(p=>p.total))')
    check('same final score on both phones', fa == fb, (fa, fb))
    A.evaluate("() => { const c = window.__CU; c.ui.sheet = null; c.render(); }")     # close the round-5 scoring
    check('result sheet shows', A.locator('.banner h2').count() == 1)
    # rematch: a new game with the same players; the other phone gets an invite and joins it
    A.click('.scrim [data-act=rematch]'); A.wait_for_timeout(300)
    if A.locator('.scrim [data-act=close]').count(): A.locator('.scrim [data-act=close]').first.click()
    g2 = cu(A, 'c.G.gid')
    check('rematch starts a new game', g2 != code and cu(A, 'c.G.moves.length') == 0, g2)
    check('the other phone is invited', wait(lambda: B2.locator('[data-act=invjoin]').count() == 1, 10))
    if B2.locator('[data-act=invjoin]').count(): B2.click('[data-act=invjoin]')
    check('the other phone joins the rematch', wait(lambda: cu(B2, 'c.G.gid') == g2 and cu(A, 'c.G.joined') is True, 10), (cu(B2, 'c.G.gid'), cu(A, 'c.G.joined')))
    if B2.locator('.scrim [data-act=close]').count(): B2.locator('.scrim [data-act=close]').first.click()
    play([A, B2], 6); same('in the rematch', A, B2)
    check('no page errors', not errs, errs[:4])
    A.context.close(); B2.context.close()

def t_alerts(browser):
    errs = []; A = phone(browser, 'A', errs); B = phone(browser, 'B', errs)
    B.evaluate("() => { const c = window.__CU; c.prefs.alerts = true; localStorage.setItem('cupola.prefs', JSON.stringify(c.prefs)); }")
    B.reload(); B.wait_for_timeout(300)
    bid = B.evaluate("() => JSON.parse(localStorage.getItem('cupola.alert'))")
    check('alert id is 16 characters', isinstance(bid, str) and len(bid) == 16, bid)
    code = host_online(A, 'Ann'); join_online(B, 'Ben', code)
    wait(lambda: cu(A, "(c.G.alertIds||{}).B") == bid, 8)
    check('host learns the guest alert id', cu(A, "(c.G.alertIds||{}).B") == bid, cu(A, 'c.G.alertIds'))
    play([A, B], 3)
    t = time.time()                                   # make it A's turn, so A can move once B has gone
    while not cu(A, 'c.canAct()') and time.time() - t < 10:
        if not move_once(B): time.sleep(0.05)
    wait(lambda: moves(A) == moves(B), 5)
    RELAY.alerts.clear()
    B.context.close()                                 # B is away: the next hand-over to B sends an alert
    t = time.time()
    while time.time() - t < 15 and not [a for a in RELAY.alerts if a.get('topic') == 'cupola-' + bid]:
        if not move_once(A): time.sleep(0.1)
    got = [a for a in RELAY.alerts if a.get('topic') == 'cupola-' + bid]
    check('turn alert sent through the relay to the guest topic', bool(got), RELAY.alerts[:2])
    if got:
        a = got[0]
        check('alert says your turn and links to the game', 'your turn' in a.get('title', '') and ('g=' + code) in a.get('click', '') and 's=B' in a.get('click', ''), a)
    check('no page errors', not errs, errs[:4])
    A.context.close()

def t_seat(browser):
    """A third device enters the code of a game under way and takes over one player."""
    errs = []; A = phone(browser, 'A', errs); B = phone(browser, 'B', errs)
    code = host_online(A, 'Ann'); join_online(B, 'Ben', code)
    wait(lambda: cu(B, 'c.G && c.G.mySeat') == 'B', 8)
    play([A, B], 8)
    C = phone(browser, 'C', errs)
    join_online(C, 'Ben', code)
    check('seat question shows', wait(lambda: C.locator('[data-act=seatpick]').count() == 2, 8))
    C.locator('[data-act=seatpick][data-s=B]').click()
    check('third device plays seat B', wait(lambda: cu(C, 'c.G.mySeat') == 'B' and moves(C) == moves(A), 8), (cu(C, 'c.G.mySeat'), moves(C), moves(A)))
    B.context.close()
    play([A, C], 6); same('host and the new device', A, C)
    check('no page errors', not errs, errs[:4])
    A.context.close(); C.context.close()

def t_onephone(browser):
    errs = []; A = phone(browser, 'A', errs); B = phone(browser, 'B', errs)
    code = host_online(A, 'Ann'); join_online(B, 'Ben', code)
    wait(lambda: cu(B, 'c.G && c.G.mySeat') == 'B', 8)
    play([A, B], 4)
    A.click('[data-act=menu]'); A.click('[data-act=onephone]')
    check('other phone watches', wait(lambda: cu(B, 'c.G.oneSeat') == 'A', 6))
    check('watching phone cannot move', cu(B, 'c.canAct()') is False)
    m = moves(A)
    for _ in range(8): move_once(A); time.sleep(0.05)
    check('one phone plays both sides', moves(A) >= m + 6, moves(A) - m)
    wait(lambda: moves(B) == moves(A), 6); same('while watching', A, B)
    A.click('[data-act=menu]'); A.click('[data-act=twophones]')
    check('back to two phones', wait(lambda: cu(B, 'c.G.oneSeat') is None, 6))
    play([A, B], 4); same('after switching back', A, B)
    check('no page errors', not errs, errs[:4])
    A.context.close(); B.context.close()

def t_upgrade(browser):
    """A pass-and-play game moves to two phones mid-game."""
    errs = []; A = phone(browser, 'A', errs)
    A.fill('#myname', 'Ann'); A.click('[data-act=local]'); A.wait_for_timeout(200)
    if A.locator('.scrim [data-act=close]').count(): A.locator('.scrim [data-act=close]').first.click()
    for _ in range(10): move_once(A)
    A.click('[data-act=menu]'); A.click('[data-act=upgrade]'); A.click('[data-act=upgo]')
    code = cu(A, 'c.G.gid')
    B = phone(browser, 'B', errs); join_online(B, 'Ben', code)
    check('joining a game under way asks which player', wait(lambda: B.locator('[data-act=seatpick]').count() == 2, 8))
    B.locator('[data-act=seatpick][data-s=B]').click()
    check('other phone caught up', wait(lambda: moves(B) == moves(A) and cu(B, 'c.G.mySeat') == 'B', 8), (moves(B), moves(A)))
    play([A, B], 6); same('after upgrading', A, B)
    check('no page errors', not errs, errs[:4])
    A.context.close(); B.context.close()

def t_bot(browser):
    errs = []; A = phone(browser, 'A', errs)
    A.click('[data-act=bot]'); A.wait_for_timeout(200)
    if A.locator('.scrim [data-act=close]').count(): A.locator('.scrim [data-act=close]').first.click()
    # tap-driven: pick the first face-up plate, put it on space 5, rotate, place
    wait(lambda: cu(A, 'c.canAct()'), 5)
    A.click('[data-act=disp][data-i="0"]'); A.click('[data-act=slot][data-s="4"]'); A.click('[data-act=rotate]'); A.click('[data-act=place]')
    check('placed a plate by tapping', cu(A, 'c.S.players[0].plates[4] && c.S.players[0].plates[4].rot') == 1)
    check('computer answers', wait(lambda: cu(A, 'c.canAct()') or cu(A, "c.S.phase") != 'setup', 5))
    # vs the computer, a take-back also takes back its reply
    wait(lambda: cu(A, 'c.canAct()'), 5)
    m = moves(A); A.evaluate("() => window.__CU.act({t:'undo'})")
    check('take-back returns to your turn', cu(A, 'c.canAct()') and cu(A, "c.S.players[0].plates.filter(Boolean).length") == 0, (moves(A), m))
    t = time.time()
    while cu(A, "c.S.phase") != 'over' and time.time() - t < 120:
        if cu(A, "c.ui.sheet && (c.ui.sheet.k==='walk'||c.ui.sheet.k==='round')"):
            A.evaluate("() => { window.__CU.ui.sheet = null; }"); A.evaluate("() => window.__CU.render()")
            A.evaluate("() => { const c = window.__CU; c.openGame(c.G.gid); }")
        if not move_once(A): time.sleep(0.05)
    check('a whole game against the computer', cu(A, "c.S.phase") == 'over')
    A.reload(); A.wait_for_timeout(500)
    check('finished game reopens after a reload', cu(A, "c.S && c.S.phase") == 'over')
    check('no page errors', not errs, errs[:4])
    A.context.close()

def t_oldsave(browser):
    """Saves from the old version (cupola.local, cupola.slgame) show up in Your games."""
    errs = []; A = phone(browser, 'A', errs)
    fx = os.path.join(ROOT, 'tests', 'fixtures')
    loc = open(os.path.join(fx, 'old_local.json')).read(); sl = open(os.path.join(fx, 'old_slgame_host.json')).read()
    A.evaluate("([a,b]) => { localStorage.clear(); localStorage.setItem('cupola.local', a); localStorage.setItem('cupola.slgame', b); localStorage.setItem('cupola.name', 'Jeremy'); localStorage.setItem('cupola.alert', 'abcdefghij012345'); }", [loc, sl])
    A.reload(); A.wait_for_timeout(500)
    old = json.loads(loc); oldsl = json.loads(sl)
    gids = cu(A, 'Object.keys(c.games)')
    check('old local game imported', old['ll']['gid'] in gids, gids)
    check('old two-phone game imported', oldsl['gid'] in gids, gids)
    check('old name kept', A.input_value('#myname') == 'Jeremy', A.input_value('#myname'))
    check('old alert id kept, alerts on', cu(A, 'c.prefs.alerts') and A.evaluate("() => localStorage.getItem('cupola.alert')").strip('"') == 'abcdefghij012345')
    check('old alert id used for the topic', A.evaluate("() => { const c = window.__CU; return c.G ? null : document.body.innerHTML.includes('cupola-abcdefghij012345'); }") in (True, None))
    A.click('[data-act=gopen][data-g=%s]' % old['ll']['gid']); A.wait_for_timeout(300)
    check('old local game opens where it was', cu(A, 'c.G.moves.length') == len(old['ll']['moves']) and cu(A, 'c.G.bot') == (old['mode'] == 'bot'))
    check('no page errors', not errs, errs[:4])
    A.context.close()

# ---- sound: real ggwave chirps fed to a fake microphone (Chrome's fake capture device plays a WAV) ----
def wav_write(path, samples, rate=48000):
    data = b''.join(struct.pack('<h', max(-32767, min(32767, int(v * 32767)))) for v in samples)
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 1, rate, rate * 2, 2, 16) + b'data' + struct.pack('<I', len(data)) + data)
def chirp_wav(pg, texts, path, proto):
    out = []
    for t in texts:
        f = pg.evaluate("""async ([t,proto]) => { const gg=await ggwave_factory(); const p=gg.getDefaultParameters(); p.sampleRateInp=48000; p.sampleRateOut=48000;
          const inst=gg.init(p); const w=gg.encode(inst,t,gg.ProtocolId[proto],50); return Array.from(new Float32Array(w.buffer.slice(w.byteOffset,w.byteOffset+w.byteLength))); }""", [t, proto])
        out += [0.0] * 24000 + f
    out += [0.0] * 48000
    wav_write(path, out)
def snd_phone(pw, d, wav, name, errs):
    args = ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--use-file-for-fake-audio-capture=' + wav, '--autoplay-policy=no-user-gesture-required']
    ctx = pw.chromium.launch_persistent_context(d, channel='chrome', headless=True, viewport={'width': 390, 'height': 844}, args=args, service_workers='block', permissions=['microphone'])
    ctx.add_init_script(INIT)
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    pg.on('pageerror', lambda e: errs.append(name + ' PAGEERROR ' + str(e)[:300]))
    pg.on('console', lambda m: m.type == 'error' and errs.append(name + ': ' + m.text[:200]))
    return ctx, pg
def sent_settled(pg, n):
    pg.wait_for_function('() => (window.__sndLog||[]).length >= %d && !window.__CU.SND.sending && !window.__CU.SND.queued' % n, timeout=30000)
def t_sound(pw, proto='GGWAVE_PROTOCOL_ULTRASOUND_FAST'):
    errs = []; tmp = tempfile.mkdtemp(prefix='cu-snd-'); dA, dB = os.path.join(tmp, 'A'), os.path.join(tmp, 'B')
    silence = os.path.join(tmp, 'silence.wav'); wav_write(silence, [0.0] * 48000)
    ctx, A = snd_phone(pw, dA, silence, 'sndA', errs); A.goto(URL); A.fill('#myname', 'Ann')
    A.evaluate('(p) => window.__CU.SND.setOpt("proto", p)', proto)
    A.click('[data-act=hostsnd]')
    A.wait_for_function('() => window.__CU.G && window.__CU.SND.started', timeout=15000)
    if A.locator('.scrim [data-act=close]').count(): A.locator('.scrim [data-act=close]').first.click()
    check('sound: host shows the sound banner', A.locator('.bar2').count() >= 1)
    while move_once(A): time.sleep(0.05)
    nA = moves(A)
    sent_settled(A, 2 if nA else 1)
    texts = A.evaluate('() => window.__sndLog'); hA = shash(A)
    check('sound: host chirped the invite and its moves', any(t.startswith('N') for t in texts) and sum(t.count('\nM') + t.startswith('M') for t in texts) >= nA, texts)
    wav = os.path.join(tmp, 'toB.wav'); chirp_wav(A, texts, wav, proto); ctx.close()
    ctx, B = snd_phone(pw, dB, wav, 'sndB', errs); B.goto(URL); B.fill('#myname', 'Ben')
    B.evaluate('(p) => window.__CU.SND.setOpt("proto", p)', proto)
    B.click('[data-act=joinsnd]')
    check('sound: listening sheet shows', wait(lambda: B.locator('[data-act=joinsndcancel]').count() == 1, 10))
    try: B.wait_for_function('() => window.__CU.G && window.__CU.G.moves.length >= %d' % nA, timeout=90000); got = True
    except Exception: got = False
    check('sound: guest joins by sound and gets every move (%s)' % proto, got and shash(B) == hA, (moves(B), B.evaluate('() => window.__CU.SND.diag()')))
    if not got: ctx.close(); return False
    if B.locator('.scrim [data-act=close]').count(): B.locator('.scrim [data-act=close]').first.click()
    check('sound: guest moves', move_once(B))
    nB = moves(B)
    sent_settled(B, 1)
    btexts = B.evaluate('() => window.__sndLog'); hB = shash(B)
    check('sound: resend-by-sound button shown', B.locator('[data-act=qresend]').count() >= 1)
    wav2 = os.path.join(tmp, 'toA.wav'); chirp_wav(B, btexts, wav2, proto); ctx.close()
    ctx, A = snd_phone(pw, dA, wav2, 'sndA2', errs); A.goto(URL)
    A.wait_for_function('() => window.__CU.G', timeout=8000)
    A.locator('[data-act=soundon]').first.click()
    try: A.wait_for_function('() => window.__CU.G.moves.length >= %d' % nB, timeout=60000); ok = True
    except Exception: ok = False
    check('sound: host hears the guest join and move', ok and shash(A) == hB, (moves(A), A.evaluate('() => window.__CU.SND.diag()')))
    check('sound: host learned the guest name by sound', cu(A, 'c.G.names.B') == 'Ben', cu(A, 'c.G.names'))
    check('sound: no page errors', not errs, errs[:4])
    ctx.close(); shutil.rmtree(tmp, ignore_errors=True)
    return ok

TESTS = {'online': t_online, 'alerts': t_alerts, 'seat': t_seat, 'onephone': t_onephone, 'upgrade': t_upgrade, 'bot': t_bot, 'oldsave': t_oldsave, 'sound': None}
if __name__ == '__main__':
    pick = sys.argv[1:] or list(TESTS)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome', headless=True)
        for k in pick:
            print('--', k); t0 = time.time()
            try:
                if k == 'sound': t_sound(pw) or t_sound(pw, 'GGWAVE_PROTOCOL_AUDIBLE_FAST')
                else: TESTS[k](browser)
            except Exception as e: check(k + ' ran without crashing', False, repr(e)[:400])
            print('   (%.1fs)' % (time.time() - t0))
        browser.close()
    print('FAILED: ' + ', '.join(FAILS) if FAILS else 'ALL PASSED')
    sys.exit(1 if FAILS else 0)
