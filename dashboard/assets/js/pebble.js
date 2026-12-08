/* Mav web app — the little Mav: the ember pebble of the logo, sitting on the
   message box of a new chat. It watches what you write (its eye follows the
   caret, it reacts to a question, a pause, what Mav guesses you want), and
   when you send, it flies up and becomes the answer: it turns into the
   avatar of the reply, which then grows out of it.
   One of the classic scripts index.html loads in order (before app.js);
   they share one global scope. */

/* The mark: a superellipse pebble with a seed of light, here an eye. Same
   numbers as the logo (dashboard/tools/make_icons.py: PEBBLE, SEED). */
const PEBBLE_PATH = (() => {
  const [cx, cy, rx, ry, n] = [32, 34, 23, 19.5, 2.3];
  const pts = [];
  for (let i = 0; i < 72; i++) {
    const a = (i / 72) * Math.PI * 2;
    const c = Math.cos(a);
    const s = Math.sin(a);
    const x = cx + rx * Math.sign(c) * Math.abs(c) ** (2 / n);
    const y = cy + ry * Math.sign(s) * Math.abs(s) ** (2 / n);
    pts.push(`${x.toFixed(2)} ${y.toFixed(2)}`);
  }
  return `M${pts.join("L")}Z`;
})();
function pebbleSvg(cls = "") {
  return `<svg class="pebble-svg ${cls}" viewBox="0 0 64 64" aria-hidden="true" focusable="false">
    <path class="pebble-body" d="${PEBBLE_PATH}"/>
    <g class="pebble-eye"><circle class="pebble-seed" cx="41" cy="26.5" r="5.6"/><circle class="pebble-pupil" cx="41" cy="26.5" r="2.4"/></g>
  </svg>`;
}

const REDUCED_MOTION = matchMedia("(prefers-reduced-motion: reduce)");

const pebble = {
  el: null,
  ghost: null, // the pebble on its way to the answer
  typingTimer: 0,
  blinkTimer: 0,
  lastTap: 0,
  pointer: null,
};

function pebbleShown() {
  const el = pebble.el;
  return !!(el && el.offsetParent !== null && state.view === "chat" && !state.chat.id);
}

/* Where the eye looks: a direction (-1…1 on each axis). The seed moves
   inside the pebble and the pupil a little more inside the seed. */
function pebbleLook(nx, ny, target = pebble.el) {
  if (!target) return;
  const x = Math.max(-1, Math.min(1, nx));
  const y = Math.max(-1, Math.min(1, ny));
  target.style.setProperty("--ex", `${(x * 5.5).toFixed(2)}px`);
  target.style.setProperty("--ey", `${(y * 4.5).toFixed(2)}px`);
  target.style.setProperty("--px", `${(x * 1.7).toFixed(2)}px`);
  target.style.setProperty("--py", `${(y * 1.5).toFixed(2)}px`);
}
function pebbleLookAt(px, py) {
  const el = pebble.el;
  if (!el || !pebbleShown()) return;
  const r = el.getBoundingClientRect();
  // The eye sits in the upper right of the pebble.
  const ex = r.left + r.width * 0.64;
  const ey = r.top + r.height * 0.41;
  const dx = px - ex;
  const dy = py - ey;
  const d = Math.hypot(dx, dy) || 1;
  const reach = Math.min(1, d / 160);
  pebbleLook((dx / d) * reach, (dy / d) * reach);
}

/* The caret's place on screen, measured with a hidden copy of the box (the
   classic mirror: same font, width and wrapping, text up to the caret). */
