#!/usr/bin/env python3
"""Draws the architecture diagrams (SVG + PNG) straight from code.

    uv run python docs/architecture/draw.py

Style: solid boxes with white text for services, light boxes for our code, dashed boxes for
external APIs, dashed arrows with a pill label, and one color per flow. The PNG comes from
headless Chrome (2x, so it stays sharp on GitHub).

Brands: Simple Icons (CC0, https://simpleicons.org), in brands.json.
Line icons: Lucide style (ISC, https://lucide.dev).
"""

import html
import itertools
import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
BRANDS: dict[str, str] = json.loads((HERE / "brands.json").read_text())
LINE_ICONS: dict[str, str] = {
    "chat": '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22z"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    "layers": '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5"/>'
    '<path d="m2 12 10 5 10-5"/>',
    "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
    '<path d="M14 2v6h6M8 13h8M8 17h5"/>',
    "lock": '<rect width="18" height="11" x="3" y="11" rx="2"/>'
    '<path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "workflow": '<rect width="8" height="8" x="3" y="3" rx="2"/><path d="M7 11v4a2 2 0 0 0 2 2h4"/>'
    '<rect width="8" height="8" x="13" y="13" rx="2"/>',
    "merge": '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/>'
    '<circle cx="18" cy="12" r="3"/>'
    '<path d="M9 6h2a4 4 0 0 1 4 4v0M9 18h2a4 4 0 0 0 4-4v0"/>',
    "text": '<path d="M4 7V4h16v3M9 20h6M12 4v16"/>',
    "log": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    "phone": '<rect width="14" height="20" x="5" y="2" rx="2"/><path d="M12 18h.01"/>',
}

COLOR = {
    "indigo": "#5B5BD6",
    "blue": "#336791",
    "teal": "#2F9C8A",
    "green": "#2F8A5B",
    "red": "#D1495B",
    "orange": "#E08A3C",
    "slate": "#4A5866",
    "gray": "#9AA5B1",
}
DARK = {"indigo": "#3B3BA8", "orange": "#9A5512", "teal": "#1E6B5E", "green": "#1F5E3D"}
NAVY, MUTED, BACKGROUND, GROUP = "#1B2632", "#4A5D72", "#FCFAF7", "#8A6A3F"
FLOW = {
    "question": COLOR["green"],
    "retrieval": COLOR["indigo"],
    "ingest": COLOR["orange"],
    "blocked": COLOR["red"],
    "neutral": "#677A8E",
}
W, H = 230, 64  # default box width and height

STYLE = f"""
text {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Helvetica, Arial,
       sans-serif; }}
.title {{ font-size: 30px; font-weight: 800; fill: {NAVY}; }}
.sub {{ font-size: 16px; fill: {MUTED}; }}
.t {{ font-size: 16px; font-weight: 700; }}
.s {{ font-size: 13px; }}
.c {{ font-size: 13px; fill: {MUTED}; }}
.g {{ font-size: 12.5px; font-weight: 700; fill: {GROUP}; letter-spacing: .06em; }}
.p {{ font-size: 12.5px; font-weight: 700; fill: #fff; }}
.lg {{ font-size: 13px; fill: {NAVY}; }}
.arrow {{ fill: none; stroke-width: 2.2; stroke-dasharray: 7 5; }}
"""


def icon(name: str, x: float, y: float, color: str = "#fff", size: float = 26) -> str:
    k = size / 24
    if name in BRANDS:
        return (
            f'<path transform="translate({x},{y}) scale({k})" d="{BRANDS[name]}" fill="{color}"/>'
        )
    return (
        f'<g transform="translate({x},{y}) scale({k})" fill="none" stroke="{color}" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{LINE_ICONS[name]}</g>'
    )


