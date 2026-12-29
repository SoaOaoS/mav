/* Mav web app — The chat: messages, actions, briefing, composer, commands, attachments.
   One of the classic scripts index.html loads in order (3/12); they share
   one global scope, like the single app.js they came from. */

/* ================================================================
   6. Chat
   ================================================================ */
const messagesEl = $("#messages");
messagesEl.addEventListener("click", (e) => {
  const pick = e.target.closest("[data-pick-agent]");
  if (pick) switchAgent(pick.dataset.pickAgent);
});

function setChatTitle(t) {
  state.chat.title = t || "";
  $("#chatTitle").textContent = t || "New chat";
  $("#chatTitle").classList.remove("is-generating");
  if (state.view === "chat") $("#topbarTitle").textContent = t || "Mav";
  document.title = t ? `${t} · Mav` : "Mav";
}

function newChat(agent, { push = true } = {}) {
  // Never abort a running answer — just move away from it.
  if (state.chat.id) detachStream(state.chat.id);
  if (agent) {
    state.preferredAgent = agent;
    store.set("mav-agent", agent);
  }
  state.chat = {
    id: null,
    title: "",
    agent: agent || state.preferredAgent || "",
    pinned: false,
    routine: false,
    messages: [],
  };
  setChatTitle("");
  updateChatActions();
  renderAgentPills();
  renderThread();
  refreshStreamingUI();
  go("chat", null, { push });
  setTimeout(() => $("#chatInput").focus(), 50);
}

// Leaving a chat whose answer runs: the answer goes on server-side, but its
// connection closes (a browser keeps only six per server; a few background
// answers would block the rest of the app). It stays in the map, marked
// detached; watchDetached() tells when it ends, and coming back replays it.
function detachStream(sid) {
  const st = streamOf(sid);
  if (!st) return;
  if (st.raf) cancelAnimationFrame(st.raf);
  st.raf = 0;
  if (st.thinking) st.thinking.remove();
  st.thinking = null;
  st.el = null; // the bubble is recreated on reattach / when we come back
  if (!st.done && st.ctl) {
    st.detached = true;
    st.ctl.abort();
    st.ctl = null;
    watchDetached();
  }
}

async function openChat(id, { push = true } = {}) {
  if (!id) return newChat();
  if (state.chat.id && state.chat.id !== id) detachStream(state.chat.id);
  const c = state.convs.find((x) => x.id === id);
  state.chat = {
    id,
    title: c ? c.title : "",
    agent: c ? c.agent : "",
    pinned: !!(c && c.pinned),
    routine: !!(c && c.routine),
    messages: [],
  };
  setChatTitle(state.chat.title);
  renderAgentPills();
  updateChatActions();
  setEmpty(false);
  go("chat", null, { push });
  if (!LIVE) {
    state.chat.messages = (DEMO_CHATS.threads[id] || []).map((m) => ({ ...m }));
    return renderThread();
  }
  messagesEl.innerHTML = `<div class="thread"><div class="thinking-row">${dots()} Loading…</div></div>`;
  try {
    const s = await api.get(`session?id=${encodeURIComponent(id)}`);
    if (state.chat.id !== id) return;
    state.chat.title = s.title || state.chat.title;
    state.chat.agent = s.agent || state.chat.agent;
    state.chat.model = s.model || "";
    state.chat.cliModel = s.cli_model || {};
    state.chat.cliWorkspace = s.cli_workspace || "";
    // Its answer ran while we were away: read it again from the start.
    const old = streamOf(id);
    if (old && old.detached) {
      clearInterval(old.tick);
      streams.delete(id);
    }
    const st0 = streamOf(id);
    // While an answer runs, its text belongs to the live bubble only.
    state.chat.messages =
      s.running || (st0 && !st0.done)
        ? dropOpenTurn(s.messages || [])
        : s.messages || [];
    setChatTitle(state.chat.title);
    renderAgentPills();
    renderThread();
    // If an answer is still running for this chat (we came back to it), show it
    // again exactly where it is — or reattach if the tab had detached earlier.
    const st = streamOf(id);
    if (st && !st.done) {
      st.el = null;
      paintStream(st);
      hydrateIcons();
    } else {
      reattach(id);
    }
  } catch (e) {
    if (state.chat.id !== id) return;
    messagesEl.innerHTML = `<div class="thread-error" role="alert">
      <p>${e && e.network ? "Mav can't be reached, so this chat could not be loaded." : "This chat could not be loaded."}</p>
      <button class="btn btn-primary btn-sm" type="button" id="chatRetry">${I("refresh")} Try again</button>
    </div>`;
    $("#chatRetry").addEventListener("click", () => {
      state.chat.id = null; // reload it for real
      openChat(id, { push: false });
    });
  }
  refreshStreamingUI();
}

/* The chat on screen, read again when it may have moved on without us
   (another tab or device answered, the connection came back). Drawn again
   only if something changed, so an open step stays open. */
