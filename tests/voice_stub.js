/* The browser's voice and speech recognition, simulated for the browser
   tests (headless Chromium has neither): what Mav says is recorded in
   window.__said; window.__hear("…") is someone speaking, window.__quiet()
   is silence. window.__sayMs: how long each sentence takes to say. */
(() => {
  window.__said = [];
  window.__sayMs = 250;
  class Utterance {
    constructor(text) {
      this.text = text;
    }
  }
  const voices = [
    { name: "Google français", lang: "fr-FR", voiceURI: "google-fr", default: true, localService: false },
    { name: "Amélie", lang: "fr-CA", voiceURI: "amelie", default: false, localService: true },
    { name: "Thomas", lang: "fr-FR", voiceURI: "thomas", default: false, localService: true },
    { name: "Daniel", lang: "en-GB", voiceURI: "daniel", default: false, localService: true },
    { name: "Samantha", lang: "en-US", voiceURI: "samantha", default: false, localService: true },
    { name: "Microsoft Guy Online (Natural) - English (United States)", lang: "en-US", voiceURI: "guy", default: false, localService: false },
  ];
  const synth = {
    q: [],
    cur: null,
    getVoices: () => voices,
    addEventListener() {},
    speak(u) {
      this.q.push(u);
      this.next();
    },
    cancel() {
      this.q = [];
      const c = this.cur;
      this.cur = null;
      if (c && c.onend) c.onend();
    },
    next() {
      if (this.cur || !this.q.length) return;
      const u = (this.cur = this.q.shift());
      if (u.text && u.text.trim()) window.__said.push({ text: u.text, voice: u.voice ? u.voice.name : "", rate: u.rate });
      setTimeout(() => u.onstart && u.onstart(), 5);
      setTimeout(() => u.onboundary && u.onboundary({ name: "word" }), 40);
      setTimeout(() => {
        if (this.cur !== u) return;
        this.cur = null;
        if (u.onend) u.onend();
        this.next();
      }, u.text && u.text.trim() ? window.__sayMs : 5);
    },
  };
  Object.defineProperty(window, "speechSynthesis", { value: synth, configurable: true });
  window.SpeechSynthesisUtterance = Utterance;
  class Recognition {
    start() {
      window.__rec = this;
      window.__listening = true;
    }
    stop() {
      window.__quiet();
    }
    abort() {
      window.__listening = false;
      window.__rec = null;
    }
  }
  const end = (r) => {
    window.__listening = false;
    window.__rec = null;
    if (r.onend) r.onend();
  };
  window.__hear = (text) => {
    const r = window.__rec;
    if (!r) return false;
    if (r.onspeechstart) r.onspeechstart();
    const res = [{ transcript: text }];
    res.isFinal = true;
    r.onresult({ resultIndex: 0, results: [res] });
    end(r);
    return true;
  };
  window.__quiet = () => {
    const r = window.__rec;
    if (!r) return false;
    if (r.onerror) r.onerror({ error: "no-speech" });
    end(r);
    return true;
  };
  window.SpeechRecognition = Recognition;
  window.webkitSpeechRecognition = Recognition;
})();
