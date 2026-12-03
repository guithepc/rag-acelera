#!/usr/bin/env -S uv run --no-project --with playwright python -I
"""Live check of the chat page: drives the real UI in headless Chrome against a real server.

The strings matched on the page are the Portuguese text the lead sees.
"""

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from itertools import pairwise
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[3]
JOURNEYS = ["home", "streaming", "citation", "offer", "mobile", "dark", "backend-down"]
CONNECTION_ERROR = "Não consegui falar com o servidor agora."
ANSWER_TIMEOUT_MS = 90_000
MAX_SMOOTH_JUMP = 20
COUNT_SOUNDS = """
window.__sounds = 0;
const originalStart = AudioBufferSourceNode.prototype.start;
AudioBufferSourceNode.prototype.start = function (...args) {
  window.__sounds += 1;
  return originalStart.apply(this, args);
};
"""
CAMPAIGN_LOADED = "document.getElementById('campaign').textContent.length > 0"

type TextLengthsWhileStreaming = list[int]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(port: int, log: Path) -> subprocess.Popen[bytes]:
    env_file = ROOT / ".env"
    command = ["uv", "run"]
    if env_file.exists():
        command += ["--env-file", str(env_file)]
    command += ["uvicorn", "rag_acelera.main:app", "--host", "127.0.0.1", "--port", str(port)]
    process = subprocess.Popen(
        command, cwd=ROOT, stdout=log.open("wb"), stderr=subprocess.STDOUT, start_new_session=True
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(60):
        if process.poll() is not None:
            sys.exit(f"server died on startup; see {log}")
        try:
            doctor(url)
            return process
        except OSError:
            time.sleep(0.5)
    stop_server(process)
    sys.exit(f"server not ready after 30 s; see {log}")


def stop_server(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)


def doctor(url: str) -> dict[str, object]:
    with urllib.request.urlopen(f"{url}/health", timeout=3) as r:
        health = json.load(r)
    with urllib.request.urlopen(f"{url}/page", timeout=10) as r:
        page = json.load(r)
    if health != {"status": "ok"} or not page.get("lessons"):
        lessons = len(page.get("lessons", []))
        raise OSError(f"instance not ready: health={health}, lessons={lessons}")
    return {"url": url, "campaign": page["campaign"], "lessons": len(page["lessons"])}


def ask(page: Page, text: str) -> TextLengthsWhileStreaming:
    before = page.locator(".msg-assistant").count()
    page.get_by_label("Sua pergunta").fill(text)
    page.get_by_role("button", name="Enviar").click()
    return wait_for_answer(page, before)


def wait_for_answer(page: Page, before: int) -> TextLengthsWhileStreaming:
    page.locator(".msg-assistant").nth(before).wait_for()
    return page.evaluate(
        """([index, limit]) => new Promise((resolve, reject) => {
            const item = document.querySelectorAll('.msg-assistant')[index];
            const lengths = [];
            const start = Date.now();
            const tick = () => {
                const n = item.querySelector('.text').textContent.length;
                if (lengths.at(-1) !== n) lengths.push(n);
                if (!item.classList.contains('typing')) return resolve(lengths);
                if (Date.now() - start > limit) return reject(new Error('no answer'));
                setTimeout(tick, 40);
            };
            tick();
        })""",
        [before, ANSWER_TIMEOUT_MS],
    )


def no_horizontal_scroll(page: Page) -> bool:
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def run(
    journey: str, page: Page, url: str, out: Path, server: subprocess.Popen[bytes] | None
) -> dict[str, object]:
    shot = lambda name: page.screenshot(path=out / f"{journey}-{name}.png", full_page=False)  # noqa: E731
    page.goto(url)
    page.wait_for_function(CAMPAIGN_LOADED)

    if journey == "home":
        shot("page")
        title = page.get_by_role("heading", name="Onde a sua carreira está travando hoje?")
        checkout = page.get_by_role("link", name="Garantir vaga").get_attribute("href") or ""
        return {
            "ok": title.is_visible() and checkout.startswith("https://"),
            "campaign": page.text_content("#campaign"),
            "checkout": checkout,
        }

    if journey == "streaming":
        page.get_by_role("button", name="É pra mim?").click()
        lengths = wait_for_answer(page, 0)
        shot("answer")
        sounds = page.evaluate("window.__sounds")
        jumps = [b - a for a, b in pairwise(lengths)]
        max_jump = max(jumps, default=0)
        return {
            "ok": len(lengths) >= 4
            and lengths[-1] > 80
            and max_jump <= MAX_SMOOTH_JUMP
            and sounds >= 2,
            "sounds_played": sounds,
            "lengths_seen": len(lengths),
            "final_length": lengths[-1],
            "max_jump": max_jump,
            "median_jump": sorted(jumps)[len(jumps) // 2] if jumps else 0,
        }

    if journey == "citation":
        ask(page, "O que tem no Módulo 06? Me fala de uma aula específica.")
        sources = page.locator(".msg-assistant").last.locator(".source")
        shot("answer")
        return {
            "ok": sources.count() >= 1,
            "sources": [s.replace("\n", " | ") for s in sources.all_inner_texts()],
            "citations_in_text": page.locator(".msg-assistant .citation").all_inner_texts(),
        }

    if journey == "offer":
        page.get_by_role("button", name="Quanto custa?").click()
        wait_for_answer(page, 0)
        card = page.locator(".msg-assistant .offer")
        shot("answer")
        text = card.inner_text() if card.count() else None
        return {"ok": card.count() == 1, "card": text}

    if journey == "mobile":
        page.set_viewport_size({"width": 390, "height": 844})
        page.reload()
        page.wait_for_function(CAMPAIGN_LOADED)
        shot("home")
        no_scroll_home = no_horizontal_scroll(page)
        fits = page.evaluate("document.documentElement.scrollHeight <= window.innerHeight")
        field = page.get_by_label("Sua pergunta")
        box = field.bounding_box()
        field_usable = field.is_visible() and box is not None and box["width"] > 250
        ask(page, "Mando currículo e ninguém me chama")
        shot("conversation")
        no_scroll_after = no_horizontal_scroll(page)
        return {
            "ok": no_scroll_home and fits and field_usable and no_scroll_after,
            "home_fits_without_scrolling": fits,
            "no_horizontal_scroll": [no_scroll_home, no_scroll_after],
            "field_usable": field_usable,
        }

    if journey == "dark":
        page.get_by_role("button", name="Alternar tema claro e escuro").click()
        background = page.evaluate("getComputedStyle(document.body).backgroundColor")
        shot("desktop")
        page.set_viewport_size({"width": 390, "height": 844})
        page.reload()
        page.wait_for_function(CAMPAIGN_LOADED)
        shot("mobile")
        persisted = page.evaluate("document.documentElement.dataset.theme") == "dark"
        return {
            "ok": background == "rgb(18, 18, 18)" and persisted,
            "background": background,
            "persisted_after_reload": persisted,
        }

    if journey == "backend-down":
        if server is None:
            return {"ok": False, "skipped": "needs a server started by this script (no --url)"}
        stop_server(server)
        question = "Quanto custa?"
        page.get_by_label("Sua pergunta").fill(question)
        page.get_by_role("button", name="Enviar").click()
        error = page.locator(".msg-assistant .error")
        error.wait_for(timeout=15_000)
        shot("error")
        restored = page.get_by_label("Sua pergunta").input_value() == question
        unlocked = page.get_by_role("button", name="Enviar").is_enabled()
        return {
            "ok": CONNECTION_ERROR in error.inner_text() and restored and unlocked,
            "message": error.inner_text(),
            "question_back_in_field": restored,
            "send_button_enabled": unlocked,
        }

    raise SystemExit(f"unknown journey: {journey}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("journeys", nargs="*", default=JOURNEYS)
    parser.add_argument("--url", help="drive an instance that is already running (no start/stop)")
    parser.add_argument("--doctor", action="store_true")
    args = parser.parse_args()

    out = ROOT / "logs" / "verify-chat" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)

    if args.url:
        print(json.dumps(doctor(args.url), ensure_ascii=False))
        if args.doctor:
            return

    report: dict[str, object] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            for journey in args.journeys:
                server = None
                url = args.url
                if not url:
                    port = free_port()
                    server = start_server(port, out / f"{journey}-server.log")
                    url = f"http://127.0.0.1:{port}"
                    if args.doctor:
                        print(json.dumps(doctor(url), ensure_ascii=False))
                        stop_server(server)
                        return
                context = browser.new_context(
                    viewport={"width": 1440, "height": 900}, color_scheme="light"
                )
                context.add_init_script(COUNT_SOUNDS)
                page = context.new_page()
                console_errors: list[str] = []
                page.on(
                    "console",
                    lambda m, e=console_errors: e.append(m.text) if m.type == "error" else None,
                )
                page.on("pageerror", lambda err, e=console_errors: e.append(f"pageerror: {err}"))
                try:
                    result = run(journey, page, url, out, server)
                except Exception as err:
                    page.screenshot(path=out / f"{journey}-failure.png")
                    result = {"ok": False, "error": repr(err)}
                finally:
                    context.close()
                    if server:
                        stop_server(server)
                if journey != "backend-down":
                    result["console_errors"] = console_errors
                    result["ok"] = bool(result["ok"]) and not console_errors
                report[journey] = result
                verdict = "PASS" if result["ok"] else "FAIL"
                print(f"{verdict} {journey}: {json.dumps(result, ensure_ascii=False)}")
        finally:
            browser.close()

    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"evidence: {out}")
    sys.exit(0 if all(r["ok"] for r in report.values()) else 1)


if __name__ == "__main__":
    main()
