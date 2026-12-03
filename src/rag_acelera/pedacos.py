"""Chunking: quebra cada documento em pedaços que a busca consegue achar sozinhos.

A regra é por estrutura, não por tamanho fixo: um pedaço por seção do Markdown (## ou ###).
Os arquivos já são escritos em seções curtas (uma aula, uma pergunta do FAQ), então cortar
por número de caracteres só partiria uma ideia no meio.

Cada pedaço carrega a fonte e o caminho de títulos até ele ("FAQ > Para quem é > Preciso de
faculdade?"). Esse contexto entra no texto que vira embedding, porque um parágrafo solto
("Não. O Módulo 05, Aula 02 discute...") não diz sobre o que é.
"""

import hashlib
import re
from dataclasses import dataclass

from rag_acelera.conteudo import Documento

TITULO = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


@dataclass(frozen=True)
class Pedaco:
    chave: str
    caminho: str
    fonte: str
    secao: str
    texto: str
    campanha: str | None

    @property
    def texto_para_embedding(self) -> str:
        cabecalho = self.fonte if not self.secao else f"{self.fonte} > {self.secao}"
        return f"{cabecalho}\n\n{self.texto}"

    @property
    def hash(self) -> str:
        """Muda quando o texto ou o contexto mudam. A ingestão só refaz o embedding nesse caso."""
        return hashlib.sha256(self.texto_para_embedding.encode()).hexdigest()


def quebrar_em_pedacos(doc: Documento) -> list[Pedaco]:
    pedacos: list[Pedaco] = []
    titulos: dict[int, str] = {}
    linhas: list[str] = []
    chaves_usadas: set[str] = set()

    def fechar() -> None:
        texto = "\n".join(linhas).strip()
        linhas.clear()
        if not texto:
            return
        secao = " > ".join(titulos[n] for n in sorted(titulos) if n > 1)
        chave = _chave_unica(f"{doc.caminho}#{secao}", chaves_usadas)
        pedacos.append(
            Pedaco(
                chave=chave,
                caminho=doc.caminho,
                fonte=doc.fonte,
                secao=secao,
                texto=texto,
                campanha=doc.campanha,
            )
        )

    for linha in doc.texto.splitlines():
        if (m := TITULO.match(linha)) is None:
            linhas.append(linha)
            continue
        fechar()
        nivel = len(m.group(1))
        titulos = {n: t for n, t in titulos.items() if n < nivel}
        titulos[nivel] = m.group(2)
    fechar()
    return pedacos


def _chave_unica(chave: str, usadas: set[str]) -> str:
    candidata, n = chave, 2
    while candidata in usadas:
        candidata, n = f"{chave}~{n}", n + 1
    usadas.add(candidata)
    return candidata
