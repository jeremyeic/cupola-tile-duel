"""Cupola app icon (original art): a small palace pavilion at night. A mosaic dome (cobalt field, jade jewels, a warm
cross of saffron and coral around an ivory star tile) with gold ribs, rim, cap and finial sits on a drum of glowing
windows, over a hall with a frieze of the game's tiles, a glowing portal and a gold plinth. Lapis sky with a soft gold
halo, a small sun on the left and a crescent moon on the right. Pillow only.

make_icon(size) -> RGB square image, full-bleed with no transparency (it is the maskable icon and the iPhone
apple-touch-icon). The subject (finial to plinth, sun and moon) stays inside the central circle of radius 0.4 * size,
so maskable cropping is safe. Everything is drawn on a 1024 design grid at 2x, then downscaled with LANCZOS.

Run as a script to write icon-512.png, icon-192.png and apple-touch-icon.png (180) in the repo root,
or pass a folder to write them there instead."""
import math, os, random, sys
from PIL import Image, ImageDraw, ImageFilter

D = 1024  # design grid
COBALT, SAFFRON, CORAL, ONYX, JADE, IVORY = (47, 111, 228), (242, 182, 50), (232, 87, 74), (36, 37, 46), (31, 165, 138), (244, 228, 168)
GOLD, GOLD2, GOLD_DK, STAR = (233, 196, 106), (246, 220, 143), (167, 123, 37), (201, 150, 44)
WARM_HI, WARM, WARM_LO, DOOR = (255, 238, 190), (255, 200, 100), (232, 145, 58), (122, 63, 30)

# ---- dome knobs (design grid): centre x, base y, apex y, widest half-width, how much the tile courses curve, bulge
CX, DB, DT, DW, BOW, P0 = 512, 546, 200, 238, 12, .36
MER = [math.radians(d) for d in (-90, -60, -36, -12, 12, 36, 60, 90)]   # gold ribs; the middle gore faces us
BANDS = [0, .07, .22, .37, .52, .66, .79]                                 # tile courses; gold cap above the last
TOP = BANDS[-1]
# tile colours, bottom course first, left to right: a collar, then a cobalt field with a rosette on the dome's face
# (an ivory star tile, a cross of saffron and coral, jade on the diagonals) and a few jewels around it
GRID = [
    [ONYX, IVORY, ONYX, IVORY, ONYX, IVORY, ONYX],
    [COBALT, CORAL, COBALT, SAFFRON, COBALT, CORAL, COBALT],
    [COBALT, COBALT, JADE, CORAL, JADE, COBALT, COBALT],
    [JADE, COBALT, SAFFRON, IVORY, SAFFRON, COBALT, JADE],
    [COBALT, COBALT, JADE, CORAL, JADE, COBALT, COBALT],
    [COBALT, JADE, COBALT, SAFFRON, COBALT, JADE, COBALT],
]
FRIEZE = [COBALT, JADE, SAFFRON, CORAL, IVORY, CORAL, SAFFRON, JADE, COBALT]
HALL = (276, 748, 640, 828)        # x0, x1, y0, y1


