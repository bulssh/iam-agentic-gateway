"""Petite bibliothèque SVG pour des schémas sobres et homogènes (CR final).

Chaque schéma est décrit en coordonnées explicites : pas de placement automatique,
pour garder des figures lisibles une fois insérées dans Word.
"""
from html import escape

FONT = "Arial, Helvetica, sans-serif"
INK = "#1F2937"
MUTED = "#4B5563"
LINE = "#4B5563"

KINDS = {
    # fond, bordure, pointillé
    "ui": ("#E6EEF8", "#3B6EA8", None),
    "svc": ("#EEF1F5", "#5B6B82", None),
    "ia": ("#EFEAF7", "#6B4FA0", None),
    "data": ("#FBF3E4", "#A87A22", None),
    "hub": ("#E6F3EB", "#2F7D4F", None),
    "ext": ("#FFFFFF", "#6B7280", "5 4"),
    "human": ("#E6EEF8", "#3B6EA8", None),
    "ok": ("#E6F3EB", "#2F7D4F", None),
    "ko": ("#F9E7E7", "#A33A3A", None),
    "warn": ("#FFF6DC", "#B8912A", None),
    "plain": ("#FFFFFF", "#5B6B82", None),
    "note": ("#FFFBEA", "#C9A227", None),
}
GROUPS = {
    "band": ("#F8FAFC", "#A8B3C2", None),
    "sub": ("#FFFFFF", "#B6C0CD", None),
    "zone": ("#FFFFFF", "#8A94A3", "7 5"),
    "trust": ("#F3F8F4", "#2F7D4F", "8 5"),
    "untrust": ("#FCF3F3", "#A33A3A", "8 5"),
    "semi": ("#FFFAEE", "#B8912A", "8 5"),
}


def tw(s, size):
    """Largeur approximative d'un texte en Arial."""
    w = 0
    for ch in s:
        if ch in "il.,:;'|!ïî·()[]":
            w += 0.28
        elif ch in "mwMW@":
            w += 0.85
        elif ch.isupper():
            w += 0.67
        elif ch == " ":
            w += 0.28
        else:
            w += 0.53
    return w * size


class Box(dict):
    @property
    def cx(self):
        return self["x"] + self["w"] / 2

    @property
    def cy(self):
        return self["y"] + self["h"] / 2

    def t(self, dx=0):
        return (self.cx + dx, self["y"])

    def b(self, dx=0):
        return (self.cx + dx, self["y"] + self["h"])

    def l(self, dy=0):
        return (self["x"], self.cy + dy)

    def r(self, dy=0):
        return (self["x"] + self["w"], self.cy + dy)


