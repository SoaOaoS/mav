/* Mav web app — Settings → Agents: Claude Code and Codex with the person's
   own subscription, their GitHub and GitLab accounts, what each agent may
   touch, the common AGENTS.md, and runs started from here.
   One of the classic scripts index.html loads in order; they share one
   global scope, like the single app.js they came from.

   Nothing secret comes back here: a token typed in a form goes to the agent
   runner and is never sent to the page again. */

/* The helpers of the chat that are such agents → the runner's name. */
const CLI_AGENTS = { "claude-code": "claude", codex: "codex" };
const isCliAgent = (name) => (state.agentInfo[name] || {}).mode === "cli";
const cliApi = {
  get: (path, opts) => api.get(`agents/cli${path}`, opts),
  // Cloning, installing or signing in can take minutes.
  post: (path, body) => api.post(`agents/cli${path}`, body, { timeout: 700000 }),
};

const CLI = { info: null, git: { connections: [], github: {}, gitlab: {} }, grants: [], spaces: [], runs: [], md: null, limits: null, run: null, poll: 0, open: new Set() };
const CLI_STATUS = {
  not_installed: ["Not installed", ""],
  disconnected: ["Not connected", ""],
  starting: ["Starting…", "warn"],
  pending_user: ["Waiting for you", "warn"],
  verifying: ["Checking…", "warn"],
  connected: ["Connected", "ok"],
  expired: ["Sign in again", "warn"],
  error: ["Problem", "warn"],
};
const CLI_MODES = {
  read_only: "Read only: look, change nothing",
  workspace_write: "Work in the repository (recommended)",
  full_auto: "No questions, in its sandbox",
};
const CLI_EFFORTS = { low: "Low", medium: "Medium", high: "High", xhigh: "Very high", max: "Maximum" };
const RUN_STATUS = { running: ["Running", "warn"], done: ["Done", "ok"], cancelled: ["Stopped", ""], error: ["Failed", "warn"], timeout: ["Too long", "warn"] };
const GIT_NAMES = { github: "GitHub", gitlab: "GitLab" };

const cliOptions = (list, current) =>
  list.map(([v, label]) => `<option value="${esc(v)}" ${v === current ? "selected" : ""}>${esc(label)}</option>`).join("");