async function refreshCurrentChat() {
  const id = state.chat.id;
  if (!LIVE || !id || isStreaming(id) || state.chat.messages.some((m) => m.unsent)) return;
  try {
    const s = await api.get(`session?id=${encodeURIComponent(id)}`, { retries: 0 });
    if (state.chat.id !== id || isStreaming(id)) return;
    if (s.running) return reattach(id);
    const fresh = s.messages || [];
    const mine = state.chat.messages;
    const last = (ms) => (ms.length ? ms[ms.length - 1] : null);
    const changed =
      fresh.length !== mine.length ||
      (last(fresh) && last(mine) && last(fresh).id && last(mine).id && last(fresh).id !== last(mine).id);
    if (!changed) return;
    state.chat.messages = fresh;
    renderThread();
  } catch (_) {}
}

function updateChatActions() {
  $("#chatActions").hidden = !state.chat.id;
  closeChatMenu();
  $("#pinBtn").classList.toggle("is-on", !!state.chat.pinned);
  $("#pinBtn span").textContent = state.chat.pinned ? "Unpin" : "Pin";
}

/* The chat's options (pin, summarise, download, delete) live in one menu. */
function closeChatMenu() {
  $("#chatMenu").hidden = true;
  $("#chatMenuBtn").setAttribute("aria-expanded", "false");
}
$("#chatMenuBtn").addEventListener("click", () => {
  const open = $("#chatMenu").hidden;
  $("#chatMenu").hidden = !open;
  $("#chatMenuBtn").setAttribute("aria-expanded", String(open));
});
$("#chatMenu").addEventListener("click", (e) => {
  if (e.target.closest("[role=menuitem]")) closeChatMenu();
});
document.addEventListener("mousedown", (e) => {
  if (!$("#chatMenu").hidden && !e.target.closest("#chatActions")) closeChatMenu();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#chatMenu").hidden) closeChatMenu();
});

function setEmpty(on) {
  $("#chat").classList.toggle("is-empty", on);
}
const dots = () =>
  `<span class="thinking-dots"><span></span><span></span><span></span></span>`;

/* Does this assistant message deserve a "Name · time" header? Yes only when it
   directly follows a user message (a fresh turn), when it is proactive
   (routine / interest / alert chats), or when it opens the thread. */
function threadMessageMeta(m, i, msgs, proactive) {
  if (m.role !== "mav") return false;
  if (proactive || i === 0) return true;
  const prev = msgs[i - 1];
  return !!prev && prev.role === "me";
}

function renderThread() {
  const msgs = state.chat.messages;
  if (!msgs.length) {
    setEmpty(true);
    const name = (state.status && state.status.user_name) || "";
    const today = new Date().toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
    const proj = typeof projectOf === "function" ? projectOf(state.project) : null;
    const current = currentAgent();
    const picks = (state.agents || []).map((a) => `<button type="button" class="chip welcome-agent${a === current ? " is-active" : ""}" data-pick-agent="${esc(a)}">${agentAvatar(a, "sm")} ${esc(agentDisplay(a))}</button>`).join("");
    const picker = picks ? `<div class="welcome-agents"><span class="welcome-agents-label">Talk to</span>${picks}</div>` : "";
    messagesEl.innerHTML = `<div class="welcome">
      <p class="welcome-date">${esc(today)}${proj ? ` · <span class="welcome-project">in ${esc(proj.name)}</span>` : ""}</p>
      <h1>${esc(greet())}${name ? ", " + esc(name) : ""}.</h1>
      ${picker}
    </div>`;
    refreshInbox();
    return;
  }
  setEmpty(false);
  messagesEl.innerHTML = `<div class="thread" id="thread"></div>`;
  const proactive = /^(Routine|Intérêt|Alerte) ·/.test(state.chat.title || "");
  let lastAgent = null;
  let lastDay = "";
  msgs.forEach((m, i) => {
    if (m.role === "note") {
      appendDivider(`${I("compress")} ${esc(m.text)}`, null, false);
      return;
    }
    const day = m.ts ? dayStamp(m.ts) : "";
    if (day && day !== lastDay && i > 0) {
      appendDivider(esc(day), null, false);
      lastDay = day;
    } else if (day) {
      lastDay = day;
    }
    if (m.role === "mav") {
      const ag = m.agent || "";
      if (lastAgent && ag && ag !== lastAgent)
        appendDivider(
          `Now talking to <strong>${esc(agentDisplay(ag))}</strong>`,
          ag,
          false,
        );
      if (ag) lastAgent = ag;
    }
    appendMessage(m, {
      last: i === msgs.length - 1,
      scroll: false,
      meta: threadMessageMeta(m, i, msgs, proactive),
    });
  });
  scrollToBottom(true);
}
function dayStamp(ts) {
  const d = new Date(toMs(ts));
  const now = new Date();
  const same = (a, b) =>
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate();
  if (same(d, now)) return "Today";
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (same(d, y)) return "Yesterday";
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}
function greet() {
  const h = new Date().getHours();
  return h < 5
    ? "Good night"
    : h < 12
      ? "Good morning"
      : h < 18
        ? "Good afternoon"
        : "Good evening";
}

