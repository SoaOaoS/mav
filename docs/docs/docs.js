/* Mav — documentation: search, the travelling marker, tabs, the reading
   thread, copying, the theme, and the little Mav's eye. No dependency.
   Everything here is an enhancement: without it, every page still reads. */
(function () {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const store = {
    get(k) {
      try {
        return localStorage.getItem(k);
      } catch (_) {
        return null;
      }
    },
    set(k, v) {
      try {
        localStorage.setItem(k, v);
      } catch (_) {}
    },
  };

  /* ---------- toast ---------- */
  let toastTimer = 0;
  function toast(text) {
    const t = $(".toast");
    if (!t) return;
    t.hidden = true;
    void t.offsetWidth; // restart the animation
    t.textContent = text;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (t.hidden = true), 2300);
  }
  async function copy(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return ok;
    }
  }

  /* ---------- theme: a circle that opens from the button ---------- */
  function currentTheme() {
    const set = document.documentElement.dataset.theme;
    if (set) return set;
    return matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  $(".theme-btn")?.addEventListener("click", (e) => {
    const next = currentTheme() === "dark" ? "light" : "dark";
    const apply = () => {
      document.documentElement.dataset.theme = next;
      store.set("mav-docs-theme", next);
    };
    if (!document.startViewTransition || reduced.matches) return apply();
    const b = e.currentTarget.getBoundingClientRect();
    const x = b.left + b.width / 2;
    const y = b.top + b.height / 2;
    const r = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    const root = document.documentElement;
    root.style.setProperty("--rx", `${x}px`);
    root.style.setProperty("--ry", `${y}px`);
    root.style.setProperty("--rr", `${r}px`);
    root.classList.add("theme-reveal");
    const vt = document.startViewTransition(apply);
    vt.finished.finally(() => root.classList.remove("theme-reveal"));
  });

  /* ---------- sidebar: the little Mav marks the page you are on ---------- */
  const nav = $(".nav");
  const mark = $(".nav-mark");
  function placeMark() {
    const cur = $('.nav a[aria-current="page"]');
    if (!nav || !mark || !cur) return;
    const y = cur.offsetTop + cur.offsetHeight / 2 - mark.offsetHeight / 2;
    mark.style.setProperty("--mark-y", `${y}px`);
  }
  // First placement without travelling from the top.
  if (mark) {
    mark.style.transition = "none";
    placeMark();
    requestAnimationFrame(() => requestAnimationFrame(() => (mark.style.transition = "")));
    addEventListener("resize", placeMark, { passive: true });
  }
  // Keep the current page in view in a long sidebar.
  const curLink = $('.nav a[aria-current="page"]');
  const side = $(".side");
  if (curLink && side) {
    const top = curLink.offsetTop - side.clientHeight / 2;
    if (top > 0) side.scrollTop = top;
  }
  // Hovering a page: the marker leans toward it, then comes back.
  $$(".nav a").forEach((a) => {
    a.addEventListener("pointerenter", () => {
      if (!mark || reduced.matches || a.getAttribute("aria-current")) return;
      const cur = $('.nav a[aria-current="page"]');
      if (!cur) return;
      const dir = Math.sign(a.offsetTop - cur.offsetTop);
      mark.querySelector(".pebble").style.transform = `translateY(${dir * 3}px) rotate(${dir * 8}deg)`;
    });
    a.addEventListener("pointerleave", () => {
      if (mark) mark.querySelector(".pebble").style.transform = "";
    });
  });

  /* ---------- mobile drawer ---------- */
  const menu = $(".menu-btn");
  const scrim = $(".scrim");
  function drawer(open) {
    side?.classList.toggle("is-open", open);
    if (scrim) scrim.hidden = !open;
    menu?.setAttribute("aria-expanded", String(open));
    if (open) placeMark();
  }
  menu?.addEventListener("click", () => drawer(!side.classList.contains("is-open")));
  scrim?.addEventListener("click", () => drawer(false));

  /* ---------- the reading thread and "on this page" ---------- */
  const tocLinks = $$(".toc a");
  const heads = tocLinks.map((a) => document.getElementById(decodeURIComponent(a.hash.slice(1)))).filter(Boolean);
  const rail = $(".toc-rail");
  const tocList = $(".toc ol");
  const bar = $(".progress i");
  const scrollTimeline = CSS.supports("animation-timeline: scroll()");
  function onScroll() {
    const max = document.documentElement.scrollHeight - innerHeight;
    const read = max > 0 ? Math.min(1, Math.max(0, scrollY / max)) : 0;
    if (!scrollTimeline && bar) bar.style.setProperty("--read", read);
    rail?.style.setProperty("--read", read);
    rail?.querySelector("i")?.style.setProperty("--read", read);
    // The heading above the middle of the screen is where you are.
    let active = heads[0];
    for (const h of heads) if (h.getBoundingClientRect().top < innerHeight * 0.35) active = h;
    if (read > 0.995 && heads.length) active = heads[heads.length - 1];
    tocLinks.forEach((a) => a.classList.toggle("is-active", active && a.hash === `#${active.id}`));
  }
  if (rail && tocList) {
    const fit = () => rail.style.setProperty("--rail-h", `${tocList.offsetHeight}px`);
    fit();
    addEventListener("resize", fit, { passive: true });
  }
  let ticking = false;
  addEventListener(
    "scroll",
    () => {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(() => {
        ticking = false;
        onScroll();
      });
    },
    { passive: true },
  );
  onScroll();

  /* ---------- headings: a click copies the link ---------- */
  $$(".prose .h-anchor").forEach((a) => {
    a.addEventListener("click", async (e) => {
      e.preventDefault();
      history.replaceState(null, "", a.hash);
      a.closest("h2, h3, h4")?.scrollIntoView({ behavior: reduced.matches ? "auto" : "smooth" });
      if (await copy(location.href)) toast("Lien de la section copié");
    });
  });

  /* ---------- code: copy ---------- */
  $$(".code .copy").forEach((b) => {
    b.addEventListener("click", async () => {
      const code = b.closest(".code").querySelector("code").innerText;
      // A terminal block copies the commands, not the prompts or comments.
      const text = b.closest(".lang-bash, .lang-sh")
        ? code
            .split("\n")
            .map((l) => l.replace(/^\$ /, ""))
            .join("\n")
        : code;
      if (!(await copy(text.replace(/\n$/, "")))) return;
      const label = b.querySelector("span");
      b.classList.add("is-done");
      label.textContent = "Copié";
      setTimeout(() => {
        b.classList.remove("is-done");
        label.textContent = "Copier";
      }, 1600);
    });
  });

  /* ---------- the page as Markdown ---------- */
  $$("[data-copy-md]").forEach((b) => {
    b.addEventListener("click", async () => {
      try {
        const r = await fetch(b.dataset.copyMd);
        if (!r.ok) throw new Error();
        if (await copy(await r.text())) {
          b.classList.add("is-done");
          b.querySelector("span").textContent = "Copié";
          toast("La page est copiée en Markdown");
          setTimeout(() => {
            b.classList.remove("is-done");
            b.querySelector("span").textContent = "Copier en Markdown";
          }, 1800);
        }
      } catch (_) {
        toast("Impossible de copier la page");
      }
    });
  });

  /* ---------- tabs, the same choice on every page ---------- */
  function inkTo(list, btn) {
    const ink = list.querySelector(".tab-ink");
    if (!ink || !btn) return;
    ink.style.setProperty("--ink-x", `${btn.offsetLeft}px`);
    ink.style.setProperty("--ink-w", `${btn.offsetWidth}px`);
  }
  function selectTab(tabs, key, save) {
    const btns = $$('[role="tab"]', tabs);
    const btn = btns.find((b) => b.dataset.tab === key) || btns[0];
    btns.forEach((b) => {
      const on = b === btn;
      b.setAttribute("aria-selected", String(on));
      b.tabIndex = on ? 0 : -1;
      const panel = document.getElementById(b.getAttribute("aria-controls"));
      if (panel) panel.hidden = !on;
    });
    inkTo($(".tab-list", tabs), btn);
    if (save) store.set(`mav-docs-tab-${tabs.dataset.group}`, btn.dataset.tab);
  }
  $$(".tabs").forEach((tabs) => {
    const list = $(".tab-list", tabs);
    const ink = $(".tab-ink", list);
    if (ink) ink.style.transition = "none";
    selectTab(tabs, store.get(`mav-docs-tab-${tabs.dataset.group}`), false);
    requestAnimationFrame(() => requestAnimationFrame(() => ink && (ink.style.transition = "")));
    list.addEventListener("click", (e) => {
      const b = e.target.closest('[role="tab"]');
      if (!b) return;
      // Every block of the same group follows, on this page and the next.
      const y = b.getBoundingClientRect().top;
      $$(`.tabs[data-group="${tabs.dataset.group}"]`).forEach((t) => selectTab(t, b.dataset.tab, true));
      scrollBy(0, b.getBoundingClientRect().top - y); // the clicked tab stays put
    });
    list.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      const btns = $$('[role="tab"]', list);
      const i = btns.indexOf(document.activeElement);
      if (i < 0) return;
      const n = btns[(i + (e.key === "ArrowRight" ? 1 : btns.length - 1)) % btns.length];
      n.click();
      n.focus();
    });
  });
  addEventListener(
    "resize",
    () => $$(".tabs").forEach((t) => inkTo($(".tab-list", t), $('[aria-selected="true"]', t))),
    { passive: true },
  );

  /* ---------- steps draw themselves when they come into view ---------- */
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver(
      (entries) =>
        entries.forEach((en) => {
          if (en.isIntersecting) {
            en.target.classList.add("is-in");
            io.unobserve(en.target);
          }
        }),
      { rootMargin: "0px 0px -20% 0px" },
    );
    $$(".steps").forEach((s) => io.observe(s));
  } else $$(".steps").forEach((s) => s.classList.add("is-in"));

  /* ---------- the little Mav: its eye follows the pointer, it blinks ---------- */
  const pebbles = $$(".brand .pebble, .hero-pebble .pebble");
  function look(px, py) {
    pebbles.forEach((svg) => {
      const r = svg.getBoundingClientRect();
      const ex = r.left + r.width * 0.64;
      const ey = r.top + r.height * 0.41;
      const dx = px - ex;
      const dy = py - ey;
      const d = Math.hypot(dx, dy) || 1;
      const k = Math.min(1, d / 220);
      svg.style.setProperty("--ex", `${((dx / d) * 5.5 * k).toFixed(2)}px`);
      svg.style.setProperty("--ey", `${((dy / d) * 4.5 * k).toFixed(2)}px`);
      svg.style.setProperty("--px", `${((dx / d) * 1.7 * k).toFixed(2)}px`);
      svg.style.setProperty("--py", `${((dy / d) * 1.5 * k).toFixed(2)}px`);
    });
  }
  if (!reduced.matches && pebbles.length) {
    let raf = 0;
    let at = null;
    addEventListener(
      "pointermove",
      (e) => {
        at = [e.clientX, e.clientY];
        if (raf) return;
        raf = requestAnimationFrame(() => {
          raf = 0;
          look(...at);
        });
      },
      { passive: true },
    );
    const blink = () => {
      if (!document.hidden)
        pebbles.forEach((p) => {
          p.classList.add("is-blink");
          setTimeout(() => p.classList.remove("is-blink"), 150);
        });
      setTimeout(blink, 2800 + Math.random() * 4200);
    };
    setTimeout(blink, 2200);
  }

  /* ---------- search (⌘K) ---------- */
  const pal = $(".palette");
  const input = pal && $("input", pal);
  const results = pal && $(".pal-results", pal);
  const count = pal && $(".pal-count", pal);
  let index = null;
  let items = [];
  let sel = 0;
  const fold = (s) =>
    (s || "")
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "")
      .toLowerCase();
  async function loadIndex() {
    if (index) return index;
    try {
      const r = await fetch("search.json");
      index = (await r.json()).map((e) => ({ ...e, _t: fold(e.t), _s: fold(e.s), _x: fold(e.x) }));
    } catch (_) {
      index = [];
    }
    return index;
  }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  }
  function snippet(text, words) {
    const f = fold(text);
    let at = -1;
    for (const w of words) {
      at = f.indexOf(w);
      if (at >= 0) break;
    }
    const start = Math.max(0, at - 50);
    let s = (start ? "…" : "") + text.slice(start, start + 170);
    s = esc(s);
    for (const w of words) {
      if (w.length < 2) continue;
      // Mark on the folded text, map back by position (same length: NFD
      // folding only removes accents, which this text keeps as one char).
      const re = new RegExp(w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
      s = s.replace(re, (m) => `<mark>${m}</mark>`);
    }
    return s;
  }
  function score(e, words) {
    let total = 0;
    for (const w of words) {
      let s = 0;
      if (e._s.startsWith(w) || e._t.startsWith(w)) s = 9;
      else if (e._s.includes(w)) s = 7;
      else if (e._t.includes(w)) s = 6;
      else if (e._x.includes(w)) s = 2;
      else return 0;
      total += s;
    }
    return total + (e.s ? 0 : 1);
  }
  const pebbleSvg = $(".brand .pebble")?.outerHTML || "";
  async function runSearch() {
    const q = input.value.trim();
    const words = fold(q).split(/\s+/).filter(Boolean);
    const idx = await loadIndex();
    if (!words.length) {
      // Nothing typed: the chapters, as a way in.
      items = idx.filter((e) => !e.s).slice(0, 30);
    } else {
      items = idx
        .map((e) => ({ e, s: score(e, words) }))
        .filter((x) => x.s > 0)
        .sort((a, b) => b.s - a.s)
        .slice(0, 24)
        .map((x) => x.e);
    }
    sel = 0;
    if (!items.length) {
      results.innerHTML = `<div class="pal-empty">${pebbleSvg}<p>Rien pour « ${esc(q)} ».<br>Essayez un autre mot : routine, budget, sauvegarde…</p></div>`;
      count.textContent = "";
      return;
    }
    let lastGroup = "";
    results.innerHTML = items
      .map((e, i) => {
        const group = words.length ? e.c : e.c;
        const head = group !== lastGroup ? `<div class="pal-group">${esc(group)}</div>` : "";
        lastGroup = group;
        const title = e.s ? `${esc(e.s)} <small>· ${esc(e.t)}</small>` : esc(e.t);
        return `${head}<a class="pal-item" role="option" href="${esc(e.u)}" aria-selected="${i === 0}" data-i="${i}">
          <span class="pal-t">${title}</span><span class="pal-x">${snippet(e.x, words)}</span></a>`;
      })
      .join("");
    count.textContent = words.length ? `${items.length} résultat${items.length > 1 ? "s" : ""}` : "";
  }
  function move(d) {
    const els = $$(".pal-item", results);
    if (!els.length) return;
    sel = (sel + d + els.length) % els.length;
    els.forEach((el, i) => el.setAttribute("aria-selected", String(i === sel)));
    els[sel].scrollIntoView({ block: "nearest" });
  }
  function openSearch() {
    if (!pal || pal.open) return;
    pal.showModal();
    input.value = "";
    runSearch();
    setTimeout(() => input.focus(), 10);
  }
  if (pal) {
    $(".search-btn")?.addEventListener("click", openSearch);
    let t = 0;
    input.addEventListener("input", () => {
      clearTimeout(t);
      t = setTimeout(runSearch, 60);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        move(1);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        move(-1);
      } else if (e.key === "Enter") {
        e.preventDefault();
        const a = $$(".pal-item", results)[sel];
        if (a) location.href = a.href;
      }
    });
    results.addEventListener("pointermove", (e) => {
      const a = e.target.closest(".pal-item");
      if (!a) return;
      const i = Number(a.dataset.i);
      if (i === sel) return;
      sel = i - 0;
      $$(".pal-item", results).forEach((el, k) => el.setAttribute("aria-selected", String(k === sel)));
    });
    pal.addEventListener("click", (e) => {
      if (e.target === pal) pal.close(); // a click on the backdrop
    });
    results.addEventListener("click", () => pal.close());
  }
  addEventListener("keydown", (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "");
    if ((e.key === "k" || e.key === "K") && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      pal?.open ? pal.close() : openSearch();
    } else if (e.key === "/" && !typing) {
      e.preventDefault();
      openSearch();
    } else if (e.key === "Escape" && side?.classList.contains("is-open")) drawer(false);
  });
  // "Ctrl K" where "⌘K" means nothing.
  if (!/Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)) {
    $$(".k-mod").forEach((k) => (k.textContent = "Ctrl"));
  }
})();
