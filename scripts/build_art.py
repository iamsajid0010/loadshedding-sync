#!/usr/bin/env python3
"""Builds the original vector backgrounds (no photos, no third-party art) into frontend/src/assets/.

    python scripts/build_art.py

Outputs four small SVGs of the same scene:
    background-dusk.svg    full night/dusk scene (splash + dashboard header, dark theme)
    background-dark.svg    simplified, darker variant for content pages (dark theme)
    background-day.svg     bright daytime version of the full scene (light theme)
    background-light.svg   simplified pale variant for content pages (light theme)
All shapes are drawn by the code below; stars use a fixed seed so output is reproducible.
"""
from __future__ import annotations

import random
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "frontend" / "src" / "assets"
W, H = 1200, 800
HORIZON = 470

PALETTES = {
    "dusk": dict(sky=["#070d22", "#13224d", "#5b3563", "#d9703f", "#ffb35c"], stars=True, lit=True, moon=True,
                 hills="#1c2347", field1="#16213f", field2="#0f1a33", field3="#0a1226", river=("#f08a3c", "#5a3a5e"),
                 metal="#0a0f22", metal2="#141b38", roof="#1a2244", wall="#222b52", smoke="#8c7aa0", glow="#ffd35a",
                 tree="#0c1330"),
    "dark": dict(sky=["#060b1c", "#0b1736", "#142049", "#1d2a56", "#26346a"], stars=True, lit=True, moon=False,
                 hills="#101834", field1="#0e1630", field2="#0a1226", field3="#070d1d", river=("#2c3d73", "#15204a"),
                 metal="#070b1a", metal2="#0d1430", roof="#121a38", wall="#161f42", smoke="#4a5580", glow="#e8b84a",
                 tree="#080e22"),
    "day": dict(sky=["#5db6ee", "#8fd0f4", "#c7e8f7", "#ffe9b8", "#ffd58a"], stars=False, lit=False, moon=False,
                hills="#78b7a0", field1="#6fb25a", field2="#4f9a47", field3="#3d8338", river=("#bfe6f5", "#6fb6dc"),
                metal="#44505f", metal2="#5b6877", roof="#9aa4ad", wall="#e8d9bd", smoke="#d7dde3", glow="#fff2b0",
                tree="#2f6a35"),
    "light": dict(sky=["#cfe9f8", "#def1fa", "#eaf6fa", "#fff3d6", "#ffe9bd"], stars=False, lit=False, moon=False,
                  hills="#bfdccd", field1="#b4d9a6", field2="#a2cf95", field3="#93c386", river=("#e6f5fb", "#bfe0f0"),
                  metal="#8794a3", metal2="#9eaab7", roof="#b9c1c8", wall="#f1e7d2", smoke="#eef1f4", glow="#fff2b0",
                  tree="#8fbf8a"),
}


def tower(x: float, base: float, h: float, w: float, col: str) -> tuple[str, list[tuple[float, float]]]:
    """Lattice transmission tower. Returns (svg, wire attachment points [left, top, right])."""
    top = base - h
    t = w * 0.09
    parts = [f'<path d="M{x - w / 2:.1f} {base:.1f}L{x - t:.1f} {top:.1f}M{x + w / 2:.1f} {base:.1f}L{x + t:.1f} {top:.1f}" />']
    n = 6
    d = []
    for i in range(n):
        y0, y1 = base - h * i / n, base - h * (i + 1) / n
        wl0, wl1 = w / 2 - (w / 2 - t) * i / n, w / 2 - (w / 2 - t) * (i + 1) / n
        d.append(f"M{x - wl0:.1f} {y0:.1f}L{x + wl1:.1f} {y1:.1f}M{x + wl0:.1f} {y0:.1f}L{x - wl1:.1f} {y1:.1f}")
        d.append(f"M{x - wl1:.1f} {y1:.1f}H{x + wl1:.1f}")
    parts.append(f'<path d="{"".join(d)}" />')
    a1, a2 = base - h * 0.9, base - h * 0.72
    arm1, arm2 = w * 1.25, w * 0.95
    parts.append(f'<path d="M{x - arm1:.1f} {a1:.1f}H{x + arm1:.1f}M{x - arm2:.1f} {a2:.1f}H{x + arm2:.1f}'
                 f'M{x - arm1:.1f} {a1:.1f}L{x:.1f} {top:.1f}L{x + arm1:.1f} {a1:.1f}" />')
    svg = f'<g stroke="{col}" stroke-width="{max(1.2, w * 0.045):.1f}" fill="none" stroke-linecap="round">{"".join(parts)}</g>'
    return svg, [(x - arm1, a1), (x, top), (x + arm1, a1), (x - arm2, a2), (x + arm2, a2)]


