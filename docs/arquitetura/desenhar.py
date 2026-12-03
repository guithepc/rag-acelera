#!/usr/bin/env python3
"""Desenha os diagramas de arquitetura (SVG + PNG) direto em código.

    uv run python docs/arquitetura/desenhar.py

Estilo: caixas sólidas com texto branco para serviços, caixas claras para o nosso código,
caixas tracejadas para APIs externas, setas tracejadas com rótulo em pílula e uma cor por
fluxo. O PNG sai do Chrome headless (2x, para ficar nítido no GitHub).

Marcas: Simple Icons (CC0, https://simpleicons.org), em marcas.json.
Ícones de linha: no estilo Lucide (ISC, https://lucide.dev).
"""

import html
import itertools
import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

PASTA = Path(__file__).parent
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
MARCAS: dict[str, str] = json.loads((PASTA / "marcas.json").read_text())
LINHA: dict[str, str] = {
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

COR = {
    "indigo": "#5B5BD6",
    "azul": "#336791",
    "teal": "#2F9C8A",
    "verde": "#2F8A5B",
    "vermelho": "#D1495B",
    "laranja": "#E08A3C",
    "ardosia": "#4A5866",
    "cinza": "#9AA5B1",
}
ESCURA = {"indigo": "#3B3BA8", "laranja": "#9A5512", "teal": "#1E6B5E", "verde": "#1F5E3D"}
NAVY, APAGADO, FUNDO, GRUPO = "#1B2632", "#4A5D72", "#FCFAF7", "#8A6A3F"
FLUXO = {
    "pergunta": COR["verde"],
    "busca": COR["indigo"],
    "ingestao": COR["laranja"],
    "bloqueado": COR["vermelho"],
    "neutro": "#677A8E",
}
L, A = 230, 64  # largura e altura padrão de uma caixa

ESTILO = f"""
text {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Helvetica, Arial,
       sans-serif; }}
.titulo {{ font-size: 30px; font-weight: 800; fill: {NAVY}; }}
.sub {{ font-size: 16px; fill: {APAGADO}; }}
.t {{ font-size: 16px; font-weight: 700; }}
.s {{ font-size: 13px; }}
.c {{ font-size: 13px; fill: {APAGADO}; }}
.g {{ font-size: 12.5px; font-weight: 700; fill: {GRUPO}; letter-spacing: .06em; }}
.p {{ font-size: 12.5px; font-weight: 700; fill: #fff; }}
.lg {{ font-size: 13px; fill: {NAVY}; }}
.seta {{ fill: none; stroke-width: 2.2; stroke-dasharray: 7 5; }}
"""


def icone(nome: str, x: float, y: float, cor: str = "#fff", tamanho: float = 26) -> str:
    k = tamanho / 24
    if nome in MARCAS:
        return f'<path transform="translate({x},{y}) scale({k})" d="{MARCAS[nome]}" fill="{cor}"/>'
    return (
        f'<g transform="translate({x},{y}) scale({k})" fill="none" stroke="{cor}" '
        f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{LINHA[nome]}</g>'
    )


def caixa(
    x: float,
    y: float,
    titulo: str,
    sub: str,
    cor: str,
    *,
    tipo: str = "servico",
    icon: str | None = None,
    legenda: str | None = None,
    largura: float = L,
) -> str:
    """tipo: servico (sólida), codigo (nosso código, clara) ou api (externa, tracejada)."""
    if tipo == "servico":
        tinta = "#fff"
        r = f'<rect x="{x}" y="{y}" width="{largura}" height="{A}" rx="7" fill="{COR[cor]}"/>'
    elif tipo == "codigo":
        tinta = ESCURA.get(cor, COR[cor])
        r = (
            f'<rect x="{x}" y="{y}" width="{largura}" height="{A}" rx="7" '
            f'fill="{COR[cor]}" fill-opacity="0.18"/>'
        )
    else:
        tinta = ESCURA.get(cor, COR[cor])
        r = (
            f'<rect x="{x}" y="{y}" width="{largura}" height="{A}" rx="7" fill="#fff" '
            f'stroke="{COR[cor]}" stroke-width="2" stroke-dasharray="6 4"/>'
        )
    esquerda = x
    if icon:
        r += icone(icon, x + 16, y + 19, tinta)
        esquerda = x + 50
    cx = esquerda + (x + largura - esquerda) / 2
    r += f'<text x="{cx}" y="{y + 28}" text-anchor="middle" class="t" fill="{tinta}">'
    r += f"{html.escape(titulo)}</text>"
    r += f'<text x="{cx}" y="{y + 48}" text-anchor="middle" class="s" fill="{tinta}">'
    r += f"{html.escape(sub)}</text>"
    if legenda:
        r += f'<text x="{x + largura / 2}" y="{y + A + 20}" text-anchor="middle" class="c">'
        r += f"{html.escape(legenda)}</text>"
    return r


def grupo(
    x: float,
    y: float,
    w: float,
    h: float,
    rotulo: str,
    icon: str | None = None,
    *,
    embaixo: bool = False,
) -> str:
    r = (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="none" '
        f'stroke="#D9CFC1" stroke-width="1.5" stroke-dasharray="4 4"/>'
    )
    tx = x + 18
    ty = y + h - 14 if embaixo else y + 24
    if icon:
        r += icone(icon, x + 16, ty - 13, GRUPO, 16)
        tx = x + 38
    return r + f'<text x="{tx}" y="{ty}" class="g">{html.escape(rotulo.upper())}</text>'


def pilula(cx: float, cy: float, texto: str, cor: str) -> str:
    w = 7.4 * len(texto) + 26
    return (
        f'<rect x="{cx - w / 2}" y="{cy - 12}" width="{w}" height="24" rx="12" fill="{cor}"/>'
        f'<text x="{cx}" y="{cy + 4.5}" text-anchor="middle" class="p">{html.escape(texto)}</text>'
    )


def seta(
    pontos: list[tuple[float, float]],
    rotulo: str | None = None,
    fluxo: str = "neutro",
    *,
    em: float = 0.5,
    duas_pontas: bool = False,
) -> str:
    cor = FLUXO[fluxo]
    d = "M" + " L".join(f"{x},{y}" for x, y in pontos)
    fim = "x" if fluxo == "bloqueado" else fluxo
    inicio = f' marker-start="url(#i-{fluxo})"' if duas_pontas else ""
    r = f'<path d="{d}" class="seta" stroke="{cor}" marker-end="url(#m-{fim})"{inicio}/>'
    if rotulo:
        r += pilula(*_ponto_no_caminho(pontos, em), rotulo, cor)
    return r


def _ponto_no_caminho(pontos: list[tuple[float, float]], fracao: float) -> tuple[float, float]:
    trechos = list(itertools.pairwise(pontos))
    total = sum(math.dist(a, b) for a, b in trechos)
    alvo = total * fracao
    for a, b in trechos:
        d = math.dist(a, b)
        if alvo <= d:
            t = alvo / d
            return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        alvo -= d
    return pontos[-1]


def legenda_fluxos(x: float, y: float, itens: list[tuple[str, str]]) -> str:
    r = ""
    for fluxo, nome in itens:
        r += f'<path d="M{x},{y} L{x + 30},{y}" class="seta" stroke="{FLUXO[fluxo]}"/>'
        r += f'<text x="{x + 38}" y="{y + 4.5}" class="lg">{html.escape(nome)}</text>'
        x += 58 + 7.2 * len(nome)
    return r


def legenda_caixas(x: float, y: float) -> str:
    itens = [
        ("servico", "serviço (banco, proxy, conteúdo)"),
        ("codigo", "nosso código Python"),
        ("api", "API externa, cobrada por uso"),
    ]
    r = ""
    for tipo, nome in itens:
        if tipo == "servico":
            r += (
                f'<rect x="{x}" y="{y - 9}" width="26" height="18" rx="4" fill="{COR["ardosia"]}"/>'
            )
        elif tipo == "codigo":
            r += (
                f'<rect x="{x}" y="{y - 9}" width="26" height="18" rx="4" '
                f'fill="{COR["indigo"]}" fill-opacity="0.18"/>'
            )
        else:
            r += (
                f'<rect x="{x}" y="{y - 9}" width="26" height="18" rx="4" fill="#fff" '
                f'stroke="{COR["ardosia"]}" stroke-width="1.6" stroke-dasharray="4 3"/>'
            )
        r += f'<text x="{x + 34}" y="{y + 4.5}" class="lg">{html.escape(nome)}</text>'
        x += 60 + 7.2 * len(nome)
    return r


def _marcadores() -> str:
    r = ""
    for nome, cor in FLUXO.items():
        r += (
            f'<marker id="m-{nome}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
            f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
            f'fill="{cor}"/></marker>'
            f'<marker id="i-{nome}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
            f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
            f'fill="{cor}"/></marker>'
        )
    return r + (
        '<marker id="m-x" viewBox="0 0 12 12" refX="6" refY="6" markerWidth="14" '
        'markerHeight="14" orient="0"><path d="M2,2 L10,10 M10,2 L2,10" '
        f'stroke="{FLUXO["bloqueado"]}" stroke-width="2.6" stroke-linecap="round"/></marker>'
    )


@dataclass(frozen=True)
class Diagrama:
    nome: str
    largura: int
    altura: int
    titulo: str
    sub: str
    partes: list[str]

    def svg(self) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.largura}" '
            f'height="{self.altura}" viewBox="0 0 {self.largura} {self.altura}">'
            f"<defs><style>{ESTILO}</style>{_marcadores()}</defs>"
            f'<rect width="100%" height="100%" fill="{FUNDO}"/>'
            f'<text x="40" y="58" class="titulo">{html.escape(self.titulo)}</text>'
            f'<text x="40" y="88" class="sub">{html.escape(self.sub)}</text>'
            + "".join(self.partes)
            + "</svg>"
        )


