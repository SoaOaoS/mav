/* Mav web app — talking with Mav, out loud.

   A full-screen conversation. You speak: the big Mav listens, its rings
   following your voice. It thinks: it looks up while its tools run, and
   says what it is doing. It answers out loud, a sentence at a time as the
   answer is written, its mouth moving with the voice. Tap it to interrupt;
   when it is done it listens again (hands-free), so a conversation flows
   without touching anything.

   Hearing: the browser's speech recognition, or a transcription server
   when the owner set one up (Settings → Voice). Speaking: Piper (Mav gets
   it ready by itself the first time: until then, its words are written on
   screen), a voice server, or the browser's own voice when chosen.

   Like a phone call: Mav reacts at once (a little "hmm" if its first words
   are slow to come), you can talk over it to cut in, and the slow work
   goes to helpers in the background (server/mav_helpers.py) while the
   conversation goes on; when one is done, Mav tells you what it found as
   soon as you are not talking. The call checks in with the server every
   few seconds for that.

   The conversation is an ordinary chat (the one on screen, or a new one),
   so all of it is there afterwards. Its answers are asked for with
   `voice: true`: Mav writes them to be heard (server/prompt_voice.md).
   One of the classic scripts index.html loads in order (before app.js);
   they share one global scope. */

const VOICE = {
  open: false,
  phase: "idle", // idle | listening | thinking | speaking
  turn: 0, // one per thing said: late events of an older turn are ignored
  rec: null, // the browser's SpeechRecognition, while it listens
  recorder: null, // or a recording for the transcription server
  mic: null, // the microphone stream (transcription server only)
  micAnalyser: null,
  ctx: null, // AudioContext: the server's voice, and the mouth that follows it
  analyser: null,
  source: null, // the audio playing now
  talking: false, // the browser's voice is speaking
  queue: [], // sentences waiting to be said
  playing: null,
  raw: "", // the answer as written so far
  said: 0, // how much of it was handed to the voice
  done: true, // the answer is complete
  noSpeech: 0,
  server: { speaks: false, listens: false, voice: "", engine: "", langs: null, preparing: null },
  serverVoiceDown: false,
  // the call
  callAt: 0, // when it started (the timer)
  muted: false, // the microphone is off: Mav does not listen by itself
  beat: 0, // the check-in timer
  helpers: [], // the helpers of this chat (server/mav_helpers.py)
  heardNow: false, // words heard in the utterance being listened to
  fillers: [], // short "hmm"s, made in advance with Mav's voice
  fillerDog: 0,
  cut: "", // what Mav was saying when you talked over it
  barge: null, // listening for you while Mav speaks
  prepDog: 0, // following Piper being got ready
  serverEarsDown: false,
  greeted: false,
  lastFocus: null,
  dog: 0, // the answer watchdog
  // the face
  raf: 0,
  mouth: 0,
  kick: 0,
  level: 0,
  lvl: 0,
  look: { x: 0, y: 0 },
  lookTo: { x: 0, y: 0 },
  lookAt: 0,
  blinkAt: 0,
  blinkStart: -1e9,
};

const voicePref = {
  // A browser voice chosen before Piper came is not kept: Mav's own speaks.
  get voice() {
    return store.get("mav-voice-v") === "2" ? store.get("mav-voice-name") || "" : "";
  },
  get barge() {
    return store.get("mav-voice-barge") !== "0";
  },
  get rate() {
    return Math.min(1.6, Math.max(0.7, Number(store.get("mav-voice-rate")) || 1));
  },
  get hands() {
    return store.get("mav-voice-hands") !== "0";
  },
};
function voiceLang() {
  return navigator.language || document.documentElement.lang || "en-US";
}
function voiceWords(key) {
  const fr = /^fr/i.test(voiceLang());
  const es = /^es/i.test(voiceLang());
  const W = {
    hello: fr ? "Oui ? Je t'écoute." : es ? "¿Sí? Te escucho." : "Hi! I'm listening.",
    test: fr ? "Salut, c'est Mav. Voilà ma voix." : es ? "Hola, soy Mav. Esta es mi voz." : "Hi, I'm Mav. This is my voice.",
    oops: fr ? "Désolé, ça n'a pas marché." : es ? "Lo siento, no ha funcionado." : "Sorry, that didn't work.",
    bye: fr ? "À plus tard !" : es ? "¡Hasta luego!" : "Talk soon!",
    prep: fr ? "Je prépare ma voix" : es ? "Preparo mi voz" : "Getting my voice ready",
  };
  return W[key];
}
/* Little sounds of someone thinking, said when the first words are slow. */
function voiceFillers() {
  const lang = voiceLang();
  if (/^fr/i.test(lang)) return ["Hmm…", "Alors…", "Voyons…", "Ok…", "Attends…", "Mmh, oui…"];
  if (/^es/i.test(lang)) return ["Mmm…", "A ver…", "Vale…", "Bueno…", "Déjame ver…"];
  if (/^de/i.test(lang)) return ["Hmm…", "Also…", "Moment…", "Okay…", "Mal sehen…"];
  if (/^it/i.test(lang)) return ["Mmh…", "Allora…", "Vediamo…", "Ok…"];
  return ["Hmm…", "Okay…", "Let's see…", "Right…", "So…", "Mm-hm…"];
}
const VOICE_BYE_RE = /^(?:ok(?:ay)?,?\s*)?(?:bye|goodbye|good night|that's all|stop listening|au revoir|bonne nuit|c'est tout|à plus|a plus|salut|adi[oó]s|hasta luego|eso es todo)[.!]*$/i;

/* ---------------------------------------------------------- the browser's voice */
// The Web Speech API does not say whether a voice is a man's or a woman's:
// the names of the common voices do (Windows, Edge, macOS, iOS, Chrome).
const MALE_VOICE_RE =
  /\b(male|homme|hombre|thomas|daniel|henri|guy|paul|claude|jean|jacques|antoine|nicolas|arthur|aaron|fred|alex|tom|ryan|christopher|eric|andrew|brian|roger|davis|jason|tony|r[ée]my|gilles|jorge|diego|juan|pablo|[áa]lvaro|carlos|ra[úu]l|liam|george|oliver|rishi|luca|bruce|gordon|mathieu|olivier|vincent|julien|alain|xavier|yves|f[ée]lix|lucas|enrique|mateo|stefan|steffan|william|james|matthew|joey|justin|kevin|russell|sean|connor|mitchell|david|mark|thierry|fabrice|g[ée]rard|lorenzo|giorgio|hans|markus|conrad|killian|jonas|florian)\b/i;
const FEMALE_VOICE_RE =
  /\b(female|femme|mujer|am[ée]lie|audrey|aur[ée]lie|marie|denise|julie|hortense|vivienne|[ée]lo[iï]se|samantha|karen|moira|tessa|victoria|zira|aria|jenny|sonia|libby|natasha|m[óo]nica|paulina|elvira|helena|laura|sabina|hazel|susan|joanna|kendra|kimberly|salli|ivy|c[ée]line|l[ée]a|chantal|sylvie|ava|allison|emma|serena|fiona|kate|kathy|alice|anna|sara|catherine|clara|in[èe]s|jacqueline|jos[ée]phine|charline|coralie|yvette|brigitte|ariane|caroline|nathalie|michelle|emily|olivia|sophie|isabelle|elsa|luc[íi]a|dalia|elena|paloma|camila|jimena|renata|ximena|neerja|heera|ana|eva|princess)\b/i;
// Android's Google voices only have codes; these are men's.
const ANDROID_MALE_RE = /-x-(?:frb|frd|iom|iol|tpd)-/i;
// Novelty and old robotic voices of macOS: never picked on their own.
const NOVELTY_VOICE_RE =
  /\b(albert|bad news|bahh|bells|boing|bubbles|cellos|good news|jester|organ|superstar|trinoids|whisper|wobble|zarvox|deranged|hysterical|pipe organ)\b/i;
const OLD_VOICE_RE = /\b(eddy|flo|grandma|grandpa|reed|rocko|sandy|shelley|junior|ralph|fred|kathy)\b/i;

function voiceGender(v) {
  const n = `${v.name} ${v.voiceURI}`;
  if (ANDROID_MALE_RE.test(n) || MALE_VOICE_RE.test(n)) return "man";
  if (FEMALE_VOICE_RE.test(n)) return "woman";
  return "";
}
function voiceScore(v, lang) {
  const vl = String(v.lang || "").replace("_", "-").toLowerCase();
  const l = lang.toLowerCase();
  let s = vl === l ? 100 : vl.split("-")[0] === l.split("-")[0] ? 80 : -1000;
  const g = voiceGender(v);
  s += g === "man" ? 40 : g === "woman" ? -25 : 0;
  if (/natural|neural|online|premium|enhanced|wavenet|journey|studio|multilingual/i.test(v.name)) s += 25;
  if (NOVELTY_VOICE_RE.test(v.name)) s -= 150;
  else if (OLD_VOICE_RE.test(v.name)) s -= 30;
  if (v.default) s += 2;
  return s;
}
function browserVoices() {
  try {
    return "speechSynthesis" in window ? speechSynthesis.getVoices() : [];
  } catch (_) {
    return [];
  }
}
/* The voice to speak with: the one chosen on this device, else the best
   man's voice in the person's language. */
function chooseVoice() {
  const all = browserVoices();
  const want = voicePref.voice;
  if (want && want !== "server") {
    const v = all.find((x) => x.voiceURI === want || x.name === want);
    if (v) return v;
  }
  const lang = voiceLang();
  let best = null;
  let bs = -Infinity;
  for (const v of all) {
    const s = voiceScore(v, lang);
    if (s > bs) {
      bs = s;
      best = v;
    }
  }
  return bs > -500 ? best : null;
}
/* The server speaks this language: always for a voice server, for Piper
   when a voice of it is downloaded (else the browser's voice says it). */
function serverSpeaksHere() {
  const langs = VOICE.server.langs;
  return VOICE.server.speaks && (!langs || langs.includes(voiceLang().split("-")[0].toLowerCase()));
}
function useServerVoice() {
  return LIVE && serverSpeaksHere() && !VOICE.serverVoiceDown && voicePref.voice !== "browser" &&
    (voicePref.voice === "server" || !voicePref.voice || !browserVoices().some((v) => v.voiceURI === voicePref.voice));
}
function useServerEars() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  return LIVE && VOICE.server.listens && !VOICE.serverEarsDown && (!SR || VOICE.preferServerEars);
}

/* What can be said of a Markdown answer: no code, tables, links or emoji;
   a heading or a list item ends as a sentence. */
