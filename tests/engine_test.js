// Headless rules-engine tests for Cupola. Run with:  python3 tests/run_engine.py   (add --soak N for N times the games)
// run_engine.py copies the ENGINE section of src/cupola.src.html (the rules, kept byte-for-byte), puts FIXTURES
// (tests/fixtures/*.json) and SOAK_ARG in front and this file after it, and runs it with macOS jsc (print, no console).
const E = Engine;
const T0 = Date.now();
const SJ = JSON.stringify;
const SOAK = typeof SOAK_ARG === 'number' && SOAK_ARG > 0 ? SOAK_ARG : 1;
let fails = 0, checks = 0, dumped = 0;
const stats = { games: 0, actions: 0, maxActions: 0, wins: [0, 0], tieBreaks: 0, draws: 0, maxFinal: 0, zeroFinal: 0,
  stars: 0, chipsUsed: 0, plateDraws: 0, bagRefills: 0, illegal: 0, fuzz: 0, fuzzAccepted: 0, randomGames: 0, legalChecked: 0 };

function ok(c, m) { checks++; if (!c) { fails++; if (fails <= 40) print('FAIL: ' + (typeof m === 'function' ? m() : m)); } return !!c; }
function dump(label, actions) { if (dumped++ < 2) print('  repro (' + label + '): actions = ' + SJ(actions)); }
function group(name, fn) {
  const t = Date.now(), f0 = fails;
  try { fn(); } catch (e) { ok(false, name + ' threw: ' + e + (e && e.stack ? '\n' + e.stack : '')); }
  print((fails > f0 ? '  ✗ ' : '  ✓ ') + name + ' (' + (Date.now() - t) + ' ms)');
}

