/* Mav — what the website and the documentation share: the theme switch,
   copying, a toast, and the living Mav.

   The living Mav. Any element with data-mav becomes the figure (the
   pebble, its seed, and what each state needs: mav.css draws them):

     <span class="mav" data-mav data-state="idle"></span>

     setMavState(el, "watching")      // or Mav.figure(el).set("watching")
     Mav.figure(el).look(x, y)        // where the seed looks, -1 … 1

   States: idle · listening · thinking · working · watching · notify ·
   success · sleeping · error. A state is a pose first; its loop is tiny
   and stops off screen; the one visible move (a hop, a wince) plays once,
   on the change. Reduced motion keeps the poses, drops the moves.

   No dependency. Everything here enhances a page that already reads. */
(function () {
  "use strict";
  var reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  var PEBBLE = "M55.00 34.00 L54.95 35.93 L54.81 37.51 L54.56 38.98 L54.22 40.36 L53.79 41.67 L53.26 42.92 L52.64 44.10 L51.93 45.23 L51.13 46.28 L50.24 47.28 L49.27 48.21 L48.22 49.06 L47.09 49.85 L45.87 50.57 L44.59 51.21 L43.23 51.77 L41.79 52.26 L40.28 52.67 L38.70 53.00 L37.02 53.24 L35.23 53.41 L33.24 53.49 L30.76 53.49 L28.77 53.41 L26.98 53.24 L25.30 53.00 L23.72 52.67 L22.21 52.26 L20.77 51.77 L19.41 51.21 L18.13 50.57 L16.91 49.85 L15.78 49.06 L14.73 48.21 L13.76 47.28 L12.87 46.28 L12.07 45.23 L11.36 44.10 L10.74 42.92 L10.21 41.67 L9.78 40.36 L9.44 38.98 L9.19 37.51 L9.05 35.93 L9.00 34.00 L9.05 32.07 L9.19 30.49 L9.44 29.02 L9.78 27.64 L10.21 26.33 L10.74 25.08 L11.36 23.90 L12.07 22.77 L12.87 21.72 L13.76 20.72 L14.73 19.79 L15.78 18.94 L16.91 18.15 L18.13 17.43 L19.41 16.79 L20.77 16.23 L22.21 15.74 L23.72 15.33 L25.30 15.00 L26.98 14.76 L28.77 14.59 L30.76 14.51 L33.24 14.51 L35.23 14.59 L37.02 14.76 L38.70 15.00 L40.28 15.33 L41.79 15.74 L43.23 16.23 L44.59 16.79 L45.87 17.43 L47.09 18.15 L48.22 18.94 L49.27 19.79 L50.24 20.72 L51.13 21.72 L51.93 22.77 L52.64 23.90 L53.26 25.08 L53.79 26.33 L54.22 27.64 L54.56 29.02 L54.81 30.49 L54.95 32.07 Z";
  var STATES = ["idle", "listening", "thinking", "working", "watching", "notify", "success", "sleeping", "error"];
  var SAY = {
    idle: "Mav, disponible",
    listening: "Mav écoute",
    thinking: "Mav réfléchit",
    working: "Mav travaille",
    watching: "Mav surveille",
    notify: "Mav a quelque chose pour vous",
    success: "Mav a terminé",
    sleeping: "Mav se repose",
    error: "Mav n'a pas pu le faire",
  };

  /* ------------------------------------------------------------ helpers */
  var store = {
    get: function (k) {
      try {
        return localStorage.getItem(k);
      } catch (_) {
        return null;
      }
    },
    set: function (k, v) {
      try {
        if (v == null) localStorage.removeItem(k);
        else localStorage.setItem(k, v);
      } catch (_) {}
    },
  };

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext !== false) {
      return navigator.clipboard.writeText(text).then(
        function () {
          return true;
        },
        function () {
          return fallbackCopy(text);
        }
      );
    }
    return Promise.resolve(fallbackCopy(text));
  }
  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (_) {}
    ta.remove();
    return ok;
  }

  var toastTimer = 0;
  function toast(text) {
    var t = document.querySelector(".toast");
    if (!t) {
      t = document.createElement("div");
      t.className = "toast";
      t.setAttribute("role", "status");
      t.setAttribute("aria-live", "polite");
      document.body.appendChild(t);
    }
    t.hidden = true;
    void t.offsetWidth;
    t.textContent = text;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      t.hidden = true;
    }, 2200);
  }

  /* A copy button: data-copy="text", or data-copy-from="#id" (the text of
     an element). Its label says "Copié" for a moment; a tick shows. */
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-copy], [data-copy-from]");
    if (!b) return;
    var text = b.getAttribute("data-copy");
    if (text == null) {
      var src = document.querySelector(b.getAttribute("data-copy-from"));
      text = src ? src.innerText.replace(/\n$/, "") : "";
    }
    copyText(text).then(function (ok) {
      var label = b.querySelector("[data-label]") || null;
      if (!ok) return toast("La copie n'a pas marché : sélectionnez le texte à la main.");
      b.classList.add("is-done");
      if (label) {
        label.dataset.was = label.dataset.was || label.textContent;
        label.textContent = "Copié";
      }
      b.setAttribute("aria-label", "Copié");
      clearTimeout(b._t);
      b._t = setTimeout(function () {
        b.classList.remove("is-done");
        if (label) label.textContent = label.dataset.was;
        b.removeAttribute("aria-label");
      }, 1600);
    });
  });

  /* ------------------------------------------------------------- theme */
  function theme() {
    var set = document.documentElement.dataset.theme;
    if (set) return set;
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  function setTheme(next, from) {
    var apply = function () {
      document.documentElement.dataset.theme = next;
      store.set("mav-theme", next);
      document.dispatchEvent(new CustomEvent("mav:theme", { detail: next }));
    };
    if (!document.startViewTransition || reduced.matches || !from) return apply();
    var r = from.getBoundingClientRect();
    var x = r.left + r.width / 2;
    var y = r.top + r.height / 2;
    var root = document.documentElement;
    root.style.setProperty("--rx", x + "px");
    root.style.setProperty("--ry", y + "px");
    root.style.setProperty("--rr", Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y)) + "px");
    root.classList.add("theme-reveal");
    document.startViewTransition(apply).finished.finally(function () {
      root.classList.remove("theme-reveal");
    });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest(".theme-btn");
    if (!b) return;
    setTheme(theme() === "dark" ? "light" : "dark", b);
  });
  function labelThemeButtons() {
    document.querySelectorAll(".theme-btn").forEach(function (b) {
      b.setAttribute("aria-label", theme() === "dark" ? "Passer au thème clair" : "Passer au thème sombre");
    });
  }
  document.addEventListener("mav:theme", labelThemeButtons);

  /* -------------------------------------------------------- the figure */
  var NS = "http://www.w3.org/2000/svg";
  function markup() {
    return (
      '<svg viewBox="-12 -12 88 88" aria-hidden="true" focusable="false">' +
      '<g class="mav-rings"><circle class="mav-ring" cx="32" cy="34" r="25"/><circle class="mav-ring" cx="32" cy="34" r="25"/></g>' +
      '<circle class="mav-orbit" cx="32" cy="34" r="30.5"/>' +
      '<ellipse class="mav-shadow" cx="32" cy="58.6" rx="17" ry="2.1"/>' +
      '<g class="mav-body"><path class="mav-shape" d="' + PEBBLE + '"/>' +
      '<g class="mav-eye"><g class="mav-lid"><circle class="mav-seed" cx="41" cy="26.5" r="5.6"/>' +
      '<circle class="mav-pupil" cx="41" cy="26.5" r="2.4"/></g></g></g>' +
      '<g class="mav-dots"><circle cx="18" cy="12" r="1.7"/><circle cx="12.5" cy="6.5" r="1.3"/><circle cx="8" cy="2" r="0.9"/></g>' +
      '<g class="mav-zz"><text x="50" y="12">z</text><text x="53" y="7">z</text><text x="56" y="2">z</text></g>' +
      '<circle class="mav-badge" cx="53" cy="17" r="4.2"/>' +
      '<path class="mav-check" d="M54 40.5l3.4 3.4 6.4-7.4"/>' +
      "</svg>"
    );
  }

  var figures = [];
  var io =
    "IntersectionObserver" in window
      ? new IntersectionObserver(
          function (entries) {
            entries.forEach(function (en) {
              var f = en.target._mav;
              if (!f) return;
              f.visible = en.isIntersecting;
              f.el.classList.toggle("is-paused", !f.visible || document.hidden);
            });
          },
          { rootMargin: "80px" }
        )
      : null;
  document.addEventListener("visibilitychange", function () {
    figures.forEach(function (f) {
      f.el.classList.toggle("is-paused", document.hidden || f.visible === false);
    });
  });

  function Figure(el) {
    this.el = el;
    this.visible = true;
    this.state = el.dataset.state || "idle";
    if (!el.querySelector("svg")) el.innerHTML = markup();
    if (!el.hasAttribute("role")) el.setAttribute("role", "img");
    this.label();
    el._mav = this;
    figures.push(this);
    if (io) io.observe(el);
    this.blinkLater();
    this.wander();
  }
  Figure.prototype.label = function () {
    if (this.el.dataset.label !== "fixed") this.el.setAttribute("aria-label", SAY[this.state] || SAY.idle);
  };
  Figure.prototype.set = function (state) {
    if (STATES.indexOf(state) < 0) state = "idle";
    var was = this.state;
    this.state = state;
    this.el.dataset.state = state;
    this.label();
    if (state === was || reduced.matches || !this.el.animate) return this;
    var body = this.el.querySelector(".mav-body");
    // The one visible move of a change: a hop for news, a lift for a
    // success, a small wince for a failure, a settle into sleep.
    var moves = {
      notify: [
        { transform: "translateY(0) scale(1, 1)" },
        { transform: "translateY(1px) scale(1.05, 0.93)", offset: 0.18 },
        { transform: "translateY(-7px) scale(0.97, 1.04)", offset: 0.5 },
        { transform: "translateY(0) scale(1.02, 0.98)", offset: 0.82 },
        { transform: "translateY(0) scale(1, 1)" },
      ],
      success: [
        { transform: "translateY(0)" },
        { transform: "translateY(-3.5px) scale(1.02, 0.99)", offset: 0.4 },
        { transform: "translateY(0)" },
      ],
      error: [
        { transform: "rotate(0)" },
        { transform: "rotate(-4deg)", offset: 0.3 },
        { transform: "rotate(5deg) translateY(1px)" },
      ],
      listening: [{ transform: "scale(1)" }, { transform: "scale(1.04, 0.97)", offset: 0.35 }, { transform: "scale(1)" }],
      sleeping: [{ transform: "translateY(0)" }, { transform: "translateY(1.5px)" }],
    };
    if (body && moves[state]) {
      body.animate(moves[state], { duration: state === "notify" ? 640 : 460, easing: "cubic-bezier(.34,1.2,.64,1)" });
    }
    return this;
  };
  /* Where the seed looks: -1 … 1 on each axis. */
  Figure.prototype.look = function (nx, ny) {
    var x = Math.max(-1, Math.min(1, nx || 0));
    var y = Math.max(-1, Math.min(1, ny || 0));
    var s = this.el.style;
    s.setProperty("--ex", (x * 4.2).toFixed(2) + "px");
    s.setProperty("--ey", (y * 3.4).toFixed(2) + "px");
    s.setProperty("--px", (x * 1.5).toFixed(2) + "px");
    s.setProperty("--py", (y * 1.3).toFixed(2) + "px");
    return this;
  };
  Figure.prototype.lookAtPoint = function (px, py) {
    var r = this.el.getBoundingClientRect();
    var ex = r.left + r.width * 0.6;
    var ey = r.top + r.height * 0.4;
    var dx = px - ex;
    var dy = py - ey;
    var d = Math.hypot(dx, dy) || 1;
    var k = Math.min(1, d / 260);
    return this.look((dx / d) * k, (dy / d) * k);
  };
  Figure.prototype.blinkLater = function () {
    var self = this;
    if (reduced.matches) return;
    clearTimeout(this._blink);
    this._blink = setTimeout(function () {
      var open = ["idle", "listening", "working", "watching", "notify"].indexOf(self.state) >= 0;
      if (open && self.visible !== false && !document.hidden) {
        self.el.classList.add("is-blink");
        setTimeout(function () {
          self.el.classList.remove("is-blink");
        }, 130);
      }
      self.blinkLater();
    }, 2600 + Math.random() * 4200);
  };
  /* Idle, it looks around now and then (unless something else steers it). */
  Figure.prototype.wander = function () {
    var self = this;
    if (reduced.matches) return;
    clearTimeout(this._wander);
    this._wander = setTimeout(function () {
      if (self.state === "idle" && !self.steered && self.visible !== false) {
        self.look(Math.random() * 1.4 - 0.7, Math.random() * 0.9 - 0.4);
      }
      self.wander();
    }, 2400 + Math.random() * 3000);
  };
  Figure.prototype.destroy = function () {
    clearTimeout(this._blink);
    clearTimeout(this._wander);
    if (io) io.unobserve(this.el);
    figures = figures.filter(function (f) {
      return f !== this;
    }, this);
  };

  function figure(el) {
    if (typeof el === "string") el = document.querySelector(el);
    if (!el) return null;
    return el._mav || new Figure(el);
  }
  function setMavState(el, state) {
    var f = figure(el);
    return f ? f.set(state) : null;
  }

  function mountAll(root) {
    (root || document).querySelectorAll("[data-mav]").forEach(function (el) {
      figure(el);
    });
  }

  /* When something comes into view, once (or every time with {repeat}). */
  function inView(el, cb, opts) {
    opts = opts || {};
    if (!("IntersectionObserver" in window)) {
      cb(true);
      return function () {};
    }
    var ob = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (en) {
          if (en.isIntersecting) {
            cb(true);
            if (!opts.repeat) ob.disconnect();
          } else if (opts.repeat) cb(false);
        });
      },
      { threshold: opts.threshold || 0.25, rootMargin: opts.margin || "0px" }
    );
    ob.observe(el);
    return function () {
      ob.disconnect();
    };
  }

  window.Mav = {
    figure: figure,
    set: setMavState,
    mountAll: mountAll,
    STATES: STATES,
    reduced: reduced,
    inView: inView,
    copy: copyText,
    toast: toast,
    store: store,
    theme: theme,
    setTheme: setTheme,
  };
  window.setMavState = setMavState;

  function ready() {
    mountAll();
    labelThemeButtons();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready);
  else ready();
})();
