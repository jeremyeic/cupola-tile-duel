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
    B2.evaluate("() => { const c = window.__CU; c.ui.sheet = null; c.render(); }")    # B2 closes its round-5 scoring too, as a player would, so 'Join it' isn't under it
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

# ---------- Pocket Table: deleting games in progress, and the app's own sound switch (games-ios/docs/LAYOUT.md 3-5) ----------
# The app's bridges, as stand-ins that only keep what the page sent ([bridge, message] in window.__sent), as games-ios/tests/desktop/screens.py does.
APP_STUB = """(() => { window.__sent = [];
  const h = n => ({postMessage: m => { try { window.__sent.push([n, JSON.parse(JSON.stringify(m))]); } catch (_) {} }});
  window.webkit = {messageHandlers: {app: h('app'), nearby: h('nearby')}}; })();"""
# Counts audio contexts made, oscillators made, and oscillators stopped at once (stop() with no time: the chime's own
# stops always give one). __cutOnChime: the app turns effects off right after a chime starts, while it sounds.
AUDIO_SPY = """(() => { window.__ac = 0; window.__osc = 0; window.__stopNow = 0; const AC = window.AudioContext; if (!AC) return;
  window.AudioContext = class extends AC { constructor(...a){ super(...a); window.__ac++; } };
  const mk = AC.prototype.createOscillator;
  AC.prototype.createOscillator = function(){ const o = mk.call(this); window.__osc++; const st = o.stop.bind(o);
    o.stop = (...a) => { if (!a.length) window.__stopNow++; return st(...a); };
    if (window.__cutOnChime) { window.__cutOnChime = false; setTimeout(() => { window.__appAudio = {fx: false, music: true}; dispatchEvent(new Event('appaudio')); }, 0); }
    return o; }; })();"""
STORE = '() => { const o = {}; for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); o[k] = localStorage.getItem(k); } return o; }'
BASE = URL.rsplit('/', 1)[0] + '/'
def app_page(browser, errs, audio=None, app=True):
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block'); ctx.add_init_script(INIT)
    if app: ctx.add_init_script(APP_STUB)
    if audio is not None: ctx.add_init_script('window.__appAudio = %s;' % json.dumps(audio))
    ctx.add_init_script(AUDIO_SPY)
    pg = ctx.new_page(); pg.on('pageerror', lambda e: errs.append('PAGEERROR ' + str(e)[:300])); pg.on('console', lambda m: m.type == 'error' and errs.append(m.text[:200]))
    return pg
def sent(pg, op=None): return [m for m in pg.evaluate('() => window.__sent || []') if op is None or (m[1] or {}).get('op') == op]
def ongoing(pg):
    o = sent(pg, 'ongoing'); return o[-1][1] if o else None
def app_home(pg):
    """Back to the home screen as a fresh start does (nothing open last)."""
    pg.evaluate("() => localStorage.removeItem('cupola.cur')"); pg.goto(URL); pg.wait_for_function('() => window.__CU && window.__CU.ui.home && !window.__CU.G', timeout=8000)
def app_new(pg, how):
    """A new saved game made with the home screen's own buttons: 'local', 'bot' or 'near' (hosted). Its code."""
    app_home(pg); before = set(cu(pg, 'Object.keys(c.games)'))
    pg.click('[data-act=%s]' % {'local': 'local', 'bot': 'bot', 'near': 'hostnear'}[how])
    pg.wait_for_function('() => window.__CU.G', timeout=8000); pg.wait_for_timeout(300)
    new = set(cu(pg, 'Object.keys(c.games)')) - before
    return new.pop() if len(new) == 1 else None
