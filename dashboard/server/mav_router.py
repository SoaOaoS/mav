"""Which model answers: the fast one or the main one.

Most of what people ask an assistant is short ("what's the weather in Lyon
tomorrow?", "translate 'merci beaucoup' in Spanish"): a small, fast and
cheap model answers it as well as a large one, several times sooner. Real
work (an analysis, a plan, a long letter, a file to read) deserves the main
model. Mav decides per message, with rules a person can read, and says which
one answered and why.

It only routes when the owner turned it on (Settings → Usage → "Pick the
model for each message") and chose a fast model; a chat with its own model,
a routine, a background call or a helper with a fixed model is never
rerouted.

Stdlib only; no model call (deciding must cost nothing).
"""

from __future__ import annotations

import re

FAST, MAIN = "fast", "main"

# Words that announce real work, in the languages Mav speaks best.
WORK = re.compile(
    r"\b("
    # English
    r"analy[sz]e|analysis|compare|comparison|plan|strategy|itinerary|budget|"
    r"report|essay|letter|cover letter|proposal|draft|rewrite|summari[sz]e|"
    r"research|investigate|explain why|step by step|pros and cons|debug|code|"
    r"script|function|spreadsheet|table of|in detail|detailed|thorough|"
    # French
    r"analyse|analyser|compar\w*|planifi\w*|stratégie|itinéraire|rapport|"
    r"lettre|dissertation|rédige\w*|réécri\w*|résume\w*|recherche\w*|"
    r"explique pourquoi|étape par étape|avantages et inconvénients|tableau|"
    r"en détail|détaillé\w*|approfondi\w*|"
    # Spanish
    r"analiza\w*|compara\w*|planifica\w*|estrategia|informe|carta|redacta\w*|"
    r"resume\w*|investiga\w*|paso a paso|detallad\w*"
    r")\b",
    re.I,
)
URL = re.compile(r"https?://\S+", re.I)
CODE = re.compile(r"```|\bdef \w+\(|\bfunction \w+\(|[{};]\s*$", re.M)

SHORT = 220  # characters: a question that fits in a line or two
LONG = 600  # characters: past this, it is a brief, not a question


def choose(prompt: str, files: list | None = None, turns: int = 0) -> tuple[str, str]:
    """(FAST or MAIN, the reason in a few words) for one message.

    `turns`: how many answers the chat already has. A long conversation
    carries context a small model handles less well, so it goes to the main
    model past a few turns."""
    text = (prompt or "").strip()
    if files:
        return MAIN, "a file to read"
    if not text:
        return MAIN, "nothing to judge"
    if len(text) > LONG:
        return MAIN, "a long request"
    if CODE.search(text):
        return MAIN, "code"
    if URL.search(text):
        return MAIN, "a page to read"
    if WORK.search(text):
        return MAIN, "real work"
    if turns >= 6:
        return MAIN, "a long conversation"
    if text.count("\n") >= 4:
        return MAIN, "several parts"
    if len(text) <= SHORT:
        return FAST, "a short question"
    return MAIN, "a detailed question"


__all__ = ["FAST", "MAIN", "WORK", "SHORT", "LONG", "choose"]