def box(
    x: float,
    y: float,
    title: str,
    sub: str,
    color: str,
    *,
    kind: str = "service",
    icon_name: str | None = None,
    caption: str | None = None,
    width: float = W,
) -> str:
    """kind: service (solid), code (our code, light) or api (external, dashed)."""
    if kind == "service":
        ink = "#fff"
        r = f'<rect x="{x}" y="{y}" width="{width}" height="{H}" rx="7" fill="{COLOR[color]}"/>'
    elif kind == "code":
        ink = DARK.get(color, COLOR[color])
        r = (
            f'<rect x="{x}" y="{y}" width="{width}" height="{H}" rx="7" '
            f'fill="{COLOR[color]}" fill-opacity="0.18"/>'
        )
    else:
        ink = DARK.get(color, COLOR[color])
        r = (
            f'<rect x="{x}" y="{y}" width="{width}" height="{H}" rx="7" fill="#fff" '
            f'stroke="{COLOR[color]}" stroke-width="2" stroke-dasharray="6 4"/>'
        )
    left = x
    if icon_name:
        r += icon(icon_name, x + 16, y + 19, ink)
        left = x + 50
    cx = left + (x + width - left) / 2
    r += f'<text x="{cx}" y="{y + 28}" text-anchor="middle" class="t" fill="{ink}">'
    r += f"{html.escape(title)}</text>"
    r += f'<text x="{cx}" y="{y + 48}" text-anchor="middle" class="s" fill="{ink}">'
    r += f"{html.escape(sub)}</text>"
    if caption:
        r += f'<text x="{x + width / 2}" y="{y + H + 20}" text-anchor="middle" class="c">'
        r += f"{html.escape(caption)}</text>"
    return r


def group(
    x: float,
    y: float,
    w: float,
    h: float,
    label: str,
    icon_name: str | None = None,
    *,
    bottom: bool = False,
) -> str:
    r = (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="none" '
        f'stroke="#D9CFC1" stroke-width="1.5" stroke-dasharray="4 4"/>'
    )
    tx = x + 18
    ty = y + h - 14 if bottom else y + 24
    if icon_name:
        r += icon(icon_name, x + 16, ty - 13, GROUP, 16)
        tx = x + 38
    return r + f'<text x="{tx}" y="{ty}" class="g">{html.escape(label.upper())}</text>'


def pill(cx: float, cy: float, text: str, color: str) -> str:
    w = 7.4 * len(text) + 26
    return (
        f'<rect x="{cx - w / 2}" y="{cy - 12}" width="{w}" height="24" rx="12" fill="{color}"/>'
        f'<text x="{cx}" y="{cy + 4.5}" text-anchor="middle" class="p">{html.escape(text)}</text>'
    )


def arrow(
    points: list[tuple[float, float]],
    label: str | None = None,
    flow: str = "neutral",
    *,
    at: float = 0.5,
    two_heads: bool = False,
) -> str:
    color = FLOW[flow]
    d = "M" + " L".join(f"{x},{y}" for x, y in points)
    end = "x" if flow == "blocked" else flow
    start = f' marker-start="url(#i-{flow})"' if two_heads else ""
    r = f'<path d="{d}" class="arrow" stroke="{color}" marker-end="url(#m-{end})"{start}/>'
    if label:
        r += pill(*_point_on_path(points, at), label, color)
    return r


def _point_on_path(points: list[tuple[float, float]], fraction: float) -> tuple[float, float]:
    segments = list(itertools.pairwise(points))
    total = sum(math.dist(a, b) for a, b in segments)
    target = total * fraction
    for a, b in segments:
        d = math.dist(a, b)
        if target <= d:
            t = target / d
            return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        target -= d
    return points[-1]


def flow_legend(x: float, y: float, items: list[tuple[str, str]]) -> str:
    r = ""
    for flow, name in items:
        r += f'<path d="M{x},{y} L{x + 30},{y}" class="arrow" stroke="{FLOW[flow]}"/>'
        r += f'<text x="{x + 38}" y="{y + 4.5}" class="lg">{html.escape(name)}</text>'
        x += 58 + 7.2 * len(name)
    return r


def box_legend(x: float, y: float) -> str:
    items = [
        ("service", "service (database, proxy, content)"),
        ("code", "our Python code"),
        ("api", "external API, pay per use"),
    ]
    r = ""
    for kind, name in items:
        if kind == "service":
            r += (
                f'<rect x="{x}" y="{y - 9}" width="26" height="18" rx="4" fill="{COLOR["slate"]}"/>'
            )
        elif kind == "code":
            r += (
                f'<rect x="{x}" y="{y - 9}" width="26" height="18" rx="4" '
                f'fill="{COLOR["indigo"]}" fill-opacity="0.18"/>'
            )
        else:
            r += (
                f'<rect x="{x}" y="{y - 9}" width="26" height="18" rx="4" fill="#fff" '
                f'stroke="{COLOR["slate"]}" stroke-width="1.6" stroke-dasharray="4 3"/>'
            )
        r += f'<text x="{x + 34}" y="{y + 4.5}" class="lg">{html.escape(name)}</text>'
        x += 60 + 7.2 * len(name)
    return r