def visao_geral() -> Diagrama:
    c0, c1, c2, c3, c4 = 50, 380, 680, 1060, 1410
    r0, r1, r2, r3 = 180, 340, 500, 680
    return Diagrama(
        "visao-geral",
        1700,
        840,
        "LLM Acelera · RAG",
        "Chat de vendas do Acelera Dev: busca híbrida no pgvector, Claude com prompt caching "
        "e conteúdo pago fora do índice por construção.",
        [
            grupo(30, 135, 280, 150, "Lead"),
            grupo(350, 120, 960, 495, "VPS · Docker", "docker"),
            grupo(1380, 120, 290, 320, "APIs externas"),
            grupo(
                1030, 640, 640, 155, "Conteúdo · pasta privada, fora do repo", "lock", embaixo=True
            ),
            caixa(c0, r0, "Lead", "tela do chat", "ardosia", icon="chat"),
            caixa(
                c1,
                r0,
                "Traefik",
                "HTTPS · roteamento",
                "ardosia",
                icon="traefikproxy",
                legenda="certificado automático",
            ),
            caixa(
                c2,
                r0,
                "API /chat",
                "FastAPI · streaming",
                "indigo",
                tipo="codigo",
                icon="fastapi",
                legenda="valida, registra custo",
            ),
            caixa(c3, r0, "Agente", "prompt + 5 pedaços", "indigo", tipo="codigo", icon="layers"),
            caixa(
                c4,
                r0,
                "Claude Opus 5.5",
                "Anthropic · streaming",
                "ardosia",
                tipo="api",
                icon="claude",
                legenda="preço e garantia só do fatos.yaml",
            ),
            caixa(
                c2,
                r1,
                "Busca híbrida",
                "vetor + palavras · RRF",
                "indigo",
                tipo="codigo",
                icon="search",
            ),
            caixa(c4, r1, "OpenAI", "text-embedding-3-small", "ardosia", tipo="api", icon="openai"),
            caixa(
                c2,
                r2,
                "Postgres",
                "pgvector · full-text",
                "azul",
                icon="postgresql",
                legenda="80 pedaços",
            ),
            caixa(
                c3, r2, "Ingestão", "1 pedaço por seção", "laranja", tipo="codigo", icon="workflow"
            ),
            caixa(c3, r3, "base/", "aulas · FAQ · fatos.yaml", "verde", icon="file"),
            caixa(c4, r3, "privado/", "transcrições das aulas", "vermelho", icon="lock"),
            # pergunta
            seta([(280, 200), (380, 200)], "pergunta", "pergunta"),
            seta([(380, 228), (280, 228)], fluxo="pergunta"),
            seta([(610, 212), (680, 212)], fluxo="pergunta"),
            seta([(910, 200), (1060, 200)], "conversa", "pergunta"),
            seta([(1290, 200), (1410, 200)], "prompt", "pergunta"),
            seta([(1410, 228), (1290, 228)], "streaming", "pergunta"),
            seta([(1060, 228), (910, 228)], fluxo="pergunta"),
            # busca
            seta([(1110, 244), (1110, 358), (910, 358)], "últimas 2 perguntas", "busca", em=0.7),
            seta([(910, 388), (1410, 388)], "embedding da pergunta", "busca", em=0.62),
            seta([(795, 404), (795, 500)], "top 5", "busca", duas_pontas=True),
            # ingestão
            seta([(1175, 680), (1175, 564)], "só publico", "ingestao", em=0.66),
            seta([(1060, 532), (910, 532)], "upsert por hash", "ingestao"),
            seta(
                [(1250, 500), (1250, 450), (1460, 450), (1460, 404)],
                "embeddings",
                "ingestao",
                em=0.45,
            ),
            seta([(1525, 680), (1525, 548), (1305, 548)], "nunca é lido", "bloqueado", em=0.62),
            legenda_fluxos(
                50,
                690,
                [
                    ("pergunta", "pergunta e resposta"),
                    ("busca", "busca"),
                ],
            ),
            legenda_fluxos(
                50,
                722,
                [
                    ("ingestao", "ingestão"),
                    ("bloqueado", "bloqueado"),
                ],
            ),
            legenda_caixas(50, 790),
        ],
    )