function threadEl() {
  let t = $("#thread");
  if (!t) {
    setEmpty(false);
    messagesEl.innerHTML = `<div class="thread" id="thread"></div>`;
    t = $("#thread");
  }
  return t;
}

function appendMessage(
  m,
  { last = false, scroll = true, streaming = false, meta = null, enter = scroll } = {},
) {
  const t = threadEl();
  t.querySelectorAll(".msg.is-last").forEach((x) =>
    x.classList.remove("is-last"),
  );
  const el = document.createElement("div");
  if (m.role === "me" && m.via === "task") {
    // Not the person: a helper's report, told during a call.
    const r = helperReport(m.text);
    el.className = "msg me via-task";
    el.innerHTML = `<div class="helper-card">
        <span class="hc-ico">${I("bolt")}</span>
        <span class="hc-main"><strong>Helper's report</strong><span>${esc(r.title)}</span></span>
        ${r.body ? `<button type="button" class="btn btn-ghost btn-sm" data-act="report">Show</button>` : ""}
      </div>
      <div class="helper-report md" hidden>${r.body ? safeMd(r.body) : ""}</div>`;
  } else if (m.role === "me") {
    el.className = `msg me${m.via ? ` via-${m.via}` : ""}`;
    el.innerHTML = `<div class="bubble"></div>
      ${viaTagHtml(m.via)}
      <div class="msg-actions me-actions">
        <button class="icon-btn" data-act="copy" title="Copy">${I("copy")}</button>
        <button class="icon-btn" data-act="edit" title="Edit and send again">${I("edit")}</button>
      </div>`;
    el.querySelector(".bubble").textContent = m.text;
  } else {
    const ag = m.agent || currentAgent();
    el.className = `msg mav ${last ? "is-last" : ""} ${m.error ? "is-error" : ""} ${streaming ? "is-streaming" : ""} ${m.interrupted ? "is-interrupted" : ""}`;
    el.style.setProperty("--agent", agentColor(ag));
    // Name + time are shown only when they carry meaning: on the turn right
    // after yours, on a proactive message, or on the first one. Otherwise a
    // reloaded thread stays clean instead of stamping every bubble.
    const showMeta = meta === null ? true : meta;
    el.innerHTML = `${agentAvatar(ag)}
      <div class="body">
        ${showMeta ? `<div class="msg-meta"><span class="who">${esc(agentDisplay(ag))}</span>${m.ts ? `<span>${esc(fmtClock(m.ts))}</span>` : ""}</div>` : ""}
        <div class="bubble"></div>
        ${m.recalled ? `<div class="recall-note">${I("brain")} Used ${m.recalled} thing${m.recalled > 1 ? "s" : ""} from memory</div>` : ""}
        ${m.interrupted ? `<div class="recall-note interrupted-note">${I("square")} Stopped by you — the rest was kept.</div>` : ""}
        ${figureCheckHtml(m.check)}
        ${cliWorkHtml(m.work)}
        ${cliErrorActions(m.cli)}
        <div class="msg-actions">
          <button class="icon-btn" data-act="copy" title="Copy">${I("copy")}</button>
          <button class="icon-btn" data-act="download" title="Download as Markdown">${I("download")}</button>
          <button class="icon-btn" data-act="retry" title="Regenerate">${I("refresh")}</button>
          <button class="icon-btn" data-act="fork" title="Continue in a new chat from here">${I("branch")}</button>
          <button class="icon-btn" data-act="speak" title="Read aloud">${I("volume")}</button>
          ${speedHtml(m.metrics)}
        </div>
      </div>`;
    renderFlow(el.querySelector(".bubble"), m.text || "", m.tools);
    hydrateCharts(el);
  }
  el._msg = m;
  // Arriving now (not a chat drawn again): it comes in with a movement.
  if (enter) el.classList.add("is-new");
  t.appendChild(el);
  if (scroll) scrollToBottom();
  return el;
}

/* How a message reached Mav (server/prompt_via.md), shown under it. Typed
   in the app, the usual case, has no label. */
const VIA_TAGS = {
  voice: ["waves", "Said on a call"],
  dictation: ["mic", "Dictated"],
  share: ["share", "Shared from another app"],
  suggestion: ["sparkle", "Suggestion"],
  alert: ["bell", "From an alert"],
  api: ["plug", "From a program"],
  vscode: ["branch", "From VS Code"],
};
function viaTagHtml(via) {
  const t = VIA_TAGS[via];
  return t ? `<div class="via-tag" data-via="${esc(via)}">${I(t[0])}<span>${esc(t[1])}</span></div>` : "";
}
/* "[helper report] Title\n\nTask: …\n\nthe report" → its parts. */
function helperReport(text) {
  const m = String(text || "").match(/^\[helper report\]\s*(.*)\n*(?:Task: (.*)\n*)?([\s\S]*)$/);
  if (!m) return { title: String(text || "").trim(), task: "", body: "" };
  return { title: m[1].trim() || "Helper", task: (m[2] || "").trim(), body: (m[3] || "").trim() };
}