def _markers() -> str:
    r = ""
    for name, color in FLOW.items():
        r += (
            f'<marker id="m-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
            f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
            f'fill="{color}"/></marker>'
            f'<marker id="i-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
            f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
            f'fill="{color}"/></marker>'
        )
    return r + (
        '<marker id="m-x" viewBox="0 0 12 12" refX="6" refY="6" markerWidth="14" '
        'markerHeight="14" orient="0"><path d="M2,2 L10,10 M10,2 L2,10" '
        f'stroke="{FLOW["blocked"]}" stroke-width="2.6" stroke-linecap="round"/></marker>'
    )


@dataclass(frozen=True)
class Diagram:
    name: str
    width: int
    height: int
    title: str
    sub: str
    parts: list[str]

    def svg(self) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" '
            f'height="{self.height}" viewBox="0 0 {self.width} {self.height}">'
            f"<defs><style>{STYLE}</style>{_markers()}</defs>"
            f'<rect width="100%" height="100%" fill="{BACKGROUND}"/>'
            f'<text x="40" y="58" class="title">{html.escape(self.title)}</text>'
            f'<text x="40" y="88" class="sub">{html.escape(self.sub)}</text>'
            + "".join(self.parts)
            + "</svg>"
        )


def overview() -> Diagram:
    c0, c1, c2, c3, c4 = 50, 380, 680, 1060, 1410
    r0, r1, r2, r3 = 180, 340, 500, 680
    return Diagram(
        "overview",
        1700,
        840,
        "RAG Acelera",
        "Sales chat for Acelera Dev: hybrid search on pgvector, Claude with prompt caching, "
        "and paid content kept out of the index by construction.",
        [
            group(30, 135, 280, 150, "Lead"),
            group(350, 120, 960, 495, "VPS · Docker", "docker"),
            group(1380, 120, 290, 320, "External APIs"),
            group(
                1030,
                640,
                640,
                155,
                "Content · private folder, outside the repo",
                "lock",
                bottom=True,
            ),
            box(c0, r0, "Lead", "chat screen", "slate", icon_name="chat"),
            box(
                c1,
                r0,
                "Traefik",
                "HTTPS · routing",
                "slate",
                icon_name="traefikproxy",
                caption="automatic certificate",
            ),
            box(
                c2,
                r0,
                "API /chat",
                "FastAPI · streaming",
                "indigo",
                kind="code",
                icon_name="fastapi",
                caption="validates, logs cost",
            ),
            box(c3, r0, "Agent", "prompt + 5 chunks", "indigo", kind="code", icon_name="layers"),
            box(
                c4,
                r0,
                "Claude Sonnet 5.5",
                "Anthropic · streaming",
                "slate",
                kind="api",
                icon_name="claude",
                caption="price and guarantee only from fatos.yaml",
            ),
            box(
                c2,
                r1,
                "Hybrid search",
                "vector + words · RRF",
                "indigo",
                kind="code",
                icon_name="search",
            ),
            box(
                c4, r1, "OpenAI", "text-embedding-3-small", "slate", kind="api", icon_name="openai"
            ),
            box(
                c2,
                r2,
                "Postgres",
                "pgvector · full-text",
                "blue",
                icon_name="postgresql",
                caption="80 chunks",
            ),
            box(
                c3, r2, "Ingest", "1 chunk per section", "orange", kind="code", icon_name="workflow"
            ),
            box(c3, r3, "base/", "lessons · FAQ · fatos.yaml", "green", icon_name="file"),
            box(c4, r3, "privado/", "lesson transcripts", "red", icon_name="lock"),
            # question
            arrow([(280, 200), (380, 200)], "question", "question"),
            arrow([(380, 228), (280, 228)], flow="question"),
            arrow([(610, 212), (680, 212)], flow="question"),
            arrow([(910, 200), (1060, 200)], "conversation", "question"),
            arrow([(1290, 200), (1410, 200)], "prompt", "question"),
            arrow([(1410, 228), (1290, 228)], "streaming", "question"),
            arrow([(1060, 228), (910, 228)], flow="question"),
            # retrieval
            arrow([(1110, 244), (1110, 358), (910, 358)], "last 2 questions", "retrieval", at=0.7),
            arrow([(910, 388), (1410, 388)], "question embedding", "retrieval", at=0.62),
            arrow([(795, 404), (795, 500)], "top 5", "retrieval", two_heads=True),
            # ingest
            arrow([(1175, 680), (1175, 564)], "public only", "ingest", at=0.66),
            arrow([(1060, 532), (910, 532)], "upsert by hash", "ingest"),
            arrow(
                [(1250, 500), (1250, 450), (1460, 450), (1460, 404)],
                "embeddings",
                "ingest",
                at=0.45,
            ),
            arrow([(1525, 680), (1525, 548), (1305, 548)], "never read", "blocked", at=0.62),
            flow_legend(
                50,
                690,
                [
                    ("question", "question and answer"),
                    ("retrieval", "retrieval"),
                ],
            ),
            flow_legend(
                50,
                722,
                [
                    ("ingest", "ingest"),
                    ("blocked", "blocked"),
                ],
            ),
            box_legend(50, 790),
        ],
    )


