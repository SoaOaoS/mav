/* Mav web app — Today and the intent bar.
   One of the classic scripts index.html loads in order (12/13); they share
   one global scope.

   Mav is not a chat box: you hand it things. What you write in the message
   box takes one of five forms, which Mav guesses as you type and shows
   before it acts — one click (or Ctrl/⌘ 1…5) corrects it:

     Ask       an answer now, in a chat
     Delegate  a piece of work done in the background, delivered later
     Every…    a routine (opens the routine form, filled in)
     Watch     tell me when something changes (opens "Keep an eye on")
     Remember  a fact about you, straight into memory

   The new-chat screen is "Today": what needs you, what is running, what
   was delivered, what comes next. */

/* ================================================================
   Intent bar
   ================================================================ */
const INTENTS = [
  { form: "ask", label: "Ask", ico: "chat", why: "a question: Mav answers in a chat" },
  { form: "task", label: "Delegate", ico: "send", why: "a piece of work: Mav does it in the background and brings you the result" },
  { form: "routine", label: "Every…", ico: "bolt", why: "it repeats: Mav makes it a routine" },
  { form: "watch", label: "Watch", ico: "eye", why: "Mav tells you when it changes" },
  { form: "remember", label: "Remember", ico: "brain", why: "a fact about you: Mav keeps it in memory" },
];
const REMEMBER_RE =
  /^\s*(remember( that)?|note that|don'?t forget( that)?|keep in mind( that)?|retiens( que)?|souviens-toi( que)?|n'oublie pas( que)?|note que|recuerda( que)?)\b[\s,:]*/i;
const WATCH_RE =
  /\b(tell me when|let me know (when|if)|alert me|notify me (when|if)|keep an eye on|watch (the )?(price|page)|préviens-moi|alerte-moi|surveille|avísame|vigila)\b/i;
const TASK_RE =
  /^\s*(research|investigate|prepare|put together|write (me )?(a|an) (report|plan|guide|summary|brief)|compare (all|every)|find (all|every)|fais (une|des) recherches?|prépare|rédige (un|une) (rapport|dossier|synthèse)|compare (tous|toutes)|investiga|prepara)\b/i;

const intent = { form: "ask", auto: true, why: "" };

function detectIntent(text) {
  const t = (text || "").trim();
  if (!t || t.startsWith("/")) return "ask";
  if (REMEMBER_RE.test(t)) return "remember";
  if (WATCH_RE.test(t)) return "watch";
  if (typeof detectRoutine === "function" && detectRoutine(t)) return "routine";
  // A long message is usually a pasted text to work on in the chat, not a
  // task to send away: only the wording makes something a task.
  if (TASK_RE.test(t)) return "task";
  return "ask";
}

function renderIntent() {
  const box = $("#intentForms");
  if (!box) return;
  box.innerHTML = INTENTS.map(
    (x, i) =>
      `<button type="button" role="radio" data-form="${x.form}" aria-checked="${x.form === intent.form}"
        class="${x.form === intent.form ? "is-on" : ""}" title="${esc(x.label)} (${i + 1})">${I(x.ico)}<span>${esc(x.label)}</span></button>`,
  ).join("");
  const has = !!$("#chatInput").value.trim();
  box.classList.toggle("is-quiet", !has);
  const cur = INTENTS.find((x) => x.form === intent.form);
  $("#intentWhy").textContent = has && cur ? (intent.auto ? "Looks like " : "") + cur.why + "." : "";
  hydrateIcons(box);
  if (has && typeof pebbleReact === "function") pebbleReact(intent.form);
}

function setIntent(form, auto = false) {
  intent.form = form;
  intent.auto = auto;
  renderIntent();
}

let intentTimer = 0;
/* The guess, from what the box holds now. Typing runs it after a short pause;
   sending runs it at once, so a message sent within that pause is read the
   same way as one sent after it. */