/* The figures of an answer, looked up in the pages it read (server side,
   no model): all found, or which ones were not. */
function figureCheckHtml(c) {
  if (!c || !c.checked) return "";
  if (!c.missing || !c.missing.length)
    return `<div class="recall-note fig-check is-ok" title="Each price, date, time or percentage of this answer is in a page Mav read for it.">${I("check")} ${c.checked} figure${c.checked > 1 ? "s" : ""} found in the pages read</div>`;
  const miss = c.missing.map((x) => `<code>${esc(x)}</code>`).join(", ");
  return `<div class="recall-note fig-check is-warn" title="Not in the pages Mav read for this answer: check them before relying on them.">${I("eye")} Not found in the pages read: ${miss}${c.missing.length < c.checked ? ` (${c.found} of ${c.checked} found)` : ""}</div>`;
}

function appendDivider(html, agent, scroll = true) {
  const d = document.createElement("div");
  d.className = "divider";
  d.innerHTML = `<span>${agent ? agentAvatar(agent) + " " : ""}${html}</span>`;
  threadEl().appendChild(d);
  if (scroll) scrollToBottom();
}

function nearBottom() {
  return (
    messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight <
    140
  );
}
function scrollToBottom(force = false) {
  if (!(force || nearBottom())) return;
  // At once: a smooth scroll is still on its way when the answer grows or a
  // chart is drawn, and stops short of the bottom.
  messagesEl.scrollTo({ top: messagesEl.scrollHeight, behavior: "instant" });
}
// What is drawn after the thread (images, charts) makes it taller: a reader
// who was at the bottom stays there.
let atBottom = true;
messagesEl.addEventListener("scroll", () => (atBottom = nearBottom()), { passive: true });
messagesEl.addEventListener("load", () => atBottom && scrollToBottom(true), true);
new ResizeObserver(() => atBottom && scrollToBottom(true)).observe(messagesEl);

/* Message actions + code copy */
messagesEl.addEventListener("click", async (e) => {
  const copy = e.target.closest(".code-copy");
  if (copy) {
    await copyText(
      copy.closest(".code-block").querySelector("code").textContent,
    );
    copy.innerHTML = `${I("check")} Copied`;
    setTimeout(() => (copy.innerHTML = `${I("copy")} Copy`), 1500);
    return;
  }
  const refresh = e.target.closest(".chart-refresh");
  if (refresh) {
    const fig = refresh.closest(".md-chart");
    if (fig) {
      fig.removeAttribute("data-loaded");
      fig.querySelector(".md-chart-plot").innerHTML =
        '<div class="md-chart-load">Loading chart…</div>';
      fig.dataset.loaded = "1";
      loadChart(fig);
    }
    return;
  }
  // A follow-up: sent as if typed, so the intent bar reads it too ("Make it a
  // weekly routine" opens the routine form).
  const chip = e.target.closest(".next-chip");
  if (chip) {
    if (isStreaming(state.chat.id)) return;
    chatInput.value = chip.dataset.next;
    chatInput.dispatchEvent(new Event("input"));
    chatInput.dataset.via = "suggestion";
    $("#chatForm").requestSubmit();
    return;
  }
  const act = e.target.closest("[data-act]");
  if (act) {
    const msg = act.closest(".msg")._msg;
    if (act.dataset.act === "copy") {
      await copyText(withoutNext(msg.text));
      toast("Copied.");
    } else if (act.dataset.act === "download") {
      downloadMessage(msg);
    } else if (act.dataset.act === "retry") {
      regenerate();
    } else if (act.dataset.act === "edit") {
      editMessage(msg);
    } else if (act.dataset.act === "fork") {
      forkChat(msg);
    } else if (act.dataset.act === "speak") speak(withoutNext(msg.text), true);
    else if (act.dataset.act === "report") {
      const box = act.closest(".msg").querySelector(".helper-report");
      box.hidden = !box.hidden;
      act.textContent = box.hidden ? "Show" : "Hide";
    }
    return;
  }
  const img = e.target.closest("img.md-img");
  if (img) openLightbox(img.src);
});

/* Take back the last question (and its answer), then ask it again: the
   chat keeps one copy of it, and the model does not see the old answer. */
