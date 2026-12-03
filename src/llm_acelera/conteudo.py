from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import yaml

PASTA_BASE = "base"
PASTA_INSTRUCOES = "instrucoes"
ARQUIVO_FATOS = "fatos.yaml"
ARQUIVO_PERSONA = "persona-e-tom.md"


@dataclass(frozen=True)
class Documento:
    caminho: str
    fonte: str
    texto: str


@dataclass(frozen=True)
class Base:
    documentos: tuple[Documento, ...]
    fatos: dict[str, Any]
    persona: str

    @property
    def campanha_ativa(self) -> str:
        return str(self.fatos["campanha_ativa"])


class ConteudoInvalidoError(Exception):
    pass


def carregar_base(raiz: Path) -> Base:
    base = raiz / PASTA_BASE
    fatos = _ler_yaml(base / ARQUIVO_FATOS)
    campanha = fatos.get("campanha_ativa")
    if campanha not in fatos.get("ofertas", {}):
        raise ConteudoInvalidoError(f"campanha_ativa '{campanha}' não tem oferta em fatos.yaml")

    documentos = tuple(
        doc
        for arquivo in sorted(base.rglob("*.md"))
        if (doc := _documento_publico(arquivo, base, str(campanha))) is not None
    )
    persona = (raiz / PASTA_INSTRUCOES / ARQUIVO_PERSONA).read_text(encoding="utf-8")
    return Base(documentos=documentos, fatos=fatos, persona=persona)


def _documento_publico(arquivo: Path, base: Path, campanha: str) -> Documento | None:
    cabecalho, corpo = _separar_cabecalho(arquivo)
    if cabecalho.get("visibilidade") != "publico":
        return None
    campanha_doc = cabecalho.get("campanha")
    if campanha_doc is not None and campanha_doc != campanha:
        return None
    return Documento(
        caminho=arquivo.relative_to(base).as_posix(),
        fonte=_fonte(cabecalho),
        texto=corpo.strip(),
    )


def _fonte(cabecalho: dict[str, Any]) -> str:
    modulo, aula = cabecalho.get("modulo"), cabecalho.get("aula")
    if modulo is not None and aula is not None:
        return f"Módulo {modulo}, Aula {aula}: {cabecalho['titulo']}"
    return str(cabecalho.get("titulo") or cabecalho.get("tipo") or "Acelera Dev")


def _separar_cabecalho(arquivo: Path) -> tuple[dict[str, Any], str]:
    texto = arquivo.read_text(encoding="utf-8")
    if not texto.startswith("---"):
        return {}, texto
    _, cabecalho, corpo = texto.split("---", 2)
    dados: object = yaml.safe_load(cabecalho) or {}
    if not isinstance(dados, dict):
        raise ConteudoInvalidoError(f"cabeçalho inválido em {arquivo}")
    return cast(dict[str, Any], dados), corpo


def _ler_yaml(arquivo: Path) -> dict[str, Any]:
    dados: object = yaml.safe_load(arquivo.read_text(encoding="utf-8"))
    if not isinstance(dados, dict):
        raise ConteudoInvalidoError(f"{arquivo} não é um mapa YAML")
    return cast(dict[str, Any], dados)