function cliModelOptions(models, current, first = null) {
  const list = (models || []).map((m) => [m.id, m.id === "default" ? m.label : m.label && m.label !== m.id ? `${m.label} · ${m.id}` : m.id]);
  if (current && !list.some(([id]) => id === current)) list.push([current, current]);
  return cliOptions(first ? [["", first], ...list.filter(([id]) => id)] : list, current);
}
const cliSpaceOptions = (current, first) => {
  const list = CLI.spaces.map((w) => [w.ref, `${w.repo} (${GIT_NAMES[w.provider]})`]);
  if (current && current !== "none" && !list.some(([ref]) => ref === current)) list.push([current, current.replace(/^\w+:/, "")]);
  return cliOptions([...first, ...list], current);
};
const cliError = (e) => toast(e.message || "That did not work.", { error: true });
/* A link the runner gave: only ever a web page. */
const webLink = (url) => (/^https?:\/\//.test(url || "") ? url : "");
const fmtDay = (ts) => new Date(ts * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" });

/* ---------- Loading ---------- */
async function loadCli() {
  if (!LIVE) {
    CLI.info = CLI_DEMO.info;
    Object.assign(CLI, { git: CLI_DEMO.git, grants: CLI_DEMO.grants, spaces: CLI_DEMO.spaces, runs: CLI_DEMO.runs, md: CLI_DEMO.md, limits: CLI_DEMO.limits });
    return renderCli();
  }
  const fresh = newest("cli");
  let info;
  try {
    info = await cliApi.get("");
  } catch (e) {
    info = { available: false, reason: "offline", error: e.message };
  }
  if (!fresh()) return;
  CLI.info = info;
  if (!info.available) return renderCli();
  renderCli();
  const [git, grants, spaces, runs, md, limits] = await Promise.all(
    ["/integrations", "/grants", "/workspaces", "/runs?limit=15", "/agents-md", "/usage"].map((p) => cliApi.get(p).catch(() => null)),
  );
  if (!fresh()) return;
  if (git) CLI.git = git;
  if (grants) CLI.grants = grants.grants || [];
  if (spaces) CLI.spaces = spaces.workspaces || [];
  if (runs) CLI.runs = runs.runs || [];
  if (md) CLI.md = md;
  if (limits) CLI.limits = limits;
  renderCli();
  // Come back to a task still at work (the page was reloaded).
  const busy = CLI.runs.find((r) => r.status === "running" && r.source === "app");
  if (busy && !CLI.run) followCliRun(busy.id, busy.provider);
}
/* A state that is about to change (installing, signing in): look again. */
function watchCli() {
  clearTimeout(CLI.poll);
  const busy = (CLI.info.providers || []).some((p) => p.installing || ["starting", "verifying"].includes(p.status));
  if (!LIVE || !busy || state.view !== "settings" || currentSettingsTab() !== "cli") return;
  CLI.poll = setTimeout(() => refreshCliProviders().catch(() => {}), 2500);
}
async function refreshCliProviders() {
  const info = await cliApi.get("");
  if (!info.available) return info;
  const was = JSON.stringify((CLI.info.providers || []).map((p) => p.status));
  CLI.info = info;
  renderCliProviders();
  // An agent appears in the chat, or leaves it, with its connection.
  if (was !== JSON.stringify(info.providers.map((p) => p.status))) loadAgentsList();
  return info;
}
const cliProvider = (id) => ((CLI.info && CLI.info.providers) || []).find((p) => p.id === id);
const cliConnected = () => ((CLI.info && CLI.info.providers) || []).filter((p) => p.status === "connected");

/* ---------- Drawing ---------- */
function renderCli() {
  const off = !CLI.info.available;
  $("#cliOff").hidden = !off;
  $("#cliBody").hidden = off;
  if (off) {
    const setUp = CLI.info.reason === "not_set_up";
    $("#cliOff").innerHTML = `<strong>${setUp ? "The agents are not set up on this Mav" : "The agent runner does not answer"}</strong>
      ${setUp
        ? isOwner()
          ? "Update Mav on its server, then come back: with the installer, run <code>mav update</code>; with Docker, set <code>MAV_RUNNER_TOKEN</code> and start the <code>agents</code> profile. <a class=\"link\" href=\"https://getmav.dev/docs/agents-abonnement.html\" target=\"_blank\" rel=\"noopener\">How it works</a>"
          : "Ask the person who runs this Mav."
        : `${esc(CLI.info.error || "")} ${isOwner() ? "On the server: <code>mav logs agents</code>" : ""}`}`;
    return;
  }
  const box = CLI.info.sandbox || {};
  $("#cliSandbox").hidden = box.ok !== false;
  $("#cliSandbox").textContent = box.ok === false ? `The agents cannot run on this server yet: ${box.error}` : "";
  renderCliProviders();
  renderCliLimits();
  renderCliGit();
  renderCliGrants();
  renderCliSpaces();
  renderCliMd();
  renderCliForm();
  renderCliRuns();
}

function cliCard(p) {
  const [label, kind] = CLI_STATUS[p.status] || [p.status, ""];
  const s = p.settings || {};
  const ready = p.status !== "not_installed";
  const owner = CLI.info.owner;
  const acts = [];
  if (p.installing) acts.push(`<span class="hint">Installing…</span>`);
  else if (!ready && owner) acts.push(`<button class="btn btn-primary btn-sm" data-cli="install">${I("download")} Install</button>`);
  else if (ready) {
    if (p.status === "connected") {
      acts.push(`<button class="btn btn-ghost btn-sm" data-cli="test">Test</button>`,
        `<button class="btn btn-ghost btn-sm danger" data-cli="disconnect">Disconnect</button>`);
    } else acts.push(`<button class="btn btn-primary btn-sm" data-cli="connect">${I("key")} ${p.status === "expired" ? "Reconnect" : "Connect"}</button>`);
  }
  const model = (p.models || []).find((m) => m.id === s.model) || {};
  const efforts = Object.entries(CLI_EFFORTS).filter(([e]) => !model.efforts || model.efforts.includes(e) || e === s.reasoning_effort);
  return `<div class="card cli-card" data-provider="${p.id}">
    <div class="cli-head">
      ${agentAvatar(p.agent)}
      <div class="ltext"><strong>${esc(p.name)}</strong>
        <span class="lmeta">${p.version ? `version ${esc(p.version)}` : "runs on this server"}${p.account ? ` · ${esc(p.account)}` : ""}</span></div>
      <span class="badge ${kind}" data-status="${esc(p.status)}">${esc(label)}</span>
    </div>
    ${p.error || p.install_error ? `<p class="hint warn">${esc(p.error || p.install_error)}</p>` : ""}
    ${!ready && !owner ? `<p class="hint">The owner of this Mav can install it.</p>` : ""}
    <div class="row wrap cli-acts">${acts.join("")}<span class="hint">${p.status === "connected" && p.last_check_at ? `checked ${esc(fmtRel(p.last_check_at))}` : ""}</span></div>
    ${ready ? `<div class="field-grid">
      <div class="field"><label for="cli-${p.id}-model">Model</label>
        <select id="cli-${p.id}-model" data-set="model">${cliModelOptions(p.models, s.model)}</select></div>
      <div class="field"><label for="cli-${p.id}-space">Works in</label>
        <select id="cli-${p.id}-space" data-set="workspace">${cliSpaceOptions(s.workspace, [["", "An empty folder"]])}</select></div>
    </div>
    <details class="cli-more" data-keep="more-${p.id}" ${CLI.open.has(`more-${p.id}`) ? "open" : ""}><summary>More options</summary>
      <div class="field-grid">
        <div class="field"><label for="cli-${p.id}-effort">Reasoning</label>
          <select id="cli-${p.id}-effort" data-set="reasoning_effort">${cliOptions([["", "The agent's own"], ...efforts], s.reasoning_effort)}</select></div>
        <div class="field"><label for="cli-${p.id}-mode">What it may do</label>
          <select id="cli-${p.id}-mode" data-set="sandbox_mode">${cliOptions(Object.entries(CLI_MODES), s.sandbox_mode)}</select></div>
        <div class="field"><label for="cli-${p.id}-fallback">If the model fails</label>
          <select id="cli-${p.id}-fallback" data-set="fallback_model">${cliModelOptions((p.models || []).filter((m) => m.id !== "default"), s.fallback_model, "Say so")}</select></div>
        <div class="field"><label for="cli-${p.id}-time">Stop after (minutes)</label>
          <input id="cli-${p.id}-time" type="number" min="1" max="240" value="${Math.max(1, Math.round((s.timeout_s || 300) / 60))}" data-set="timeout_s" /></div>
      </div>
      <div class="row wrap">
        <label class="check"><input type="checkbox" data-set="enabled" ${s.enabled !== false ? "checked" : ""} /> Show it in my chats</label>
        ${owner ? `<button class="btn btn-ghost btn-sm" data-cli="everybody" title="The choices above become everybody's starting point">Use for everybody</button>
        <button class="btn btn-ghost btn-sm" data-cli="models">Edit the model list</button>
        <button class="btn btn-ghost btn-sm" data-cli="install">${p.version === p.tested_version ? "Another version" : `Update to ${esc(p.tested_version)}`}</button>` : ""}
      </div>
    </details>` : ""}
  </div>`;
}
function renderCliProviders() {
  $("#cliProviders").innerHTML = (CLI.info.providers || []).map(cliCard).join("");
  watchCli();
}

/* ---------- Limits: what is left of each subscription ---------- */
function fmtWhen(ts) {
  const d = new Date(ts * 1000);
  const diff = (d - new Date()) / 1000;
  if (diff <= 0) return "now";
  if (diff < 6 * 3600) {
    const mins = Math.max(1, Math.round(diff / 60));
    const h = Math.floor(mins / 60);
    return h ? `in ${h} h ${String(mins % 60).padStart(2, "0")}` : `in ${mins} min`;
  }
  if (diff < 24 * 3600) return `at ${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
  return `on ${d.toLocaleDateString([], { day: "numeric", month: "short" })}`;
}
function cliLimitCard(id, p) {
  if (!p || p.connected === false) return "";
  const name = id === "claude" ? "Claude Code" : "Codex";
  const plan = p.plan ? ` · ${p.plan.charAt(0).toUpperCase()}${p.plan.slice(1)}` : "";
  let inner = "";
  if (p.status === "error") {
    inner = `<p class="hint warn">${esc(p.error || "Could not read the limits.")}</p>`;
  } else {
    const rows = (p.windows || [])
      .map((w) => {
        const pct = Math.max(0, Math.min(100, w.pct || 0));
        const cls = pct >= 100 ? "is-over" : pct >= 80 ? "is-high" : "";
        return `<div class="limit-row">
          <span class="limit-label">${esc(w.label)}</span>
          <div class="usage-meter ${cls}"><i style="width:${pct}%"></i></div>
          <span class="limit-pct">${Math.round(w.pct || 0)}%</span>
          <span class="limit-when">${w.resets_at ? `resets ${esc(fmtWhen(w.resets_at))}` : ""}</span>
        </div>`;
      })
      .join("");
    inner = `<div class="limit-rows">${rows || `<p class="hint">No window reported.</p>`}</div>`;
  }
  const t = ((CLI.limits && CLI.limits.totals && CLI.limits.totals[id]) || { today: 0, week: 0 });
  const days = (CLI.limits && CLI.limits.days) || [];
  const vals = days.map((d) => d[id] || 0);
  const max = Math.max(...vals, 0);
  const bars = vals
    .map((v, i) => {
      const h = max ? Math.max(2, Math.round((90 * v) / max)) : 2;
      return `<i class="${v ? "" : "is-zero"}" style="height:${h}px" title="${esc(days[i].day)} · ${compact(v)} tokens"></i>`;
    })
    .join("");
  return `<div class="card limit-card" data-limit="${id}">
    <div class="cli-head">
      ${agentAvatar(id === "claude" ? "claude-code" : "codex")}
      <div class="ltext"><strong>${esc(name)}${esc(plan)}</strong>
        <span class="lmeta">${p.checked_at ? `checked ${esc(fmtRel(p.checked_at))}` : ""}</span></div>
    </div>
    ${inner}
    <div class="limit-tokens"><span>Today <strong>${compact(t.today || 0)}</strong></span><span>7 days <strong>${compact(t.week || 0)}</strong></span></div>
    <div class="usage-bars limit-bars" aria-label="Tokens per day, last 7 days">${bars}</div>
  </div>`;
}
function renderCliLimits() {
  const el = $("#cliLimits");
  if (!el) return;
  if (!CLI.limits) {
    el.innerHTML = "";
    return;
  }
  const prov = CLI.limits.providers || {};
  const cards = ["claude", "codex"].map((id) => cliLimitCard(id, prov[id])).filter(Boolean).join("");
  el.innerHTML = cards || `<p class="hint">Connect Claude Code or Codex to see what is left of their limits.</p>`;
}

function renderCliGit() {
  const g = CLI.git;
  $("#cliGit").innerHTML = ["gitlab", "github"].map((p) => {
    const mine = g.connections.filter((c) => c.provider === p);
    const host = ((g[p] || {}).url || "").replace(/^https?:\/\//, "");
    return `<div class="card cli-card" data-git="${p}">
      <div class="cli-head"><span class="cm-icon sm">${I("branch")}</span>
        <div class="ltext"><strong>${GIT_NAMES[p]}</strong><span class="lmeta">${esc(host)}</span></div>
        ${p === "gitlab" && CLI.info.owner ? `<button class="btn btn-ghost btn-sm" data-cli="git-server">Address</button>` : ""}
        <button class="btn btn-ghost btn-sm" data-cli="git-connect">${I("plus")} Connect</button></div>
      ${mine.length ? `<ul class="cli-list">${mine.map((c) => `<li data-id="${c.id}">
        <div class="ltext"><strong>${esc(c.label)}${c.label !== c.account ? ` <small>${esc(c.account)}</small>` : ""}</strong>
          <span class="lmeta">${{ pat: "personal token", bot: "bot token", oauth: "signed in", github_app: "GitHub App" }[c.mode] || c.mode}${c.expires_at ? ` · until ${esc(fmtDay(c.expires_at))}` : ""}</span>
          ${(c.scopes || []).length ? `<span class="hint">${esc(c.scopes.join(", "))}</span>` : ""}
          ${c.error || c.warning ? `<span class="hint warn">${esc(c.error || c.warning)}</span>` : ""}</div>
        <span class="badge ${c.status === "connected" ? "ok" : "warn"}">${{ connected: "Connected", expired: "Expired" }[c.status] || "Problem"}</span>
        ${c.mode === "oauth" ? "" : `<button class="icon-btn" data-cli="git-rotate" title="Replace the token" aria-label="Replace the token">${I("refresh")}</button>`}
        <button class="icon-btn danger" data-cli="git-disconnect" title="Disconnect" aria-label="Disconnect">${I("trash")}</button></li>`).join("")}</ul>`
        : `<p class="hint">Not connected.${p === "gitlab" && CLI.info.owner && host === "gitlab.com" ? " Hosting your own GitLab? Give its address first." : ""}</p>`}
    </div>`;
  }).join("");
  $("#cliGitServer").hidden = !CLI.info.owner;
}

function renderCliGrants() {
  const label = (id) => (CLI.git.connections.find((c) => c.id === id) || {}).label || "";
  $("#cliGrants").innerHTML = CLI.grants.length
    ? CLI.grants.map((g) => `<li data-id="${g.id}">${agentAvatar(g.agent, "sm")}
        <div class="ltext"><strong>${esc(agentDisplay(g.agent))} · ${GIT_NAMES[g.provider]}${label(g.connection) ? ` <small>${esc(label(g.connection))}</small>` : ""}</strong>
          <span class="lmeta">${g.repos.map(esc).join(", ")}</span></div>
        <span class="badge ${g.status === "active" ? (g.mode === "write" ? "warn" : "ok") : "warn"}">${g.status !== "active" ? "Expired" : g.mode === "write" ? "Read and write" : "Read"}</span>
        <button class="icon-btn" data-cli="grant-edit" title="Change" aria-label="Change">${I("edit")}</button>
        <button class="icon-btn danger" data-cli="grant-revoke" title="Take back" aria-label="Take back">${I("x")}</button></li>`).join("")
    : `<li class="empty">No agent can open your repositories yet.</li>`;
  $("#cliGrantAdd").disabled = !CLI.git.connections.length;
}

function renderCliSpaces() {
  $("#cliSpaces").innerHTML = CLI.spaces.length
    ? CLI.spaces.map((w) => {
        const bits = [w.branch && `on ${w.branch}`, w.changed && `${w.changed} changed file${w.changed > 1 ? "s" : ""}`,
          w.unpushed && `${w.unpushed} commit${w.unpushed > 1 ? "s" : ""} not pushed`, `updated ${fmtRel(w.updated_at)}`].filter(Boolean);
        return `<li data-id="${esc(w.id)}"><div class="ltext"><strong>${esc(w.repo)} <small>${GIT_NAMES[w.provider]}</small></strong>
          <span class="lmeta">${esc(bits.join(" · "))}</span></div>
          <button class="icon-btn" data-cli="space-show" title="See the changes" aria-label="See the changes">${I("eye")}</button>
          <button class="icon-btn" data-cli="space-update" title="Update from the server" aria-label="Update from the server">${I("refresh")}</button>
          <button class="icon-btn danger" data-cli="space-delete" title="Delete this copy" aria-label="Delete this copy">${I("trash")}</button></li>`;
      }).join("")
    : `<li class="empty">Nothing cloned yet. An agent works on a copy kept on this server.</li>`;
  $("#cliSpaceAdd").disabled = !CLI.git.connections.length;
}

function renderCliMd() {
  if (!CLI.md) return;
  const ed = $("#cliMd");
  if (!ed.dataset.dirty) ed.value = CLI.md.extra_text ?? CLI.md.text ?? "";
  const base = $("#cliMdBase");
  if (base) base.textContent = CLI.md.base_text || "";
  ed.readOnly = !CLI.info.owner;
  $("#cliMdSave").hidden = !CLI.info.owner;
  const v = CLI.md.versions || [];
  $("#cliMdOld").hidden = !CLI.info.owner || !v.length;
  $("#cliMdOld").innerHTML = `<option value="">Earlier versions</option>${v.map((t) => `<option value="${t}">${esc(new Date(t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }))}</option>`).join("")}`;
  $("#cliMdInfo").textContent = CLI.md.updated_at ? `Changed ${fmtRel(CLI.md.updated_at)}${CLI.md.updated_by ? ` by ${CLI.md.updated_by}` : ""}` : "";
}

function renderCliForm() {
  const ready = cliConnected();
  const sel = $("#cliRunAgent");
  const keep = sel.value;
  sel.innerHTML = cliOptions(ready.map((p) => [p.id, p.name]), ready.some((p) => p.id === keep) ? keep : "");
  $("#cliRunCard").hidden = !ready.length;
  $("#cliRunNone").hidden = !!ready.length;
  if (ready.length) renderCliFormAgent();
}
function renderCliFormAgent() {
  const p = cliProvider($("#cliRunAgent").value) || cliConnected()[0];
  const def = (p.models.find((m) => m.id === p.settings.model) || {}).label || p.settings.model;
  $("#cliRunModel").innerHTML = cliModelOptions(p.models.filter((m) => m.id !== p.settings.model), "", `As set above (${def})`);
  $("#cliRunSpace").innerHTML = cliSpaceOptions(p.settings.workspace, [["none", "An empty folder"]]);
}

function renderCliRuns() {
  $("#cliRuns").innerHTML = CLI.runs.length
    ? CLI.runs.map((r) => {
        const [label, kind] = RUN_STATUS[r.status] || [r.status, ""];
        const p = cliProvider(r.provider) || {};
        const bits = [fmtRel(r.started_at), r.duration_s != null && r.status !== "running" ? fmtSeconds(r.duration_s * 1000) : "", r.model,
          (r.workspace || "").replace(/^(\w+:|none$)/, ""), { chat: "chat", routine: "routine", test: "test" }[r.source]].filter(Boolean);
        return `<li data-id="${r.id}">${agentAvatar(p.agent, "sm")}
          <button class="ltext cli-run" data-cli="run-show"><strong>${esc(r.prompt_summary || "…")}</strong><span class="lmeta">${esc(bits.join(" · "))}</span></button>
          <span class="badge ${kind}">${esc(label)}</span></li>`;
      }).join("")
    : `<li class="empty">Nothing yet.</li>`;
}

/* ---------- Signing in to an agent ---------- */
async function connectCli(id) {
  const name = (cliProvider(id) || {}).name;
  const wait = toast(`Starting ${name}…`, { duration: 90000 });
  let flow;
  try {
    flow = await cliApi.post(`/${id}/connect/start`, {});
  } catch (e) {
    return cliError(e);
  } finally {
    wait();
  }
  const link = webLink(flow.url);
  let open = true;
  modal.open({
    title: `Connect ${name}`,
    size: "small",
    body: `<ol class="cli-steps">
      <li>Open the sign-in page and allow access with your own account.<br>
        <a class="btn btn-primary btn-sm" id="cliSignIn" href="${esc(link)}" target="_blank" rel="noopener noreferrer">Open the sign-in page</a></li>
      ${flow.needs_code
        ? `<li><label for="cliCode">Paste the code the page gives you.</label><input id="cliCode" autocomplete="off" spellcheck="false" /></li>`
        : `<li>Type this code there:<br><button class="cli-code" id="cliCopyCode" type="button" title="Copy">${esc(flow.code)}</button></li><li>Come back here: this closes by itself.</li>`}
      </ol><p class="status-text" id="cliFlowState" role="status"></p>
      <p class="hint">You sign in to the official ${esc(name)} program, on your provider's own page. Mav never sees your password, and its credentials stay on this server.</p>`,
    actions: [
      { label: "Cancel", run: () => (cliApi.post(`/${id}/disconnect`, {}).catch(() => {}).then(refreshCliProviders), true) },
      ...(flow.needs_code ? [{
        label: "Connect",
        kind: "btn-primary",
        run: async (btn) => {
          const code = $("#cliCode").value.trim();
          if (!code) return false;
          btn.disabled = true;
          setStatus("cliFlowState", "Checking…");
          try {
            const r = await cliApi.post(`/${id}/connect/complete`, { flow_id: flow.flow_id, code });
            if (r.status !== "connected") throw new Error(r.error || "That code was not accepted.");
            cliConnectedToast(name);
            return true;
          } catch (e) {
            setStatus("cliFlowState", e.message, "err");
            btn.disabled = false;
            return false;
          } finally {
            refreshCliProviders().then(renderCliForm).catch(() => {});
          }
        },
      }] : []),
    ],
    onClose: () => (open = false),
  });
  if (flow.needs_code) return;
  $("#cliCopyCode").addEventListener("click", () => copyText(flow.code).then(() => toast("Copied.")));
  while (open) {
    await sleep(3000);
    if (!open) return;
    let p;
    try {
      p = ((await refreshCliProviders()).providers || []).find((x) => x.id === id);
    } catch (_) {
      continue;
    }
    if (!p || ["pending_user", "starting", "verifying"].includes(p.status) || !open) continue;
    if (p.status === "connected") {
      modal.close();
      cliConnectedToast(name);
      renderCliForm();
    } else setStatus("cliFlowState", p.error || "The sign-in did not finish. Try again.", "err");
    return;
  }
}
function cliConnectedToast(name) {
  toast(`${name} is connected.`, { action: { label: "Chat with it", run: () => newChat(Object.keys(CLI_AGENTS).find((a) => agentDisplay(a) === name || CLI_AGENTS[a] === (CLI.info.providers.find((p) => p.name === name) || {}).id)) } });
}

