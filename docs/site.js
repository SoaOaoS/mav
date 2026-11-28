/* Mav — site et documentation.
   1. le champ de braise (WebGL) derrière l'ouverture
   2. la barre d'intention de démonstration
   3. navigation, copie des commandes, sommaire de la doc */
(function () {
  "use strict";
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---------------------------------------------------------- 1. field */
  var canvas = document.getElementById("field");
  if (canvas) startField(canvas);

  function startField(cv) {
    var gl = cv.getContext("webgl", { antialias: false, alpha: false, preserveDrawingBuffer: true });
    if (!gl) return; // the CSS gradient behind stays
    var VS = "attribute vec2 p;void main(){gl_Position=vec4(p,0.,1.);}";
    var FS = [
      "precision mediump float;",
      "uniform vec2 r;uniform float t;uniform vec2 m;",
      "float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}",
      "float n(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);",
      "return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+vec2(1,1)),f.x),f.y);}",
      "float fbm(vec2 p){float v=0.,a=.5;for(int i=0;i<5;i++){v+=a*n(p);p=p*2.03+vec2(1.7,9.2);a*=.5;}return v;}",
      "void main(){",
      "vec2 p=(gl_FragCoord.xy-.5*r)/r.y;float s=t*.035;",
      "vec2 q=vec2(fbm(p*1.5+s),fbm(p*1.5-s+5.2));",
      "vec2 w=p+(m-.5)*.18;",
      "float f=fbm(w*1.3+1.8*q+vec2(s*1.4,-s));",
      "float g=fbm(w*2.6-q+vec2(-s,s*.7));",
      "vec3 night=vec3(.059,.055,.043);vec3 deep=vec3(.23,.075,.035);",
      "vec3 ember=vec3(1.,.415,.239);vec3 saff=vec3(.914,.69,.29);",
      "float lit=smoothstep(.5,.92,f)*smoothstep(1.35,.15,length(p-vec2(.42,.08)));",
      "vec3 c=mix(night,deep,smoothstep(.32,.82,f));",
      "c=mix(c,ember,lit*.62);",
      "c=mix(c,saff,smoothstep(.86,1.,g)*lit*.35);",
      "c=mix(c,night,smoothstep(.15,-.7,p.x)*.8);",
      "c=mix(c,night,smoothstep(-.1,-.55,p.y)*.6);",
      "c+=(h(gl_FragCoord.xy+fract(t))-.5)*.028;",
      "gl_FragColor=vec4(c,1.);}",
    ].join("");
    function sh(type, src) {
      var s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      return gl.getShaderParameter(s, gl.COMPILE_STATUS) ? s : null;
    }
    var vs = sh(gl.VERTEX_SHADER, VS);
    var fs = sh(gl.FRAGMENT_SHADER, FS);
    if (!vs || !fs) return;
    var pr = gl.createProgram();
    gl.attachShader(pr, vs);
    gl.attachShader(pr, fs);
    gl.linkProgram(pr);
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) return;
    gl.useProgram(pr);
    var buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    var loc = gl.getAttribLocation(pr, "p");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    var uR = gl.getUniformLocation(pr, "r");
    var uT = gl.getUniformLocation(pr, "t");
    var uM = gl.getUniformLocation(pr, "m");
    var mouse = [0.5, 0.5];
    var target = [0.5, 0.5];
    var visible = true;
    var t0 = performance.now();
    var raf = 0;

    function size() {
      // Half resolution: the field is soft, the GPU stays cool.
      var k = Math.min(window.devicePixelRatio || 1, 2) * 0.5;
      cv.width = Math.max(1, Math.round(cv.clientWidth * k));
      cv.height = Math.max(1, Math.round(cv.clientHeight * k));
      gl.viewport(0, 0, cv.width, cv.height);
    }
    function frame(now) {
      mouse[0] += (target[0] - mouse[0]) * 0.04;
      mouse[1] += (target[1] - mouse[1]) * 0.04;
      gl.uniform2f(uR, cv.width, cv.height);
      gl.uniform1f(uT, reduce ? 40 : (now - t0) / 1000 + 40);
      gl.uniform2f(uM, mouse[0], mouse[1]);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      if (!reduce && visible && !document.hidden) raf = requestAnimationFrame(frame);
      else raf = 0;
    }
    function go() {
      if (!raf) raf = requestAnimationFrame(frame);
    }
    size();
    window.addEventListener("resize", function () {
      size();
      go();
    });
    window.addEventListener("pointermove", function (e) {
      target[0] = e.clientX / window.innerWidth;
      target[1] = 1 - e.clientY / window.innerHeight;
    });
    document.addEventListener("visibilitychange", go);
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (es) {
        visible = es[0].isIntersecting;
        if (visible) go();
      }).observe(cv);
    }
    go();
  }

  /* ---------------------------------------------------------- 2. bar */
  var bar = document.getElementById("demoBar");
  if (bar) startBar(bar);

  function startBar(el) {
    var text = el.querySelector(".bar-text");
    var chips = el.querySelectorAll(".bar-chips span");
    var why = el.querySelector(".bar-why");
    var rows = document.querySelectorAll(".form-list li");
    var SAMPLES = [
      ["Quelle heure est-il à Lima en ce moment ?", "ask", "une question : Mav répond tout de suite"],
      ["Compare les trois offres de fibre de mon quartier et dis-moi laquelle prendre", "task", "un travail : Mav s'en occupe et revient avec le résultat"],
      ["Chaque lundi à 8 h, résume-moi l'actualité de la tech", "routine", "ça revient : Mav en fait une routine"],
      ["Préviens-moi quand le Paris – Lisbonne du 14 mai passe sous 100 €", "watch", "Mav surveille et vous prévient au bon moment"],
      ["Retiens que je suis végétarien et allergique aux arachides", "remember", "un fait sur vous : Mav le garde en mémoire"],
    ];
    var i = 0;
    function show(form, reason) {
      chips.forEach(function (c) {
        c.classList.toggle("is-on", c.dataset.form === form);
      });
      rows.forEach(function (r) {
        r.classList.toggle("is-on", r.dataset.form === form);
      });
      why.textContent = reason ? "→ " + reason : "";
    }
    function type(s, k, done) {
      if (reduce) {
        text.textContent = s;
        return done();
      }
      if (k > s.length) return done();
      text.textContent = s.slice(0, k);
      setTimeout(function () {
        type(s, k + 1, done);
      }, 26 + Math.random() * 30);
    }
    function next() {
      var smp = SAMPLES[i % SAMPLES.length];
      i += 1;
      show("", "");
      type(smp[0], 0, function () {
        show(smp[1], smp[2]);
        setTimeout(next, reduce ? 4000 : 2600);
      });
    }
    next();
  }

  /* ---------------------------------------------------------- 3. ui */
  var nav = document.querySelector(".nav");
  function solid() {
    if (nav) nav.classList.toggle("is-solid", window.scrollY > 24 || !document.querySelector(".opening"));
  }
  solid();
  window.addEventListener("scroll", solid, { passive: true });

  var menu = document.querySelector(".menu-btn");
  if (menu) {
    menu.addEventListener("click", function () {
      var links = document.getElementById("navLinks");
      var open = links.classList.toggle("is-open");
      menu.setAttribute("aria-expanded", String(open));
    });
  }

  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-copy]");
    if (!b) return;
    var txt = b.getAttribute("data-copy");
    var done = function () {
      var old = b.textContent;
      b.textContent = "Copié";
      setTimeout(function () {
        b.textContent = old;
      }, 1400);
    };
    if (navigator.clipboard) navigator.clipboard.writeText(txt).then(done, done);
    else done();
  });

  // Docs: filter the table of contents, and mark where you are.
  var filter = document.getElementById("tocFilter");
  if (filter) {
    filter.addEventListener("input", function () {
      var q = filter.value.trim().toLowerCase();
      document.querySelectorAll(".toc a").forEach(function (a) {
        var sec = document.querySelector(a.getAttribute("href"));
        var hay = (a.textContent + " " + (sec ? sec.textContent : "")).toLowerCase();
        a.hidden = q && hay.indexOf(q) === -1;
      });
    });
  }
  var links = document.querySelectorAll(".toc a");
  if (links.length && "IntersectionObserver" in window) {
    var byId = {};
    links.forEach(function (a) {
      byId[a.getAttribute("href").slice(1)] = a;
    });
    var here = new IntersectionObserver(
      function (es) {
        es.forEach(function (e) {
          if (!e.isIntersecting || !byId[e.target.id]) return;
          links.forEach(function (a) {
            a.classList.toggle("is-here", a === byId[e.target.id]);
          });
        });
      },
      { rootMargin: "-20% 0px -70% 0px" }
    );
    document.querySelectorAll(".prose section[id]").forEach(function (sec) {
      here.observe(sec);
    });
  }
})();
