#!/usr/bin/env python3
"""Render the profile README cards (SVG) from GitHub contribution + repo data.

Inputs : data/contributions.json, data/repos.json, assets/hero-anime.jpg, assets/icons/*
Outputs: cards/*.svg and the corresponding alt text and image URLs in README.md

Each SVG includes its own colours, icons and fonts or system font fallbacks.
Cards are decorative summaries: links, achievements and a full plain-text
profile live in README.md as Markdown, so they stay readable, searchable and
reflow on mobile even if an image fails to load.
"""
import base64
import hashlib
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "cards"
ICONS = ROOT / "assets" / "icons"
README = ROOT / "README.md"
DATA = ROOT / "data" / "contributions.json"
REPOS = ROOT / "data" / "repos.json"
WINDOW = 365  # every card reports the same fixed 365-day window

# ── Theme: Desert Sand 60 / Olive Drab 30 / Signal Yellow 10 ─────────────────
OLIVE, YELLOW = "#3E4428", "#FFD21F"
INK, SOFT, MUTED, DIM = "#242419", "#363523", "#403C27", "#46422D"
CREAM = "#FFFAE9"  # text on olive
LINE, RAISED = "#BDA980", "#E8DBC2"
HEAT = ["#C8B28A", "#B0AC7B", "#878B5E", "#5B5E3C", "#FFD21F"]  # level 0..4

SANS = '-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Helvetica,Arial,sans-serif'
STYLE = (
    f"text{{font-family:{SANS}}}"
    "@keyframes breathe{0%,100%{opacity:.35}50%{opacity:.75}}"
    ".breathe{animation:breathe 4.5s ease-in-out 2}"
    "@keyframes grow{from{transform:scaleY(0)}to{transform:scaleY(1)}}"
    "@keyframes sweep{from{transform:scaleX(0)}to{transform:scaleX(1)}}"
    "@keyframes pop{from{opacity:0;transform:scale(.3)}to{opacity:1;transform:scale(1)}}"
    "@keyframes fade{from{opacity:0}to{opacity:1}}"
    ".grow{transform-box:fill-box;transform-origin:50% 100%;animation:grow .9s cubic-bezier(.2,.7,.2,1) both}"
    ".sweep{transform-box:fill-box;transform-origin:0 50%;animation:sweep .8s cubic-bezier(.2,.7,.2,1) both}"
    ".pop{transform-box:fill-box;transform-origin:50% 50%;animation:pop .45s ease-out both}"
    ".fade{animation:fade .5s ease-out both}"
    "@media(prefers-reduced-motion:reduce){*{animation:none!important}}"
)

DEFS = (
    '<linearGradient id="yellow" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFE266"/><stop offset="1" stop-color="#F5C500"/></linearGradient>'
    '<linearGradient id="panel" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#E7D8BB"/><stop offset="1" stop-color="#D2BA94"/></linearGradient>'
    '<linearGradient id="olive" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#535936"/><stop offset="1" stop-color="#424728"/></linearGradient>'
)

# Earthy language colors that sit well on the palette (still distinguishable).
LANG_COLORS = {
    "Python": "#5B5E3C", "JavaScript": "#E9B800", "TypeScript": "#4F6D8F", "HTML": "#B5532F",
    "CSS": "#8A6D3B", "Jupyter Notebook": "#C7842D", "Shell": "#7E8C54", "C": "#6B6F77",
    "C++": "#A44D5B", "Java": "#9A6A2F", "Dockerfile": "#5F7C8A", "Batchfile": "#A3A74B",
    "Mako": "#8C8470", "Other": "#A89F86",
}
FALLBACK_COLORS = ["#5B5E3C", "#E9B800", "#B5532F", "#8A6D3B", "#7E8C54", "#C7842D"]


# ── Small helpers ────────────────────────────────────────────────────────────
def svg(w, h, title, body):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label={quoteattr(title)}>'
        f"<title>{escape(title)}</title><defs>{DEFS}</defs><style>{STYLE}</style>{body}</svg>"
    )


def save(name, w, h, title, body):
    OUT.mkdir(exist_ok=True)
    (OUT / name).write_text(svg(w, h, title, body), encoding="utf-8")


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def t(x, y, s, size=16, fill=INK, w=400, anchor="start", mono=False, ls=0, op=None, extra="", fit=None):
    """Text node. `mono=True` marks small letter-spaced caps labels (rendered bold sans).

    `fit` pins the rendered width in px (measured with Inter). GitHub shows the SVG with whatever
    system font the viewer has, so text that other shapes are aligned to must not depend on it.
    """
    if fit:
        extra += f' textLength="{fit}" lengthAdjust="spacingAndGlyphs"'
    if mono:
        w = max(w, 600)
    a = f' text-anchor="{anchor}"' if anchor != "start" else ""
    l = f' letter-spacing="{ls}"' if ls else ""
    o = f' fill-opacity="{op}"' if op is not None else ""
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{w}" fill="{fill}"{a}{l}{o}{extra}>{escape(str(s))}</text>'


def tw(s, size, mono=False, bold=False):
    """Rough text width, good enough for laying out pills and chips."""
    if mono:
        return len(s) * size * 0.64
    narrow = set("iljtfI.,:;'| ")
    units = sum(0.64 if ch.isupper() else 0.62 if ch.isdigit() else 0.30 if ch in narrow else 0.56 for ch in s)
    return units * size * (1.05 if bold else 1)