function spokenText(md) {
  let t = typeof withoutNext === "function" ? withoutNext(String(md || "")) : String(md || "");
  t = t
    .replace(/\[\[task:[\s\S]*?(?:\]\]|$)/gi, " ")
    .replace(/\[\[next:[^\]]*$/i, "")
    .replace(/```[\s\S]*?(?:```|$)/g, "\n")
    .replace(/^\s*\|.*\|\s*$/gm, "")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/<[^>]+>/g, "")
    .replace(/\bhttps?:\/\/\S+/g, "")
    .replace(/^\s{0,3}#{1,6}\s+(.*)$/gm, (m, h) => (/[.!?:]$/.test(h.trim()) ? h : `${h.trim()}.`))
    .replace(/^\s*(?:[-*+•]|\d+[.)])\s+(.*)$/gm, (m, li) => (/[.!?:;,]$/.test(li.trim()) ? li : `${li.trim()}.`))
    .replace(/^>\s?/gm, "")
    .replace(/\*\*|__|~~|`/g, "")
    .replace(/(^|[\s(])[*_]([^*_\n]+)[*_](?=[\s).,!?;:]|$)/g, "$1$2")
    .replace(/\p{Extended_Pictographic}\uFE0F?/gu, "")
    .replace(/\s+/g, " ")
    .replace(/\s+([.,])/g, "$1")
    .trim();
  return t;
}

/* The whole sentences of the answer not said yet, cut as it streams in.
   `final`: the answer is complete, the rest goes too. */
const SENTENCE_END = /([.!?…。！？]+["»”')\]]*)(\s+)|\n\s*\n|\n(?=\s*(?:[-*+•]|\d+[.)])\s)/g;
const ABBREV_RE = /(?:^|\s)(?:M|Mme|Mlle|Mr|Mrs|Ms|Dr|St|Sr|Jr|etc|e\.g|i\.e|vs|cf|p\.ex|n°|No)\.$/i;
function takeSentences(final) {
  let rest = VOICE.raw.slice(VOICE.said);
  if (!final) {
    // Never inside a code block or a follow-up line still being written.
    const fence = rest.lastIndexOf("```");
    if ((rest.match(/```/g) || []).length % 2) rest = rest.slice(0, fence);
    const nx = rest.indexOf("[[");
    if (nx >= 0) rest = rest.slice(0, nx);
  }
  let cut = 0;
  let from = 0;
  const out = [];
  // The very first words of a turn go at once, however short ("Oh, nice!"):
  // on a call, what matters most is not to leave a silence.
  const first = () => VOICE.said === 0 && !out.length;
  SENTENCE_END.lastIndex = 0;
  let m;
  while ((m = SENTENCE_END.exec(rest))) {
    const end = m.index + m[0].length;
    const piece = rest.slice(from, end);
    if (ABBREV_RE.test(rest.slice(0, m.index + (m[1] || "").length).trimEnd())) continue;
    // Very short sentences ride with the next one ("Sure. …").
    if (piece.trim().length < (first() ? 2 : 18) && end < rest.length) continue;
    out.push(piece);
    from = end;
    cut = end;
  }
  let tail = rest.slice(cut);
  if (final) {
    if (tail.trim()) out.push(tail);
    cut = rest.length;
  } else if (tail.length > (first() ? 70 : 260)) {
    // A long sentence: say it up to a comma rather than wait.
    const c = tail.lastIndexOf(", ", first() ? 60 : 240);
    if (c > (first() ? 12 : 80)) {
      out.push(tail.slice(0, c + 2));
      cut += c + 2;
    }
  }
  VOICE.said += cut;
  if (final) VOICE.said = VOICE.raw.length;
  out.forEach((s) => enqueueSpeech(s));
}

/* ---------------------------------------------------------- saying it */
function enqueueSpeech(md) {
  const text = spokenText(md);
  if (!text || !/[\p{L}\p{N}]/u.test(text)) return;
  clearTimeout(VOICE.fillerDog); // its own words are coming: no "hmm"
  const item = { text, turn: VOICE.turn };
  if (useServerVoice()) item.audio = fetchSpeech(text);
  else if (voicePreparing()) item.silent = true; // written on screen until Piper speaks
  VOICE.queue.push(item);
  pumpSpeech();
}
/* The "hmm"s, made once per call with Mav's own voice (never the
   browser's): one plays when the first words are slow to come. */
async function makeFillers() {
  if (!useServerVoice() || VOICE.fillers.length) return;
  const words = voiceFillers().sort(() => Math.random() - 0.5).slice(0, 4);
  const made = await Promise.all(words.map((w) => fetchSpeech(w).catch(() => null)));
  VOICE.fillers = made.filter(Boolean);
}
function armFiller(turn) {
  clearTimeout(VOICE.fillerDog);
  if (!VOICE.fillers.length) return;
  VOICE.fillerDog = setTimeout(() => {
    if (turn !== VOICE.turn || !VOICE.open || VOICE.playing || VOICE.queue.length || VOICE.said || VOICE.done) return;
    const buf = VOICE.fillers[Math.floor(Math.random() * VOICE.fillers.length)];
    const item = { text: "", turn, filler: true };
    VOICE.playing = item;
    playBuffer(buf, item).then(() => {
      if (VOICE.playing === item) VOICE.playing = null;
      if (turn === VOICE.turn && VOICE.open) pumpSpeech();
    });
  }, 900);
}
/* A sentence that cannot be said yet (Piper being got ready): shown for
   about the time it would take to say it. */
function readSilently(item) {
  return new Promise((resolve) => {
    const t = setTimeout(resolve, Math.min(9000, 900 + item.text.length * 55));
    item.stop = () => {
      clearTimeout(t);
      resolve();
    };
  });
}
async function pumpSpeech() {
  if (VOICE.playing) return;
  const item = VOICE.queue.shift();
  if (!item) {
    if (VOICE.done) answerSaid();
    else if (VOICE.phase === "speaking") setVoicePhase("thinking", VOICE.note);
    return;
  }
  if (item.turn !== VOICE.turn) return pumpSpeech();
  VOICE.playing = item;
  setVoicePhase("speaking");
  try {
    const buf = item.audio ? await item.audio : null;
    showSaying(item.text, buf ? buf.duration : item.text.length * 0.065);
    if (item.turn === VOICE.turn && VOICE.open) {
      if (buf) await playBuffer(buf, item);
      else if (item.silent || (voicePreparing() && !item.audio)) await readSilently(item);
      else await sayWithBrowser(item);
    }
  } catch (_) {}
  if (VOICE.playing === item) VOICE.playing = null;
  if (item.turn === VOICE.turn && VOICE.open) pumpSpeech();
}

function sayWithBrowser(item) {
  return new Promise((resolve) => {
    if (!("speechSynthesis" in window)) return resolve();
    const u = new SpeechSynthesisUtterance(item.text);
    const v = chooseVoice();
    if (v) {
      u.voice = v;
      u.lang = v.lang;
    } else u.lang = voiceLang();
    u.rate = voicePref.rate;
    let over = false;
    const finish = () => {
      if (over) return;
      over = true;
      clearTimeout(dog);
      VOICE.talking = false;
      resolve();
    };
    u.onstart = () => (VOICE.talking = true);
    u.onboundary = () => (VOICE.kick = 1);
    u.onend = finish;
    u.onerror = finish;
    // Some browsers never say it ended, or never start: go on anyway.
    const dog = setTimeout(finish, (2000 + (item.text.length * 90) / u.rate) * 2 + 3000);
    item.u = u; // kept, or Chrome may drop it (and its "end") halfway
    item.stop = () => {
      try {
        speechSynthesis.cancel();
      } catch (_) {}
      finish();
    };
    // Without onstart (some voices), the face still talks.
    VOICE.talking = true;
    speechSynthesis.speak(u);
  });
}

function voiceAudio() {
  if (VOICE.ctx) return VOICE.ctx;
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  try {
    VOICE.ctx = new AC();
    VOICE.analyser = VOICE.ctx.createAnalyser();
    VOICE.analyser.fftSize = 512;
    VOICE.analyser.connect(VOICE.ctx.destination);
  } catch (_) {
    VOICE.ctx = null;
  }
  return VOICE.ctx;
}
async function fetchSpeech(text, lang = voiceLang()) {
  try {
    const r = await fetch("/api/voice/speech", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, lang, rate: voicePref.rate }),
      cache: "no-store",
    });
    if (!r.ok) {
      let why = "";
      try {
        why = (await r.json()).error || "";
      } catch (_) {}
      throw new Error(why || `voice server ${r.status}`);
    }
    const data = await r.arrayBuffer();
    const ctx = voiceAudio();
    if (!ctx) return null;
    return await new Promise((ok, ko) => ctx.decodeAudioData(data, ok, ko));
  } catch (e) {
    if (!VOICE.serverVoiceDown) {
      VOICE.serverVoiceDown = true; // the browser's voice for the rest of this talk
      toast(`${(e && e.message) || "The voice server does not answer"}. Mav uses the browser's voice for now.`, { error: true });
    }
    return null;
  }
}
function playBuffer(buf, item) {
  return new Promise((resolve) => {
    const ctx = voiceAudio();
    if (!ctx) return resolve();
    const src = ctx.createBufferSource();
    src.buffer = buf;
    src.connect(VOICE.analyser);
    let over = false;
    const finish = () => {
      if (over) return;
      over = true;
      clearTimeout(dog);
      if (VOICE.source === src) VOICE.source = null;
      resolve();
    };
    src.onended = finish;
    const dog = setTimeout(finish, buf.duration * 1000 + 3000);
    item.stop = () => {
      try {
        src.stop();
      } catch (_) {}
      finish();
    };
    VOICE.source = src;
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
    src.start();
  });
}
function stopSpeaking() {
  VOICE.queue = [];
  const p = VOICE.playing;
  VOICE.playing = null;
  if (p && p.stop) p.stop();
  try {
    if ("speechSynthesis" in window) speechSynthesis.cancel();
  } catch (_) {}
  VOICE.talking = false;
}
/* An answer read aloud outside a call ("Read aloud", or every answer when
   that is on): with Mav's own voice when it speaks this language, a
   sentence ahead being made while one plays. */
const READ = { turn: 0, item: null };
function readAloudReady() {
  return LIVE && serverSpeaksHere() && !VOICE.serverVoiceDown && voicePref.voice !== "browser" && !VOICE.open;
}
async function readAloud(text) {
  stopReadAloud();
  const turn = ++READ.turn;
  const parts = (String(text).match(/[^.!?…]+(?:[.!?…]+|$)\s*/g) || [text]).map((x) => x.trim()).filter(Boolean);
  let next = parts.length ? fetchSpeech(parts[0]) : null;
  for (let i = 0; i < parts.length; i++) {
    const buf = await next;
    next = i + 1 < parts.length ? fetchSpeech(parts[i + 1]) : null;
    if (turn !== READ.turn || !buf) return;
    READ.item = {};
    await playBuffer(buf, READ.item);
    if (turn !== READ.turn) return;
  }
}
function stopReadAloud() {
  READ.turn += 1;
  if (READ.item && READ.item.stop) READ.item.stop();
  READ.item = null;
}
/* One sentence, said now, out of any answer (a hello, an error). */
function sayLine(text) {
  VOICE.done = true;
  enqueueSpeech(text);
}

/* ---------------------------------------------------------- listening */
function startListening() {
  if (!VOICE.open) return;
  stopSpeaking();
  clearTimeout(VOICE.dog);
  VOICE.turn += 1;
  VOICE.heardNow = false;
  showHeard("", false);
  showSaying("");
  if (VOICE.muted) return setVoicePhase("idle", "Microphone off");
  if (useServerEars()) return recordUtterance(VOICE.turn);
  // Android listens with one thing at a time: the microphone kept for
  // cutting in is let go while the browser listens (taken again after).
  if (/Android/i.test(navigator.userAgent) && VOICE.mic) releaseMic();
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    setVoicePhase("idle", "This browser can't listen. Type instead: Mav answers out loud.");
    return openVoiceTyping();
  }
  let rec;
  try {
    rec = new SR();
  } catch (_) {
    setVoicePhase("idle", "Speech recognition could not start here. Type instead.");
    return openVoiceTyping();
  }
  rec.lang = voiceLang();
  rec.interimResults = true;
  rec.continuous = false;
  rec.maxAlternatives = 1;
  const turn = VOICE.turn;
  let final = "";
  let interim = "";
  let error = "";
  rec.onresult = (e) => {
    interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) final += r[0].transcript;
      else interim += r[0].transcript;
    }
    VOICE.level = 1;
    VOICE.heardNow = true;
    showHeard(`${final} ${interim}`.trim(), !interim);
  };
  rec.onspeechstart = () => (VOICE.level = 0.8);
  rec.onerror = (e) => (error = e.error || "error");
  rec.onend = () => {
    if (VOICE.rec === rec) VOICE.rec = null;
    if (turn !== VOICE.turn || !VOICE.open) return;
    const text = (final || interim).trim();
    if (text) return heardThis(text);
    notHeard(error);
  };
  VOICE.rec = rec;
  setVoicePhase("listening");
  try {
    rec.start();
  } catch (_) {
    VOICE.rec = null;
    notHeard("busy");
  }
}
function stopListening() {
  if (VOICE.rec) {
    try {
      VOICE.rec.stop(); // what was heard so far is kept
    } catch (_) {}
  }
  if (VOICE.recorder && VOICE.recorder.state === "recording") VOICE.recorder.stop();
}
function abortListening() {
  VOICE.turn += 1;
  if (VOICE.rec) {
    try {
      VOICE.rec.abort();
    } catch (_) {}
    VOICE.rec = null;
  }
  if (VOICE.recorder && VOICE.recorder.state === "recording") {
    VOICE.recorder.onstop = null;
    VOICE.recorder.stop();
  }
  VOICE.recorder = null;
}
function notHeard(error) {
  if (error === "not-allowed" || error === "service-not-allowed")
    return setVoicePhase("idle", "Mav needs the microphone: allow it for this site, then tap Mav.");
  if (error === "audio-capture") return setVoicePhase("idle", "No microphone found. Type instead, or plug one in.");
  if (error === "network") {
    if (VOICE.server.listens && !VOICE.serverEarsDown) {
      VOICE.preferServerEars = true;
      return startListening();
    }
    return setVoicePhase("idle", "This browser needs the internet to understand speech. Type instead, or try again.");
  }
  if (error === "aborted") return;
  // Nothing said: listen once more, then wait for a tap.
  VOICE.noSpeech += 1;
  if (VOICE.noSpeech < 2 && voicePref.hands) return startListening();
  setVoicePhase("idle");
}