def wires(pts_a: list, pts_b: list, sag: float, col: str, width: float) -> str:
    d = []
    for (ax, ay), (bx, by) in zip(pts_a, pts_b):
        d.append(f"M{ax:.1f} {ay:.1f}Q{(ax + bx) / 2:.1f} {(ay + by) / 2 + sag:.1f} {bx:.1f} {by:.1f}")
    return f'<path d="{"".join(d)}" stroke="{col}" stroke-width="{width:.1f}" fill="none" />'


def window(x: float, y: float, w: float, h: float, p: dict, on: bool) -> str:
    if on and p["lit"]:
        return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{p["glow"]}" />'
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{p["metal2"]}" opacity=".55" />'


def factory(x: float, base: float, s: float, p: dict, detail: bool) -> str:
    o = [f'<g transform="translate({x} {base}) scale({s})">']
    o.append(f'<rect x="0" y="-46" width="96" height="46" fill="{p["wall"]}" />')
    o.append(f'<path d="M0 -46L0 -62L24 -50L24 -62L48 -50L48 -62L72 -50L72 -62L96 -50L96 -46Z" fill="{p["roof"]}" />')
    o.append(f'<rect x="104" y="-92" width="14" height="92" fill="{p["roof"]}" /><rect x="101" y="-96" width="20" height="6" fill="{p["metal2"]}" />')
    if detail:
        o.append(f'<ellipse cx="116" cy="-112" rx="14" ry="8" fill="{p["smoke"]}" opacity=".35" />'
                 f'<ellipse cx="128" cy="-130" rx="20" ry="10" fill="{p["smoke"]}" opacity=".22" />')
    for i in range(4):
        o.append(window(9 + i * 22, -32, 12, 12, p, i != 2))
    o.append(f'<rect x="38" y="-20" width="20" height="20" fill="{p["metal"]}" opacity=".7" />')
    o.append("</g>")
    return "".join(o)


def poultry(x: float, base: float, s: float, p: dict) -> str:
    o = [f'<g transform="translate({x} {base}) scale({s})">']
    o.append(f'<rect x="0" y="-26" width="120" height="26" fill="{p["wall"]}" />')
    o.append(f'<path d="M-6 -26L60 -46L126 -26Z" fill="{p["roof"]}" />')
    o.append(f'<rect x="52" y="-52" width="16" height="8" fill="{p["metal2"]}" />')
    for i in range(6):
        o.append(window(8 + i * 18, -18, 11, 5, p, i not in (1, 4)))
    o.append("</g>")
    return "".join(o)


def house(x: float, base: float, s: float, p: dict, lit: bool, tin: bool = True) -> str:
    o = [f'<g transform="translate({x} {base}) scale({s})">']
    o.append(f'<rect x="0" y="-22" width="42" height="22" fill="{p["wall"]}" />')
    o.append(f'<path d="M-5 -22L8 -38H34L47 -22Z" fill="{p["roof"]}" />')
    o.append(window(8, -16, 9, 9, p, lit))
    o.append(f'<rect x="26" y="-15" width="8" height="15" fill="{p["metal"]}" opacity=".6" />')
    o.append("</g>")
    return "".join(o)