async function regenerate() {
  const msgs = state.chat.messages;
  const i = msgs.map((m) => m.role).lastIndexOf("me");
  if (i < 0) return;
  const last = msgs[i];
  const via = last.via ? { via: last.via } : {}; // asked again the way it came
  if (!LIVE || !state.chat.id) {
    state.chat.messages = msgs.slice(0, i);
    renderThread();
    return send(last.text, via);
  }
  if (isStreaming(state.chat.id)) return toast("Wait for the answer to finish, or stop it first.");
  try {
    const res = await api.post("session/revert", { id: state.chat.id, message: last.id || "" });
    state.chat.messages = msgs.slice(0, i);
    renderThread();
    send(res.text || last.text, { ...via, ...(res.files && res.files.length ? { files: res.files } : {}) });
  } catch (e) {
    toast(e.message || "Could not regenerate.", { error: true });
  }
}

/* Edit one of your messages: it and everything after it are taken back,
   and its text comes back into the message box. */
async function editMessage(msg) {
  const msgs = state.chat.messages;
  const i = msgs.indexOf(msg);
  if (i < 0) return;
  if (LIVE && state.chat.id) {
    if (isStreaming(state.chat.id)) return toast("Wait for the answer to finish, or stop it first.");
    if (!msg.id) return toast("Reload the chat to edit this message.");
    const after = msgs.length - i - 1;
    if (after > 1 && !(await confirmDialog("Edit this message?",
      "The messages after it are taken back, and you can send it again, changed.", "Edit", false))) return;
    try {
      await api.post("session/revert", { id: state.chat.id, message: msg.id });
    } catch (e) {
      return toast(e.message || "Could not take it back.", { error: true });
    }
  }
  state.chat.messages = msgs.slice(0, i);
  renderThread();
  const input = $("#chatInput");
  input.value = msg.text.replace(/\n📎 .*$/, "");
  input.dispatchEvent(new Event("input"));
  input.focus();
}

/* A new chat that starts as a copy of this one, up to this answer (or all
   of it): try another direction without losing this one. */
async function forkChat(msg) {
  if (!needLive() || !state.chat.id) return;
  if (msg && !msg.id) return toast("Reload the chat to continue from this answer.");
  try {
    const res = await api.post("session/fork", { id: state.chat.id, message: (msg && msg.id) || "" });
    await loadConvs();
    await openChat(res.id);
    toast("Copied into a new chat.");
  } catch (e) {
    toast(e.message || "Could not copy the chat.", { error: true });
  }
}

/* Suggestions on the new-chat screen */
$("#suggestions").addEventListener("click", (e) => {
  if (e.target.closest("[data-brief]")) return briefMe();
  const b = e.target.closest("[data-prompt], [data-fill]");
  if (!b) return;
  if (b.dataset.prompt) return send(b.dataset.prompt, { via: "suggestion" });
  const ta = $("#chatInput");
  ta.value = b.dataset.fill;
  autoGrow(ta);
  ta.focus();
});

/* The language of ready-made content (routine templates): the browser's. */
function uiLang() {
  return (navigator.language || "en").slice(0, 2).toLowerCase();
}

/* ---------- Daily briefing ----------
   "Brief me" runs the briefing routine now and opens its chat, where the
   answer streams in (the run is live server-side, openChat reattaches). */
async function briefMe() {
  if (!needLive()) return;
  try {
    const r = await api.post("briefing/run");
    if (!r.ok) throw new Error(r.error || "Could not start the briefing.");
    await loadConvs();
    openChat(r.session);
  } catch (ex) {
    toast(ex.message, { error: true });
  }
}
async function loadBriefing() {
  if (!LIVE) return;
  const fresh = newest("briefing");
  try {
    const b = await api.get("briefing");
    if (!fresh()) return;
    $("#briefingRow").hidden = !b.available;
    $("#briefingToggle").setAttribute("aria-checked", String(!!b.enabled));
    $("#briefingTime").value = b.time || "07:30";
  } catch (_) {}
}
async function saveBriefing() {
  if (!needLive()) return;
  const enabled = $("#briefingToggle").getAttribute("aria-checked") === "true";
  try {
    const r = await api.post("briefing", {
      enabled,
      time: $("#briefingTime").value,
    });
    if (!r.ok) throw new Error(r.error);
    toast(enabled ? `Briefing every day at ${r.time}.` : "Daily briefing off.");
    loadRoutines();
  } catch (ex) {
    toast(ex.message || "Could not save.", { error: true });
  }
}
$("#briefingToggle").addEventListener("click", () => {
  const on = $("#briefingToggle").getAttribute("aria-checked") !== "true";
  $("#briefingToggle").setAttribute("aria-checked", String(on));
  saveBriefing();
});
$("#briefingTime").addEventListener("change", () => {
  if ($("#briefingToggle").getAttribute("aria-checked") === "true") saveBriefing();
});

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (_) {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
}