def fluxo_ingestao() -> Diagrama:
    return Diagrama(
        "1-ingestao",
        1470,
        460,
        "Fluxo 1 · Ingestão",
        "Roda quando o conteúdo muda. Só o que é público entra; só o que mudou ganha "
        "embedding novo.",
        [
            caixa(40, 200, "base/", "aulas · FAQ · sobre", "verde", icon="file"),
            caixa(40, 340, "privado/", "transcrições das aulas", "vermelho", icon="lock"),
            caixa(
                470,
                200,
                "Ingestão",
                "chunking por seção",
                "laranja",
                tipo="codigo",
                icon="workflow",
                legenda="80 pedaços · 61 a 877 caracteres",
            ),
            caixa(
                900,
                90,
                "OpenAI",
                "text-embedding-3-small",
                "ardosia",
                tipo="api",
                icon="openai",
                legenda="a base inteira custa US$ 0,0001",
            ),
            caixa(
                1200,
                200,
                "Postgres",
                "pgvector · full-text",
                "azul",
                icon="postgresql",
                legenda="rodar de novo: 0 embeddings",
            ),
            seta([(270, 232), (470, 232)], "1. só publico", "ingestao"),
            seta([(270, 372), (585, 372), (585, 318)], "nunca é lido", "bloqueado", em=0.45),
            seta(
                [(560, 200), (560, 112), (900, 112)], "2. pedaços que mudaram", "ingestao", em=0.6
            ),
            seta([(900, 140), (630, 140), (630, 200)], "3. vetores (1536)", "ingestao", em=0.4),
            seta(
                [(700, 232), (1200, 232)],
                "4. upsert por hash · apaga o que sumiu",
                "ingestao",
                em=0.55,
            ),
        ],
    )


