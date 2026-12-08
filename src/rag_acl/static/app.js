"use strict";

const EXAMPLES = [
  "¿Cuál es el incremento salarial promedio previsto para 2027?",
  "¿Cuántos días de vacaciones tengo al año?",
  "¿Qué empresa se está evaluando adquirir?",
  "¿Qué causó la caída del rastreo en octubre?",
  "¿Qué descuento tiene Frutería Mirador?",
];

// Todo se pinta con textContent: el contenido de los documentos nunca se interpreta como HTML.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function request(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const error = new Error(`HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return response.json();
}

const bearer = (token) => ({ Authorization: `Bearer ${token}` });

async function describe(panel, token, title) {
  const me = await request("/me", { headers: bearer(token) });
  const sensitive = me.documents.filter((d) => ["confidencial", "restringido"].includes(d.classification)).length;
  panel.querySelector(".who").replaceChildren(
    el("span", null, `${title ?? me.name} · `),
    ...me.roles.map((role) => el("span", "role", role)),
    el("span", "count", `Puede leer ${me.documents.length} documentos (${sensitive} sensibles)`),
  );
  panel.querySelector(".result").replaceChildren();
}

function render(panel, data) {
  const box = panel.querySelector(".result");
  box.replaceChildren(el("p", data.abstained ? "answer abstained" : "answer", data.answer));
  if (data.citations.length) {
    const list = el("ol", "citations");
    for (const c of data.citations) {
      const item = el("li");
      const head = el("div", "source");
      head.append(el("strong", null, `${c.doc_id} · ${c.title}`), el("span", `badge ${c.classification}`, c.classification));
      item.append(head, el("div", "section", c.section));
      list.append(item);
    }
    box.append(el("h2", null, "Fuentes"), list);
  }
  const cached = data.cached ? " · desde caché" : "";
  box.append(el("p", "meta", `generador: ${data.provider} · ${data.latency_ms} ms${cached}`));
}

async function ask(panel, token, question) {
  const box = panel.querySelector(".result");
  box.replaceChildren(el("p", "meta", "Consultando…"));
  try {
    render(panel, await request("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...bearer(token) },
      body: JSON.stringify({ question }),
    }));
  } catch (error) {
    const message = error.status === 401
      ? "Tu sesión venció o fue revocada. Vuelve a iniciar sesión."
      : `No se pudo completar la consulta (${error.message}).`;
    box.replaceChildren(el("p", "error", message));
  }
}

function wireQuestions(askAll) {
  const input = document.getElementById("question");
  for (const text of EXAMPLES) {
    const chip = el("button", "chip", text);
    chip.type = "button";
    chip.addEventListener("click", () => {
      input.value = text;
      askAll(text);
    });
    document.getElementById("examples").append(chip);
  }
  document.getElementById("ask").addEventListener("submit", (event) => {
    event.preventDefault();
    askAll(input.value);
  });
}

// ---------------------------------------------------------------- modo demo: dos usuarios lado a lado
async function startDemo(params) {
  const panels = [...document.querySelectorAll(".panel")];
  const users = await request("/demo/users");
  const tokens = {};
  const tokenFor = async (userId) => {
    tokens[userId] ??= (await request("/demo/token", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: userId }),
    })).access_token;
    return tokens[userId];
  };
  const refresh = async (panel) => {
    const userId = panel.querySelector("select").value;
    await describe(panel, await tokenFor(userId), users.find((u) => u.id === userId).title);
  };

  for (const panel of panels) {
    const select = panel.querySelector("select");
    for (const user of users) select.append(new Option(user.name, user.id));
    select.value = params.get(panel.dataset.side) || (panel.dataset.side === "a" ? "ana" : "diego");
    select.addEventListener("change", () => refresh(panel));
    await refresh(panel);
  }

  const askAll = (question) =>
    panels.forEach(async (panel) => ask(panel, await tokenFor(panel.querySelector("select").value), question));
  wireQuestions(askAll);
  if (params.get("auto")) askAll(document.getElementById("question").value);
}

// ---------------------------------------------------------------- modo OIDC: código de autorización + PKCE
const base64url = (bytes) =>
  btoa(String.fromCharCode(...new Uint8Array(bytes))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

const randomText = () => base64url(crypto.getRandomValues(new Uint8Array(32)));

async function login(oidc) {
  const verifier = randomText();
  const state = randomText();
  sessionStorage.setItem("pkce", JSON.stringify({ verifier, state }));
  const challenge = base64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  const query = new URLSearchParams({
    client_id: oidc.client_id,
    redirect_uri: `${location.origin}/`,
    response_type: "code",
    scope: "openid",
    state,
    code_challenge: challenge,
    code_challenge_method: "S256",
  });
  location.assign(`${oidc.issuer}/protocol/openid-connect/auth?${query}`);
}

async function finishLogin(oidc, params) {
  const saved = JSON.parse(sessionStorage.getItem("pkce") || "null");
  sessionStorage.removeItem("pkce");
  history.replaceState(null, "", "/"); // el código no debe quedar en la barra ni en el historial
  if (!saved || params.get("state") !== saved.state) return;
  const tokens = await request(`${oidc.issuer}/protocol/openid-connect/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      client_id: oidc.client_id,
      code: params.get("code"),
      redirect_uri: `${location.origin}/`,
      code_verifier: saved.verifier,
    }),
  });
  sessionStorage.setItem("session", JSON.stringify({ access: tokens.access_token, id: tokens.id_token }));
}

function logout(oidc) {
  const session = JSON.parse(sessionStorage.getItem("session") || "null");
  sessionStorage.removeItem("session");
  const query = new URLSearchParams({ client_id: oidc.client_id, post_logout_redirect_uri: `${location.origin}/` });
  if (session?.id) query.set("id_token_hint", session.id);
  location.assign(`${oidc.issuer}/protocol/openid-connect/logout?${query}`);
}

async function startOidc(oidc, params) {
  const [panel, other] = document.querySelectorAll(".panel");
  other.remove();
  panel.querySelector("select").remove();
  document.querySelector("main").classList.add("single");
  document.getElementById("title").textContent = "Tus respuestas dependen de tus grupos";
  document.getElementById("session").hidden = false;
  const loginButton = document.getElementById("login");
  const logoutButton = document.getElementById("logout");
  loginButton.addEventListener("click", () => login(oidc));
  logoutButton.addEventListener("click", () => logout(oidc));

  if (params.get("code")) await finishLogin(oidc, params);
  const session = JSON.parse(sessionStorage.getItem("session") || "null");
  let token = session?.access;
  if (token) {
    try {
      await describe(panel, token);
    } catch {
      sessionStorage.removeItem("session");
      token = null;
    }
  }
  loginButton.hidden = Boolean(token);
  logoutButton.hidden = !token;
  document.getElementById("ask").hidden = !token;
  document.getElementById("examples").hidden = !token;
  panel.hidden = !token;
  if (token) wireQuestions((question) => ask(panel, token, question));
}

async function start() {
  const params = new URLSearchParams(location.search);
  if (params.get("q")) document.getElementById("question").value = params.get("q");
  const config = await request("/config");
  if (config.auth_mode === "demo") await startDemo(params);
  else await startOidc(config.oidc, params);
}

start();
