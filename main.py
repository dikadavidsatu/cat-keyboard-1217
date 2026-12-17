#!/usr/bin/env python3
"""Deny Everything: The Cat on the Keyboard.

A one-frame picture-book gag, drawn entirely in code with the Python
standard library only (no network, no fonts, no image libraries):
an orange tabby sits squarely ON the keyboard, one paw still planted
on the keys, the other raised in a "stop -- not me" gesture, wearing
its most innocent face while the monitor glows with the gibberish it
just typed... and the email it just sent to everyone.

The scene is rasterised by a small supersampling software renderer
(shapes, beziers, a hand-defined stroke font) at 2x and box-filtered
down to 1024x1024, then written as a PNG to /output/entry.png.
Deterministic: same bytes every run.
"""

import math
import os
import struct
import sys
import zlib

W = H = 1024
SS = 2                      # supersample factor
SW, SH = W * SS, H * SS

# ---------------------------------------------------------------- canvas
buf = bytearray(SW * SH * 3)


def _set(x, y, rgb):
    i = (y * SW + x) * 3
    buf[i:i + 3] = rgb


def _blend(x, y, rgb, a):
    i = (y * SW + x) * 3
    ia = 1.0 - a
    buf[i] = int(buf[i] * ia + rgb[0] * a)
    buf[i + 1] = int(buf[i + 1] * ia + rgb[1] * a)
    buf[i + 2] = int(buf[i + 2] * ia + rgb[2] * a)


_tables = {}


def _alpha_span(y, xa, xb, rgb, alpha):
    """Blend a horizontal span using per-channel byte translation tables."""
    key = (bytes(rgb), round(alpha, 3))
    tabs = _tables.get(key)
    if tabs is None:
        ia = 1.0 - alpha
        tabs = [bytes(int(v * ia + rgb[c] * alpha) for v in range(256))
                for c in range(3)]
        _tables[key] = tabs
    base = (y * SW + xa) * 3
    end = (y * SW + xb) * 3 + 3
    for c in range(3):
        buf[base + c:end:3] = bytes(buf[base + c:end:3]).translate(tabs[c])


def C(hexs):
    return bytes((int(hexs[1:3], 16), int(hexs[3:5], 16), int(hexs[5:7], 16)))


def lerp(c1, c2, t):
    return bytes(int(c1[k] + (c2[k] - c1[k]) * t) for k in range(3))


# ---------------------------------------------------------------- shapes
def fill_poly(pts, rgb, alpha=1.0):
    """Scanline polygon fill; pts in output (1024) coordinates."""
    p = [(x * SS, y * SS) for x, y in pts]
    ys = [q[1] for q in p]
    y0, y1 = max(0, int(min(ys))), min(SH - 1, int(max(ys)))
    n = len(p)
    for y in range(y0, y1 + 1):
        yc = y + 0.5
        xs = []
        for i in range(n):
            x1, yy1 = p[i]
            x2, yy2 = p[(i + 1) % n]
            if (yy1 <= yc < yy2) or (yy2 <= yc < yy1):
                xs.append(x1 + (yc - yy1) * (x2 - x1) / (yy2 - yy1))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            xa = max(0, int(round(xs[i])))
            xb = min(SW - 1, int(round(xs[i + 1])) - 1)
            if xb < xa:
                continue
            if alpha >= 1.0:
                a = (y * SW + xa) * 3
                buf[a:a + (xb - xa + 1) * 3] = rgb * (xb - xa + 1)
            else:
                _alpha_span(y, xa, xb, rgb, alpha)


def ellipse(cx, cy, rx, ry, rgb, alpha=1.0):
    pts = [(cx + rx * math.cos(t), cy + ry * math.sin(t))
           for t in [i * math.pi / 48 for i in range(96)]]
    fill_poly(pts, rgb, alpha)


def circle(cx, cy, r, rgb, alpha=1.0):
    ellipse(cx, cy, r, r, rgb, alpha)


