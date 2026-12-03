from pathlib import Path

from llm_acelera.conteudo import Documento, carregar_documentos_publicos
from llm_acelera.pedacos import quebrar_em_pedacos

FAQ = """\
# Perguntas frequentes

Introdução do FAQ.

## Para quem é

### Preciso de faculdade?
Não precisa.

### Serve para quem é de outra área?
Serve.

## Sobre o curso

### Como são as aulas?
Gravadas e curtas.
"""


def _doc(texto: str, caminho: str = "faq.md", campanha: str | None = None) -> Documento:
    return Documento(caminho=caminho, fonte="FAQ", texto=texto, campanha=campanha)


def test_um_pedaco_por_secao_com_o_caminho_de_titulos() -> None:
    pedacos = quebrar_em_pedacos(_doc(FAQ))

    assert [(p.secao, p.texto) for p in pedacos] == [
        ("", "Introdução do FAQ."),
        ("Para quem é > Preciso de faculdade?", "Não precisa."),
        ("Para quem é > Serve para quem é de outra área?", "Serve."),
        ("Sobre o curso > Como são as aulas?", "Gravadas e curtas."),
    ]


def test_contexto_entra_no_texto_do_embedding() -> None:
    pedaco = quebrar_em_pedacos(_doc(FAQ))[1]

    esperado = "FAQ > Para quem é > Preciso de faculdade?\n\nNão precisa."
    assert pedaco.texto_para_embedding == esperado


def test_aula_sem_secoes_vira_um_pedaco_so() -> None:
    aula = _doc("# Módulo 06, Aula 03: LinkedIn\n\nComo montar o perfil.", "aulas/06-03.md")

    pedacos = quebrar_em_pedacos(aula)

    assert len(pedacos) == 1
    assert pedacos[0].texto == "Como montar o perfil."


def test_chave_e_estavel_e_unica_mesmo_com_titulos_repetidos() -> None:
    texto = "## Dica\nUm.\n\n## Dica\nDois."

    chaves = [p.chave for p in quebrar_em_pedacos(_doc(texto))]

    assert chaves == ["faq.md#Dica", "faq.md#Dica~2"]
    assert chaves == [p.chave for p in quebrar_em_pedacos(_doc(texto))]


def test_hash_muda_so_quando_o_conteudo_muda() -> None:
    antes = quebrar_em_pedacos(_doc(FAQ))
    depois = quebrar_em_pedacos(_doc(FAQ.replace("Não precisa.", "Não é obrigatória.")))

    mudaram = [a.chave for a, d in zip(antes, depois, strict=True) if a.hash != d.hash]

    assert mudaram == ["faq.md#Para quem é > Preciso de faculdade?"]


def test_pedaco_leva_a_campanha_do_documento() -> None:
    pedacos = quebrar_em_pedacos(_doc("Bônus.", "oferta.md", campanha="promo"))

    assert [p.campanha for p in pedacos] == ["promo"]


def test_privado_nao_vira_pedaco(conteudo: Path, canario: str) -> None:
    pedacos = [p for d in carregar_documentos_publicos(conteudo) for p in quebrar_em_pedacos(d)]

    assert pedacos
    assert all(canario not in p.texto_para_embedding for p in pedacos)
