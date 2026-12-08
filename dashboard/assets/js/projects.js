/* Mav web app — Projects: chats grouped by topic (a move, a trip, a job
   search), each with what Mav should keep in mind in all of them. Pick a
   project in the sidebar: the list shows its chats, a new chat starts in it,
   and its context goes with every message (mav_projects.py).
   One of the classic scripts index.html loads in order (before app.js);
   they share one global scope. */

state.projects = [];
state.project = store.get("mav-project") || "";

const DEMO_PROJECTS = [
  {
    id: "demo-prj-lyon",
    name: "Weekend in Lyon",
    context: "Two people, vegetarian, train from Paris on Saturday morning, back Sunday evening. Budget about 150 € each.",
    chats: 1,
  },
];

function projectOf(id) {
  return state.projects.find((p) => p.id === id) || null;
}

async function loadProjects() {
  if (!LIVE) {
    state.projects = DEMO_PROJECTS.map((p) => ({ ...p }));
  } else {
    try {
      state.projects = (await api.get("projects", { retries: 1 })).projects || [];
    } catch (_) {
      return;
    }
  }
  if (state.project && !projectOf(state.project)) setProject("");
  renderProjects();
  renderConvList();
}

function setProject(id) {
  state.project = id || "";
  store.set("mav-project", state.project);
  renderProjects();
  renderConvList();
  if (state.view === "chat" && !state.chat.id) renderThread();
}

function renderProjects() {
  const box = $("#projectList");
  if (!box) return;
  const cur = projectOf(state.project);
  box.innerHTML =
    state.projects
      .map(
        (p) => `<button type="button" class="project-chip ${p.id === state.project ? "is-on" : ""}" data-project="${esc(p.id)}"
          aria-pressed="${p.id === state.project}" title="${esc(p.context || p.name)}">
          <span class="project-dot" aria-hidden="true"></span><span class="project-name">${esc(p.name)}</span>
          ${p.chats ? `<span class="project-n">${p.chats}</span>` : ""}</button>`,
      )
      .join("") || `<p class="projects-empty">Group chats by topic, with what Mav should keep in mind.</p>`;
  const bar = $("#projectBar");
  bar.hidden = !cur;
  if (cur) {
    bar.querySelector(".project-bar-name").textContent = cur.name;
  }
}

/* Create or edit: a name, and what Mav should know in every chat of it. */
function editProject(p = null) {
  const form = document.createElement("form");
  form.className = "form";
  form.innerHTML = `
    <div class="field"><label>Name</label><input name="name" maxlength="60" required value="${esc((p && p.name) || "")}" placeholder="Moving to Lyon"></div>
    <div class="field"><label>What Mav should keep in mind</label>
      <textarea name="context" rows="6" placeholder="We move on 1 March. Budget 1,200 € a month, two cats, close to a tram line.">${esc((p && p.context) || "")}</textarea>
      <small>Sent with every message of this project's chats, so you never have to repeat it.</small></div>`;
  form.addEventListener("submit", (e) => e.preventDefault());
  const actions = [];
  if (p)
    actions.push({
      label: "Delete",
      kind: "btn-danger",
      left: true,
      run: async () => {
        if (!(await confirmDialog("Delete this project?", "Its chats stay, outside any project.", "Delete"))) return false;
        if (LIVE) await api.post("projects/delete", { id: p.id }).catch(() => {});
        else state.projects = state.projects.filter((x) => x.id !== p.id);
        if (state.project === p.id) setProject("");
        await loadProjects();
        await loadConvs();
        toast("Project deleted. Its chats are still here.");
      },
    });
  actions.push(
    { label: "Cancel" },
    {
      label: p ? "Save" : "Create",
      kind: "btn-primary",
      run: async () => {
        const fd = new FormData(form);
        const body = { id: p ? p.id : "", name: String(fd.get("name") || "").trim(), context: String(fd.get("context") || "") };
        if (!body.name) {
          toast("Give the project a name.", { error: true });
          return false;
        }
        if (!LIVE) {
          if (p) Object.assign(p, body);
          else state.projects.unshift({ ...body, id: `demo-prj-${Date.now()}`, chats: 0 });
          renderProjects();
          if (!p) setProject(state.projects[0].id);
          return;
        }
        try {
          const r = await api.post("projects/save", body);
          await loadProjects();
          if (!p) setProject(r.project.id);
          toast(p ? "Project saved." : "Project created: new chats start in it.");
        } catch (e) {
          toast(e.message, { error: true });
          return false;
        }
      },
    },
  );
  modal.open({ title: p ? "Edit the project" : "New project", body: form, actions });
  setTimeout(() => form.querySelector("input").focus(), 30);
}

/* The chat on screen: put it in a project, or take it out. */
async function moveChatToProject() {
  if (!state.chat.id) return;
  const sel = document.createElement("select");
  sel.className = "prompt-input";
  sel.innerHTML =
    `<option value="">No project</option>` +
    state.projects.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  const c = state.convs.find((x) => x.id === state.chat.id);
  sel.value = (c && c.project) || "";
  modal.open({
    title: "Project of this chat",
    size: "small",
    body: sel,
    actions: [
      { label: "New project…", left: true, run: () => setTimeout(() => editProject(), 50) },
      { label: "Cancel" },
      {
        label: "Move",
        kind: "btn-primary",
        run: async () => {
          if (!needLive()) return;
          try {
            await api.post("session/project", { id: state.chat.id, project: sel.value });
            await loadConvs();
            await loadProjects();
            toast(sel.value ? `Moved to ${projectOf(sel.value).name}.` : "Taken out of its project.");
          } catch (e) {
            toast(e.message, { error: true });
            return false;
          }
        },
      },
    ],
  });
}

$("#projectList")?.addEventListener("click", (e) => {
  const b = e.target.closest("[data-project]");
  if (!b) return;
  setProject(b.dataset.project === state.project ? "" : b.dataset.project);
});
$("#projectNew")?.addEventListener("click", () => editProject());
$("#projectEdit")?.addEventListener("click", () => editProject(projectOf(state.project)));
$("#projectLeave")?.addEventListener("click", () => setProject(""));
$("#projectChatBtn")?.addEventListener("click", () => {
  closeChatMenu();
  moveChatToProject();
});