def rrect(x, y, w, h, r, rgb, alpha=1.0):
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                       (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for i in range(9):
            a = math.radians(a0 + i * 11.25)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    fill_poly(pts, rgb, alpha)


def stamp(cx, cy, r, rgb, alpha=1.0):
    """Filled disc in supersampled space (brush tip)."""
    cx, cy, r = cx * SS, cy * SS, r * SS
    y0, y1 = max(0, int(cy - r)), min(SH - 1, int(cy + r))
    for y in range(y0, y1 + 1):
        dy = y + 0.5 - cy
        if abs(dy) > r:
            continue
        dx = math.sqrt(r * r - dy * dy)
        xa = max(0, int(cx - dx))
        xb = min(SW - 1, int(cx + dx))
        if alpha >= 1.0:
            a = (y * SW + xa) * 3
            buf[a:a + (xb - xa + 1) * 3] = rgb * (xb - xa + 1)
        else:
            _alpha_span(y, xa, xb, rgb, alpha)


def stroke(pts, width, rgb, alpha=1.0):
    """Thick polyline with round caps/joins."""
    r = width / 2.0
    for i in range(len(pts) - 1):
        (x1, y1), (x2, y2) = pts[i], pts[i + 1]
        steps = max(1, int(math.hypot(x2 - x1, y2 - y1) / max(1.0, r * 0.5)))
        for s in range(steps + 1):
            t = s / steps
            stamp(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, r, rgb, alpha)


def bez(p0, p1, p2, p3=None, n=40):
    pts = []
    for i in range(n + 1):
        t = i / n
        if p3 is None:
            x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
            y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
        else:
            x = ((1 - t) ** 3 * p0[0] + 3 * (1 - t) ** 2 * t * p1[0]
                 + 3 * (1 - t) * t * t * p2[0] + t ** 3 * p3[0])
            y = ((1 - t) ** 3 * p0[1] + 3 * (1 - t) ** 2 * t * p1[1]
                 + 3 * (1 - t) * t * t * p2[1] + t ** 3 * p3[1])
        pts.append((x, y))
    return pts


def outline_ellipse(cx, cy, rx, ry, width, rgb, a0=0, a1=360, alpha=1.0):
    pts = [(cx + rx * math.cos(math.radians(a)),
            cy + ry * math.sin(math.radians(a)))
           for a in range(a0, a1 + 1, 4)]
    stroke(pts, width, rgb, alpha)


# ---------------------------------------------------------------- stroke font
# Hand-defined glyphs on a 4-wide, 6-tall grid (y down). Each glyph is a
# list of polylines. Drawn with round-cap strokes -> friendly marker look.
FONT = {
    'A': [[(0, 6), (2, 0), (4, 6)], [(0.8, 4), (3.2, 4)]],
    'B': [[(0, 6), (0, 0), (2.6, 0), (3.6, 1), (3.6, 2), (2.6, 3), (0, 3)],
          [(2.6, 3), (3.8, 3.8), (3.8, 5.2), (2.6, 6), (0, 6)]],
    'C': [[(3.8, 1.2), (2.6, 0.2), (1.2, 0.4), (0.2, 2), (0.2, 4),
           (1.2, 5.7), (2.6, 5.9), (3.8, 4.9)]],
    'D': [[(0, 6), (0, 0), (2.2, 0), (3.8, 1.6), (3.8, 4.4), (2.2, 6), (0, 6)]],
    'E': [[(3.8, 0), (0, 0), (0, 6), (3.8, 6)], [(0, 3), (3, 3)]],
    'F': [[(3.8, 0), (0, 0), (0, 6)], [(0, 3), (3, 3)]],
    'G': [[(3.8, 1.2), (2.6, 0.2), (1.2, 0.4), (0.2, 2), (0.2, 4),
           (1.2, 5.7), (2.8, 5.9), (3.9, 4.8), (3.9, 3.4), (2.4, 3.4)]],
    'H': [[(0, 0), (0, 6)], [(4, 0), (4, 6)], [(0, 3), (4, 3)]],
    'I': [[(2, 0), (2, 6)], [(0.6, 0), (3.4, 0)], [(0.6, 6), (3.4, 6)]],
    'J': [[(3.6, 0), (3.6, 4.6), (2.6, 5.9), (1, 5.9), (0.2, 4.8)]],
    'K': [[(0, 0), (0, 6)], [(3.8, 0), (0.4, 3.2)], [(1.4, 2.4), (3.9, 6)]],
    'L': [[(0, 0), (0, 6), (3.8, 6)]],
    'M': [[(0, 6), (0, 0), (2, 3.4), (4, 0), (4, 6)]],
    'N': [[(0, 6), (0, 0), (4, 6), (4, 0)]],
    'O': [[(1.2, 0.3), (2.8, 0.3), (3.9, 1.8), (3.9, 4.2), (2.8, 5.8),
           (1.2, 5.8), (0.1, 4.2), (0.1, 1.8), (1.2, 0.3)]],
    'P': [[(0, 6), (0, 0), (2.8, 0), (3.9, 1.2), (3.9, 2.6), (2.8, 3.6), (0, 3.6)]],
    'Q': [[(1.2, 0.3), (2.8, 0.3), (3.9, 1.8), (3.9, 4.2), (2.8, 5.8),
           (1.2, 5.8), (0.1, 4.2), (0.1, 1.8), (1.2, 0.3)], [(2.4, 4.2), (4.1, 6.1)]],
    'R': [[(0, 6), (0, 0), (2.8, 0), (3.9, 1.2), (3.9, 2.6), (2.8, 3.6), (0, 3.6)],
          [(2.2, 3.6), (4, 6)]],
    'S': [[(3.7, 1), (2.6, 0.1), (1.1, 0.4), (0.3, 1.6), (1, 2.8), (3.1, 3.5),
           (3.8, 4.6), (3, 5.8), (1.2, 6), (0.2, 5.1)]],
    'T': [[(0, 0), (4, 0)], [(2, 0), (2, 6)]],
    'U': [[(0, 0), (0, 4.4), (1.1, 5.8), (2.9, 5.8), (4, 4.4), (4, 0)]],
    'V': [[(0, 0), (2, 6), (4, 0)]],
    'W': [[(0, 0), (0.9, 6), (2, 2.6), (3.1, 6), (4, 0)]],
    'X': [[(0, 0), (4, 6)], [(4, 0), (0, 6)]],
    'Y': [[(0, 0), (2, 2.8), (4, 0)], [(2, 2.8), (2, 6)]],
    'Z': [[(0, 0), (4, 0), (0, 6), (4, 6)]],
    '0': [[(1.2, 0.3), (2.8, 0.3), (3.9, 1.8), (3.9, 4.2), (2.8, 5.8),
           (1.2, 5.8), (0.1, 4.2), (0.1, 1.8), (1.2, 0.3)]],
    '1': [[(1, 1.2), (2.4, 0), (2.4, 6)], [(0.8, 6), (3.8, 6)]],
    '2': [[(0.4, 1.4), (1.4, 0.2), (3, 0.3), (3.8, 1.6), (0.2, 6), (3.9, 6)]],
    '3': [[(0.4, 1), (1.6, 0.1), (3.2, 0.6), (3.4, 2), (2.2, 3)],
          [(2.2, 3), (3.6, 3.6), (3.6, 5.2), (2.2, 6), (0.4, 5.4)]],
    '4': [[(2.8, 6), (2.8, 0), (0, 4.2), (4, 4.2)]],
    '5': [[(3.8, 0), (0.6, 0), (0.4, 2.6), (2.6, 2.4), (3.8, 3.6),
           (3.4, 5.4), (1.6, 6), (0.3, 5.2)]],
    '6': [[(3.6, 1), (2.2, 0.2), (0.8, 1.6), (0.2, 4), (1.2, 5.8),
           (3, 5.8), (3.9, 4.6), (3.2, 3.2), (1.4, 3.2), (0.3, 4.2)]],
    '7': [[(0.2, 0), (3.9, 0), (1.8, 6)]],
    '8': [[(1.2, 0.3), (2.8, 0.3), (3.7, 1.4), (2, 3), (0.3, 1.4), (1.2, 0.3)],
          [(2, 3), (3.9, 4.2), (3, 5.8), (1, 5.8), (0.1, 4.2), (2, 3)]],
    '9': [[(0.4, 5), (1.8, 5.8), (3.2, 4.4), (3.8, 2), (2.8, 0.2),
           (1, 0.2), (0.1, 1.4), (0.8, 2.8), (2.6, 2.8), (3.7, 1.8)]],
    '.': [[(2, 5.8), (2, 6)]],
    ',': [[(2.2, 5.2), (1.6, 6.3)]],
    "'": [[(2, 0), (1.7, 1.4)]],
    '!': [[(2, 0), (2, 4)], [(2, 5.7), (2, 6)]],
    '?': [[(0.5, 1.2), (1.4, 0.2), (3, 0.3), (3.7, 1.5), (2, 3), (2, 4)],
          [(2, 5.7), (2, 6)]],
    ':': [[(2, 1.6), (2, 2)], [(2, 4.6), (2, 5)]],
    ';': [[(2, 1.6), (2, 2)], [(2.2, 4.4), (1.6, 5.8)]],
    '-': [[(0.6, 3), (3.4, 3)]],
    '/': [[(3.6, 0), (0.4, 6)]],
    '(': [[(3, 0), (1.6, 1.4), (1.6, 4.6), (3, 6)]],
    ')': [[(1, 0), (2.4, 1.4), (2.4, 4.6), (1, 6)]],
    '[': [[(3.2, 0), (1.2, 0), (1.2, 6), (3.2, 6)]],
    ']': [[(0.8, 0), (2.8, 0), (2.8, 6), (0.8, 6)]],
    '@': [[(3.4, 4.6), (3.4, 2.2), (2.4, 1.2), (1.2, 1.8), (1, 3.6),
           (1.8, 4.6), (2.8, 4.2), (2.8, 2.6), (2, 2.4), (1.8, 3.8)]],
    ' ': [],
}


def text_width(s, size):
    return len(s) * size * 0.82


def draw_text(s, x, y, size, rgb, weight=None, align='left', alpha=1.0):
    """size = cap height in px. (x, y) = top-left (or centre if align)."""
    w = text_width(s, size)
    if align == 'center':
        x -= w / 2
    elif align == 'right':
        x -= w
    unit = size / 6.0
    weight = weight or max(2.0, size * 0.16)
    for ch in s.upper():
        for line in FONT.get(ch, []):
            stroke([(x + gx * unit, y + gy * unit) for gx, gy in line],
                   weight, rgb, alpha)
        x += size * 0.82
    return w


# ---------------------------------------------------------------- palette
INK = C('#26303b')
WALL_T, WALL_B = C('#33506b'), C('#16222f')
DESK_T, DESK_B = C('#8a5a36'), C('#5d3a20')
SCREEN = C('#cdeffb')
SCREEN_D = C('#8fd0f2')
FRAME = C('#232a33')
CAT = C('#f59b3d')
CAT_D = C('#d97a24')
CAT_DD = C('#b85c14')
CREAM = C('#fff1dc')
PINK = C('#f58aa5')
KEY = C('#f4ead8')
KEY_D = C('#d9c9ac')
KBASE = C('#2c3540')
RED = C('#e23b3b')
WHITE = C('#ffffff')


def scene():
    # ---- room: wall gradient + warm vignette glow
    for yy in range(SH):
        t = yy / SH
        rgb = lerp(WALL_T, WALL_B, t)
        a = yy * SW * 3
        buf[a:a + SW * 3] = rgb * SW
    for r, al in ((560, 0.05), (460, 0.05), (360, 0.06), (270, 0.06)):
        circle(300, 300, r, C('#bfe6ff'), al)          # screen glow wash
    for r, al in ((420, 0.04), (320, 0.05), (230, 0.05)):
        circle(900, 120, r, C('#ffd9a0'), al)          # warm lamp glow


    # ---- desk
    fill_poly([(0, 700), (1024, 660), (1024, 1024), (0, 1024)], DESK_B)
    fill_poly([(0, 700), (1024, 660), (1024, 700), (0, 742)], DESK_T)
    for i, yy in enumerate(range(780, 1024, 46)):
        stroke([(0, yy), (1024, yy - 34)], 3, C('#4c2f18'), 0.35)

    # ---- monitor (behind cat, left)
    ellipse(300, 688, 240, 26, C('#000000'), 0.30)     # desk shadow
    fill_poly([(268, 500), (340, 500), (362, 668), (246, 668)], FRAME)
    rrect(196, 652, 220, 26, 10, FRAME)
    rrect(38, 58, 524, 452, 26, FRAME)
    rrect(58, 78, 484, 388, 14, SCREEN)
    # screen sheen
    fill_poly([(58, 78), (300, 78), (150, 466), (58, 466)], WHITE, 0.16)
    # window title bar
    rrect(58, 78, 484, 44, 14, C('#3d6e96'))
    fill_poly([(58, 108), (542, 108), (542, 122), (58, 122)], C('#3d6e96'))
    for i, col in enumerate(('#ff6b5e', '#ffc94d', '#5fd68a')):
        circle(92 + i * 34, 100, 11, C(col))
    draw_text('IMPORTANT-EMAIL.TXT', 200, 88, 22, WHITE, 3.8)
    # the crime scene: gibberish, big and glowing
    gib = [('ASDFGHJKL;', '#17557f'), ('QWERTYUIOP', '#17557f'),
           ('ZXCVBNM,,,', '#17557f'), ('ASDF ASDF', '#17557f')]
    yy = 140
    for line, col in gib:
        draw_text(line, 82, yy, 38, C(col), 6.2)
        yy += 54
    # cursor block blinking after last line
    rrect(82 + text_width('ASDF ASDF', 38) + 8, yy - 54, 19, 38, 3,
          C('#17557f'))
    # the twist: it already sent
    rrect(68, 368, 310, 84, 12, WHITE)
    stroke([(68, 380), (68, 440), (80, 452), (366, 452), (378, 440),
            (378, 380), (366, 368), (80, 368), (68, 380)], 5, RED)
    stroke([(90, 412), (106, 432), (134, 394)], 10, C('#2ea85c'))
    draw_text('EMAIL SENT!', 146, 382, 27, RED, 5)
    draw_text('TO: EVERYONE', 146, 416, 22, INK, 4)

    # mug knocked sideways on desk (extra gag, small)
    ellipse(116, 676, 78, 15, C('#3a2412'), 0.45)
    fill_poly([(58, 628), (150, 610), (162, 664), (70, 682)], C('#e2543e'))
    outline_ellipse(166, 640, 18, 24, 9, C('#e2543e'), -70, 110)
    ellipse(88, 688, 62, 10, C('#6b3d1e'), 0.8)

    # ---- keyboard (foreground, perspective trapezoid)
    ellipse(512, 986, 480, 34, C('#000000'), 0.35)
    kb = [(150, 706), (884, 706), (992, 1006), (34, 1006)]
    fill_poly([(x, y + 16) for x, y in kb], C('#171d24'))
    fill_poly(kb, KBASE)
    rows = ['1234567890', 'QWERTYUIOP', 'ASDFGHJKL;', 'ZXCVBNM,.']
    for ri, row in enumerate(rows):
        t0 = ri / 4.6
        y_top = 718 + ri * 56
        inset = 150 - ri * 26
        x_left, x_right = inset, 1024 - inset + 8
        kw = (x_right - x_left) / 10.0
        for ci, ch in enumerate(row):
            x = x_left + ci * kw
            pressed = (ri == 2 and ci in (1, 2)) or (ri == 3 and ci == 2)
            dy = 7 if pressed else 0
            col = C('#ffd166') if pressed else KEY
            rrect(x + 4, y_top + 7 + dy, kw - 8, 42, 9, KEY_D)
            rrect(x + 4, y_top + dy, kw - 8, 42, 9, col)
            draw_text(ch, x + kw / 2, y_top + 8 + dy, 26,
                      C('#8a5a14') if pressed else INK, 4.6, align='center')
    # bottom row: ctrl / spacebar / enter (tail is about to hit enter)
    rrect(66, 950, 120, 44, 9, KEY_D)
    rrect(66, 942, 120, 44, 9, KEY)
    draw_text('CTRL', 126, 952, 24, INK, 4.2, align='center')
    rrect(206, 950, 470, 44, 9, KEY_D)
    rrect(206, 942, 470, 44, 9, KEY)
    rrect(696, 950, 262, 44, 9, KEY_D)
    rrect(696, 942, 262, 44, 9, C('#ffd166'))
    draw_text('ENTER', 800, 952, 26, C('#8a5a14'), 4.6, align='center')

    # ---- tail: sweeps round the right haunch, tip pressing ENTER
    tail = bez((806, 792), (946, 806), (972, 906), (908, 950))
    stroke(tail, 52, CAT)
    for t in (0.3, 0.55, 0.8):
        i = int(t * (len(tail) - 1))
        x, y = tail[i]
        stroke([(x - 20, y - 18), (x + 22, y + 14)], 14, CAT_D)
    circle(908, 950, 27, CREAM)                        # tail tip on ENTER

    # ---- cat body sitting ON the keyboard
    ellipse(612, 838, 300, 62, C('#000000'), 0.28)     # contact shadow
    ellipse(612, 648, 258, 238, CAT)                   # body
    ellipse(612, 700, 158, 168, CREAM)                 # belly
    # haunches / feet planted on keys either side
    ellipse(398, 830, 104, 74, CAT)
    ellipse(828, 830, 104, 74, CAT)
    for fx in (398, 828):
        ellipse(fx, 884, 88, 40, CAT)
        for dx in (-44, 0, 44):
            stroke([(fx + dx, 862), (fx + dx, 892)], 6, CAT_DD)
    # body stripes
    for (x, y, a) in ((420, 560, -30), (404, 640, -14), (806, 560, 30),
                      (822, 640, 14)):
        stroke([(x, y), (x + a, y + 52)], 17, CAT_D)

    # left arm -> paw PLANTED on the keys (the smoking gun)
    arm = bez((468, 620), (404, 712), (404, 792), (438, 852))
    stroke(arm, 92, CAT)
    stroke([(420, 700), (468, 724)], 15, CAT_D)
    ellipse(452, 878, 86, 52, CAT)                     # planted paw
    for dx, dy in ((-56, 6), (-20, 20), (18, 20), (54, 4)):
        ellipse(452 + dx, 878 + dy, 24, 20, CAT)       # toes
        stroke([(452 + dx, 878 + dy - 14), (452 + dx, 878 + dy + 8)],
               5, CAT_DD)
    outline_ellipse(452, 878, 86, 52, 6, CAT_DD, 15, 165, 0.65)
    ellipse(452, 900, 30, 15, PINK)                    # main pad peeking

    # right arm raised: palm out, "stop / not me"
    arm2 = bez((756, 600), (852, 560), (888, 500), (896, 438))
    stroke(arm2, 88, CAT)
    stroke([(838, 548), (884, 572)], 15, CAT_D)
    ellipse(798, 528, 78, 96, CAT)                     # shoulder
    ellipse(900, 392, 66, 76, CAT)                     # raised paw
    for dx, dy in ((-46, -58), (-16, -74), (16, -74), (46, -56)):
        ellipse(900 + dx, 392 + dy, 21, 27, CAT)       # toe beans outer
        ellipse(900 + dx, 392 + dy + 4, 11, 15, PINK)
    ellipse(900, 408, 34, 40, PINK)                    # big palm pad
    # motion arcs by the waving paw
    outline_ellipse(900, 392, 104, 116, 7, WHITE, -128, -38, 0.75)

    # ---- head
    # ears (behind head)
    for sx in (-1, 1):
        cx = 612 + sx * 168
        fill_poly([(cx - 86, 268), (cx + sx * 30, 96), (cx + 92, 240)], CAT)
        fill_poly([(cx - 44, 248), (cx + sx * 22, 140), (cx + 52, 232)], PINK)
        stroke([(cx - 86, 268), (cx + sx * 30, 96), (cx + 92, 240)],
               7, CAT_DD, 0.55)
    ellipse(612, 372, 238, 212, CAT)                   # head
    # forehead stripes
    for dx in (-72, 0, 72):
        stroke([(612 + dx, 176), (612 + dx, 226)], 16, CAT_D)
    stroke([(398, 330), (448, 344)], 14, CAT_D)
    stroke([(826, 330), (776, 344)], 14, CAT_D)
    # muzzle
    ellipse(612, 472, 132, 88, CREAM)
    # cheeks
    ellipse(452, 452, 42, 26, PINK, 0.55)
    ellipse(772, 452, 42, 26, PINK, 0.55)

    # raised innocent brows
    stroke(bez((468, 268), (512, 238), (566, 238), (600, 262)), 13, CAT_DD)
    stroke(bez((624, 262), (658, 238), (712, 238), (756, 268)), 13, CAT_DD)

    # huge innocent eyes, glancing sideways at the viewer
    for cx in (528, 696):
        ellipse(cx, 356, 58, 70, WHITE)
        outline_ellipse(cx, 356, 58, 70, 6, CAT_DD, 0, 360, 0.8)
        ellipse(cx - 16, 344, 27, 36, C('#2b1c10'))    # pupil, side glance
        circle(cx - 26, 328, 11, WHITE)                # sparkle
        circle(cx - 4, 362, 5, WHITE)
        # upper lash line
        stroke(bez((cx - 54, 330), (cx - 20, 292), (cx + 30, 290),
                   (cx + 56, 326)), 9, INK)

    # nose + tiny denying mouth (pressed flat, slight wobble)
    fill_poly([(588, 448), (636, 448), (612, 476)], C('#e56b8c'))
    stroke(bez((556, 512), (584, 500), (600, 506), (612, 512)), 8, CAT_DD)
    stroke(bez((612, 512), (624, 506), (640, 500), (668, 512)), 8, CAT_DD)
    # one fang of guilt
    fill_poly([(640, 508), (656, 508), (648, 532)], WHITE)
    stroke([(640, 508), (648, 532), (656, 508)], 3, CAT_DD, 0.7)

    # whiskers
    for sx in (-1, 1):
        for dy, bend in ((-16, -26), (8, 0), (32, 28)):
            x0 = 612 + sx * 108
            reach = 132 if sx < 0 else 168
            stroke(bez((x0, 462 + dy), (x0 + sx * reach * 0.55, 452 + dy + bend // 2),
                       (x0 + sx * reach, 446 + dy + bend)), 5, WHITE, 0.9)

    # sweat drops of the caught
    for (x, y, s) in ((352, 252, 1.0), (318, 330, 0.75), (892, 222, 0.8)):
        fill_poly([(x, y - 30 * s), (x + 17 * s, y + 12 * s),
                   (x - 17 * s, y + 12 * s)], C('#9fdcff'))
        circle(x, y + 12 * s, 17 * s, C('#9fdcff'))
        circle(x - 6 * s, y + 6 * s, 5 * s, WHITE, 0.85)

    # ---- speech bubble: the denial
    fill_poly([(742, 164), (698, 240), (812, 178)], WHITE)   # tail
    rrect(662, 26, 348, 150, 54, WHITE)
    draw_text("IT WASN'T", 838, 54, 42, INK, 7.0, align='center')
    draw_text('ME!', 838, 106, 48, RED, 8.0, align='center')

    # soft top light
    for r, al in ((700, 0.05), (540, 0.05)):
        circle(512, 240, r, C('#fff3d6'), al)


# ---------------------------------------------------------------- png out
def downsample():
    out = bytearray(W * H * 3)
    for y in range(H):
        r0 = (2 * y) * SW * 3
        r1 = (2 * y + 1) * SW * 3
        o = y * W * 3
        for x in range(W):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            j = o + 3 * x
            out[j] = (buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3] + 2) >> 2
            out[j + 1] = (buf[i0 + 1] + buf[i0 + 4] + buf[i1 + 1]
                          + buf[i1 + 4] + 2) >> 2
            out[j + 2] = (buf[i0 + 2] + buf[i0 + 5] + buf[i1 + 2]
                          + buf[i1 + 5] + 2) >> 2
    return bytes(out)


def write_png(path, pixels):
    raw = b''.join(b'\x00' + pixels[y * W * 3:(y + 1) * W * 3]
                   for y in range(H))

    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data
                + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(raw, 9))
           + chunk(b'IEND', b''))
    with open(path, 'wb') as f:
        f.write(png)
    os.chmod(path, 0o644)
    return len(png)


def main():
    scene()
    pixels = downsample()
    out_dir = '/output'
    try:
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, 'entry.png')
        size = write_png(path, pixels)
    except OSError:
        out_dir = os.path.join(os.getcwd(), 'output')
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, 'entry.png')
        size = write_png(path, pixels)
    print(f'wrote {path} ({W}x{H}, {size} bytes)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