/* ---------- What the cards' buttons do ---------- */
const cliActions = {
  connect: (el) => connectCli(el.closest("[data-provider]").dataset.provider),
  disconnect: async (el) => {
    const id = el.closest("[data-provider]").dataset.provider;
    const name = cliProvider(id).name;
    if (!(await confirmDialog(`Disconnect ${name}?`, "Its credentials are erased from this server, and what it is doing for you stops.", "Disconnect"))) return;
    await cliApi.post(`/${id}/disconnect`, {});
    await refreshCliProviders();
    renderCliForm();
  },
  test: async (el) => {
    const id = el.closest("[data-provider]").dataset.provider;
    el.disabled = true;
    const done = toast(`Asking ${cliProvider(id).name} for one word…`, { duration: 120000 });
    try {
      const r = await cliApi.post(`/${id}/test`, {});
      done();
      if (r.ok === false) toast(r.error || "It did not answer.", { error: true });
      else toast(`It answers${r.model ? ` (${r.model})` : ""}.`);
    } finally {
      done();
      refreshCliProviders().catch(() => {});
    }
  },
  install: async (el) => {
    const id = el.closest("[data-provider]").dataset.provider;
    const p = cliProvider(id);
    let version = "";
    if (p.version && p.version === p.tested_version) {
      version = await promptDialog(`Version of ${p.name}`, "latest", "Install");
      if (!version) return;
    }
    await cliApi.post(`/${id}/install`, { version });
    toast(`Installing ${p.name}…`);
    refreshCliProviders().catch(() => {});
  },
  everybody: async (el) => {
    const id = el.closest("[data-provider]").dataset.provider;
    const { workspace, enabled, ...settings } = cliProvider(id).settings; // eslint-disable-line no-unused-vars
    await cliApi.post("/config", { provider: id, scope: "everybody", settings });
    toast("Everybody starts with these choices.");
  },
  models: async (el) => {
    const id = el.closest("[data-provider]").dataset.provider;
    const text = await promptDialog("Models, one per line: name | label", cliProvider(id).models.map((m) => `${m.id} | ${m.label || m.id}`).join("\n"));
    if (text == null) return;
    const models = text.split("\n").map((l) => l.split("|").map((x) => x.trim())).filter(([i]) => i).map(([i, label]) => ({ id: i, label: label || i }));
    await cliApi.post(`/${id}/models`, { models });
    refreshCliProviders();
    toast("Model list saved.");
  },
  "git-connect": (el) => gitDialog(el.closest("[data-git]").dataset.git),
  "git-server": () => gitServerDialog(),
  "git-rotate": (el) => gitDialog(el.closest("[data-git]").dataset.git, CLI.git.connections.find((c) => c.id === Number(el.closest("[data-id]").dataset.id))),
  "git-disconnect": async (el) => {
    const id = Number(el.closest("[data-id]").dataset.id);
    const c = CLI.git.connections.find((x) => x.id === id);
    if (!(await confirmDialog(`Disconnect ${c.label}?`, `The token is erased from this server and the agents lose what it gave them. Revoke it on ${GIT_NAMES[c.provider]} too if you no longer need it.`, "Disconnect"))) return;
    await cliApi.post(`/integrations/${c.provider}/disconnect`, { id });
    loadCli();
  },
  "grant-edit": (el) => grantDialog(CLI.grants.find((g) => g.id === Number(el.closest("[data-id]").dataset.id))),
  "grant-revoke": async (el) => {
    await cliApi.post("/grants", { action: "revoke", id: Number(el.closest("[data-id]").dataset.id) });
    toast("Taken back. It applies from the agent's next task.");
    loadCli();
  },
  "space-show": async (el) => {
    const w = await cliApi.get(`/workspaces?id=${encodeURIComponent(el.closest("[data-id]").dataset.id)}`);
    modal.open({
      title: w.repo,
      size: "large",
      body: `<h3 class="sub">Last commits</h3><pre class="cli-log">${esc(w.log || "None.")}</pre>
        <h3 class="sub">Changes compared to ${esc(w.default_branch)}</h3><pre class="cli-log">${esc(w.diff || "None.")}</pre>`,
      actions: [{ label: "Close", kind: "btn-primary" }],
    });
  },
  "space-update": async (el) => {
    const done = toast("Updating…", { duration: 600000 });
    try {
      await cliApi.post("/workspaces", { action: "update", id: el.closest("[data-id]").dataset.id });
    } finally {
      done();
    }
    toast("Up to date.");
    loadCli();
  },
  "space-delete": async (el) => {
    const w = CLI.spaces.find((x) => x.id === el.closest("[data-id]").dataset.id);
    if (!(await confirmDialog(`Delete the copy of ${w.repo}?`, `The repository on ${GIT_NAMES[w.provider]} stays as it is.`, "Delete"))) return;
    const drop = (force) => cliApi.post("/workspaces", { action: "delete", id: w.id, force });
    try {
      await drop(false);
    } catch (e) {
      if (!e.data || e.data.kind !== "unsaved") throw e;
      if (!(await confirmDialog("There is work here that was not pushed", "Deleting this copy loses it for good.", "Delete anyway"))) return;
      await drop(true);
    }
    loadCli();
  },
  "run-show": async (el) => {
    const r = await cliApi.get(`/runs/${el.closest("[data-id]").dataset.id}`);
    if (r.status === "running") return followCliRun(r.id, r.provider);
    $("#cliConsole").hidden = false;
    cliConsole.reset(r);
    replayCliRun(r.id);
    $("#cliConsole").scrollIntoView({ block: "nearest", behavior: "smooth" });
  },
};

