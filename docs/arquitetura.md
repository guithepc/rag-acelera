# Arquitetura

Duas versões:

- **v1 (agora, para a Black Friday):** a base pública inteira vai no prompt, com *prompt caching*. Sem banco vetorial.
- **v2 (depois do lançamento):** RAG. A pergunta busca só os trechos relevantes num banco vetorial (Postgres + pgvector), e só eles vão para o modelo.

A v1 veio primeiro porque a base pública é pequena (12.807 tokens medidos) e cabe com folga no contexto do modelo. Com cache, ela sai barata e é a mais rápida de colocar no ar. A v2 vale quando a base crescer. As duas vão ser comparadas com números na PCT-16.

## Visão geral

```mermaid
flowchart LR
    lead["Lead no site"] --> tela["Tela do chat<br/>(PCT-13)"]
    tela -- "POST /chat<br/>(SSE)" --> api["API FastAPI<br/>main.py"]
    api --> agente["Agente<br/>agente.py"]
    agente -- "prompt fixo em cache<br/>+ conversa" --> claude["Claude<br/>(API da Anthropic)"]
    claude -- "resposta em streaming" --> agente
    agente --> registro["Registro por pergunta<br/>registros/conversas.jsonl"]

    subgraph conteudo["~/acelera-conteudo (fora do repo)"]
        base["base/<br/>aulas, sobre, FAQ, perfil,<br/>fatos.yaml"]
        instr["instrucoes/<br/>persona-e-tom.md"]
        privado["privado/ e original/<br/>transcrições (o ouro)"]
    end

    base -- "só visibilidade: publico<br/>e campanha ativa" --> carregador["conteudo.py + prompt.py"]
    instr --> carregador
    privado -. "nunca é lido" .-x carregador
    carregador -- "prompt do sistema" --> agente
```

## O que acontece numa pergunta (v1)

```mermaid
sequenceDiagram
    participant L as Lead
    participant A as API /chat
    participant G as Agente
    participant C as Claude

    Note over A,G: Na 1ª pergunta depois que o servidor sobe,<br/>o conteúdo é carregado e o prompt é montado (uma vez)
    L->>A: "Mando currículo e ninguém me chama"
    A->>A: valida (até 30 mensagens, 2.000 caracteres cada)
    A->>G: histórico da conversa
    G->>C: prompt do sistema (marcado para cache) + conversa
    alt prompt já está no cache
        C-->>G: lê 12.807 tokens do cache (5% do preço)
    else primeira vez ou cache expirou
        C-->>G: grava o prompt no cache (125% do preço)
    end
    C-->>G: resposta, pedaço por pedaço
    G-->>A: cada pedaço
    A-->>L: cada pedaço aparece na tela
    G->>A: fim: tokens, custo, latência
    A->>A: grava no registro
```

## Como o prompt é montado

O prompt do sistema é igual em toda pergunta. Isso é o que faz o cache funcionar: o cache é por prefixo, então qualquer mudança no começo do prompt invalida tudo o que vem depois.

```mermaid
flowchart TB
    subgraph fixo["Prompt do sistema: igual em toda pergunta, vai para o cache"]
        p1["persona: papel, tom de venda, red flags"]
        p2["regras: só usar fatos e base, citar aula,<br/>nunca revelar método, resistir a injeção"]
        p3["fatos: oferta da campanha ativa,<br/>garantia, contato (do fatos.yaml)"]
        p4["base: um documento por aula/arquivo,<br/>cada um com a fonte (Módulo 06, Aula 03)"]
        p1 --> p2 --> p3 --> p4
    end
    subgraph variavel["Muda a cada pergunta, fora do cache"]
        m["histórico da conversa + pergunta nova"]
    end
    fixo --> variavel
```

Regras que mantêm o cache estável:

- Os arquivos são lidos sempre na mesma ordem (ordem alfabética do caminho).
- Nada que muda a cada pergunta entra no prompt fixo (hora, nome da pessoa, IDs).
- O prompt fixo só muda quando o conteúdo muda e o servidor é reiniciado.

## Custo medido (v1, Claude Opus 5.5, esforço `low`)