def panel(w, h, r=24, x=0, y=0, glow=None, fill="url(#panel)", stroke=LINE, sheen=True):
    """Glossy rounded panel: gradient fill, hairline border, soft light sheen, optional colour glow."""
    out = f'<rect x="{x + .5}" y="{y + .5}" width="{w - 1}" height="{h - 1}" rx="{r}" fill="{fill}" stroke="{stroke}"/>'
    if sheen:
        out += (
            f'<defs><radialGradient id="sheen" cx="{x + w * .12}" cy="{y}" r="{w * .6}" gradientUnits="userSpaceOnUse">'
            '<stop offset="0" stop-color="#FFFFFF" stop-opacity=".34"/><stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/>'
            f'</radialGradient></defs><rect x="{x + 1}" y="{y + 1}" width="{w - 2}" height="{h - 2}" rx="{r}" fill="url(#sheen)"/>'
        )
    if glow:
        gx, gy, gr, color, op = glow
        out += (
            f'<defs><radialGradient id="glow" cx="{gx}" cy="{gy}" r="{gr}" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0" stop-color="{color}" stop-opacity="{op}"/><stop offset="1" stop-color="{color}" stop-opacity="0"/>'
            f'</radialGradient></defs><rect x="{x + 1}" y="{y + 1}" width="{w - 2}" height="{h - 2}" rx="{r}" fill="url(#glow)"/>'
        )
    return out


def _inner(raw):
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    raw = re.sub(r"<title>.*?</title>", "", raw, flags=re.S)
    return re.search(r"<svg[^>]*>(.*)</svg>", raw, re.S).group(1).strip()


def lucide(name, x, y, size, color, sw=2):
    """Stroke icon from assets/icons/lucide, drawn at (x, y) with the given size."""
    inner = _inner((ICONS / "lucide" / f"{name}.svg").read_text(encoding="utf-8"))
    return (
        f'<g transform="translate({x} {y}) scale({size / 24:.4f})" fill="none" stroke="{color}" '
        f'stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round">{inner}</g>'
    )


RECOLOR = {"c": {"#a9bacd": "#5C7391"}}  # logos whose original colours vanish on sand


def brand(name, x, y, size, fill=None):
    """Logo from assets/icons/brands. `fill` tints single-colour (Simple Icons) logos."""
    raw = (ICONS / "brands" / f"{name}.svg").read_text(encoding="utf-8")
    vb = [float(v) for v in re.search(r'viewBox="([\d.\s-]+)"', raw).group(1).split()]
    inner = _inner(raw)
    for old, new in RECOLOR.get(name, {}).items():
        inner = inner.replace(old, new)
    p = f"{name}-{x}-{y}-"  # distinguish embedded icon IDs without relying on render order
    inner = re.sub(r'id="([^"]+)"', lambda m: f'id="{p}{m.group(1)}"', inner)
    inner = re.sub(r"url\(#([^)]+)\)", lambda m: f"url(#{p}{m.group(1)})", inner)
    inner = re.sub(r'href="#([^"]+)"', lambda m: f'href="#{p}{m.group(1)}"', inner)
    f = f' fill="{fill}"' if fill else ""
    return f'<g transform="translate({x} {y}) scale({size / max(vb[2], vb[3]):.4f})"{f}>{inner}</g>'


def icon_tile(x, y, size, icon, glyph_size, fill="url(#olive)", glyph=YELLOW, r=None):
    """Olive rounded tile with a yellow glyph: the shared 'icon badge' used across cards."""
    r = r or size * 0.3
    pad = (size - glyph_size) / 2
    return (
        f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{r}" fill="{fill}"/>'
        + lucide(icon, round(x + pad, 1), round(y + pad, 1), glyph_size, glyph)
    )


def top_bar(x, y, w, h, r, fill, extra=""):
    """Bar with rounded top corners only."""
    r = min(r, h, w / 2)
    return (
        f'<path d="M{x} {y + h}V{y + r}Q{x} {y} {x + r} {y}H{x + w - r}Q{x + w} {y} {x + w} {y + r}V{y + h}Z" '
        f'fill="{fill}"{extra}/>'
    )


# ── Data ─────────────────────────────────────────────────────────────────────
def flatten(data):
    days = [d for week in data.get("weeks", []) for d in week.get("contributionDays", [])]
    return sorted(days, key=lambda d: d["date"])


def activity_stats(days):
    counts = {d["date"]: int(d.get("contributionCount", 0)) for d in days}
    active = {date.fromisoformat(k) for k, v in counts.items() if v > 0}
    # Anchor on the last day in the data, not the wall clock, so the result never depends on when
    # the card is rendered. The newest day may still be filling up, so an empty one doesn't break a streak.
    latest = date.fromisoformat(days[-1]["date"]) if days else date.today()
    cursor = latest if latest in active else latest - timedelta(days=1)
    current = 0
    while cursor in active:
        current += 1
        cursor -= timedelta(days=1)
    best = run = 0
    previous = None
    for day in sorted(active):
        run = run + 1 if previous and day == previous + timedelta(days=1) else 1
        best = max(best, run)
        previous = day
    busiest = max(days, key=lambda d: int(d.get("contributionCount", 0)), default={"date": "—", "contributionCount": 0})
    monthly = defaultdict(int)
    for d in days:
        monthly[d["date"][:7]] += int(d.get("contributionCount", 0))
    return counts, len(active), current, best, busiest, monthly


def level_fn(values):
    """GitHub-style quartile levels over the non-zero days (0 = none, 4 = most)."""
    nz = sorted(v for v in values if v > 0)
    if not nz:
        return lambda c: 0
    q = [nz[min(len(nz) - 1, int(len(nz) * p))] for p in (0.25, 0.5, 0.75)]
    return lambda c: 0 if c <= 0 else 1 if c <= q[0] else 2 if c <= q[1] else 3 if c <= q[2] else 4


