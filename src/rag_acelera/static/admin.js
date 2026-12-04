// /admin panel: reads /admin/data (same session cookie as the page) and draws it. No libraries.
try {
  const theme = localStorage.getItem("theme");
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
} catch {}

const PLACEMENT_LABELS = {
  resposta: "Link na resposta",
  card: "Botão do card de oferta",
  cabecalho: "Botão do cabeçalho",
  outro: "Outros links (WhatsApp etc.)",
};
const DEFAULT_DAYS = 7;
// The leads' clock, the same one the server uses to split days.
const TIME_ZONE = "America/Sao_Paulo";

const $ = (id) => document.getElementById(id);
const integer = new Intl.NumberFormat("pt-BR");
const decimal = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat("pt-BR", { style: "percent", maximumFractionDigits: 0 });
const usd = (value) =>
  new Intl.NumberFormat("pt-BR", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: (value ?? 0) >= 1 ? 2 : 4,
  }).format(value ?? 0);
const plural = (n, one, many) => `${integer.format(n)} ${n === 1 ? one : many}`;
const tooltip = $("tooltip");

let days = DEFAULT_DAYS;
try {
  days = Number(new URLSearchParams(location.search).get("days")) || DEFAULT_DAYS;
} catch {}

document.querySelector(".controls").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.id === "logout") {
    fetch("/admin/logout", { method: "POST" }).finally(() => location.replace("/admin/login"));
    return;
  }
  if (button.dataset.days) days = Number(button.dataset.days);
  history.replaceState(null, "", `?days=${days}`);
  load();
});

load();

