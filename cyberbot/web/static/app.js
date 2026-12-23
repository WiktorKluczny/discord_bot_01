"use strict";
// All user text is inserted with textContent, never innerHTML.
const $ = (id) => document.getElementById(id);
const TEXT = ["author", "url", "description", "color", "thumbnail", "image", "footer"];
let state = null;
const LOG_KEYS = ["log_channel", "log_members", "log_messages", "log_server", "log_audit"];
const SETTINGS = ["welcome_channel", "welcome_embed", "autorole", ...LOG_KEYS];

function say(message, error = false) {
  const box = $("status");
  box.textContent = message;
  box.className = error ? "error" : "";
  clearTimeout(say.timer);
  say.timer = setTimeout(() => (box.textContent = ""), 5000);
}

async function api(method, path, data) {
  const res = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", "X-CSRF-Token": state ? state.csrf : "" },
    body: data ? JSON.stringify(data) : undefined,
  });
  const json = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
  if (!res.ok) throw Object.assign(new Error(json.error), { status: res.status });
  return json;
}

const run = (fn) => async (event) => {
  if (event) event.preventDefault();
  try { await fn(); } catch (e) { say(e.message, true); }
};

function options(select, items, empty) {
  const current = select.value;
  select.replaceChildren(new Option(empty, ""), ...items.map(([v, t]) => new Option(t, v)));
  if (items.some(([v]) => v === current)) select.value = current;
}

async function load() {
  state = await api("GET", "/api/state");
  $("title").textContent = `CyberBot · ${state.guild}`;
  const names = Object.keys(state.embeds).map((n) => [n, n]);
  const channels = state.channels.map((c) => [c.id, "#" + c.name]);
  options($("embedList"), names, "New embed");
  options($("tagList"), Object.keys(state.tags).map((n) => [n, n]), "New command");
  options($("tagEmbed"), names, "None");
  options($("welcome_embed"), names, "Off");
  options($("sendChannel"), channels, "Choose channel");
  options($("welcome_channel"), channels, "Off");
  for (const key of LOG_KEYS) options($(key), channels, "Off");
  options($("autorole"), state.roles.map((r) => [r.id, r.name]), "Off");
  for (const key of SETTINGS)
    $(key).value = state.settings[key] || "";
}

function addField(field = { name: "", value: "", inline: false }) {
  const set = document.createElement("fieldset");
  const name = Object.assign(document.createElement("input"), { className: "fname", placeholder: "Field name", maxLength: 256, value: field.name });
  const value = Object.assign(document.createElement("textarea"), { className: "fvalue", placeholder: "Field value", maxLength: 1024, value: field.value });
  const label = Object.assign(document.createElement("label"), { className: "check" });
  const inline = Object.assign(document.createElement("input"), { type: "checkbox", className: "finline", checked: field.inline });
  label.append(inline, " Inline");
  const remove = Object.assign(document.createElement("button"), { type: "button", className: "danger", textContent: "Remove field" });
  remove.onclick = () => { set.remove(); preview(); };
  set.append(name, value, label, remove);
  $("fields").append(set);
}

function read() {
  const data = { title: $("etitle").value, timestamp: $("timestamp").checked };
  for (const key of TEXT) data[key] = $(key).value;
  data.fields = [...$("fields").children].map((f) => ({
    name: f.querySelector(".fname").value,
    value: f.querySelector(".fvalue").value,
    inline: f.querySelector(".finline").checked,
  }));
  return data;
}

function fillForm(name) {
  const data = state.embeds[name] || { color: "#5865f2", fields: [] };
  $("name").value = name;
  $("etitle").value = data.title || "";
  $("timestamp").checked = !!data.timestamp;
  for (const key of TEXT) $(key).value = data[key] || "";
  $("fields").replaceChildren();
  data.fields.forEach(addField);
  preview();
}

function el(tag, className, text) {
  const node = Object.assign(document.createElement(tag), { className });
  if (text) node.textContent = text;
  return node;
}