# ── Cards ────────────────────────────────────────────────────────────────────
def render_hero(total, active, best):
    photo = ROOT / "assets" / "hero-anime.jpg"
    if not photo.exists():
        raise FileNotFoundError(f"Missing hero portrait image: {photo}")
    b64 = base64.b64encode(photo.read_bytes()).decode("ascii")
    W, H = 1200, 520
    px, py, ps = 836, 110, 300  # portrait

    chips, cx = "", 64
    for label in ("Full-stack", "Applied ML", "IoT"):
        w = tw(label, 17, bold=True) + 40
        chips += (
            f'<rect x="{cx}" y="309" width="{w:.0f}" height="42" rx="21" fill="{RAISED}" stroke="{LINE}"/>'
            + t(cx + w / 2, 336, label, 17, SOFT, 600, "middle")
        )
        cx += w + 12

    stats = ""
    for i, (value, label) in enumerate(((f"{total:,}", "CONTRIBUTIONS"), (str(active), "ACTIVE DAYS"), (f"{best}", "LONGEST STREAK"))):
        x = 64 + i * 232
        stats += t(x, 446, value, 40, INK, 800) + t(x, 474, label, 15, MUTED, 600, mono=True, ls=1.5)
    for x in (280, 512):
        stats += f'<path d="M{x} 418V478" stroke="{LINE}"/>'

    line2 = "to IV monitors."
    LINE1_W, LINE2_W, SUB_W = 453, 379, 509  # Inter widths at these sizes; see t(fit=...)
    hl_w = LINE2_W

    body = (
        f'<defs><clipPath id="hero-clip"><rect width="{W}" height="{H}" rx="28"/></clipPath>'
        f'<clipPath id="portrait-clip"><rect x="{px}" y="{py}" width="{ps}" height="{ps}" rx="26"/></clipPath>'
        f'<pattern id="dots" width="26" height="26" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1.1" fill="{OLIVE}" fill-opacity=".16"/></pattern>'
        f'<radialGradient id="g1" cx="1010" cy="150" r="340" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="{YELLOW}" stop-opacity=".55"/><stop offset="1" stop-color="{YELLOW}" stop-opacity="0"/></radialGradient>'
        f'<radialGradient id="g2" cx="120" cy="560" r="380" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="{OLIVE}" stop-opacity=".22"/><stop offset="1" stop-color="{OLIVE}" stop-opacity="0"/></radialGradient>'
        f'<radialGradient id="g3" cx="160" cy="20" r="520" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#FFFFFF" stop-opacity=".45"/><stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></radialGradient>'
        f'<filter id="blur" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="22"/></filter></defs>'
        f'<g clip-path="url(#hero-clip)"><rect width="{W}" height="{H}" fill="url(#panel)"/>'
        f'<rect width="{W}" height="{H}" fill="url(#dots)"/><rect width="{W}" height="{H}" fill="url(#g3)"/>'
        f'<rect width="{W}" height="{H}" fill="url(#g1)"/><rect width="{W}" height="{H}" fill="url(#g2)"/></g>'
        f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="28" fill="none" stroke="{LINE}"/>'
        f'<rect x="64" y="66" width="28" height="4" rx="2" fill="{OLIVE}"/>'
        + t(106, 76, "HITEN BORKAR  ·  NAGPUR, INDIA", 21, OLIVE, 700, ls=2.5)
        + t(64, 168, "From traffic maps", 52, INK, 800, fit=LINE1_W)
        + f'<rect x="58" y="206" width="{hl_w + 12:.0f}" height="26" rx="8" fill="{YELLOW}" fill-opacity=".9" class="sweep" style="animation-delay:.5s"/>'
        + t(64, 236, line2, 52, OLIVE, 800, fit=LINE2_W)
        + t(64, 292, "Computer Science · Ramdeobaba University ’28", 22, SOFT, 600, fit=SUB_W)
        + chips
        + f'<path d="M64 392H760" stroke="{LINE}"/>'
        + stats
        + f'<rect x="{px}" y="{py}" width="{ps}" height="{ps}" rx="26" fill="{YELLOW}" opacity=".6" filter="url(#blur)" class="breathe"/>'
        f'<rect x="{px - 5}" y="{py - 5}" width="{ps + 10}" height="{ps + 10}" rx="31" fill="none" stroke="{OLIVE}" stroke-width="3"/>'
        f'<image x="{px}" y="{py}" width="{ps}" height="{ps}" preserveAspectRatio="xMidYMid slice" clip-path="url(#portrait-clip)" xlink:href="data:image/jpeg;base64,{b64}"/>'
    )
    save("hero.svg", W, H, f"Hiten Borkar · Nagpur, India · Computer Science at Ramdeobaba University, 2028. From traffic maps to IV monitors. {total:,} contributions, {active} active days, longest streak of {best} days.", body)


def render_nav():
    items = [
        ("nav-portfolio.svg", "Portfolio", lambda x, y: lucide("globe", x, y, 24, YELLOW)),
        ("nav-linkedin.svg", "LinkedIn", lambda x, y: brand("linkedin", x, y, 24, YELLOW)),
        ("nav-leetcode.svg", "LeetCode", lambda x, y: brand("leetcode", x, y, 24, YELLOW)),
        ("nav-email.svg", "Email", lambda x, y: lucide("mail", x, y, 24, YELLOW)),
    ]
    for file, label, icon in items:
        start = 6.5 + (159 - (24 + 12 + tw(label, 18, bold=True))) / 2  # centre icon + label in the pill
        body = (
            f'<rect x="6.5" y="6.5" width="159" height="43" rx="21.5" fill="url(#olive)" stroke="#4A4D30"/>'
            + icon(round(start, 1), 16)
            + t(round(start + 36, 1), 34.5, label, 18, CREAM, 700)
        )
        save(file, 172, 56, label, body)