/* Save any answer as a local Markdown file (works standalone, no server). */
function safeFileName(s) {
  return (
    String(s || "mav")
      .replace(/[^\w\-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 60) || "mav"
  );
}
function downloadMessage(msg) {
  const text = msg && msg.text ? withoutNext(msg.text) : "";
  if (!text) return;
  const stamp = new Date((msg && msg.ts) || Date.now())
    .toISOString()
    .slice(0, 10);
  const base = safeFileName((String(text).split("\n")[0] || "").slice(0, 50));
  const blob = new Blob([text + "\n"], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${stamp}-${base}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

function openLightbox(src) {
  const lb = document.createElement("div");
  lb.className = "lightbox";
  lb.innerHTML = `<img alt="" src="${esc(src)}">`;
  lb.addEventListener("click", () => lb.remove());
  document.body.appendChild(lb);
}

/* Inline rename */
const titleEl = $("#chatTitle");
function startRename() {
  if (!state.chat.id || !LIVE) return;
  titleEl.contentEditable = "true";
  titleEl.focus();
  document.getSelection().selectAllChildren(titleEl);
}
async function commitRename(save) {
  if (titleEl.contentEditable !== "true") return;
  titleEl.contentEditable = "false";
  const name = titleEl.textContent.trim();
  if (!save || !name || name === state.chat.title)
    return setChatTitle(state.chat.title);
  try {
    await api.post("session/rename", { id: state.chat.id, title: name });
    setChatTitle(name);
    loadConvs();
  } catch (_) {
    setChatTitle(state.chat.title);
    toast("Rename failed.", { error: true });
  }
}
titleEl.addEventListener("click", startRename);
titleEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    commitRename(true);
  } else if (e.key === "Escape") {
    e.preventDefault();
    commitRename(false);
  } else if (
    titleEl.contentEditable !== "true" &&
    (e.key === "F2" || e.key === " ")
  ) {
    e.preventDefault();
    startRename();
  }
});
titleEl.addEventListener("blur", () => commitRename(true));

/* Header actions */
$("#pinBtn").addEventListener("click", async () => {
  if (!state.chat.id || !needLive()) return;
  state.chat.pinned = !state.chat.pinned;
  updateChatActions();
  await api
    .post("session/pin", { id: state.chat.id, pinned: state.chat.pinned })
    .catch(() => {});
  loadConvs();
});
$("#exportBtn").addEventListener("click", () => {
  if (!state.chat.id || !needLive()) return;
  window.location.href = `/api/session/export?id=${encodeURIComponent(state.chat.id)}`;
});
$("#forkBtn").addEventListener("click", () => forkChat(null));

/* A long chat gets slower and costlier with every answer: the engine can
   summarise what came before, and carry on from the summary. */
$("#compactBtn").addEventListener("click", async () => {
  if (!state.chat.id || !needLive()) return;
  if (isStreaming(state.chat.id)) return toast("Wait for the answer to finish first.");
  if (!(await confirmDialog("Compact this chat?",
    "Mav summarises the messages so far and continues from the summary: later answers are faster and cheaper. The messages stay readable here.",
    "Compact", false))) return;
  const done = toast("Compacting…", { duration: 120000 });
  try {
    await api.post("session/compact", { id: state.chat.id });
    done();
    await openChat(state.chat.id, { push: false });
    toast("Compacted.");
  } catch (e) {
    done();
    toast(e.message || "Could not compact the chat.", { error: true });
  }
});

/* Another model for this chat only (the default stays for every other). */
$("#modelBtn").addEventListener("click", async () => {
  if (!state.chat.id || !needLive()) return;
  if (isCliAgent(currentAgent())) return cliChatDialog(); // its models are its own
  let res;
  try {
    res = await api.get("models");
  } catch (_) {
    return toast("Could not list the models.", { error: true });
  }
  const conv = state.convs.find((c) => c.id === state.chat.id) || {};
  const cur = state.chat.model || conv.model || "";
  const opts = [`<option value="">Default — ${esc(res.default || "the main model")}</option>`]
    .concat((res.models || []).map((m) =>
      `<option value="${esc(m.ref)}" ${m.ref === cur ? "selected" : ""}>${esc(m.name)} · ${esc(m.ref)}</option>`));
  modal.open({
    title: "Model for this chat",
    size: "small",
    body: `<p class="hint">Only this chat uses it. Pick a fast one for quick questions, a stronger one for hard work.</p>
      <div class="field"><select id="chatModelPick">${opts.join("")}</select></div>`,
    actions: [
      { label: "Cancel" },
      {
        label: "Use it",
        kind: "btn-primary",
        run: async () => {
          const model = $("#chatModelPick").value;
          try {
            await api.post("session/model", { id: state.chat.id, model });
            state.chat.model = model;
            toast(model ? `This chat now uses ${model}.` : "This chat uses the default model again.");
            loadConvs();
          } catch (e) {
            toast(e.message, { error: true });
            return false;
          }
        },
      },
    ],
  });
});

$("#summaryBtn").addEventListener("click", async () => {
  if (!state.chat.id || !needLive()) return;
  const done = toast("Summarising…", { duration: 60000 });
  try {
    const r = await api.post("session/summary", { id: state.chat.id });
    done();
    modal.open({
      title: "Summary",
      body: `<div class="bubble">${mdToHtml(r.summary || "…")}</div>`,
      actions: [
        { label: "Copy", run: () => copyText(r.summary || "") },
        { label: "Close", kind: "btn-primary" },
      ],
    });
  } catch (_) {
    done();
    toast("Summary failed.", { error: true });
  }
});
$("#deleteChatBtn").addEventListener(
  "click",
  () => state.chat.id && deleteChat(state.chat.id),
);