/* A recording cut where you stop talking (the level stays low for a
   moment), written down by the transcription server. */
async function recordUtterance(turn) {
  let stream;
  try {
    stream = VOICE.mic && VOICE.mic.active ? VOICE.mic : await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (e) {
    return notHeard(e && e.name === "NotFoundError" ? "audio-capture" : "not-allowed");
  }
  if (turn !== VOICE.turn || !VOICE.open) return;
  VOICE.mic = stream;
  const ctx = voiceAudio();
  if (ctx && !VOICE.micAnalyser) {
    try {
      VOICE.micAnalyser = ctx.createAnalyser();
      VOICE.micAnalyser.fftSize = 1024;
      ctx.createMediaStreamSource(stream).connect(VOICE.micAnalyser);
    } catch (_) {
      VOICE.micAnalyser = null;
    }
  }
  const type = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"].find(
    (t) => window.MediaRecorder && MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t));
  let rec;
  try {
    rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
  } catch (_) {
    VOICE.serverEarsDown = true;
    return startListening();
  }
  const chunks = [];
  rec.ondataavailable = (e) => e.data && e.data.size && chunks.push(e.data);
  VOICE.recorder = rec;
  setVoicePhase("listening");
  const t0 = performance.now();
  let spoke = 0;
  let quietSince = 0;
  let floor = 0.01;
  const watch = setInterval(() => {
    if (turn !== VOICE.turn || rec.state !== "recording") return clearInterval(watch);
    const lvl = micLevel();
    const now = performance.now();
    if (now - t0 < 400) floor = Math.max(floor, lvl * 1.2); // the room's own noise
    if (lvl > Math.max(0.03, floor * 2.5)) {
      spoke = spoke || now;
      quietSince = 0;
    } else if (spoke && !quietSince) quietSince = now;
    if ((spoke && quietSince && now - quietSince > 1100) || now - t0 > 30000 || (!spoke && now - t0 > 8000))
      rec.stop();
  }, 80);
  rec.onstop = async () => {
    clearInterval(watch);
    if (VOICE.recorder === rec) VOICE.recorder = null;
    if (turn !== VOICE.turn || !VOICE.open) return;
    if (!spoke || !chunks.length) return notHeard("no-speech");
    setVoicePhase("thinking", "Writing down what you said…");
    try {
      const blob = new Blob(chunks, { type: rec.mimeType || type || "audio/webm" });
      const b64 = await new Promise((ok, ko) => {
        const fr = new FileReader();
        fr.onload = () => ok(String(fr.result).split(",")[1] || "");
        fr.onerror = ko;
        fr.readAsDataURL(blob);
      });
      const r = await api.post("voice/transcribe", { audio: b64, mime: blob.type, lang: voiceLang() }, { timeout: 60000 });
      if (turn !== VOICE.turn) return;
      if ((r.text || "").trim()) return heardThis(r.text.trim());
      notHeard("no-speech");
    } catch (e) {
      VOICE.serverEarsDown = true;
      toast(`${e.message || "Transcription failed"}. Mav listens with the browser instead.`, { error: true });
      startListening();
    }
  };
  rec.start(250);
}
function micLevel() {
  const a = VOICE.micAnalyser;
  if (!a) return 0;
  const buf = new Uint8Array(a.fftSize);
  a.getByteTimeDomainData(buf);
  let sum = 0;
  for (let i = 0; i < buf.length; i++) {
    const v = (buf[i] - 128) / 128;
    sum += v * v;
  }
  return Math.sqrt(sum / buf.length);
}

/* ---------------------------------------------------------- one turn */
async function heardThis(text) {
  VOICE.noSpeech = 0;
  showHeard(text, true);
  if (VOICE_BYE_RE.test(text.trim())) {
    sayLine(voiceWords("bye"));
    VOICE.closing = true;
    return;
  }
  VOICE.turn += 1;
  const turn = VOICE.turn;
  VOICE.raw = "";
  VOICE.said = 0;
  VOICE.done = false;
  VOICE.note = "";
  VOICE.heardNow = false;
  const cut = VOICE.cut;
  VOICE.cut = "";
  setVoicePhase("thinking");
  armFiller(turn);
  // An answer still running in this chat is stopped first: you spoke over it.
  const sid = state.chat.id;
  if (LIVE && sid && typeof isStreaming === "function" && isStreaming(sid)) {
    await api.post("run/stop", { id: sid }).catch(() => {});
    for (let i = 0; i < 40 && isStreaming(sid); i++) await sleep(150);
  }
  if (turn !== VOICE.turn) return;
  armVoiceWatchdog(turn);
  send(text, { voice: turn, via: "voice", cut });
}
/* Nothing at all from the answer for a long while: say so, listen again. */
function armVoiceWatchdog(turn) {
  clearTimeout(VOICE.dog);
  VOICE.dog = setTimeout(() => {
    if (turn !== VOICE.turn || VOICE.done || !VOICE.open) return;
    const sid = state.chat.id;
    if (sid && typeof isStreaming === "function" && isStreaming(sid)) return armVoiceWatchdog(turn);
    voiceHeard({ voice: turn }, "error", { message: "Mav does not answer." });
  }, 90000);
}

/* The answer as it is heard: work handed to a helper ([[task: …]]) is
   never said, even half written. */