function settleIntent(text) {
  clearTimeout(intentTimer);
  const v = text ?? $("#chatInput").value;
  if (!v.trim()) intent.auto = true; // an empty box forgets a choice
  if (intent.auto) intent.form = detectIntent(v);
  renderIntent();
}
$("#chatInput").addEventListener("input", () => {
  clearTimeout(intentTimer);
  intentTimer = setTimeout(() => settleIntent(), 90);
});
$("#intentForms").addEventListener("click", (e) => {
  const b = e.target.closest("[data-form]");
  if (!b) return;
  setIntent(b.dataset.form, false);
  $("#chatInput").focus();
});
document.addEventListener("keydown", (e) => {
  if (!(e.metaKey || e.ctrlKey) || e.altKey || document.activeElement !== $("#chatInput")) return;
  const n = Number(e.key);
  if (n >= 1 && n <= INTENTS.length) {
    e.preventDefault();
    setIntent(INTENTS[n - 1].form, false);
  }
});

/* The message box hands what you wrote here first; anything but "Ask" is
   done right away, without a chat. Returns true when it took it. */
function dispatchIntent(text) {
  settleIntent(text || "");
  const form = intent.form;
  const t = (text || "").trim();
  if (form === "ask" || !t || t.startsWith("/") || state.pendingFiles.length) return false;
  setIntent("ask", true);
  if (form === "remember") rememberFromBar(t);
  else if (form === "task") delegateFromBar(t);
  else if (form === "routine") routineFromBar(t);
  else if (form === "watch") watchFromBar(t);
  return true;
}

async function rememberFromBar(t) {
  const fact = t.replace(REMEMBER_RE, "").replace(/^\w/, (c) => c.toUpperCase()).trim() || t;
  if (!LIVE) return toast(`Remembered: “${fact}” (demo).`);
  try {
    await api.post("memory/fact/add", { fact });
    toast(`Remembered: “${fact}”.`, { action: { label: "See memory", run: () => go("memory") } });
  } catch (e) {
    toast(e.message || "Could not remember it.", { error: true });
  }
}

async function delegateFromBar(t) {
  if (!LIVE) return toast("In your own Mav, this runs in the background and comes back as a notification.");
  try {
    await api.post("actions/start", { prompt: t, agent: currentAgent() });
    toast("Delegated. Mav works on it and brings you the result.");
    refreshDesk();
  } catch (e) {
    toast(e.message || "Could not hand it over.", { error: true });
  }
}

function routineFromBar(t) {
  const draft = (typeof detectRoutine === "function" && detectRoutine(t)) || (typeof draftRoutine === "function" ? draftRoutine(t) : null);
  editRoutine(draft || { name: "", prompt: t, mode: "daily", time: "08:00", days: [...ALL_DAYS], hours: 4 });
}

function watchFromBar(t) {
  const url = (t.match(/https?:\/\/\S+/) || [""])[0].replace(/[).,;]+$/, "");
  const price = /\b(price|prix|precio|under|below|sous|moins de|cheaper|€|\$|£)\b/i.test(t);
  const below = (t.match(/(?:under|below|sous|moins de|less than|menos de)\s*(\d+(?:[.,]\d+)?)/i) || [])[1];
  const kind = url ? (price ? "price" : "web") : "news";
  go("routines", "watch");
  setTimeout(() => {
    const k = $(`#watchKinds [data-kind="${kind}"]`);
    if (k) k.click();
    $("#watchTarget").value = url || t.replace(WATCH_RE, "").replace(/^\s*(about|on|sur|de)\s+/i, "").trim();
    if (below && $("#watchBelow")) $("#watchBelow").value = below.replace(",", ".");
    $("#watchTarget").focus();
    toast("Check what to watch, then press “Keep an eye on it”.");
  }, 60);
}

/* ================================================================
   Today
   ================================================================ */
const DAY_KEYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];

/* The next time a routine runs, for those with a clock time. */
function nextRunOf(j, now = new Date()) {
  if (!j || j.enabled === false || !j.time || j.on_event) return null;
  const [h, m] = j.time.split(":").map(Number);
  if (Number.isNaN(h)) return null;
  for (let d = 0; d < 8; d++) {
    const t = new Date(now);
    t.setDate(now.getDate() + d);
    t.setHours(h, m || 0, 0, 0);
    if (t <= now) continue;
    if (j.days_of_month && j.days_of_month.length) {
      if (!j.days_of_month.map(Number).includes(t.getDate())) continue;
    } else if (j.days && j.days.length && !j.days.includes(DAY_KEYS[t.getDay()])) continue;
    return t;
  }
  return null;
}

