#!/usr/bin/env python3
"""Build the documentation: docs/content/*.md → docs/docs/*.html.

Docs as code, with no dependency (Python stdlib only):

  docs/content/nav.json      the chapters and the order of the pages
  docs/content/<slug>.md     one page: front matter (title, description,
                             old anchors it replaces) + Markdown
  docs/docs/docs.css|js      the look and the behaviour (written by hand)

It writes, all deterministic (run it twice: no diff):

  docs/docs/<slug>.html      the pages
  docs/docs/<slug>.md        the source of each page, served as is
  docs/docs/search.json      the search index (⌘K)
  docs/llms.txt              the index for language models (llmstxt.org)
  docs/llms-full.txt         every page in one Markdown file
  docs/docs.html             the old one-page docs: sends old links to their page

Markdown: the usual (headings, lists, tables, code, links, bold, italic,
inline code, raw HTML), plus callouts (> [!NOTE] / [!TIP] / [!WARNING] /
[!DANGER]) and three blocks:

  :::tabs install            :::steps                 :::endpoint POST /api/x member
  @tab Docker                ### First                Body of the card.
  ...                        ...                      :::
  @tab Installer             ### Second
  ...                        ...
  :::                        :::

    scripts/build-docs.py           build
    scripts/build-docs.py --check   fail if the built files are not up to date
"""

from __future__ import annotations

import html
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "content"
OUT = ROOT / "docs" / "docs"
SITE = "https://getmav.dev"
REPO = "https://github.com/SoaOaoS/mav"

CALLOUTS = {
    "NOTE": ("note", "Note"),
    "TIP": ("tip", "Astuce"),
    "WARNING": ("warning", "Attention"),
    "DANGER": ("danger", "Danger"),
}


# ------------------------------------------------------------------ helpers
def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"<[^>]+>", "", text).lower().replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "section"


def front_matter(raw: str) -> tuple[dict, str]:
    meta: dict = {}
    if raw.startswith("---\n"):
        end = raw.index("\n---\n", 4)
        for line in raw[4:end].splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        raw = raw[end + 5:]
    return meta, raw