/* ---------- GitHub and GitLab ---------- */
function gitDialog(provider, replace = null) {
  const g = CLI.git[provider] || {};
  const url = provider === "github" ? "https://github.com/settings/personal-access-tokens/new" : `${g.url || "https://gitlab.com"}/-/user_settings/personal_access_tokens`;
  const how = provider === "github"
    ? `Use any <a class="link" href="${url}" target="_blank" rel="noopener noreferrer">GitHub token</a> you want — fine-grained or classic — with any scopes and expiration. Mav keeps it as is; its own permissions are the real limit.`
    : `Use any <a class="link" href="${esc(webLink(url))}" target="_blank" rel="noopener noreferrer">personal, project or bot token</a>, with the scopes you choose (admin included). The token's own permissions are the real limit.`;
  const modes = [["pat", provider === "github" ? "A GitHub token" : "A token"]];
  if (provider === "github") {
    if (g.oauth) modes.push(["oauth", "Sign in on GitHub"]);
    modes.push(["github_app", "A GitHub App (tokens of one hour)"]);
  } else modes.push(["bot", "A bot account's token"]);
  modal.open({
    title: replace ? `Replace the token of ${replace.label}` : `Connect ${GIT_NAMES[provider]}`,
    size: "small",
    body: `${replace ? "" : `<div class="field"><label for="gitMode">With</label><select id="gitMode">${cliOptions(modes, "pat")}</select></div>`}
      <div data-for="pat bot"><p class="hint">${how}</p>
        <div class="field"><label for="gitToken">Token</label><input id="gitToken" type="password" autocomplete="new-password" spellcheck="false" /></div></div>
      <div data-for="github_app" hidden><div class="field-grid">
          <div class="field"><label for="gitAppId">App ID</label><input id="gitAppId" autocomplete="off" /></div>
          <div class="field"><label for="gitInstall">Installation ID</label><input id="gitInstall" inputmode="numeric" autocomplete="off" /></div></div>
        <div class="field"><label for="gitKey">Private key (.pem)</label><textarea id="gitKey" rows="4" spellcheck="false" autocomplete="off"></textarea></div></div>
      <div data-for="oauth" hidden><p class="hint">You will be given a code to type on GitHub.</p></div>
      ${replace ? "" : `<div class="field"><label for="gitLabel">Name (optional)</label><input id="gitLabel" maxlength="40" placeholder="e.g. work, personal" /></div>`}
      <p class="status-text" id="gitState" role="status"></p>
      <p class="hint">Kept encrypted on this server. It is never shown again, here or to the assistant.</p>`,
    actions: [
      { label: "Cancel" },
      {
        label: replace ? "Replace" : "Connect",
        kind: "btn-primary",
        run: async (btn) => {
          const mode = replace ? replace.mode : $("#gitMode").value;
          const body = { mode };
          if (replace) body.id = replace.id;
          else body.label = $("#gitLabel").value.trim();
          if (mode === "github_app") Object.assign(body, { app_id: $("#gitAppId").value.trim(), installation_id: $("#gitInstall").value.trim(), private_key: $("#gitKey").value.trim() });
          else if (mode !== "oauth") body.token = $("#gitToken").value.trim();
          btn.disabled = true;
          setStatus("gitState", "Checking…");
          try {
            const r = await cliApi.post(`/integrations/${provider}/${replace ? "rotate" : "connect/start"}`, body);
            // Not kept in the page either.
            ["#gitToken", "#gitKey"].forEach((s) => ($(s).value = ""));
            if (r.pending) {
              setTimeout(() => gitDeviceDialog(provider, r), 0);
              return true;
            }
            toast(r.connection && r.connection.warning ? r.connection.warning : `${GIT_NAMES[provider]} is connected.`, { duration: r.connection && r.connection.warning ? 9000 : 0 });
            loadCli();
            return true;
          } catch (e) {
            setStatus("gitState", e.message, "err");
            btn.disabled = false;
            return false;
          }
        },
      },
    ],
  });
  const show = (mode) => $$("#modalBody [data-for]").forEach((d) => (d.hidden = !d.dataset.for.split(" ").includes(mode)));
  if (replace) show(replace.mode);
  else $("#gitMode").addEventListener("change", (e) => show(e.target.value));
}
async function gitDeviceDialog(provider, flow) {
  let open = true;
  modal.open({
    title: `Sign in on ${GIT_NAMES[provider]}`,
    size: "small",
    body: `<ol class="cli-steps"><li><a class="btn btn-primary btn-sm" href="${esc(webLink(flow.url))}" target="_blank" rel="noopener noreferrer">Open ${GIT_NAMES[provider]}</a></li>
      <li>Type this code there:<br><button class="cli-code" id="cliCopyCode" type="button" title="Copy">${esc(flow.code)}</button></li></ol>
      <p class="status-text" id="gitState" role="status">Waiting for you…</p>`,
    actions: [{ label: "Cancel" }],
    onClose: () => (open = false),
  });
  $("#cliCopyCode").addEventListener("click", () => copyText(flow.code).then(() => toast("Copied.")));
  while (open) {
    await sleep(5000);
    if (!open) return;
    try {
      const r = await cliApi.post(`/integrations/${provider}/connect/complete`, {});
      if (r.pending) continue;
      modal.close();
      toast(`${GIT_NAMES[provider]} is connected.`);
      return loadCli();
    } catch (e) {
      if (e.network) continue;
      return open && setStatus("gitState", e.message, "err");
    }
  }
}