def render_tiles():
    # The three tiles mirror the palette itself: sand (main), olive (second), yellow (accent).
    tiles = [
        ("build.svg", "BUILD", "Software & systems", "01", "code-xml", dict(
            fill="url(#panel)", stroke=LINE, tile="url(#olive)", glyph=YELLOW, label=OLIVE, title=INK, foot=MUTED, arrow=OLIVE, num=DIM)),
        ("data.svg", "DATA", "ML & analytics", "02", "brain-circuit", dict(
            fill="url(#olive)", stroke="#4A4D30", tile=YELLOW, glyph=OLIVE, label=YELLOW, title=CREAM, foot="#F9F1D9", arrow=YELLOW, num="#F7F2CD")),
        ("explore.svg", "EXPLORE", "Ideas & research", "03", "compass", dict(
            fill="url(#yellow)", stroke="#D9AA00", tile="url(#olive)", glyph=YELLOW, label=OLIVE, title=INK, foot=SOFT, arrow=INK, num="#6B5000")),
    ]
    for file, label, subtitle, num, icon, c in tiles:
        body = (
            panel(380, 190, 22, 10, 10, fill=c["fill"], stroke=c["stroke"], sheen=c["fill"] != "url(#olive)")
            + icon_tile(34, 34, 52, icon, 28, fill=c["tile"], glyph=c["glyph"])
            + t(366, 76, num, 30, c["num"], 800, "end")
            + t(34, 120, label, 17, c["label"], 700, mono=True, ls=2.5)
            + t(34, 154, subtitle, 28, c["title"], 800)
            + t(34, 185, "View project", 18, c["foot"], 600)
            + lucide("arrow-up-right", 34 + tw("View project", 18, bold=True) + 6, 168, 20, c["arrow"])
        )
        save(file, 400, 210, f"{label} — {subtitle}", body)


def render_about():
    W, H = 1200, 300
    focus = [
        ("code-xml", "Full-stack applications", "React · FastAPI · Flask"),
        ("brain-circuit", "Data & machine learning", "Pandas · XGBoost · Plotly"),
        ("cpu", "Connected devices", "ESP32 · MQTT · Sensors"),
    ]
    body = (
        panel(W, H, 26, glow=(180, 40, 420, YELLOW, 0.22))
        + icon_tile(48, 36, 44, "graduation-cap", 24)
        + t(108, 66, "ABOUT", 16, OLIVE, 700, mono=True, ls=3)
        + t(48, 124, "Hi, I’m Hiten.", 40, INK, 800)
        + t(48, 168, "I study CS in Nagpur.", 40, OLIVE, 800)
        + t(48, 206, "I built a map to compare routes across my city at rush", 18, SOFT, 500)
        + t(48, 232, "hour. When I’m working with cricket data, I’m usually", 18, SOFT, 500)
        + t(48, 258, "trying to figure out what turns an IPL match.", 18, SOFT, 500)
        + f'<path d="M668 40V260" stroke="{LINE}"/>'
    )
    for i, (icon, title, sub) in enumerate(focus):
        y = 38 + i * 82
        body += (
            icon_tile(712, y, 56, icon, 30)
            + t(790, y + 25, title, 24, INK, 800)
            + t(790, y + 50, sub, 17, MUTED, 600)
        )
    save("about.svg", W, H, "I’m Hiten, a CS student in Nagpur. I work on city routing, IPL analytics and connected devices using React, FastAPI, Flask, pandas, XGBoost, Plotly, ESP32 and MQTT.", body)


def render_achievements():
    """Three tiles (sand / olive / yellow, the palette's 60-30-10) for the project and its two awards."""
    W, H = 1200, 392
    tile_w, gap, x0, y0, tile_h = 352, 24, 48, 112, 244
    tiles = [
        dict(icon="droplets", label="PROJECT", lines=[("Smart IV Drip", 28, 800, 184), ("Monitoring System", 28, 800, 264)],
             sub=[("ESP32 and MQTT send fluid-level", 257), ("readings to the nurses’ station", 232), ("and trigger alerts.", 136)],
             fill="url(#panel)", stroke=LINE, tile="url(#olive)", glyph=YELLOW, labelc=OLIVE, head=INK, subc=MUTED),
        dict(icon="trophy", label="2ND PLACE", lines=[("Hacksagon 2026", 28, 800, None)],
             big=("2nd place", 40, 800, 193, YELLOW), name=("Hacksagon 2026", 24, 700, 200), sub=[("ABV-IIITM", 84)],
             fill="url(#olive)", stroke="#4A4D30", tile=YELLOW, glyph=OLIVE, labelc=YELLOW, head=CREAM, subc="#F9F1D9"),
        dict(icon="medal", label="2ND RUNNER-UP", big=("2nd runner-up", 40, 800, 287, INK), name=("RCOEM TBI Ideathon", 24, 700, 243),
             sub=[("₹5,000 team prize", 149)],
             fill="url(#yellow)", stroke="#D9AA00", tile="url(#olive)", glyph=YELLOW, labelc=OLIVE, head=INK, subc=SOFT),
    ]
    body = (
        panel(W, H, 26, glow=(1100, 20, 420, YELLOW, 0.22))
        + icon_tile(48, 36, 44, "trophy", 24)
        + t(108, 66, "ACHIEVEMENTS", 16, OLIVE, 700, mono=True, ls=3)
        + f'<path d="M48 96H1152" stroke="{LINE}"/>'
    )
    for i, c in enumerate(tiles):
        x = x0 + i * (tile_w + gap)
        body += panel(tile_w, tile_h, 20, x, y0, fill=c["fill"], stroke=c["stroke"], sheen=c["fill"] != "url(#olive)")
        body += icon_tile(x + 24, y0 + 22, 48, c["icon"], 26, fill=c["tile"], glyph=c["glyph"])
        body += t(x + tile_w - 24, y0 + 53, c["label"], 14, c["labelc"], 700, "end", mono=True, ls=2)
        if "big" in c:
            text, size, wt, fit, color = c["big"]
            body += t(x + 24, y0 + 124, text, size, color, wt, fit=fit)
            text, size, wt, fit = c["name"]
            body += t(x + 24, y0 + 160, text, size, c["head"], wt, fit=fit)
            sy = y0 + 198
        else:
            for j, (text, size, wt, fit) in enumerate(c["lines"]):
                body += t(x + 24, y0 + 112 + j * 32, text, size, c["head"], wt, fit=fit)
            sy = y0 + 178
        for j, (text, fit) in enumerate(c["sub"]):
            size = 16 if len(c["sub"]) > 1 else 17
            body += t(x + 24, sy + j * 22, text, size, c["subc"], 500 if len(c["sub"]) > 1 else 600, fit=fit)
    save("achievements.svg", W, H,
         "Achievements: Smart IV Drip Monitoring System, built with an ESP32 and MQTT to send fluid-level readings to the nurses’ station and trigger alerts. "
         "2nd place at Hacksagon 2026 (ABV-IIITM). 2nd runner-up at the RCOEM TBI Ideathon, with a ₹5,000 team prize.", body)