function heardText(text) {
  return String(text || "").replace(/\[\[task:[\s\S]*?\]\]/gi, " ").replace(/\[\[task:[\s\S]*$/i, "");
}
/* What stream.js (and the demo) tells the voice about an answer. */
function voiceHeard(st, ev, d = {}) {
  if (!VOICE.open || !st || !st.voice || st.voice !== VOICE.turn) return;
  armVoiceWatchdog(VOICE.turn);
  if (ev === "delta" || ev === "reset") {
    const text = heardText((st.reply && st.reply.text) || "");
    if (text.length < VOICE.said) VOICE.said = 0; // rewritten: start over
    VOICE.raw = text;
    takeSentences(false);
  } else if (ev === "tool") {
    // What it is doing, shown while it thinks (it says nothing meanwhile).
    if ((d.status || "running") !== "running") return;
    VOICE.note = `${toolLabel(d.name, d.detail)}…`;
    if (VOICE.phase !== "speaking") setVoicePhase("thinking", VOICE.note);
  } else if (ev === "done" || ev === "settled") {
    if (Array.isArray(d.helpers) && d.helpers.length) addHelpers(d.helpers);
    if (VOICE.done) return;
    VOICE.raw = heardText((st.reply && st.reply.text) || d.text || "") || VOICE.raw;
    VOICE.done = true;
    clearTimeout(VOICE.dog);
    takeSentences(true);
    if (!VOICE.playing && !VOICE.queue.length) answerSaid();
  } else if (ev === "error") {
    if (VOICE.done) return;
    VOICE.done = true;
    clearTimeout(VOICE.dog);
    if (typeof pebbleOops === "function") pebbleOops();
    voiceFace("oops");
    setVoiceStatus(d.message || "Something went wrong.");
    sayLine(voiceWords("oops"));
  }
}
/* The answer is said: a helper's report waiting is told now; else listen
   again (hands-free), or wait for a tap. */
function answerSaid() {
  if (!VOICE.open) return;
  if (VOICE.closing) return closeVoice();
  if (VOICE.phase === "listening") return;
  if (VOICE.helpers.some((h) => (h.state === "done" || h.state === "error") && !h.delivered && !h.taking)) {
    setVoicePhase("idle");
    return setTimeout(maybeTakeReport, 250);
  }
  if (voicePref.hands) setTimeout(() => VOICE.open && !VOICE.playing && VOICE.done && startListening(), 350);
  else setVoicePhase("idle");
}
/* Tap while Mav thinks or speaks (or talk over it): it stops, and listens.
   What it was saying goes with your next words, so it knows. */
function interruptVoice() {
  const sid = state.chat.id;
  if (VOICE.phase === "speaking" && VOICE.playing && VOICE.playing.text) VOICE.cut = VOICE.playing.text;
  stopSpeaking();
  if (LIVE && sid && !VOICE.done && typeof isStreaming === "function" && isStreaming(sid))
    api.post("run/stop", { id: sid }).catch(() => {});
  VOICE.done = true;
  startListening();
}

/* ---------------------------------------------------------- cutting in */
/* While Mav speaks, the microphone stays open (echo cancelled): when you
   start talking over it, it stops and listens, as on a phone call. A
   cough is not enough: it takes a quarter of a second of voice above the
   room's noise. Off in the voice settings ("Cut in by talking"). */
async function bargeMic() {
  if (VOICE.mic && VOICE.mic.active) return VOICE.mic;
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return null;
  try {
    VOICE.mic = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch (_) {
    return null;
  }
  return VOICE.mic;
}
async function watchForBargeIn() {
  stopBargeWatch();
  if (!voicePref.barge || VOICE.muted || !VOICE.open) return;
  const mine = { on: true, timer: 0 };
  VOICE.barge = mine;
  const stream = await bargeMic();
  const ctx = voiceAudio();
  if (!stream || !ctx || !mine.on || VOICE.barge !== mine) return;
  let an = VOICE.micAnalyser;
  if (!an) {
    try {
      an = VOICE.micAnalyser = ctx.createAnalyser();
      an.fftSize = 1024;
      ctx.createMediaStreamSource(stream).connect(an);
    } catch (_) {
      return;
    }
  }
  const t0 = performance.now();
  let floor = 0.008;
  let loud = 0;
  mine.timer = setInterval(() => {
    if (!mine.on || VOICE.phase !== "speaking") return stopBargeWatch();
    const lvl = micLevel();
    const now = performance.now();
    if (now - t0 < 350) {
      floor = Math.max(floor, lvl * 1.3); // the room, and what is left of Mav's voice
      return;
    }
    floor = floor * 0.995 + Math.min(lvl, floor * 1.5) * 0.005;
    if (lvl > Math.max(0.05, floor * 2.6)) {
      loud = loud || now;
      if (now - loud > 260) {
        stopBargeWatch();
        VOICE.level = 1;
        interruptVoice();
      }
    } else if (loud && lvl < floor * 1.6) loud = 0;
  }, 40);
}
function releaseMic() {
  if (VOICE.mic) VOICE.mic.getTracks().forEach((t) => t.stop());
  VOICE.mic = null;
  VOICE.micAnalyser = null;
}
function stopBargeWatch() {
  const b = VOICE.barge;
  VOICE.barge = null;
  if (b) {
    b.on = false;
    clearInterval(b.timer);
  }
}

/* ---------------------------------------------------------- the call */
/* Every few seconds: the call tells the server where you are (talking or
   not) and hears about its helpers; a finished one's report is told as
   soon as you are not talking. */
function startCallBeat() {
  clearInterval(VOICE.beat);
  VOICE.beat = setInterval(callBeat, 2500);
  callBeat();
}
async function callBeat() {
  if (!VOICE.open || !LIVE || !state.chat.id) return;
  const sid = state.chat.id;
  let r;
  try {
    r = await api.post("voice/call", { session: sid, phase: VOICE.phase, heard: VOICE.heardNow },
      { retries: 0, timeout: 6000 });
  } catch (_) {
    return;
  }
  if (!VOICE.open || state.chat.id !== sid) return;
  setHelpers(r.helpers || []);
  maybeTakeReport();
}
function endCall() {
  clearInterval(VOICE.beat);
  VOICE.beat = 0;
  if (LIVE && state.chat.id) api.post("voice/call", { session: state.chat.id, end: true }, { retries: 0 }).catch(() => {});
}
function addHelpers(list) {
  const byId = new Map(VOICE.helpers.map((h) => [h.id, h]));
  list.forEach((h) => byId.set(h.id, { ...(byId.get(h.id) || {}), ...h }));
  setHelpers([...byId.values()]);
}
function setHelpers(list) {
  VOICE.helpers = list.filter((h) => h && h.id);
  renderHelpers();
}
/* Tell a finished helper's report now, if nobody is talking. */
function maybeTakeReport() {
  if (VOICE.phase !== "listening" && VOICE.phase !== "idle") return;
  if (VOICE.heardNow || VOICE.playing || VOICE.queue.length || !VOICE.done) return;
  const sid = state.chat.id;
  if (!sid || (typeof isStreaming === "function" && isStreaming(sid))) return;
  const h = VOICE.helpers.find((x) => (x.state === "done" || x.state === "error") && !x.delivered && !x.taking);
  if (!h) return;
  h.taking = true;
  abortListening();
  VOICE.turn += 1;
  const turn = VOICE.turn;
  VOICE.raw = "";
  VOICE.said = 0;
  VOICE.done = false;
  VOICE.note = "";
  setVoicePhase("thinking", `${h.title}: done`);
  armVoiceWatchdog(turn);
  const shown = `[helper report] ${h.title}\n\nTask: ${h.task || ""}\n\n${h.report || h.error || ""}`;
  send(h.title, { voice: turn, via: "task", task: h.id, force: true, shown });
}
const HELPER_STATE = { running: "Working on it", done: "Done", error: "Could not do it", stopped: "Stopped", lost: "Stopped" };
function renderHelpers() {
  const host = $("#voiceHelpers");
  if (!host) return;
  const now = Date.now() / 1000;
  // The running ones, and the finished ones of the last few minutes.
  const shown = VOICE.helpers.filter((h) => h.state === "running" || now - (h.ended || h.started || 0) < 300).slice(-3);
  host.hidden = !shown.length;
  host.innerHTML = shown.map((h) => `<div class="vh is-${esc(h.state)}" data-helper="${esc(h.id)}">
      <i class="vh-dot" aria-hidden="true"></i>
      <span class="vh-text"><strong>${esc(h.title || "Helper")}</strong><small>${esc(HELPER_STATE[h.state] || h.state)}</small></span>
      ${h.state === "running" ? `<button type="button" class="vh-stop" data-helper-stop="${esc(h.id)}" aria-label="Stop this helper" title="Stop">${I("x")}</button>` : ""}
    </div>`).join("");
}
function callClock() {
  const el = $("#voiceTimer");
  if (!el || !VOICE.callAt) return;
  const s = Math.max(0, Math.floor((Date.now() - VOICE.callAt) / 1000));
  el.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
/* `quiet`: only the button and the state (a call starting), nothing else. */
function setMuted(on, quiet = false) {
  VOICE.muted = !!on;
  const b = $("#voiceMute");
  if (b) {
    b.setAttribute("aria-pressed", String(VOICE.muted));
    b.innerHTML = I(VOICE.muted ? "mic-off" : "mic");
    b.title = VOICE.muted ? "Turn the microphone on" : "Mute";
  }
  voiceEl().classList.toggle("is-muted", VOICE.muted);
  if (quiet) return;
  if (VOICE.muted) {
    stopBargeWatch();
    if (VOICE.phase === "listening") {
      abortListening();
      setVoicePhase("idle", "Microphone off");
    }
  } else if (VOICE.phase === "idle") startListening();
}

/* ---------------------------------------------------------- the screen */
function voiceMarkup() {
  return `<svg class="vm" id="voiceMav" viewBox="-14 -10 92 84" aria-hidden="true" focusable="false">
    <defs><clipPath id="vmMouthClip"><path id="vmMouthClipPath" d=""/></clipPath></defs>
    <g class="vm-rings"><circle class="vm-ring" cx="32" cy="34" r="27"/><circle class="vm-ring" cx="32" cy="34" r="27"/><circle class="vm-ring" cx="32" cy="34" r="27"/></g>
    <ellipse class="vm-shadow" cx="32" cy="61" rx="19" ry="2.4"/>
    <g class="vm-body" id="vmBody">
      <path class="pebble-body" d="${PEBBLE_PATH}"/>
      <ellipse class="vm-cheek" cx="24.5" cy="41.5" rx="3.4" ry="2"/>
      <g id="vmEye"><g id="vmLid"><circle class="pebble-seed" cx="41" cy="26.5" r="5.6"/>
        <circle class="pebble-pupil" id="vmPupil" cx="41" cy="26.5" r="2.4"/>
        <circle class="vm-glint" cx="42.6" cy="25" r="0.9"/></g></g>
      <path class="vm-mouth" id="vmMouth" d=""/>
      <ellipse class="vm-tongue" id="vmTongue" cx="38" cy="47" rx="3.4" ry="1.8" clip-path="url(#vmMouthClip)"/>
      <g class="vm-dots"><circle cx="14" cy="10" r="1.6"/><circle cx="9" cy="5" r="1.2"/><circle cx="5" cy="1" r="0.8"/></g>
    </g>
  </svg>`;
}
function voiceEl() {
  return $("#voice");
}
function setVoicePhase(phase, status = "") {
  const was = VOICE.phase;
  VOICE.phase = phase;
  const el = voiceEl();
  if (!el) return;
  el.dataset.phase = phase;
  if (phase === "speaking" && was !== "speaking") watchForBargeIn();
  else if (phase !== "speaking") stopBargeWatch();
  const btn = $("#voiceMic");
  const labels = {
    idle: ["Tap Mav to talk", "Talk", "mic"],
    listening: ["Listening…", "Done talking", "square"],
    thinking: ["Thinking…", "Stop", "square"],
    speaking: [voicePref.barge ? "Talk to cut in" : "Tap to interrupt", "Interrupt", "square"],
  };
  const [st, label, ico] = labels[phase] || labels.idle;
  setVoiceStatus(status || st);
  btn.setAttribute("aria-label", label);
  btn.title = label;
  if (btn.dataset.ico !== ico) {
    btn.dataset.ico = ico;
    btn.innerHTML = phase === "listening" ? `<span class="voice-bars" aria-hidden="true"><i></i><i></i><i></i><i></i></span>` : I(ico);
  }
  $("#voiceStage").setAttribute("aria-label", label);
}
function setVoiceStatus(text) {
  const s = $("#voiceStatus");
  if (s && s.textContent !== text) s.textContent = text;
}
function voiceFace(mood) {
  const el = voiceEl();
  if (!el) return;
  el.dataset.mood = mood;
  clearTimeout(VOICE.moodTimer);
  VOICE.moodTimer = setTimeout(() => (el.dataset.mood = ""), 1600);
}
function showHeard(text, final) {
  const p = $("#voiceYou");
  if (!p) return;
  p.textContent = text;
  p.classList.toggle("is-interim", !final);
  p.hidden = !text;
}
/* The sentence being said, its words lighting up as they are spoken
   (`secs`: how long saying it takes). */
function showSaying(text, secs = 0) {
  const p = $("#voiceSaid");
  if (!p) return;
  if (!text) {
    p.textContent = "";
    return;
  }
  p.classList.remove("is-new");
  void p.offsetWidth; // restart the fade for each sentence
  const words = text.split(/(\s+)/);
  const total = Math.max(1, text.length);
  let at = 0;
  p.innerHTML = words.map((w) => {
    const start = at;
    at += w.length;
    if (!w.trim()) return w;
    return `<span class="w" style="--d:${((start / total) * secs).toFixed(2)}s">${esc(w)}</span>`;
  }).join("");
  p.classList.add("is-new");
}

/* Sound needs a tap to start on phones (and in Chrome): each tap counts. */
function unlockVoiceAudio() {
  const ctx = voiceAudio();
  if (ctx && ctx.state === "suspended") ctx.resume().catch(() => {});
  if (VOICE.unlocked) return;
  try {
    if ("speechSynthesis" in window) {
      const u = new SpeechSynthesisUtterance(" ");
      u.volume = 0;
      speechSynthesis.speak(u);
      VOICE.unlocked = true;
    }
  } catch (_) {}
}

/* `tap: false`: opened without a tap (the app's shortcut), so Mav waits
   for one before it speaks or listens. */
async function openVoice({ tap = true } = {}) {
  if (VOICE.open) return;
  const el = voiceEl();
  if (!el) return;
  stopReadAloud();
  VOICE.open = true;
  VOICE.closing = false;
  VOICE.lastFocus = document.activeElement;
  VOICE.serverVoiceDown = false;
  VOICE.serverEarsDown = false;
  VOICE.preferServerEars = false;
  VOICE.noSpeech = 0;
  VOICE.helpers = [];
  VOICE.cut = "";
  VOICE.callAt = Date.now();
  clearInterval(VOICE.clock);
  VOICE.clock = setInterval(callClock, 1000);
  callClock();
  setMuted(false, true);
  renderHelpers();
  if (!$("#voiceMav")) $("#voiceStage").innerHTML = voiceMarkup();
  el.hidden = false;
  el.classList.remove("is-leaving");
  document.body.classList.add("is-voice");
  $("#voiceChat").textContent = state.chat.id ? (state.chat.title || "This chat") : "A new chat";
  setVoicePhase("idle");
  if (tap) unlockVoiceAudio();
  startVoiceFace();
  $("#voiceStage").focus({ preventScroll: true });
  // Does the server speak, or listen? Asked before the first word.
  // ?warm: Piper loads the voice now, while Mav says hello (and is got
  // ready for this language if it is not yet).
  await voiceBoot(`voice?warm=${encodeURIComponent(voiceLang())}`);
  showVoicePrep();
  makeFillers();
  startCallBeat();
  if (!tap || !VOICE.open) return;
  if (!VOICE.greeted) {
    VOICE.greeted = true;
    VOICE.turn += 1;
    sayLine(voiceWords("hello"));
  } else startListening();
}
function closeVoice() {
  if (!VOICE.open) return;
  endCall();
  VOICE.open = false;
  abortListening();
  stopSpeaking();
  stopBargeWatch();
  clearTimeout(VOICE.dog);
  clearTimeout(VOICE.fillerDog);
  clearInterval(VOICE.clock);
  if (VOICE.mic) {
    VOICE.mic.getTracks().forEach((t) => t.stop());
    VOICE.mic = null;
    VOICE.micAnalyser = null;
  }
  const el = voiceEl();
  document.body.classList.remove("is-voice");
  $("#voiceForm").hidden = true;
  $("#voicePanel").hidden = true;
  const done = () => {
    el.hidden = true;
    el.classList.remove("is-leaving");
    cancelAnimationFrame(VOICE.raf);
    VOICE.raf = 0;
  };
  if (REDUCED_MOTION.matches) done();
  else {
    el.classList.add("is-leaving");
    setTimeout(done, 260);
  }
  const back = VOICE.lastFocus && document.contains(VOICE.lastFocus) ? VOICE.lastFocus : $("#chatInput");
  if (back && back.focus) back.focus({ preventScroll: true });
}
function openVoiceTyping() {
  const f = $("#voiceForm");
  f.hidden = false;
  $("#voiceInput").focus();
}

/* ---------------------------------------------------------- the face, alive */
function mouthPath(o) {
  const x0 = 32.6;
  const x1 = 43.4;
  const y = 41.2;
  const cx = (x0 + x1) / 2;
  const top = y - 0.6 - o * 1.6; // the upper lip lifts a little
  const bot = y + 1.8 + o * 7.4; // the jaw drops
  const w = o * 0.9; // and the corners draw in
  return `M${(x0 + w).toFixed(2)} ${y}Q${cx} ${top.toFixed(2)} ${(x1 - w).toFixed(2)} ${y}Q${cx} ${bot.toFixed(2)} ${(x0 + w).toFixed(2)} ${y}Z`;
}
function startVoiceFace() {
  if (VOICE.raf) return;
  const body = $("#vmBody");
  const eye = $("#vmEye");
  const lid = $("#vmLid");
  const pupil = $("#vmPupil");
  const mouth = $("#vmMouth");
  const clip = $("#vmMouthClipPath");
  const tongue = $("#vmTongue");
  const el = voiceEl();
  const td = new Uint8Array(VOICE.analyser ? VOICE.analyser.fftSize : 512);
  const frame = (now) => {
    VOICE.raf = requestAnimationFrame(frame);
    const t = now / 1000;
    const reduce = REDUCED_MOTION.matches;
    const phase = VOICE.phase;
    // The mouth: the voice's own loudness when the server speaks; a lively
    // syllable rhythm, kicked at each word, with the browser's voice.
    let open = 0;
    if (VOICE.source && VOICE.analyser) {
      VOICE.analyser.getByteTimeDomainData(td);
      let sum = 0;
      for (let i = 0; i < td.length; i++) {
        const v = (td[i] - 128) / 128;
        sum += v * v;
      }
      open = Math.min(1, Math.sqrt(sum / td.length) * 5.5);
    } else if (VOICE.talking) {
      const syl = Math.abs(Math.sin(t * Math.PI * 2 * 3.6)) * (0.55 + 0.45 * Math.sin(t * Math.PI * 2 * 0.9 + 1));
      open = Math.min(1, 0.18 + syl * 0.62 + VOICE.kick * 0.35);
    }
    VOICE.kick *= 0.86;
    VOICE.mouth += (open - VOICE.mouth) * (open > VOICE.mouth ? 0.55 : 0.22);
    // What it hears.
    let lvl = VOICE.micAnalyser && phase === "listening" ? Math.min(1, micLevel() * 6) : 0;
    if (phase === "listening" && !VOICE.micAnalyser) lvl = VOICE.level * (0.6 + 0.4 * Math.abs(Math.sin(t * 6)));
    VOICE.level *= 0.93;
    VOICE.lvl += (lvl - VOICE.lvl) * 0.25;
    // Where it looks.
    if (now > VOICE.lookAt) {
      VOICE.lookAt = now + 900 + Math.random() * 2200;
      const r = () => Math.random() * 2 - 1;
      VOICE.lookTo =
        phase === "thinking" ? { x: -0.55 + r() * 0.25, y: -0.75 + r() * 0.15 }
          : phase === "listening" ? { x: r() * 0.12, y: 0.25 + r() * 0.08 }
            : phase === "speaking" ? { x: -0.15 + r() * 0.3, y: 0.1 + r() * 0.15 }
              : { x: r() * 0.6, y: r() * 0.4 };
    }
    VOICE.look.x += (VOICE.lookTo.x - VOICE.look.x) * 0.1;
    VOICE.look.y += (VOICE.lookTo.y - VOICE.look.y) * 0.1;
    // Blinks, now and then twice.
    if (now > VOICE.blinkAt) {
      VOICE.blinkStart = now;
      VOICE.blinkAt = now + (Math.random() < 0.2 ? 280 : 2200 + Math.random() * 3600);
    }
    const bt = (now - VOICE.blinkStart) / 160;
    let l = bt >= 0 && bt < 1 ? 1 - Math.sin(bt * Math.PI) * 0.94 : 1;
    if (phase === "listening") l *= 1.06;
    if (el.dataset.mood === "oops") l *= 0.55;
    // The body: breathes; leans in to listen; bounces and sways as it talks.
    const breathe = reduce ? 0 : Math.sin(t * 1.7) * 0.014;
    const m = VOICE.mouth;
    const bob = reduce ? 0 : phase === "speaking" ? -m * 2.4 : phase === "listening" ? -VOICE.lvl * 1.4 : Math.sin(t * 1.7) * 0.5;
    const rot = reduce ? 0 : phase === "speaking" ? Math.sin(t * 2.3) * 2.4 : phase === "thinking" ? Math.sin(t * 0.8) * 4 : Math.sin(t * 0.6) * 0.8;
    const sx = 1 + breathe + m * 0.035 + (phase === "listening" ? VOICE.lvl * 0.025 : 0);
    const sy = 1 - breathe * 0.6 - m * 0.022 + (phase === "listening" ? VOICE.lvl * 0.03 : 0);
    body.setAttribute("transform",
      `translate(0 ${bob.toFixed(2)}) rotate(${rot.toFixed(2)} 32 54) translate(32 54) scale(${sx.toFixed(4)} ${sy.toFixed(4)}) translate(-32 -54)`);
    eye.setAttribute("transform", `translate(${(VOICE.look.x * 5.5).toFixed(2)} ${(VOICE.look.y * 4.5).toFixed(2)})`);
    lid.setAttribute("transform", `translate(41 26.5) scale(1 ${l.toFixed(3)}) translate(-41 -26.5)`);
    pupil.setAttribute("transform", `translate(${(VOICE.look.x * 1.7).toFixed(2)} ${(VOICE.look.y * 1.5).toFixed(2)})`);
    const d = mouthPath(m);
    mouth.setAttribute("d", d);
    clip.setAttribute("d", d);
    tongue.setAttribute("cy", (41.2 + 1.8 + m * 7.4 - 1.2).toFixed(2));
    tongue.style.opacity = m > 0.3 ? "1" : "0";
    el.style.setProperty("--lvl", VOICE.lvl.toFixed(3));
    el.style.setProperty("--talk", m.toFixed(3));
    drawWave(t, phase, m, VOICE.lvl, reduce);
  };
  sizeWave();
  VOICE.raf = requestAnimationFrame(frame);
}

/* ---------------------------------------------------------- the wave around Mav */
/* A ring of bars around Mav that moves with the sound: Mav's own voice as
   it speaks, yours as it listens; a turning arc while it thinks; a slow
   breath when nobody talks. */
const WAVE = { g: null, w: 0, h: 0, dpr: 1, bins: null, bars: new Float32Array(64), spin: 0, color: "#ff6a3d" };
function sizeWave() {
  const c = $("#voiceWave");
  if (!c) return;
  const r = c.getBoundingClientRect();
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  c.width = Math.max(1, Math.round(r.width * dpr));
  c.height = Math.max(1, Math.round(r.height * dpr));
  WAVE.g = c.getContext("2d");
  WAVE.w = c.width;
  WAVE.h = c.height;
  WAVE.dpr = dpr;
  WAVE.color = (getComputedStyle(voiceEl()).getPropertyValue("--accent") || "").trim() || "#ff6a3d";
}
window.addEventListener("resize", () => VOICE.open && sizeWave());
function drawWave(t, phase, talk, lvl, reduce) {
  const g = WAVE.g;
  if (!g || !WAVE.w) return;
  const { w, h, dpr } = WAVE;
  g.clearRect(0, 0, w, h);
  const cx = w / 2;
  const cy = h / 2;
  const R = Math.min(w, h) * 0.345;
  const N = WAVE.bars.length;
  let src = null;
  if (phase === "speaking" && VOICE.source && VOICE.analyser) src = VOICE.analyser;
  else if (phase === "listening" && VOICE.micAnalyser) src = VOICE.micAnalyser;
  if (src) {
    if (!WAVE.bins || WAVE.bins.length !== src.frequencyBinCount) WAVE.bins = new Uint8Array(src.frequencyBinCount);
    src.getByteFrequencyData(WAVE.bins);
  }
  const span = WAVE.bins ? Math.min(WAVE.bins.length - 3, 56) : 0;
  for (let i = 0; i < N; i++) {
    const half = i < N / 2 ? i : N - 1 - i; // mirrored: low notes at the top and bottom
    let v;
    if (src) v = (WAVE.bins[2 + Math.floor((half / (N / 2)) * span)] / 255) ** 1.4;
    else if (phase === "speaking") v = talk * (0.55 + 0.45 * Math.sin(t * 9 + i * 0.8));
    else if (phase === "listening") v = lvl * (0.55 + 0.45 * Math.sin(t * 7 + i * 1.1)) + 0.05;
    else v = reduce ? 0.05 : 0.05 + 0.035 * Math.sin(t * 1.6 + i * 0.4);
    const b = WAVE.bars[i];
    WAVE.bars[i] = b + (v - b) * (v > b ? 0.45 : 0.1);
  }
  g.lineCap = "round";
  g.strokeStyle = WAVE.color;
  g.lineWidth = 2.6 * dpr;
  for (let i = 0; i < N; i++) {
    const a = (i / N) * Math.PI * 2 - Math.PI / 2;
    const v = WAVE.bars[i];
    const r0 = R * 1.0;
    const r1 = r0 + R * (0.03 + v * 0.27);
    g.globalAlpha = 0.18 + Math.min(1, v * 1.6) * 0.72;
    g.beginPath();
    g.moveTo(cx + Math.cos(a) * r0, cy + Math.sin(a) * r0);
    g.lineTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
    g.stroke();
  }
  if (phase === "thinking") {
    WAVE.spin += reduce ? 0 : 0.045;
    g.lineWidth = 3.2 * dpr;
    for (let k = 0; k < 14; k++) {
      const a0 = WAVE.spin + k * 0.09;
      g.globalAlpha = (k / 14) * 0.9;
      g.beginPath();
      g.arc(cx, cy, R * 0.9, a0, a0 + 0.08);
      g.stroke();
    }
  }
  g.globalAlpha = 1;
}

/* ---------------------------------------------------------- the voice picker */
function renderVoicePanel() {
  const sel = $("#voiceChoice");
  const lang = voiceLang().split("-")[0].toLowerCase();
  const all = browserVoices()
    .filter((v) => String(v.lang || "").toLowerCase().startsWith(lang))
    .sort((a, b) => voiceScore(b, voiceLang()) - voiceScore(a, voiceLang()));
  const auto = chooseVoice();
  const opts = [];
  const server = serverSpeaksHere();
  if (server)
    opts.push(`<option value="server">Mav's voice (${esc(VOICE.server.voice || "voice server")}${VOICE.server.engine === "piper" ? ", Piper" : ""})</option>`);
  opts.push(`<option value="">Automatic${auto && !server ? `: ${esc(auto.name)}` : ""}</option>`);
  all.forEach((v) => {
    const g = voiceGender(v);
    opts.push(`<option value="${esc(v.voiceURI)}">${esc(v.name)}${g ? ` · ${g === "man" ? "man's voice" : "woman's voice"}` : ""}</option>`);
  });
  if (server) opts.push(`<option value="browser">This browser's voice, automatic</option>`);
  sel.innerHTML = opts.join("");
  sel.value = voicePref.voice;
  if (sel.value !== voicePref.voice) sel.value = "";
  $("#voiceRate").value = String(voicePref.rate);
  $("#voiceRateOut").textContent = `${voicePref.rate.toFixed(2)}×`;
  setSwitch($("#voiceHandsSwitch"), voicePref.hands);
  setSwitch($("#voiceBargeSwitch"), voicePref.barge);
  $("#voiceNone").hidden = !!(all.length || server);
}

/* ---------------------------------------------------------- Settings → Mav's voice (the owner's) */
const voiceServer = {
  presets: {},
  keySet: false,
  engine: "browser", // what is saved: who speaks
  view: "browser", // the panel shown
  piper: null, // GET voice/piper
  lang: "", // the language whose Piper voices are listed
  all: false, // every voice of it, not only the suggested ones
  poll: 0,
  sig: undefined, // what was installed at the last look
};
// "Hear it" in each language Piper speaks well.
const VOICE_SAMPLE = {
  fr: "Bonjour, je suis Mav. Voilà ma voix.",
  en: "Hi, I'm Mav. This is how I sound.",
  es: "Hola, soy Mav. Así suena mi voz.",
  de: "Hallo, ich bin Mav. So klingt meine Stimme.",
  it: "Ciao, sono Mav. Questa è la mia voce.",
  pt: "Olá, eu sou o Mav. Esta é a minha voz.",
  nl: "Hallo, ik ben Mav. Zo klinkt mijn stem.",
};
/* What the app keeps of GET /api/voice: who speaks, in which languages,
   and how far Mav is in getting Piper ready. */
function serverVoiceFrom(st) {
  const fam = voiceLang().split("-")[0].toLowerCase();
  return {
    speaks: !!st.speaks,
    listens: !!st.listens,
    engine: st.engine || "",
    langs: Array.isArray(st.langs) ? st.langs : null,
    voice: (st.voices && st.voices[fam]) || st.voice || "",
    preparing: st.preparing || null,
  };
}
/* Piper is being got ready for this language: Mav's words are written on
   screen meanwhile, never said with the browser's voice. */
function voicePreparing() {
  const p = VOICE.server.preparing;
  return LIVE && VOICE.server.engine === "piper" && !serverSpeaksHere() && !!p &&
    ["installing", "downloading", "idle"].includes(p.state);
}
function voicePrepText(p) {
  if (!p) return "";
  if (p.state === "downloading" && p.total) return `${voiceWords("prep")}… ${Math.round((p.done / p.total) * 100)} %`;
  return `${voiceWords("prep")}…`;
}
/* At start (and on the voice screen): who speaks; Piper is got ready for
   this language if it is not yet. */
async function voiceBoot(path = "voice") {
  if (!LIVE) return;
  try {
    const s = await api.get(`${path}${path.includes("?") ? "&" : "?"}lang=${encodeURIComponent(voiceLang())}`,
      { retries: 0, timeout: 6000 });
    VOICE.server = serverVoiceFrom(s.status || s);
  } catch (_) {
    return;
  }
  if (voicePreparing()) followVoicePrep();
}
/* Every few seconds while Piper is got ready: the progress on the voice
   screen, then its voice as soon as it can speak. */
function followVoicePrep() {
  clearTimeout(VOICE.prepDog);
  VOICE.prepDog = setTimeout(async () => {
    try {
      const s = await api.get(`voice?lang=${encodeURIComponent(voiceLang())}`, { retries: 0, timeout: 6000 });
      VOICE.server = serverVoiceFrom(s.status || s);
    } catch (_) {}
    const p = VOICE.server.preparing;
    showVoicePrep();
    if (voicePreparing()) return followVoicePrep();
    if (serverSpeaksHere()) {
      VOICE.serverVoiceDown = false;
      if (VOICE.open) {
        makeFillers();
        toast("Mav's voice is ready.");
      }
    } else if (p && p.state === "failed" && VOICE.open) {
      toast(`${p.error || "Piper could not be set up"}${p.hint ? ` ${p.hint}` : ""} Mav uses the browser's voice for now.`,
        { error: true });
    }
  }, VOICE.open ? 1500 : 5000);
}
function showVoicePrep() {
  const el = $("#voicePrep");
  if (!el) return;
  const on = VOICE.open && voicePreparing();
  el.hidden = !on;
  if (!on) return;
  const p = VOICE.server.preparing;
  el.querySelector("span").textContent = voicePrepText(p);
  const pct = p.state === "downloading" && p.total ? Math.round((p.done / p.total) * 100) : -1;
  el.style.setProperty("--pct", pct < 0 ? "30%" : `${pct}%`);
  el.classList.toggle("is-busy", pct < 0);
}
async function loadVoiceServer() {
  if (!LIVE) return;
  let v;
  try {
    v = await api.get("voice");
  } catch (_) {
    return;
  }
  if (!v.presets) return; // a member: the owner sets it up
  voiceServer.presets = v.presets;
  voiceServer.keySet = !!v.has_key;
  voiceServer.engine = v.engine || "browser";
  voiceServer.view = voiceServer.engine;
  $("#voiceServerRow").hidden = false;
  $("#voiceBase").value = v.base_url || "";
  $("#voiceModel").value = v.speech_model || "";
  $("#voiceName").value = v.voice || "";
  $("#voiceEars").value = v.transcribe_model || "";
  $("#voiceKey").value = "";
  $("#voiceKey").placeholder = v.has_key ? "Saved (leave empty to keep it)"
    : v.uses_provider_key ? "Uses your OpenAI key" : "Key, if the server needs one";
  voiceNamesFor(v.base_url);
  voiceServer.server = v;
  VOICE.server = serverVoiceFrom(v.status || v);
  showVoiceEngine();
}
function showVoiceEngine() {
  const view = voiceServer.view;
  $$("#voiceEngine [data-voice-engine]").forEach((b) =>
    b.setAttribute("aria-pressed", String(b.dataset.voiceEngine === view)));
  $("#piperPanel").hidden = view !== "piper";
  $("#voiceServerPanel").hidden = view !== "server";
  voiceEngineText();
  if (view === "piper") loadPiper();
  else clearTimeout(voiceServer.poll);
}
function voiceEngineText() {
  const v = voiceServer.server || {};
  const out = $("#voiceServerText");
  if (voiceServer.view === "browser") {
    out.textContent = "Mav speaks with this browser's voice: a man's voice when the device has one. "
      + "Each device picks its own, in the talk screen.";
  } else if (voiceServer.view === "piper") {
    const p = v.piper || {};
    const said = Object.entries(p.voices || {}).map(([f, n]) => `${n} in ${voiceLangName(f)}`);
    out.textContent = voiceServer.engine === "piper" && p.ready && said.length
      ? `Piper speaks on this computer, offline: ${said.join(", ")}.`
      : "A natural voice made on this computer: offline, free, quick even on a Raspberry Pi. Install Piper, then download a voice.";
  } else {
    out.textContent = v.speaks && voiceServer.engine === "server" || v.listens
      ? `On: ${[voiceServer.engine === "server" && v.speaks && `Mav speaks with “${v.voice}”`,
        v.listens && "it understands every browser"].filter(Boolean).join(", and ")}.`
      : "OpenAI, or a server on this machine (Kokoro, Speaches). A transcription model also lets every browser be understood, whoever speaks.";
  }
}
function voiceLangName(fam) {
  const p = voiceServer.piper;
  const name = (p && p.languages && p.languages[fam]) || fam;
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(fam) || name;
  } catch (_) {
    return name;
  }
}
async function setVoiceEngine(engine) {
  if (!needLive()) return;
  voiceServer.view = engine;
  showVoiceEngine();
  // A voice server needs its settings first: Save chooses it.
  if (engine === "server" && !(voiceServer.server && voiceServer.server.base_url && voiceServer.server.speech_model)) return;
  try {
    const r = await api.post("voice/save", { engine });
    voiceServer.engine = r.engine;
    voiceServer.server = r;
    VOICE.server = serverVoiceFrom(r.status || (await api.get("voice")).status || r);
    voiceEngineText();
  } catch (e) {
    toast(e.message, { error: true });
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-voice-engine]");
  if (b) setVoiceEngine(b.dataset.voiceEngine);
});
function voiceNamesFor(base) {
  const p = Object.values(voiceServer.presets).find((x) => x.base_url === base) || voiceServer.presets.openai;
  $("#voiceNames").innerHTML = ((p && p.voices) || []).map((n) => `<option value="${esc(n)}"></option>`).join("");
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-voice-preset]");
  if (!b) return;
  const p = voiceServer.presets[b.dataset.voicePreset];
  $("#voiceBase").value = p ? p.base_url : "";
  $("#voiceModel").value = p ? p.speech_model : "";
  $("#voiceName").value = p ? p.voice : "";
  $("#voiceEars").value = p ? p.transcribe_model : "";
  voiceNamesFor($("#voiceBase").value);
});
async function saveVoiceServer() {
  const body = {
    base_url: $("#voiceBase").value.trim(),
    speech_model: $("#voiceModel").value.trim(),
    voice: $("#voiceName").value.trim(),
    transcribe_model: $("#voiceEars").value.trim(),
  };
  // A voice model: the server speaks. Only a transcription model: who
  // speaks stays as it was (Piper can speak while the server listens).
  body.engine = body.base_url && body.speech_model ? "server"
    : voiceServer.engine === "server" ? "browser" : voiceServer.engine;
  const key = $("#voiceKey").value.trim();
  if (key) body.api_key = key;
  if (!body.base_url) body.api_key = ""; // no server: no key kept for it
  const r = await api.post("voice/save", body);
  toast(r.engine === "server" && r.speaks ? "Voice server saved."
    : r.listens ? "Saved: the server writes down what you say."
    : "No voice server: Mav uses the browser's voice.");
  loadVoiceServer();
  return r;
}
$("#voiceServerSave").addEventListener("click", async () => {
  if (!needLive()) return;
  try {
    await saveVoiceServer();
  } catch (e) {
    toast(e.message, { error: true });
  }
});
$("#voiceServerTest").addEventListener("click", async () => {
  if (!needLive()) return;
  try {
    const r = await saveVoiceServer();
    if (!r.speaks || r.engine !== "server") return toast("Give a voice model and a voice first.");
    VOICE.serverVoiceDown = false;
    const audio = await fetchSpeech(voiceWords("test"));
    if (!audio) return;
    VOICE.serverVoiceDown = false;
    playBuffer(audio, {});
  } catch (e) {
    toast(e.message, { error: true });
  }
});

