#!/usr/bin/env python3
"""
v4.12.0: draws the isometric pictures in assets/art/ (own drawings, made from boxes and simple shapes; nothing is downloaded).
Run it only after changing a picture:  python scripts/draw_art.py
x runs down-right, y runs down-left, z runs up. Draw from the back to the front.
"""
import math
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "assets" / "art"
INK = "#2B2530"
LW = 1.25          # thin, even outline
C, S = math.cos(math.radians(30)), 0.5
TONES = {       # top, left side, right side: muted, so that one rust jacket is the only loud colour
    "wood": ("#DDBB8B", "#C9A06B", "#B48A56"), "white": ("#FCFAF6", "#EFEAE2", "#DFD8CD"),
    "plum": ("#77587A", "#5F4163", "#4C3350"), "copper": ("#D77A52", "#C2562F", "#A04423"), "blue": ("#6787A3", "#466A89", "#38566F"),
    "green": ("#54806F", "#345D4F", "#294A3F"), "manila": ("#F0DDC0", "#E6CBA3", "#D2B487"), "dark": ("#4B4553", "#332D3A", "#28232E"),
    "gold": ("#EFCF8E", "#D9AE5C", "#BF9447"), "screen": ("#4B4553", "#332D3A", "#28232E"),
}
SHADE = "#E2DAD5"


# a little paper grain, only inside the drawing
GRAIN = ('<filter id="g" x="-.05" y="-.05" width="1.1" height="1.1" color-interpolation-filters="sRGB"><feTurbulence type="fractalNoise" baseFrequency="1.1" numOctaves="2" seed="4"/>'
         '<feColorMatrix values="0 0 0 0 .25 0 0 0 0 .2 0 0 0 0 .2 .55 0 0 0 -.235"/><feComposite in2="SourceAlpha" operator="in" result="n"/><feMerge><feMergeNode in="SourceGraphic"/><feMergeNode in="n"/></feMerge></filter>')