def palm(x: float, base: float, s: float, col: str) -> str:
    return (f'<g transform="translate({x} {base}) scale({s})" fill="{col}" stroke="{col}">'
            f'<path d="M0 0Q3 -30 -2 -58" stroke-width="3" fill="none" />'
            f'<path d="M-2 -58Q-20 -64 -30 -52M-2 -58Q14 -68 28 -54M-2 -58Q-8 -76 -20 -78M-2 -58Q8 -78 20 -80M-2 -58Q-2 -72 0 -84" '
            f'stroke-width="2.4" fill="none" /></g>')


def substation(x: float, base: float, s: float, p: dict) -> str:
    o = [f'<g transform="translate({x} {base}) scale({s})" stroke="{p["metal"]}" fill="none" stroke-width="2">']
    o.append('<path d="M0 0V-34M40 0V-34M80 0V-34M0 -34H80M0 -26H80M10 -34V-44M30 -34V-44M50 -34V-44M70 -34V-44"/>')
    o.append(f'<rect x="92" y="-18" width="26" height="18" fill="{p["roof"]}" stroke="none"/>')
    o.append(f'<rect x="97" y="-13" width="7" height="7" fill="{p["glow"] if p["lit"] else p["metal2"]}" stroke="none"/>')
    o.append("</g>")
    return "".join(o)