/* ---------------------------------------------------------- Settings → Piper */
async function loadPiper() {
  clearTimeout(voiceServer.poll);
  let st;
  try {
    st = await api.get("voice/piper", { retries: 0, timeout: 15000 });
  } catch (e) {
    $("#piperRun").dataset.state = "err";
    $("#piperRunTitle").textContent = "Piper's state could not be read.";
    $("#piperRunText").textContent = e.message || "";
    return;
  }
  voiceServer.piper = st;
  renderPiper();
  const busy = st.install.state === "running" || st.catalog_loading ||
    Object.values(st.downloads || {}).some((d) => d.state === "running");
  // A voice arrived or left, or Piper did: who speaks may have changed.
  const sig = `${(st.runtime || {}).kind}|${(st.installed || []).map((v) => v.key).join()}|${JSON.stringify(st.keys || {})}`;
  if (voiceServer.sig !== undefined && sig !== voiceServer.sig) refreshVoiceStatus();
  voiceServer.sig = sig;
  const shown = !$("#piperPanel").hidden && $("#piperPanel").offsetParent !== null;
  if (busy && shown) voiceServer.poll = setTimeout(loadPiper, 1000);
}
async function refreshVoiceStatus() {
  try {
    const v = await api.get("voice", { retries: 0 });
    voiceServer.server = v;
    voiceServer.engine = v.engine || voiceServer.engine;
    VOICE.server = serverVoiceFrom(v.status || v);
    voiceEngineText();
  } catch (_) {}
}
function piperSize(n) {
  return n >= 1e6 ? `${Math.round(n / 1e6)} MB` : n ? `${Math.max(1, Math.round(n / 1e3))} kB` : "";
}
const PIPER_FROM = {
  env: "MAV_PIPER_PYTHON",
  mav: "installed by Mav",
  self: "in Mav's own Python",
  command: "the piper command",
};
function renderPiper() {
  const st = voiceServer.piper;
  if (!st) return;
  const rt = st.runtime || {};
  const ins = st.install || {};
  const run = $("#piperRun");
  if (ins.state === "running") {
    run.dataset.state = "busy";
    $("#piperRunTitle").textContent = "Installing Piper…";
    $("#piperRunText").textContent = "A few minutes, about 300 MB on the disk: onnxruntime is the big part.";
  } else if (rt.kind) {
    run.dataset.state = "ok";
    $("#piperRunTitle").textContent = `Piper${rt.version ? ` ${rt.version}` : ""} is ready`;
    $("#piperRunText").textContent = `${PIPER_FROM[rt.source] || "found"}${rt.kind === "command" ? ", run once per sentence" : ""}: ${rt.where || ""}`;
  } else if (ins.state === "error") {
    run.dataset.state = "err";
    $("#piperRunTitle").textContent = ins.error || "Piper could not be installed.";
    $("#piperRunText").textContent = ins.hint || "The last lines are below.";
  } else {
    run.dataset.state = "off";
    $("#piperRunTitle").textContent = "Piper isn't installed yet";
    $("#piperRunText").textContent = "Install it here, in Mav's folder (a few minutes), or yourself: pipx install piper-tts.";
  }
  const inst = $("#piperInstall");
  inst.hidden = !!rt.kind || ins.state === "running";
  inst.textContent = ins.state === "error" ? "Try again" : "Install Piper";
  const log = $("#piperLog");
  const lines = ins.log || [];
  log.hidden = !lines.length || !(ins.state === "running" || ins.state === "error");
  log.textContent = lines.join("\n");
  log.scrollTop = log.scrollHeight;

  // The languages there are voices for, the device's first.
  const fams = {};
  (st.catalog || []).forEach((v) => (fams[v.family] = fams[v.family] || v.language || v.family));
  (st.installed || []).forEach((v) => (fams[v.family] = fams[v.family] || v.family));
  const mine = voiceLang().split("-")[0].toLowerCase();
  if (!fams[voiceServer.lang]) voiceServer.lang = fams[mine] ? mine : fams.en ? "en" : Object.keys(fams)[0] || "";
  const known = st.languages || {};
  const order = Object.keys(fams).sort((a, b) =>
    (a === mine ? -1 : b === mine ? 1 : 0) || (known[a] ? 0 : 1) - (known[b] ? 0 : 1) || String(fams[a]).localeCompare(String(fams[b])));
  const sel = $("#piperLang");
  const have = new Set((st.installed || []).map((v) => v.family));
  sel.innerHTML = order.map((f) => `<option value="${esc(f)}">${esc(String(fams[f]).replace(/^./, (c) => c.toUpperCase()))}${have.has(f) ? " ✓" : ""}</option>`).join("");
  sel.value = voiceServer.lang;
  renderPiperVoices();

  const notes = [`Voices are kept in ${st.dir}; one you copy there (.onnx and .onnx.json) shows up too.`];
  if (st.catalog_source === "builtin") notes.unshift(`${st.catalog_error || "The Piper voice list is not here yet."} Here is Mav's short list.`);
  $("#piperFoot").textContent = notes.join(" ");
}
function renderPiperVoices() {
  const st = voiceServer.piper;
  const fam = voiceServer.lang;
  const mine = new Map((st.installed || []).filter((v) => v.family === fam).map((v) => [v.key, { ...v, installed: true }]));
  const rows = [];
  const seen = new Set();
  (st.catalog || []).filter((v) => v.family === fam).forEach((v) => {
    rows.push(mine.get(v.key) ? { ...v, ...mine.get(v.key) } : v);
    seen.add(v.key);
  });
  mine.forEach((v, k) => { if (!seen.has(k)) rows.unshift(v); }); // copied by hand
  const short = (v) => v.installed || v.man || st.suggested[fam] === v.key || (st.downloads[v.key] || {}).state === "running";
  const shown = voiceServer.all ? rows : rows.filter(short);
  const hidden = rows.length - shown.length;
  const list = $("#piperVoices");
  list.innerHTML = shown.length ? shown.map((v) => piperRow(v, st)).join("")
    : `<li class="piper-empty">No voice yet in this language.${hidden ? "" : " Pick another one."}</li>`;
  list.querySelectorAll("[data-pct]").forEach((el) => el.style.setProperty("--pct", `${el.dataset.pct}%`));
  const more = $("#piperMore");
  more.hidden = !hidden && !voiceServer.all;
  more.textContent = voiceServer.all ? "Fewer voices" : `More voices (${hidden})`;
  $("#piperTest").disabled = !mine.size;
}
function piperRow(v, st) {
  const dl = (st.downloads || {})[v.key];
  const used = (st.keys || {})[v.family] === v.key;
  const k = esc(v.key);
  const tags = [];
  if (v.man) tags.push(`<span class="badge">Man's voice</span>`);
  if (st.suggested[v.family] === v.key) tags.push(`<span class="badge ok">Suggested</span>`);
  const meta = [v.country, String(v.quality || "").replace("_", " "), piperSize(v.size)].filter(Boolean).join(" · ");
  let act;
  let extra = "";
  if (v.installed) {
    act = used
      ? `<span class="badge ok piper-used">${icon("check")}Speaks ${esc(voiceLangName(v.family))}</span>`
      : `<button type="button" class="btn btn-ghost btn-sm" data-piper-use="${k}">Use</button>`;
    act += `<button type="button" class="btn btn-ghost btn-sm piper-remove" data-piper-remove="${k}" aria-label="Remove ${esc(v.name)}" title="Remove">${icon("trash")}</button>`;
    if (v.speakers && v.speakers.length) {
      const chosen = ((st.chosen || {})[v.family] || {});
      const cur = chosen.key === v.key && chosen.speaker ? chosen.speaker : v.man_speaker || v.speakers[0];
      extra = `<label class="piper-speaker">Speaker<select class="num-input" data-piper-speaker="${k}">${v.speakers.map((n) =>
        `<option value="${esc(n)}"${n === cur ? " selected" : ""}>${esc(String(n).replace(/_/g, " "))}${n === v.man_speaker ? " (man)" : ""}</option>`).join("")}</select></label>`;
    }
  } else if (dl && dl.state === "running") {
    const pct = dl.total ? Math.min(100, Math.round((dl.done / dl.total) * 100)) : 0;
    act = `<span class="piper-progress" role="progressbar" aria-label="Downloading ${esc(v.name)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" data-pct="${pct}"><i></i></span>`
      + `<span class="piper-pct">${dl.total ? `${pct}%` : piperSize(dl.done)}</span>`
      + `<button type="button" class="btn btn-ghost btn-sm" data-piper-remove="${k}">Cancel</button>`;
  } else {
    act = `<button type="button" class="btn btn-ghost btn-sm" data-piper-get="${k}">${icon("download")}Download</button>`;
  }
  const err = dl && dl.state === "error" ? `<span class="piper-err">${esc(dl.error)}</span>` : "";
  return `<li class="piper-voice${v.installed ? " is-installed" : ""}${used ? " is-used" : ""}" data-key="${k}">
    <div class="piper-voice-main"><strong>${esc(v.name)}</strong><span class="piper-meta">${esc(meta)}</span>${tags.join("")}${err}</div>
    ${extra}<div class="piper-actions">${act}</div></li>`;
}
async function piperAct(path, body, done) {
  if (!needLive()) return;
  try {
    const r = await api.post(path, body);
    if (done) done(r);
  } catch (e) {
    toast(e.message, { error: true });
  }
  loadPiper();
}
$("#piperPanel").addEventListener("click", async (e) => {
  const get = e.target.closest("[data-piper-get]");
  const use = e.target.closest("[data-piper-use]");
  const rm = e.target.closest("[data-piper-remove]");
  if (get) {
    get.disabled = true;
    return piperAct("voice/piper/download", { key: get.dataset.piperGet });
  }
  if (use) {
    const key = use.dataset.piperUse;
    const spk = $(`[data-piper-speaker="${CSS.escape(key)}"]`);
    return piperAct("voice/piper/use", { key, lang: voiceServer.lang, speaker: spk ? spk.value : "" }, () => {
      voiceServer.engine = "piper";
      refreshVoiceStatus();
    });
  }
  if (rm) {
    const key = rm.dataset.piperRemove;
    const v = (voiceServer.piper.installed || []).find((x) => x.key === key);
    if (v && !(await confirmDialog("Remove this voice?", `${v.name} (${piperSize(v.size)}) leaves this computer. You can download it again.`, "Remove"))) return;
    return piperAct("voice/piper/remove", { key }, () => refreshVoiceStatus());
  }
});
$("#piperPanel").addEventListener("change", (e) => {
  const spk = e.target.closest("[data-piper-speaker]");
  if (spk) piperAct("voice/piper/use", { key: spk.dataset.piperSpeaker, lang: voiceServer.lang, speaker: spk.value },
    () => refreshVoiceStatus());
});
$("#piperLang").addEventListener("change", (e) => {
  voiceServer.lang = e.target.value;
  voiceServer.all = false;
  renderPiperVoices();
});
$("#piperMore").addEventListener("click", () => {
  voiceServer.all = !voiceServer.all;
  renderPiperVoices();
});
$("#piperInstall").addEventListener("click", () => piperAct("voice/piper/install", {}));
$("#piperTest").addEventListener("click", async () => {
  if (!needLive()) return;
  const fam = voiceServer.lang;
  if (voiceServer.engine !== "piper") await setVoiceEngine("piper");
  VOICE.serverVoiceDown = false;
  const audio = await fetchSpeech(VOICE_SAMPLE[fam] || VOICE_SAMPLE.en, fam);
  VOICE.serverVoiceDown = false;
  if (audio) playBuffer(audio, {});
});
$("#voiceFromSettings").addEventListener("click", () => {
  go("chat");
  openVoice();
});

