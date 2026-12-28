/* Mav — the website's scenes. Each one is an enhancement: without this
   file the page reads in full (the hero shows its last frame, the first
   tab of each set is open). Shared pieces (the living Mav, the theme,
   copying) are in assets/mav.js.

     1. the nav: solid once you scroll, the phone menu
     2. tabs: one helper for every set (keyboard, roving focus)
     3. the hero: a sentence becomes a watch, time passes, the news comes
     4. the five forms: a scenario per form, played in the stage
     5. a day: the hours, the light, Mav travelling along the line
     6. the screens: real captures, with notes
     7. attention: what reaches you now, tonight, or never
     8. at home: the map of what leaves the machine
     9. install, the theme of the captures, the ending

   Every timer and observer belongs to a scene; a scene off screen stops. */
(function () {
  "use strict";
  var M = window.Mav;
  var $ = function (s, el) {
    return (el || document).querySelector(s);
  };
  var $$ = function (s, el) {
    return Array.prototype.slice.call((el || document).querySelectorAll(s));
  };
  var reduced = function () {
    return M.reduced.matches;
  };
  // A cancellable wait: a scene that starts again drops the old one.
  function waiter() {
    var token = 0;
    return {
      next: function () {
        token += 1;
        return token;
      },
      wait: function (ms, run) {
        return new Promise(function (ok, ko) {
          setTimeout(function () {
            if (run === token) ok();
            else ko("stale");
          }, reduced() ? Math.min(ms, 40) : ms);
        });
      },
      live: function (run) {
        return run === token;
      },
    };
  }
  function quiet(p) {
    return p.catch(function () {});
  }

  /* ------------------------------------------------------- 1. the nav */
  var nav = $(".site-nav");
  function solid() {
    if (nav) nav.classList.toggle("is-solid", window.scrollY > 12);
  }
  solid();
  window.addEventListener("scroll", solid, { passive: true });

  var menu = $("#menu");
  var menuBtn = $(".menu-btn");
  if (menu && menuBtn && menu.showModal) {
    menuBtn.addEventListener("click", function () {
      menu.showModal();
      menuBtn.setAttribute("aria-expanded", "true");
    });
    $(".menu-close", menu).addEventListener("click", function () {
      menu.close();
    });
    menu.addEventListener("click", function (e) {
      if (e.target === menu || e.target.closest("a")) menu.close();
    });
    menu.addEventListener("close", function () {
      menuBtn.setAttribute("aria-expanded", "false");
      menuBtn.focus();
    });
    window.matchMedia("(min-width: 961px)").addEventListener("change", function (e) {
      if (e.matches && menu.open) menu.close();
    });
  }

  // Where you are: the nav link of the section in view.
  if ("IntersectionObserver" in window) {
    var links = $$(".nav-links a[href^='#']");
    var byId = {};
    links.forEach(function (a) {
      byId[a.getAttribute("href").slice(1)] = a;
    });
    var here = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (en) {
          var a = byId[en.target.id];
          if (!a) return;
          if (en.isIntersecting) {
            links.forEach(function (l) {
              l.removeAttribute("aria-current");
            });
            a.setAttribute("aria-current", "true");
          } else if (a.getAttribute("aria-current")) a.removeAttribute("aria-current");
        });
      },
      { rootMargin: "-45% 0px -50% 0px" }
    );
    Object.keys(byId).forEach(function (id) {
      var sec = document.getElementById(id);
      if (sec) here.observe(sec);
    });
  }

  /* ------------------------------------------------------- 2. tabs */
  // role="tab" buttons in `list`; select(btn, {user}) shows its panel (or
  // calls onSelect). Arrows, Home and End move; focus follows selection.
  function tabs(list, onSelect, opts) {
    opts = opts || {};
    var btns = $$('[role="tab"], [role="radio"]', list);
    var vertical = list.getAttribute("aria-orientation") === "vertical";
    var attr = btns[0] && btns[0].getAttribute("role") === "radio" ? "aria-checked" : "aria-selected";
    function select(btn, user) {
      btns.forEach(function (b) {
        var on = b === btn;
        b.setAttribute(attr, String(on));
        b.tabIndex = on ? 0 : -1;
        var id = b.getAttribute("aria-controls");
        var panel = id && document.getElementById(id);
        if (panel && !opts.sharedPanel) panel.hidden = !on;
      });
      if (onSelect) onSelect(btn, !!user);
    }
    list.addEventListener("click", function (e) {
      var b = e.target.closest('[role="tab"], [role="radio"]');
      if (b && btns.indexOf(b) >= 0) select(b, true);
    });
    list.addEventListener("keydown", function (e) {
      var i = btns.indexOf(document.activeElement);
      if (i < 0) return;
      var keys = vertical ? ["ArrowDown", "ArrowUp"] : ["ArrowRight", "ArrowLeft"];
      var n = -1;
      if (e.key === keys[0] || (!vertical && e.key === "ArrowDown" && attr === "aria-checked")) n = (i + 1) % btns.length;
      else if (e.key === keys[1] || (!vertical && e.key === "ArrowUp" && attr === "aria-checked")) n = (i - 1 + btns.length) % btns.length;
      else if (e.key === "Home") n = 0;
      else if (e.key === "End") n = btns.length - 1;
      if (n < 0) return;
      e.preventDefault();
      btns[n].focus();
      select(btns[n], true);
    });
    return { select: select, btns: btns };
  }

  /* ------------------------------------------------------- 3. the hero */
  var scene = $("#heroScene");
  if (scene) heroScene(scene);

  function heroScene(el) {
    var mav = M.figure($(".ws-mav", el));
    var typed = $(".ws-typed", el);
    var full = typed.textContent;
    var curve = $(".ws-curve", el);
    var price = $("[data-price]", el);
    var clock = $("[data-clock]", el);
    var replay = $(".ws-replay", el);
    var replayLabel = $("[data-label]", replay);
    var w = waiter();
    var playing = false;
    var LEN = curve.getTotalLength ? curve.getTotalLength() : 0;
    var TIMES = ["lun. 09:14", "mar. 07:40", "mer. 21:02", "jeu. 12:17"];

    function step(s) {
      el.dataset.step = s;
    }
    function priceAt(y) {
      // The chart's scale: 132 € at the top of the curve, 100 € on the
      // dashed line (y = 128), 89 € where it crosses for good.
      return Math.round(132 - (y - 62) * (32 / 66));
    }
    function setHead(t) {
      if (!curve.getPointAtLength || !LEN) return;
      var pt = curve.getPointAtLength(LEN * t);
      price.style.left = ((pt.x / 600) * 100).toFixed(2) + "%";
      price.style.top = "calc(" + ((pt.y / 220) * 100).toFixed(2) + "% - 30px)";
      price.textContent = priceAt(pt.y) + " €";
      var k = Math.min(TIMES.length - 1, Math.floor(t * TIMES.length));
      clock.textContent = TIMES[k];
    }
    function finalFrame() {
      step("done");
      curve.style.strokeDashoffset = "0";
      setHead(1);
      typed.textContent = full;
      mav.set("idle");
      replay.hidden = false;
      replayLabel.textContent = "Rejouer";
      playing = false;
    }
    async function play() {
      var run = w.next();
      playing = true;
      replay.hidden = false;
      replayLabel.textContent = "Passer";
      step("intro");
      typed.textContent = "";
      curve.style.strokeDashoffset = "1";
      clock.textContent = "lun. 09:14";
      mav.set("idle");
      mav.look(0.2, 0.3);
      await w.wait(700, run);
      step("typing");
      mav.set("listening");
      for (var i = 1; i <= full.length; i++) {
        typed.textContent = full.slice(0, i);
        mav.look(-0.2 + (i / full.length) * 0.5, -0.6);
        await w.wait(full[i - 1] === " " ? 46 : 24 + Math.random() * 22, run);
      }
      await w.wait(380, run);
      step("understood");
      mav.set("thinking");
      await w.wait(1200, run);
      step("watching");
      mav.set("watching");
      mav.look(0.6, -0.1);
      // Time passes along the line: the curve draws, the clock turns.
      var dur = reduced() ? 1 : 3800;
      var t0 = performance.now();
      await new Promise(function (ok, ko) {
        function frame(now) {
          if (!w.live(run)) return ko("stale");
          var t = Math.min(1, (now - t0) / dur);
          var e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
          curve.style.strokeDashoffset = String(1 - e);
          setHead(e);
          if (t < 1) requestAnimationFrame(frame);
          else ok();
        }
        requestAnimationFrame(frame);
      });
      step("hit");
      mav.set("notify");
      await w.wait(3200, run);
      finalFrame();
    }
    replay.addEventListener("click", function () {
      if (playing) {
        w.next(); // stop the story where it is…
        finalFrame(); // …and show how it ends
        return;
      }
      quiet(play());
    });
    // The pointer: the eye follows it, while nothing else steers it.
    el.addEventListener("pointermove", function (e) {
      if (playing || reduced()) return;
      mav.steered = true;
      mav.lookAtPoint(e.clientX, e.clientY);
    });
    el.addEventListener("pointerleave", function () {
      mav.steered = false;
    });
    if (reduced()) return finalFrame();
    step("intro");
    M.inView(el, function () {
      quiet(play());
    }, { threshold: 0.4 });
  }

  /* -------------------------------------------------- 4. the five forms */
  var stage = $(".intent-stage");
  if (stage) intents(stage);

  function intents(st) {
    var list = $(".intent-list");
    var mav = M.figure($(".is-mav", st));
    var typed = $(".is-typed", st);
    var chips = $$(".is-forms span", st);
    var playBtn = $("[data-intent-play]", st);
    var w = waiter();
    var auto = !reduced();
    var inView = false;
    var autoTimer = 0;
    var SAY = {};
    var order = [];
    $$(".intent", list).forEach(function (b) {
      SAY[b.dataset.intent] = $(".intent-say", b).textContent.replace(/^«\s*|\s*»$/g, "");
      order.push(b.dataset.intent);
    });
    var t = tabs(list, function (btn, user) {
      if (user) setAuto(false);
      run(btn.dataset.intent);
    });

    function setAuto(on) {
      auto = on;
      playBtn.setAttribute("aria-pressed", String(!on));
      clearTimeout(autoTimer);
    }
    playBtn.addEventListener("click", function () {
      setAuto(!auto);
      if (auto) nextLater(1200);
    });
    function nextLater(ms) {
      clearTimeout(autoTimer);
      if (!auto || !inView) return;
      autoTimer = setTimeout(function () {
        var cur = st.dataset.intent;
        var nxt = order[(order.indexOf(cur) + 1) % order.length];
        t.select($('.intent[data-intent="' + nxt + '"]', list), false);
      }, ms);
    }

    async function type(text, r) {
      typed.textContent = "";
      for (var i = 1; i <= text.length; i++) {
        typed.textContent = text.slice(0, i);
        await w.wait(text[i - 1] === " " ? 34 : 18 + Math.random() * 16, r);
      }
    }
    function form(f) {
      chips.forEach(function (c) {
        c.classList.toggle("is-on", c.dataset.f === f);
      });
    }
    var SCEN = {
      ask: async function (p, r) {
        var steps = $$(".ask-steps li", p);
        var recap = $(".ask-recap", p);
        var answer = $(".ask-answer", p);
        steps.concat([recap, answer]).forEach(function (x) {
          x.style.opacity = "0";
        });
        mav.set("thinking");
        await w.wait(500, r);
        recap.style.opacity = "1";
        mav.set("working");
        for (var i = 0; i < steps.length; i++) {
          await w.wait(650, r);
          steps[i].style.opacity = "1";
        }
        await w.wait(500, r);
        answer.style.opacity = "1";
        await w.wait(1400, r);
        mav.set("idle");
      },
      task: async function (p, r) {
        var card = $("[data-task-card]", p);
        var done = $("[data-task-done]", p);
        var state = $("[data-task-state]", p);
        var count = $("[data-task-steps]", p);
        var bar = $(".task-bar i", p);
        done.classList.remove("is-in");
        card.classList.remove("is-gone");
        state.textContent = "Lancée";
        count.textContent = "0 page lue";
        bar.style.setProperty("--p", "0%");
        mav.set("working");
        for (var i = 1; i <= 6; i++) {
          await w.wait(520, r);
          state.textContent = "En cours";
          count.textContent = i + (i > 1 ? " pages lues" : " page lue");
          bar.style.setProperty("--p", Math.round((i / 6) * 100) + "%");
        }
        await w.wait(500, r);
        state.textContent = "Terminée";
        card.classList.add("is-gone");
        done.classList.add("is-in");
        mav.set("notify");
        await w.wait(1800, r);
        mav.set("idle");
      },
      routine: async function (p, r) {
        var rows = $$(".r-v, .r-next", p);
        rows.forEach(function (x) {
          x.style.opacity = "0";
        });
        mav.set("thinking");
        for (var i = 0; i < rows.length; i++) {
          await w.wait(i ? 420 : 600, r);
          rows[i].style.opacity = "1";
        }
        mav.set("success");
        await w.wait(1400, r);
        mav.set("idle");
      },
      watch: async function (p, r) {
        var checks = $$(".w-checks li", p);
        var alert = $(".w-alert", p);
        checks.forEach(function (x) {
          x.style.opacity = "0";
        });
        alert.style.opacity = "0";
        alert.style.transform = "translateY(6px)";
        mav.set("watching");
        for (var i = 0; i < checks.length; i++) {
          await w.wait(i ? 700 : 400, r);
          checks[i].style.opacity = "1";
        }
        await w.wait(300, r);
        alert.style.opacity = "1";
        alert.style.transform = "none";
        mav.set("notify");
        await w.wait(1800, r);
        mav.set("watching");
      },
      remember: async function (p, r) {
        var row = $("[data-fact]", p);
        resetFact(p);
        row.style.opacity = "0";
        mav.set("listening");
        await w.wait(500, r);
        row.style.opacity = "1";
        row.classList.remove("mem-new");
        void row.offsetWidth;
        row.classList.add("mem-new");
        mav.set("success");
        await w.wait(1500, r);
        mav.set("idle");
      },
    };

    async function run(id) {
      var r = w.next();
      clearTimeout(autoTimer);
      st.dataset.intent = id;
      var panel = document.getElementById("ip-" + id);
      form("");
      mav.set("listening");
      try {
        await type(SAY[id], r);
        await w.wait(260, r);
        form(id);
        await SCEN[id](panel, r);
        nextLater(3400);
      } catch (_) {
        /* another form was chosen */
      }
    }

    // Remember: the fact can really be changed or forgotten, here.
    var memText = "Végétarien";
    function resetFact(p) {
      var row = $("[data-fact]", p);
      $("[data-fact-text]", row).textContent = memText;
      row.hidden = false;
      var undo = $(".mem-undo", p);
      if (undo) undo.remove();
    }
    var memPanel = document.getElementById("ip-remember");
    memPanel.addEventListener("click", function (e) {
      var row = $("[data-fact]", memPanel);
      var textEl = $("[data-fact-text]", row);
      if (e.target.closest("[data-fact-edit], [data-fact-forget], [data-fact-undo]")) {
        // Your hand wins: the scenario stops where it is.
        w.next();
        row.style.opacity = "1";
      }
      if (e.target.closest("[data-fact-edit]")) {
        setAuto(false);
        if ($("input", textEl)) return;
        var input = document.createElement("input");
        input.value = textEl.textContent;
        input.setAttribute("aria-label", "Le fait retenu");
        textEl.textContent = "";
        textEl.appendChild(input);
        input.focus();
        input.select();
        var save = function () {
          memText = input.value.trim() || memText;
          textEl.textContent = memText;
          mav.set("success");
        };
        input.addEventListener("keydown", function (ev) {
          if (ev.key === "Enter") save();
          if (ev.key === "Escape") textEl.textContent = memText;
        });
        input.addEventListener("blur", function () {
          if (textEl.contains(input)) save();
        });
      } else if (e.target.closest("[data-fact-forget]")) {
        setAuto(false);
        row.hidden = true;
        mav.set("idle");
        var undo = document.createElement("li");
        undo.className = "mem-undo";
        undo.innerHTML = '<span class="mem-text">Oublié.</span><button type="button" class="btn btn-quiet btn-sm" data-fact-undo>Annuler</button>';
        row.after(undo);
        $("[data-fact-undo]", undo).focus();
      } else if (e.target.closest("[data-fact-undo]")) {
        resetFact(memPanel);
        $("[data-fact-forget]", memPanel).focus();
      }
    });

    M.inView(
      st,
      function (seen) {
        inView = seen;
        if (seen && !st.dataset.started) {
          st.dataset.started = "1";
          run("ask");
        } else if (seen) nextLater(2400);
        else clearTimeout(autoTimer);
      },
      { repeat: true, threshold: 0.35 }
    );
    if (reduced()) setAuto(false);
  }

  /* -------------------------------------------------------- 5. a day */
  var day = $(".day");
  if (day) dayScene(day);

  function dayScene(sec) {
    var rail = $(".day-rail", sec);
    var mav = M.figure($(".day-mav", sec));
    var btn = $("[data-day-play]", sec);
    var label = $("[data-label]", btn);
    var timer = 0;
    var playing = false;
    var t = tabs(rail, function (b, user) {
      var i = t.btns.indexOf(b);
      sec.dataset.sky = b.dataset.sky;
      rail.style.setProperty("--i", i);
      $(".day-mav", sec).style.setProperty("--i", i);
      mav.set(b.dataset.state || "idle");
      if (user) {
        sec.dataset.started = "1"; // your choice: it does not start by itself over it
        stop();
      }
    });
    $(".day-mav", sec).style.setProperty("--i", 0);
    function stop() {
      playing = false;
      clearTimeout(timer);
      btn.setAttribute("aria-pressed", "false");
      label.textContent = "Faire défiler la journée";
    }
    function advance() {
      var i = t.btns.findIndex(function (b) {
        return b.getAttribute("aria-selected") === "true";
      });
      if (i >= t.btns.length - 1) return stop();
      t.select(t.btns[i + 1], false);
      timer = setTimeout(advance, 3600);
    }
    function start() {
      playing = true;
      btn.setAttribute("aria-pressed", "true");
      label.textContent = "Pause";
      var i = t.btns.findIndex(function (b) {
        return b.getAttribute("aria-selected") === "true";
      });
      if (i >= t.btns.length - 1) t.select(t.btns[0], false);
      timer = setTimeout(advance, 3000);
    }
    btn.addEventListener("click", function () {
      if (playing) stop();
      else start();
    });
    M.inView(
      sec,
      function (seen) {
        if (!seen) return stop();
        if (!sec.dataset.started && !reduced()) {
          sec.dataset.started = "1";
          start();
        }
      },
      { repeat: true, threshold: 0.45 }
    );
  }

  /* ---------------------------------------------------- 6. the screens */
  var SCREENS = {
    today: {
      alt: "L’écran Aujourd’hui de Mav : la barre d’intention, deux brouillons à valider, les rapports livrés des routines",
      notes: [
        [34.4, 26, "La barre d’intention : Mav devine la forme de la phrase avant d’agir."],
        [34.4, 50.2, "Needs you : les brouillons préparés par Mav, à relire avant tout envoi."],
        [34.4, 73.4, "Delivered : ce que les routines ont rapporté d’elles-mêmes."],
      ],
    },
    chat: {
      alt: "Une conversation : les étapes de recherche au-dessus de la réponse, et trois suites proposées",
      notes: [
        [36.4, 11, "Chaque étape, là où elle a eu lieu : la recherche, les pages lues, la durée."],
        [37.2, 68, "Les suites proposées : un clic les envoie."],
      ],
    },
    routines: {
      alt: "La liste des routines, chacune avec son rythme, son aide et un interrupteur",
      notes: [
        [52.5, 44.6, "Chaque routine a son rythme et son aide."],
        [96.4, 41, "Active ou en pause, d’un geste."],
      ],
    },
    watch: {
      alt: "L’onglet Keep an eye on : choisir une page, un prix, l’actualité, un flux ou des versions",
      notes: [
        [33.6, 33.2, "Ce qu’il peut surveiller : une page, un prix, l’actualité, un flux, des versions."],
        [97, 39.2, "Une adresse ou un sujet suffit."],
      ],
    },
    memory: {
      alt: "La mémoire : ce que Mav sait de vous, fait par fait, avec un bouton pour supprimer",
      notes: [
        [29.4, 22, "Lui dire quelque chose à retenir, directement."],
        [29.4, 38, "Chaque fait se relit, se corrige ou s’efface."],
      ],
    },
    connections: {
      alt: "Le catalogue des connexions, par catégorie : web et recherche, connaissances, quotidien…",
      notes: [
        [30.6, 12.7, "Des connexions par catégorie, avec un guide pour chacune."],
        [39.2, 31.4, "Ce que chacune coûte : gratuite, offre gratuite, clé nécessaire."],
      ],
    },
    model: {
      alt: "Le choix du fournisseur de modèle : Anthropic, OpenAI, Ollama en local, ou une API compatible",
      notes: [[29.6, 46, "Anthropic, OpenAI, Ollama sur votre machine, ou toute API compatible."]],
    },
  };
  var screenTabs = $(".screen-tabs");
  if (screenTabs) screensScene(screenTabs);

  function themed(img) {
    var dark = M.theme() === "dark";
    return img.getAttribute(dark ? "data-src-dark" : "data-src-light");
  }
  function screensScene(list) {
    var panel = $("#screenPanel");
    var frame = $(".screen-frame", panel);
    var img = $(".screen-img", panel);
    var notes = $(".screen-notes", panel);
    var cap = $(".screen-caption", panel);
    var cur = "today";
    function draw(id) {
      var s = SCREENS[id];
      notes.innerHTML = s.notes
        .map(function (n, i) {
          return '<li style="--x:' + n[0] + "%;--y:" + n[1] + '%" aria-hidden="true">' + (i + 1) + "</li>";
        })
        .join("");
      cap.innerHTML = s.notes
        .map(function (n, i) {
          return "<span><b>" + (i + 1) + "</b>" + n[2] + "</span>";
        })
        .join("");
      img.alt = s.alt;
    }
    function show(id, animate) {
      cur = id;
      var light = "assets/screens/" + id + "-light.webp";
      var dark = "assets/screens/" + id + "-dark.webp";
      img.setAttribute("data-src-light", light);
      img.setAttribute("data-src-dark", dark);
      var src = themed(img);
      if (!animate || reduced()) {
        img.src = src;
        draw(id);
        return;
      }
      var pre = new Image();
      pre.src = src;
      frame.classList.add("is-switching");
      var swap = function () {
        img.src = src;
        draw(id);
        requestAnimationFrame(function () {
          frame.classList.remove("is-switching");
        });
      };
      var go = function () {
        setTimeout(swap, 160);
      };
      if (pre.decode) pre.decode().then(go, go);
      else pre.onload = go;
    }
    tabs(
      list,
      function (b, user) {
        $("#screenPanel").setAttribute("aria-labelledby", b.id);
        show(b.dataset.screen, user);
      },
      { sharedPanel: true }
    );
    draw(cur);
  }

  var phone = $(".phone");
  if (phone) {
    M.inView(
      phone,
      function (seen) {
        clearTimeout(phone._t);
        if (seen) phone._t = setTimeout(function () {
          phone.classList.add("is-push");
        }, reduced() ? 0 : 700);
        else phone.classList.remove("is-push");
      },
      { repeat: true, threshold: 0.5 }
    );
  }

  /* -------------------------------------------------- 7. attention */
  var att = $(".attention");
  if (att) attention(att);

  function attention(sec) {
    var RANK = { fyi: 0, useful: 1, important: 2, critical: 3 };
    var FLOOR = { quiet: 3, normal: 2, chatty: 0 }; // bot/ocpriority.py: PUSH_FLOOR
    var lanes = {};
    $$("[data-lane]", sec).forEach(function (ul) {
      lanes[ul.dataset.lane] = ul;
    });
    var items = $$(".events li", sec).map(function (li) {
      var c = li.cloneNode(true);
      return c;
    });
    var level = "normal";
    var quietHours = $("[data-quiet-hours]", sec);
    function laneOf(li) {
      var lv = li.dataset.level;
      if (lv === "none") return "none";
      if (quietHours.checked) return lv === "critical" ? "now" : "digest";
      return RANK[lv] >= FLOOR[level] ? "now" : "digest";
    }
    function place(animate) {
      var before = new Map();
      if (animate && !reduced()) items.forEach(function (li) {
        if (li.isConnected) before.set(li, li.getBoundingClientRect());
      });
      var counts = { now: 0, digest: 0, none: 0 };
      items.forEach(function (li) {
        var l = laneOf(li);
        counts[l] += 1;
        lanes[l].appendChild(li);
      });
      Object.keys(counts).forEach(function (k) {
        $('[data-n="' + k + '"]', sec).textContent = counts[k];
      });
      if (!animate || reduced()) return;
      items.forEach(function (li) {
        var a = before.get(li);
        if (!a || !li.animate) return;
        var b = li.getBoundingClientRect();
        var dx = a.left - b.left;
        var dy = a.top - b.top;
        if (!dx && !dy) return;
        li.animate([{ transform: "translate(" + dx + "px," + dy + "px)" }, { transform: "none" }], {
          duration: 460,
          easing: "cubic-bezier(.2,.7,.2,1)",
        });
      });
    }
    tabs($(".seg", sec), function (b) {
      level = b.dataset.level;
      place(true);
    });
    quietHours.addEventListener("change", function () {
      place(true);
    });
    place(false);
  }

  /* -------------------------------------------------- 8. at home */
  var arch = $(".arch");
  if (arch) archScene(arch);

  function archScene(root) {
    var map = $(".arch-map", root);
    var svg = $(".arch-wires", root);
    var out = $("[data-out]", root);
    var model = "remote";
    var flows = {};
    var WIRES = [
      ["device", "dash", "home"],
      ["dash", "engine", "in"],
      ["dash", "db", "in"],
      ["worker", "db", "in"],
      ["worker", "engine", "in"],
      ["dash", "gh", "out"],
      ["engine", "provider", "out", function () {
        return model === "remote";
      }],
      ["engine", "ollama", "in", function () {
        return model === "local";
      }],
      ["engine", "search", "out", function () {
        return flows.search;
      }],
      ["engine", "mcp", "out", function () {
        return flows.mcp;
      }],
      ["worker", "notify", "out", function () {
        return flows.notify;
      }],
    ];
    function node(n) {
      return $('[data-node="' + n + '"]', map);
    }
    function center(el, side) {
      var m = map.getBoundingClientRect();
      var r = el.getBoundingClientRect();
      var x = side === "l" ? r.left : side === "r" ? r.right : r.left + r.width / 2;
      return { x: x - m.left, y: r.top + r.height / 2 - m.top };
    }
    function draw() {
      var paths = [];
      WIRES.forEach(function (wr) {
        var a = node(wr[0]);
        var b = node(wr[1]);
        if (!a || !b) return;
        var on = wr[3] ? wr[3]() : true;
        var ra = a.getBoundingClientRect();
        var rb = b.getBoundingClientRect();
        var p, q;
        if (rb.left >= ra.right - 4) {
          p = center(a, "r");
          q = center(b, "l");
        } else if (ra.left >= rb.right - 4) {
          p = center(a, "l");
          q = center(b, "r");
        } else {
          // one above the other: from the bottom of one to the top of the next
          var m = map.getBoundingClientRect();
          var top = ra.top < rb.top;
          p = { x: ra.left + ra.width / 2 - m.left, y: (top ? ra.bottom : ra.top) - m.top };
          q = { x: rb.left + rb.width / 2 - m.left, y: (top ? rb.top : rb.bottom) - m.top };
          paths.push('<path class="' + (wr[2] === "out" ? "is-out" : "") + (on ? "" : " is-off") + '" d="M' + p.x + " " + p.y + " C " + p.x + " " + (p.y + q.y) / 2 + ", " + q.x + " " + (p.y + q.y) / 2 + ", " + q.x + " " + q.y + '"/>');
          return;
        }
        var mx = (p.x + q.x) / 2;
        paths.push('<path class="' + (wr[2] === "out" ? "is-out" : "") + (on ? "" : " is-off") + '" d="M' + p.x + " " + p.y + " C " + mx + " " + p.y + ", " + mx + " " + q.y + ", " + q.x + " " + q.y + '"/>');
      });
      svg.innerHTML = paths.join("");
    }
    function state() {
      root.dataset.model = model;
      node("provider").classList.toggle("is-off", model !== "remote");
      node("ollama").classList.toggle("is-off", model !== "local");
      ["search", "mcp", "notify"].forEach(function (k) {
        node(k).classList.toggle("is-off", !flows[k]);
        node(k).classList.toggle("is-out", !!flows[k]);
      });
      node("provider").classList.toggle("is-out", model === "remote");
      node("gh").classList.add("is-out");
      var lines = [];
      if (model === "remote") lines.push(["Vos messages et le contexte utile, vers le fournisseur de modèle choisi."]);
      else lines.push(["Pour répondre : rien. Le modèle tourne sur la machine.", "is-none"]);
      if (flows.search) lines.push(["Vos recherches, vers le service de recherche web."]);
      if (flows.mcp) lines.push(["Ce que l’outil demande, vers le service connecté."]);
      if (flows.notify) lines.push(["Le texte des alertes, vers le canal choisi. Web Push passe par le service de notification du navigateur."]);
      lines.push(["Une vérification des nouvelles versions, vers GitHub."]);
      out.innerHTML = lines
        .map(function (l) {
          return '<li class="' + (l[1] || "") + '">' + l[0] + "</li>";
        })
        .join("");
      draw();
    }
    tabs($(".seg", root), function (b) {
      model = b.dataset.model;
      state();
    });
    $$("[data-flow]", root).forEach(function (c) {
      flows[c.dataset.flow] = c.checked;
      c.addEventListener("change", function () {
        flows[c.dataset.flow] = c.checked;
        state();
      });
    });
    // The four words: hovering one shows its part of the map.
    $$(".arch-terms [data-hl]").forEach(function (d) {
      d.tabIndex = 0;
      var on = function (yes) {
        d.getAttribute("data-hl")
          .split(" ")
          .forEach(function (n) {
            var el = node(n);
            if (el) el.classList.toggle("is-hl", yes);
          });
      };
      d.addEventListener("pointerenter", function () {
        on(true);
      });
      d.addEventListener("pointerleave", function () {
        on(false);
      });
      d.addEventListener("focus", function () {
        on(true);
      });
      d.addEventListener("blur", function () {
        on(false);
      });
    });
    if ("ResizeObserver" in window) new ResizeObserver(draw).observe(map);
    else window.addEventListener("resize", draw);
    state();
  }

  /* ---------------------------------- 9. install, captures, the ending */
  var inst = $(".inst");
  if (inst) {
    var key = "mav-docs-tab-" + inst.dataset.group; // the same choice as in the docs
    var it = tabs($(".inst-tabs", inst), function (b, user) {
      if (user) M.store.set(key, b.dataset.tab);
    });
    var saved = M.store.get(key);
    var pick = it.btns.filter(function (b) {
      return b.dataset.tab === saved;
    })[0];
    if (pick) it.select(pick, false);
  }

  function retheme() {
    $$("img[data-src-light]").forEach(function (img) {
      var want = themed(img);
      if (want && img.getAttribute("src") !== want) img.src = want;
    });
  }
  retheme();
  document.addEventListener("mav:theme", retheme);
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", retheme);

  // The ending: Mav sleeps; it opens an eye when you come close to a button.
  var end = $(".ending");
  if (end) {
    var endMav = M.figure($(".end-mav", end));
    $$(".end-actions .btn", end).forEach(function (b) {
      var wake = function () {
        endMav.set("listening");
        endMav.look(-0.8, 0.2);
      };
      var rest = function () {
        endMav.set("sleeping");
      };
      b.addEventListener("pointerenter", wake);
      b.addEventListener("focus", wake);
      b.addEventListener("pointerleave", rest);
      b.addEventListener("blur", rest);
    });
  }
})();
