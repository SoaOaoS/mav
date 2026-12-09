/* Mav — the documentation's behaviour: the contents (folding groups, the
   little Mav on the page you read, the drawer on a phone), where you are
   on the page, tabs that keep your choice, copying, and search (⌘K).
   No dependency; the theme, copying and the living Mav are in
   ../assets/mav.js. Without this file every page still reads. */
(function () {
  "use strict";
  const M = window.Mav;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const reduced = () => M.reduced.matches;

  /* ---------- the contents: groups that fold, remembered ---------- */
  const side = $(".side");
  const nav = $(".nav");
  const mark = $(".nav-mark");
  let closed = [];
  try {
    closed = JSON.parse(M.store.get("mav-docs-folded") || "[]");
  } catch (_) {
    closed = [];
  }
  function fold(group, open, save) {
    const btn = $(".nav-ch button", group);
    const list = $("ul", group);
    btn.setAttribute("aria-expanded", String(open));
    list.hidden = !open;
    if (save) {
      const id = group.dataset.group;
      closed = closed.filter((x) => x !== id);
      if (!open) closed.push(id);
      M.store.set("mav-docs-folded", JSON.stringify(closed));
    }
    placeMark();
  }
  $$(".nav-group").forEach((g) => {
    // The group of the page you read is always open.
    if (closed.includes(g.dataset.group) && !g.classList.contains("is-here")) fold(g, false, false);
    $(".nav-ch button", g).addEventListener("click", (e) =>
      fold(g, e.currentTarget.getAttribute("aria-expanded") !== "true", true),
    );
  });
  function placeMark() {
    const cur = $('.nav a[aria-current="page"]');
    if (!nav || !mark || !cur || cur.offsetParent === null) return;
    const y = cur.offsetTop + cur.offsetHeight / 2 - mark.offsetHeight / 2;
    mark.style.setProperty("--mark-y", `${y}px`);
  }
  if (mark) {
    mark.style.transition = "none";
    placeMark();
    requestAnimationFrame(() => requestAnimationFrame(() => (mark.style.transition = "")));
    addEventListener("resize", placeMark, { passive: true });
  }
  const curLink = $('.nav a[aria-current="page"]');
  if (curLink && side) {
    const top = curLink.offsetTop - side.clientHeight / 2;
    if (top > 0) side.scrollTop = top;
  }
  // Pointing at another page: the mark leans toward it, a little.
  $$(".nav-group a").forEach((a) => {
    a.addEventListener("pointerenter", () => {
      if (!mark || reduced() || a.getAttribute("aria-current")) return;
      const cur = $('.nav a[aria-current="page"]');
      if (!cur) return;
      const dir = Math.sign(a.getBoundingClientRect().top - cur.getBoundingClientRect().top);
      $(".brand-mark", mark).style.transform = `translateY(${dir * 3}px) rotate(${dir * 10}deg)`;
    });
    a.addEventListener("pointerleave", () => {
      if (mark) $(".brand-mark", mark).style.transform = "";
    });
  });

  /* ---------- the drawer, on a phone ---------- */
  const menu = $(".menu-btn");
  const scrim = $(".scrim");
  const wide = matchMedia("(min-width: 901px)");
  function drawer(open) {
    if (!side) return;
    side.classList.toggle("is-open", open);
    if (scrim) scrim.hidden = !open;
    menu?.setAttribute("aria-expanded", String(open));
    $$(".main, .toc, .top").forEach((el) => (el.inert = open));
    document.body.style.overflow = open ? "hidden" : "";
    if (open) {
      placeMark();
      ($('.nav a[aria-current="page"]') || $(".side-close"))?.focus();
    } else menu?.focus();
  }
  menu?.addEventListener("click", () => drawer(true));
  $(".side-close")?.addEventListener("click", () => drawer(false));
  scrim?.addEventListener("click", () => drawer(false));
  side?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") return drawer(false);
    if (e.key !== "Tab" || !side.classList.contains("is-open")) return;
    const f = $$("a, button", side).filter((x) => x.offsetParent !== null);
    if (!f.length) return;
    if (e.shiftKey && document.activeElement === f[0]) {
      e.preventDefault();
      f[f.length - 1].focus();
    } else if (!e.shiftKey && document.activeElement === f[f.length - 1]) {
      e.preventDefault();
      f[0].focus();
    }
  });
  side?.addEventListener("click", (e) => {
    if (e.target.closest("a") && !wide.matches) drawer(false);
  });
  wide.addEventListener("change", () => side?.classList.contains("is-open") && drawer(false));

  /* ---------- where you are on the page ---------- */
  const tocLinks = $$(".toc a");
  const mLinks = $$(".toc-m a");
  const heads = tocLinks.map((a) => document.getElementById(decodeURIComponent(a.hash.slice(1)))).filter(Boolean);
  const rail = $(".toc-rail");
  const tocList = $(".toc ol");
  const bar = $(".progress i");
  const timeline = CSS.supports("animation-timeline: scroll()");
  let lastActive = null;
  function onScroll() {
    const max = document.documentElement.scrollHeight - innerHeight;
    const read = max > 0 ? Math.min(1, Math.max(0, scrollY / max)) : 0;
    if (!timeline && bar) bar.style.setProperty("--read", read);
    rail?.querySelector("i")?.style.setProperty("--read", read);
    // The last heading above a line a third of the way down is where you are.
    let active = heads[0];
    const line = Math.min(innerHeight * 0.34, 260);
    for (const h of heads) if (h.getBoundingClientRect().top < line) active = h;
    if (read > 0.995 && heads.length) active = heads[heads.length - 1];
    if (active === lastActive) return;
    lastActive = active;
    tocLinks.forEach((a) => a.classList.toggle("is-active", !!active && a.hash === `#${active.id}`));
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
  if ("ResizeObserver" in window) new ResizeObserver(() => ((lastActive = null), onScroll())).observe(document.body);
  onScroll();
  mLinks.forEach((a) => a.addEventListener("click", () => ($(".toc-m").open = false)));

  /* ---------- a heading's link: copied on click ---------- */
  $$(".prose .h-anchor").forEach((a) => {
    a.addEventListener("click", async (e) => {
      e.preventDefault();
      history.replaceState(null, "", a.hash);
      a.closest("h2, h3, h4")?.scrollIntoView({ behavior: reduced() ? "auto" : "smooth" });
      if (await M.copy(location.href)) M.toast("Lien de la section copié");
    });
  });

  /* ---------- copying code and pages ---------- */
  function done(b, label, text, back) {
    b.classList.add("is-done");
    if (label) label.textContent = text;
    clearTimeout(b._t);
    b._t = setTimeout(() => {
      b.classList.remove("is-done");
      if (label) label.textContent = back;
    }, 1600);
  }
  $$(".code .copy").forEach((b) => {
    b.addEventListener("click", async () => {
      // innerText leaves out the "$ " of a terminal (it is drawn, not text).
      const text = $("code", b.closest(".code")).innerText.replace(/\n$/, "");
      if (await M.copy(text)) done(b, $("span", b), "Copié", "Copier");
      else M.toast("La copie n'a pas marché : sélectionnez le code à la main.");
    });
  });
  $$("[data-copy-md]").forEach((b) => {
    b.addEventListener("click", async () => {
      try {
        const r = await fetch(b.dataset.copyMd);
        if (!r.ok) throw new Error();
        if (!(await M.copy(await r.text()))) throw new Error();
        done(b, $("span", b), "Copié", "Copier en Markdown");
        M.toast("La page est copiée en Markdown");
      } catch (_) {
        M.toast("Impossible de copier la page");
      }
    });
  });

  /* ---------- tabs: the same choice on every page ---------- */
  function inkTo(list, btn) {
    const ink = $(".tab-ink", list);
    if (!ink || !btn) return;
    ink.style.setProperty("--ink-x", `${btn.offsetLeft - list.scrollLeft}px`);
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
    if (save) M.store.set(`mav-docs-tab-${tabs.dataset.group}`, btn.dataset.tab);
  }
  $$(".tabs").forEach((tabs) => {
    const list = $(".tab-list", tabs);
    const ink = $(".tab-ink", list);
    if (ink) ink.style.transition = "none";
    selectTab(tabs, M.store.get(`mav-docs-tab-${tabs.dataset.group}`), false);
    requestAnimationFrame(() => requestAnimationFrame(() => ink && (ink.style.transition = "")));
    const choose = (b) => {
      // Every block of the same group follows, on this page and the next;
      // the one you clicked stays where it is on the screen.
      const y = b.getBoundingClientRect().top;
      $$(`.tabs[data-group="${tabs.dataset.group}"]`).forEach((t) => selectTab(t, b.dataset.tab, true));
      scrollBy(0, b.getBoundingClientRect().top - y);
    };
    list.addEventListener("click", (e) => {
      const b = e.target.closest('[role="tab"]');
      if (b) choose(b);
    });
    list.addEventListener("keydown", (e) => {
      const btns = $$('[role="tab"]', list);
      const i = btns.indexOf(document.activeElement);
      if (i < 0) return;
      let n = -1;
      if (e.key === "ArrowRight") n = (i + 1) % btns.length;
      else if (e.key === "ArrowLeft") n = (i - 1 + btns.length) % btns.length;
      else if (e.key === "Home") n = 0;
      else if (e.key === "End") n = btns.length - 1;
      if (n < 0) return;
      e.preventDefault();
      choose(btns[n]);
      btns[n].focus();
    });
    list.addEventListener("scroll", () => inkTo(list, $('[aria-selected="true"]', list)), { passive: true });
  });
  addEventListener(
    "resize",
    () => $$(".tabs").forEach((t) => inkTo($(".tab-list", t), $('[aria-selected="true"]', t))),
    { passive: true },
  );

  /* ---------- search (⌘K, Ctrl K, /) ---------- */
  const pal = $(".palette");
  const input = pal && $("input", pal);
  const results = pal && $(".pal-results", pal);
  const count = pal && $(".pal-count", pal);
  let index = null;
  let items = [];
  let sel = 0;
  let opener = null;
  const STARTS = ["demarrage-rapide.html", "installer.html", "depannage.html", "configuration.html", "api.html", "routines.html"];
  const foldText = (s) =>
    (s || "")
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "")
      .toLowerCase();
  const tokens = (s) => s.split(/[^a-z0-9]+/).filter((w) => w.length > 1);
  async function loadIndex() {
    if (index) return index;
    try {
      const r = await fetch("search.json");
      index = (await r.json()).map((e) => {
        const t = foldText(e.t);
        const s = foldText(e.s);
        return { ...e, _t: t, _s: s, _x: foldText(e.x), _w: tokens(`${t} ${s}`), _xw: tokens(foldText(e.x)) };
      });
    } catch (_) {
      index = [];
    }
    return index;
  }
  // Typos: one letter wrong for a short word, two for a long one.
  function near(a, b, max) {
    if (Math.abs(a.length - b.length) > max) return false;
    let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      const cur = [i];
      let best = i;
      for (let j = 1; j <= b.length; j++) {
        cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
        best = Math.min(best, cur[j]);
      }
      if (best > max) return false;
      prev = cur;
    }
    return prev[b.length] <= max;
  }
  function fuzzy(w, words) {
    const max = w.length >= 8 ? 2 : 1;
    return words.some((x) => near(w, x, max) || (x.length > w.length && near(w, x.slice(0, w.length), max)));
  }
  const atWord = (hay, w) => hay.startsWith(w) || hay.includes(` ${w}`) || hay.includes(`'${w}`) || hay.includes(`-${w}`);
  function score(e, words) {
    let total = 0;
    for (const w of words) {
      let s = 0;
      if (!e.s && atWord(e._t, w)) s = 11; // the page itself, before its sections
      else if (e._s && atWord(e._s, w)) s = 10;
      else if (atWord(e._t, w)) s = 9;
      else if (e._s.includes(w)) s = 7;
      else if (e._t.includes(w)) s = 6;
      else if (atWord(e._x, w)) s = 3;
      else if (e._x.includes(w)) s = 2;
      else if (w.length >= 4 && fuzzy(w, e._w)) s = 4;
      else if (w.length >= 5 && fuzzy(w, e._xw)) s = 1;
      else return 0;
      total += s;
    }
    // A page whose title is what you typed comes first.
    if (!e.s && e._t === words.join(" ")) total += 20;
    return total + (e.s ? 0 : 0.5);
  }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  }
  // Mark what matched, on the text as written (accents and all).
  function marked(text, words) {
    const f = foldText(text);
    const spans = [];
    for (const w of words) {
      if (w.length < 2) continue;
      let at = f.indexOf(w);
      while (at >= 0) {
        spans.push([at, at + w.length]);
        at = f.indexOf(w, at + w.length);
      }
    }
    if (!spans.length) return esc(text);
    spans.sort((a, b) => a[0] - b[0]);
    let out = "";
    let pos = 0;
    for (const [a, b] of spans) {
      if (a < pos) continue;
      out += esc(text.slice(pos, a)) + "<mark>" + esc(text.slice(a, b)) + "</mark>";
      pos = b;
    }
    return out + esc(text.slice(pos));
  }
  function snippet(text, words) {
    const f = foldText(text);
    let at = -1;
    for (const w of words) {
      at = f.indexOf(w);
      if (at >= 0) break;
    }
    const start = Math.max(0, at - 60);
    const piece = text.slice(start, start + 180);
    return (start ? "…" : "") + marked(piece, words) + (start + 180 < text.length ? "…" : "");
  }
  function option(e, i, words) {
    const title = e.s
      ? `${marked(e.s, words)} <small>· ${esc(e.t)}</small>`
      : marked(e.t, words);
    return `<a class="pal-item" role="option" id="pal-o-${i}" href="${esc(e.u)}" aria-selected="${i === 0}" data-i="${i}">
      <span class="pal-t">${title}</span><span class="pal-x">${snippet(e.x, words)}</span></a>`;
  }
  async function runSearch() {
    const q = input.value.trim();
    const words = foldText(q).split(/\s+/).filter(Boolean);
    const idx = await loadIndex();
    if (!words.length) {
      // Nothing typed yet: where people usually start.
      items = STARTS.map((u) => idx.find((e) => e.u === u && !e.s)).filter(Boolean);
      results.innerHTML = `<div class="pal-group" role="presentation">Pour commencer</div>` + items.map((e, i) => option(e, i, [])).join("");
      count.textContent = "";
    } else {
      items = idx
        .map((e) => ({ e, s: score(e, words) }))
        .filter((x) => x.s > 0)
        .sort((a, b) => b.s - a.s)
        .slice(0, 20)
        .map((x) => x.e);
      if (!items.length) {
        results.innerHTML = `<div class="pal-empty"><span class="mav" data-mav data-state="thinking" aria-hidden="true"></span>
          <p>Rien pour « ${esc(q)} ».<br />Essayez un autre mot :
          <button type="button" class="btn btn-quiet btn-sm" data-try="routine">routine</button>
          <button type="button" class="btn btn-quiet btn-sm" data-try="sauvegarde">sauvegarde</button>
          <button type="button" class="btn btn-quiet btn-sm" data-try="docker">docker</button></p></div>`;
        M.mountAll(results);
        count.textContent = "Aucun résultat";
        input.removeAttribute("aria-activedescendant");
        return;
      }
      let last = "";
      results.innerHTML = items
        .map((e, i) => {
          const head = e.c !== last ? `<div class="pal-group" role="presentation">${esc(e.c)}</div>` : "";
          last = e.c;
          return head + option(e, i, words);
        })
        .join("");
      count.textContent = `${items.length} résultat${items.length > 1 ? "s" : ""}`;
    }
    sel = 0;
    input.setAttribute("aria-activedescendant", "pal-o-0");
  }
  function move(d) {
    const els = $$(".pal-item", results);
    if (!els.length) return;
    sel = (sel + d + els.length) % els.length;
    els.forEach((el, i) => el.setAttribute("aria-selected", String(i === sel)));
    input.setAttribute("aria-activedescendant", els[sel].id);
    els[sel].scrollIntoView({ block: "nearest" });
  }
  function go(a) {
    if (!a) return;
    const url = new URL(a.href, location.href);
    pal.close();
    if (url.pathname === location.pathname && url.hash) {
      history.pushState(null, "", url.hash);
      document.getElementById(decodeURIComponent(url.hash.slice(1)))?.scrollIntoView({ behavior: reduced() ? "auto" : "smooth" });
    } else location.href = a.href;
  }
  function openSearch(from) {
    if (!pal || pal.open) return;
    opener = from || document.activeElement;
    pal.showModal();
    input.value = "";
    runSearch();
    input.focus();
  }
  if (pal) {
    $$(".search-btn").forEach((b) => b.addEventListener("click", () => openSearch(b)));
    let t = 0;
    input.addEventListener("input", () => {
      clearTimeout(t);
      t = setTimeout(runSearch, 50);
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
        go($$(".pal-item", results)[sel]);
      }
    });
    results.addEventListener("pointermove", (e) => {
      const a = e.target.closest(".pal-item");
      if (!a || Number(a.dataset.i) === sel) return;
      sel = Number(a.dataset.i);
      $$(".pal-item", results).forEach((el, k) => el.setAttribute("aria-selected", String(k === sel)));
      input.setAttribute("aria-activedescendant", a.id);
    });
    results.addEventListener("click", (e) => {
      const tryWord = e.target.closest("[data-try]");
      if (tryWord) {
        input.value = tryWord.dataset.try;
        input.focus();
        return runSearch();
      }
      const a = e.target.closest(".pal-item");
      if (a) {
        e.preventDefault();
        go(a);
      }
    });
    $(".pal-esc", pal).addEventListener("click", () => pal.close());
    pal.addEventListener("click", (e) => {
      if (e.target === pal) pal.close(); // the backdrop
    });
    pal.addEventListener("close", () => {
      if (opener && document.contains(opener)) opener.focus();
    });
  }
  addEventListener("keydown", (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "") || document.activeElement?.isContentEditable;
    if ((e.key === "k" || e.key === "K") && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      pal?.open ? pal.close() : openSearch();
    } else if (e.key === "/" && !typing && !pal?.open) {
      e.preventDefault();
      openSearch();
    }
  });
  // "Ctrl K" where "⌘K" means nothing.
  if (!/Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)) {
    $$(".k-mod").forEach((k) => (k.textContent = "Ctrl"));
  }
})();