/* ---------------------------------------------------------- wiring */
(() => {
  const el = voiceEl();
  if (!el) return;
  $("#chatVoice").addEventListener("click", () => openVoice());
  $("#voiceClose").addEventListener("click", () => closeVoice());
  $("#voiceHangup").addEventListener("click", () => closeVoice());
  $("#voiceMute").addEventListener("click", () => {
    unlockVoiceAudio();
    setMuted(!VOICE.muted);
  });
  $("#voiceHelpers").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-helper-stop]");
    if (!b || !state.chat.id) return;
    b.disabled = true;
    try {
      await api.post("helpers/stop", { session: state.chat.id, id: b.dataset.helperStop });
      const h = VOICE.helpers.find((x) => x.id === b.dataset.helperStop);
      if (h) h.state = "stopped";
      renderHelpers();
    } catch (err) {
      b.disabled = false;
      toast(err.message || "That helper could not be stopped.", { error: true });
    }
  });
  const act = () => {
    unlockVoiceAudio();
    if (VOICE.phase === "listening") stopListening();
    else if (VOICE.phase === "thinking" || VOICE.phase === "speaking") interruptVoice();
    else startListening();
  };
  $("#voiceStage").addEventListener("click", act);
  $("#voiceMic").addEventListener("click", act);
  $("#voiceType").addEventListener("click", () => {
    const f = $("#voiceForm");
    if (f.hidden) {
      abortListening();
      setVoicePhase("idle", "Type, and Mav answers out loud.");
      openVoiceTyping();
    } else f.hidden = true;
  });
  $("#voiceForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const t = $("#voiceInput").value.trim();
    if (!t) return;
    $("#voiceInput").value = "";
    stopSpeaking();
    abortListening();
    heardThis(t);
  });
  $("#voiceTune").addEventListener("click", () => {
    const p = $("#voicePanel");
    p.hidden = !p.hidden;
    if (!p.hidden) renderVoicePanel();
  });
  $("#voiceChoice").addEventListener("change", (e) => {
    store.set("mav-voice-name", e.target.value || null);
    store.set("mav-voice-v", e.target.value ? "2" : null);
    VOICE.serverVoiceDown = false;
  });
  $("#voiceRate").addEventListener("input", (e) => {
    store.set("mav-voice-rate", e.target.value === "1" ? null : e.target.value);
    $("#voiceRateOut").textContent = `${Number(e.target.value).toFixed(2)}×`;
  });
  $("#voiceHandsSwitch").addEventListener("click", () => {
    store.set("mav-voice-hands", voicePref.hands ? "0" : null);
    setSwitch($("#voiceHandsSwitch"), voicePref.hands);
  });
  $("#voiceBargeSwitch").addEventListener("click", () => {
    store.set("mav-voice-barge", voicePref.barge ? "0" : null);
    setSwitch($("#voiceBargeSwitch"), voicePref.barge);
    if (!voicePref.barge) stopBargeWatch();
  });
  $("#voiceTest").addEventListener("click", () => {
    abortListening();
    stopSpeaking();
    VOICE.turn += 1;
    VOICE.closing = false;
    VOICE.raw = "";
    sayLine(voiceWords("test"));
  });
  el.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      if (!$("#voicePanel").hidden) $("#voicePanel").hidden = true;
      else closeVoice();
    } else if (e.key === " " && !e.target.closest("input, select, textarea, button")) {
      e.preventDefault();
      act();
    } else if (e.key === "Tab") {
      // Keep the focus inside the voice screen.
      const f = [...el.querySelectorAll("button, input, select, [tabindex]")].filter((x) => !x.disabled && x.offsetParent);
      if (!f.length) return;
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) {
        e.preventDefault();
        f[f.length - 1].focus();
      } else if (!e.shiftKey && i === f.length - 1) {
        e.preventDefault();
        f[0].focus();
      }
    }
  });
  // The phone locked, the tab hidden: stop listening; listen again on return.
  document.addEventListener("visibilitychange", () => {
    if (!VOICE.open) return;
    if (document.hidden) {
      if (VOICE.phase === "listening") {
        abortListening();
        setVoicePhase("idle");
      }
    } else if (VOICE.phase === "idle" && voicePref.hands) startListening();
  });
  if ("speechSynthesis" in window) {
    try {
      speechSynthesis.addEventListener("voiceschanged", () => {
        if (!$("#voicePanel").hidden) renderVoicePanel();
      });
    } catch (_) {}
  }
})();