async function deleteChat(id) {
  if (!needLive()) return;
  const c = state.convs.find((x) => x.id === id);
  const ok = await confirmDialog(
    "Delete this chat?",
    `“${c ? c.title : "This chat"}” will be deleted for good.`,
    "Delete",
  );
  if (!ok) return;
  try {
    await api.post("session/delete", { id });
    state.convs = state.convs.filter((x) => x.id !== id);
    if (state.chat.id === id) newChat();
    renderConvList();
    toast("Chat deleted.");
  } catch (_) {
    toast("Delete failed.", { error: true });
  }
}

/* ---------- Composer ---------- */
function autoGrow(ta) {
  ta.style.height = "auto";
  ta.style.height = Math.min(ta.scrollHeight, window.innerHeight * 0.4) + "px";
}
const chatInput = $("#chatInput");
chatInput.addEventListener("input", () => {
  autoGrow(chatInput);
  if (!chatInput.value.trim()) delete chatInput.dataset.via; // emptied: what comes next is typed
});
chatInput.addEventListener("keydown", (e) => {
  if (!$("#slashMenu").hidden && slashKey(e)) return;
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#chatForm").requestSubmit();
  }
});
let submitting = false;
$("#chatForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (submitting) return; // Enter held down, a double click
  if (!chatInput.value.trim() && !state.pendingFiles.length) return;
  // Sent while the app is still starting: the words stay in the box (the
  // send button says it is on its way) until Mav can take them.
  if (booting) {
    submitting = true;
    $("#chatForm").classList.add("is-sending");
    await appReady;
    $("#chatForm").classList.remove("is-sending");
    submitting = false;
  }
  const text = chatInput.value;
  if (!text.trim() && !state.pendingFiles.length) return;
  // How it got into the box: dictated, shared from another app, a tapped
  // suggestion (server/prompt_via.md); typed otherwise.
  const via = chatInput.dataset.via || "";
  delete chatInput.dataset.via;
  chatInput.value = "";
  autoGrow(chatInput);
  hideSlash();
  // Anything but a question (delegate, a routine, watch, remember) is done
  // right away by the intent bar (desk.js).
  if (dispatchIntent(text)) return;
  // send() runs slash commands immediately and queues a normal message while
  // an answer is streaming (interrupt with "Send now").
  send(text, via ? { via } : {});
});

