# Mobile and theme

At 390 px the home page fits without scrolling, has no horizontal scroll, the rainbow glow comes down from the top and the message field sits at the bottom. The theme button switches between light and dark and remembers the choice.

## Sub-features

- `mobile`: no horizontal scroll, the home page fits the height and the field is usable.
- `dark`: dark theme applied and remembered after a reload.

## How to get to it (user POV)

- Open the site on a phone.
- Click the moon button at the top.

## Driving it with verify.py

Preconditions: server started by the script; fresh context, light system theme.

- **Mobile.** Open at 390×844 and send "Mando currículo e ninguém me chama". Run `verify.py mobile`. `home_fits_without_scrolling` is true, `no_horizontal_scroll` is `[true, true]` (before and after the conversation) and the field is wider than 250 px.
- **Dark theme.** Click `Alternar tema claro e escuro`, reload and open at 390 px. Run `verify.py dark`. The background is `rgb(18, 18, 18)` and `persisted_after_reload` is true.

## Gotchas

- On a phone only three suggestions show (`É pra mim?`, `O que tem em cada módulo?`, `Quando abrem as vagas?`). The other two are hidden so the page fits.
- The theme lives in `localStorage` (`theme`). In a fresh context it does not exist, and the page follows the system theme.