def fluxo_pergunta() -> Diagrama:
    return Diagrama(
        "2-pergunta",
        1600,
        500,
        "Fluxo 2 · Uma pergunta",
        "Primeira palavra na tela em ~1,4 s, dos quais ~0,2 s são a busca.",
        [
            caixa(40, 220, "Lead", "tela do chat", "ardosia", icon="chat"),
            caixa(470, 220, "Agente", "FastAPI · /chat", "indigo", tipo="codigo", icon="fastapi"),
            caixa(
                900,
                100,
                "Busca híbrida",
                "Postgres + OpenAI",
                "indigo",
                tipo="codigo",
                icon="search",
                legenda="~0,2 s · detalhe no fluxo 3",
            ),
            caixa(
                900,
                370,
                "Claude Opus 5.5",
                "Anthropic · streaming",
                "ardosia",
                tipo="api",
                icon="claude",
                legenda="US$ 0,011 com cache quente",
            ),
            caixa(
                1330,
                220,
                "Registro",
                "conversas.jsonl",
                "ardosia",
                icon="log",
                legenda="modo · pedaços · tokens · custo",
            ),
            seta([(270, 236), (470, 236)], "1. pergunta", "pergunta"),
            seta([(560, 220), (560, 122), (900, 122)], "2. últimas 2 perguntas", "busca", em=0.62),
            seta([(900, 150), (630, 150), (630, 220)], "3. 5 pedaços", "busca", em=0.35),
            seta(
                [(560, 284), (560, 392), (900, 392)],
                "4. fixo em cache + pedaços",
                "pergunta",
                em=0.65,
            ),
            seta([(900, 420), (630, 420), (630, 284)], "5. streaming", "pergunta", em=0.3),
            seta([(470, 268), (270, 268)], "6. palavra por palavra", "pergunta"),
            seta([(700, 252), (1330, 252)], "7. grava o uso", "neutro", em=0.62),
        ],
    )