/* The owner's part: which GitLab, and the GitHub App used to sign in. */
$("#cliGitServer").addEventListener("click", () => gitServerDialog());
async function gitServerDialog() {
  if (!needLive()) return;
  let cfg;
  try {
    cfg = (await cliApi.get("/config")).global;
  } catch (e) {
    return cliError(e);
  }
  modal.open({
    title: "Git servers",
    size: "small",
    body: `<div class="field"><label for="gsUrl">Address of your GitLab</label><input id="gsUrl" value="${esc(cfg.gitlab_url || "")}" placeholder="https://gitlab.example.com" inputmode="url" autocapitalize="off" spellcheck="false" />
        <small class="hint">Your own GitLab, or https://gitlab.com. Only this server needs to reach it: it can stay on your private network.</small>
        <small class="hint warn" id="gsPlain" hidden>Without https, tokens cross your network in the clear. Accepted for a private address only.</small></div>
      <div class="field"><label for="gsCa">Its certificate authority (optional)</label><textarea id="gsCa" rows="3" spellcheck="false" placeholder="${cfg.gitlab_ca ? "One is in use. Paste another to replace it." : "-----BEGIN CERTIFICATE-----"}"></textarea>
        ${cfg.gitlab_ca ? `<label class="check"><input type="checkbox" id="gsCaDrop" /> Remove the one in use</label>` : ""}</div>
      <div class="field"><label for="gsClient">Client ID of your GitHub App (optional)</label><input id="gsClient" value="${esc(cfg.github_client_id || "")}" autocomplete="off" />
        <small class="hint">Lets people sign in on GitHub with a code instead of pasting a token. Turn on “Device flow” in the App.</small></div>
      <p class="status-text" id="gsState" role="status"></p>`,
    actions: [
      { label: "Cancel" },
      {
        label: "Save",
        kind: "btn-primary",
        run: async (btn) => {
          const g = { gitlab_url: $("#gsUrl").value.trim(), github_client_id: $("#gsClient").value.trim() };
          if (btn.dataset.force) g.gitlab_force = true;
          const ca = $("#gsCa").value.trim();
          if (ca) g.gitlab_ca = `${ca}\n`;
          else if ($("#gsCaDrop") && $("#gsCaDrop").checked) g.gitlab_ca = "";
          btn.disabled = true;
          setStatus("gsState", "Checking…");
          try {
            const r = await cliApi.post("/config", { global: g });
            toast(r.global.gitlab_url !== cfg.gitlab_url && !g.gitlab_force ? `GitLab answers at ${r.global.gitlab_url}.` : "Saved.");
            loadCli();
          } catch (e) {
            setStatus("gsState", e.message, "err");
            btn.disabled = false;
            // It may only be off for now: the owner can keep the address anyway.
            if (e.data && e.data.kind === "unreachable") {
              btn.dataset.force = "1";
              btn.textContent = "Save anyway";
            }
            return false;
          }
        },
      },
    ],
  });
  const plain = () => ($("#gsPlain").hidden = !/^http:/i.test($("#gsUrl").value.trim()));
  plain();
  ["gsUrl", "gsCa"].forEach((id) => $(`#${id}`).addEventListener("input", () => {
    plain();
    const btn = $("#modal [data-force]");
    if (btn) {
      delete btn.dataset.force;
      btn.textContent = "Save";
    }
  }));
}

