// Everything the lead reads stays in Portuguese; identifiers and comments are English.
const MAX_MESSAGES = 30;
const LETTERS_PER_SECOND = 48;
const CATCH_UP_WINDOW_S = 6;
const WORD_FADE_MS = 520;
const LONE_MARKER = /^(?:[-*•]|\d+[.)]|#{1,6})$/;
const CONNECTION_ERROR = "Não consegui falar com o servidor agora. Confere sua conexão e tenta de novo.";
// Lesson citations as the model writes them: "Módulo 06, Aula 02".
const CITATION = /M[óo]dulo\s+(\d{1,2}),?\s+Aula\s+(\d{1,2})/gi;

const el = {
  conversation: document.getElementById("conversation"),
  form: document.getElementById("prompt-form"),
  question: document.getElementById("question"),
  send: document.getElementById("send"),
  suggestions: document.getElementById("suggestions"),
  campaign: document.getElementById("campaign"),
  buy: document.getElementById("buy"),
  theme: document.getElementById("toggle-theme"),
};

// Anonymous usage analytics (see analytics.py): random IDs, no personal data.
const SALES_PLACEMENTS = ["resposta", "card", "cabecalho"];
const tracking = {
  visitor: storedId(() => localStorage, "acelera_visitor"),
  session: storedId(() => sessionStorage, "acelera_session"),
};

const chatHistory = [];
let page = { offer: {}, lessons: [], guarantee_days: null };
let lessons = new Map();
let answering = false;
const mobile = matchMedia("(max-width: 720px)");
const initialPlaceholder = el.question.placeholder;

adjustPlaceholder();
mobile.addEventListener("change", adjustPlaceholder);

loadPage();
trackVisit();

// Offer and lesson list come from /page (fatos.yaml and the content), never from the model.
async function loadPage() {
  try {
    const response = await fetch("/page");
    if (!response.ok) return;
    page = await response.json();
  } catch {
    return;
  }
  lessons = new Map(page.lessons.map((l) => [lessonKey(l.module, l.lesson), l]));
  const { offer } = page;
  if (offer.sales_url_header) {
    el.buy.href = offer.sales_url_header;
    if (offer.button_short) el.buy.textContent = offer.button_short;
    el.buy.hidden = false;
  }
  el.campaign.textContent = campaignLabel(offer);
}

function campaignLabel(offer) {
  const access = offer.access ? `acesso ${offer.access}` : "";
  if (!offer.ends_on) return [offer.name, access].filter(Boolean).join(" · ");
  const [, month, day] = offer.ends_on.split("-").map(Number);
  return `${offer.name}: ${access} até ${day}/${month}`;
}

function lessonKey(module, lesson) {
  return `${Number(module)}-${Number(lesson)}`;
}

// Without storage (private mode, blocked site data) the IDs live only in this page load.
function storedId(storage, key) {
  try {
    const saved = storage().getItem(key);
    if (saved) return saved;
    const id = newId();
    storage().setItem(key, id);
    return id;
  } catch {
    return newId();
  }
}

function newId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

function track(kind, fields = {}) {
  const payload = { ...tracking, kind };
  for (const [key, value] of Object.entries(fields)) if (value) payload[key] = value;
  const body = JSON.stringify(payload);
  try {
    if (navigator.sendBeacon?.("/events", new Blob([body], { type: "application/json" }))) return;
  } catch {}
  fetch("/events", { method: "POST", headers: { "content-type": "application/json" }, body, keepalive: true }).catch(() => {});
}

function trackVisit() {
  const params = new URLSearchParams(location.search);
  const utm = Object.fromEntries(
    ["utm_source", "utm_medium", "utm_campaign", "utm_content"].map((key) => [key, params.get(key)?.slice(0, 200)]),
  );
  track("visit", { ...utm, referrer: document.referrer.slice(0, 2000) });
}

// Clicks on links that leave the page: the sales page links carry utm_content (links.py).
function trackClick(event) {
  const link = event.target.closest?.("a[href]");
  if (!link) return;
  let url;
  try {
    url = new URL(link.href, location.href);
  } catch {
    return;
  }
  if (url.origin === location.origin) return;
  const placement = url.searchParams.get("utm_content");
  track("click", {
    placement: SALES_PLACEMENTS.includes(placement) ? placement : "outro",
    url: `${url.origin}${url.pathname}`,
  });
}

document.addEventListener("click", trackClick, { capture: true });
document.addEventListener("auxclick", (event) => {
  if (event.button === 1) trackClick(event);
}, { capture: true });