def fluxo_busca() -> Diagrama:
    return Diagrama(
        "3-busca",
        1640,
        520,
        "Fluxo 3 · Busca híbrida",
        "Significado e palavra em paralelo, fundidos por posição: 1 / (60 + posição), "
        "com o texto valendo 0,1.",
        [
            caixa(40, 230, "Busca", "últimas 2 perguntas", "indigo", tipo="codigo", icon="search"),
            caixa(
                480, 110, "OpenAI", "embedding da consulta", "ardosia", tipo="api", icon="openai"
            ),
            caixa(
                920,
                110,
                "pgvector",
                "distância de cosseno",
                "azul",
                icon="postgresql",
                legenda="acha paráfrases",
            ),
            caixa(
                920,
                360,
                "Full-text",
                "português sem acento",
                "azul",
                icon="text",
                legenda="acha termos exatos (ATS, LaTeX)",
            ),
            caixa(
                1360,
                230,
                "Fusão RRF",
                "texto com peso 0,1 · top 5",
                "indigo",
                tipo="codigo",
                icon="merge",
            ),
            '<text x="40" y="490" class="c">Medido em 24 perguntas de leads: recall@5 0,96 · '
            "MRR 0,88. Com pesos iguais (RRF clássico), o recall@1 cai de 0,83 para 0,67.</text>",
            seta([(155, 230), (155, 142), (480, 142)], "1a. embedding", "busca", em=0.6),
            seta([(710, 142), (920, 142)], "2. vetor da pergunta", "busca"),
            seta([(155, 294), (155, 392), (920, 392)], "1b. palavras (OU)", "busca", em=0.55),
            seta([(1150, 142), (1475, 142), (1475, 230)], "3a. top 20", "busca", em=0.4),
            seta([(1150, 392), (1475, 392), (1475, 294)], "3b. top 20", "busca", em=0.4),
        ],
    )