class Art:
    def __init__(self):
        self.o, self.pts = [], []

    def p(self, x, y, z=0):
        q = ((x - y) * C, (x + y) * S - z)
        self.pts.append(q)
        return q

    @staticmethod
    def d(pts):
        return "M" + "L".join(f"{a:.1f} {b:.1f}" for a, b in pts) + "Z"

    def poly(self, pts3, fill, w=LW, stroke=INK):
        self.o.append(f'<path d="{self.d([self.p(*q) for q in pts3])}" fill="{fill}"' + (f' stroke="{stroke}" stroke-width="{w}"' if w else "") + "/>")

    def box(self, x, y, z, w, d, h, tone, lw=LW):
        t, l, r = TONES[tone]
        self.poly([(x, y + d, z), (x + w, y + d, z), (x + w, y + d, z + h), (x, y + d, z + h)], l, lw)
        self.poly([(x + w, y, z), (x + w, y + d, z), (x + w, y + d, z + h), (x + w, y, z + h)], r, lw)
        self.poly([(x, y, z + h), (x + w, y, z + h), (x + w, y + d, z + h), (x, y + d, z + h)], t, lw)

    def shadow(self, x, y, w, d, z=0):
        self.poly([(x, y, z), (x + w, y, z), (x + w, y + d, z), (x, y + d, z)], SHADE, 0)

    def folder(self, x, y, z, w, h, tone, tab, paper=False):
        """A folder standing up, its front towards the lower left; `tab` = where the tab starts (0..1)."""
        t, l, _ = TONES[tone]
        a, b = x + w * tab, x + w * (tab + 0.32)
        if paper:
            self.poly([(x + 5, y - 3, z), (x + w - 5, y - 3, z), (x + w - 5, y - 3, z + h + 5), (x + 5, y - 3, z + h + 5)], "#FFFFFF")
        self.poly([(x, y - 3, z + h), (x + w, y - 3, z + h), (x + w, y, z + h), (x, y, z + h)], t)
        self.poly([(x + w, y - 3, z), (x + w, y, z), (x + w, y, z + h), (x + w, y - 3, z + h)], TONES[tone][2])
        self.poly([(x, y, z), (x + w, y, z), (x + w, y, z + h), (b, y, z + h), (b - 2, y, z + h + 9), (a + 2, y, z + h + 9), (a, y, z + h), (x, y, z + h)], l)

    def tray(self, x, y, z, w=56, n=("plum", "green", "blue", "manila")):
        for i, t in enumerate(n):
            self.folder(x + 4, y + 9 + i * 11, z + 3, w - 8, 34, t, (i % 3) * 0.33)
        d = 9 + len(n) * 11
        self.poly([(x, y + d, z), (x + w, y + d, z), (x + w, y + d, z + 20), (x, y + d, z + 20)], TONES["wood"][1])
        self.poly([(x + w, y, z), (x + w, y + d, z), (x + w, y + d, z + 20), (x + w, y, z + 20)], TONES["wood"][2])

    def disc(self, x, y, z, r, h, tone, lw=LW):
        cx, cy = self.p(x, y, z)
        a, b = r * 1.2247, r * 0.7071
        self.pts += [(cx - a, cy + b), (cx + a, cy - h - b)]
        t, l, _ = TONES[tone]
        self.o.append(f'<path d="M{cx - a:.1f} {cy - h:.1f}V{cy:.1f}A{a:.1f} {b:.1f} 0 0 0 {cx + a:.1f} {cy:.1f}V{cy - h:.1f}Z" fill="{l}" stroke="{INK}" stroke-width="{lw}"/>'
                      f'<ellipse cx="{cx:.1f}" cy="{cy - h:.1f}" rx="{a:.1f}" ry="{b:.1f}" fill="{t}" stroke="{INK}" stroke-width="{lw}"/>')

    def coins(self, x, y, z, n, r=13, tone="gold"):
        for i in range(n):
            self.disc(x, y, z + i * 5, r, 5, tone, 1.1)

    def mug(self, x, y, z, tone="copper", steam=True):
        cx, cy = self.p(x, y, z)
        self.o.append(f'<path d="M{cx + 7:.1f} {cy - 12:.1f}q9 0 8 6q-1 5 -8 5" fill="none" stroke="{INK}" stroke-width="4"/><path d="M{cx + 7:.1f} {cy - 12:.1f}q9 0 8 6q-1 5 -8 5" fill="none" stroke="{TONES[tone][0]}" stroke-width="1.9"/>')
        self.disc(x, y, z, 6, 13, tone)
        if steam:
            self.o.append(f'<path d="M{cx - 3:.1f} {cy - 24:.1f}q-4 -5 0 -9t0 -9M{cx + 4:.1f} {cy - 24:.1f}q-4 -5 0 -9t0 -9" fill="none" stroke="#B5ABA9" stroke-width="1.5" stroke-linecap="round"/>')

    def papers(self, x, y, z, n=4, w=30, d=22):
        for i in range(n):
            self.box(x + (i % 2) * 1.5, y - (i % 2), z + i * 3, w, d, 3, "white", 1)
        k = z + n * 3
        for j in range(3):
            self.poly([(x + 6, y + 5 + j * 5, k), (x + 24 - j * 5, y + 5 + j * 5, k), (x + 24 - j * 5, y + 6.4 + j * 5, k), (x + 6, y + 6.4 + j * 5, k)], "#A79F9B", 0)

    def desk(self, x, y, w, d, h=58):
        self.shadow(x - 6, y + 8, w + 6, d + 14)
        for lx, ly in ((x, y), (x + w - 7, y), (x, y + d - 7)):
            self.box(lx, ly, 0, 7, 7, h, "wood")
        self.box(x + w - 44, y + 7, h - 44, 38, d - 13, 40, "wood")
        a, b, k = x + w - 6, y + 7 + (d - 13) / 2, d - 13
        for low in (h - 41, h - 22):
            self.poly([(a, b - k / 2 + 3, low), (a, b + k / 2 - 3, low), (a, b + k / 2 - 3, low + 16), (a, b - k / 2 + 3, low + 16)], TONES["wood"][2], 0.9)
            self.poly([(a, b - 6, low + 9), (a, b + 6, low + 9), (a, b + 6, low + 11), (a, b - 6, low + 11)], INK, 0)
        self.box(x + w - 7, y + d - 7, 0, 7, 7, h, "wood")
        self.poly([(x, y + d, h - 9), (x + w, y + d, h - 9), (x + w, y + d, h), (x, y + d, h)], TONES["wood"][2])
        self.poly([(x + w, y, h - 9), (x + w, y + d, h - 9), (x + w, y + d, h), (x + w, y, h)], "#9C7545")
        self.box(x - 5, y - 5, h, w + 10, d + 10, 5, "wood")
        return h + 5

    def keyboard(self, x, y, z, w=46, d=15):
        self.box(x, y, z, w, d, 2.4, "dark", 1)
        for i in range(3):
            for j in range(9):
                a, b = x + 2.4 + j * 4.7, y + 2.2 + i * 4.1
                self.poly([(a, b, z + 2.4), (a + 3.4, b, z + 2.4), (a + 3.4, b + 2.7, z + 2.4), (a, b + 2.7, z + 2.4)], "#8B8494", 0)

    def book(self, x, y, z, tone="copper", w=24, d=16):
        self.box(x, y, z, w, d, 3.6, tone, 1)
        self.poly([(x + w - 5, y, z + 3.6), (x + w - 3.4, y, z + 3.6), (x + w - 3.4, y + d, z + 3.6), (x + w - 5, y + d, z + 3.6)], TONES["manila"][0], 0)

    def monitor(self, x, y, z, w=74, h=50):
        """Screen facing the lower left, with a small bar chart."""
        self.box(x + w / 2 - 12, y - 6, z, 24, 16, 3, "dark")
        self.box(x + w / 2 - 4, y - 1, z + 3, 8, 4, 12, "dark")
        k = z + 13
        self.box(x, y, k, w, 5, h, "screen")
        f = y + 5
        self.poly([(x + 4, f, k + 4), (x + w - 4, f, k + 4), (x + w - 4, f, k + h - 4), (x + 4, f, k + h - 4)], "#FBF8F2", 1)
        for i, (v, t) in enumerate(((14, "blue"), (22, "green"), (17, "copper"), (31, "plum"))):
            a = x + 11 + i * 14.5
            self.poly([(a, f, k + 8), (a + 9, f, k + 8), (a + 9, f, k + 8 + v), (a, f, k + 8 + v)], TONES[t][1], 0.8)

    def plant(self, x, y, z=0):
        cx, cy = self.p(x, y, z)
        for dx, dy, r in ((-15, -52, -34), (14, -54, 32), (-7, -64, -12), (8, -66, 14), (0, -50, 0)):
            self.o.append(f'<g transform="translate({cx + dx * .55:.1f} {cy + dy * .72:.1f}) rotate({r})"><path d="M0 18C-11 6 -9 -12 0 -24C9 -12 11 6 0 18Z" fill="{TONES["green"][1 if dx < 0 else 0]}" stroke="{INK}" stroke-width="1.2"/><path d="M0 14V-16" stroke="{INK}" stroke-width=".8"/></g>')
        self.pts.append((cx, cy - 76))
        self.disc(x, y, z, 10, 18, "copper")

    def check(self, pts3, color="#FFFFFF", w=6):
        q = [self.p(*a) for a in pts3]
        self.o.append(f'<path d="M{"L".join(f"{a:.1f} {b:.1f}" for a, b in q)}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>')

    def calendar(self, x, y, z, w=84, h=74, mark=(2, 1)):
        self.box(x, y, z, w, 9, h, "white")
        f = y + 9
        self.poly([(x, f, z + h - 18), (x + w, f, z + h - 18), (x + w, f, z + h), (x, f, z + h)], TONES["copper"][1])
        for i in (0.25, 0.75):
            a = self.p(x + w * i, f, z + h)
            self.o.append(f'<path d="M{a[0]:.1f} {a[1] + 7:.1f}v-15" stroke="{INK}" stroke-width="4.6" stroke-linecap="round"/><path d="M{a[0]:.1f} {a[1] + 7:.1f}v-15" stroke="#E9E3DA" stroke-width="2.4" stroke-linecap="round"/>')
        for r in range(3):
            for c in range(5):
                a, b, on = x + 8 + c * 14.4, z + h - 33 - r * 16, (c, r) == mark
                self.poly([(a, f, b), (a + 10, f, b), (a + 10, f, b + 11), (a, f, b + 11)], TONES["green"][1] if on else "#DDD5CB", 1.1 if on else 0)

    def lens(self, cx, cy, r=20, angle=40):
        """Magnifying glass, drawn flat towards the viewer. cx, cy are screen coordinates."""
        self.pts += [(cx - r - 4, cy - r - 4), (cx + r + 26, cy + r + 24)]
        a = math.radians(angle)
        x1, y1, x2, y2 = cx + math.cos(a) * (r + 2), cy + math.sin(a) * (r + 2), cx + math.cos(a) * (r + 27), cy + math.sin(a) * (r + 27)
        self.o.append(f'<path d="M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}" stroke="{INK}" stroke-width="8.4" stroke-linecap="round"/><path d="M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}" stroke="{TONES["copper"][1]}" stroke-width="6" stroke-linecap="round"/>'
                      f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="#DCE7EC" fill-opacity=".78" stroke="{INK}" stroke-width="5.4"/><circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="none" stroke="{TONES["wood"][0]}" stroke-width="3"/>'
                      f'<path d="M{cx - r * .5:.1f} {cy - r * .1:.1f}A{r * .55:.1f} {r * .55:.1f} 0 0 1 {cx:.1f} {cy - r * .55:.1f}" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/>')

    def limb(self, d, color, w=8):
        self.o.append(f'<path d="{d}" fill="none" stroke="{INK}" stroke-width="{w + 2.4}" stroke-linecap="round" stroke-linejoin="round"/><path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>')

    def hand(self, x, y):
        self.o.append(f'<ellipse cx="{x}" cy="{y}" rx="3.7" ry="3.3" fill="#E9BE98" stroke="{INK}" stroke-width="1.1"/>')

    def person(self, x, y, z=0, hold="folder", k=1.0):
        """An adult about seven heads tall, seen from the front left, with almost no face."""
        cx, cy = self.p(x, y, z)
        self.pts += [(cx - 26 * k, cy + 6 * k), (cx + 30 * k, cy - 153 * k)]
        skin, (hi, coat, lo), st, trousers = "#E9BE98", TONES["copper"], f'stroke="{INK}" stroke-width="1.25" stroke-linejoin="round"', "#332D3A"
        add = self.o.append
        add(f'<ellipse cx="{cx + 5 * k:.1f}" cy="{cy + 1 * k:.1f}" rx="{27 * k:.1f}" ry="{8 * k:.1f}" fill="{SHADE}"/><g transform="translate({cx:.1f} {cy:.1f}) scale({k})">')
        add(f'<path d="M6 -7L13.5 -7L20 -2.4Q20.6 .4 17 .4L6 .4Z" fill="#28232E" {st}/><path d="M2 -76L15.5 -77L16 -42L14 -6.6L5.6 -6.6L4.6 -42Z" fill="{trousers}" {st}/>'
            f'<path d="M-12 -4L-4.4 -4L2.4 1Q3 3.8 -.6 3.8L-12 3.8Z" fill="#28232E" {st}/><path d="M-15 -77L6 -75L1 -42L-4 -3.6L-12.4 -3.6L-13 -42Z" fill="{trousers}" {st}/>'
            f'<path d="M-5.6 -68L-7.6 -40L-8.2 -8M10.4 -68L10.6 -40L9.8 -10" fill="none" stroke="#5A5263" stroke-width=".9"/>')
        far = {"folder": "M13 -114L19 -95L13 -84", "mug": "M13 -114L18.5 -95L18 -77", "coin": "M13 -114L18.5 -95L18 -77", "lens": "M13 -114L18.5 -95L18 -77"}[hold]
        self.limb(far, lo, 7)
        if hold != "folder":
            self.hand(18, -72)
        add(f'<path d="M-4 -131L-4 -119L5.4 -119L5 -128Z" fill="#DBAA82" {st}/>'
            f'<path d="M-5 -122Q-15 -120 -17 -111L-15.6 -73Q0 -68.6 17 -74L15.6 -111Q14 -119 6.4 -122Z" fill="{coat}" {st}/>'
            f'<path d="M-3.6 -122.6L3 -97L7 -122.6Q2 -119 -3.6 -122.6Z" fill="#FCFAF6" {st}/>'
            f'<path d="M-4.6 -122.4L-9.4 -112.4L-5.6 -110L3 -94.6Z" fill="{hi}" {st}/><path d="M7 -122.4L11 -112.6L7.8 -110L3 -94.6Z" fill="{lo}" {st}/>'
            f'<path d="M3 -94.6L3.4 -71.4M-12.6 -85.6L-5 -84.4M8 -84.6L13.4 -86" fill="none" stroke="{INK}" stroke-width="1"/><circle cx=".6" cy="-88" r=".9" fill="{INK}"/>'
            f'<path d="M-6.6 -146Q-7.4 -133 -2.6 -129Q2 -125.4 6.4 -128.6Q8.8 -131 8.9 -135.4L11 -137.2L9 -140L8.8 -147Z" fill="{skin}" {st}/>'
            f'<path d="M-6.4 -134Q-11 -141 -8.6 -147.6Q-5 -154.6 3 -153.4Q11.4 -152.6 10.4 -144.4Q6 -143.6 3 -146.4Q.6 -143 -2.8 -143.4L-3.4 -138.4Q-6.4 -141 -6.6 -137Z" fill="#28232E"/>'
            f'<path d="M4.4 -141.4l3 -.4M4.6 -132.2q1.8 .8 3 -.4" fill="none" stroke="{INK}" stroke-width=".9" stroke-linecap="round"/>')
        if hold == "folder":
            add(f'<g transform="translate(1 -104) rotate(-6)"><path d="M0 0h8l2.6 3.4h15.4v25h-26z" fill="{TONES["green"][1]}" {st}/><path d="M7.4 16l3.8 3.8l7.4 -8.4" fill="none" stroke="#FCFAF6" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></g>')
            self.limb("M-12.6 -113L-17 -93L0 -83", coat)
            self.hand(5.4, -80.6)
        elif hold == "mug":
            self.limb("M-12.6 -113L-16.6 -93L4 -99", coat)
            add(f'<path d="M18 -106q6.4 0 5.6 4q-.8 4 -5.6 3.4" fill="none" stroke="{INK}" stroke-width="1.8"/><path d="M8.6 -109.4h9.6v11.4q-4.8 2.4 -9.6 0z" fill="#FCFAF6" {st}/>')
            self.hand(9, -101)
            add('<path d="M11.4 -113q-2.4 -3.4 0 -6t0 -6M15.8 -113q-2.4 -3.4 0 -6t0 -6" fill="none" stroke="#B5ABA9" stroke-width="1.3" stroke-linecap="round"/>')
        elif hold == "coin":
            self.limb("M-12.6 -113L-4 -96L18 -103", coat)
            add(f'<circle cx="29.4" cy="-108.4" r="7.4" fill="{TONES["gold"][0]}" {st}/><circle cx="29.4" cy="-108.4" r="4.4" fill="none" stroke="{TONES["gold"][2]}" stroke-width="1.2"/>')
            self.hand(23.4, -104.4)
        elif hold == "lens":
            self.limb("M-12.6 -113L-5 -95L15 -104", coat)
            add(f'<path d="M20.4 -105.6L28 -114" stroke="{INK}" stroke-width="4.6" stroke-linecap="round"/><path d="M20.4 -105.6L28 -114" stroke="{TONES["wood"][0]}" stroke-width="2.3" stroke-linecap="round"/>'
                f'<circle cx="34.4" cy="-121" r="9.4" fill="#DCE7EC" fill-opacity=".85" stroke="{INK}" stroke-width="3.6"/><circle cx="34.4" cy="-121" r="9.4" fill="none" stroke="{TONES["wood"][0]}" stroke-width="1.6"/><path d="M29.4 -122q.8 -4.4 5 -5" fill="none" stroke="#fff" stroke-width="1.5" stroke-linecap="round"/>')
            self.hand(20, -105)
        add("</g>")

    def save(self, name, pad=6):
        xs, ys = [a for a, _ in self.pts], [b for _, b in self.pts]
        x, y, w, h = min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{name}.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x:.0f} {y:.0f} {w:.0f} {h:.0f}" width="{w:.0f}" height="{h:.0f}" stroke-linejoin="round">'
                                         + GRAIN + '<g filter="url(#g)">' + "".join(self.o) + "</g></svg>\n", encoding="utf-8")