/* Fill a box with a connection's repositories, as ticks (several) or as a list. */
async function repoPicker(box, connection, chosen, name = "repo") {
  const fresh = newest("repos");
  box.innerHTML = `<p class="hint">Listing the repositories…</p>`;
  const c = CLI.git.connections.find((x) => x.id === Number(connection));
  let repos = [];
  try {
    repos = (await cliApi.get(`/integrations/${c.provider}/repos?connection=${c.id}`)).repos || [];
  } catch (e) {
    if (fresh()) box.innerHTML = `<p class="hint warn">${esc(e.message)}</p>`;
    return;
  }
  if (!fresh()) return;
  chosen.filter((r) => !repos.some((x) => x.repo === r)).forEach((repo) => repos.unshift({ repo }));
  box.innerHTML = repos.length
    ? `<input type="search" placeholder="Filter…" aria-label="Filter the repositories" /><div class="cli-repos">${repos.map((r) =>
        `<label class="check"><input type="${name === "one" ? "radio" : "checkbox"}" name="${name}" value="${esc(r.repo)}" ${chosen.includes(r.repo) ? "checked" : ""} /> ${esc(r.repo)}${r.write === false ? ` <small class="hint">read only</small>` : ""}</label>`).join("")}</div>`
    : `<p class="hint">This account opens no repository.</p>`;
  const q = box.querySelector("input[type=search]");
  if (q) q.addEventListener("input", () => box.querySelectorAll(".cli-repos label").forEach((l) => (l.hidden = !l.textContent.toLowerCase().includes(q.value.trim().toLowerCase()))));
}
const connectionOptions = (current) => cliOptions(CLI.git.connections.map((c) => [String(c.id), `${GIT_NAMES[c.provider]} · ${c.label}`]), String(current || ""));

function grantDialog(g = null) {
  const first = g ? g.connection : (CLI.git.connections[0] || {}).id;
  modal.open({
    title: "What an agent may open",
    body: `<div class="field-grid">
        <div class="field"><label for="grAgent">Agent</label><select id="grAgent">${cliOptions(CLI.info.providers.map((p) => [p.agent, p.name]), g ? g.agent : "")}</select></div>
        <div class="field"><label for="grConn">With</label><select id="grConn">${connectionOptions(first)}</select></div>
        <div class="field"><label for="grMode">It may</label><select id="grMode">${cliOptions([["read", "Read: no write token"], ["write", "Full token: write and whatever the token allows"]], g ? g.mode : "read")}</select></div>
        <div class="field"><label for="grDays">For (days)</label><input id="grDays" type="number" min="1" max="90" value="90" /></div>
      </div>
      <div class="field"><span class="field-label">Repositories</span><div id="grRepos"></div></div>
      <p class="hint" id="grNote"></p>`,
    actions: [
      { label: "Cancel" },
      {
        label: "Allow",
        kind: "btn-primary",
        run: async (btn) => {
          const c = CLI.git.connections.find((x) => x.id === Number($("#grConn").value));
          btn.disabled = true;
          try {
            await cliApi.post("/grants", { agent: $("#grAgent").value, provider: c.provider, connection: c.id, mode: $("#grMode").value,
              days: Number($("#grDays").value) || 90, repos: $$("#grRepos input:checked").map((x) => x.value) });
            toast("Allowed.");
            loadCli();
          } catch (e) {
            cliError(e);
            btn.disabled = false;
            return false;
          }
        },
      },
    ],
  });
  const note = () => {
    const c = CLI.git.connections.find((x) => x.id === Number($("#grConn").value)) || {};
    $("#grNote").textContent = $("#grMode").value === "write"
      ? "While it works, the agent holds this account's token: what the token itself allows is the real limit. Keep your main branch protected."
      : !c.read_token ? "The agent works on a copy and is not given this account's token, which could write."
      : c.mode === "github_app" ? "The agent works on a copy, with a token that only reads these repositories."
      : "The agent works on a copy, and holds this account's token: it only reads, but every project it opens.";
  };
  note();
  $("#grMode").addEventListener("change", note);
  $("#grConn").addEventListener("change", (e) => {
    note();
    repoPicker($("#grRepos"), e.target.value, []);
  });
  repoPicker($("#grRepos"), first, g ? g.repos : []);
}
$("#cliGrantAdd").addEventListener("click", () => needLive() && grantDialog());

$("#cliSpaceAdd").addEventListener("click", () => {
  if (!needLive()) return;
  const first = (CLI.git.connections[0] || {}).id;
  modal.open({
    title: "Copy a repository here",
    body: `<div class="field"><label for="wsConn">From</label><select id="wsConn">${connectionOptions(first)}</select></div><div id="wsRepos"></div>`,
    actions: [
      { label: "Cancel" },
      {
        label: "Copy",
        kind: "btn-primary",
        run: async (btn) => {
          const pick = $("#wsRepos input:checked");
          if (!pick) return false;
          const c = CLI.git.connections.find((x) => x.id === Number($("#wsConn").value));
          btn.disabled = true;
          btn.textContent = "Copying…";
          try {
            await cliApi.post("/workspaces", { action: "clone", ref: `${c.provider}:${pick.value}` });
            toast(`${pick.value} is ready.`);
            loadCli();
          } catch (e) {
            cliError(e);
            btn.disabled = false;
            btn.textContent = "Copy";
            return false;
          }
        },
      },
    ],
  });
  $("#wsConn").addEventListener("change", (e) => repoPicker($("#wsRepos"), e.target.value, [], "one"));
  repoPicker($("#wsRepos"), first, [], "one");
});

