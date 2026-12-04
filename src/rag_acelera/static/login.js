// Login of the /admin panel. Messages are Portuguese (Guilherme reads them); comments English.
const form = document.getElementById("login-form");
const error = document.getElementById("login-error");
const submit = document.getElementById("submit");

const MESSAGES = {
  401: "Usuário ou senha incorretos.",
  429: "Muitas tentativas. Espera um minuto e tenta de novo.",
  422: "Preenche usuário e senha.",
};

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const user = form.user.value.trim();
  const password = form.password.value;
  if (!user || !password) return showError(MESSAGES[422]);

  submit.disabled = true;
  submit.textContent = "Entrando…";
  try {
    const response = await fetch("/admin/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ user, password }),
    });
    if (response.ok) {
      location.replace("/admin");
      return;
    }
    showError(MESSAGES[response.status] ?? `Não consegui entrar agora (HTTP ${response.status}).`);
    form.password.select();
  } catch {
    showError("Sem conexão com o servidor.");
  }
  submit.disabled = false;
  submit.textContent = "Entrar";
});

function showError(message) {
  error.textContent = message;
  error.hidden = false;
}

document.getElementById("toggle-theme").addEventListener("click", () => {
  const root = document.documentElement;
  const darkNow =
    root.dataset.theme === "dark" || (!root.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
  root.dataset.theme = darkNow ? "light" : "dark";
  try {
    localStorage.setItem("theme", root.dataset.theme);
  } catch {}
});