function caretPoint(ta) {
  const r = ta.getBoundingClientRect();
  const pos = ta.selectionEnd ?? ta.value.length;
  if (pos > 4000) return { x: r.right - 24, y: r.bottom - 16 };
  let m = pebble.mirror;
  if (!m) {
    m = pebble.mirror = document.createElement("div");
    m.setAttribute("aria-hidden", "true");
    document.body.appendChild(m);
  }
  const cs = getComputedStyle(ta);
  m.style.cssText =
    "position:absolute;top:0;left:-9999px;visibility:hidden;white-space:pre-wrap;overflow-wrap:break-word;overflow:hidden;";
  for (const p of ["boxSizing", "width", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft",
    "borderTopWidth", "borderRightWidth", "borderBottomWidth", "borderLeftWidth", "fontFamily",
    "fontSize", "fontWeight", "letterSpacing", "lineHeight", "wordSpacing", "tabSize"])
    m.style[p] = cs[p];
  m.textContent = ta.value.slice(0, pos);
  const mark = document.createElement("span");
  mark.textContent = "​";
  m.appendChild(mark);
  return {
    x: r.left + mark.offsetLeft - ta.scrollLeft,
    y: r.top + mark.offsetTop - ta.scrollTop + mark.offsetHeight / 2,
  };
}

function pebbleMood(mood, ms = 0) {
  const el = pebble.el;
  if (!el) return;
  el.dataset.mood = mood;
  clearTimeout(pebble.moodTimer);
  if (ms) pebble.moodTimer = setTimeout(() => (el.dataset.mood = ""), ms);
}

function pebbleBlink(target = pebble.el) {
  if (!target || REDUCED_MOTION.matches) return;
  target.classList.add("is-blink");
  setTimeout(() => target.classList.remove("is-blink"), 150);
}
function scheduleBlink() {
  clearTimeout(pebble.blinkTimer);
  pebble.blinkTimer = setTimeout(() => {
    if (pebbleShown() && !document.hidden) {
      pebbleBlink();
      // Now and then, twice in a row, as people do.
      if (Math.random() < 0.25) setTimeout(() => pebbleBlink(), 260);
    }
    scheduleBlink();
  }, 2600 + Math.random() * 3800);
}

/* A small squash on each keystroke (at most every 80 ms). */
function pebbleTap() {
  const now = Date.now();
  if (now - pebble.lastTap < 80 || REDUCED_MOTION.matches) return;
  pebble.lastTap = now;
  const body = pebble.el && pebble.el.querySelector(".pebble-svg");
  if (body && body.animate)
    body.animate(
      [{ transform: "scale(1, 1)" }, { transform: "scale(1.04, 0.95)" }, { transform: "scale(1, 1)" }],
      { duration: 150, easing: "ease-out" },
    );
}

/* What Mav guesses you want (desk.js) shows on its face. */
function pebbleReact(form) {
  if (!pebble.el || !pebbleShown()) return;
  if (pebble.el.dataset.form === form) return;
  pebble.el.dataset.form = form;
  if (form !== "ask") pebbleMood("hop", 500);
}

function onPebbleInput() {
  if (!pebbleShown()) return;
  const ta = $("#chatInput");
  const v = ta.value;
  pebble.el.classList.toggle("is-reading", !!v.trim());
  pebbleTap();
  const p = caretPoint(ta);
  pebbleLookAt(p.x, p.y);
  if (/\?\s*$/.test(v)) pebbleMood("curious", 1100);
  clearTimeout(pebble.typingTimer);
  // You stopped typing: it looks back up at you and blinks.
  pebble.typingTimer = setTimeout(() => {
    pebble.el.classList.remove("is-reading");
    if (v.trim()) {
      pebbleLook(-0.15, -0.35);
      pebbleBlink();
    } else pebbleLook(0, 0);
  }, 1300);
}

function initPebble() {
  const form = $("#chatForm");
  if (!form || pebble.el) return;
  const el = document.createElement("div");
  el.className = "pebble";
  el.id = "pebble";
  el.setAttribute("aria-hidden", "true");
  el.innerHTML = pebbleSvg();
  form.prepend(el);
  pebble.el = el;
  const ta = $("#chatInput");
  ta.addEventListener("input", onPebbleInput);
  ta.addEventListener("click", onPebbleInput);
  ta.addEventListener("keyup", (e) => {
    if (e.key.startsWith("Arrow") || e.key === "Home" || e.key === "End") onPebbleInput();
  });
  ta.addEventListener("focus", () => {
    if (!pebbleShown()) return;
    const p = caretPoint(ta);
    pebbleLookAt(p.x, p.y);
  });
  ta.addEventListener("blur", () => pebbleLook(0, 0));
  // When you are not typing, it follows the pointer, gently.
  document.addEventListener(
    "pointermove",
    (e) => {
      if (pebble.el.classList.contains("is-reading") || document.activeElement === ta) return;
      pebble.pointer = [e.clientX, e.clientY];
      if (pebble.rafLook) return;
      pebble.rafLook = requestAnimationFrame(() => {
        pebble.rafLook = 0;
        if (pebble.pointer) pebbleLookAt(...pebble.pointer);
      });
    },
    { passive: true },
  );
  el.addEventListener("click", () => {
    pebbleBlink();
    pebbleMood("hop", 500);
    ta.focus();
  });
  scheduleBlink();
}

