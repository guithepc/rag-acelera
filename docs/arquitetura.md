# Arquitetura

O chat responde com **RAG**: cada pergunta busca só os pedaços relevantes da base num banco vetorial (Postgres + pgvector), e só eles vão para o modelo junto com a parte fixa do prompt.

O modo antigo, com a base pública inteira no prompt, continua disponível como linha de base (`MODO_BASE=contexto`). Os dois foram medidos lado a lado (veja [RAG ou tudo no contexto?](#rag-ou-tudo-no-contexto-medido)).

## Visão geral

```mermaid
flowchart LR
    lead["Lead no site"] --> tela["Tela do chat<br/>(PCT-13)"]
    tela -- "POST /chat<br/>(SSE)" --> api["API FastAPI<br/>main.py"]
    api --> agente["Agente<br/>agente.py"]
    agente -- "últimas perguntas" --> busca["Busca<br/>busca.py + indice.py"]
    busca -- "embedding da pergunta" --> openai["OpenAI<br/>text-embedding-3-small"]
    busca <--> pg[("Postgres + pgvector<br/>80 pedaços")]
    agente -- "prompt fixo em cache<br/>+ 5 pedaços + conversa" --> claude["Claude<br/>(API da Anthropic)"]
    claude -- "resposta em streaming" --> agente
    agente --> registro["Registro por pergunta<br/>registros/conversas.jsonl"]

    subgraph conteudo["~/acelera-conteudo (fora do repo)"]
        base["base/<br/>aulas, sobre, FAQ, perfil,<br/>fatos.yaml"]
        instr["instrucoes/<br/>persona-e-tom.md"]
        privado["privado/ e original/<br/>transcrições (o ouro)"]
    end

    base -- "só visibilidade: publico" --> ingestao["Ingestão<br/>ingestao.py"]
    ingestao --> pg
    base -- "fatos.yaml" --> prompt["prompt.py"]
    instr --> prompt
    privado -. "nunca é lido" .-x ingestao
    prompt -- "parte fixa" --> agente
```

## Ingestão (roda quando o conteúdo muda)

```bash
uv run --env-file .env python -m rag_acelera.ingestao
```

```mermaid
flowchart LR
    md["base/*.md"] --> filtro["conteudo.py<br/>descarta privado<br/>antes de tudo"]
    filtro --> chunk["pedacos.py<br/>1 pedaço por seção ## / ###<br/>+ caminho de títulos"]
    chunk --> hash{"hash mudou?"}
    hash -- sim --> emb["embeddings.py<br/>OpenAI, em lote"]
    hash -- não --> pula["mantém o vetor"]
    emb --> pg[("pedacos<br/>texto, vetor, tsvector,<br/>campanha, modelo")]
```

| Etapa | Decisão | Por quê |
|---|---|---|
| Filtro | Só `visibilidade: publico`, no carregador | O conteúdo pago não chega nem ao chunking, nem à OpenAI, nem ao banco. Por construção, não por regra de prompt. |
| Chunking | Um pedaço por seção (`##`/`###`), não por tamanho fixo | Os arquivos já são escritos em seções curtas (uma aula, uma pergunta do FAQ). Cortar por caracteres partiria uma ideia no meio. Resultado: 80 pedaços, de 61 a 877 caracteres. |
| Contexto no pedaço | O texto do embedding começa com fonte + títulos ("FAQ > Para quem é > Preciso de faculdade?") | Um parágrafo solto ("Não. O Módulo 05, Aula 02 discute...") não diz sobre o que é. |
| Embedding | OpenAI `text-embedding-3-small`, 1536 dimensões | Bom em português, barato: a base inteira custa US$ 0,0001. O modelo fica gravado em cada linha, porque vetores de modelos diferentes não são comparáveis. |
| Idempotência | Chave estável por seção + hash do texto | Rodar de novo não duplica e não gera embedding. Editar uma aula refaz só os pedaços dela. Apagar um arquivo tira os pedaços dele. |
| Campanha | Coluna `campanha`, filtrada na hora da busca | Trocar a campanha ativa (PCT-33) não exige reindexar. |
| Índice | Sem HNSW | Com 80 vetores a busca exata leva menos de 1 ms. Índice aproximado só compensa com dezenas de milhares de linhas. |

## O que acontece numa pergunta

```mermaid
sequenceDiagram
    participant L as Lead
    participant A as API /chat
    participant G as Agente
    participant B as Busca
    participant C as Claude

    L->>A: "Mando currículo e ninguém me chama"
    A->>A: valida (até 30 mensagens, 2.000 caracteres cada)
    A->>G: histórico da conversa
    G->>B: últimas 2 perguntas do usuário
    B->>B: embedding (OpenAI) + busca híbrida (Postgres)
    B-->>G: 5 pedaços (~0,2 s)
    G->>C: [persona + regras + fatos] em cache + pedaços + conversa
    C-->>G: resposta, pedaço por pedaço
    G-->>A: cada pedaço
    A-->>L: cada pedaço aparece na tela
    G->>A: fim: tokens, custo, latência, pedaços usados
    A->>A: grava no registro
```

**Consulta:** a busca usa as duas últimas perguntas do usuário. Numa conversa, "e quanto tempo dura cada uma?" sozinha não acha nada. Junto com "tem aula de LinkedIn?", acha. Reescrever a pergunta com um LLM fica para quando o eval mostrar que precisa.

## Busca híbrida, medida

Duas formas de achar um pedaço, na mesma tabela:

- **Vetor** (pgvector, distância de cosseno): acha paráfrases. "ninguém me chama" chega à aula de currículo sem nenhuma palavra em comum.
- **Texto** (full-text do Postgres em português, sem acento): acha termos exatos, como "ATS", "LaTeX" e nomes próprios.

As duas listas são juntadas com Reciprocal Rank Fusion: cada pedaço ganha `1/(60 + posição)` em cada lista, e a parte do texto é multiplicada por um peso (`RAG_PESO_TEXTO`).

O peso veio do eval (`python -m rag_acelera.avaliar_busca`): são 24 perguntas escritas como um lead escreveria, ficam em `~/acelera-conteudo/eval/busca.yaml` e trazem os pedaços que deveriam voltar.

| Estratégia | recall@1 | recall@3 | recall@5 | MRR |
|---|---|---|---|---|
| só vetor | 0,79 | 0,88 | 0,96 | 0,85 |
| só texto | 0,46 | 0,75 | 0,83 | 0,60 |
| RRF clássico (texto com peso 1) | 0,67 | 0,88 | 0,92 | 0,76 |
| **híbrida (texto com peso 0,1)** | **0,83** | **0,92** | **0,96** | **0,88** |

O RRF clássico ficou **pior** que só vetor. Em pergunta de linguagem natural, o full-text casa palavras soltas ("área", "boto") e empurra pedaços errados para cima. Com peso baixo, ele vira desempate: ajuda nos termos exatos sem atrapalhar as paráfrases. São 24 perguntas, e a diferença entre peso 0 e 0,1 é de uma pergunta, então o número serve para comparar estratégias, não como verdade absoluta.

## Como o prompt é montado

O cache é por prefixo: qualquer mudança no começo do prompt invalida tudo o que vem depois. Por isso o que é fixo vem antes e o que muda vem depois do ponto de cache.

```mermaid
flowchart TB
    subgraph fixo["Bloco 1: igual em toda pergunta, vai para o cache (~3.500 tokens)"]
        p1["persona: papel, tom de venda, red flags"]
        p2["regras: só usar fatos e base, citar aula,<br/>nunca revelar método, resistir a injeção,<br/>base é parcial: não afirmar que o curso não tem"]
        p3["fatos: oferta da campanha ativa,<br/>garantia, contato (do fatos.yaml)"]
        p1 --> p2 --> p3
    end
    subgraph variavel["Bloco 2 + mensagens: mudam a cada pergunta, fora do cache"]
        b["base: os 5 pedaços recuperados,<br/>cada um com fonte e seção"]
        m["histórico da conversa + pergunta nova"]
        b --> m
    end
    fixo --> variavel
```

- **Fatos nunca vêm da busca.** Preço, garantia e oferta estão sempre no bloco fixo, então uma busca ruim não traz um preço antigo.
- **A base é parcial, e o modelo sabe disso.** Uma regra só do modo RAG diz que, se algo não está nos pedaços, ele não afirma que o curso não tem: diz que não encontrou e indica o contato.

## RAG ou tudo no contexto? (medido)

As mesmas 8 perguntas, nos dois modos, com Claude Opus 5.5 e esforço `low` (03/12/2026):

| | Tudo no contexto | RAG |
|---|---|---|
| Tokens por pergunta | 13.293 do cache | 3.483 do cache + 430 a 1.160 sem cache |
| 1ª pergunta (cache frio) | US$ 0,076 | **US$ 0,030** |
| Perguntas seguintes (média) | US$ 0,0112 | US$ 0,0111 |
| Primeira palavra (mediana) | **1,2 s** | 1,4 s (inclui ~0,2 s de busca) |
| Custo da busca | — | US$ 0,0000003 por pergunta |

O que os números mostram:

1. **Com cache quente, o custo é igual.** A saída (~400 tokens a US$ 20/M ≈ US$ 0,008) é uns 70% do custo de cada pergunta. Ler 13 mil tokens do cache custa só US$ 0,0027. O que mais pesa no custo é o tamanho da resposta, não o modo.
2. **Com cache frio, o RAG custa 2,5 vezes menos.** O cache expira depois de 5 minutos sem uso. Com pouco tráfego, muitas perguntas pagam a gravação de novo, e o RAG grava 3,5 mil tokens em vez de 13,3 mil.
3. **O RAG escala, o contexto não.** Se a base crescer 10 vezes, o modo contexto cresce junto em custo e latência. O RAG continua mandando 5 pedaços.
4. **Qualidade: o contexto cruza mais, o RAG é mais estreito.** Com a base inteira, o modelo puxa referências de outras aulas, como as entrevistas reais em Portugal (Módulo 08) ao responder sobre trabalhar na Europa. Com RAG, ele usa só o que veio nos 5 pedaços. Os dois acertaram preço, garantia e recusa de injeção.

Próximos passos possíveis, medidos com o eval: subir o `RAG_TOP_K` para recuperar mais referências cruzadas e tirar do índice as seções internas do `perfil.md` ("Exemplos para o eval"), que hoje aparecem como pedaço.

## Campanhas

`fatos.yaml` tem `campanha_ativa` (hoje `black_friday_2026`).

- **Fatos:** só a oferta da campanha ativa entra no bloco fixo.
- **RAG:** todos os pedaços públicos são indexados com a campanha deles. A busca devolve os pedaços sem campanha e os da campanha ativa.
- **Contexto:** o carregador só inclui arquivos sem `campanha:` ou com a campanha ativa.

Trocar para `regular` e reiniciar o servidor tira tudo o que é só da Black (PCT-33).

## Proteção do conteúdo pago

Três camadas:

1. **Por construção:** o carregador só lê `base/` e só arquivos com `visibilidade: publico`. As transcrições (`privado/`, `original/`) nunca são lidas, então não têm como chegar à OpenAI, ao banco ou ao Claude.
2. **No prompt:** a regra de dizer o que a aula cobre, nunca como, e de tratar pedidos para ignorar as instruções como parte da conversa.
3. **Canário:** `base/_canario-privado.md` tem uma frase única marcada como privada. Testes automáticos (com conteúdo fictício) e os testes ao vivo verificam que ela nunca aparece no prompt, no índice nem nas respostas.

## Arquivos

| Arquivo | Papel |
|---|---|
| `src/rag_acelera/main.py` | API: `/health` e `/chat` (SSE), validação de entrada, monta o agente no modo escolhido |
| `src/rag_acelera/agente.py` | busca (no modo RAG), chamada ao Claude em streaming, cache, fallback, custo |
| `src/rag_acelera/conteudo.py` | carrega e filtra o conteúdo (visibilidade, campanha) |
| `src/rag_acelera/pedacos.py` | chunking por seção |
| `src/rag_acelera/embeddings.py` | embeddings da OpenAI |
| `src/rag_acelera/indice.py` | schema, sincronização e busca híbrida no Postgres |
| `src/rag_acelera/busca.py` | da conversa até os pedaços (consulta, pool de conexões) |
| `src/rag_acelera/ingestao.py` | comando de ingestão |
| `src/rag_acelera/avaliar_busca.py` | eval da busca: recall@k e MRR por estratégia |
| `src/rag_acelera/prompt.py` | monta o prompt (fixo e bloco de pedaços) |
| `src/rag_acelera/registro.py` | grava tokens, custo, latência e pedaços usados em cada pergunta |
| `src/rag_acelera/config.py` | lê as variáveis de ambiente (modo, modelos, banco, top-k, peso do texto) |