def t_app(browser):
    errs = []; pg = app_page(browser, errs); pg.goto(URL); pg.wait_for_timeout(400)
    o = ongoing(pg); check('app: the list of games in progress says the app may delete them', o is not None and o.get('canDelete') is True, o)
    gl, gb, gn = app_new(pg, 'local'), app_new(pg, 'bot'), app_new(pg, 'near')
    check('app: one-device, vs computer and nearby games made', gl and gb and gn, (gl, gb, gn))
    near = lambda: pg.evaluate("() => [JSON.parse(localStorage.getItem('near.gids') || '[]'), JSON.parse(localStorage.getItem('near.hosts') || '[]')]")
    check('app: the nearby game is marked nearby', all(gn in l for l in near()), near())
    saved = lambda: json.loads(pg.evaluate("() => localStorage.getItem('cupola.games') || '{}'"))
    app_home(pg); pg.evaluate('() => { window.__sent.length = 0; }')
    r = pg.evaluate('(id) => window.__deleteSaved(id)', gl); o = ongoing(pg)
    check('app: __deleteSaved deletes a one-device game', r is True and gl not in saved() and gl not in cu(pg, 'Object.keys(c.games)'), r)
    check('app: ...and tells the new list at once, with canDelete', o and o.get('canDelete') is True and gl not in [e['id'] for e in o['list']] and {gb, gn} <= {e['id'] for e in o['list']}, o)
    check('app: ...and the home screen no longer shows it', pg.locator('[data-act=gopen][data-g="%s"]' % gl).count() == 0 and pg.locator('[data-act=gopen][data-g="%s"]' % gb).count() == 1)
    pg.evaluate('(id) => window.__openSaved(id)', gb); pg.wait_for_function('(id) => window.__CU.G && window.__CU.G.gid === id', arg=gb, timeout=5000); pg.wait_for_timeout(300)
    pg.evaluate("() => { const b = document.querySelector('[data-act=menu]'); if (b) b.click(); }"); pg.wait_for_timeout(200)
    r = pg.evaluate('(id) => window.__deleteSaved(id)', gb); pg.wait_for_timeout(300)
    st = cu(pg, "({G: !!c.G, home: c.ui.home, sheet: c.ui.sheet, cur: localStorage.getItem('cupola.cur'), shows: !!document.querySelector('.home')})")
    check('app: deleting the open vs-computer game goes home and deletes it', r is True and not st['G'] and st['home'] and not st['sheet'] and st['shows'] and st['cur'] == 'null' and gb not in saved(), st)
    pg.evaluate('(id) => window.__openSaved(id)', gn); pg.wait_for_function('(id) => window.__CU.G && window.__CU.G.gid === id', arg=gn, timeout=5000); pg.wait_for_timeout(300)
    pg.evaluate('() => { window.__sent.length = 0; }'); r = pg.evaluate('(id) => window.__deleteSaved(id)', gn); pg.wait_for_timeout(300)
    closed = [m for m in sent(pg, 'close') if m[0] == 'nearby' and m[1].get('gid') == gn]
    check('app: deleting the open nearby game closes it nearby, goes home, deletes it and its nearby marks', r is True and closed and cu(pg, '!c.G && c.ui.home') and gn not in saved() and not any(gn in l for l in near()), (closed, near()))
    check('app: __deleteSaved of an unknown game is false', pg.evaluate("() => window.__deleteSaved('zzzzz')") is False and pg.evaluate("() => window.__deleteSaved('constructor')") is False)
    o = ongoing(pg); check('app: the last list is empty', o and o['list'] == [], o)
    keep, gone = app_new(pg, 'local'), app_new(pg, 'near'); keep2 = app_new(pg, 'bot'); app_home(pg)
    ctx = pg.context; pg.close(); errs2 = []; pg = ctx.new_page(); pg.on('pageerror', lambda e: errs2.append(str(e)))
    reqs, socks = [], []; pg.on('request', lambda q: reqs.append(q.url)); pg.on('websocket', lambda w: socks.append(w.url))
    pg.goto(BASE + 'manifest.webmanifest'); before = pg.evaluate(STORE)
    pg.goto(URL + '?applist=1'); pg.wait_for_function('() => (window.__sent || []).length >= 1', timeout=5000); pg.wait_for_timeout(800)
    after, msgs = pg.evaluate(STORE), pg.evaluate('() => window.__sent')
    check('app: ?applist=1 writes nothing', after == before, [k for k in set(before) | set(after) if before.get(k) != after.get(k)])
    check('app: ?applist=1 tells the list once, with canDelete, and starts nothing', len(msgs) == 1 and msgs[0][1].get('canDelete') is True and {e['id'] for e in msgs[0][1]['list']} == {keep, gone, keep2} and pg.evaluate('() => typeof window.__CU') == 'undefined', msgs)
    pg.goto(BASE + 'manifest.webmanifest'); before = pg.evaluate(STORE); reqs.clear()
    pg.goto(URL + '?appdelete=' + gone); pg.wait_for_function('() => (window.__sent || []).length >= 1', timeout=5000); pg.wait_for_timeout(800)
    after, msgs = pg.evaluate(STORE), pg.evaluate('() => window.__sent')
    bg, ag = json.loads(before['cupola.games']), json.loads(after['cupola.games']); bg.pop(gone)
    check('app: ?appdelete deletes that game and leaves the other saved games as they were', ag == bg and gone not in ag and keep in ag and keep2 in ag, (list(ag), list(bg)))
    others = [k for k in set(before) | set(after) if k not in ('cupola.games', 'near.gids', 'near.hosts') and before.get(k) != after.get(k)]
    check('app: ?appdelete writes nothing else', not others, others)
    nb, na = [set(json.loads(before.get(k) or '[]')) for k in ('near.gids', 'near.hosts')], [set(json.loads(after.get(k) or '[]')) for k in ('near.gids', 'near.hosts')]
    check("app: ?appdelete forgets only that game's nearby marks", gone in nb[0] and na == [nb[0] - {gone}, nb[1] - {gone}], (nb, na))
    check('app: ?appdelete tells the new list once, with canDelete', len(msgs) == 1 and msgs[0][0] == 'app' and msgs[0][1].get('op') == 'ongoing' and msgs[0][1].get('canDelete') is True and {e['id'] for e in msgs[0][1]['list']} == {keep, keep2}, msgs)
    relay = INIT.split("'")[1]
    check('app: ?appdelete opens, plays and connects nothing', pg.evaluate('() => typeof window.__CU') == 'undefined' and pg.evaluate('() => window.__ac') == 0 and not socks and not any(u.startswith(relay) or 'game-relay' in u or 'ntfy' in u for u in reqs), (reqs, socks))
    check('app: ?appdelete stops only with its own message', all('appdelete' in e or 'applist' in e for e in errs2), errs2)
    pg.goto(BASE + 'manifest.webmanifest'); before = pg.evaluate(STORE)
    pg.goto(URL + '?appdelete=zzzzz'); pg.wait_for_function('() => (window.__sent || []).length >= 1', timeout=5000); pg.wait_for_timeout(500)
    check('app: ?appdelete of an unknown game writes nothing and tells the list', pg.evaluate(STORE) == before and len(pg.evaluate('() => window.__sent')) == 1)
    pg.goto(URL); pg.wait_for_function('() => window.__CU', timeout=8000); pg.wait_for_timeout(300)
    pg.click('[data-act=gdel][data-g="%s"]' % keep); pg.click('[data-act=confirmok]'); pg.wait_for_timeout(500); o = ongoing(pg)
    check('app: Delete in Your games still deletes, and the list follows', keep not in saved() and keep2 in saved() and o and keep not in [e['id'] for e in o['list']] and o.get('canDelete') is True, o)
    check('app: no page errors', not errs, errs[:4])
    ctx.close()

