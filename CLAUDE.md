# RAG Acelera

Chat que tira dúvidas de leads sobre o Acelera Dev e vende com copy leve. Também é projeto de portfólio de AI Engineer: qualidade e custo são medidos, não supostos.

## Onde está cada coisa

- Plano e critérios de aceite: Linear, projeto "RAG Acelera" (time PCT). Decisões e metas de qualidade e custo na PCT-6.
- Conteúdo: `~/acelera-conteudo/` (fora do repo). Leia o README de lá antes de mexer em ingestão ou prompt.
  - `base/`: o que o chat pode saber. Só arquivos com `visibilidade: publico`, e os com `campanha:` só quando a campanha está ativa em `base/fatos.yaml`.
  - `privado/` e `original/`: nunca indexar, nunca copiar para o repo, nunca mandar para o modelo.
  - `instrucoes/persona-e-tom.md`: tom de venda e red flags do chat.

## Regras

- Preço, garantia, acesso e oferta só do `fatos.yaml`. Nunca do modelo.
- Nenhum conteúdo do curso entra no repositório (nem em teste: use dados fictícios).
- Cada tarefa fecha com verificação ao vivo, não só com testes. Os cenários estão na issue do Linear.
- Branch com o nome que o Linear sugere (`guilhermepcstore/pct-N-...`). Nada direto na `main`. Sem `Co-Authored-By` nos commits.

## Comandos

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
docker compose up -d --wait
uv run --env-file .env uvicorn rag_acelera.main:app --reload
```
