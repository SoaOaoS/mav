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
  { form: "remind", label: "Remind", ico: "clock", why: "a reminder at a set time: Mav tells you then, once" },
  { form: "goal", label: "Goal", ico: "target", why: "a goal with a date: Mav checks in each week until then" },
];
/* "Je veux courir un semi en juin", "my goal is to read 12 books by
   December", "quiero ahorrar 2000 € antes de julio". */
const MONTHS = {
  janvier: 1, january: 1, enero: 1, février: 2, fevrier: 2, february: 2, febrero: 2, mars: 3, march: 3, marzo: 3,
  avril: 4, april: 4, abril: 4, mai: 5, may: 5, mayo: 5, juin: 6, june: 6, junio: 6, juillet: 7, july: 7, julio: 7,
  août: 8, aout: 8, august: 8, agosto: 8, septembre: 9, september: 9, septiembre: 9, octobre: 10, october: 10, octubre: 10,
  novembre: 11, november: 11, noviembre: 11, décembre: 12, decembre: 12, december: 12, diciembre: 12,
};
const GOAL_RE = /\b(my goal is|i want to|i'd like to|objectif|mon but|je veux|j'aimerais|je voudrais|quiero|mi meta)\b/i;
const GOAL_BY_RE = new RegExp(
  `\\b(?:by|before|in|en|d'ici|avant|para|antes de|en)\\s+(?:(?:la |le |el )?fin (?:de |d')?)?(${Object.keys(MONTHS).join("|")}|\\d{4})(?:\\s+(\\d{4}))?\\b`,
  "i",
);
function detectGoal(text, now = new Date()) {
  if (!text || text.length > 300 || !GOAL_RE.test(text)) return null;
  const m = text.match(GOAL_BY_RE);
  if (!m) return null;
  let year = m[2] ? Number(m[2]) : now.getFullYear();
  let month;
  if (/^\d{4}$/.test(m[1])) {
    year = Number(m[1]);
    month = 12;
  } else {
    month = MONTHS[m[1].toLowerCase()];
    if (!m[2] && month < now.getMonth() + 1) year += 1;
  }
  const last = new Date(year, month, 0); // the last day of that month
  const pad = (n) => String(n).padStart(2, "0");
  const what = text.replace(/^\s*(my goal is( to)?|i want to|i'd like to|mon objectif( est)?( de)?|objectif\s*:?|je veux|j'aimerais|je voudrais|quiero|mi meta es)\s*/i, "").trim();
  const short = what.replace(GOAL_BY_RE, "").replace(/[^\p{L}\p{N}\s.-]/gu, " ").replace(/\s+/g, " ").trim();
  return {
    kind: "goal",
    goal_by: `${last.getFullYear()}-${pad(last.getMonth() + 1)}-${pad(last.getDate())}`,
    prompt: what.replace(/^./, (c) => c.toUpperCase()) || text,
    name: short.split(" ").slice(0, 5).join(" ").replace(/^./, (c) => c.toUpperCase()) || "Goal",
    mode: "weekly",
    days: ["sun"],
    time: "18:00",
  };
}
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
  // "Remind me tomorrow at 9 to…": a time makes it a reminder, before the
  // "remember…" of a fact.
  if (typeof detectReminder === "function" && detectReminder(t)) return "remind";
  if (detectGoal(t)) return "goal";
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
  else if (form === "remind") reminderFromBar(t);
  else if (form === "goal") editRoutine(detectGoal(t) || { kind: "goal", prompt: t, mode: "weekly", days: ["sun"], time: "18:00" });
  return true;
}

/* A reminder is set at once (no form to fill): the toast says when, and
   offers to change it. A sentence Mav cannot date opens the form. */