def render_connect():
    W, H = 1200, 210
    email = "hitenborkar1406@gmail.com"
    pw = 24 + 24 + 12 + tw(email, 20, bold=True) + 48
    body = (
        panel(W, H, 26, fill="url(#olive)", stroke="#4A4D30", glow=(1050, 30, 420, YELLOW, 0.12), sheen=False)
        + t(48, 92, "Let’s work together.", 42, CREAM, 800)
        + t(48, 134, "I’m looking for a software engineering internship.", 20, "#F9F1D9", 500)
        + t(48, 176, "NAGPUR, INDIA  ·  CLASS OF 2028", 14, YELLOW, 700, mono=True, ls=2.5)
        + f'<rect x="{W - 48 - pw:.0f}" y="76" width="{pw:.0f}" height="58" rx="29" fill="url(#yellow)"/>'
        + lucide("mail", round(W - 48 - pw + 26), 93, 24, OLIVE)
        + t(round(W - 48 - pw + 62), 112, email, 20, INK, 800)
    )
    save("connect.svg", W, H, "Open to software engineering internships · Email Hiten Borkar", body)


def render_activity(total, days_count, active, current, best, busiest, monthly):
    W, H = 1200, 448
    keys = sorted(monthly)
    values = [monthly.get(k, 0) for k in keys]
    maximum = max(values) or 1
    peak = max(keys, key=monthly.get)
    peak_label = datetime.strptime(peak, "%Y-%m").strftime("%B %Y").upper()

    body = (
        '<defs><linearGradient id="bar" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7E8256"/><stop offset="1" stop-color="#5B5E3C"/></linearGradient>'
        '<linearGradient id="peak" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFE266"/><stop offset="1" stop-color="#F2BE00"/></linearGradient></defs>'
        + panel(W, H, 26, glow=(1000, 40, 420, YELLOW, 0.30))
        + lucide("trending-up", 48, 38, 22, OLIVE)
        + t(82, 55, f"GITHUB ACTIVITY · {days_count} DAYS", 16, MUTED, 700, ls=2.5)
        + t(48, 138, f"{total:,}", 72, INK, 800)
        + t(48 + tw(f"{total:,}", 72, bold=True) + 18, 138, "contributions", 28, OLIVE, 700)
        + t(48, 172, f"PEAK MONTH · {peak_label}" if total else "NO CONTRIBUTIONS IN THIS PERIOD", 15, MUTED, 600, ls=2)
    )
    base, top, x0, span = 376, 206, 48, 744
    for frac in (0, 0.5, 1):
        y = base - (base - top) * frac
        dash = "" if frac == 0 else ' stroke-dasharray="3 6"'
        body += f'<path d="M{x0} {y:.1f}H{x0 + span}" stroke="{LINE}"{dash}/>'
    slot = span / max(len(keys), 1)
    for i, (key, value) in enumerate(zip(keys, values)):
        bw = min(40, slot - 10)
        x = x0 + i * slot + (slot - bw) / 2
        h = (base - top) * value / maximum
        is_peak = key == peak and value > 0
        if h:
            body += top_bar(round(x, 1), round(base - h, 1), bw, round(h, 1), 9, "url(#peak)" if is_peak else "url(#bar)", f' class="grow" style="animation-delay:{i * 0.06:.2f}s"')
            body += t(round(x + bw / 2, 1), round(base - h - 10, 1), f"{value:,}", 18 if is_peak else 15, INK if is_peak else MUTED, 800 if is_peak else 600, "middle", extra=f' class="fade" style="animation-delay:{0.55 + i * 0.06:.2f}s"')
        month = datetime.strptime(key, "%Y-%m")
        body += t(round(x + bw / 2, 1), 402, month.strftime("%b"), 15, MUTED, 600, "middle")
        if i == 0 or month.month == 1:
            body += t(round(x + bw / 2, 1), 420, month.strftime("%Y"), 14, DIM, 600, "middle")

    busy_date = busiest.get("date", "—")
    try:
        busy_date = datetime.strptime(busy_date, "%Y-%m-%d").strftime("%d %b").upper()
    except (ValueError, TypeError):
        pass
    body += f'<path d="M834 44V{H - 44}" stroke="{LINE}"/>'
    blocks = [
        ("flame", str(best), " days", f"LONGEST STREAK · CURRENT {current}"),
        ("calendar-check", str(active), f" / {days_count}", "DAYS WITH A CONTRIBUTION"),
        ("zap", str(int(busiest.get("contributionCount", 0))), "", f"BUSIEST DAY · {busy_date}" if total else "DAILY CONTRIBUTIONS"),
    ]
    for i, (icon, value, unit, label) in enumerate(blocks):
        y = 52 + i * 128
        body += (
            icon_tile(872, y, 40, icon, 22)
            + t(930, y + 56, value, 54, INK, 800)
            + (t(930 + tw(value, 54, bold=True) + 10, y + 56, unit, 22, OLIVE, 700) if unit else "")
            + t(872, y + 88, label, 14, MUTED, 600, ls=0.8)
        )
    save("activity.svg", W, H, f"{total:,} contributions on {active} of {days_count} days. Longest streak of {best} days.", body)