def t_appsound(browser):
    """The turn chime against window.__appAudio.fx (set before load, then the appaudio event): counted oscillators."""
    def bot_turn(pg, first=False):
        """Play one move vs the computer (the first by tapping) and wait for its answer. Oscillators made meanwhile."""
        n = pg.evaluate('() => window.__osc'); m0 = cu(pg, 'c.G ? c.G.moves.length : 0')
        if first:
            pg.click('[data-act=bot]'); pg.wait_for_function('() => window.__CU.G', timeout=8000)
            def ready():
                if pg.locator('.scrim [data-act=close]').count(): pg.locator('.scrim [data-act=close]').first.click()
                return cu(pg, 'c.canAct() && !c.ui.sheet')
            wait(ready, 8, 0.2)
            pg.click('[data-act=disp][data-i="0"]'); pg.click('[data-act=slot][data-s="4"]'); pg.click('[data-act=place]')
        else:
            pg.click('header.top h1'); move_once(pg)            # a touch, as a player's would be, then a move
        ok = wait(lambda: cu(pg, "c.canAct() && c.S.phase !== 'over' && c.G.moves.length >= %d" % (m0 + 2)), 8); pg.wait_for_timeout(300)      # its answer too
        if not ok: print('   bot turn:', cu(pg, '[c.canAct(), c.G.moves.length, c.ui.sheet && c.ui.sheet.k, c.S.phase]'))
        return ok, pg.evaluate('() => window.__osc') - n
    errs = []
    w = app_page(browser, errs, app=False); w.goto(URL); ok, n = bot_turn(w, True)
    check('sound: on the website the chime sounds as before', ok and n >= 2, (ok, n)); w.context.close()
    a = app_page(browser, errs, {'fx': False}); a.goto(URL); ok, n = bot_turn(a, True)
    check('sound: app effects off before load: no chime, no audio made', ok and n == 0 and a.evaluate('() => window.__ac') == 0, (ok, n))
    a.click('[data-act=menu]'); a.wait_for_timeout(200)
    check('sound: the menu says the app has effects off', 'Off in Pocket Table’s settings' in a.inner_text('.sheet'))
    a.evaluate('() => { window.__appAudio = {fx: true, music: true}; dispatchEvent(new Event("appaudio")); }'); a.wait_for_timeout(100)
    check('sound: ...and no longer once it is on', 'Off in Pocket Table' not in a.inner_text('.sheet') and 'Vs the computer and online' in a.inner_text('.sheet'))
    a.keyboard.press('Escape'); a.evaluate("() => { const c = window.__CU; c.ui.sheet = null; c.render(); }")
    ok, n = bot_turn(a)
    check('sound: app effects on: the chime sounds', ok and n >= 2, (ok, n))
    check("sound: the player's own switch keeps its saved value", cu(a, 'c.prefs.beep') is True)
    a.evaluate('() => { window.__cutOnChime = true; window.__stopNow = 0; }'); ok, n = bot_turn(a)
    check('sound: app effects off while a chime sounds: it stops at once', ok and n >= 2 and a.evaluate('() => window.__stopNow') >= 2, (ok, n, a.evaluate('() => window.__stopNow')))
    ok, n = bot_turn(a)
    check('sound: ...and the next chime stays silent', ok and n == 0, (ok, n))
    check('sound: no page errors', not errs, errs[:4]); a.context.close()