def build(name: str, p: dict, detail: bool) -> str:
    rnd = random.Random(7)
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" preserveAspectRatio="xMidYMax slice" aria-hidden="true" focusable="false">']
    stops = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in zip((0, 0.3, 0.55, 0.8, 1), p["sky"]))
    s.append(f'<defs><linearGradient id="sky" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="{HORIZON + 10}">{stops}</linearGradient><mask id="cres"><rect width="{W}" height="{H}" fill="#fff"/><circle cx="944" cy="143" r="27" fill="#000"/></mask>'
             f'<linearGradient id="riv" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{p["river"][0]}"/>'
             f'<stop offset="1" stop-color="{p["river"][1]}"/></linearGradient></defs>')
    s.append(f'<rect width="{W}" height="{H}" fill="url(#sky)"/>')
    if p["stars"]:
        n = 90 if detail else 45
        for _ in range(n):
            x, y = rnd.uniform(0, W), rnd.uniform(0, HORIZON - 120)
            r = rnd.choice((0.8, 1.0, 1.3, 1.7))
            s.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r}" fill="#fff" opacity="{rnd.uniform(0.35, 0.9):.2f}"/>')
    if p["moon"]:
        s.append('<circle cx="930" cy="150" r="30" fill="#f4ecd0" opacity=".85" mask="url(#cres)"/>')
    if not p["stars"] and detail:  # daytime: sun + soft clouds
        s.append('<circle cx="930" cy="150" r="46" fill="#fff6c9" opacity=".9"/>')
        for cx, cy, sc in ((220, 130, 1.0), (560, 90, 0.8), (1010, 250, 0.7)):
            s.append(f'<g fill="#fff" opacity=".8" transform="translate({cx} {cy}) scale({sc})"><ellipse cx="0" cy="0" rx="70" ry="18"/>'
                     f'<ellipse cx="-28" cy="-12" rx="34" ry="16"/><ellipse cx="22" cy="-16" rx="40" ry="20"/></g>')
    # distant hills + tree line
    s.append(f'<path d="M0 {HORIZON}C150 {HORIZON - 36} 300 {HORIZON - 12} 470 {HORIZON - 26}S800 {HORIZON - 8} 1200 {HORIZON - 30}V{HORIZON + 30}H0Z" fill="{p["hills"]}"/>')
    # rice fields: banded perspective
    s.append(f'<rect y="{HORIZON}" width="{W}" height="{H - HORIZON}" fill="{p["field1"]}"/>')
    s.append(f'<path d="M0 {HORIZON + 60}C300 {HORIZON + 40} 700 {HORIZON + 80} 1200 {HORIZON + 50}V{H}H0Z" fill="{p["field2"]}"/>')
    s.append(f'<path d="M0 {HORIZON + 170}C260 {HORIZON + 140} 640 {HORIZON + 200} 1200 {HORIZON + 160}V{H}H0Z" fill="{p["field3"]}"/>')
    # river (winding, widening toward the viewer)
    s.append(f'<path d="M520 {HORIZON + 2}C560 {HORIZON + 40} 470 {HORIZON + 70} 540 {HORIZON + 110}C610 {HORIZON + 150} 430 {HORIZON + 200} 470 {HORIZON + 330}'
             f'L700 {HORIZON + 330}C650 {HORIZON + 200} 760 {HORIZON + 150} 640 {HORIZON + 105}C580 {HORIZON + 70} 640 {HORIZON + 38} 560 {HORIZON + 2}Z" '
             f'fill="url(#riv)" opacity=".85"/>')
    if detail:  # paddy row lines
        for i in range(7):
            y = HORIZON + 24 + i * 22 + i * i * 2
            s.append(f'<path d="M0 {y}Q300 {y - 6} 600 {y}T1200 {y}" stroke="{p["field3"]}" stroke-width="1" fill="none" opacity=".45"/>')
    # distant village + trees (left) and factory/farm (right of river)
    base_far = HORIZON + 6
    if detail:
        for i, hx in enumerate((60, 118, 176, 236)):
            s.append(house(hx, base_far + (i % 2) * 6, 0.9, p, i != 1))
        for tx in (30, 100, 210, 290):
            s.append(palm(tx, base_far + 4, 0.7, p["tree"]))
        s.append(substation(960, base_far + 14, 0.9, p))
    s.append(factory(760, HORIZON + 34, 1.15, p, detail))
    s.append(poultry(930, HORIZON + 60, 1.05, p))
    # mid-ground village (tin roofs)
    mids = ((70, HORIZON + 130), (150, HORIZON + 122), (232, HORIZON + 134)) if detail else ((90, HORIZON + 128), (210, HORIZON + 130))
    for i, (hx, by) in enumerate(mids):
        s.append(house(hx, by, 1.5, p, i != 1))
    if detail:
        s.append(palm(30, HORIZON + 140, 1.4, p["tree"]))
        s.append(palm(320, HORIZON + 136, 1.2, p["tree"]))
    # transmission line: towers shrink toward the horizon, wires sag between them
    specs = [(110, HORIZON + 205, 330, 78), (400, HORIZON + 160, 250, 60), (650, HORIZON + 130, 190, 46), (850, HORIZON + 108, 142, 34), (1010, HORIZON + 92, 108, 26)]
    towers = [tower(x, b, h, w, p["metal"]) for x, b, h, w in specs]
    for tsvg, _ in towers:
        s.append(tsvg)
    for (_, a), (_, b), (x, bb, h, w) in zip(towers, towers[1:], specs):
        s.append(wires(a, b, 24 + h * 0.06, p["metal"], max(1.0, w * 0.025)))
    # reeds in foreground
    if detail:
        for _ in range(26):
            x = rnd.uniform(0, W)
            y = H
            hgt = rnd.uniform(40, 90)
            s.append(f'<path d="M{x:.0f} {y}Q{x + rnd.uniform(-10, 10):.0f} {y - hgt / 2:.0f} {x + rnd.uniform(-16, 16):.0f} {y - hgt:.0f}" '
                     f'stroke="{p["tree"]}" stroke-width="2" fill="none" opacity=".8"/>')
    s.append("</svg>")
    return "".join(s)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, detail in (("dusk", True), ("dark", False), ("day", True), ("light", False)):
        svg = build(name, PALETTES[name], detail)
        (OUT / f"background-{name}.svg").write_text(svg, encoding="utf-8")
        print(f"background-{name}.svg  {len(svg.encode()) / 1024:.1f} KB")


if __name__ == "__main__":
    main()