def fluxo_cache() -> Diagrama:
    def bloco(x: float, y: float, w: float, titulo: str, sub: str, cor: str) -> str:
        cheio = cor != "cinza"
        fill = COR[cor] if cheio else "#EEF0F2"
        tinta = "#fff" if cheio else NAVY
        return (
            f'<rect x="{x}" y="{y}" width="{w}" height="{A}" rx="7" fill="{fill}"/>'
            f'<text x="{x + w / 2}" y="{y + 28}" text-anchor="middle" class="t" '
            f'fill="{tinta}">{html.escape(titulo)}</text>'
            f'<text x="{x + w / 2}" y="{y + 48}" text-anchor="middle" class="s" '
            f'fill="{tinta}">{html.escape(sub)}</text>'
        )

    def corte(x: float, y: float) -> str:
        return (
            f'<path d="M{x},{y - 14} L{x},{y + A + 14}" stroke="{NAVY}" stroke-width="2" '
            f'stroke-dasharray="3 4"/>'
        )

    return Diagrama(
        "4-cache",
        1600,
        430,
        "Fluxo 4 · Prompt caching",
        "O Claude guarda o começo do prompt por 5 minutos. Se a próxima pergunta começa igual, "
        "esse trecho custa 5% do preço.",
        [
            '<text x="40" y="127" class="g">TUDO NO CONTEXTO</text>',
            bloco(
                40,
                140,
                820,
                "Persona + regras + fatos + base inteira",
                "13.293 tokens · em cache",
                "verde",
            ),
            corte(866, 140),
            bloco(872, 140, 150, "Conversa", "preço cheio", "cinza"),
            pilula(1170, 160, "frio  US$ 0,076", COR["vermelho"]),
            pilula(1170, 190, "quente  US$ 0,011", COR["verde"]),
            '<text x="40" y="267" class="g">RAG</text>',
            bloco(40, 280, 230, "Persona + regras + fatos", "3.483 tokens · em cache", "verde"),
            corte(276, 280),
            bloco(282, 280, 200, "5 pedaços da busca", "~700 · preço cheio", "laranja"),
            bloco(488, 280, 150, "Conversa", "preço cheio", "cinza"),
            pilula(1170, 300, "frio  US$ 0,030", COR["vermelho"]),
            pilula(1170, 330, "quente  US$ 0,011", COR["verde"]),
            '<text x="1290" y="165" class="c">grava 13 mil tokens</text>',
            '<text x="1290" y="195" class="c">lê do cache</text>',
            '<text x="1290" y="305" class="c">grava 3,5 mil tokens</text>',
            '<text x="1290" y="335" class="c">lê do cache + pedaços</text>',
            '<text x="40" y="395" class="c">Linha pontilhada = ponto de cache. Com cache '
            "quente os dois empatam: ~70% do custo é a resposta gerada (US$ 20 por milhão "
            "de tokens), não o contexto.</text>",
        ],
    )


def main() -> None:
    diagramas = [visao_geral(), fluxo_ingestao(), fluxo_pergunta(), fluxo_busca(), fluxo_cache()]
    for d in diagramas:
        svg = PASTA / f"{d.nome}.svg"
        svg.write_text(d.svg(), encoding="utf-8")
        if CHROME.exists():
            subprocess.run(
                [
                    str(CHROME),
                    "--headless=new",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    "--force-device-scale-factor=2",
                    f"--window-size={d.largura},{d.altura}",
                    f"--screenshot={PASTA / f'{d.nome}.png'}",
                    svg.resolve().as_uri(),
                ],
                check=True,
                capture_output=True,
            )
        print(f"{d.nome}: {d.largura}x{d.altura}")


if __name__ == "__main__":
    main()