// The bot breaks ties with Math.random: seed it per game so any failure can be replayed exactly.
function mulberry32(a) { return function () { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
function seedBot(n) { Math.random = mulberry32(n); }

// ---------- pinned copy of the old build's two-phone move codes (index.html at commit f409ad2) ----------
// Saved games (the ll record, cupola.slgame) and phones still on the old build use exactly these codes and this
// seed rule, so they are pinned here instead of being read from the UI section (which is being rebuilt).
const P = {
  seedOf: gid => parseInt(gid, 36) * 7919 + 12345,
  TABS: { s: 'starter', 3: 'random3', 4: 'random4', S: 'starter', T: 'random3', U: 'random4' },
  base: (gid, tab) => E.newGame({ seed: P.seedOf(gid), tablets: P.TABS[tab] || 'starter', manual: /[STU]/.test(tab) }),
  encode(a, ns) {
    switch (a.t) {
      case 'plate': return 'p' + a.i + a.slot + a.rot;
      case 'draw': return 'd';
      case 'keep': return 'k' + a.i + a.slot + a.rot;
      case 'moon': return 'm' + a.c + (a.line + 1);
      case 'chip': return 'c' + a.f;
      case 'sun': return 's' + (a.f === 'L' ? 4 : a.f) + a.c + (a.line + 1) + (a.f === 'L' ? '' : ns.small[a.f].moon.slice().reverse().join(''));
      case 'tile': return 't' + a.r + a.c;
      case 'usechips': return 'u' + a.r + a.idx.reduce((m, k) => m | (1 << k), 0).toString(36).padStart(2, '0');
      case 'tdone': return 'f';
    }
    throw new Error('Unknown move');
  },
  decode(code) {
    const d = code.slice(1).split('').map(Number), k = code[0];
    if (k === 'p') return { t: 'plate', i: d[0], slot: d[1], rot: d[2] };
    if (k === 'd') return { t: 'draw' };
    if (k === 'k') return { t: 'keep', i: d[0], slot: d[1], rot: d[2] };
    if (k === 'm') return { t: 'moon', c: d[0], line: d[1] - 1 };
    if (k === 'c') return { t: 'chip', f: d[0] };
    if (k === 's') return { t: 'sun', f: d[0] === 4 ? 'L' : d[0], c: d[1], line: d[2] - 1, order: d.slice(3) };
    if (k === 't') return { t: 'tile', r: d[0], c: d[1] };
    if (k === 'u') { const m = parseInt(code.slice(2, 4), 36), idx = []; for (let b = 0; b < 12; b++) if (m & (1 << b)) idx.push(b); return { t: 'usechips', r: d[0], idx }; }
    if (k === 'f') return { t: 'tdone' };
    throw new Error('Unknown move code');
  },
  RE_MOVE: /^[a-z0-9]{1,8}$/   // the move part of an M message
};

// ---------- invariants: what must hold in every state the engine produces ----------
const NTILES = 13, NCHIPS = 20, NPLATES = 18, NSTARS = 9;
const isInt = x => typeof x === 'number' && Number.isInteger(x);
const isCol = x => isInt(x) && x >= 0 && x < 5;
const facList = s => [['L', s.large]].concat(s.small.map((f, k) => [k, f]));

function problems(s) {
  const out = [], bad = m => out.push(m);
  if (!['setup', 'play', 'tile', 'over'].includes(s.phase)) bad('phase ' + s.phase);
  if (!(isInt(s.round) && s.round >= 1 && s.round <= 5)) bad('round ' + s.round);
  if (s.cur !== 0 && s.cur !== 1) bad('cur ' + s.cur);
  if (s.start !== 0 && s.start !== 1) bad('start ' + s.start);
  if (!(s.startTile === 'L' || s.startTile === 0 || s.startTile === 1)) bad('startTile ' + s.startTile);
  if (!isInt(s.seq) || s.seq < 0) bad('seq ' + s.seq);
  // tiles: 13 of each colour, somewhere
  const col = [0, 0, 0, 0, 0];
  const add = (arr, where) => { if (!Array.isArray(arr)) return bad(where + ' not an array'); arr.forEach(t => { if (isCol(t)) col[t]++; else bad('non-tile ' + SJ(t) + ' in ' + where); }); };
  add(s.bag, 'bag'); add(s.tower, 'tower');
  facList(s).forEach(([f, fac]) => {
    add(fac.sun, 'factory ' + f + ' sun'); add(fac.moon, 'factory ' + f + ' moon');
    if (fac.sun.length && fac.moon.length) bad('factory ' + f + ' has both a sun and a moon');
    if (fac.sun.length > (f === 'L' ? 5 : 4)) bad('factory ' + f + ' sun too big');
    if (fac.moon.length > (f === 'L' ? 4 : 3)) bad('factory ' + f + ' moon too big');
  });
  if (s.small.length !== 4) bad('small factories ' + s.small.length);
  let stars = 0, chips = s.chipBag.length;
  s.chipBag.forEach(c => { if (!isCol(c)) bad('chipBag ' + c); });
  s.small.forEach((f, k) => { if (f.chip !== null) { chips++; if (!isCol(f.chip)) bad('chip on factory ' + k + ': ' + f.chip); } });
  const plates = s.display.concat(s.pile, s.pending ? s.pending.drawn : []);
  if (s.display.length > 3) bad('display ' + s.display.length);
  s.players.forEach((p, i) => {
    const P_ = 'P' + (i + 1) + ' ';
    if (!(isInt(p.score) && p.score >= 0)) bad(P_ + 'score ' + p.score);
    if (!(isInt(p.tokens) && p.tokens >= 0 && p.tokens <= 2)) bad(P_ + 'tokens ' + p.tokens);
    if (!(isInt(p.chipsRound) && p.chipsRound >= 0 && p.chipsRound <= 2)) bad(P_ + 'chipsRound ' + p.chipsRound);
    if (!(isInt(p.used) && p.used >= 0)) bad(P_ + 'used ' + p.used);
    if (p.lines.length !== 6) bad(P_ + 'lines ' + p.lines.length);
    p.lines.forEach((ln, r) => {
      if (!(isInt(ln.n) && ln.n >= 0 && ln.n <= r + 1)) bad(P_ + 'line ' + r + ' n=' + ln.n);
      if ((ln.n === 0) !== (ln.c === -1)) bad(P_ + 'line ' + r + ' c=' + ln.c + ' n=' + ln.n);
      if (ln.n > 0) { if (isCol(ln.c)) col[ln.c] += ln.n; else bad(P_ + 'line ' + r + ' colour ' + ln.c); }
      if (ln.x !== undefined) {
        if (s.phase !== 'tile') bad(P_ + 'line ' + r + ' still has chip cover outside dome tiling');
        if (!(isInt(ln.x) && ln.x >= 1 && ln.n + ln.x === r + 1)) bad(P_ + 'line ' + r + ' x=' + ln.x + ' n=' + ln.n);
      }
    });
    add(p.broken, P_ + 'broken');
    if (p.broken.length > 4) bad(P_ + 'broken ' + p.broken.length);
    p.chips.forEach(c => { if (!isCol(c)) bad(P_ + 'chip ' + c); });
    if (p.chips.length + p.used > 10) bad(P_ + 'has had more than 10 chips');   // 2 a round for 5 rounds
    chips += p.chips.length + p.used;
    if (p.plates.length !== 9) bad(P_ + 'plates ' + p.plates.length);
    p.plates.forEach((pl, k) => { if (pl === null) return; if (!(isInt(pl.id) && isInt(pl.rot) && pl.rot >= 0 && pl.rot < 4)) bad(P_ + 'plate ' + SJ(pl) + ' in slot ' + k); plates.push(pl.id); });
    for (let r = 0; r < 6; r++) for (let c = 0; c < 6; c++) {
      const v = p.fill[r][c]; if (v === null) continue;
      const d = E.cellDef(p, r, c);
      if (d === null) bad(P_ + 'tile at ' + r + ',' + c + ' with no plate');
      else if (v === E.S) { stars++; if (d !== E.S) bad(P_ + 'star on a non-star space ' + r + ',' + c); }
      else if (isCol(v)) { col[v]++; if (d !== v && d !== E.J) bad(P_ + 'colour ' + v + ' on space ' + d + ' at ' + r + ',' + c); }
      else bad(P_ + 'fill ' + SJ(v) + ' at ' + r + ',' + c);
    }
  });
  col.forEach((n, c) => { if (n !== NTILES) bad('colour ' + c + ': ' + n + ' tiles instead of ' + NTILES); });
  if (!(isInt(s.specials) && s.specials >= 0 && s.specials + stars === NSTARS)) bad('stars: specials ' + s.specials + ' + placed ' + stars);
  if (chips !== NCHIPS) bad('chips: ' + chips + ' instead of ' + NCHIPS);
  const ps = plates.slice().sort((a, b) => a - b);
  if (ps.length !== NPLATES || ps.some((id, k) => id !== k)) bad('plates: ' + SJ(ps));
  // phase-specific
  if (s.pending) {
    if (s.phase !== 'play' || s.pending.p !== s.cur || !s.pending.drawn.length) bad('pending ' + SJ(s.pending));
    if (s.players[s.cur].plates.every(x => x)) bad('pending plate but no free dome space');
  }
  if (s.phase === 'tile') {
    const T = s.tiling;
    if (!T || T.order[T.k] !== s.cur || T.order.join() !== [s.start, 1 - s.start].join()) bad('tiling ' + SJ(T && { order: T.order, k: T.k }) + ' cur ' + s.cur);
    else if (!E.tileHasWork(s.players[s.cur])) bad('tiler has no work');
  } else if (s.tiling) bad('tiling left over in phase ' + s.phase);
  if (s.phase === 'play' && !s.pending && !E.canAct(s, s.cur)) bad('player to move cannot act');
  if (s.phase === 'setup' && !(s.setupStep === 0 || s.setupStep === 1)) bad('setupStep ' + s.setupStep);
  if (s.phase === 'over' && (!s.final || s.round !== 5)) bad('over without final');
  if (s.phase !== 'over' && s.final) bad('final before the end');
  return out;
}

// checks between one state and the next (seq, rounds, round scoring, final scoring)
function transition(prev, ns, ctx, where) {
  ok(ns.seq === prev.seq + 1, () => where + ': seq ' + prev.seq + ' -> ' + ns.seq);
  if (prev.phase === 'play' && (ns.phase !== 'play' || ns.round !== prev.round)) ctx.playEnd = prev.players.map(p => p.score);
  if (prev.phase === 'setup' && ns.phase === 'play') ok(ns.cur === ns.start && ns.round === 1, () => where + ': setup should hand round 1 to the start player');
  const newSum = ns.summary && (!prev.summary || ns.summary.round !== prev.summary.round);
  if (newSum) checkSummary(prev, ns, ctx, where);
  else ok(ns.round === prev.round, () => where + ': round changed without a summary');
  if (ns.phase === 'over') checkFinal(ns, where);
  const pr = problems(ns);
  ok(!pr.length, () => where + ': ' + pr.join('; '));
  if (ns.log.some(x => x === 'The bag was refilled from the tower.') && !prev.log.some(x => x === 'The bag was refilled from the tower.')) stats.bagRefills++;
}

function checkSummary(prev, ns, ctx, where) {
  const S = ns.summary, w = where + ' (round ' + S.round + ' scoring)';
  ok(S.round === prev.round, () => w + ': summary for round ' + S.round + ' after round ' + prev.round);
  // the holder is whoever had the first-player tile, or the mover if the round's last move just took it (large moon shrank)
  const claimedNow = prev.startTile === 'L' && S.startHolder === prev.cur && ns.large.moon.length < prev.large.moon.length;
  ok(SJ(S.startHolder) === SJ(prev.startTile) || claimedNow, () => w + ': startHolder ' + SJ(S.startHolder) + ' but the tile was ' + SJ(prev.startTile));
  S.players.forEach((r, i) => {
    let gained = 0;
    r.ev.forEach(e => {
      if (e.t === 'place') {
        gained += e.pts;
        ok(isInt(e.pts) && e.pts >= 1, () => w + ': place worth ' + e.pts);
        ok(ns.players[i].fill[e.r][e.c] === e.col, () => w + ': placed tile not on the dome ' + SJ(e));
        if (e.sr >= 0) { stats.stars++; ok(e.star === e.sr + 1 && ns.players[i].fill[e.sr][e.sc] === E.S, () => w + ': star ' + SJ(e)); }
      } else if (e.t === 'chips') { stats.chipsUsed += e.used; ok(e.used >= 2, () => w + ': chips ' + SJ(e)); }
      else ok(e.t === 'break' && e.n >= 1, () => w + ': event ' + SJ(e));
    });
    ok(r.gained === gained, () => w + ': P' + (i + 1) + ' gained ' + r.gained + ' but events add to ' + gained);
    ok(r.brokenN >= 0 && r.brokenN <= 4 && r.pen === E.BROKEN[r.brokenN], () => w + ': penalty ' + r.pen + ' for ' + r.brokenN + ' broken');
    ok(r.startPen === (S.startHolder === i ? 2 : 0), () => w + ': startPen ' + r.startPen);
    ok(r.after === Math.max(0, r.before + r.gained - r.pen - r.startPen), () => w + ': P' + (i + 1) + ' ' + SJ({ before: r.before, gained: r.gained, pen: r.pen, startPen: r.startPen, after: r.after }));
    if (ctx.playEnd) ok(r.before === ctx.playEnd[i], () => w + ': before ' + r.before + ' but score at the end of play was ' + ctx.playEnd[i]);
    if (ns.phase !== 'over') ok(ns.players[i].score === r.after, () => w + ': score ' + ns.players[i].score + ' != after ' + r.after);
  });
  if (ns.phase === 'over') return;
  ok(ns.round === prev.round + 1 && ns.phase === 'play', () => w + ': next round ' + ns.round + ' ' + ns.phase);
  const start = typeof S.startHolder === 'number' ? S.startHolder : 1 - prev.start;
  ok(ns.start === start && ns.cur === start && ns.startTile === 'L', () => w + ': next start ' + ns.start + ' cur ' + ns.cur + ', expected ' + start);
  ok(ns.players.every(p => p.tokens === 2 && p.chipsRound === 0 && !p.broken.length && p.lines.every(l => l.x === undefined)), () => w + ': players not reset');
  ok(ns.display.length === 3 || !ns.pile.length, () => w + ': display not refilled: ' + ns.display.length + ' shown, ' + ns.pile.length + ' in the pile');
  if (prev.chipBag.length >= 4) ok(ns.chipBag.length === prev.chipBag.length - 4 && ns.small.every(f => f.chip !== null), () => w + ': factories should get 4 new chips');
  // tokens cannot be skipped (canAct keeps the round going), so each dome has 1 + 2 per round plates; all 18 out by round 5
  ok(ns.players.every(p => p.plates.filter(x => x).length === 2 * ns.round - 1) && !ns.pending, () => w + ': plates at the start of round ' + ns.round + ': ' + ns.players.map(p => p.plates.filter(x => x).length));
  if (ns.round === 5) ok(!ns.display.length && !ns.pile.length, () => w + ': plates left over at round 5');
  const avail = ns.bag.length + ns.tower.length + E.tilesLeft(ns);
  ok(E.tilesLeft(ns) === Math.min(21, avail), () => w + ': factories hold ' + E.tilesLeft(ns) + ' tiles with ' + avail + ' available');
}

function checkFinal(s, where) {
  const F = s.final, w = where + ' (final)';
  if (!ok(F && s.round === 5 && F.players.length === 2, () => w + ': no final')) return;
  F.players.forEach((fp, i) => {
    ok(fp.parts.map(x => x.id).join() === s.tablets.join(), () => w + ': tablets ' + SJ(fp.parts));
    fp.parts.forEach(x => ok(x.pts === E.tabletScore(s.players[i], x.id), () => w + ': tablet ' + x.id + ' ' + x.pts));
    const sum = fp.parts.reduce((a, x) => a + x.pts, 0);
    ok(isInt(fp.total) && fp.total >= 0 && fp.total === Math.max(0, fp.base + sum), () => w + ': P' + (i + 1) + ' ' + SJ(fp));
    ok(s.players[i].score === fp.total, () => w + ': score ' + s.players[i].score + ' != total ' + fp.total);
    ok(fp.base === s.summary.players[i].after, () => w + ': base ' + fp.base + ' != round 5 after ' + s.summary.players[i].after);
  });
  const a = F.players[0].total, b = F.players[1].total;
  const winner = a > b ? 0 : b > a ? 1 : (typeof s.startTile === 'number' ? s.startTile : -1);
  ok(F.tie === (a === b) && F.winner === winner, () => w + ': ' + a + '-' + b + ' winner ' + F.winner + ' tie ' + F.tie + ' startTile ' + s.startTile);
  ok(s.log[s.log.length - 1] === (F.winner < 0 ? 'The game ends in a draw.' : 'P' + (F.winner + 1) + ' wins.'), () => w + ': last log line ' + s.log[s.log.length - 1]);
}

function checkTablets(s, mode, where) {
  const all = Object.keys(E.TABLETS), t = s.tablets;
  if (mode === 'starter' || !mode) ok(t.join() === 'rows,cols,diag', () => where + ': starter tablets ' + t);
  else ok(t.length === (mode === 'random4' ? 4 : 3) && new Set(t).size === t.length && t.every(x => all.includes(x)), () => where + ': ' + mode + ' tablets ' + t);
}

// ---------- illegal moves: each must throw and leave the input alone ----------
function expectThrow(s, a, who, label, where) {
  const before = SJ(s); let threw = false;
  try { E.apply(s, a, who); } catch (e) { threw = true; }
  stats.illegal++;
  ok(threw, () => where + ': accepted illegal move (' + label + ') ' + SJ(a));
  ok(SJ(s) === before, () => where + ': illegal move (' + label + ') changed its input');
}
function illegalProbe(s, botA, where) {
  const i = s.cur, p = s.players[i], X = (a, label, who) => expectThrow(s, a, who, label, where);
  if (s.phase === 'over') { X(botA || { t: 'tdone' }, 'after the end'); return; }
  X(botA, 'other player', 1 - i);
  X({ t: 'zap' }, 'unknown action');
  const someSlot = p.plates.findIndex(x => x), freeSlot = p.plates.findIndex(x => !x);
  if (s.phase === 'tile') {
    X({ t: 'sun', f: 'L', c: 0, line: -1 }, 'sun while tiling'); X({ t: 'moon', c: 0, line: -1 }, 'moon while tiling');
    X({ t: 'chip', f: 0 }, 'chip while tiling'); X({ t: 'plate', i: 0, slot: freeSlot, rot: 0 }, 'plate while tiling'); X({ t: 'draw' }, 'draw while tiling');
    const q = E.tileQueue(p), cl = E.chipLines(p);
    if (q.length) {
      X({ t: 'tdone' }, 'finish with lines waiting');
      const cands = E.candidates(p, q[0], p.lines[q[0]].c);
      for (let c = 0; c < 6; c++) if (!cands.includes(c)) { X({ t: 'tile', r: q[0], c }, 'tile on a wrong space'); break; }
      if (q.length > 1) X({ t: 'tile', r: q[1], c: E.candidates(p, q[1], p.lines[q[1]].c)[0] }, 'tile out of order');
    } else X({ t: 'tile', r: 0, c: 0 }, 'tile with nothing to place');
    for (let r = 0; r < 6; r++) if (!cl.includes(r)) { X({ t: 'usechips', r, idx: p.chips.map((_, k) => k) }, 'chips on a line that cannot take them'); break; }
    if (cl.length) {
      const r = cl[0];
      X({ t: 'usechips', r, idx: [] }, 'no chips'); X({ t: 'usechips', r, idx: [0, 0, 0] }, 'repeated chip'); X({ t: 'usechips', r, idx: [p.chips.length, 0, 1] }, 'chip out of range');
      X({ t: 'usechips', r, idx: p.chips.map((_, k) => k).slice(0, 2 * (r + 1 - p.lines[r].n) - 1) }, 'too few chips');
    }
    return;
  }
  if (s.phase === 'setup') {
    X({ t: 'sun', f: 'L', c: s.large.sun[0], line: -1 }, 'sun in setup'); X({ t: 'moon', c: 0, line: -1 }, 'moon in setup');
    X({ t: 'chip', f: 0 }, 'chip in setup'); X({ t: 'draw' }, 'draw in setup'); X({ t: 'keep', i: 0, slot: freeSlot, rot: 0 }, 'keep in setup');
    X({ t: 'tdone' }, 'tdone in setup'); X({ t: 'plate', i: s.display.length, slot: freeSlot, rot: 0 }, 'no such plate');
    X({ t: 'plate', i: 0, slot: freeSlot, rot: 4 }, 'rotation 4'); X({ t: 'plate', i: 0, slot: 9, rot: 0 }, 'slot 9'); X({ t: 'plate', i: 0, slot: -1, rot: 0 }, 'slot -1');
    if (someSlot >= 0) X({ t: 'plate', i: 0, slot: someSlot, rot: 0 }, 'taken slot');
    return;
  }
  // play
  if (s.pending) {
    X({ t: 'sun', f: 'L', c: 0, line: -1 }, 'sun while choosing a drawn plate'); X({ t: 'moon', c: s.large.moon[0] || 0, line: -1 }, 'moon while choosing');
    X({ t: 'chip', f: 0 }, 'chip while choosing'); X({ t: 'plate', i: 0, slot: freeSlot, rot: 0 }, 'plate while choosing');
    X({ t: 'keep', i: s.pending.drawn.length, slot: freeSlot, rot: 0 }, 'keep a plate not drawn');
    if (someSlot >= 0) X({ t: 'keep', i: 0, slot: someSlot, rot: 0 }, 'keep onto a taken slot');
    X({ t: 'keep', i: 0, slot: freeSlot, rot: 4 }, 'keep rotation 4');
    return;
  }
  X({ t: 'tile', r: 0, c: 0 }, 'tile while drafting'); X({ t: 'usechips', r: 0, idx: [0, 1] }, 'usechips while drafting'); X({ t: 'tdone' }, 'tdone while drafting');
  X({ t: 'keep', i: 0, slot: freeSlot, rot: 0 }, 'keep with nothing drawn');
  facList(s).forEach(([f, fac]) => {
    for (let c = 0; c < 5; c++) if (!fac.sun.includes(c)) { X({ t: 'sun', f, c, line: -1 }, fac.sun.length ? 'colour not in this sun' : 'empty sun'); break; }
    if (fac.sun.length) {
      const c = fac.sun[0];
      X({ t: 'sun', f, c, line: 6 }, 'line 6');
      p.lines.forEach((ln, L) => { if (ln.n && ln.c !== c) X({ t: 'sun', f, c, line: L }, 'line holds another colour'); else if (ln.n === L + 1) X({ t: 'sun', f, c, line: L }, 'full line'); });
    }
  });
  X({ t: 'sun', f: 4, c: 0, line: -1 }, 'factory 4');
  const mc = E.moonColors(s);
  for (let c = 0; c < 5; c++) if (!mc.includes(c)) { X({ t: 'moon', c, line: -1 }, 'colour not on a moon'); break; }
  s.small.forEach((f, k) => {
    if (f.chip === null) X({ t: 'chip', f: k }, 'no chip there');
    else if (!E.chipOpen(f)) X({ t: 'chip', f: k }, 'chip under tiles');
    else if (p.chipsRound >= 2) X({ t: 'chip', f: k }, 'third chip in a round');
  });
  X({ t: 'chip', f: 'L' }, 'chip from the large factory');
  if (s.round < 5 && p.tokens > 0) {
    X({ t: 'plate', i: s.display.length, slot: freeSlot, rot: 0 }, 'no such plate'); X({ t: 'plate', i: 0, slot: freeSlot, rot: 4 }, 'rotation 4');
    X({ t: 'plate', i: 0, slot: 9, rot: 0 }, 'slot 9'); if (someSlot >= 0) X({ t: 'plate', i: 0, slot: someSlot, rot: 0 }, 'taken slot');
    if (!s.pile.length) X({ t: 'draw' }, 'draw from an empty pile');
  } else {
    if (s.display.length && freeSlot >= 0) X({ t: 'plate', i: 0, slot: freeSlot, rot: 0 }, s.round === 5 ? 'plate in round 5' : 'plate without a token');
    X({ t: 'draw' }, s.round === 5 ? 'draw in round 5' : 'draw without a token');
  }
}

// garbled codes, the way decodeMove would read them (digits 0-9, NaN for other characters)
function fuzzProbe(s, rnd, where) {
  const K = 'pdkmcstuf', CH = '0123456789az';
  for (let n = 0; n < 4; n++) {
    let code = K[Math.floor(rnd() * K.length)]; const len = Math.floor(rnd() * 7);
    for (let k = 0; k < len; k++) code += CH[Math.floor(rnd() * (rnd() < 0.85 ? 10 : CH.length))];
    const a = P.decode(code), before = SJ(s); let ns = null;
    try { ns = E.apply(s, a); } catch (e) { /* refused: fine */ }
    stats.fuzz++;
    ok(SJ(s) === before, () => where + ': garbled ' + code + ' changed its input');
    if (ns) { stats.fuzzAccepted++; const pr = problems(ns); ok(!pr.length && ns.seq === s.seq + 1, () => where + ': garbled ' + code + ' ' + SJ(a) + ' was accepted and broke: ' + pr.join('; ')); }
  }
}

// ---------- playing whole games ----------
function playBot(s0, cfg) {
  seedBot(cfg.botSeed);
  const frnd = mulberry32(cfg.botSeed ^ 0x5bd1e995);
  let s = s0; const actions = [], codes = [], ctx = { playEnd: null };
  const tag = () => cfg.label + ' botSeed=' + cfg.botSeed + ' action #' + actions.length + ' (round ' + s.round + ', ' + s.phase + ')';
  const pr = problems(s); ok(!pr.length, () => cfg.label + ' start: ' + pr.join('; '));
  const MAX = 500;
  while (s.phase !== 'over' && actions.length < MAX) {
    const before = SJ(s);
    let a;
    try { a = E.botAction(s); } catch (e) { ok(false, tag() + ': botAction threw ' + e); dump(cfg.label, actions); break; }
    ok(SJ(s) === before, () => tag() + ': botAction changed the state');
    if (cfg.illegal) illegalProbe(s, a, tag());
    if (cfg.fuzz) fuzzProbe(s, frnd, tag());
    let ns;
    try { ns = E.apply(s, a); } catch (e) { ok(false, tag() + ': bot move ' + SJ(a) + ' was refused: ' + e.message); dump(cfg.label, actions); break; }
    ok(SJ(s) === before, () => tag() + ': apply changed its input');
    actions.push(JSON.parse(SJ(a)));
    if (a.t === 'draw') stats.plateDraws++;
    let code = null;
    try { code = P.encode(a, ns); } catch (e) { ok(false, tag() + ': encode ' + SJ(a)); }
    ok(code && P.RE_MOVE.test(code), () => tag() + ': move code ' + code + ' for ' + SJ(a));
    codes.push(code);
    const f0 = fails; transition(s, ns, ctx, tag());
    if (fails > f0) dump(cfg.label + ' botSeed=' + cfg.botSeed, actions);
    s = ns;
  }
  ok(s.phase === 'over', () => cfg.label + ' botSeed=' + cfg.botSeed + ': not over after ' + actions.length + ' actions');
  if (s.phase === 'over') {
    stats.games++; stats.actions += actions.length; stats.maxActions = Math.max(stats.maxActions, actions.length);
    const F = s.final; if (F.winner >= 0) stats.wins[F.winner]++; if (F.tie) { if (F.winner >= 0) stats.tieBreaks++; else stats.draws++; }
    F.players.forEach(x => { stats.maxFinal = Math.max(stats.maxFinal, x.total); if (!x.total) stats.zeroFinal++; });
    expectThrow(s, actions[actions.length - 1], undefined, 'move after the end', cfg.label);
  }
  return { s, actions, codes };
}

function replayActions(s, actions) { for (const a of actions) s = E.apply(s, a); return s; }
function replayCodes(s, codes) { for (const c of codes) s = E.apply(s, P.decode(c)); return s; }

function checkReplays(opts, game, label) {
  const fin = SJ(game.s), mid = Math.floor(game.actions.length / 2);
  const tryReplay = (what, fn) => { let st = null; try { st = fn(); } catch (e) { ok(false, label + ': ' + what + ' threw ' + e.message); return; } ok(SJ(st) === fin, () => label + ': ' + what + ' gave a different state'); };
  seedBot(987654321);   // the bot's randomness must not matter to apply or newGame
  tryReplay('replaying the same actions on a fresh newGame', () => replayActions(E.newGame(opts), game.actions));
  tryReplay('replaying the two-phone move codes', () => replayCodes(E.newGame(opts), game.codes));
  // a saved game (JSON) resumed half way must end the same
  tryReplay('resuming a saved game at action ' + mid, () => replayActions(JSON.parse(SJ(replayActions(E.newGame(opts), game.actions.slice(0, mid)))), game.actions.slice(mid)));
}

// a player who picks any legal move at random (reaches what the bot never does: odd orders, floors, jokers, many draws)
function perms(a) { if (a.length < 2) return [a.slice()]; const out = [], seen = new Set(); a.forEach((x, k) => perms(a.slice(0, k).concat(a.slice(k + 1))).forEach(r => { const q = [x].concat(r), key = q.join(); if (!seen.has(key)) { seen.add(key); out.push(q); } })); return out; }
function chipSubsets(chips, col, miss) {
  const out = [];
  for (let m = 1; m < (1 << chips.length); m++) { const idx = []; for (let k = 0; k < chips.length; k++) if (m & (1 << k)) idx.push(k); if (idx.length >= 2 * miss && idx.length <= 3 * miss && E.chipSetOk(chips, idx, col, miss)) out.push(idx); }
  return out;
}
function legalActions(s) {
  const out = []; if (s.phase === 'over') return out;
  const p = s.players[s.cur], free = [];
  for (let k = 0; k < 9; k++) if (!p.plates[k]) free.push(k);
  const plates = (t, n) => { for (let k = 0; k < n; k++) for (const slot of free) for (let rot = 0; rot < 4; rot++) out.push({ t, i: k, slot, rot }); };
  if (s.phase === 'setup') { plates('plate', s.display.length); return out; }
  if (s.phase === 'tile') {
    const q = E.tileQueue(p);
    if (q.length) E.candidates(p, q[0], p.lines[q[0]].c).forEach(c => out.push({ t: 'tile', r: q[0], c }));
    else out.push({ t: 'tdone' });
    E.chipLines(p).forEach(r => chipSubsets(p.chips, p.lines[r].c, r + 1 - p.lines[r].n).forEach(idx => out.push({ t: 'usechips', r, idx })));
    return out;
  }
  const canPlate = s.round < 5 && p.tokens > 0;
  if (s.pending) { plates('keep', s.pending.drawn.length); if (canPlate && s.pile.length) out.push({ t: 'draw' }); return out; }
  const lines = c => [-1, 0, 1, 2, 3, 4, 5].filter(L => L === -1 || E.lineOk(p, L, c));
  facList(s).forEach(([f, fac]) => [...new Set(fac.sun)].forEach(c => lines(c).forEach(line => {
    if (f === 'L') out.push({ t: 'sun', f, c, line });
    else perms(fac.sun.filter(t => t !== c)).forEach(order => out.push({ t: 'sun', f, c, line, order }));
  })));
  E.moonColors(s).forEach(c => lines(c).forEach(line => out.push({ t: 'moon', c, line })));
  if (p.chipsRound < 2) s.small.forEach((f, k) => { if (E.chipOpen(f)) out.push({ t: 'chip', f: k }); });
  if (canPlate) { plates('plate', s.display.length); if (s.pile.length) out.push({ t: 'draw' }); }
  return out;
}
function playRandom(opts, seed, label) {
  const rnd = mulberry32(seed);
  let s = E.newGame(opts); const actions = [], ctx = { playEnd: null };
  checkTablets(s, opts.tablets, label);
  while (s.phase !== 'over' && actions.length < 800) {
    const where = label + ' seed=' + seed + ' action #' + actions.length + ' (round ' + s.round + ', ' + s.phase + ')';
    const L = legalActions(s);
    if (!ok(L.length > 0, () => where + ': no legal move')) { dump(label, actions); break; }
    // every move offered must be accepted (sampled), and must leave a sound state
    for (let k = 0; k < 6; k++) {
      const a = L[Math.floor(rnd() * L.length)]; let ns = null;
      try { ns = E.apply(s, a); } catch (e) { ok(false, where + ': legal move refused ' + SJ(a) + ': ' + e.message); continue; }
      const pr = problems(ns); stats.legalChecked++;
      ok(!pr.length, () => where + ': after ' + SJ(a) + ': ' + pr.join('; '));
    }
    const types = [...new Set(L.map(a => a.t))], t = types[Math.floor(rnd() * types.length)], ofType = L.filter(a => a.t === t);
    const a = ofType[Math.floor(rnd() * ofType.length)], before = SJ(s);
    let ns;
    try { ns = E.apply(s, a); } catch (e) { ok(false, where + ': legal move refused ' + SJ(a) + ': ' + e.message); dump(label, actions); break; }
    ok(SJ(s) === before, () => where + ': apply changed its input');
    actions.push(a);
    // the two-phone code for this move (including a chosen moon order) must rebuild the same state
    let viaCode = null, code = null;
    try { code = P.encode(a, ns); viaCode = E.apply(s, P.decode(code)); } catch (e) { /* reported below */ }
    ok(viaCode && P.RE_MOVE.test(code) && SJ(viaCode) === SJ(ns), () => where + ': move code ' + code + ' does not carry ' + SJ(a));
    const f0 = fails; transition(s, ns, ctx, where); if (fails > f0) dump(label + ' seed=' + seed, actions);
    s = ns;
  }
  ok(s.phase === 'over', () => label + ' seed=' + seed + ': random game not over after ' + actions.length + ' actions');
  if (s.phase === 'over') stats.randomGames++;
  ok(SJ(replayActions(E.newGame(opts), actions)) === SJ(s), () => label + ' seed=' + seed + ': random game replay differs');
}

// ---------- hand-built positions ----------
// A round-1 position in play with empty factories, no chips out and no plate tokens, so one move ends the round.
function blank(manual) {
  const s = E.newGame({ seed: 4242, manual });
  s.phase = 'play'; s.setupStep = 2; s.start = 0; s.cur = 0; s.log = [];
  s.bag.push(...s.large.sun); s.large = { sun: [], moon: [] };
  s.small.forEach(f => { s.bag.push(...f.sun, ...f.moon); if (f.chip !== null) s.chipBag.push(f.chip); });
  s.small = [0, 1, 2, 3].map(() => ({ sun: [], moon: [], chip: null }));
  s.players.forEach(p => { p.tokens = 0; });
  return s;
}
function fromBag(s, col, n) { const out = []; for (let k = 0; k < n; k++) { const j = s.bag.indexOf(col); if (j < 0) throw new Error('no ' + col + ' in the bag'); s.bag.splice(j, 1); out.push(col); } return out; }
function chipFromBag(s, col) { const j = s.chipBag.indexOf(col); if (j < 0) throw new Error('no chip ' + col); s.chipBag.splice(j, 1); return col; }
function givePlate(s, i, slot, id, rot) { for (const arr of [s.display, s.pile]) { const j = arr.indexOf(id); if (j >= 0) arr.splice(j, 1); } s.players[i].plates[slot] = { id, rot }; }
function sound(s, where) { const pr = problems(s); ok(!pr.length, () => where + ': ' + pr.join('; ')); }
function step(s, a, where, who) {
  const before = SJ(s); let ns = null;
  try { ns = E.apply(s, a, who); } catch (e) { ok(false, where + ': refused ' + SJ(a) + ': ' + e.message); return s; }
  ok(SJ(s) === before, where + ': apply changed its input');
  ok(ns.seq === s.seq + 1, where + ': seq');
  sound(ns, where); return ns;
}

// =====================================================================================================
print('Cupola engine tests' + (SOAK > 1 ? ' (soak x' + SOAK + ')' : ''));

group('newGame: setup, seeds, tablets', () => {
  for (let seed = 1; seed <= 300 * SOAK; seed++) {
    const mode = ['starter', 'random3', 'random4'][seed % 3], manual = seed % 2 === 0;
    seedBot(seed); const s = E.newGame({ seed, tablets: mode, manual });
    seedBot(seed + 77); const t = E.newGame({ seed, tablets: mode, manual });
    ok(SJ(s) === SJ(t), 'newGame(seed ' + seed + ') is not repeatable (or uses Math.random)');
    const w = 'newGame seed ' + seed;
    sound(s, w); checkTablets(s, mode, w);
    ok(s.phase === 'setup' && s.round === 1 && s.seq === 0 && s.setupStep === 0 && s.cur === 1 - s.start && s.manual === manual && s.startTile === 'L', w + ': header');
    ok(s.bag.length === 44 && s.tower.length === 0 && s.large.sun.length === 5 && !s.large.moon.length && s.small.every(f => f.sun.length === 4 && !f.moon.length && f.chip !== null), w + ': factories');
    ok(s.chipBag.length === 16 && s.display.length === 3 && s.pile.length === 15 && s.specials === 9, w + ': bags');
    ok(!s.large.sun.every(x => x === s.large.sun[0]), w + ': large sun is all one colour');
    ok(s.players.every(p => p.score === 0 && p.tokens === 2 && !p.chips.length && p.plates.every(x => x === null)), w + ': players');
  }
  ok(E.newGame({ seed: 5 }).manual === true && E.newGame({ seed: 5, manual: false }).manual === false, 'manual tiling is the default');
  ok(E.newGame({ seed: 5 }).tablets.join() === 'rows,cols,diag', 'starter tablets are the default');
  ok(SJ(E.newGame({ seed: 1 })) !== SJ(E.newGame({ seed: 2 })), 'different seeds give different games');
  ['qvwr0', 'ktkh6', 'zzzzz', '00000', 'a1b2c'].forEach(gid => {
    const s = P.base(gid, 'S'), t = P.base(gid, 'S');
    ok(SJ(s) === SJ(t) && s.manual && s.rng >= 1 && s.rng < 2147483647, 'two-phone base game for ' + gid);
    ok(P.base(gid, 's').manual === false && P.base(gid, 'U').tablets.length === 4 && P.base(gid, '3').tablets.length === 3, 'tab letters for ' + gid);
  });
});

group('rules: dome scoring, stars, rotation', () => {
  // isolated tile = 1
  let s = blank(false); givePlate(s, 0, 0, 0, 0);   // plate 0 at slot 0: (0,0)=0 (0,1)=1 (1,1)=2 (1,0)=3
  ok(E.cellDef(s.players[0], 0, 0) === 0 && E.cellDef(s.players[0], 0, 1) === 1 && E.cellDef(s.players[0], 1, 1) === 2 && E.cellDef(s.players[0], 1, 0) === 3 && E.cellDef(s.players[0], 0, 2) === null, 'plate cells TL,TR,BR,BL');
  s.small[0].sun = fromBag(s, 0, 1); sound(s, 'blank');
  let ns = step(s, { t: 'sun', f: 0, c: 0, line: 0 }, 'isolated tile');
  ok(ns.round === 2 && ns.phase === 'play' && ns.players[0].fill[0][0] === 0 && ns.players[0].score === 1, 'isolated tile scores 1: ' + SJ(ns.summary.players[0]));
  ok(ns.start === 1 && ns.cur === 1, 'nobody took the first-player tile, so the other player starts round 2');
  // a tile touching one tile across and one down = 2 + 2
  s = blank(false); givePlate(s, 0, 0, 0, 0);
  s.players[0].fill[0][1] = fromBag(s, 1, 1)[0]; s.players[0].fill[1][0] = fromBag(s, 3, 1)[0];
  s.small[0].sun = fromBag(s, 0, 1);
  ns = step(s, { t: 'sun', f: 0, c: 0, line: 0 }, 'adjacent tile');
  ok(ns.players[0].score === 4, 'row of 2 plus column of 2 scores 4, got ' + ns.players[0].score);
  // star plate: filling the 3 coloured spaces sets the star (worth its row number)
  s = blank(false); givePlate(s, 0, 0, 12, 0);   // plate 12 = [0,2,S,3]: star at (1,1)
  s.players[0].fill[0][1] = fromBag(s, 2, 1)[0]; s.players[0].fill[1][0] = fromBag(s, 3, 1)[0];
  s.small[0].sun = fromBag(s, 0, 1);
  ns = step(s, { t: 'sun', f: 0, c: 0, line: 0 }, 'star');
  ok(ns.players[0].fill[1][1] === E.S && ns.specials === 8 && ns.players[0].score === 6, 'star: 4 for the tile + 2 for a row-2 star, got ' + ns.players[0].score + ' specials ' + ns.specials);
  // no stars left in the supply: the star space stays empty (specials forced to 0, so no invariant check here)
  s.specials = 0; ns = E.apply(s, { t: 'sun', f: 0, c: 0, line: 0 });
  ok(ns.players[0].fill[1][1] === null && ns.specials === 0 && ns.players[0].score === 4, 'no star when the supply is empty');
  // rotation turns the plate clockwise: rot 1 puts cell 3 at the top left
  const q = E.newGame({ seed: 3 }).players[0]; q.plates[0] = { id: 12, rot: 1 };
  ok(E.cellDef(q, 0, 0) === 3 && E.cellDef(q, 0, 1) === 0 && E.cellDef(q, 1, 1) === 2 && E.cellDef(q, 1, 0) === E.S, 'rotation 1');
  q.plates[0].rot = 2; ok(E.cellDef(q, 0, 0) === E.S && E.cellDef(q, 1, 1) === 0, 'rotation 2');
});

group('rules: floor, first-player tile, lines that wait or break', () => {
  // five tiles to the floor: four broken (−10), the fifth to the tower; first take from the large moon costs 2 and starts next round
  let s = blank(false); s.players[0].score = 20;
  s.large.moon = fromBag(s, 2, 4); s.small[0].moon = fromBag(s, 2, 1); sound(s, 'floor setup');
  let ns = step(s, { t: 'moon', c: 2, line: -1 }, 'floor');
  const r0 = ns.summary.players[0];
  ok(r0.brokenN === 4 && r0.pen === 10 && r0.startPen === 2 && r0.before === 20 && r0.after === 8 && ns.players[0].score === 8, 'floor + first-player tile: ' + SJ(r0));
  ok(ns.summary.startHolder === 0 && ns.start === 0 && ns.cur === 0 && ns.startTile === 'L', 'first-player tile holder starts the next round');
  ok(ns.tower.length === 5 && ns.tower.every(t => t === 2), 'broken tiles go to the tower: ' + SJ(ns.tower));
  // too many for a line: the extra tiles break; a full line with no dome space waits for a plate
  s = blank(false); s.small[0].sun = fromBag(s, 3, 4);
  ns = step(s, { t: 'sun', f: 0, c: 3, line: 1 }, 'overflow');
  ok(SJ(ns.players[0].lines[1]) === '{"c":3,"n":2}' && ns.summary.players[0].pen === 3 && ns.players[0].score === 0, 'overflow: line keeps 2, 2 break (−3, floored at 0)');
  // a line whose dome row is full of plates but has no space for its colour is broken at round end
  s = blank(false); s.players[0].score = 5;
  givePlate(s, 0, 0, 0, 0); givePlate(s, 0, 1, 3, 0); givePlate(s, 0, 2, 5, 0);   // dome row 1: 0,1,2,3,0,2 (no colour 4)
  s.small[0].sun = fromBag(s, 4, 1);
  ns = step(s, { t: 'sun', f: 0, c: 4, line: 0 }, 'dead line');
  ok(ns.summary.players[0].ev.some(e => e.t === 'break' && e.r === 0) && ns.players[0].score === 4 && ns.players[0].lines[0].n === 0, 'dead line breaks (−1): ' + SJ(ns.summary.players[0]));
  // same position, manual tiling: broken at the start of dome tiling, nothing left to do
  s.manual = true; ns = step(s, { t: 'sun', f: 0, c: 4, line: 0 }, 'dead line (manual)');
  ok(ns.phase === 'play' && ns.round === 2 && ns.players[0].score === 4, 'manual: dead line breaks and the round moves on');
});

group('rules: drawing hidden plates', () => {
  let s = blank(false); s.players[0].score = 1; s.players[0].tokens = 1;
  const top = s.pile[0], second = s.pile[1], pileN = s.pile.length;
  let ns = step(s, { t: 'draw' }, 'draw 1');
  ok(ns.players[0].score === 0 && SJ(ns.pending) === SJ({ p: 0, drawn: [top] }) && ns.cur === 0 && ns.pile.length === pileN - 1, 'drawing costs 1 point and keeps the turn');
  ['sun', 'moon', 'chip', 'plate', 'tdone'].forEach(t => expectThrow(ns, { t, f: 0, c: 0, line: -1, i: 0, slot: 0, rot: 0 }, undefined, t + ' while a drawn plate waits', 'draw'));
  ns = step(ns, { t: 'draw' }, 'draw 2');
  ok(ns.players[0].score === 0 && ns.pending.drawn.join() === [top, second].join(), 'second draw at 0 points is free (score floors at 0)');
  expectThrow(ns, { t: 'keep', i: 2, slot: 4, rot: 0 }, undefined, 'keep a plate not drawn', 'keep');
  ns = step(ns, { t: 'keep', i: 1, slot: 4, rot: 2 }, 'keep');
  ok(SJ(ns.players[0].plates[4]) === SJ({ id: second, rot: 2 }) && ns.pile[ns.pile.length - 1] === top && !ns.pending, 'keep one; the rest go under the pile');
  ok(ns.round === 2, 'using the last token ended the round');
  s = blank(false); s.players[0].tokens = 1; s.pile = [];
  expectThrow(s, { t: 'draw' }, undefined, 'draw from an empty pile', 'draw');
  s = blank(false); s.round = 5; s.players[0].tokens = 2;
  expectThrow(s, { t: 'draw' }, undefined, 'draw in round 5', 'draw'); expectThrow(s, { t: 'plate', i: 0, slot: 0, rot: 0 }, undefined, 'plate in round 5', 'plate');
});

group('rules: bonus chips', () => {
  let s = blank(false);
  s.small[0].chip = chipFromBag(s, 3); s.small[1].chip = chipFromBag(s, 4); s.small[1].sun = fromBag(s, 1, 1);
  s.small[2].chip = chipFromBag(s, 2); s.small[3].chip = chipFromBag(s, 0); sound(s, 'chips setup');
  expectThrow(s, { t: 'chip', f: 1 }, undefined, 'chip under a tile', 'chips');
  let ns = step(s, { t: 'chip', f: 0 }, 'chip 1');
  ok(ns.players[0].chips.join() === '3' && ns.players[0].chipsRound === 1 && ns.cur === 1, 'take a chip');
  ns = step(ns, { t: 'sun', f: 1, c: 1, line: -1 }, 'uncover');
  ns = step(ns, { t: 'chip', f: 1 }, 'chip 2');
  ok(ns.players[0].chips.join() === '3,4' && ns.players[0].chipsRound === 2, 'second chip');
  ns = step(ns, { t: 'chip', f: 2 }, 'P2 chip');
  ok(ns.cur === 1, 'P1 has taken 2 chips and has nothing else, so P2 moves again');
  const t = E.clone(ns); t.cur = 0; expectThrow(t, { t: 'chip', f: 3 }, undefined, 'third chip in a round', 'chips');
  ns = step(ns, { t: 'chip', f: 3 }, 'P2 chip 2');
  ok(ns.round === 2 && ns.players[0].chips.join() === '3,4' && ns.players[1].chips.join() === '2,0' && ns.players[0].chipsRound === 0, 'chips are kept into the next round');
  // chipSetOk: each missing space takes 2 chips of the line's colour or any 3 chips
  const C = [1, 1, 3, 4, 0];
  ok(E.chipSetOk(C, [0, 1], 1, 1) && E.chipSetOk(C, [2, 3, 4], 1, 1) && E.chipSetOk(C, [0, 2, 3], 1, 1), 'one space: a pair or any three');
  ok(!E.chipSetOk(C, [0, 2], 1, 1) && !E.chipSetOk(C, [0, 1, 2, 3], 1, 1) && !E.chipSetOk(C, [0], 1, 1), 'one space: wrong pair, four, one');
  ok(E.chipSetOk(C, [0, 1, 2, 3, 4], 1, 2) && !E.chipSetOk(C, [0, 2, 3, 4], 1, 2) && !E.chipSetOk(C, [0, 1], 1, 2), 'two spaces: pair + three; not four with one match; not a pair');
  ok(!E.chipSetOk(C, [0, 0, 1], 1, 1) && !E.chipSetOk(C, [0, 5], 1, 1) && !E.chipSetOk(C, [], 1, 1) && !E.chipSetOk(C, 'ab', 1, 1) && !E.chipSetOk(C, [-1, 0, 1], 1, 1), 'repeats, out of range, empty, not an array');
});

group('rules: manual dome tiling', () => {
  const build = () => {
    const s = blank(true), p = s.players[0];
    givePlate(s, 0, 0, 0, 0);    // (0,0)=0 (0,1)=1 (1,1)=2 (1,0)=3
    givePlate(s, 0, 1, 6, 0);    // plate 6 = [3,0,J,2]: (0,2)=3 (0,3)=0 (1,3)=J (1,2)=2
    givePlate(s, 0, 3, 4, 0);    // plate 4 = [1,2,3,4]: (2,0)=1 (2,1)=2 (3,1)=3 (3,0)=4
    p.lines[0] = { c: 0, n: fromBag(s, 0, 1).length }; p.lines[1] = { c: 2, n: fromBag(s, 2, 2).length }; p.lines[2] = { c: 1, n: fromBag(s, 1, 1).length };
    p.chips = [1, 1, 3, 4, 0].map(c => chipFromBag(s, c));
    s.small[0].sun = fromBag(s, 4, 1);
    sound(s, 'tiling setup');
    return step(s, { t: 'sun', f: 0, c: 4, line: -1 }, 'start tiling');
  };
  let s = build(), p = s.players[0];
  ok(s.phase === 'tile' && s.cur === 0 && E.tileQueue(p).join() === '0,1' && E.chipLines(p).join() === '2', 'tiling: rows 1-2 ready, row 3 can use chips');
  expectThrow(s, { t: 'tile', r: 1, c: 1 }, undefined, 'row 2 before row 1', 'tiling');
  expectThrow(s, { t: 'tile', r: 0, c: 1 }, undefined, 'wrong colour space', 'tiling');
  expectThrow(s, { t: 'tdone' }, undefined, 'finish with rows waiting', 'tiling');
  expectThrow(s, { t: 'tile', r: 0, c: 3 }, 1, 'other player', 'tiling');
  expectThrow(s, { t: 'sun', f: 'L', c: 0, line: -1 }, undefined, 'draft while tiling', 'tiling');
  expectThrow(s, { t: 'usechips', r: 2, idx: [0, 1] }, undefined, 'too few chips', 'tiling');
  expectThrow(s, { t: 'usechips', r: 1, idx: [0, 1, 2] }, undefined, 'chips on a full line', 'tiling');
  let ns = step(s, { t: 'usechips', r: 2, idx: [4, 3, 2, 1, 0] }, 'use chips');
  ok(ns.phase === 'tile' && !ns.players[0].chips.length && ns.players[0].used === 5 && ns.players[0].lines[2].x === 2 && E.tileQueue(ns.players[0]).join() === '0,1,2', 'chips fill row 3');
  ns = step(ns, { t: 'tile', r: 0, c: 3 }, 'tile row 1');
  ns = step(ns, { t: 'tile', r: 1, c: 3 }, 'tile row 2 (joker)');
  const towerBefore = ns.tower.length;
  ns = step(ns, { t: 'tile', r: 2, c: 0 }, 'tile row 3');
  const r0 = ns.summary && ns.summary.players[0];
  ok(ns.phase === 'play' && ns.round === 2 && r0 && r0.gained === 4 && r0.pen === 1 && ns.players[0].score === 3, 'tiling scores 1 + 2 (under row 1) + 1, −1 floor: ' + SJ(r0));
  ok(ns.players[0].fill[1][3] === 2 && ns.players[0].fill[2][0] === 1, 'joker space takes the line colour');
  ok(ns.tower.length === towerBefore + 1 && ns.tower.slice().sort().join() === '2,4' && ns.players[0].lines.every(l => l.n === 0 && l.x === undefined), 'spare line tile and the broken tile go to the tower: ' + SJ(ns.tower));
  // finishing early keeps an unfinished line and its chips for later
  s = build();
  ns = step(s, { t: 'tile', r: 0, c: 0 }, 'tile');
  ns = step(ns, { t: 'tile', r: 1, c: 1 }, 'tile');
  ok(ns.phase === 'tile' && E.chipLines(ns.players[0]).join() === '2', 'chips still possible');
  ns = step(ns, { t: 'tdone' }, 'done');
  ok(ns.phase === 'play' && ns.round === 2 && SJ(ns.players[0].lines[2]) === '{"c":1,"n":1}' && ns.players[0].chips.length === 5, 'tdone keeps line 3 and the chips');
});

group('rules: sun order, moons', () => {
  let s = blank(false); s.small[0].sun = fromBag(s, 0, 1).concat(fromBag(s, 1, 1), fromBag(s, 2, 1), fromBag(s, 3, 1));   // sun 0,1,2,3
  let ns = step(s, { t: 'sun', f: 0, c: 0, line: 0, order: [3, 1, 2] }, 'ordered sun');
  ok(ns.small[0].moon.join() === '2,1,3' && E.moonColors(ns).join() === '3', 'order[0] ends on top of the moon');
  ns = step(s, { t: 'sun', f: 0, c: 0, line: 0, order: [3, 3, 1] }, 'bad order');
  ok(ns.small[0].moon.join() === '3,2,1', 'an order that is not the leftover tiles is ignored (sun order kept)');
  ns = step(s, { t: 'sun', f: 0, c: 0, line: 0 }, 'no order');
  ok(ns.small[0].moon.join() === '3,2,1' && E.moonColors(ns).join() === '1', 'default: first leftover on top');
  // the moon move takes that colour from the large moon and from the top of every small moon
  s = blank(false); s.large.moon = fromBag(s, 1, 2).concat(fromBag(s, 2, 1)); s.small[0].moon = fromBag(s, 3, 1).concat(fromBag(s, 1, 1)); s.small[1].moon = fromBag(s, 1, 1).concat(fromBag(s, 4, 1));
  ok(E.moonCount(s, 1) === 3 && E.moonColors(s).join() === '1,2,4', 'moon counts');
  ns = step(s, { t: 'moon', c: 1, line: 2 }, 'moon');
  ok(SJ(ns.players[0].lines[2]) === '{"c":1,"n":3}' && ns.large.moon.join() === '2' && ns.small[0].moon.join() === '3' && ns.small[1].moon.join() === '1,4' && ns.startTile === 0, 'moon take');
  // the large sun's leftovers go to the large moon
  s = blank(false); s.large.sun = fromBag(s, 0, 2).concat(fromBag(s, 4, 3));
  ns = step(s, { t: 'sun', f: 'L', c: 4, line: 2 }, 'large sun');
  ok(ns.large.moon.join() === '0,0' && !ns.large.sun.length && ns.startTile === 'L', 'large sun leftovers');
});

group('rules: end-game tablets and the winner', () => {
  const mk = () => E.newGame({ seed: 9 }).players[0];
  const fillCells = (p, cells, v) => cells.forEach(([r, c]) => { p.fill[r][c] = v === undefined ? 0 : v; });
  const R6 = [0, 1, 2, 3, 4, 5];
  let p = mk();
  ok(Object.keys(E.TABLETS).every(id => E.tabletScore(p, id) === 0), 'empty dome scores 0 on every tablet');
  fillCells(p, R6.map(c => [0, c])); fillCells(p, R6.map(c => [5, c]));
  ok(E.tabletScore(p, 'rows') === 6 && E.tabletScore(p, 'cols') === 0 && E.tabletScore(p, 'outer') === 12, 'rows 3 each; outer 1 per edge tile');
  p = mk(); fillCells(p, R6.map(r => [r, 2])); ok(E.tabletScore(p, 'cols') === 7 && E.tabletScore(p, 'rows') === 0, 'column 7');
  p = mk(); fillCells(p, R6.map(k => [k, k])); ok(E.tabletScore(p, 'diag') === 10, 'one diagonal 10');
  fillCells(p, R6.map(k => [k, 5 - k])); ok(E.tabletScore(p, 'diag') === 20, 'two diagonals 20');
  p = mk(); p.plates[0] = { id: 0, rot: 0 }; p.plates[8] = { id: 1, rot: 0 }; fillCells(p, E.slotCells(0)); fillCells(p, E.slotCells(8).slice(0, 3));
  ok(E.tabletScore(p, 'corners') === 5, 'corners: one full corner plate');
  p = mk(); p.plates[4] = { id: 6, rot: 0 }; ok(E.tabletScore(p, 'jokers') === 0, 'jokers: unfilled');
  p.fill[3][3] = 1; ok(E.tabletScore(p, 'jokers') === 2, 'jokers: the only joker filled = 2');   // plate 6 joker is BR of slot 4 = (3,3)
  p.plates[5] = { id: 7, rot: 0 }; ok(E.tabletScore(p, 'jokers') === 0, 'jokers: a second, empty joker space = 0');
  p = mk(); p.plates[0] = { id: 12, rot: 0 }; p.plates[1] = { id: 13, rot: 0 };
  ok(E.tabletScore(p, 'specials') === -6, 'two empty stars −6'); p.fill[1][1] = E.S; ok(E.tabletScore(p, 'specials') === -3, 'one star filled −3');
  p = mk(); p.fill[2] = [0, 1, 2, 3, 4, null]; p.fill[3] = [0, 1, 2, 3, E.S, null]; p.fill[4] = [0, 0, 1, 2, 3, null];
  ok(E.tabletScore(p, 'rainbow') === 8, 'rainbow: 5 colours, or 4 + a star; not 4 colours');
  // winner, tie-break by the first-player tile, draw
  const endGame = (s0, take) => { const s = s0; s.round = 5; return E.apply(s, take); };
  let s = blank(false); s.players[0].score = 10; s.players[1].score = 7; s.large.moon = fromBag(s, 3, 1);
  let ns = endGame(s, { t: 'moon', c: 3, line: -1 });   // P1: 10 − 1 − 2 = 7 = P2
  sound(ns, 'tie');
  ok(ns.phase === 'over' && ns.final.tie && ns.final.winner === 0 && ns.players[0].score === 7 && ns.players[1].score === 7, 'tie goes to the first-player tile holder: ' + SJ(ns.final));
  s = blank(false); s.players[0].score = 10; s.players[1].score = 9; s.small[0].moon = fromBag(s, 3, 1);
  ns = endGame(s, { t: 'moon', c: 3, line: -1 });   // 9 − 9, nobody holds the tile
  ok(ns.final.tie && ns.final.winner === -1 && ns.log[ns.log.length - 1] === 'The game ends in a draw.', 'tie with the tile unclaimed is a draw');
  s = blank(false); s.players[0].score = 1; s.players[1].score = 0; s.tablets = ['specials']; givePlate(s, 0, 0, 12, 0); s.small[0].sun = fromBag(s, 1, 1);
  ns = endGame(s, { t: 'sun', f: 0, c: 1, line: -1 });   // P1 base 0, empty star −3 → 0 (floored); P2 0
  ok(ns.final.players[0].parts[0].pts === -3 && ns.final.players[0].total === 0 && ns.final.tie, 'final total floors at 0: ' + SJ(ns.final.players[0]));
  ['sun', 'tdone', 'draw'].forEach(t => expectThrow(ns, { t, f: 0, c: 1, line: -1 }, undefined, t + ' after the end', 'over'));
});

group('purity: apply and botAction leave their input alone', () => {
  const s = E.newGame({ seed: 77 }), before = SJ(s);
  seedBot(1); const a = E.botAction(s); const ns = E.apply(s, a);
  ns.players[0].plates[0] = 'x'; ns.display.push(99); ns.bag.length = 0;
  ok(SJ(s) === before, 'changing the result of apply must not touch the input');
  const t = E.newGame({ seed: 78 }); ok(SJ(E.clone(t)) === SJ(t) && E.clone(t) !== t, 'clone');
});

const MODES = ['starter', 'random3', 'random4'];
const GIDS = ['qvwr0', 'ktkh6', 'zzzzz', '00000', 'a1b2c'];
let gameNo = 0;
group('bot vs bot: whole games, invariants after every move, illegal moves, garbled codes, replays', () => {
  MODES.forEach(tablets => [true, false].forEach(manual => {
    const seeds = [];
    for (let k = 1; k <= 12 * SOAK; k++) seeds.push(k * 104729 + (manual ? 1 : 0) + MODES.indexOf(tablets) * 7);
    GIDS.forEach(g => seeds.push(P.seedOf(g)));
    seeds.forEach(seed => {
      const n = gameNo++, opts = { seed, tablets, manual }, label = 'bot game ' + SJ(opts);
      const s0 = E.newGame(opts); checkTablets(s0, tablets, label);
      const game = playBot(s0, { label, botSeed: 1000 + n, illegal: n % 3 === 0, fuzz: n % 3 === 1 });
      ok(game.actions.length >= 30 && game.actions.length <= 400, () => label + ': ' + game.actions.length + ' actions');
      checkReplays(opts, game, label);
    });
  }));
});

group('random legal play: any offered move works and the game still ends', () => {
  for (let k = 0; k < 30 * SOAK; k++) {
    const opts = { seed: 31337 + k * 7919, tablets: MODES[k % 3], manual: k % 2 === 0 };
    playRandom(opts, 500 + k, 'random game ' + SJ(opts));
  }
});

group('old saves: tests/fixtures (live site before the rebuild)', () => {
  const L = FIXTURES.old_local;
  ok(L && L.mode === 'bot' && L.S && L.ll, 'old_local.json present');
  const S = L.S;
  const pr = problems(S); ok(!pr.length, 'old bot save passes the invariants: ' + pr.join('; '));
  // the old build started this game from its link code and recorded the move codes: replay them here
  const re = replayCodes(P.base(L.ll.gid, L.ll.tab), L.ll.moves);
  ok(SJ(re) === SJ(S), () => 'old save is not reproduced by its recorded moves ' + SJ(L.ll.moves) + ':\n  got  ' + SJ(re).slice(0, 300) + '\n  want ' + SJ(S).slice(0, 300));
  for (let b = 0; b < 8; b++) {
    const g = playBot(JSON.parse(SJ(S)), { label: 'old bot save', botSeed: 7000 + b, illegal: b === 0, fuzz: b === 1 });
    ok(g.s.phase === 'over', 'old bot save plays to the end (bot seed ' + (7000 + b) + ')');
    // and the same game can still be sent as two-phone codes from where it was saved
    ok(SJ(replayCodes(JSON.parse(SJ(S)), g.codes)) === SJ(g.s), 'old bot save: codes replay');
  }
  const H = FIXTURES.old_slgame_host;
  if (ok(H && H.gid && H.tab, 'old_slgame_host.json present')) {
    const base = replayCodes(P.base(H.gid, H.tab), H.moves || []);
    ok(!problems(base).length, 'old two-phone save rebuilds');
    const g = playBot(base, { label: 'old two-phone save ' + H.gid, botSeed: 7100 });
    ok(g.s.phase === 'over', 'old two-phone save plays to the end');
  }
});

const secs = ((Date.now() - T0) / 1000).toFixed(1);
print('stats ' + SJ(stats));
print(fails ? 'ENGINE TESTS FAILED (' + fails + ' of ' + checks + ' checks failed, ' + secs + ' s)'
  : 'ENGINE TESTS PASSED (' + checks + ' checks, ' + stats.games + ' bot games + ' + stats.randomGames + ' random games, ' + secs + ' s)');