def render_heatmap(days, total):
    W, H = 1200, 376
    if not days:
        return
    last = date.fromisoformat(days[-1]["date"])
    win_start = date.fromisoformat(days[0]["date"])
    first = win_start - timedelta(days=(win_start.weekday() + 1) % 7)  # back up to a Sunday
    counts = {d["date"]: int(d.get("contributionCount", 0)) for d in days}
    level = level_fn(list(counts.values()))
    peak_day = max(counts, key=counts.get) if total else None
    x0, y0, pitch, cell = 96, 166, 20, 17  # 53 columns end exactly at x=1153
    columns = ((last - first).days + 7) // 7

    body = (
        panel(W, H, 26, glow=(1200, -40, 300, YELLOW, 0.14))  # kept faint so yellow cells stay crisp
        + icon_tile(48, 38, 36, "calendar-days", 20)
        + t(98, 66, "Contribution calendar", 32, INK, 800)
        + t(48, 108, f"{win_start:%d %b %Y} – {last:%d %b %Y}".upper(), 15, MUTED, 700, ls=2)
        + t(1152, 70, f"{total:,}", 52, OLIVE, 800, "end")
        + t(1152, 104, "CONTRIBUTIONS", 15, MUTED, 700, "end", ls=2)
        + f'<path d="M48 126H1152" stroke="{LINE}"/>'
    )

    # month labels sit above the column that contains the 1st of each month
    marks = [(0, win_start)]
    for offset in range((last - first).days + 1):
        d = first + timedelta(days=offset)
        if d.day == 1 and offset >= 7:
            marks.append((offset // 7, d))
    shown = []
    for col, d in marks:
        if not shown or col - shown[-1][0] >= 3:
            shown.append((col, d))
    for col, d in shown:
        body += t(x0 + col * pitch, 154, d.strftime("%b"), 16, SOFT, 700)
    for row, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        body += t(48, y0 + row * pitch + 13, name, 15, MUTED, 600)

    peak_cell = None
    for col in range(columns):
        for row in range(7):
            day = first + timedelta(days=col * 7 + row)
            if day > last or day < win_start:
                continue
            key = day.isoformat()
            count = counts.get(key, 0)
            x, y = x0 + col * pitch, y0 + row * pitch
            label = f"{day.strftime('%A, %B %-d, %Y')}: {count} contribution{'' if count == 1 else 's'}"
            body += f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="4" fill="{HEAT[level(count)]}" class="pop" style="animation-delay:{0.1 + col * 0.012 + row * 0.008:.3f}s"><title>{escape(label)}</title></rect>'
            if key == peak_day and count > 0:
                peak_cell = (x, y)
    if peak_cell:
        body += f'<rect x="{peak_cell[0] - 2.5}" y="{peak_cell[1] - 2.5}" width="{cell + 5}" height="{cell + 5}" rx="6" fill="none" stroke="{INK}" stroke-width="2"/>'

    fy = 348
    if peak_day:
        pd = datetime.strptime(peak_day, "%Y-%m-%d").strftime("%d %b %Y").upper()
        body += (
            f'<rect x="48" y="{fy - 14}" width="17" height="17" rx="4" fill="{HEAT[level(counts[peak_day])]}" stroke="{INK}" stroke-width="2"/>'
            + t(76, fy, f"PEAK DAY · {pd} · {counts[peak_day]} CONTRIBUTIONS", 15, SOFT, 700, ls=1.5)
        )
    lx = 1152 - tw("More", 15, True) - 14 - (5 * pitch - 3)
    body += t(lx - 14, fy, "Less", 15, MUTED, 600, "end")
    for j, color in enumerate(HEAT):
        body += f'<rect x="{lx + j * pitch:.1f}" y="{fy - 14}" width="{cell}" height="{cell}" rx="4" fill="{color}"/>'
    body += t(1152, fy, "More", 15, MUTED, 600, "end")
    summary = f"{total:,} contributions from {win_start:%d %b %Y} to {last:%d %b %Y}."
    if peak_day:
        summary += f" Peak of {counts[peak_day]} on {pd}."
    save("heatmap.svg", W, H, summary, body)


def render_languages(repos):
    W = 1200
    totals = defaultdict(int)
    for repo in repos.values():
        for language, amount in repo.get("languages", {}).items():
            totals[language] += int(amount)
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    grand = sum(totals.values()) or 1
    shown = ranked[:7]
    rest = sum(v for _, v in ranked[7:])
    if rest:
        shown.append(("Other", rest))

    def color(i, name):
        return LANG_COLORS.get(name) or FALLBACK_COLORS[i % len(FALLBACK_COLORS)]

    H = 288
    body = (
        panel(W, H, 26, glow=(1100, 20, 400, YELLOW, 0.28))
        + lucide("code-xml", 48, 38, 22, OLIVE)
        + t(82, 55, "LANGUAGES · SELECTED REPOSITORIES", 16, MUTED, 700, ls=2.5)
        + t(48, 108, "Share of code by file size", 32, INK, 800)
        + t(1152, 108, str(len(totals)), 44, OLIVE, 800, "end")
        + t(1152, 132, "LANGUAGES DETECTED", 15, MUTED, 700, "end", ls=2)
    )
    if not shown:
        body += t(48, 190, "Language data will appear after the first repository sync.", 16, MUTED)
        save("languages.svg", W, H, "Programming language distribution", body)
        return

    bx, bw = 48, 1104
    body += f'<defs><clipPath id="bar-clip"><rect x="{bx}" y="150" width="{bw}" height="18" rx="9"/></clipPath></defs><g clip-path="url(#bar-clip)"><rect x="{bx}" y="150" width="{bw}" height="18" fill="{LINE}" fill-opacity=".6"/>'
    cursor = bx
    for i, (name, amount) in enumerate(shown):
        w = bw * amount / grand
        body += f'<rect x="{cursor:.2f}" y="150" width="{w:.2f}" height="18" fill="{color(i, name)}" class="sweep" style="animation-delay:{0.2 + i * 0.12:.2f}s"/>'
        cursor += w
    body += "</g>"

    col_w = bw / 4
    for i, (name, amount) in enumerate(shown):
        cx = bx + (i % 4) * col_w
        cy = 214 + (i // 4) * 40
        body += (
            f'<circle cx="{cx + 7:.1f}" cy="{cy - 5}" r="6" fill="{color(i, name)}"/>'
            + t(round(cx + 22, 1), cy, name, 18, INK, 600)
            + t(round(cx + col_w - 28, 1), cy, f"{100 * amount / grand:.1f}%", 17, MUTED, 600, "end")
        )
    summary = ", ".join(f"{name} {100 * amount / grand:.1f}%" for name, amount in shown)
    save("languages.svg", W, H, f"Share by code size — {summary}", body)


def render_repo_cards(repos):
    items = [
        ("repo-traffic.svg", "SMART_TRAFFIC_MANAGEMENT_SYSTEM", "Smart Traffic Management", "Compare routes and congestion across Nagpur.", "React · FastAPI · XGBoost · Leaflet"),
        ("repo-ipl.svg", "IPL_CRUNCH", "IPL Crunch ’26", "How do early wickets affect an IPL team’s chances?", "Python · Pandas · Plotly · SciPy"),
        ("repo-blindspot.svg", "PROMPTWARS", "The Blind Spot", "A prototype that prompts you to question assumptions.", "JavaScript · HTML · CSS"),
        ("repo-rental.svg", "VEHICLE-RENTAL-SYSTEM", "Vehicle Rental System", "Prevent overlapping bookings and handle cancellations.", "Python · Flask · SQLite · pytest"),
    ]
    for i, (file, key, title, desc, stack) in enumerate(items, 1):
        data = repos.get(key, {})
        stars, forks = int(data.get("stargazers_count", 0)), int(data.get("forks_count", 0))
        try:
            updated = datetime.fromisoformat(data.get("updated_at", "").replace("Z", "+00:00")).strftime("%b %Y")
        except (ValueError, TypeError, AttributeError):
            updated = "—"
        ox, oy = 10, 10  # card origin inside the canvas (the margin is the gap between cards)
        body = (
            panel(580, 216, 22, ox, oy, glow=(ox + 560, oy + 10, 280, YELLOW, 0.30))
            + icon_tile(ox + 24, oy + 22, 46, "folder-git-2", 24)
            + t(ox + 556, oy + 52, f"FEATURED · {i:02d}", 15, DIM, 700, "end", ls=2)
            + t(ox + 24, oy + 104, title, 28, INK, 800)
            + t(ox + 24, oy + 130, desc, 16, MUTED, 500)
        )
        cx = ox + 24
        for tech in stack.split(" · "):
            w = tw(tech, 14, bold=True) + 26
            body += (
                f'<rect x="{cx:.0f}" y="{oy + 146}" width="{w:.0f}" height="28" rx="14" fill="{RAISED}" stroke="{LINE}"/>'
                + t(round(cx + w / 2), oy + 165, tech, 14, SOFT, 700, "middle")
            )
            cx += w + 8
        fy = oy + 200
        sx = ox + 24
        body += lucide("star", sx, fy - 14, 16, OLIVE) + t(sx + 22, fy, stars, 16, INK, 700)
        fx = sx + 22 + tw(str(stars), 16, True) + 22
        body += lucide("git-fork", fx, fy - 14, 16, OLIVE) + t(fx + 22, fy, forks, 16, INK, 700)
        ux = fx + 22 + tw(str(forks), 16, True) + 22
        body += lucide("clock", ux, fy - 14, 16, MUTED) + t(ux + 22, fy, f"Updated {updated}", 16, MUTED, 500)
        save(file, 600, 236, f"{title} — {desc} {stack}", body)


SKILL_GROUPS = [
    ("LANGUAGES", "code-xml", [
        ("C", "brand", "c"), ("C++", "brand", "cplusplus"), ("Python", "brand", "python"),
        ("Java", "brand", "java"), ("JavaScript", "brand", "javascript"),
    ]),
    ("WEB & BACKEND", "monitor", [
        ("HTML5", "brand", "html5"), ("CSS3", "brand", "css3"), ("React", "brand", "react"),
        ("FastAPI", "brand", "fastapi"), ("Flask", "brand", "flask"), ("Leaflet", "mono", "leaflet"),
    ]),
    ("ML & DATA", "brain-circuit", [
        ("Pandas", "brand", "pandas"), ("NumPy", "brand", "numpy"), ("SciPy", "mono", "scipy"),
        ("XGBoost", "lucide", "trending-up"), ("Plotly", "brand", "plotly"), ("Matplotlib", "brand", "matplotlib"),
    ]),
    ("IOT & EMBEDDED", "cpu", [("ESP32", "mono", "espressif"), ("MQTT", "mono", "mqtt")]),
    ("DATABASES", "database", [("SQL", "lucide", "table-properties"), ("SQLite", "brand", "sqlite"), ("DBMS", "lucide", "database")]),
    ("CS FUNDAMENTALS", "graduation-cap", [
        ("DSA", "lucide", "binary"), ("OOP", "lucide", "boxes"),
        ("Operating Systems", "lucide", "cpu"), ("Computer Networks", "lucide", "network"),
    ]),
    ("DESIGN & TOOLS", "wrench", [
        ("UML", "lucide", "shapes"), ("OOD", "lucide", "component"), ("GoF Design Patterns", "lucide", "puzzle"),
        ("Git", "brand", "git"), ("GitHub", "mono", "github"), ("Linux", "mono", "linux"), ("VS Code", "brand", "vscode"),
    ]),
    ("CLOUD", "cloud", [
        ("Google Cloud", "brand", "googlecloud"), ("Compute Engine", "lucide", "server"),
        ("Cloud Storage", "lucide", "hard-drive"), ("VPC", "lucide", "shield"), ("Cloud Shell", "lucide", "terminal"),
    ]),
]


def render_skills():
    W, pad, cols, gap = 1200, 48, 4, 28
    col_w = (W - 2 * pad - gap * (cols - 1)) / cols
    chip_h, chip_gap = 46, 10
    layouts = []
    for title, icon, skills in SKILL_GROUPS:
        x, y, row = 0.0, 0.0, []
        for label, kind, name in skills:
            w = 16 + 22 + 10 + tw(label, 17, bold=True) + 18
            if x and x + w > col_w:
                x, y = 0.0, y + chip_h + chip_gap
            row.append((x, y, w, label, kind, name))
            x += w + chip_gap
        layouts.append((title, icon, row, y + chip_h))

    row_heights = []
    for r in range(0, len(layouts), cols):
        row_heights.append(44 + max(h for *_, h in layouts[r:r + cols]))
    top, between = 40, 34
    H = top + sum(row_heights) + between * (len(row_heights) - 1) + 34

    body = panel(W, H, 26, glow=(1100, 30, 420, YELLOW, 0.26))
    y_cursor = top
    for ri, r in enumerate(range(0, len(layouts), cols)):
        for ci, (title, icon, chips, _) in enumerate(layouts[r:r + cols]):
            gx = pad + ci * (col_w + gap)
            body += lucide(icon, gx, y_cursor - 2, 20, OLIVE) + t(gx + 30, y_cursor + 14, title, 16, OLIVE, 800, ls=2.5)
            body += f'<path d="M{gx:.0f} {y_cursor + 30}H{gx + col_w:.0f}" stroke="{LINE}"/>'
            for (cx, cy, w, label, kind, name) in chips:
                x, y = gx + cx, y_cursor + 44 + cy
                body += f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{chip_h}" rx="12" fill="{RAISED}" stroke="{LINE}"/>'
                ix, iy = x + 14, y + (chip_h - 22) / 2
                if kind == "brand":
                    body += brand(name, round(ix, 1), round(iy, 1), 22)
                elif kind == "mono":
                    body += brand(name, round(ix, 1), round(iy, 1), 22, INK)
                else:
                    body += lucide(name, round(ix, 1), round(iy, 1), 22, OLIVE)
                body += t(round(x + 14 + 22 + 10, 1), round(y + chip_h / 2 + 6, 1), label, 17, INK, 700)
        y_cursor += row_heights[ri] + between
        if ri < len(row_heights) - 1:
            body += f'<path d="M{pad} {y_cursor - between / 2:.0f}H{W - pad}" stroke="{LINE}" stroke-dasharray="2 6"/>'
    labels = [label for _, _, skills in SKILL_GROUPS for label, _, _ in skills]
    save("skills.svg", W, int(H), "Technical skills including " + ", ".join(labels), body)


def refresh_readme_cards():
    """Keep the cache key and text alternative in sync with each rendered card."""
    if not README.exists():
        return

    def update_card(match):
        card = (OUT / match["file"]).read_bytes()
        digest = hashlib.sha256(card).hexdigest()[:12]
        tag = re.sub(r"\?v=[\w-]+", f"?v={digest}", match.group())
        title = ElementTree.fromstring(card).attrib["aria-label"]
        return re.sub(r'alt="[^"]*"', lambda _: "alt=" + quoteattr(title), tag)

    text = README.read_text(encoding="utf-8")
    new = re.sub(r'<img [^>]*src="[^"]*/cards/(?P<file>[\w-]+\.svg)\?v=[\w-]+"[^>]*>', update_card, text)
    if new != text:
        README.write_text(new, encoding="utf-8")


def main():
    contrib = read_json(DATA, {"total": 0, "weeks": []})
    days = flatten(contrib)[-WINDOW:]
    if not days:
        raise ValueError("No contribution calendar found. Keeping the previous cards.")
    counts, active, current, best, busiest, monthly = activity_stats(days)
    total = sum(counts.values())  # always equals the sum of the days shown
    repos = read_json(REPOS, {})

    render_hero(total, active, best)
    render_nav()
    render_about()
    render_tiles()
    render_repo_cards(repos)
    render_connect()
    render_achievements()
    render_activity(total, len(days), active, current, best, busiest, monthly)
    render_heatmap(days, total)
    render_languages(repos)
    render_skills()

    refresh_readme_cards()
    print(f"Rendered profile cards: {len(days)} contribution days, {total} contributions, {len(repos)} repositories.")


if __name__ == "__main__":
    main()