function whenLabel(t) {
  const now = new Date();
  const clock = t.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (t.toDateString() === now.toDateString()) return `today ${clock}`;
  const tm = new Date(now);
  tm.setDate(now.getDate() + 1);
  if (t.toDateString() === tm.toDateString()) return `tomorrow ${clock}`;
  return `${t.toLocaleDateString([], { weekday: "short" })} ${clock}`;
}

async function refreshDesk() {
  if (state.view !== "chat" || state.chat.id) return;
  const [drafts, running, jobs] = await Promise.all([deskDrafts(), deskRunning(), deskJobs()]);
  renderDeskList("deskNeeds", drafts.slice(0, 3).map((d) => ({
    ico: "edit",
    title: d.title || "A draft to review",
    text: String(d.body || "").replace(/[*_`#>|]+/g, "").replace(/\s+/g, " ").slice(0, 140),
    side: fmtRel(d.ts),
    go: "routines:drafts",
  })), drafts.length);
  renderDeskList("deskRunning", running.map((r) => ({
    ico: "activity",
    title: r.title,
    text: r.text,
    side: r.since ? fmtRel(r.since) : "",
    open: r.session || "",
    live: true,
  })));
  const next = jobs
    .map((j) => ({ j, t: nextRunOf(j) }))
    .filter((x) => x.t)
    .sort((a, b) => a.t - b.t)
    .slice(0, 4);
  renderDeskList("deskNext", next.map(({ j, t }) => ({
    ico: "clock",
    title: j.name,
    text: j.description || j.prompt || "",
    side: whenLabel(t),
    go: "routines",
  })));
}

async function deskDrafts() {
  if (!isOwner()) return [];
  if (!LIVE) return (typeof DEMO_CHATS !== "undefined" && DEMO_CHATS.drafts) || [];
  try {
    return (await api.get("drafts?status=pending")).drafts || [];
  } catch (_) {
    return [];
  }
}

async function deskRunning() {
  if (!LIVE) return [];
  const out = [];
  try {
    const runs = (await api.get("runs")).runs || [];
    runs
      .filter((r) => r.status === "running" && r.session !== state.chat.id)
      .forEach((r) => {
        const c = state.convs.find((x) => x.id === r.session);
        out.push({ title: c ? c.title : "An answer", text: `${agentDisplay(r.agent || "")} is writing`, since: r.started, session: r.session });
      });
  } catch (_) {}
  if (isOwner()) {
    try {
      const acts = (await api.get("actions")).actions || [];
      acts
        .filter((a) => a.status === "running" || a.status === "queued")
        .forEach((a) => {
          const sid = (String(a.link || "").match(/#chat\/(.+)$/) || [])[1] || "";
          out.push({ title: a.title || a.name || "A delegated task", text: "In the background", since: a.ts, session: sid });
        });
    } catch (_) {}
  }
  return out.slice(0, 4);
}

async function deskJobs() {
  if (state.jobs && state.jobs.length) return state.jobs;
  if (!LIVE) return [];
  try {
    state.jobs = (await api.get("jobs")).jobs || [];
  } catch (_) {}
  return state.jobs || [];
}

function renderDeskList(id, items, total = items.length) {
  const sec = $(`#${id}`);
  if (!sec) return;
  sec.hidden = !items.length;
  const count = sec.querySelector(".count");
  if (count) count.textContent = total > items.length ? `${items.length} of ${total}` : String(total || "");
  sec.querySelector("ul").innerHTML = items
    .map(
      (x) => `<li><button class="desk-item ${x.live ? "is-live" : ""}" ${x.open ? `data-open-chat="${esc(x.open)}"` : `data-goto="${esc(x.go || "")}"`}>
        <span class="desk-ico">${I(x.ico)}</span>
        <span class="what"><strong>${esc(x.title)}</strong>${x.text ? `<span>${esc(x.text)}</span>` : ""}</span>
        <span class="desk-side">${esc(x.side || "")}</span>
      </button></li>`,
    )
    .join("");
  hydrateIcons(sec);
}

$("#desk").addEventListener("click", (e) => {
  const o = e.target.closest("[data-open-chat]");
  if (o && o.dataset.openChat) openChat(o.dataset.openChat);
});

renderIntent();
