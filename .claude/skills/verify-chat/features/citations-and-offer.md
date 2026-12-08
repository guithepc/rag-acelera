# Citations and offer

When the answer cites a lesson ("Módulo 06, Aula 02"), the citation is highlighted in the text and the "onde o Acelera resolve isso" table appears with the lesson's title and duration. When the answer talks about price, the offer card appears with values from `fatos.yaml` and the sales page button.

## Sub-features

- `citation`: highlighted citations (`.citation`) and a `.sources` table with only lessons that exist in `/page`.
- `offer`: `.offer` card with price, installments, access, guarantee and the sales page button.

## How to get to it (user POV)

- Ask about a module or a lesson.
- Ask the price (`Quanto custa?`).

## Driving it with verify.py

Preconditions: server started by the script; content with public lessons in Módulo 06.

- **Citation.** Ask "O que tem no Módulo 06? Me fala de uma aula específica.". Run `verify.py citation`. `sources` lists at least one lesson as `módulo 06 · NN | title | duration`, and `citations_in_text` shows the highlighted citations.
- **Offer.** Ask `Quanto custa?`. Run `verify.py offer`. There is exactly one card. With a price in `fatos.yaml`: the cash price and installments. Without one (waitlist): `card_titulo` and `card_detalhe`. The button text is the offer's `botao` (e.g. `Entrar na lista de espera`) and it opens `pagina_vendas` with the chatbot UTMs.

## Gotchas

- The table uses the module and lesson numbers the model cited and looks up title and duration in `/page`. If the model cites a lesson that does not exist, it stays out of the table. That is on purpose.
- The card appears when the text has "R$ <number>" or the sales page link. If the active campaign has no price or sales page (the regular offer has none yet), the card does not appear and the `offer` journey fails. That is the signal that `fatos.yaml` is incomplete.