el.form.addEventListener("submit", (event) => {
  event.preventDefault();
  send(el.question.value);
});

el.question.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    send(el.question.value);
  }
});

el.question.addEventListener("input", adjustHeight);

el.suggestions.addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (button) send(button.textContent);
});

el.theme.addEventListener("click", () => {
  const darkNow =
    document.documentElement.dataset.theme === "dark" ||
    (!document.documentElement.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
  const next = darkNow ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try {
    localStorage.setItem("theme", next);
  } catch {}
});

function adjustPlaceholder() {
  if (chatHistory.length) return;
  el.question.placeholder = mobile.matches ? "Conta onde você está travando" : initialPlaceholder;
}

function adjustHeight() {
  el.question.style.height = "auto";
  el.question.style.height = `${el.question.scrollHeight}px`;
}

async function send(text) {
  const question = text.trim();
  if (!question || answering) return;

  document.body.classList.replace("start", "chatting");
  el.question.placeholder = "Responda ou pergunte outra coisa";
  el.question.value = "";
  adjustHeight();
  setBusy(true);

  addUserMessage(question);
  chatHistory.push({ role: "user", content: question });
  const bubble = addAssistantMessage();
  scrollToEnd(true);

  let answer = "";
  let failure = null;
  try {
    for await (const event of chatEvents(recentMessages(chatHistory))) {
      if (event.type === "text") {
        answer += event.text;
        bubble.update(answer);
      } else if (event.type === "error") {
        failure = event.text;
      }
    }
  } catch {
    failure = CONNECTION_ERROR;
  }

  if (failure && !answer) {
    chatHistory.pop();
    bubble.fail(failure);
    el.question.value = question;
    adjustHeight();
  } else {
    chatHistory.push({ role: "assistant", content: answer });
    await bubble.finish(answer);
    if (failure) bubble.warn(failure);
  }
  setBusy(false);
  scrollToEnd(false);
  el.question.focus();
}

// The API takes up to MAX_MESSAGES and the conversation must start with the user.
function recentMessages(messages) {
  const last = messages.slice(-MAX_MESSAGES);
  return last[0]?.role === "assistant" ? last.slice(1) : last;
}

// POST /chat streams SSE: {"type":"text"|"done"|"error", ...} per event.
async function* chatEvents(messages) {
  const response = await fetch("/chat", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ messages, ...tracking }),
  });
  if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    pending += value;
    const parts = pending.split("\n\n");
    pending = parts.pop();
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data: "));
      if (line) yield JSON.parse(line.slice(6));
    }
  }
}

function setBusy(busy) {
  answering = busy;
  el.send.disabled = busy;
}

function addUserMessage(text) {
  const item = document.createElement("li");
  item.className = "msg-user";
  const p = document.createElement("p");
  p.textContent = text;
  item.append(p);
  el.conversation.append(item);
}

function addAssistantMessage() {
  const item = document.createElement("li");
  item.className = "msg-assistant typing";
  item.innerHTML = '<span class="avatar" aria-hidden="true">A</span><div class="answer"><div class="text"></div></div>';
  el.conversation.append(item);
  const answer = item.querySelector(".answer");
  const text = item.querySelector(".text");
  const revealer = createRevealer(text);

  return {
    update(markdown) {
      revealer.receive(markdown);
    },
    async finish(markdown) {
      revealer.receive(markdown);
      await revealer.finish();
      item.classList.remove("typing");
      const sources = sourcesTable(markdown);
      if (sources) answer.append(sources);
      const offer = offerCard(markdown);
      if (offer) answer.append(offer);
      scrollToEnd(false);
    },
    fail(message) {
      revealer.stop();
      item.classList.remove("typing");
      text.innerHTML = `<p class="error">${escapeHtml(message)}</p>`;
    },
    warn(message) {
      const p = document.createElement("p");
      p.className = "error";
      p.textContent = message;
      answer.append(p);
    },
  };
}