class Diagram:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.back, self.mid, self.front = [], [], []

    # --- texte
    def text(self, x, y, s, size=13, anchor="middle", weight="normal", color=INK, italic=False, layer=None):
        st = ' font-style="italic"' if italic else ""
        (layer if layer is not None else self.front).append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
            f'fill="{color}" text-anchor="{anchor}"{st}>{escape(s)}</text>')

    def _block(self, b, title, lines, size, tsize, align="middle"):
        n = (1 if title else 0) + len(lines)
        lh = size * 1.32
        total = (tsize * 1.32 if title else 0) + len(lines) * lh
        y = b["y"] + (b["h"] - total) / 2 + (tsize if title else size) * 0.98
        x = b.cx if align == "middle" else b["x"] + 10
        if title:
            self.text(x, y, title, tsize, align, "bold")
            y += tsize * 1.32
        for ln in lines:
            italic = ln.startswith("_")
            self.text(x, y, ln.strip("_"), size, align, color=MUTED if italic else INK, italic=italic)
            y += lh

    # --- formes
    def box(self, x, y, w, h, title="", lines=(), kind="svc", size=12.5, tsize=13.5, rx=6, align="middle"):
        fill, stroke, dash = KINDS[kind]
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.mid.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
                        f'stroke="{stroke}" stroke-width="1.4"{d}/>')
        b = Box(x=x, y=y, w=w, h=h)
        self._block(b, title, list(lines), size, tsize, align)
        return b

    def pill(self, x, y, w, h, title="", lines=(), kind="ext", size=12.5, tsize=13.5):
        return self.box(x, y, w, h, title, lines, kind, size, tsize, rx=h / 2)

    def diamond(self, cx, cy, w, h, lines, kind="plain", size=12.5):
        fill, stroke, _ = KINDS[kind]
        pts = f"{cx},{cy - h / 2} {cx + w / 2},{cy} {cx},{cy + h / 2} {cx - w / 2},{cy}"
        self.mid.append(f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>')
        b = Box(x=cx - w / 2, y=cy - h / 2, w=w, h=h)
        self._block(b, "", lines, size, size)
        return b

    def cyl(self, x, y, w, h, title="", lines=(), kind="data", size=12, tsize=13.5):
        fill, stroke, dash = KINDS[kind]
        e = 9
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.mid.append(
            f'<path d="M{x},{y + e} A{w / 2},{e} 0 0 1 {x + w},{y + e} L{x + w},{y + h - e} '
            f'A{w / 2},{e} 0 0 1 {x},{y + h - e} Z" fill="{fill}" stroke="{stroke}" stroke-width="1.4"{d}/>')
        self.mid.append(f'<path d="M{x},{y + e} A{w / 2},{e} 0 0 0 {x + w},{y + e}" fill="none" '
                        f'stroke="{stroke}" stroke-width="1.4"/>')
        b = Box(x=x, y=y + e, w=w, h=h - e)
        self._block(b, title, list(lines), size, tsize)
        return Box(x=x, y=y, w=w, h=h)

    def group(self, x, y, w, h, label="", kind="band", size=12.5, rx=8, label_pos="tl", color=None):
        fill, stroke, dash = GROUPS[kind]
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.back.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
                         f'stroke="{stroke}" stroke-width="1.2"{d}/>')
        if label:
            c = color or (stroke if kind in ("trust", "untrust", "semi") else "#374151")
            if label_pos == "tl":
                self.text(x + 12, y + size + 7, label, size, "start", "bold", c, layer=self.back)
            elif label_pos == "tr":
                self.text(x + w - 12, y + size + 7, label, size, "end", "bold", c, layer=self.back)
            else:
                self.text(x + w / 2, y + size + 7, label, size, "middle", "bold", c, layer=self.back)
        return Box(x=x, y=y, w=w, h=h)

    # --- liens
    def arrow(self, pts, label=None, at=None, dashed=False, both=False, head=True, color=LINE,
              size=11.5, lpos=0.5, width=1.4):
        d = " ".join(("M" if i == 0 else "L") + f"{p[0]:.1f},{p[1]:.1f}" for i, p in enumerate(pts))
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        me = ' marker-end="url(#ah)"' if head else ""
        ms = ' marker-start="url(#ahs)"' if both else ""
        self.mid.insert(0, f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}"{dash}{me}{ms}/>')
        if label:
            if at is None:
                # milieu du plus long segment
                best = max(range(len(pts) - 1),
                           key=lambda i: abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1]))
                (x1, y1), (x2, y2) = pts[best], pts[best + 1]
                at = (x1 + (x2 - x1) * lpos, y1 + (y2 - y1) * lpos)
            self.label(at[0], at[1], label, size)

    def label(self, x, y, s, size=11.5, anchor="middle"):
        lines = s.split("\n")
        w = max(tw(l, size) for l in lines) + 8
        h = len(lines) * size * 1.25 + 4
        x0 = x - w / 2 if anchor == "middle" else (x - 4 if anchor == "start" else x - w + 4)
        self.front.append(f'<rect x="{x0:.1f}" y="{y - h / 2:.1f}" width="{w:.1f}" height="{h:.1f}" '
                          f'fill="#FFFFFF" fill-opacity="0.95" rx="3"/>')
        yy = y - h / 2 + size * 1.02 + 2
        for l in lines:
            self.text(x, yy, l, size, anchor, color=MUTED, italic=True)
            yy += size * 1.25

    def badge(self, x, y, n, r=10):
        self.front.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="#1F2937"/>')
        self.text(x, y + 4.3, str(n), 12, "middle", "bold", "#FFFFFF")

    def svg(self):
        defs = (
            '<defs>'
            f'<marker id="ah" viewBox="0 0 10 10" refX="9.5" refY="5" markerWidth="8" markerHeight="8" '
            f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{LINE}"/></marker>'
            f'<marker id="ahs" viewBox="0 0 10 10" refX="9.5" refY="5" markerWidth="8" markerHeight="8" '
            f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{LINE}"/></marker>'
            '</defs>')
        body = "\n".join(self.back + self.mid + self.front)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}">\n{defs}\n<rect width="100%" height="100%" fill="#FFFFFF"/>\n'
                f'{body}\n</svg>\n')


