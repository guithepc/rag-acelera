# RAG Acelera

<p align="center"><img alt="Python" src="https://img.shields.io/badge/Python-3.13-3767A8?style=flat-square&labelColor=1B2632&logo=python&logoColor=white"> <img alt="Claude" src="https://img.shields.io/badge/LLM-Claude_Opus_5.5-D97757?style=flat-square&labelColor=1B2632&logo=anthropic&logoColor=white"> <img alt="pgvector" src="https://img.shields.io/badge/vetores-pgvector-336791?style=flat-square&labelColor=1B2632&logo=postgresql&logoColor=white"> <img alt="RAG" src="https://img.shields.io/badge/busca-h%C3%ADbrida_(RRF)-5B5BD6?style=flat-square&labelColor=1B2632"> <img alt="pyright strict" src="https://img.shields.io/badge/pyright-strict-2F8A5B?style=flat-square&labelColor=1B2632"></p>

Chat no estilo ChatGPT que tira dúvidas de quem está pensando em entrar no [Acelera Dev](https://aceleradev.com.br) e ajuda a pessoa a decidir se o curso é para ela.

Por baixo, é um **RAG** (Retrieval-Augmented Generation): a pergunta busca os trechos certos da base num banco vetorial, e só eles vão para o Claude. Qualidade e custo foram **medidos, não supostos**: a estratégia de busca foi escolhida com um eval, e o RAG foi comparado lado a lado com a alternativa mais simples (pôr a base inteira no prompt).

| | |
|---|---|
| **Busca** | recall@5 de 96% e MRR de 0,88 em 24 perguntas de leads |
| **Custo por pergunta** | US$ 0,011 com cache quente; US$ 0,030 com cache frio (2,5x menos que a base inteira no prompt) |
| **Primeira palavra na tela** | ~1,4 s, dos quais ~0,2 s são a busca |
| **Conteúdo pago** | nunca entra no índice, por construção |

## Arquitetura

### Visão geral

![Arquitetura do RAG Acelera](docs/arquitetura/visao-geral.png)

**Ingestão.** Lê só os arquivos marcados como públicos. As transcrições das aulas nunca são lidas, então não têm como chegar à OpenAI, ao banco ou ao Claude. Cada seção do Markdown vira um pedaço, com o caminho de títulos junto ("FAQ > Para quem é > Preciso de faculdade?"), porque um parágrafo solto não diz sobre o que é. Só o que mudou ganha embedding novo: rodar de novo não custa nada e não duplica.

**Cada pergunta.** A busca procura de duas formas ao mesmo tempo. Por **significado** (vetor): "ninguém me chama" acha a aula de currículo sem nenhuma palavra em comum com ela. Por **palavra** (full-text do Postgres, sem acento): acha termos exatos como "ATS" e "LaTeX". As duas listas são fundidas, e os 5 melhores pedaços vão para o Claude junto com a parte fixa do prompt.

### 1. Ingestão

<p align="center"><img src="docs/arquitetura/1-ingestao.png" alt="Fluxo 1: ingestão" width="860"></p>

### 2. Uma pergunta

<p align="center"><img src="docs/arquitetura/2-pergunta.png" alt="Fluxo 2: uma pergunta" width="860"></p>

### 3. Busca híbrida

<p align="center"><img src="docs/arquitetura/3-busca.png" alt="Fluxo 3: busca híbrida" width="860"></p>

### 4. Prompt caching

<p align="center"><img src="docs/arquitetura/4-cache.png" alt="Fluxo 4: prompt caching" width="860"></p>

### Por que essas escolhas (com os números)

**Busca híbrida, mas com o texto valendo pouco.** O padrão de mercado (fundir vetor e texto com o mesmo peso) ficou *pior* que só vetor: em perguntas de linguagem natural, o full-text casa palavras soltas e empurra pedaços errados para cima. Com peso 0,1, ele vira desempate.

| Estratégia | recall@1 | recall@5 | MRR |
|---|---|---|---|
| só vetor | 0,79 | 0,96 | 0,85 |
| vetor + texto, pesos iguais | 0,67 | 0,92 | 0,76 |
| **vetor + texto com peso 0,1** | **0,83** | **0,96** | **0,88** |

**RAG em vez de pôr a base inteira no prompt.** A base pública tem só ~13 mil tokens e caberia inteira no contexto. Por isso as duas versões continuam no código (`MODO_BASE=rag|contexto`) e foram comparadas com as mesmas perguntas:

| | Base inteira no prompt | RAG |
|---|---|---|
| Cache frio | US$ 0,076 | **US$ 0,030** |
| Cache quente | US$ 0,011 | US$ 0,011 |
| Primeira palavra | **1,2 s** | 1,4 s |
| Se a base crescer 10x | custo e latência crescem junto | continua mandando 5 pedaços |

Com cache quente, os dois empatam, porque ~70% do custo é a resposta gerada, não o contexto. O RAG ganha quando o cache está frio (pouco tráfego) e quando a base cresce. O que ele perde: com a base inteira, o modelo cruza referências de mais aulas.

### Cache

A parte fixa do prompt (persona, regras e fatos) vem primeiro e é marcada para cache; os pedaços e a conversa vêm depois. Preço, garantia e oferta ficam na parte fixa e **nunca vêm da busca**, então uma busca ruim não tem como trazer um preço errado.

Detalhes e as decisões de cada etapa: [docs/arquitetura.md](docs/arquitetura.md).

## Stack

Python 3.13 · FastAPI (streaming SSE) · Claude Opus 5.5 · OpenAI embeddings · Postgres 17 + pgvector · psycopg 3 · uv · ruff · pyright strict · pytest · GitHub Actions (com Postgres no CI)

## Rodar localmente

Pré-requisitos: [uv](https://docs.astral.sh/uv/) e Docker.

```bash
cp .env.example .env             # depois coloque ANTHROPIC_API_KEY e OPENAI_API_KEY no .env
uv sync                          # instala Python 3.13 e as dependências
docker compose up -d --wait      # Postgres + pgvector na porta 5433
uv run --env-file .env python -m rag_acelera.ingestao   # indexa a base (rode quando o conteúdo mudar)
uv run --env-file .env uvicorn rag_acelera.main:app --reload
```

Teste: `curl localhost:8000/health` deve responder `{"status":"ok"}`.

Conversar com o chat (resposta em streaming, eventos SSE):

```bash
curl -N localhost:8000/chat -H 'content-type: application/json' \
  -d '{"mensagens":[{"papel":"user","conteudo":"Quanto custa?"}]}'
```

Cada pergunta é registrada em `registros/conversas.jsonl` com tokens, custo, latência e os pedaços usados.

Para comparar com a base inteira no prompt (sem banco), use `MODO_BASE=contexto`.

Medir a busca (recall@k e MRR por estratégia, lê `CONTEUDO_DIR/eval/busca.yaml`):

```bash
uv run --env-file .env python -m rag_acelera.avaliar_busca
```

Os diagramas são gerados por código (`docs/arquitetura/desenhar.py`). Para mudar, edite o script e rode `uv run python docs/arquitetura/desenhar.py`.

## Checagens

As mesmas que rodam no CI em cada PR. Os testes do índice precisam do Postgres no ar (sem ele, são pulados):

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
```

## Conteúdo

O conteúdo do curso **não fica neste repositório**. Ele fica numa pasta privada (`CONTEUDO_DIR`, veja `.env.example`), e só a parte pública dela é indexada. Os testes usam conteúdo fictício.