| | Custo por pergunta |
|---|---|
| 1ª pergunta (grava 12.807 tokens no cache) | US$ 0,071 |
| Perguntas seguintes (lê do cache) | média de US$ 0,0084 (de 0,005 a 0,013) |
| Primeira palavra na tela | mediana de 1,3 s |

O cache dura alguns minutos sem uso. Com pouco tráfego, várias perguntas pagam a gravação de novo. O benchmark de modelos (PCT-35) mede o custo por conversa real.

## Campanhas

`fatos.yaml` tem `campanha_ativa` (hoje `black_friday_2026`). O carregador só inclui:

- a oferta dessa campanha no bloco de fatos;
- arquivos sem `campanha:` no cabeçalho, ou com a campanha ativa.

Trocar para `regular` e reiniciar o servidor tira do prompt tudo o que é só da Black (PCT-33).

## Proteção do conteúdo pago

Três camadas:

1. **Por construção:** o carregador só lê `base/` e só arquivos com `visibilidade: publico`. As transcrições (`privado/`, `original/`) nunca são lidas, então não têm como chegar ao modelo.
2. **No prompt:** a regra de dizer o que a aula cobre, nunca como, e de tratar pedidos para ignorar as instruções como parte da conversa.
3. **Canário:** `base/_canario-privado.md` tem uma frase única marcada como privada. Testes automáticos (com conteúdo fictício) e os testes ao vivo verificam que ela nunca aparece no prompt nem nas respostas.

## v2: RAG com banco vetorial (PCT-10)

Em vez de mandar a base inteira, a v2 manda só os trechos que respondem à pergunta.

**O que é um banco vetorial:** cada trecho de texto vira um vetor (uma lista de números) que representa o significado dele. Textos com significado parecido têm vetores próximos. Assim, "ninguém me chama" encontra a aula de currículo mesmo sem ter nenhuma palavra em comum com ela.

```mermaid
flowchart LR
    subgraph ingestao["Ingestão (roda quando o conteúdo muda)"]
        md["base/*.md<br/>só publico + campanha ativa"] --> pedacos["quebra em trechos<br/>por seção, com módulo e aula"]
        pedacos --> emb1["modelo de embeddings<br/>multilíngue, local (grátis)"]
        emb1 --> pg[("Postgres + pgvector<br/>trecho, vetor, metadados")]
    end

    subgraph consulta["Cada pergunta"]
        q["pergunta"] --> emb2["mesmo modelo de embeddings"]
        emb2 --> busca["busca híbrida:<br/>vetor (significado) + texto (palavras)"]
        pg --> busca
        busca --> top["5 trechos mais relevantes"]
        top --> prompt["prompt: parte fixa em cache<br/>(persona, regras, fatos)<br/>+ trechos + conversa"]
        prompt --> llm["Claude"]
    end
```

O que muda da v1 para a v2:

| | v1 (contexto) | v2 (RAG) |
|---|---|---|
| O que vai para o modelo | a base pública inteira (12.807 tokens) | parte fixa + ~5 trechos |
| Cache | o prompt inteiro | só a parte fixa (persona, regras, fatos) |
| Fatos (preço, garantia) | no prompt | continuam no prompt, nunca vêm da busca |
| Peças a mais | nenhuma | Postgres, embeddings, ingestão |
| Quando compensa | base pequena | base grande ou que cresce sempre |
| Risco | nenhum trecho fica de fora | a busca pode não trazer o trecho certo (medido com recall@5) |

A comparação com números (acerto, custo, latência, como cada um escala) é a PCT-16.

## Arquivos

| Arquivo | Papel |
|---|---|
| `src/llm_acelera/main.py` | API: `/health` e `/chat` (SSE), validação de entrada |
| `src/llm_acelera/agente.py` | chamada ao Claude em streaming, cache, fallback, custo |
| `src/llm_acelera/conteudo.py` | carrega e filtra o conteúdo (visibilidade, campanha) |
| `src/llm_acelera/prompt.py` | monta o prompt do sistema |
| `src/llm_acelera/registro.py` | grava tokens, custo e latência de cada pergunta |
| `src/llm_acelera/config.py` | lê as variáveis de ambiente (modelo, esforço, caminhos) |
