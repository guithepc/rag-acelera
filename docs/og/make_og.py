"""Builds the link preview image (Open Graph) shown by WhatsApp, Discord, LinkedIn...

    uv run python docs/og/make_og.py

Renders an HTML page that mirrors the chat's home screen (dark background, rainbow glow,
white logo, headline, chat box) with headless Chrome at 1200x630, then saves a JPEG under
300 KB (WhatsApp skips heavier previews) to src/rag_acelera/static/og.jpg.
"""

import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "rag_acelera" / "static"
OUT = STATIC / "og.jpg"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
WIDTH, HEIGHT = 1200, 630
MAX_BYTES = 300_000

# Lead-facing text stays in Portuguese.
HEADLINE = "Onde a sua carreira<br>está travando hoje?"
PLACEHOLDER = "Ex.: mando currículo pra várias vagas e ninguém me chama"
# Same gradient as --rainbow in static/style.css.
RAINBOW = (
    "linear-gradient(115deg, #F5D547 0%, #7BE495 22%, #4FD1C5 42%, "
    "#63A4FF 62%, #A78BFA 80%, #F49AC2 100%)"
)


def page(logo_svg: str) -> str:
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500&family=Newsreader:opsz,wght@6..72,400&display=block">
<style>
  * {{ margin: 0; box-sizing: border-box; }}
  html, body {{ width: {WIDTH}px; height: {HEIGHT}px; overflow: hidden; background: #121212; }}
  body {{ position: relative; font-family: "Geist", sans-serif; color: #fff; }}
  .glow {{ position: absolute; left: 50%; translate: -50% 0; border-radius: 999px;
    background: {RAINBOW}; }}
  .glow.top {{ top: -170px; width: 520px; height: 280px; filter: blur(70px); opacity: .5; }}
  .glow.behind {{ top: 372px; width: 980px; height: 210px; filter: blur(64px); opacity: .4; }}
  .logo {{ position: absolute; top: 44px; left: 56px; width: 96px; color: #fff; }}
  .logo svg {{ width: 100%; height: auto; display: block; }}
  h1 {{ position: absolute; top: 112px; width: 100%; text-align: center;
    font-family: "Newsreader", serif; font-weight: 400; font-size: 92px; line-height: 1.02;
    letter-spacing: -0.02em; }}
  .box {{ position: absolute; top: 392px; left: 50%; translate: -50% 0; width: 920px; height: 132px;
    background: #171717; border: 1.5px solid #404040; border-radius: 16px;
    padding: 28px 32px; }}
  .box p {{ font-size: 28px; color: #808080; }}
  .send {{ position: absolute; right: 22px; bottom: 22px; width: 56px; height: 56px;
    border-radius: 12px; background: #FAFAFA; display: grid; place-items: center; }}
</style></head>
<body>
  <div class="glow top"></div>
  <div class="glow behind"></div>
  <div class="logo">{logo_svg}</div>
  <h1>{HEADLINE}</h1>
  <div class="box">
    <p>{PLACEHOLDER}</p>
    <div class="send"><svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#0A0A0A"
      stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 19V5M5 12l7-7 7 7"/></svg></div>
  </div>
</body></html>"""


def main() -> None:
    logo = (STATIC / "logo.svg").read_text()
    logo = re.sub(r'\s(width|height)="[^"]*"', "", logo, count=2)
    with tempfile.TemporaryDirectory() as tmp:
        html = Path(tmp) / "og.html"
        png = Path(tmp) / "og.png"
        html.write_text(page(logo))
        subprocess.run(
            [
                CHROME,
                "--headless=new",
                "--hide-scrollbars",
                "--force-device-scale-factor=1",
                f"--window-size={WIDTH},{HEIGHT}",
                "--virtual-time-budget=8000",
                f"--screenshot={png}",
                html.as_uri(),
            ],
            check=True,
            capture_output=True,
        )
        for quality in (88, 82, 76, 70):
            subprocess.run(
                [
                    "sips",
                    "-s",
                    "format",
                    "jpeg",
                    "-s",
                    "formatOptions",
                    str(quality),
                    str(png),
                    "--out",
                    str(OUT),
                ],
                check=True,
                capture_output=True,
            )
            if OUT.stat().st_size <= MAX_BYTES:
                break
    print(f"{OUT.relative_to(ROOT)}: {OUT.stat().st_size // 1000} KB")


if __name__ == "__main__":
    main()