async function reminderFromBar(t) {
  const d = detectReminder(t);
  if (!d) return editRoutine({ ...d, mode: "once", kind: "reminder", prompt: t, at: defaultOnce() });
  const job = draftToJob(d);
  if (!LIVE) return toast(`Reminder set for ${onceWhen(job.at)} (demo).`);
  try {
    await api.post("job/save", job);
    loadRoutines();
    refreshDesk();
    toast(`Reminder set for ${onceWhen(job.at)}.`, {
      action: { label: "Change", run: () => editRoutine({ ...job, mode: "once" }, true) },
    });
  } catch (e) {
    toast(e.message || "Could not set the reminder.", { error: true });
  }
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
  if (j && j.at && j.enabled !== false) {
    const t = new Date(String(j.at).replace(" ", "T"));
    return isNaN(t) || t <= now ? null : t;
  }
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
  if (typeof pebbleKnock === "function") pebbleKnock(drafts.length);
  renderLearned();
  renderGoals(jobs);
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

/* Goals on Today: how much time is gone toward each, when the next check-in
   is, and a way to check in now (in the goal's chat). */
function renderGoals(jobs) {
  const sec = $("#deskGoals");
  if (!sec) return;
  const goals = (jobs || []).filter((j) => j.kind === "goal" && j.enabled !== false);
  sec.hidden = !goals.length;
  const now = Date.now();
  sec.querySelector("ul").innerHTML = goals
    .map((g) => {
      const by = new Date(`${g.goal_by}T23:59:00`);
      const since = (Number(g.goal_since) || now / 1000) * 1000;
      const pct = Math.max(0, Math.min(100, Math.round(((now - since) / Math.max(1, by - since)) * 100)));
      const left = Math.ceil((by - now) / 86400e3);
      const next = nextRunOf(g);
      const leftText = left > 1 ? `${left} days left` : left === 1 ? "1 day left" : left === 0 ? "today" : "date passed";
      return `<li class="goal">
        <button class="desk-item" data-goto="routines">
          <span class="desk-ico">${I("target")}</span>
          <span class="what"><strong>${esc(g.prompt)}</strong>
            <span class="goal-track" role="img" aria-label="${pct} % of the time gone"><i style="width:${pct}%"></i></span>
            <span>${esc(leftText)}${next ? ` · next check-in ${esc(whenLabel(next))}` : ""}</span></span>
          <span class="desk-side">${esc(by.toLocaleDateString([], { day: "numeric", month: "short" }))}</span>
        </button></li>`;
    })
    .join("");
  hydrateIcons(sec);
}

/* What Mav learned about you by itself this week (not what you typed):
   keep it, fix it or forget it, right here. "Looks right" clears the list
   until Mav learns something new. */
async function renderLearned() {
  const sec = $("#deskLearned");
  if (!sec) return;
  let mem = null;
  if (LIVE) {
    try {
      mem = await api.get("memory", { retries: 0 });
    } catch (_) {
      return;
    }
  } else mem = { facts: DEMO_LEARNED, reviewed_until: 0 };
  const since = Math.max(Number(mem.reviewed_until) || 0, Date.now() / 1000 - 7 * 86400);
  const learned = (mem.facts || []).filter((f) => f.source !== "dashboard" && Number(f.ts) > since).slice(0, 6);
  sec.hidden = !learned.length;
  sec.querySelector("ul").innerHTML = learned
    .map(
      (f) => `<li class="learned" data-fact="${esc(String(f.id))}">
        <span class="desk-ico">${I("brain")}</span>
        <span class="what"><strong>${esc(f.fact)}</strong><span>${esc(fmtRel(f.ts))}</span></span>
        <span class="learned-acts">
          <button type="button" class="icon-btn" data-learn="edit" title="Fix it">${I("edit")}</button>
          <button type="button" class="icon-btn" data-learn="forget" title="Forget it">${I("trash")}</button>
        </span></li>`,
    )
    .join("");
  sec.dataset.until = String(Math.floor(Date.now() / 1000));
  hydrateIcons(sec);
}
$("#deskLearned")?.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-learn]");
  if (!b) return;
  const li = b.closest("[data-fact]");
  const id = li.dataset.fact;
  const text = li.querySelector("strong").textContent;
  if (!needLive()) return;
  if (b.dataset.learn === "forget") {
    await api.post("memory/fact/delete", { id }).catch(() => {});
    li.classList.add("is-leaving");
    setTimeout(renderLearned, 220);
    toast("Forgotten.");
    return;
  }
  const fixed = await promptDialog("Fix what Mav knows", text, "Save");
  if (!fixed || fixed === text) return;
  try {
    await api.post("memory/fact/update", { id, fact: fixed });
    toast("Fixed.");
    renderLearned();
  } catch (err) {
    toast(err.message || "Could not save it.", { error: true });
  }
});
$("#learnedOk")?.addEventListener("click", async () => {
  const sec = $("#deskLearned");
  if (LIVE) await api.post("memory/review", { until: Number(sec.dataset.until) || Math.floor(Date.now() / 1000) }).catch(() => {});
  sec.classList.add("is-leaving");
  setTimeout(() => {
    sec.hidden = true;
    sec.classList.remove("is-leaving");
  }, 220);
  toast("Thanks: Mav keeps it as it is.");
});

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