async function load() {
  for (const button of document.querySelectorAll("[data-days]")) {
    button.setAttribute("aria-pressed", String(Number(button.dataset.days) === days));
  }
  $("error").hidden = true;
  let data;
  try {
    const response = await fetch(`/admin/data?days=${days}`, { cache: "no-store" });
    if (response.status === 401) {
      location.replace("/admin/login");
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    data = await response.json();
  } catch (error) {
    $("error").textContent = `Não consegui carregar os dados (${error.message}).`;
    $("error").hidden = false;
    return;
  }
  render(data);
}

function render(data) {
  const since = new Date(data.since);
  const bots = data.totals.bot_sessions;
  $("since").textContent = [
    data.days === 1 ? "Hoje" : `Últimos ${data.days} dias`,
    `desde ${since.toLocaleDateString("pt-BR", { timeZone: TIME_ZONE })}`,
    `atualizado ${new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: TIME_ZONE })} (horário de Brasília)`,
    bots ? `${plural(bots, "sessão de robô ignorada", "sessões de robô ignoradas")}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  $("engaged-n").textContent = data.engaged_questions;
  renderKpis(data.totals);
  renderFunnel(data.totals, data.engaged_questions);
  renderClicks(data.clicks);
  renderDaily(data.by_day);
  renderBreakdown($("by-source"), data.by_source, "Origem");
  renderBreakdown($("by-place"), data.by_place, "Cidade");
  renderBreakdown($("by-device"), data.by_device, "Dispositivo");
  renderTopQuestions(data.top_questions);
  renderRecent(data.recent);
}

function renderKpis(t) {
  const active = t.asked || 0;
  const tiles = [
    ["Visitantes", integer.format(t.visitors), "navegadores diferentes"],
    ["Sessões", integer.format(t.sessions), `${integer.format(active)} com pergunta`],
    ["Perguntas", integer.format(t.questions), `${decimal.format(t.questions_per_active_session)} por sessão ativa`],
    ["Cliques para a venda", integer.format(t.sales_clicks), plural(t.clicked, "sessão clicou", "sessões clicaram")],
    ["Custo de IA", usd(t.cost_usd), active ? `${usd(t.cost_usd / active)} por sessão ativa` : "—"],
    ["Limites e erros", integer.format(t.limited + t.errors), `${plural(t.limited, "limite", "limites")} · ${plural(t.errors, "erro", "erros")}`],
  ];
  $("kpis").innerHTML = tiles
    .map(
      ([label, value, note]) =>
        `<div class="kpi"><div class="kpi-label">${esc(label)}</div>` +
        `<div class="kpi-value">${esc(value)}</div><div class="kpi-note">${esc(note)}</div></div>`,
    )
    .join("");
}

function renderFunnel(t, engagedN) {
  const steps = [
    ["Abriram o chat", t.sessions],
    ["Fizeram 1+ pergunta", t.asked],
    [`Engajaram (${engagedN}+ perguntas)`, t.engaged],
    ["Clicaram para a página de vendas", t.clicked],
  ];
  const first = steps[0][1] || 0;
  $("funnel").innerHTML = steps
    .map(([name, value], i) => {
      const share = first ? value / first : 0;
      const previous = i ? steps[i - 1][1] : null;
      const rate =
        i === 0 ? "100%" : `${percent.format(share)} do total · ${previous ? percent.format(value / previous) : "—"} da etapa anterior`;
      return (
        `<div class="step"><div class="step-head"><span class="step-name">${esc(name)}</span>` +
        `<span class="step-value">${integer.format(value)}</span></div>` +
        `<div class="track"><div class="bar" style="width:${(share * 100).toFixed(1)}%"></div></div>` +
        `<div class="step-rate">${esc(rate)}</div></div>`
      );
    })
    .join("");
}

function renderClicks(rows) {
  const ordered = Object.keys(PLACEMENT_LABELS).map((placement) => ({
    name: PLACEMENT_LABELS[placement],
    clicks: rows.find((r) => r.placement === placement)?.clicks ?? 0,
  }));
  table($("clicks"), ["Link", "Cliques"], ordered, (r) => [r.name, r.clicks], "clicks");
}

function renderDaily(rows) {
  const max = Math.max(1, ...rows.map((r) => r.sessions));
  const box = $("by-day");
  box.innerHTML = "";
  for (const r of rows) {
    const day = document.createElement("div");
    day.className = r.sessions ? "day" : "day zero";
    day.tabIndex = 0;
    day.setAttribute("aria-label", `${dayLabel(r.day)}: ${r.sessions} sessões`);
    day.innerHTML = `<div class="col" style="height:${((r.sessions / max) * 100).toFixed(1)}%"></div>`;
    const show = (event) =>
      showTooltip(
        event,
        `<strong>${esc(dayLabel(r.day))}</strong><br>${plural(r.sessions, "sessão", "sessões")} · ` +
          `${integer.format(r.asked)} com pergunta<br>${plural(r.questions, "pergunta", "perguntas")} · ` +
          `${integer.format(r.clicked)} clicaram<br>${usd(r.cost_usd)}`,
      );
    day.addEventListener("pointermove", show);
    day.addEventListener("focus", show);
    day.addEventListener("pointerleave", hideTooltip);
    day.addEventListener("blur", hideTooltip);
    box.append(day);
  }
  const middle = rows[Math.floor(rows.length / 2)];
  $("by-day-axis").innerHTML = [rows[0], rows.length > 2 ? middle : null, rows.length > 1 ? rows.at(-1) : null]
    .filter(Boolean)
    .map((r) => `<span>${esc(dayLabel(r.day))}</span>`)
    .join("");
  table(
    $("by-day-table"),
    ["Dia", "Sessões", "Com pergunta", "Perguntas", "Clicaram", "Custo"],
    [...rows].reverse(),
    (r) => [dayLabel(r.day), r.sessions, r.asked, r.questions, r.clicked, usd(r.cost_usd)],
  );
}

function renderBreakdown(target, rows, label) {
  table(target, [label, "Sessões", "Perguntaram", "Clicaram"], rows, (r) => [r.name, r.sessions, r.asked, r.clicked], "sessions");
}

function renderTopQuestions(rows) {
  table($("top-questions"), ["Pergunta", "Vezes"], rows, (r) => [r.text, r.times], "times");
}

function renderRecent(rows) {
  const box = $("recent");
  if (!rows.length) {
    box.innerHTML = '<p class="empty">Nenhuma sessão no período.</p>';
    return;
  }
  box.innerHTML = rows
    .map((s) => {
      const when = new Date(s.started_at).toLocaleString("pt-BR", {
        day: "2-digit",
        month: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        timeZone: TIME_ZONE,
      });
      const questions = s.texts.length
        ? `<ol>${s.texts.map((q) => `<li>${esc(q)}</li>`).join("")}</ol>`
        : '<p class="empty">Abriu o chat e não perguntou nada.</p>';
      const flags = [s.limited ? plural(s.limited, "limite", "limites") : "", s.errors ? plural(s.errors, "erro", "erros") : ""]
        .filter(Boolean)
        .join(" · ");
      return (
        `<details class="session"><summary><span class="when">${esc(when)}</span>` +
        `<span class="tag">${esc(s.source)}</span><span class="meta">${esc(s.place)}</span>` +
        `<span class="meta">${esc(s.device)}</span>` +
        `<span class="meta">${plural(s.questions, "pergunta", "perguntas")}</span>` +
        `<span class="meta">${plural(s.sales_clicks, "clique na venda", "cliques na venda")}</span>` +
        `<span class="meta">${usd(s.cost_usd)}</span>` +
        (flags ? `<span class="meta">${esc(flags)}</span>` : "") +
        `</summary>${questions}</details>`
      );
    })
    .join("");
}

// A table whose first column is the name; `barKey` adds a thin bar under the name.
function table(target, headers, rows, cells, barKey) {
  if (!rows.length) {
    target.innerHTML = '<p class="empty">Nada no período.</p>';
    return;
  }
  const max = barKey ? Math.max(1, ...rows.map((r) => r[barKey])) : 0;
  const head = headers.map((h, i) => `<th class="${i ? "num" : ""}">${esc(h)}</th>`).join("");
  const body = rows
    .map((r) => {
      const [name, ...rest] = cells(r);
      const bar = barKey
        ? `<div class="inline-track"><div class="inline-bar" style="width:${((r[barKey] / max) * 100).toFixed(1)}%"></div></div>`
        : "";
      const numbers = rest.map((v) => `<td class="num">${esc(typeof v === "number" ? integer.format(v) : v)}</td>`).join("");
      return `<tr><td class="name"><div class="name-text">${esc(name)}</div>${bar}</td>${numbers}</tr>`;
    })
    .join("");
  target.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function dayLabel(iso) {
  const [, month, day] = iso.split("-");
  return `${day}/${month}`;
}

function showTooltip(event, html) {
  tooltip.innerHTML = html;
  tooltip.hidden = false;
  const rect = event.target.getBoundingClientRect();
  const x = event.clientX ?? rect.left + rect.width / 2;
  const y = event.clientY ?? rect.top;
  const width = tooltip.offsetWidth;
  tooltip.style.left = `${Math.min(window.innerWidth - width - 8, Math.max(8, x - width / 2))}px`;
  tooltip.style.top = `${Math.max(8, y - tooltip.offsetHeight - 12)}px`;
}

function hideTooltip() {
  tooltip.hidden = true;
}

function esc(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}
