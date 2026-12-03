# Conversation

The lead opens the page, picks a suggestion or writes their own question and sees the answer appear little by little. If the server goes down, they see a friendly message, the question goes back to the field and the page stays usable.

## Sub-features

- `home`: title, active campaign and checkout button from `/page`.
- `streaming`: the answer appears in pieces while the model writes.
- `backend-down`: a network failure becomes a friendly message without locking the page.

## How to get to it (user POV)

- Open `/` and click a suggestion (`É pra mim?`).
- Open `/`, type in the `Sua pergunta` field and press Enter or the `Enviar` button.

## Driving it with verify.py

Preconditions: server started by the script; fresh browser context.

- **Home page.** Open `/`. Run `verify.py home`. The title "Onde a sua carreira está travando hoje?" is visible, `#campaign` shows the active campaign and `Garantir vaga` points to an `https://` URL.
- **Smooth streaming with sound.** Click `É pra mim?`. Run `verify.py streaming`. The text grows word by word: `max_jump` ≤ 20 characters between 40 ms samples (before the word-by-word revealer it was 29, median 17), the final text is over 80 characters and `sounds_played` ≥ 2 (Enter sound plus typing keys, counted on `AudioBufferSourceNode.start`).
- **Server down.** Stop the server and send "Quanto custa?". Run `verify.py backend-down`. "Não consegui falar com o servidor agora…" appears, the question goes back to the field and `Enviar` is enabled.

## Gotchas

- `backend-down` only runs with a server started by the script. With `--url` it is refused on purpose.
- The first question of each instance writes the prompt cache and takes longer. The wait limit is 90 s.
- The page does not show pieces the moment they arrive. A revealer releases word by word at about 48 letters per second and speeds up when the backlog exceeds about 6 s of text. So the answer finishes on screen a few seconds after the stream ends.
- If a word with markup (`**Currículo**`, `- **Item**`) is longer than the saved letter budget, the revealer could stall. The journey catches that by timeout. It happened once and was fixed.
- An exception in `app.js` keeps `/page` from filling `#campaign`. The journey fails by timeout and the `pageerror` shows in `console_errors`.