def t_appname(browser):
    """One name for every game (LAYOUT.md section 6): window.__appPlayer before load, the appplayer event, op 'name' posts."""
    name_posts = lambda: [m[1].get('name') for m in sent(pg, 'name') if m[0] == 'app']
    saved = lambda: pg.evaluate("() => localStorage.getItem('cupola.name')")
    def load(q=''):
        pg.goto(URL + q); pg.wait_for_function('() => window.__CU', timeout=8000); pg.wait_for_timeout(300)
    errs = []; pg = app_page(browser, errs); ctx = pg.context; ctx.add_init_script("window.__appPlayer = window.__appPlayer || {name: ''};")
    load(); check('name: no saved name and none in the app: nothing told', name_posts() == [], sent(pg))
    pg.click('#myname'); pg.keyboard.type('Ana'); pg.wait_for_timeout(300)
    check('name: typing alone saves nothing and tells nothing, as before', name_posts() == [] and saved() is None, (name_posts(), saved()))
    pg.click('[data-act=joinnet]'); pg.wait_for_timeout(200)
    check('name: once the box is saved, the app is told the new name', name_posts() == ['Ana'] and saved() == '"Ana"', (name_posts(), saved()))
    pg.click('[data-act=joinnet]'); pg.wait_for_timeout(200)
    check('name: saving the same name again tells nothing', name_posts() == ['Ana'], name_posts())
    pg.click('#myname'); pg.keyboard.type('x'); pg.click('[data-act=apphome]'); pg.wait_for_timeout(200)
    check('name: All games keeps a name just typed and tells it', name_posts()[-1:] == ['Anax'] and saved() == '"Anax"', name_posts())
    pg.fill('#myname', 'Ana'); pg.click('[data-act=joinnet]')
    load(); check('name: a saved name goes to the app once at start while the app has none', name_posts() == ['Ana'], name_posts())
    pg.evaluate("() => { window.__sent.length = 0; document.querySelector('#name2').value = 'Di'; }"); pg.click('[data-act=joinnet]'); pg.wait_for_timeout(200)
    check("name: the other player's name (one phone) tells the app nothing", name_posts() == [] and pg.evaluate("() => localStorage.getItem('cupola.name2')") == '"Di"', name_posts())
    pg.fill('#myname', ''); pg.click('#myname'); pg.keyboard.type('Zoë Smith'); pg.click('[data-act=joinnet]'); pg.wait_for_timeout(200); typed = json.loads(saved())
    check('name: the box keeps 8 letters, then cleans them', typed == 'Zo Smit', typed)
    pg.fill('#myname', 'Ana'); pg.click('[data-act=joinnet]')
    gl = app_new(pg, 'local'); names = lambda: json.loads(pg.evaluate("() => localStorage.getItem('cupola.games')"))[gl]['names']; before = names()
    ctx.add_init_script("window.__appPlayer = {name: 'Zoë Smith'};"); app_home(pg)
    check("name: the app's name, cleaned as the box does, is the saved name and fills the box", saved() == json.dumps(typed) and pg.input_value('#myname') == typed and name_posts() == [], (saved(), pg.input_value('#myname'), name_posts()))
    pg.evaluate('() => { window.__sent.length = 0; window.__appPlayer = {name: "Ben"}; window.dispatchEvent(new Event("appplayer")); }'); pg.wait_for_timeout(200)
    check("name: appplayer changes the saved name and the box, and isn't told back", saved() == '"Ben"' and pg.input_value('#myname') == 'Ben' and name_posts() == [], (saved(), name_posts()))
    check('name: games already started keep their names', names() == before, (names(), before))
    pg.evaluate('() => { window.__appPlayer = {name: ""}; window.dispatchEvent(new Event("appplayer")); }'); pg.wait_for_timeout(200)
    check('name: an empty name from the app changes nothing', saved() == '"Ben"' and pg.input_value('#myname') == 'Ben')
    pg.evaluate('() => { window.__appPlayer = {name: "Ben"}; }')
    pg.click('[data-act=bot]'); pg.wait_for_function('() => window.__CU.G', timeout=5000)
    check('name: a new game uses it', cu(pg, 'c.G.names.A') == 'Ben', cu(pg, 'c.G.names'))
    check('name: no page errors', not errs, errs[:4])
    for q in ('?applist=1', '?appdelete=zzzzz'):
        pg.goto(BASE + 'manifest.webmanifest'); st = pg.evaluate(STORE)
        pg.goto(URL + q); pg.wait_for_function('() => (window.__sent || []).length >= 1', timeout=5000); pg.wait_for_timeout(500)
        check('name: %s tells no name and writes none' % q[1:], [m[1].get('op') for m in sent(pg)] == ['ongoing'] and pg.evaluate(STORE) == st, sent(pg))
    ctx.add_init_script("window.__appPlayer = {name: ''};"); load()
    check("name: with the app's name gone, the saved one is told at start", name_posts() == ['Ben'], name_posts())
    ctx.close()
    w = app_page(browser, errs, app=False); w.goto(URL); w.wait_for_timeout(300); w.fill('#myname', 'Ana'); w.click('[data-act=joinnet]'); w.goto(URL); w.wait_for_timeout(300)
    check('name: the website keeps its own name as before', w.input_value('#myname') == 'Ana'); w.context.close()