/* ---------- AGENTS.md ---------- */
$("#cliMd").addEventListener("input", (e) => (e.target.dataset.dirty = "1"));
$("#cliMdSeg").addEventListener("click", (e) => {
  const b = e.target.closest("[data-v]");
  if (!b) return;
  $$("#cliMdSeg button").forEach((x) => x.classList.toggle("is-active", x === b));
  const see = b.dataset.v === "preview";
  $("#cliMd").hidden = see;
  $("#cliMdPreview").hidden = !see;
  if (see) $("#cliMdPreview").innerHTML = safeMd($("#cliMd").value) || `<p class="hint">Empty.</p>`;
});
$("#cliMdOld").addEventListener("change", async (e) => {
  if (!e.target.value || !needLive()) return;
  try {
    const ed = $("#cliMd");
    ed.value = (await cliApi.get(`/agents-md?version=${e.target.value}`)).text;
    ed.dataset.dirty = "1";
    setStatus("cliMdState", "An earlier version: save it to use it again.");
  } catch (ex) {
    cliError(ex);
  }
});
$("#cliMdSave").addEventListener("click", async () => {
  if (!needLive()) return;
  try {
    CLI.md = await cliApi.post("/agents-md", { extra: $("#cliMd").value });
    delete $("#cliMd").dataset.dirty;
    renderCliMd();
    setStatus("cliMdState", "Saved.", "ok");
  } catch (e) {
    setStatus("cliMdState", e.message, "err");
  }
});

/* ---------- Running a task from here ---------- */
const cliConsole = {
  out: null,
  reset(r = {}) {
    this.out = $("#cliConsoleOut");
    this.out.textContent = "";
    this.last = null;
    this.tools = new Map();
    this.state(r.status || "running", r);
  },
  state(status, r = {}) {
    const [label, kind] = RUN_STATUS[status] || [status, ""];
    const b = $("#cliConsoleState");
    b.textContent = label;
    b.className = `badge ${kind}`;
    b.dataset.status = status;
    $("#cliConsoleStop").hidden = status !== "running" || !LIVE;
    $("#cliConsoleInfo").textContent = [r.model, r.duration_s != null && status !== "running" ? fmtSeconds(r.duration_s * 1000) : ""].filter(Boolean).join(" · ");
  },
  line(cls, text) {
    const near = this.out.scrollHeight - this.out.scrollTop - this.out.clientHeight < 60;
    const el = document.createElement("div");
    el.className = `cl-${cls}`;
    el.textContent = text;
    this.out.appendChild(el);
    this.last = null;
    if (near) this.out.scrollTop = this.out.scrollHeight;
    return el;
  },
  event(ev, d) {
    if (ev === "delta") {
      const near = this.out.scrollHeight - this.out.scrollTop - this.out.clientHeight < 60;
      if (!this.last) {
        const el = this.line("text", "");
        this.last = el;
      }
      this.last.append(d.delta || "");
      if (near) this.out.scrollTop = this.out.scrollHeight;
    } else if (ev === "tool") {
      const key = d.id || d.name;
      let el = this.tools.get(key);
      if (!el) this.tools.set(key, (el = this.line("tool", "")));
      const input = typeof d.input === "string" ? d.input : (d.input && (d.input.command || d.input.file_path || d.input.path || d.input.pattern)) || d.detail || "";
      if (input) el.dataset.input = input;
      el.textContent = `▸ ${toolLabel(d.name, "")}${el.dataset.input ? `: ${el.dataset.input}` : ""}${d.output ? `\n${String(d.output).slice(0, 4000)}` : ""}${d.error ? `\n${d.error}` : ""}`;
      el.classList.toggle("is-err", d.status === "error");
    } else if (ev === "status" || ev === "notice") this.line("note", d.text || "");
    else if (ev === "workspace") this.line("note", cliWorkText(d));
    else if (ev === "model") $("#cliConsoleInfo").textContent = d.model || "";
    else if (ev === "error") {
      this.line("err", d.message || "It failed.");
      this.state(d.kind === "timeout" ? "timeout" : "error", d);
    } else if (ev === "done") {
      if (d.cancelled) this.line("note", "Stopped.");
      this.state(d.cancelled ? "cancelled" : "done", d);
    }
  },
};
/* "2 changed files on agent/fix-login (sam/app), not pushed" */
function cliWorkText(w) {
  if (!w || !w.repo) return "";
  const n = [w.changed ? `${w.changed} file${w.changed > 1 ? "s" : ""} changed and not committed` : "", w.unpushed ? `${w.unpushed} commit${w.unpushed > 1 ? "s" : ""} not pushed` : ""].filter(Boolean);
  return `${w.repo}${w.branch ? `, branch ${w.branch}` : ""}: ${n.join(", ") || "nothing left to push"}`;
}
/* Follow a run's events. The browser reconnects by itself: the run is then
   told again from the start, on a clean console. */
function replayCliRun(id, onEnd = () => {}) {
  if (CLI.run) CLI.run.close();
  const src = new EventSource(`/api/agents/cli/runs/${id}/stream?from=0`);
  CLI.run = src;
  src.runId = id;
  let opened = false;
  src.onopen = () => {
    if (opened) cliConsole.reset();
    opened = true;
  };
  const end = () => {
    src.close();
    if (CLI.run === src) CLI.run = null;
    onEnd();
  };
  ["status", "notice", "delta", "tool", "model", "workspace", "done", "error"].forEach((ev) =>
    src.addEventListener(ev, (e) => {
      // Also how the browser says the connection dropped: no data then.
      if (ev === "error" && e.data === undefined) return src.readyState === EventSource.CLOSED ? end() : undefined;
      let d = {};
      try {
        d = JSON.parse(e.data);
      } catch (_) {}
      if (CLI.run === src) cliConsole.event(ev, d);
      if (ev === "done" || ev === "error") end();
    }));
}
function followCliRun(id, provider) {
  $("#cliConsole").hidden = false;
  cliConsole.reset();
  if (provider) $("#cliConsoleName").textContent = (cliProvider(provider) || {}).name || "";
  replayCliRun(id, async () => {
    try {
      CLI.runs = (await cliApi.get("/runs?limit=15")).runs || [];
      CLI.spaces = (await cliApi.get("/workspaces")).workspaces || [];
      renderCliRuns();
      renderCliSpaces();
      refreshCliProviders(); // an expired sign-in shows on its card
      cliApi.get("/usage").then((u) => { CLI.limits = u; renderCliLimits(); }).catch(() => {});
    } catch (_) {}
  });
}
$("#cliRunAgent").addEventListener("change", renderCliFormAgent);
$("#cliRunForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!needLive()) return;
  const prompt = $("#cliRunPrompt").value.trim();
  if (!prompt) return $("#cliRunPrompt").focus();
  const provider = $("#cliRunAgent").value;
  $("#cliRunGo").disabled = true;
  try {
    const r = await cliApi.post("/runs/start", { provider, prompt, model: $("#cliRunModel").value, workspace: $("#cliRunSpace").value });
    followCliRun(r.id, provider);
    CLI.runs = (await cliApi.get("/runs?limit=15")).runs || [];
    renderCliRuns();
  } catch (ex) {
    cliError(ex);
  } finally {
    $("#cliRunGo").disabled = false;
  }
});
$("#cliConsoleStop").addEventListener("click", () => {
  if (CLI.run) cliApi.post(`/runs/${CLI.run.runId}/cancel`, {}).catch(cliError);
});
$("#cliLimitsRefresh").addEventListener("click", async () => {
  if (!needLive()) return;
  try {
    CLI.limits = await cliApi.get("/usage?refresh=1");
    renderCliLimits();
  } catch (ex) {
    cliError(ex);
  }
});