/* ---------- Slash commands ---------- */
const SLASH = [
  { cmd: "/new", desc: "Start a new chat", run: () => newChat() },
  {
    cmd: "/helper",
    arg: "<name>",
    desc: "Switch who you talk to",
    run: (a) => {
      const name = a.trim().toLowerCase();
      if (!name)
        return openAgentMenu($("#composerAgent"), currentAgent(), (x) =>
          switchAgent(x),
        );
      if (state.agents.length && !state.agents.includes(name))
        return toast(`Unknown helper: ${name}`, { error: true });
      switchAgent(name);
    },
  },
  {
    cmd: "/remember",
    arg: "<fact>",
    desc: "Save something about you to memory",
    run: async (a) => {
      if (!a.trim()) return toast("Usage: /remember <something about you>");
      if (!needLive()) return;
      try {
        await api.post("memory/fact/add", { fact: a.trim() });
        toast("Got it — I'll remember that.", {
          action: { label: "View memory", run: () => go("memory") },
        });
      } catch (e) {
        toast(e.message, { error: true });
      }
    },
  },
  {
    cmd: "/routine",
    arg: "<what, when>",
    desc: "Make Mav do something on a schedule",
    run: (a) => editRoutine(a.trim() ? draftRoutine(a.trim()) : null),
  },
  {
    cmd: "/watch",
    arg: "<url or topic>",
    desc: "Keep an eye on a page, a price or a topic",
    run: (a) => {
      go("routines", "watch");
      if (a.trim()) {
        setWatchKind(/^https?:/i.test(a.trim()) ? "web" : "news");
        $("#watchTarget").value = a.trim();
      }
      $("#watchTarget").focus();
    },
  },
  {
    cmd: "/rename",
    arg: "<title>",
    desc: "Rename this chat",
    run: async (a) => {
      if (!state.chat.id) return toast("Send a message first.");
      if (!a.trim()) return startRename();
      await api
        .post("session/rename", { id: state.chat.id, title: a.trim() })
        .catch(() => {});
      setChatTitle(a.trim());
      loadConvs();
    },
  },
  {
    cmd: "/brief",
    desc: "Your briefing: weather, what happened, what needs you",
    run: () => briefMe(),
  },
  {
    cmd: "/summary",
    desc: "Summarise this chat",
    run: () => $("#summaryBtn").click(),
  },
  {
    cmd: "/export",
    desc: "Download this chat",
    run: () => $("#exportBtn").click(),
  },
  { cmd: "/voice", desc: "Talk with Mav, out loud", run: () => openVoice() },
  { cmd: "/help", desc: "Shortcuts and commands", run: () => showHelp() },
];
let slashFocus = 0;
function matchingSlash(v) {
  const word = v.split(/\s/)[0].toLowerCase();
  return SLASH.filter((s) => s.cmd.startsWith(word));
}
function showSlash() {
  const v = chatInput.value;
  if (!v.startsWith("/") || v.includes("\n") || v.includes(" "))
    return hideSlash();
  const items = matchingSlash(v);
  if (!items.length) return hideSlash();
  slashFocus = Math.min(slashFocus, items.length - 1);
  $("#slashMenu").innerHTML = items
    .map(
      (
        s,
        i,
      ) => `<button type="button" class="slash-item ${i === slashFocus ? "is-focus" : ""}" data-cmd="${s.cmd}">
        <code>${s.cmd}${s.arg ? " " + esc(s.arg) : ""}</code><span>${esc(s.desc)}</span></button>`,
    )
    .join("");
  $("#slashMenu").hidden = false;
}
function hideSlash() {
  $("#slashMenu").hidden = true;
  slashFocus = 0;
}
function pickSlash(s) {
  hideSlash();
  if (s.arg) {
    chatInput.value = s.cmd + " ";
    chatInput.focus();
  } else {
    chatInput.value = "";
    s.run("");
  }
}
function slashKey(e) {
  const items = matchingSlash(chatInput.value);
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    slashFocus =
      (slashFocus + (e.key === "ArrowDown" ? 1 : -1) + items.length) %
      items.length;
    showSlash();
    return true;
  }
  if (e.key === "Tab" || e.key === "Enter") {
    e.preventDefault();
    if (items[slashFocus]) pickSlash(items[slashFocus]);
    return true;
  }
  if (e.key === "Escape") {
    hideSlash();
    return true;
  }
  return false;
}
chatInput.addEventListener("input", showSlash);
$("#slashMenu").addEventListener("mousedown", (e) => {
  const b = e.target.closest("[data-cmd]");
  if (!b) return;
  e.preventDefault();
  pickSlash(SLASH.find((x) => x.cmd === b.dataset.cmd));
});
function runSlash(text) {
  const m = text.trim().match(/^(\/\w+)\s*([\s\S]*)$/);
  if (!m) return false;
  const s =
    SLASH.find((x) => x.cmd === m[1].toLowerCase()) ||
    (m[1].toLowerCase() === "/agent" ? SLASH[1] : null);
  if (!s) return false;
  s.run(m[2] || "");
  return true;
}

/* ---------- Attachments ---------- */
$("#chatFileInput").addEventListener("change", (e) => {
  [...e.target.files].forEach(uploadFile);
  e.target.value = "";
});
function uploadFile(f) {
  if (f.size > 25e6)
    return toast(`${f.name} is too large (25 MB max).`, { error: true });
  const entry = { filename: f.name, mime: f.type, url: "", loading: true };
  state.pendingFiles.push(entry);
  renderAttachments();
  const reader = new FileReader();
  reader.onload = async () => {
    const b64 = String(reader.result).split(",")[1];
    if (LIVE) {
      try {
        Object.assign(
          entry,
          await api.post("upload", { name: f.name, data: b64, mime: f.type }),
        );
      } catch (_) {
        state.pendingFiles = state.pendingFiles.filter((x) => x !== entry);
        toast(`Upload failed: ${f.name}`, { error: true });
      }
    }
    entry.loading = false;
    renderAttachments();
  };
  reader.readAsDataURL(f);
}
function renderAttachments() {
  const box = $("#chatAttachments");
  box.innerHTML = state.pendingFiles
    .map(
      (f, i) =>
        `<span class="att-chip ${f.loading ? "is-loading" : ""}">${I("paperclip")} ${esc(f.filename)} <button type="button" data-rm-att="${i}" aria-label="Remove">${I("x")}</button></span>`,
    )
    .join("");
  box.hidden = !state.pendingFiles.length;
}
$("#chatAttachments").addEventListener("click", (e) => {
  const rm = e.target.closest("[data-rm-att]");
  if (!rm) return;
  state.pendingFiles.splice(Number(rm.dataset.rmAtt), 1);
  renderAttachments();
});
$("#view-chat").addEventListener("dragover", (e) => e.preventDefault());
$("#view-chat").addEventListener("drop", (e) => {
  e.preventDefault();
  [...(e.dataTransfer.files || [])].forEach(uploadFile);
});
document.addEventListener("paste", (e) => {
  const files = [...((e.clipboardData && e.clipboardData.files) || [])];
  if (files.length && state.view === "chat") {
    e.preventDefault();
    files.forEach(uploadFile);
  }
});