def _lerp(a, b, t):
    t = min(1, max(0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def _layer(W, rgb=(255, 255, 255)):
    # transparent pixels carry the layer's own colour, so blurring leaves no dark fringe
    return Image.new('RGBA', (W, W), tuple(rgb) + (0,))


def _dw(u):
    return DW * math.sin(math.pi * (P0 + (1 - P0) * u)) ** 1.25     # onion profile, u: 0 base -> 1 apex


def _at(u, a, g=1.0):
    return (CX + _dw(u) * math.sin(a) * g, DB - (DB - DT) * u + BOW * _dw(u) / DW * math.cos(a))


def _course(u, n=24):
    return [_at(u, math.radians(-90 + 180 * i / n)) for i in range(n + 1)]


def _shell(u0, n=40):
    right = [_at(u0 + (1 - u0) * i / n, math.pi / 2) for i in range(n + 1)]
    left = [_at(u0 + (1 - u0) * i / n, -math.pi / 2) for i in range(n + 1)]
    return _course(u0) + right[1:] + left[::-1][1:-1]


def _sc(pts, k):
    return [(x * k, y * k) for x, y in pts]


def _box(d, x0, y0, x1, y1, k, fill, r=0):
    if r:
        d.rounded_rectangle([x0 * k, y0 * k, x1 * k, y1 * k], radius=r * k, fill=fill)
    else:
        d.rectangle([x0 * k, y0 * k, x1 * k, y1 * k], fill=fill)


def _disc(d, x, y, r, k, fill):
    d.ellipse([(x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k], fill=fill)


def _star(x, y, s):
    t = s * .3
    return [(x, y - s), (x + t, y - t), (x + s, y), (x + t, y + t), (x, y + s), (x - t, y + t), (x - s, y), (x - t, y - t)]


def _arch(x, w, top, bot, n=12):
    """A pointed arch as a polygon: straight jambs, two quadratic curves meeting at the apex."""
    s = top + w * .55
    def q(p0, p1, p2):
        return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0], (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in [i / n for i in range(n + 1)]]
    return [(x, bot)] + q((x, s), (x, top + w * .12), (x + w / 2, top)) + q((x + w / 2, top), (x + w, top + w * .12), (x + w, s))[1:] + [(x + w, bot)]


def _window(d, cx, w, top, bot, k, frame=(140, 94, 52, 255)):
    """A glowing arched window: dark frame, warm glass, a brighter upper half."""
    d.polygon(_sc(_arch(cx - w / 2 - 5, w + 10, top - 6, bot), k), fill=frame)
    d.polygon(_sc(_arch(cx - w / 2, w, top, bot), k), fill=WARM + (255,))
    d.polygon(_sc(_arch(cx - w / 2, w, top, top + (bot - top) * .5), k), fill=WARM_HI + (255,))


def _shade_cols(d, x0, x1, y0, y1, k, left, right, power=1.3):
    """Fill a box column by column from a lit left colour to a shaded right one."""
    for i in range(int(x0 * k), int(x1 * k) + 1):
        c = _lerp(left, right, ((i / k - x0) / (x1 - x0)) ** power if i / k > x0 else 0)
        d.line([(i, y0 * k), (i, y1 * k)], fill=c + (255,))


def _background(W):
    # lapis night: lighter behind the dome, deepest in the corners
    px = Image.radial_gradient('L').resize((W, W))          # 0 at the centre -> 255 toward the edge
    hi, mid, lo = (30, 44, 124), (13, 20, 64), (7, 11, 38)
    lut = [[], [], []]
    for v in range(256):
        t = min(1, v / 200)
        c = _lerp(hi, mid, t / .55) if t < .55 else _lerp(mid, lo, (t - .55) / .45)
        for ch in range(3):
            lut[ch].append(c[ch])
    return Image.merge('RGB', [px.point(lut[ch]) for ch in range(3)]).convert('RGBA')


def make_icon(size):
    W = max(2048, size * 2)
    k = W / D
    rnd = random.Random(5)
    img = _background(W)

    # ---- sky: stars, a gold halo behind the dome, a small sun (left) and a crescent moon (right)
    sx, sy, mx, my = 268, 272, 756, 272
    sky = _layer(W, (244, 236, 216)); d = ImageDraw.Draw(sky)
    for _ in range(70):
        x, y = rnd.uniform(70, 954), rnd.uniform(70, 600)
        if abs(x - CX) < 300 and y > 110 or math.hypot(x - sx, y - sy) < 80 or math.hypot(x - mx, y - my) < 76:
            continue
        _disc(d, x, y, rnd.uniform(2.5, 5.5), k, (244, 236, 216, rnd.randint(120, 230)))
    img = Image.alpha_composite(img, sky)
    halo = _layer(W, GOLD); d = ImageDraw.Draw(halo)
    d.ellipse([(CX - 320) * k, 150 * k, (CX + 320) * k, 700 * k], fill=GOLD + (64,))
    img = Image.alpha_composite(img, halo.filter(ImageFilter.GaussianBlur(90 * k)))
    lap = _layer(W, (70, 96, 220)); d = ImageDraw.Draw(lap)
    d.ellipse([(CX - 290) * k, 170 * k, (CX + 290) * k, 640 * k], fill=(70, 96, 220, 70))
    img = Image.alpha_composite(img, lap.filter(ImageFilter.GaussianBlur(60 * k)))

    glow = _layer(W, (246, 199, 106)); d = ImageDraw.Draw(glow)
    _disc(d, sx, sy, 86, k, (246, 199, 106, 90))
    _disc(d, mx, my, 76, k, (246, 231, 184, 60))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(36 * k)))
    sun = _layer(W, GOLD); d = ImageDraw.Draw(sun)
    for i in range(12):
        a = math.radians(i * 30); w = math.radians(11 if i % 2 else 15); L = 46 if i % 2 else 55
        d.polygon(_sc([(sx + 28 * math.cos(a - w), sy + 28 * math.sin(a - w)), (sx + L * math.cos(a), sy + L * math.sin(a)), (sx + 28 * math.cos(a + w), sy + 28 * math.sin(a + w))], k), fill=GOLD + (255,))
    _disc(d, sx, sy, 30, k, GOLD2 + (255,))
    _disc(d, sx, sy, 20, k, (255, 241, 196, 255))
    img = Image.alpha_composite(img, sun)
    moon = _layer(W, (246, 231, 184)); d = ImageDraw.Draw(moon)
    _disc(d, mx, my, 42, k, (246, 231, 184, 255))
    d.ellipse([(mx - 14) * k, (my - 58) * k, (mx + 66) * k, (my + 22) * k], fill=(246, 231, 184, 0))
    img = Image.alpha_composite(img, moon)

    # ---- the hall: plinth, plaster front, tile frieze, side windows, the portal; then the drum
    x0, x1, y0, y1 = HALL
    hall = _layer(W, (230, 218, 190)); d = ImageDraw.Draw(hall)
    _box(d, x0 - 6, y1, x1 + 6, y1 + 12, k, (150, 136, 108, 255))
    _box(d, x0 - 6, y1 - 3, x1 + 6, y1 + 5, k, GOLD + (255,))
    _shade_cols(d, x0, x1, y0, y1 - 3, k, (238, 226, 198), (170, 155, 126))
    _box(d, x0 - 8, y0, x1 + 8, y0 + 8, k, GOLD + (255,))
    tw = (x1 - x0 - 8 * 5 - 12) / 9
    for i, c in enumerate(FRIEZE):
        tx = x0 + 6 + i * (tw + 5)
        _box(d, tx, y0 + 14, tx + tw, y0 + 56, k, tuple(int(v * .6) for v in c) + (255,), 6)
        _box(d, tx, y0 + 12, tx + tw, y0 + 50, k, c + (255,), 6)
        if c == IVORY:
            d.polygon(_sc(_star(tx + tw / 2, y0 + 31, 14), k), fill=STAR + (255,))
    _box(d, x0 - 8, y0 + 62, x1 + 8, y0 + 68, k, GOLD + (255,))
    for x in (334, 404, 620, 690):
        _window(d, x, 36, 728, 810, k)
    _box(d, CX - 74, 716, CX + 74, y1 - 3, k, GOLD + (255,))
    _box(d, CX - 66, 724, CX + 66, y1 - 3, k, COBALT + (255,))
    d.polygon(_sc(_arch(CX - 56, 112, 732, y1 - 3), k), fill=GOLD + (255,))
    d.polygon(_sc(_arch(CX - 49, 98, 740, y1 - 3), k), fill=WARM + (255,))
    d.polygon(_sc(_arch(CX - 49, 98, 740, 792), k), fill=WARM_HI + (255,))
    d.polygon(_sc(_arch(CX - 25, 50, 774, y1 - 3), k), fill=DOOR + (255,))
    d.line([(CX * k, 786 * k), (CX * k, (y1 - 3) * k)], fill=(201, 138, 62, 255), width=int(4 * k))
    # drum
    bw = _dw(0)
    _shade_cols(d, CX - bw - 6, CX + bw + 6, DB - 14, y0, k, (236, 224, 196), (168, 152, 122))
    for x in (CX - 152, CX - 76, CX, CX + 76, CX + 152):
        _window(d, x, 28, 588, 630, k)
    img = Image.alpha_composite(img, hall)
    warm = _layer(W, (255, 190, 90)); d = ImageDraw.Draw(warm)
    d.ellipse([(CX - 220) * k, 800 * k, (CX + 220) * k, 890 * k], fill=(255, 190, 90, 60))
    img = Image.alpha_composite(img, warm.filter(ImageFilter.GaussianBlur(34 * k)))
    refl = _layer(W, WARM); d = ImageDraw.Draw(refl)      # the portal's light on the water below
    for i, (y, w) in enumerate([(856, 78), (873, 56), (889, 34)]):
        _box(d, CX - w, y, CX + w, y + 7, k, WARM + (150 - i * 40,), 3.5)
    img = Image.alpha_composite(img, refl)

    # ---- the dome: tiles, ivory star tiles, dark grout, light-and-shade wash, gold ribs, cap, rim, collar and finial
    mask = Image.new('L', (W, W), 0)
    ImageDraw.Draw(mask).polygon(_sc(_shell(0), k), fill=255)
    dome = _layer(W, COBALT); d = ImageDraw.Draw(dome)
    n = 8
    for j in range(len(BANDS) - 1):
        for i in range(len(MER) - 1):
            g0 = 1.3 if i == 0 else 1; g1 = 1.3 if i == len(MER) - 2 else 1
            edge = lambda u: [_at(u, MER[i] + (MER[i + 1] - MER[i]) * t / n, g0 + (g1 - g0) * t / n) for t in range(n + 1)]
            d.polygon(_sc(edge(BANDS[j]) + edge(BANDS[j + 1])[::-1], k), fill=GRID[j][i] + (255,))
            if GRID[j][i] == IVORY and j:
                x, y = _at((BANDS[j] + BANDS[j + 1]) / 2, (MER[i] + MER[i + 1]) / 2)
                d.polygon(_sc(_star(x, y, 26), k), fill=STAR + (255,))
    for j in range(1, len(BANDS) - 1):
        d.line(_sc(_course(BANDS[j]), k), fill=(11, 16, 48, 175), width=int(6 * k), joint='curve')
    ImageDraw.Draw(dome).polygon(_sc(_shell(TOP), k), fill=GOLD + (255,))
    wash = Image.new('RGBA', (W, W)); dw = ImageDraw.Draw(wash)      # sun-warmed left, shaded right
    xa, xb = CX - DW, CX + DW
    for i in range(int(xa * k), int(xb * k) + 1):
        t = min(1, max(0, (i / k - xa) / (xb - xa)))
        c = (255, 220, 160, int(70 * (1 - t / .4))) if t < .4 else (0, 0, 0, 0) if t < .58 else (5, 8, 32, int(150 * ((t - .58) / .42) ** 1.2))
        dw.line([(i, 0), (i, W)], fill=c)
    dome = Image.alpha_composite(dome, wash)
    gleam = _layer(W); dg = ImageDraw.Draw(gleam)
    dg.ellipse([(CX - 150) * k, 300 * k, (CX - 84) * k, 470 * k], fill=(255, 255, 255, 56))
    dome = Image.alpha_composite(dome, gleam.filter(ImageFilter.GaussianBlur(14 * k)))
    img = Image.alpha_composite(img, Image.composite(dome, _layer(W), mask))

    gold = _layer(W, GOLD); d = ImageDraw.Draw(gold)
    for i in range(1, len(MER) - 1):
        d.line(_sc([_at(TOP * t / 20, MER[i]) for t in range(21)], k), fill=GOLD + (255,), width=int(14 * k), joint='curve')
    rim = _shell(0)
    d.line(_sc(rim + rim[:2], k), fill=GOLD + (255,), width=int(18 * k), joint='curve')
    d.line(_sc(_course(0), k), fill=GOLD + (255,), width=int(24 * k), joint='curve')
    d.line(_sc(_course(TOP), k), fill=GOLD_DK + (255,), width=int(7 * k), joint='curve')
    d.line([(CX * k, (DT + 4) * k), (CX * k, 120 * k)], fill=GOLD + (255,), width=int(14 * k))
    _disc(d, CX, 176, 20, k, GOLD2 + (255,))
    _disc(d, CX, 142, 13, k, GOLD2 + (255,))
    d.polygon(_sc([(CX - 8, 128), (CX + 8, 128), (CX, 104)], k), fill=GOLD2 + (255,))
    img = Image.alpha_composite(img, gold)
    shine = _layer(W, (255, 248, 220)); d = ImageDraw.Draw(shine)   # a little light on the gold's left edges
    d.line(_sc([_at(TOP * t / 20, -math.pi / 2) for t in range(3, 15)], k), fill=(255, 248, 220, 150), width=int(5 * k), joint='curve')
    _disc(d, CX - 7, 169, 6, k, (255, 255, 240, 200))
    img = Image.alpha_composite(img, shine.filter(ImageFilter.GaussianBlur(2 * k)))

    return img.convert('RGB').resize((size, size), Image.LANCZOS)


if __name__ == '__main__':
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name, s in (('icon-512.png', 512), ('icon-192.png', 192), ('apple-touch-icon.png', 180)):
        make_icon(s).save(os.path.join(out, name), optimize=True)
        print('wrote', os.path.join(out, name))