def t_report(browser):
    """Report a problem (games-ios docs/LAYOUT.md 7): from home, from the menu and on a table device, kept while offline, and in the app."""
    RELAY.reports.clear(); errs = []
    pg = phone(browser, 'report', errs); pg.wait_for_function('() => window.__CU')
    sheet = lambda p=None: (p or pg).locator('#report-sheet')
    say = lambda p=None: (p or pg).evaluate('() => document.querySelector("#report-sheet").shadowRoot.querySelector(".say").textContent')
    def send(text, p=None):
        p = p or pg; p.locator('#report-sheet textarea').fill(text); p.locator('#report-sheet .go').click()
    def got(n, t=8): return wait(lambda: len(RELAY.reports) >= n, t)
    def from_menu(p=None):
        p = p or pg
        if p.locator('.scrim [data-act=close]').count(): p.locator('.scrim [data-act=close]').first.click()
        p.click('[data-act=menu]'); p.click('.scrim [data-act=report]')
    def closed(p=None): (p or pg).wait_for_function('() => !document.querySelector("#report-sheet")', timeout=5000)
    def says(rx): pg.wait_for_function('(rx) => new RegExp(rx).test(document.querySelector("#report-sheet").shadowRoot.querySelector(".say").textContent)', arg=rx, timeout=8000)
    queue = lambda: json.loads(pg.evaluate("() => localStorage.getItem('report.queue.v1')") or '[]')
    build = pg.evaluate('() => document.querySelector("meta[name=build]").content')
    pg.click('.home [data-act=report]'); check('report: the home screen opens the sheet', sheet().count() == 1 and pg.locator('#report-sheet h2').inner_text() == 'Report a problem')
    check('report: Send waits for words', pg.locator('#report-sheet .go').is_disabled())
    pg.locator('#report-sheet .no').click(); check('report: Cancel closes it', sheet().count() == 0)
    pg.click('.home [data-act=report]')
    pg.locator('#report-sheet input[type=file]').set_input_files(os.path.join(ROOT, 'icon-512.png'))
    pg.wait_for_function('() => { const i = document.querySelector("#report-sheet").shadowRoot.querySelector(".pic img"); return i && !i.hidden; }')
    send('The home screen looks odd'); ok = got(1); r = RELAY.reports[0] if ok else {}
    check('report: from home it reaches the relay', ok and r.get('game') == 'cupola' and r.get('where') == 'web' and r.get('text') == 'The home screen looks odd', {k: r.get(k) for k in ('game', 'where', 'text')})
    check('report: with the build, the screen and the picture', r.get('build') == build and r.get('device', {}).get('w') == 390 and (r.get('shot') or '').startswith('data:image/jpeg') and len(r['shot']) < 600000, (r.get('build'), build, len(r.get('shot') or '')))
    check('report: at home the state says so', (r.get('state') or {}).get('home') is True and (r.get('state') or {}).get('game') is None and 'prefs' in (r.get('state') or {}), r.get('state'))
    closed(); check('report: the sheet closes after "Sent"', True)
    # in a game, from the menu: the menu closes first, the game goes with it
    pg.fill('#myname', 'Ann'); pg.click('[data-act=local]'); pg.wait_for_function('() => window.__CU.G && !window.__CU.ui.home')
    if pg.locator('.scrim [data-act=close]').count(): pg.locator('.scrim [data-act=close]').first.click()
    check('report: a first move', move_once(pg) and moves(pg) == 1)
    from_menu(); check('report: the menu closes, the sheet opens', sheet().count() == 1 and not cu(pg, 'c.ui.sheet'))
    pg.keyboard.press('Escape'); check('report: Escape closes it', sheet().count() == 0)
    # the seat and alert secrets of the game's record never go (it keeps them itself)
    pg.evaluate("() => { const G = window.__CU.G; G.alertIds = {A: 'aaaa1111', B: 'bbbb2222'}; G.nonce = 'n0n'; G.sentA = 'mine3333mine3333'; }")
    from_menu(); send('A move went wrong'); ok = got(2); r = RELAY.reports[1] if ok else {}
    g = (r.get('state') or {}).get('game') or {}; dump = json.dumps(r.get('state'))
    check('report: from a game, its record goes with it', ok and g.get('gid') == cu(pg, 'c.G.gid') and len(g.get('moves', [])) == moves(pg) == 1 and (r.get('state') or {}).get('home') is False and g.get('names'), (g.get('gid'), len(g.get('moves', []))))
    check('report: no seat or alert secrets in the state, at any depth', ok and all(k not in dump for k in ('alertIds', 'nonce', 'aaaa1111', 'n0n', 'mine3333')), dump[:300])
    check('report: and the game keeps its own', cu(pg, '[c.G.alertIds.A, c.G.nonce]') == ['aaaa1111', 'n0n'])
    closed()
    # untick the game: only the words
    from_menu(); pg.locator('#report-sheet input.st').uncheck(); send('No game please'); ok = got(3)
    check('report: unticked, no game goes', ok and RELAY.reports[2].get('state') is None and RELAY.reports[2].get('text') == 'No game please')
    closed()
    check('report: no page errors', not errs, errs[:4])
    # an error on the page is in the next report
    pg.evaluate('() => setTimeout(() => { throw new Error("boom in a test"); })'); pg.wait_for_timeout(300); errs.clear()
    from_menu(); send('After an error'); ok = got(4)
    check('report: recent errors go with it', ok and any('boom in a test' in e for e in RELAY.reports[3].get('errors', [])), RELAY.reports[3].get('errors') if ok else None)
    closed()
    # keys never reach the game: a plate is picked (a dome space then takes Enter or Space), the sheet goes up over it
    wait(lambda: cu(pg, 'c.canAct()'), 5); pg.click('[data-act=disp][data-i="0"]')
    snap = '() => { const c = window.__CU; return [c.G.moves.length, JSON.stringify(c.ui.sel), c.ui.sheet]; }'
    before = pg.evaluate(snap)
    check('report: a plate is picked to try the keys on', '"plate"' in before[1] and pg.locator('[data-act=slot]').count() > 0, before)
    from_menu(); pg.locator('#report-sheet textarea').click()
    for k in ['t', 'a', 'k', 'e', 'Space', 'Enter', '1', 'Backspace', 'ArrowLeft', 'u']: pg.keyboard.press(k)
    typed = pg.locator('#report-sheet textarea').input_value()
    check('report: typing in the sheet stays in the sheet', typed == 'take u\n', repr(typed))
    check('report: and the game is as it was', pg.evaluate(snap) == before, (before, pg.evaluate(snap)))
    pg.evaluate('() => document.querySelector("[data-act=slot]").focus()')     # the cursor moved behind the sheet (as Tab can)
    for k in ['Enter', 'Space']: pg.keyboard.press(k)
    check('report: keys on a dome space behind the sheet never reach the game', sheet().count() == 1 and pg.evaluate(snap) == before and pg.locator('#report-sheet textarea').input_value() == typed, (before, pg.evaluate(snap)))
    pg.keyboard.press('Escape'); pg.wait_for_timeout(200)
    check('report: Escape closes it, the plate still picked', sheet().count() == 0 and pg.evaluate(snap) == before, pg.evaluate(snap))
    pg.evaluate('() => document.querySelector("[data-act=slot]").focus()'); pg.keyboard.press('Enter')
    check('report: and the game takes its keys again (Enter on a dome space)', pg.evaluate(snap) != before, pg.evaluate(snap))
    # an older relay (no /report yet) refuses it: kept, never "Sent"; one that says it isn't a report: refused, dropped
    RELAY.report_status = 404
    from_menu(); send('An old relay'); says('Kept on this device')
    check('report: a relay without /report: kept, not "Sent"', len(queue()) == 1 and 'Sent' not in say())
    closed(); RELAY.report_status = 400
    from_menu(); send('Not a report'); says('refused')
    check('report: refused as not a report: dropped, says so', pg.evaluate("() => localStorage.getItem('report.queue.v1')") is None and len(RELAY.reports) == 4)
    RELAY.report_status = 0; closed()
    # no internet: kept on the device, sent on the next load once it's back
    RELAY.go_down()
    from_menu(); send('Sent while offline'); says('Kept on this device')
    check('report: offline, it is kept', len(RELAY.reports) == 4 and len(queue()) == 1)
    RELAY.come_up(); pg.reload(); pg.wait_for_function('() => window.__CU'); ok = got(5, 12)
    check('report: back online, it goes by itself', ok and RELAY.reports[4].get('text') == 'Sent while offline' and pg.evaluate("() => localStorage.getItem('report.queue.v1')") is None)
    pg.context.close()
    # a table device: its menu has it too, and the report says it is the table
    errs = []; A = phone(browser, 'reportA', errs); T = phone(browser, 'reportT', errs)
    code = host_online(A, 'Ann')
    T.click('[data-act=astable]'); T.fill('#jcode', code); T.click('[data-act=joingo]')
    check('report: a table device joins', wait(lambda: cu(T, '!!(c.G && c.G.table && c.S)'), 15))
    from_menu(T); check('report: the table device’s menu opens the sheet', T.locator('#report-sheet').count() == 1 and not cu(T, 'c.ui.sheet'))
    send('From the table', T); ok = got(6); st = (RELAY.reports[5].get('state') or {}) if ok else {}
    check('report: from the table, with its game', ok and (st.get('game') or {}).get('table') is True and (st.get('game') or {}).get('gid') == code, st.get('game'))
    check('report: from the table, no seat or alert secrets', ok and all(k not in json.dumps(st) for k in ('nonce', 'alertIds', 'alertId', 'alertTopic')), json.dumps(st)[:300])
    check('report: no page errors on the table', not errs, errs[:4]); A.context.close(); T.context.close()
    # in the app: the app takes the picture and sends it (op snap, then op report)
    errs = []; P = app_page(browser, errs); P.goto(URL); P.wait_for_function('() => window.__CU'); P.click('.home [data-act=report]')
    P.wait_for_function('() => window.__sent.some(m => m[1].op === "snap")', timeout=3000)
    P.evaluate('() => window.__reportSnapped("data:image/jpeg;base64,/9j/4AAQ")')
    P.wait_for_selector('#report-sheet input.sh', timeout=3000)
    check('report: in the app there is no file box, a picture box instead', P.locator('#report-sheet input[type=file]').count() == 0)
    P.locator('#report-sheet textarea').fill('From the app'); P.locator('#report-sheet .go').click()
    P.wait_for_function('() => window.__sent.some(m => m[1].op === "report")', timeout=3000)
    m = [x[1] for x in sent(P, 'report')][0]
    check('report: the app is handed it, picture asked for', m['report']['game'] == 'cupola' and m['report']['text'] == 'From the app' and m['shot'] is True and m['report']['where'] == 'app', m)
    check('report: nothing went to the relay from the page', len(RELAY.reports) == 6)
    P.evaluate('() => window.__reportDone({sent: true})'); P.wait_for_function('() => /Sent/.test(document.querySelector("#report-sheet").shadowRoot.querySelector(".say").textContent)', timeout=3000)
    check('report: the app says sent: the sheet says so', True)
    check('report: no page errors in the app', not errs, errs[:4]); P.context.close()

TESTS = {'report': t_report, 'online': t_online, 'alerts': t_alerts, 'seat': t_seat, 'onephone': t_onephone, 'upgrade': t_upgrade, 'bot': t_bot, 'oldsave': t_oldsave, 'app': t_app, 'appsound': t_appsound, 'appname': t_appname, 'sound': None}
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