/* ---------- Events of the whole screen ---------- */
$("#spanel-cli").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-cli]");
  if (!b || b.disabled) return;
  if (!needLive()) return;
  try {
    await cliActions[b.dataset.cli](b);
  } catch (ex) {
    cliError(ex);
    if (b.isConnected) b.disabled = false;
  }
});
$("#spanel-cli").addEventListener("change", async (e) => {
  const el = e.target.closest("[data-set]");
  if (!el || !needLive()) return;
  const provider = el.closest("[data-provider]").dataset.provider;
  let value = el.type === "checkbox" ? el.checked : el.value;
  if (el.dataset.set === "timeout_s") value = Math.max(1, Number(value) || 5) * 60;
  try {
    const cfg = await cliApi.post("/config", { provider, settings: { [el.dataset.set]: value } });
    cliProvider(provider).settings = cfg.providers[provider];
    renderCliForm();
    loadAgentsList();
    toast("Saved.");
  } catch (ex) {
    cliError(ex);
    renderCliProviders();
  }
});
// An open “More options” stays open when its card is drawn again.
$("#spanel-cli").addEventListener("toggle", (e) => {
  const k = e.target.dataset && e.target.dataset.keep;
  if (k) CLI.open[e.target.open ? "add" : "delete"](k);
}, true);

/* ---------- In a chat ---------- */
/* The model and the repository of one chat with an agent. */
async function cliChatDialog() {
  const agent = currentAgent();
  const info = state.agentInfo[agent] || {};
  try {
    CLI.spaces = (await cliApi.get("/workspaces")).workspaces || [];
  } catch (_) {}
  const def = ((info.models || []).find((m) => m.id === info.model) || {}).label || info.model;
  const model = (state.chat.cliModel || {})[agent] || "";
  const space = state.chat.cliWorkspace || "";
  const usual = info.workspace ? info.workspace.replace(/^\w+:/, "") : "an empty folder";
  modal.open({
    title: `${agentDisplay(agent)} in this chat`,
    size: "small",
    body: `<div class="field"><label for="chatModelPick">Model</label><select id="chatModelPick">${cliModelOptions((info.models || []).filter((m) => m.id !== info.model || m.id === model), model, `Default: ${def}`)}</select></div>
      <div class="field"><label for="chatSpacePick">Works in</label><select id="chatSpacePick">${cliSpaceOptions(space, [["", `Default: ${usual}`], ["none", "An empty folder"]])}</select></div>
      <p class="hint">Only this chat uses them. Repositories are added in <button class="link" type="button" data-goto="settings:cli">Settings → Agents</button>.</p>`,
    actions: [
      { label: "Cancel" },
      {
        label: "Use them",
        kind: "btn-primary",
        run: async () => {
          const pick = $("#chatModelPick").value;
          const workspace = $("#chatSpacePick").value;
          try {
            await api.post("session/model", { id: state.chat.id, model: `${agent}/${pick}`, workspace });
            state.chat.cliModel = { ...(state.chat.cliModel || {}), [agent]: pick };
            state.chat.cliWorkspace = workspace;
            toast("This chat uses them from its next message.");
          } catch (e) {
            cliError(e);
            return false;
          }
        },
      },
    ],
  });
}
/* Under an answer: the repository and branch it worked on. */
const cliWorkHtml = (w) => (w && w.repo ? `<div class="recall-note cli-work">${I("branch")} ${esc(cliWorkText(w))}</div>` : "");
/* An agent could not answer: what can be done about it, as buttons. */
function cliErrorActions(cli) {
  if (!cli || !cli.agent) return "";
  const acts = [];
  if (["auth", "not_installed", "sandbox", "git_auth"].includes(cli.kind)) acts.push(["connect", "Open Settings → Agents"]);
  else if (cli.kind !== "not_set_up") acts.push(["again", "Try again"]);
  if (["quota", "model", "error", ""].includes(cli.kind || "")) acts.push(["model", "Another model"]);
  acts.push(["mav", `Ask ${agentDisplay(state.defaultAgent)} instead`]);
  return `<div class="row wrap cli-fallback">${acts.map(([k, label]) => `<button class="btn btn-ghost btn-sm" data-fallback="${k}">${esc(label)}</button>`).join("")}</div>`;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-fallback]");
  if (!b) return;
  const k = b.dataset.fallback;
  if (k === "connect") return go("settings", "cli");
  if (k === "model") return cliChatDialog();
  if (k === "mav") await switchAgent(state.defaultAgent);
  regenerate();
});

/* ---------- The demo ---------- */
const CLI_DEMO = (() => {
  const t = Math.round(Date.now() / 1000);
  const settings = { enabled: true, model: "default", fallback_model: "", reasoning_effort: "medium", sandbox_mode: "workspace_write", timeout_s: 300, workspace: "github:sam/recipes" };
  return {
    info: {
      available: true, owner: true, sandbox: { ok: true },
      providers: [
        { id: "claude", agent: "claude-code", name: "Claude Code", version: "2.1.358", tested_version: "2.1.358", status: "connected", account: "sam@example.com", last_check_at: t - 240, settings,
          models: [{ id: "default", label: "Claude Code's default" }, { id: "opus", label: "Claude Opus" }, { id: "sonnet", label: "Claude Sonnet" }] },
        { id: "codex", agent: "codex", name: "Codex CLI", version: "0.180.0", tested_version: "0.180.0", status: "connected", account: "sam@example.com", last_check_at: t - 240, settings: { ...settings, workspace: "" },
          models: [{ id: "default", label: "Codex's default" }] },
      ],
    },
    git: {
      github: { url: "https://github.com" }, gitlab: { url: "https://gitlab.example.com" },
      connections: [{ id: 1, provider: "github", mode: "pat", label: "sam", account: "sam", status: "connected", expires_at: t + 60 * 86400 }],
    },
    grants: [{ id: 1, agent: "claude-code", provider: "github", connection: 1, repos: ["sam/recipes"], mode: "write", status: "active" }],
    spaces: [{ id: "github--sam--recipes", ref: "github:sam/recipes", provider: "github", repo: "sam/recipes", default_branch: "main", branch: "agent/metric-units", changed: 0, unpushed: 0, updated_at: t - 3600 }],
    runs: [
      { id: "1", provider: "claude", model: "sonnet", source: "chat", status: "done", workspace: "github:sam/recipes", prompt_summary: "Convert the recipes to metric units and open a pull request", started_at: t - 3700, duration_s: 214 },
      { id: "2", provider: "claude", model: "sonnet", source: "routine", status: "done", workspace: "github:sam/recipes", prompt_summary: "Which pull requests wait for me?", started_at: t - 50000, duration_s: 38 },
    ],
    md: { text: "# Common instructions\n\n- Answer in the language of the request.\n- Make the smallest change that does the job.\n- Run the tests after a change, and say what was not checked.\n", updated_at: t - 86400, versions: [] },
    limits: {
      providers: {
        claude: { connected: true, status: "ok", plan: "pro", checked_at: t - 60, error: "",
          windows: [{ key: "five_hour", label: "5 hours", pct: 38, resets_at: t + 9000 },
            { key: "seven_day", label: "Week", pct: 62, resets_at: t + 3 * 86400 }] },
        codex: { connected: true, status: "ok", plan: "plus", checked_at: t - 60, error: "",
          windows: [{ key: "primary_window", label: "5 hours", pct: 12, resets_at: t + 7200 },
            { key: "secondary_window", label: "Week", pct: 4, resets_at: t + 5 * 86400 }] },
      },
      days: Array.from({ length: 7 }, (_, i) => ({ day: `day ${i + 1}`, claude: 200000 + i * 30000, codex: 90000 + i * 10000 })),
      totals: { claude: { today: 380000, week: 1900000 }, codex: { today: 150000, week: 800000 } },
    },
  };
})();