def ingest_flow() -> Diagram:
    return Diagram(
        "1-ingest",
        1470,
        460,
        "Flow 1 · Ingest",
        "Runs when the content changes. Only public files go in; only what changed gets a "
        "new embedding.",
        [
            box(40, 200, "base/", "lessons · FAQ · about", "green", icon_name="file"),
            box(40, 340, "privado/", "lesson transcripts", "red", icon_name="lock"),
            box(
                470,
                200,
                "Ingest",
                "chunking by section",
                "orange",
                kind="code",
                icon_name="workflow",
                caption="80 chunks · 61 to 877 characters",
            ),
            box(
                900,
                90,
                "OpenAI",
                "text-embedding-3-small",
                "slate",
                kind="api",
                icon_name="openai",
                caption="the whole base costs US$ 0.0001",
            ),
            box(
                1200,
                200,
                "Postgres",
                "pgvector · full-text",
                "blue",
                icon_name="postgresql",
                caption="second run: 0 embeddings",
            ),
            arrow([(270, 232), (470, 232)], "1. public only", "ingest"),
            arrow([(270, 372), (585, 372), (585, 318)], "never read", "blocked", at=0.45),
            arrow([(560, 200), (560, 112), (900, 112)], "2. changed chunks", "ingest", at=0.6),
            arrow([(900, 140), (630, 140), (630, 200)], "3. vectors (1536)", "ingest", at=0.4),
            arrow(
                [(700, 232), (1200, 232)],
                "4. upsert by hash · delete what is gone",
                "ingest",
                at=0.55,
            ),
        ],
    )


def question_flow() -> Diagram:
    return Diagram(
        "2-question",
        1600,
        500,
        "Flow 2 · One question",
        "First word on screen in ~1.4 s, of which ~0.2 s is retrieval.",
        [
            box(40, 220, "Lead", "chat screen", "slate", icon_name="chat"),
            box(470, 220, "Agent", "FastAPI · /chat", "indigo", kind="code", icon_name="fastapi"),
            box(
                900,
                100,
                "Hybrid search",
                "Postgres + OpenAI",
                "indigo",
                kind="code",
                icon_name="search",
                caption="~0.2 s · details in flow 3",
            ),
            box(
                900,
                370,
                "Claude Sonnet 5.5",
                "Anthropic · streaming",
                "slate",
                kind="api",
                icon_name="claude",
                caption="US$ 0.011 with a warm cache",
            ),
            box(
                1330,
                220,
                "Usage log",
                "usage.jsonl",
                "slate",
                icon_name="log",
                caption="mode · chunks · tokens · cost",
            ),
            arrow([(270, 236), (470, 236)], "1. question", "question"),
            arrow(
                [(560, 220), (560, 122), (900, 122)], "2. last 2 questions", "retrieval", at=0.62
            ),
            arrow([(900, 150), (630, 150), (630, 220)], "3. 5 chunks", "retrieval", at=0.35),
            arrow(
                [(560, 284), (560, 392), (900, 392)],
                "4. cached prefix + chunks",
                "question",
                at=0.65,
            ),
            arrow([(900, 420), (630, 420), (630, 284)], "5. streaming", "question", at=0.3),
            arrow([(470, 268), (270, 268)], "6. word by word", "question"),
            arrow([(700, 252), (1330, 252)], "7. logs usage", "neutral", at=0.62),
        ],
    )