// Reveals the streamed text word by word at a steady pace (faster when it falls behind),
// fading each word in.
function createRevealer(target) {
  let goal = "";
  let shown = 0;
  let budget = 0;
  let previous = 0;
  let ended = false;
  let frame = 0;
  let onDone = null;
  const revealedAt = [];
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const step = (now) => {
    const dt = previous ? Math.min(now - previous, 100) / 1000 : 0;
    previous = now;
    const backlog = goal.length - shown;
    const speed = reducedMotion ? 4000 : Math.max(LETTERS_PER_SECOND, backlog / CATCH_UP_WINDOW_S);
    budget += speed * dt;

    let upTo = shown;
    let waitingForText = false;
    for (;;) {
      const boundary = nextBoundary(goal, upTo, ended);
      waitingForText = boundary === null;
      if (waitingForText || boundary - upTo > budget) break;
      budget -= boundary - upTo;
      upTo = boundary;
    }

    if (upTo > shown) {
      shown = upTo;
      draw(now);
      scrollToEnd(false);
    } else if (waitingForText) {
      budget = Math.min(budget, 14);
    }

    if (ended && shown >= goal.length) {
      frame = 0;
      setTimeout(() => onDone?.(), reducedMotion ? 0 : WORD_FADE_MS * 0.6);
      return;
    }
    frame = requestAnimationFrame(step);
  };

  const draw = (now) => {
    target.innerHTML = render(closeBold(goal.slice(0, shown)));
    const walker = document.createTreeWalker(target, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    let index = 0;
    for (const node of nodes) {
      const parts = node.data.split(/(\s+)/);
      let anyNew = false;
      const fragment = document.createDocumentFragment();
      for (const part of parts) {
        if (!part.trim()) {
          fragment.append(part);
          continue;
        }
        revealedAt[index] ??= now;
        const age = now - revealedAt[index];
        index += 1;
        if (age >= WORD_FADE_MS) {
          fragment.append(part);
          continue;
        }
        anyNew = true;
        const word = document.createElement("span");
        word.className = "word";
        word.style.animationDelay = `${-age}ms`;
        word.textContent = part;
        fragment.append(word);
      }
      if (anyNew) node.replaceWith(fragment);
    }
  };

  return {
    receive(markdown) {
      goal = markdown;
      if (!frame && !ended) frame = requestAnimationFrame(step);
    },
    finish() {
      ended = true;
      return new Promise((resolve) => {
        onDone = resolve;
        if (!frame) frame = requestAnimationFrame(step);
      });
    },
    stop() {
      cancelAnimationFrame(frame);
      frame = 0;
    },
  };
}

// End of the next whole word, skipping lone list markers so "- **Item**" appears at once.
// Returns null while the last word may still be growing.
function nextBoundary(text, from, ended) {
  let i = from;
  while (i < text.length && /\s/.test(text[i])) i += 1;
  if (i >= text.length) return ended && i > from ? i : null;
  for (;;) {
    let end = i;
    while (end < text.length && !/\s/.test(text[end])) end += 1;
    if (end >= text.length && !ended) return null;
    if (!LONE_MARKER.test(text.slice(i, end)) || end >= text.length) return end;
    i = end;
    while (i < text.length && /\s/.test(text[i])) i += 1;
    if (i >= text.length) return ended ? i : null;
  }
}

function closeBold(markdown) {
  return (markdown.match(/\*\*/g)?.length ?? 0) % 2 ? `${markdown}**` : markdown;
}

function scrollToEnd(always) {
  const near = window.innerHeight + window.scrollY >= document.body.scrollHeight - 160;
  if (always || near) window.scrollTo({ top: document.body.scrollHeight });
}

// Only lessons that exist in /page make it into the table: an invented citation is dropped.
function sourcesTable(markdown) {
  const cited = new Map();
  for (const [, module, lesson] of markdown.matchAll(CITATION)) {
    const found = lessons.get(lessonKey(module, lesson));
    if (found) cited.set(lessonKey(module, lesson), found);
  }
  if (cited.size === 0) return null;

  const table = document.createElement("div");
  table.className = "sources";
  table.innerHTML = `<div class="sources-header"><span>onde o Acelera resolve isso</span><span>${cited.size}</span></div>`;
  for (const l of cited.values()) {
    const row = document.createElement("div");
    row.className = "source";
    row.innerHTML =
      `<span class="source-ref">módulo ${escapeHtml(l.module)} · ${escapeHtml(l.lesson)}</span>` +
      `<span class="source-title">${escapeHtml(l.title ?? "")}</span>` +
      (l.duration ? `<span class="source-duration">${escapeHtml(l.duration)}</span>` : "");
    table.append(row);
  }
  return table;
}

// When the answer talks about price or points to the button, the card shows the values and
// text from fatos.yaml (via /page), not what the model wrote. Without a price (e.g. the waitlist)
// it shows the card text from fatos.yaml instead.
function offerCard(markdown) {
  const { offer } = page;
  if (!offer.sales_url_card || !offer.button) return null;
  const hasPrice = offer.price != null;
  if (!hasPrice && !offer.card_title) return null;
  const salesHost = new URL(offer.sales_url_card).host;
  const aboutBuying =
    (hasPrice && /R\$\s?\d/.test(markdown)) ||
    markdown.toLowerCase().includes(offer.button.toLowerCase()) ||
    markdown.includes(salesHost);
  if (!aboutBuying) return null;

  const [summary, detail] = hasPrice ? priceSummary() : [escapeHtml(offer.card_title), offer.card_detail ?? ""];
  const card = document.createElement("div");
  card.className = "offer";
  card.innerHTML =
    `<div><div class="offer-price">${summary}</div>` +
    `<div class="offer-items">${escapeHtml(detail)}</div></div>` +
    `<a class="btn" href="${escapeHtml(offer.sales_url_card)}" target="_blank" rel="noopener">${escapeHtml(offer.button)}</a>`;
  return card;
}

// [price line as HTML, details as text] for an offer with a price.
function priceSummary() {
  const { offer, guarantee_days: guarantee } = page;
  const price = new Intl.NumberFormat("pt-BR", {
    style: "currency",
    currency: "BRL",
    minimumFractionDigits: Number.isInteger(offer.price) ? 0 : 2,
  }).format(offer.price);
  const installments = offer.installments ? ` ou ${offer.installments.split(" (")[0]}` : "";
  const items = [offer.access && `acesso ${offer.access}`, guarantee && `${guarantee} dias de garantia`]
    .filter(Boolean)
    .join(" · ");
  return [`${escapeHtml(price)} <span>à vista${escapeHtml(installments)}</span>`, items];
}

function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

// Minimal Markdown: paragraphs, lists, headings as bold lines, bold, italics and links.
function render(markdown) {
  const blocks = [];
  let paragraph = [];
  let list = null;

  const closeParagraph = () => {
    if (paragraph.length) blocks.push(`<p>${paragraph.map(inline).join("<br>")}</p>`);
    paragraph = [];
  };
  const closeList = () => {
    if (list) blocks.push(`<${list.tag}>${list.items.map((i) => `<li>${inline(i)}</li>`).join("")}</${list.tag}>`);
    list = null;
  };

  for (const line of markdown.split("\n")) {
    const marker = line.match(/^\s*(?:([-*•])|(\d+)[.)])\s+(.*)$/);
    const heading = line.match(/^\s*#{1,6}\s+(.*)$/);
    if (marker) {
      closeParagraph();
      const tag = marker[1] ? "ul" : "ol";
      if (list?.tag !== tag) {
        closeList();
        list = { tag, items: [] };
      }
      list.items.push(marker[3]);
    } else if (!line.trim()) {
      closeParagraph();
      closeList();
    } else if (heading) {
      closeParagraph();
      closeList();
      blocks.push(`<p><strong>${inline(heading[1])}</strong></p>`);
    } else if (list && /^\s{2,}/.test(line)) {
      list.items[list.items.length - 1] += ` ${line.trim()}`;
    } else {
      closeList();
      paragraph.push(line);
    }
  }
  closeParagraph();
  closeList();
  return blocks.join("");
}

function inline(text) {
  const saved = [];
  const save = (html) => `\u0000${saved.push(html) - 1}\u0000`;
  const link = (label, url) => {
    const target = friendlyLink(url);
    return save(
      `<a href="${escapeHtml(target.url)}" target="_blank" rel="noopener">${escapeHtml(target.label ?? label)}</a>`,
    );
  };

  let s = text
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, url) => link(label, url))
    .replace(/https?:\/\/[^\s<>()]+[^\s<>().,;:!?]/g, (url) => link(url.replace(/^https?:\/\//, "").split("?")[0], url));

  s = escapeHtml(s)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*(?!\s)(.+?)\*(?!\w)/g, "$1<em>$2</em>")
    .replace(CITATION, (match) => `<span class="citation">${match}</span>`);

  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => saved[Number(i)]);
}

// Short labels instead of raw URLs. A sales page link (the model is told not to write one)
// becomes a short label pointing at the link with the card's UTMs.
function friendlyLink(url) {
  try {
    const host = new URL(url).host;
    if (host === "wa.me") return { url, label: "WhatsApp" };
    const sales = page.offer.sales_url_card;
    if (sales && host === new URL(sales).host) return { url: sales, label: page.offer.button_short ?? "página da oferta" };
  } catch {}
  return { url, label: null };
}