function preview() {
  const d = read();
  const box = el("div", "embed");
  box.style.borderLeftColor = d.color;
  const img = (src, cls) => {
    if (/^https?:\/\//.test(src)) box.append(Object.assign(el("img", cls), { src, alt: "" }));
  };
  img(d.thumbnail, "thumb");
  if (d.author) box.append(el("div", "author", d.author));
  if (d.title) box.append(el("div", "etitle", d.title));
  if (d.description) box.append(el("div", "", d.description));
  const grid = el("div", "grid");
  for (const f of d.fields) {
    const cell = el("div", f.inline ? "field inline" : "field");
    cell.append(el("b", "", f.name), el("span", "", f.value));
    grid.append(cell);
  }
  box.append(grid);
  img(d.image, "big");
  const foot = [d.footer, d.timestamp ? new Date().toLocaleString() : ""].filter(Boolean).join(" · ");
  if (foot) box.append(el("div", "footer", foot));
  $("preview").replaceChildren(box);
}

async function saveEmbed() {
  if (!$("embedForm").reportValidity()) throw new Error("Check the form.");
  const name = $("name").value;
  await api("PUT", `/api/embeds/${encodeURIComponent(name)}`, read());
  await load();
  $("embedList").value = name;
  return name;
}

$("embedForm").addEventListener("input", (e) => { if (e.target.id !== "embedList") preview(); });
$("embedForm").addEventListener("submit", run(async () => { await saveEmbed(); say("Saved."); }));
$("embedList").onchange = () => fillForm($("embedList").value);
$("addField").onclick = () => { if ($("fields").children.length < 25) addField(); preview(); };
$("send").onclick = run(async () => {
  const channel = $("sendChannel").value;
  if (!channel) throw new Error("Choose a channel.");
  const name = await saveEmbed();
  await api("POST", `/api/embeds/${name}/send`, { channel });
  say("Sent.");
});
$("update").onclick = run(async () => {
  const name = await saveEmbed();
  const result = await api("POST", `/api/embeds/${name}/update`, {});
  say(`Updated ${result.updated} message(s).`);
});
$("deleteEmbed").onclick = run(async () => {
  const name = $("embedList").value;
  if (!name || !confirm(`Delete embed "${name}"?`)) return;
  await api("DELETE", `/api/embeds/${name}`);
  await load();
  fillForm("");
  say("Deleted. Messages already posted stay in Discord.");
});

$("tagList").onchange = () => {
  const name = $("tagList").value;
  const tag = state.tags[name] || { content: "", embed: "" };
  $("tagName").value = name;
  $("tagContent").value = tag.content;
  $("tagEmbed").value = tag.embed;
};
$("tagForm").addEventListener("submit", run(async () => {
  const name = $("tagName").value;
  await api("PUT", `/api/tags/${encodeURIComponent(name)}`, { content: $("tagContent").value, embed: $("tagEmbed").value });
  await load();
  $("tagList").value = name;
  say("Saved.");
}));
$("deleteTag").onclick = run(async () => {
  const name = $("tagList").value;
  if (!name || !confirm(`Delete command "${name}"?`)) return;
  await api("DELETE", `/api/tags/${name}`);
  await load();
  $("tagList").onchange();
  say("Deleted.");
});
$("settingsForm").addEventListener("submit", run(async () => {
  const data = {};
  for (const key of SETTINGS) data[key] = $(key).value;
  await api("PUT", "/api/settings", data);
  await load();
  say("Settings saved.");
}));

let logPage = 1;

async function searchLogs(page = 1) {
  const query = new URLSearchParams({
    type: $("logType").value, q: $("logText").value, user: $("logUser").value.trim(),
    days: $("logDays").value, page,
  });
  const result = await api("GET", `/api/logs?${query}`);
  logPage = page;
  const pages = Math.max(1, Math.ceil(result.total / 25));
  $("logCount").textContent = `${result.total} event(s), page ${page} of ${pages}`;
  $("logPrev").disabled = page <= 1;
  $("logNext").disabled = page >= pages;
  $("logResults").replaceChildren(...result.events.map((e) => {
    const item = el("article", "event");
    item.append(
      el("b", "", `[${e.type}] ${e.title}`),
      el("small", "", new Date(e.created * 1000).toLocaleString()),
      el("div", "", e.detail),
    );
    return item;
  }));
}

$("logForm").addEventListener("submit", run(() => searchLogs(1)));
$("logType").onchange = run(() => searchLogs(1));
$("logPrev").onclick = run(() => searchLogs(logPage - 1));
$("logNext").onclick = run(() => searchLogs(logPage + 1));

for (const button of document.querySelectorAll("nav button[data-tab]")) {
  button.onclick = () => {
    // refresh: /logs setup in Discord may have changed the channels meanwhile
    if (button.dataset.tab === "settings") run(load)();
    if (button.dataset.tab === "logs") run(() => searchLogs(1))();
    document.querySelectorAll("nav button[data-tab]").forEach((b) => b.classList.toggle("active", b === button));
    document.querySelectorAll(".tab").forEach((t) => (t.hidden = t.id !== button.dataset.tab));
  };
}
$("logout").onclick = run(async () => { await api("POST", "/api/logout"); location.reload(); });

run(async () => {
  try {
    await load();
    $("nav").hidden = false;
    $("embeds").hidden = false;
    preview();
  } catch (e) {
    if (e.status === 401) $("login").hidden = false;
    else throw e;
  }
})();