def retrieval_flow() -> Diagram:
    return Diagram(
        "3-retrieval",
        1640,
        520,
        "Flow 3 · Hybrid search",
        "Meaning and words in parallel, fused by rank: 1 / (60 + rank), with text weighted 0.1.",
        [
            box(
                40, 230, "Retrieval", "last 2 questions", "indigo", kind="code", icon_name="search"
            ),
            box(480, 110, "OpenAI", "query embedding", "slate", kind="api", icon_name="openai"),
            box(
                920,
                110,
                "pgvector",
                "cosine distance",
                "blue",
                icon_name="postgresql",
                caption="finds paraphrases",
            ),
            box(
                920,
                360,
                "Full-text",
                "Portuguese, unaccented",
                "blue",
                icon_name="text",
                caption="finds exact terms (ATS, LaTeX)",
            ),
            box(
                1360,
                230,
                "RRF fusion",
                "text weight 0.1 · top 5",
                "indigo",
                kind="code",
                icon_name="merge",
            ),
            '<text x="40" y="490" class="c">Measured on 24 lead questions: recall@5 0.96 · '
            "MRR 0.88. With equal weights (classic RRF), recall@1 drops from 0.83 to 0.67.</text>",
            arrow([(155, 230), (155, 142), (480, 142)], "1a. embedding", "retrieval", at=0.6),
            arrow([(710, 142), (920, 142)], "2. question vector", "retrieval"),
            arrow([(155, 294), (155, 392), (920, 392)], "1b. words (OR)", "retrieval", at=0.55),
            arrow([(1150, 142), (1475, 142), (1475, 230)], "3a. top 20", "retrieval", at=0.4),
            arrow([(1150, 392), (1475, 392), (1475, 294)], "3b. top 20", "retrieval", at=0.4),
        ],
    )


def cache_flow() -> Diagram:
    def block(x: float, y: float, w: float, title: str, sub: str, color: str) -> str:
        filled = color != "gray"
        fill = COLOR[color] if filled else "#EEF0F2"
        ink = "#fff" if filled else NAVY
        return (
            f'<rect x="{x}" y="{y}" width="{w}" height="{H}" rx="7" fill="{fill}"/>'
            f'<text x="{x + w / 2}" y="{y + 28}" text-anchor="middle" class="t" '
            f'fill="{ink}">{html.escape(title)}</text>'
            f'<text x="{x + w / 2}" y="{y + 48}" text-anchor="middle" class="s" '
            f'fill="{ink}">{html.escape(sub)}</text>'
        )

    def breakpoint_line(x: float, y: float) -> str:
        return (
            f'<path d="M{x},{y - 14} L{x},{y + H + 14}" stroke="{NAVY}" stroke-width="2" '
            f'stroke-dasharray="3 4"/>'
        )

    return Diagram(
        "4-cache",
        1600,
        430,
        "Flow 4 · Prompt caching",
        "Claude keeps the start of the prompt for 5 minutes. If the next question starts the "
        "same way, that part costs 5% of the price.",
        [
            '<text x="40" y="127" class="g">FULL CONTEXT</text>',
            block(
                40,
                140,
                820,
                "Persona + rules + facts + whole knowledge base",
                "13,293 tokens · cached",
                "green",
            ),
            breakpoint_line(866, 140),
            block(872, 140, 150, "Conversation", "full price", "gray"),
            pill(1170, 160, "cold  US$ 0.076", COLOR["red"]),
            pill(1170, 190, "warm  US$ 0.011", COLOR["green"]),
            '<text x="40" y="267" class="g">RAG</text>',
            block(40, 280, 230, "Persona + rules + facts", "3,483 tokens · cached", "green"),
            breakpoint_line(276, 280),
            block(282, 280, 200, "5 retrieved chunks", "~700 · full price", "orange"),
            block(488, 280, 150, "Conversation", "full price", "gray"),
            pill(1170, 300, "cold  US$ 0.030", COLOR["red"]),
            pill(1170, 330, "warm  US$ 0.011", COLOR["green"]),
            '<text x="1290" y="165" class="c">writes 13k tokens</text>',
            '<text x="1290" y="195" class="c">reads from cache</text>',
            '<text x="1290" y="305" class="c">writes 3.5k tokens</text>',
            '<text x="1290" y="335" class="c">reads cache + chunks</text>',
            '<text x="40" y="395" class="c">Dotted line = cache breakpoint. With a warm cache '
            "both tie: ~70% of the cost is the generated answer (US$ 20 per million tokens), "
            "not the context.</text>",
        ],
    )


def main() -> None:
    diagrams = [overview(), ingest_flow(), question_flow(), retrieval_flow(), cache_flow()]
    for d in diagrams:
        svg = HERE / f"{d.name}.svg"
        svg.write_text(d.svg(), encoding="utf-8")
        if CHROME.exists():
            subprocess.run(
                [
                    str(CHROME),
                    "--headless=new",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    "--force-device-scale-factor=2",
                    f"--window-size={d.width},{d.height}",
                    f"--screenshot={HERE / f'{d.name}.png'}",
                    svg.resolve().as_uri(),
                ],
                check=True,
                capture_output=True,
            )
        print(f"{d.name}: {d.width}x{d.height}")


if __name__ == "__main__":
    main()