def plain(md: str) -> str:
    """Markdown → plain text (search, llms)."""
    t = re.sub(r"```.*?```", " ", md, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"^:::.*$|^@tab .*$|^>\s*\[![A-Z]+\]", " ", t, flags=re.M)
    t = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", " ", t, flags=re.M)
    t = re.sub(r"[*_`>#|]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


# ------------------------------------------------------------- highlighting
def _spans(code: str, rules: list[tuple[str, str]]) -> str:
    """Colour `code` with (regex, class) rules; first match wins."""
    pattern = "|".join(f"(?P<g{i}>{rx})" for i, (rx, _) in enumerate(rules))
    out, pos = [], 0
    for m in re.finditer(pattern, code, re.M):
        out.append(html.escape(code[pos:m.start()]))
        cls = rules[int(m.lastgroup[1:])][1]
        out.append(f'<span class="tk-{cls}">{html.escape(m.group(0))}</span>')
        pos = m.end()
    out.append(html.escape(code[pos:]))
    return "".join(out)


def highlight(code: str, lang: str) -> str:
    lang = (lang or "").lower()
    if lang in ("bash", "sh", "shell", "console"):
        lines = []
        for line in code.split("\n"):
            if line.strip().startswith("#") or not line.strip():
                lines.append(_spans(line, [(r"#.*$", "com")]))
                continue
            body = _spans(line, [
                (r"\s#\s.*$", "com"),
                (r"\"[^\"]*\"|'[^']*'", "str"),
                (r"(?<![\w-])--?[a-zA-Z][\w-]*", "flag"),
                (r"^\s*[\w./-]+", "cmd"),
                (r"(?<=\|\s)[\w./-]+|(?<=&&\s)[\w./-]+", "cmd"),
                (r"\$[A-Z_][A-Z0-9_]*|\$\{[^}]+\}", "var"),
            ])
            lines.append(f'<span class="prompt" aria-hidden="true"></span>{body}')
        return "\n".join(lines)
    if lang == "json":
        return _spans(code, [
            (r"\"(?:[^\"\\]|\\.)*\"(?=\s*:)", "key"),
            (r"\"(?:[^\"\\]|\\.)*\"", "str"),
            (r"\b(?:true|false|null)\b", "kw"),
            (r"-?\b\d+(?:\.\d+)?\b", "num"),
        ])
    if lang in ("python", "py"):
        return _spans(code, [
            (r"#.*$", "com"),
            (r"\"\"\".*?\"\"\"|\"[^\"\n]*\"|'[^'\n]*'", "str"),
            (r"\b(?:def|return|import|from|for|in|if|else|with|as|class|None|True|False|print)\b", "kw"),
            (r"\b\d+\b", "num"),
        ])
    if lang in ("http", "sse"):
        return _spans(code, [
            (r"^(?:GET|POST|PUT|DELETE)\b", "kw"),
            (r"^(?:event|data|id):", "key"),
            (r"\"(?:[^\"\\]|\\.)*\"", "str"),
            (r"^:.*$", "com"),
        ])
    if lang in ("ini", "env", "dotenv"):
        return _spans(code, [(r"#.*$", "com"), (r"^[A-Z_][A-Z0-9_]*(?==)", "key"), (r"(?<==).*$", "str")])
    return html.escape(code)


# ------------------------------------------------------------------- inline
INLINE_HTML = re.compile(r"&lt;(/?)(kbd|br|span|abbr)((?:\s+[a-z-]+=&quot;[^&]*&quot;)*)\s*/?&gt;")


def inline(text: str, ctx: dict) -> str:
    codes: list[str] = []

    def keep_code(m):
        codes.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`]+)`", keep_code, text)
    text = html.escape(text, quote=True)
    # A few inline tags stay HTML (<kbd>…</kbd>, <br>).
    text = INLINE_HTML.sub(lambda m: f"<{m.group(1)}{m.group(2)}{html.unescape(m.group(3))}>", text)

    def link(m):
        label, href = m.group(1), html.unescape(m.group(2))
        href = ctx["link"](href)
        ext = href.startswith("http") and not href.startswith(SITE)
        attrs = ' rel="noopener" target="_blank" class="ext"' if ext else ""
        return f'<a href="{html.escape(href)}"{attrs}>{label}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"<em>\1</em>", text)
    text = text.replace(" -- ", " — ")
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


# -------------------------------------------------------------------- block
class Renderer:
    def __init__(self, ctx: dict):
        self.ctx = ctx
        self.toc: list[tuple[int, str, str]] = []
        self.ids: set[str] = set()
        self.h2 = 0

    def heading_id(self, text: str) -> tuple[str, str]:
        m = re.search(r"\s*\{#([a-z0-9-]+)\}\s*$", text)
        if m:
            hid, text = m.group(1), text[:m.start()]
        else:
            hid = slugify(text)
        base, n = hid, 2
        while hid in self.ids:
            hid, n = f"{base}-{n}", n + 1
        self.ids.add(hid)
        return hid, text

    def render(self, md: str) -> str:
        return self.blocks(md.replace("\r\n", "\n").split("\n"))

    def blocks(self, lines: list[str]) -> str:  # noqa: C901 — one pass, one place
        out: list[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            s = line.strip()
            if not s:
                i += 1
                continue
            # Fenced code.
            m = re.match(r"^(\s*)```([\w+-]*)\s*(.*)$", line)
            if m:
                lang, info = m.group(2), m.group(3)
                title = (re.search(r'title="([^"]+)"', info) or [None, ""])[1]
                body = []
                i += 1
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    body.append(lines[i][len(m.group(1)):] if lines[i].startswith(m.group(1)) else lines[i])
                    i += 1
                i += 1
                out.append(self.code("\n".join(body), lang, title))
                continue
            # Containers.
            m = re.match(r"^:::(\w+)\s*(.*)$", s)
            if m:
                depth, body = 1, []
                i += 1
                while i < len(lines):
                    t = lines[i].strip()
                    if re.match(r"^:::\w", t):
                        depth += 1
                    elif t == ":::":
                        depth -= 1
                        if not depth:
                            break
                    body.append(lines[i])
                    i += 1
                i += 1
                out.append(self.container(m.group(1), m.group(2), body))
                continue
            # Headings.
            m = re.match(r"^(#{2,4})\s+(.+)$", s)
            if m:
                level = len(m.group(1))
                hid, text = self.heading_id(m.group(2))
                inner = inline(text, self.ctx)
                if level <= 3:
                    self.toc.append((level, hid, html.unescape(re.sub(r"<[^>]+>", "", inner))))
                num = ""
                if level == 2:
                    self.h2 += 1
                    num = f'<span class="h-num" aria-hidden="true">{self.h2:02d}</span>'
                out.append(f'<h{level} id="{hid}">{num}<a class="h-anchor" href="#{hid}" aria-label="Lien vers cette section">'
                           f"{inner}</a></h{level}>")
                i += 1
                continue
            # Callout / quote.
            if s.startswith(">"):
                body = []
                while i < len(lines) and lines[i].strip().startswith(">"):
                    body.append(re.sub(r"^\s*>\s?", "", lines[i]))
                    i += 1
                m = re.match(r"^\[!(\w+)\]\s*(.*)$", body[0].strip()) if body else None
                if m and m.group(1).upper() in CALLOUTS:
                    cls, label = CALLOUTS[m.group(1).upper()]
                    title = m.group(2) or label
                    out.append(f'<aside class="callout callout-{cls}"><p class="callout-label">{inline(title, self.ctx)}</p>'
                               f"{self.blocks(body[1:])}</aside>")
                else:
                    out.append(f"<blockquote>{self.blocks(body)}</blockquote>")
                continue
            # Table.
            if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\|?\s*:?-{3,}", lines[i + 1].strip()):
                rows = []
                while i < len(lines) and lines[i].strip().startswith("|"):
                    rows.append(lines[i].strip())
                    i += 1
                out.append(self.table(rows))
                continue
            # List.
            if re.match(r"^(\s*)([-*]|\d+\.)\s+", line):
                items, i = self.list_items(lines, i)
                out.append(items)
                continue
            # Raw HTML block.
            if s.startswith("<") and not s.startswith("<kbd"):
                body = []
                while i < len(lines) and lines[i].strip():
                    body.append(lines[i])
                    i += 1
                out.append("\n".join(body))
                continue
            if re.match(r"^-{3,}$", s):
                out.append("<hr>")
                i += 1
                continue
            # Paragraph.
            para = []
            while i < len(lines) and lines[i].strip() and not re.match(
                    r"^\s*(```|:::|#{2,4}\s|>|\||([-*]|\d+\.)\s+)", lines[i]):
                para.append(lines[i].strip())
                i += 1
            out.append(f"<p>{inline(' '.join(para), self.ctx)}</p>")
        return "\n".join(out)

    def list_items(self, lines: list[str], i: int) -> tuple[str, int]:
        first = re.match(r"^(\s*)([-*]|\d+\.)\s+", lines[i])
        indent = len(first.group(1))
        ordered = first.group(2)[0].isdigit()
        items: list[list[str]] = []
        while i < len(lines):
            line = lines[i]
            m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", line)
            if m and len(m.group(1)) == indent:
                items.append([m.group(3)])
                i += 1
                continue
            if line.strip() and (len(line) - len(line.lstrip())) > indent:
                items[-1].append(line[indent + 2:] if len(line) - len(line.lstrip()) >= indent + 2 else line.strip())
                i += 1
                continue
            if not line.strip() and i + 1 < len(lines):
                nxt = lines[i + 1]
                n = re.match(r"^(\s*)([-*]|\d+\.)\s+", nxt)
                if (n and len(n.group(1)) == indent) or (nxt.strip() and len(nxt) - len(nxt.lstrip()) > indent):
                    items[-1].append("")
                    i += 1
                    continue
            break
        tag = "ol" if ordered else "ul"
        parts = []
        for it in items:
            text = "\n".join(it)
            if "\n" in text.strip():
                parts.append(f"<li>{self.blocks(it)}</li>")
            else:
                parts.append(f"<li>{inline(text.strip(), self.ctx)}</li>")
        return f"<{tag}>{''.join(parts)}</{tag}>", i

    def table(self, rows: list[str]) -> str:
        def cells(r):
            r = r.strip().strip("|")
            return [c.strip() for c in re.split(r"(?<!\\)\|", r)]
        head, aligns = cells(rows[0]), cells(rows[1])
        al = ["right" if a.endswith(":") and not a.startswith(":") else "" for a in aligns]
        th = "".join(f'<th{" class=r" if a else ""}>{inline(c, self.ctx)}</th>' for c, a in zip(head, al))
        body = []
        for r in rows[2:]:
            tds = "".join(f'<td{" class=r" if a else ""}>{inline(c.replace(chr(92) + "|", "|"), self.ctx)}</td>'
                          for c, a in zip(cells(r), al))
            body.append(f"<tr>{tds}</tr>")
        return (f'<div class="table-wrap"><table><thead><tr>{th}</tr></thead>'
                f"<tbody>{''.join(body)}</tbody></table></div>")

    def code(self, code: str, lang: str, title: str = "") -> str:
        label = title or {"bash": "Terminal", "sh": "Terminal", "json": "JSON", "python": "Python",
                          "http": "HTTP", "sse": "Flux SSE", "env": "Fichier .env", "ini": "Réglages",
                          "text": "Texte", "": ""}.get(lang.lower(), lang)
        cls = f"lang-{lang.lower()}" if lang else "lang-text"
        head = (f'<div class="code-head"><span class="code-label">{html.escape(label)}</span>'
                f'<button class="copy" type="button" aria-label="Copier le code"><span>Copier</span></button></div>')
        return f'<figure class="code {cls}">{head}<pre><code>{highlight(code, lang)}</code></pre></figure>'

    def container(self, kind: str, args: str, body: list[str]) -> str:
        if kind == "tabs":
            group = args.strip() or "tabs"
            tabs: list[tuple[str, list[str]]] = []
            for line in body:
                m = re.match(r"^\s*@tab\s+(.+)$", line)
                if m:
                    tabs.append((m.group(1).strip(), []))
                elif tabs:
                    tabs[-1][1].append(line)
            n = len(self.ids)
            self.ids.add(f"tabs-{n}")
            buttons, panels = [], []
            for k, (name, lines_) in enumerate(tabs):
                tid = f"t{n}-{k}"
                on = "true" if k == 0 else "false"
                buttons.append(f'<button type="button" role="tab" id="{tid}" aria-controls="{tid}-p" '
                               f'aria-selected="{on}" data-tab="{html.escape(slugify(name))}">{html.escape(name)}</button>')
                panels.append(f'<div class="tab-panel" role="tabpanel" id="{tid}-p" aria-labelledby="{tid}"'
                              f'{"" if k == 0 else " hidden"}>{self.blocks(lines_)}</div>')
            return (f'<div class="tabs" data-group="{html.escape(group)}"><div class="tab-list" role="tablist">'
                    f'{"".join(buttons)}<span class="tab-ink" aria-hidden="true"></span></div>{"".join(panels)}</div>')
        if kind == "steps":
            steps: list[tuple[str, list[str]]] = []
            for line in body:
                m = re.match(r"^###\s+(.+)$", line.strip())
                if m:
                    steps.append((m.group(1), []))
                elif steps:
                    steps[-1][1].append(line)
            items = []
            for k, (title, lines_) in enumerate(steps, 1):
                hid, title = self.heading_id(title)
                self.toc.append((3, hid, title))
                items.append(f'<li class="step"><span class="step-n" aria-hidden="true">{k}</span>'
                             f'<h3 id="{hid}"><a class="h-anchor" href="#{hid}">{inline(title, self.ctx)}</a></h3>'
                             f'<div class="step-body">{self.blocks(lines_)}</div></li>')
            return f'<ol class="steps">{"".join(items)}</ol>'
        if kind == "paths":
            rows = []
            for k, line in enumerate([x for x in body if x.strip().startswith("- ")], 1):
                m = re.match(r"^-\s+\[([^\]]+)\]\(([^)]+)\):\s*(.*)$", line.strip())
                if not m:
                    continue
                rows.append(f'<li><a class="path" href="{html.escape(self.ctx["link"](m.group(2)))}">'
                            f'<span class="path-n">{k:02d}</span><span class="path-t">{html.escape(m.group(1))}</span>'
                            f'<span class="path-d">{inline(m.group(3), self.ctx)}</span>'
                            f'<span class="path-go" aria-hidden="true">{ICON["arrow"]}</span></a></li>')
            return f'<ol class="paths">{"".join(rows)}</ol>'
        if kind == "contents":
            chapters = []
            for ci, ch in enumerate(self.ctx["nav"], 1):
                items = "".join(
                    f'<li><a href="{p["url"]}"><span class="ct-n">{p["num"]}</span><span class="ct-t">{html.escape(p["title"])}</span>'
                    f'<span class="ct-d">{html.escape(p["description"])}</span></a></li>'
                    for p in ch["pages"] if p["slug"] != "index")
                chapters.append(f'<section class="ct-ch"><h3 class="ct-h"><span>{ci:02d}</span>{html.escape(ch["chapter"])}</h3>'
                                f'<ol>{items}</ol></section>')
            return f'<div class="contents">{"".join(chapters)}</div>'
        if kind == "endpoint":
            parts = args.split()
            method, path = (parts + ["", ""])[:2]
            who = parts[2] if len(parts) > 2 else "owner"
            hid, _ = self.heading_id(f"{method}-{path}")
            self.toc.append((3, hid, f"{method} {path.split('?')[0]}"))
            pretty = re.sub(r"(\{[^}]+\})", r'<span class="ep-param">\1</span>', html.escape(path))
            badge = ('<span class="ep-who is-member" title="Accessible aux comptes famille">membres</span>'
                     if who == "member" else
                     '<span class="ep-who is-public" title="Sans session">public</span>' if who == "public" else
                     '<span class="ep-who" title="Réservé au propriétaire">propriétaire</span>')
            return (f'<section class="endpoint" id="{hid}"><header class="ep-head">'
                    f'<span class="ep-method m-{method.lower()}">{html.escape(method)}</span>'
                    f'<code class="ep-path">{pretty}</code>{badge}</header>'
                    f'<div class="ep-body">{self.blocks(body)}</div></section>')
        return self.blocks(body)


# ------------------------------------------------------------------- layout
ICON = {
    "search": '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/></svg>',
    "sun": '<svg viewBox="0 0 24 24" aria-hidden="true" class="i-sun"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.2M12 19.3v2.2M4.6 4.6l1.6 1.6M17.8 17.8l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.6 19.4l1.6-1.6M17.8 6.2l1.6-1.6"/></svg>',
    "moon": '<svg viewBox="0 0 24 24" aria-hidden="true" class="i-moon"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z"/></svg>',
    "menu": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h10"/></svg>',
    "github": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 19c-4.3 1.4-4.3-2.5-6-3m12 5v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12.3 12.3 0 0 0-6.2 0C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0-.1 3.2A4.6 4.6 0 0 0 4 9.5c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V21"/></svg>',
    "arrow": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
    "back": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>',
    "copy": '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V6.5A2.5 2.5 0 0 0 13.5 4h-7A2.5 2.5 0 0 0 4 6.5v7A2.5 2.5 0 0 0 6.5 16H8"/></svg>',
    "file": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z"/><path d="M14 3v5h5M9 13h6M9 17h4"/></svg>',
    "edit": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z"/></svg>',
}

# The mark: the ember pebble with its seed (dashboard/tools/make_icons.py).
PEBBLE = ('<svg class="pebble" viewBox="0 0 64 64" aria-hidden="true"><path class="pb-body" d="{d}"/>'
          '<g class="pb-eye"><circle class="pb-seed" cx="41" cy="26.5" r="5.6"/>'
          '<circle class="pb-pupil" cx="41" cy="26.5" r="2.4"/></g></svg>')


def pebble_path() -> str:
    import math
    cx, cy, rx, ry, n = 32, 34, 23, 19.5, 2.3
    pts = []
    for i in range(72):
        a = i / 72 * math.tau
        c, s = math.cos(a), math.sin(a)
        x = cx + rx * math.copysign(abs(c) ** (2 / n), c)
        y = cy + ry * math.copysign(abs(s) ** (2 / n), s)
        pts.append(f"{x:.2f} {y:.2f}")
    return "M" + "L".join(pts) + "Z"


def page_html(page: dict, nav: list, body: str, toc: list, prev: dict | None, nxt: dict | None) -> str:
    pebble = PEBBLE.format(d=pebble_path())
    side = []
    for ci, ch in enumerate(nav, 1):
        links = []
        for p in ch["pages"]:
            cur = ' aria-current="page"' if p["slug"] == page["slug"] else ""
            links.append(f'<li><a href="{p["url"]}"{cur}><span class="nav-n">{p["num"]}</span>'
                         f'<span class="nav-t">{html.escape(p["short"])}</span></a></li>')
        side.append(f'<section class="nav-group"><h2 class="nav-ch"><span>{ci:02d}</span>{html.escape(ch["chapter"])}</h2>'
                    f'<ul>{"".join(links)}</ul></section>')
    toc_html = "".join(
        f'<li class="toc-l{lvl}"><a href="#{hid}">{html.escape(text)}</a></li>' for lvl, hid, text in toc)
    pager = []
    if prev:
        pager.append(f'<a class="pager-prev" href="{prev["url"]}" rel="prev"><span class="pager-dir">{ICON["back"]} Précédent</span>'
                     f'<span class="pager-t">{html.escape(prev["title"])}</span></a>')
    else:
        pager.append("<span></span>")
    if nxt:
        pager.append(f'<a class="pager-next" href="{nxt["url"]}" rel="next"><span class="pager-dir">Suivant {ICON["arrow"]}</span>'
                     f'<span class="pager-t">{html.escape(nxt["title"])}</span></a>')
    minutes = max(1, round(len(plain(page["md"]).split()) / 220))
    desc = html.escape(page["description"])
    title = html.escape(page["title"])
    eyebrow = f'{page["num"]} · {html.escape(page["chapter"])}'
    is_home = page["slug"] == "index"
    actions = (
        f'<div class="page-actions">'
        f'<button type="button" class="act" data-copy-md="{page["slug"]}.md">{ICON["copy"]}<span>Copier en Markdown</span></button>'
        f'<a class="act" href="{page["slug"]}.md">{ICON["file"]}<span>Voir le .md</span></a>'
        f'<a class="act" href="{REPO}/edit/main/docs/content/{page["slug"]}.md" rel="noopener" target="_blank">{ICON["edit"]}<span>Modifier</span></a>'
        f"</div>")
    return f"""<!doctype html>
<html lang="fr">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{title}{"" if is_home else " · Documentation"} · Mav</title>
    <meta name="description" content="{desc}" />
    <meta property="og:title" content="{title} · Mav" />
    <meta property="og:description" content="{desc}" />
    <meta property="og:image" content="{SITE}/assets/screenshots/today.png" />
    <link rel="canonical" href="{SITE}/docs/{page["file"]}" />
    <link rel="alternate" type="text/markdown" href="{page["slug"]}.md" title="Cette page en Markdown" />
    <link rel="icon" href="../assets/favicon.svg" type="image/svg+xml" />
    <link rel="preload" href="../assets/fonts/instrument-sans-400.woff2" as="font" type="font/woff2" crossorigin />
    <meta name="theme-color" content="#f5f0e6" media="(prefers-color-scheme: light)" />
    <meta name="theme-color" content="#100e0b" media="(prefers-color-scheme: dark)" />
    <script src="theme.js"></script>
    <link rel="stylesheet" href="docs.css" />
    <script type="speculationrules">{{"prerender": [{{"where": {{"href_matches": "/docs/*.html"}}, "eagerness": "moderate"}}]}}</script>
  </head>
  <body class="{"is-home" if is_home else "is-page"}" data-page="{page["slug"]}">
    <a class="skip" href="#content">Aller au contenu</a>
    <div class="progress" aria-hidden="true"><i></i></div>
    <header class="top">
      <button class="icon-btn menu-btn" type="button" aria-label="Sommaire" aria-controls="side" aria-expanded="false">{ICON["menu"]}</button>
      <a class="brand" href="index.html" aria-label="Documentation de Mav">{pebble}<span class="brand-name">Mav</span><span class="brand-sep">/</span><span class="brand-doc">Documentation</span></a>
      <button class="search-btn" type="button" aria-label="Rechercher dans la documentation">{ICON["search"]}<span>Rechercher</span><kbd class="k-mod">⌘</kbd><kbd>K</kbd></button>
      <nav class="top-links" aria-label="Liens">
        <a href="../index.html">Site</a>
        <a href="../demo/">Démo</a>
        <a href="{REPO}" rel="noopener" target="_blank" class="gh" aria-label="Code sur GitHub">{ICON["github"]}</a>
        <button class="icon-btn theme-btn" type="button" aria-label="Changer de thème">{ICON["sun"]}{ICON["moon"]}</button>
      </nav>
    </header>
    <div class="shell">
      <aside class="side" id="side" aria-label="Sommaire">
        <nav class="nav">{"".join(side)}<span class="nav-mark" aria-hidden="true">{pebble}</span></nav>
        <p class="side-foot"><a href="../llms.txt">llms.txt</a> · <a href="../llms-full.txt">llms-full.txt</a></p>
      </aside>
      <main class="main" id="content">
        <article class="doc">
          <header class="doc-head">
            <p class="eyebrow">{eyebrow}</p>
            <h1>{title}</h1>
            <p class="lead">{desc}</p>
            <div class="doc-meta"><span class="read">{minutes} min de lecture</span>{actions}</div>
            {f'<div class="hero-pebble" aria-hidden="true">{pebble}</div>' if is_home else ""}
          </header>
          <div class="prose">
{body}
          </div>
          <nav class="pager" aria-label="Pages voisines">{"".join(pager)}</nav>
          <footer class="doc-foot">
            <p>Une erreur, un manque ? Cette page vit dans <a href="{REPO}/blob/main/docs/content/{page["slug"]}.md" rel="noopener" target="_blank"><code>docs/content/{page["slug"]}.md</code></a> : une pull request suffit.</p>
            <p>Mav est un logiciel libre, sous licence MIT.</p>
          </footer>
        </article>
      </main>
      <aside class="toc" aria-label="Sur cette page">
        {'<p class="toc-title">Sur cette page</p><div class="toc-rail"><i></i></div><ol>' + toc_html + "</ol>" if toc else ""}
      </aside>
    </div>
    <div class="scrim" hidden></div>
    <dialog class="palette" aria-label="Rechercher">
      <form method="dialog" class="pal-box">
        <label class="pal-field">{ICON["search"]}<input type="search" placeholder="Rechercher : routines, budget, API…" autocomplete="off" spellcheck="false" aria-label="Rechercher" /><kbd>Échap</kbd></label>
        <div class="pal-results" role="listbox" aria-label="Résultats"></div>
        <p class="pal-foot"><span><kbd>↑</kbd><kbd>↓</kbd> choisir</span><span><kbd>↵</kbd> ouvrir</span><span class="pal-count"></span></p>
      </form>
    </dialog>
    <div class="toast" role="status" aria-live="polite" hidden></div>
    <script src="docs.js" defer></script>
  </body>
</html>
"""


REDIRECT = """<!doctype html>
<html lang="fr">
  <head>
    <meta charset="utf-8" />
    <title>Documentation · Mav</title>
    <meta name="robots" content="noindex" />
    <link rel="canonical" href="{site}/docs/" />
    <meta http-equiv="refresh" content="0; url=docs/index.html" />
    <script>
      // The documentation was one page; each part has its own page now.
      // An old link (docs.html#routines) goes straight to its new place.
      (function () {{
        var map = {mapping};
        var a = (location.hash || "").slice(1);
        location.replace("docs/" + (map[a] || "index.html"));
      }})();
    </script>
  </head>
  <body>
    <p>La documentation a déménagé : <a href="docs/index.html">docs/</a>.</p>
  </body>
</html>
"""


# --------------------------------------------------------------------- build
def build(check: bool = False) -> int:
    nav_src = json.loads((SRC / "nav.json").read_text(encoding="utf-8"))
    nav, pages = [], []
    for ci, ch in enumerate(nav_src, 1):
        entry = {"chapter": ch["chapter"], "pages": []}
        for pi, slug in enumerate(ch["pages"], 1):
            meta, md = front_matter((SRC / f"{slug}.md").read_text(encoding="utf-8"))
            file = "index.html" if slug == "index" else f"{slug}.html"
            p = {"slug": slug, "file": file, "url": file, "md": md, "raw": (SRC / f"{slug}.md").read_text(encoding="utf-8"),
                 "title": meta.get("title", slug), "short": meta.get("nav", meta.get("title", slug)),
                 "description": meta.get("description", ""), "old": meta.get("replaces", ""),
                 "chapter": ch["chapter"], "num": f"{ci}.{pi}"}
            entry["pages"].append(p)
            pages.append(p)
        nav.append(entry)
    slugs = {p["slug"] for p in pages}

    def link(href: str) -> str:
        m = re.match(r"^([a-z0-9-]+)\.md(#.*)?$", href)
        if m:
            if m.group(1) not in slugs:
                raise SystemExit(f"build-docs: link to a page that does not exist: {href}")
            return ("index.html" if m.group(1) == "index" else f"{m.group(1)}.html") + (m.group(2) or "")
        return href

    files: dict[Path, str] = {}
    index = []
    redirects: dict[str, str] = {}
    for k, p in enumerate(pages):
        r = Renderer({"link": link, "nav": nav})
        body = r.render(p["md"])
        prev = pages[k - 1] if k else None
        nxt = pages[k + 1] if k + 1 < len(pages) else None
        files[OUT / p["file"]] = page_html(p, nav, body, r.toc, prev, nxt)
        files[OUT / f'{p["slug"]}.md'] = p["raw"]
        # Search: the page, then each of its sections.
        sections = re.split(r"^##\s+", p["md"], flags=re.M)
        entries = [{"t": p["title"], "s": "", "u": p["file"], "c": p["chapter"], "x": plain(p["description"] + " " + sections[0])[:400]}]
        heads = [h for h in r.toc if h[0] == 2]
        for (lvl, hid, text), sec in zip(heads, sections[1:]):
            entries.append({"t": p["title"], "s": text, "u": f'{p["file"]}#{hid}', "c": p["chapter"],
                            "x": plain(sec.split("\n", 1)[1] if "\n" in sec else "")[:400]})
        index.extend(entries)
        for old in filter(None, re.split(r"[,\s]+", p["old"])):
            target, _, anchor = old.partition(">")
            redirects[target] = p["file"] + (f"#{anchor}" if anchor else "")

    files[OUT / "search.json"] = json.dumps(index, ensure_ascii=False, separators=(",", ":")) + "\n"
    llms = ["# Mav", "",
            "> Mav est un assistant personnel libre et auto-hébergé : il répond, travaille en arrière-plan, "
            "répète, surveille et retient, avec le modèle de votre choix. Documentation en français.", ""]
    for ch in nav:
        llms.append(f"## {ch['chapter']}")
        llms.append("")
        for p in ch["pages"]:
            llms.append(f"- [{p['title']}]({SITE}/docs/{p['slug']}.md): {p['description']}")
        llms.append("")
    llms += ["## Optional", "", f"- [Code source]({REPO}): le dépôt, avec AGENTS.md pour les agents qui le modifient", ""]
    files[ROOT / "docs" / "llms.txt"] = "\n".join(llms)
    full = ["# Mav — documentation complète", ""]
    for p in pages:
        full += [f"<!-- {SITE}/docs/{p['file']} -->", f"# {p['title']}", "", f"> {p['description']}", "", p["md"].strip(), "", ""]
    files[ROOT / "docs" / "llms-full.txt"] = "\n".join(full)
    files[ROOT / "docs" / "docs.html"] = REDIRECT.format(site=SITE, mapping=json.dumps(redirects, sort_keys=True))

    stale = []
    for path, text in files.items():
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != text:
            stale.append(path)
            if not check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
    keep = set(files) | {OUT / n for n in ("docs.css", "docs.js", "theme.js", "404.html")}
    extra = [f for f in OUT.glob("*") if f.is_file() and f not in keep]
    if check:
        if stale or extra:
            for f in stale + extra:
                print(f"build-docs: out of date: {f.relative_to(ROOT)}", file=sys.stderr)
            print("build-docs: run scripts/build-docs.py and commit docs/", file=sys.stderr)
            return 1
        print(f"build-docs: up to date ({len(pages)} pages)")
        return 0
    for f in extra:
        f.unlink()
    print(f"build-docs: {len(pages)} pages, {len(index)} search entries, {len(stale)} file(s) written")
    return 0


if __name__ == "__main__":
    sys.exit(build(check="--check" in sys.argv))
