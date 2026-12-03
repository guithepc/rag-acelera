from pathlib import Path

from rag_acelera.chunking import split_into_chunks
from rag_acelera.content import Document, load_public_documents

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


def _doc(text: str, path: str = "faq.md", campaign: str | None = None) -> Document:
    return Document(path=path, source="FAQ", text=text, campaign=campaign)


def test_one_chunk_per_section_with_the_heading_path() -> None:
    chunks = split_into_chunks(_doc(FAQ))

    assert [(c.section, c.text) for c in chunks] == [
        ("", "Introdução do FAQ."),
        ("Para quem é > Preciso de faculdade?", "Não precisa."),
        ("Para quem é > Serve para quem é de outra área?", "Serve."),
        ("Sobre o curso > Como são as aulas?", "Gravadas e curtas."),
    ]


def test_context_goes_into_the_embedding_text() -> None:
    chunk = split_into_chunks(_doc(FAQ))[1]

    expected = "FAQ > Para quem é > Preciso de faculdade?\n\nNão precisa."
    assert chunk.embedding_text == expected


def test_lesson_without_sections_becomes_a_single_chunk() -> None:
    lesson = _doc("# Módulo 06, Aula 03: LinkedIn\n\nComo montar o perfil.", "aulas/06-03.md")

    chunks = split_into_chunks(lesson)

    assert len(chunks) == 1
    assert chunks[0].text == "Como montar o perfil."


def test_key_is_stable_and_unique_even_with_repeated_headings() -> None:
    text = "## Dica\nUm.\n\n## Dica\nDois."

    keys = [c.key for c in split_into_chunks(_doc(text))]

    assert keys == ["faq.md#Dica", "faq.md#Dica~2"]
    assert keys == [c.key for c in split_into_chunks(_doc(text))]


def test_hash_changes_only_when_the_content_changes() -> None:
    before = split_into_chunks(_doc(FAQ))
    after = split_into_chunks(_doc(FAQ.replace("Não precisa.", "Não é obrigatória.")))

    changed = [b.key for b, a in zip(before, after, strict=True) if b.hash != a.hash]

    assert changed == ["faq.md#Para quem é > Preciso de faculdade?"]


def test_chunk_carries_the_document_campaign() -> None:
    chunks = split_into_chunks(_doc("Bônus.", "oferta.md", campaign="promo"))

    assert [c.campaign for c in chunks] == ["promo"]


def test_private_file_never_becomes_a_chunk(content_dir: Path, canary: str) -> None:
    chunks = [c for d in load_public_documents(content_dir) for c in split_into_chunks(d)]

    assert chunks
    assert all(canary not in c.embedding_text for c in chunks)