def scene_start():
    a = Art()
    a.plant(26, 24)
    z = a.desk(66, 26, 150, 74)
    a.monitor(74, 36, z)
    a.tray(164, 28, z, 48, ("plum", "blue", "manila"))
    a.keyboard(92, 66, z)
    a.papers(72, 80, z, 3, 26, 18)
    a.mug(154, 86, z, "white")
    a.person(58, 156, hold="folder")
    a.save("start")


def scene_quiet():
    a = Art()
    a.plant(26, 24)
    z = a.desk(66, 22, 124, 62)
    a.papers(74, 36, z, 2)
    a.book(82, 64, z)
    a.tray(128, 23, z, 54)
    a.person(58, 128, hold="mug")
    a.save("quiet")


def scene_dca():
    a = Art()
    a.shadow(38, 34, 98, 20)
    a.calendar(40, 24, 0, 100, 92, (0, 0))
    a.shadow(166, 16, 46, 130)
    a.coins(190, 34, 0, 9, 15)
    a.coins(184, 78, 0, 6, 15)
    a.coins(178, 122, 0, 3, 15)
    a.person(74, 122, hold="coin")
    a.save("dca")


def scene_alert():
    a = Art()
    a.plant(26, 24)
    z = a.desk(66, 22, 124, 62)
    a.papers(80, 40, z, 5, 36, 26)
    q = a.p(106, 44, z + 15)
    a.o.append(f'<path d="M{q[0]:.1f} {q[1]:.1f}v-32" stroke="{INK}" stroke-width="2" stroke-linecap="round"/><path d="M{q[0]:.1f} {q[1] - 32:.1f}l25 8l-25 9z" fill="{TONES["gold"][0]}" stroke="{INK}" stroke-width="1.25"/>')
    a.tray(128, 24, z, 56, ("plum", "blue", "green"))
    a.person(58, 130, hold="lens")
    a.save("alert")


def spots():
    a = Art()       # find
    a.tray(16, 10, 0, 60, ("plum", "green", "manila"))
    q = a.p(62, 60, 24)
    a.lens(q[0], q[1], 17)
    a.save("find", 5)
    a = Art()       # check
    a.shadow(12, 36, 70, 12)
    a.folder(14, 34, 0, 62, 58, "green", 0.08, paper=True)
    a.check([(31, 34, 28), (42, 34, 17), (60, 34, 40)], "#FCFAF6", 4.6)
    a.save("check", 4)
    a = Art()       # plan
    a.coins(24, 26, 0, 9, 13)
    a.coins(54, 34, 0, 5, 13, "copper")
    a.coins(70, 58, 0, 3, 13, "blue")
    a.save("plan", 4)
    a = Art()       # detailed view
    a.monitor(16, 22, 0, 86, 58)
    a.keyboard(34, 56, 0)
    a.save("pro", 4)


if __name__ == "__main__":
    for f in (scene_start, scene_quiet, scene_dca, scene_alert, spots):
        f()
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("*.svg"))))
