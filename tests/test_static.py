import re
from pathlib import Path

STATIC = Path(__file__).parents[1] / "src" / "rag_acelera" / "static"


def test_link_preview_image_exists_and_is_light_enough_for_whatsapp() -> None:
    html = (STATIC / "index.html").read_text()
    match = re.search(r'property="og:image" content="https://[^/]+/([^"?]+)', html)

    assert match, "index.html needs an absolute og:image"
    image = STATIC / match.group(1)
    assert image.exists()
    assert image.stat().st_size <= 300_000
    assert 'name="twitter:card" content="summary_large_image"' in html