class Seq:
    """Diagramme de séquence simple, avec curseur vertical automatique."""

    def __init__(self, d, parts, top=14, head_h=50, w=122):
        self.d, self.x, self.top, self.head_h = d, {}, top, head_h
        for key, x, title, lines, kind in parts:
            self.x[key] = x
            d.box(x - w / 2, top, w, head_h, title, lines, kind=kind, size=11, tsize=12)
        self.cur = top + head_h + 10
        self.n = 0

    def gap(self, h):
        self.cur += h
        return self.cur

    def msg(self, a, b, label, dashed=False, num=True, size=11.5):
        d = self.d
        x1, x2 = self.x[a], self.x[b]
        if num:
            self.n += 1
            label = f"{self.n}. {label}"
        lines = label.split("\n")
        lh = size * 1.25
        if a == b:
            h = max(28, len(lines) * lh)
            y = self.cur + h / 2 + 4
            d.arrow([(x1, y - 8), (x1 + 34, y - 8), (x1 + 34, y + 8), (x1 + 2, y + 8)], dashed=dashed)
            yy = y + size * 0.36 - (len(lines) - 1) * lh / 2
            for ln in lines:
                d.text(x1 + 42, yy, ln, size, "start", color=INK)
                yy += lh
            self.cur = y + h / 2 + 8
            return y
        h = len(lines) * lh + 2
        y = self.cur + h + 6
        sgn = 1 if x2 > x1 else -1
        d.arrow([(x1, y), (x2 - sgn * 1, y)], dashed=dashed)
        mx = (x1 + x2) / 2
        w = max(tw(l, size) for l in lines) + 8
        d.front.append(f'<rect x="{mx - w / 2:.1f}" y="{y - 4 - h:.1f}" width="{w:.1f}" height="{h:.1f}" '
                       f'fill="#FFFFFF" fill-opacity="0.92" rx="2"/>')
        yy = y - 4 - h + size * 1.02
        for ln in lines:
            d.text(mx, yy, ln, size, "middle", color=INK)
            yy += lh
        self.cur = y + 8
        return y

    def frame(self, x1, y1, x2, y2, tag, guard="", splits=()):
        d = self.d
        d.back.append(f'<rect x="{x1}" y="{y1}" width="{x2 - x1}" height="{y2 - y1}" fill="none" '
                      f'stroke="#6B7280" stroke-width="1.2"/>')
        tw_ = tw(tag, 11.5) + 18
        d.back.append(f'<path d="M{x1},{y1} h{tw_} v14 l-8,8 H{x1} Z" fill="#EEF1F5" stroke="#6B7280" stroke-width="1.2"/>')
        d.text(x1 + 6, y1 + 15, tag, 11.5, "start", "bold", layer=d.back)
        if guard:
            d.text(x1 + tw_ + 8, y1 + 15, guard, 11.5, "start", color=MUTED, italic=True, layer=d.back)
        for y, g in splits:
            d.back.append(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="#6B7280" stroke-width="1.1" '
                          f'stroke-dasharray="6 4"/>')
            d.text(x1 + 8, y + 15, g, 11.5, "start", color=MUTED, italic=True, layer=d.back)

    def note(self, x1, x2, lines, kind="note"):
        h = len(lines) * 15.5 + 14
        b = self.d.box(x1, self.cur + 6, x2 - x1, h, "", lines, kind=kind, size=11.5)
        self.cur += h + 12
        return b

    def finish(self, extra=10):
        d = self.d
        d.h = int(self.cur + extra)
        for x in self.x.values():
            d.back.insert(0, f'<line x1="{x}" y1="{self.top + self.head_h}" x2="{x}" y2="{d.h - 6}" '
                             f'stroke="#9AA3AF" stroke-width="1.1" stroke-dasharray="4 4"/>')
        return d