/* ---------- The little Mav says how things are ----------
   Asleep while Mav cannot be reached (the banner says why), a wince when
   something went wrong, a knock on the glass when something waits for you
   on Today. */
function pebbleState(s) {
  if (!pebble.el) return;
  if (s) pebble.el.dataset.state = s;
  else delete pebble.el.dataset.state;
}
function pebbleOops() {
  if (!pebble.el || REDUCED_MOTION.matches) return;
  pebbleMood("oops", 900);
}
function pebbleKnock(n) {
  if (!pebble.el) return;
  pebble.el.classList.toggle("is-knock", n > 0);
  pebble.el.title = n > 0 ? `${n} thing${n > 1 ? "s" : ""} to look at on Today` : "";
}

/* ---------- From the box to the answer (new chats only) ----------
   On send, a copy of the pebble takes its place on screen (the box itself
   empties and the chat is no longer new) and waits, thinking, until the
   reply exists; then it flies to the reply's avatar and becomes it. */
function pebbleLaunch() {
  pebbleAbort();
  if (!pebbleShown() || REDUCED_MOTION.matches) return null;
  const r = pebble.el.getBoundingClientRect();
  const g = document.createElement("div");
  g.className = "pebble pebble-ghost is-thinking";
  g.setAttribute("aria-hidden", "true");
  g.innerHTML = pebbleSvg();
  Object.assign(g.style, {
    left: `${r.left}px`,
    top: `${r.top}px`,
    width: `${r.width}px`,
    height: `${r.height}px`,
  });
  document.body.appendChild(g);
  pebbleLook(-0.2, -0.8, g); // looking up, where the answer will be
  pebble.ghost = g;
  // Never left hanging: no reply within 20 s, it goes.
  pebble.ghostTimer = setTimeout(pebbleAbort, 20000);
  return g;
}

function pebbleAbort() {
  const g = pebble.ghost;
  pebble.ghost = null;
  clearTimeout(pebble.ghostTimer);
  if (!g) return;
  g.classList.add("is-leaving");
  setTimeout(() => g.remove(), 220);
}

/* The reply exists (its element `el`): fly there and become its avatar. */
function pebbleLand(el) {
  const g = pebble.ghost;
  if (!g || !el) return;
  pebble.ghost = null;
  clearTimeout(pebble.ghostTimer);
  const av = el.querySelector(".agent-av");
  const target = av && av.offsetParent !== null ? av : el.querySelector(".bubble");
  if (!target || !g.animate) return g.remove();
  const from = g.getBoundingClientRect();
  const to = target.getBoundingClientRect();
  const s = av && target === av ? to.width / from.width : 0.5;
  const dx = to.left - from.left;
  const dy = to.top - from.top;
  el.classList.add("is-arriving");
  pebble.landing = el; // replaced if the answer settles during the flight
  g.classList.remove("is-thinking");
  const flight = g.animate(
    [
      { transform: "translate(0, 0) scale(1)" },
      { transform: `translate(${dx * 0.45}px, ${dy * 0.55 - 36}px) scale(${(1 + s) / 1.7}) rotate(-8deg)`, offset: 0.55 },
      { transform: `translate(${dx}px, ${dy}px) scale(${s})` },
    ],
    { duration: 640, easing: "cubic-bezier(.3, 0, .2, 1)", fill: "forwards" },
  );
  flight.finished
    .catch(() => {})
    .then(() => {
      g.remove();
      const now = pebble.landing || el;
      pebble.landing = null;
      [el, now].forEach((x) => x.classList.remove("is-arriving"));
      now.classList.add("is-born");
    });
}

initPebble();
