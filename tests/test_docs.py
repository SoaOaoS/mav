"""The documentation: built from docs/content, up to date, every internal
link and anchor resolving, old links of the one-page docs still landing, and
the Markdown blocks rendering as they should.

Run: python3 -m unittest tests.test_docs -v
"""

import importlib.util
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "docs"

spec = importlib.util.spec_from_file_location("build_docs", ROOT / "scripts" / "build-docs.py")
build_docs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_docs)


def render(md: str, pages=("api", "installer")):
    def link(href):
        m = re.match(r"^([a-z0-9-]+)\.md(#.*)?$", href)
        if m:
            if m.group(1) not in pages:
                raise SystemExit(f"no page {href}")
            return f"{m.group(1)}.html{m.group(2) or ''}"
        return href
    r = build_docs.Renderer({"link": link, "nav": []})
    return r.render(md), r.toc


class Built(unittest.TestCase):
    def test_the_built_files_match_their_sources(self):
        self.assertEqual(build_docs.build(check=True), 0, "run scripts/build-docs.py and commit docs/")

    def test_every_internal_link_and_anchor_resolves(self):
        ids = {}
        for page in OUT.glob("*.html"):
            ids[page.name] = set(re.findall(r'\sid="([^"]+)"', page.read_text(encoding="utf-8")))
        broken = []
        for page in OUT.glob("*.html"):
            for href in re.findall(r'href="([^"]+)"', page.read_text(encoding="utf-8")):
                if href.startswith(("http", "mailto:", "../", "#")) and not href.startswith("#"):
                    continue
                target, _, anchor = href.partition("#")
                target = target or page.name
                if target.endswith(".md") or target.endswith(".css"):
                    self.assertTrue((OUT / target).exists(), f"{page.name}: {href}")
                    continue
                if target not in ids:
                    broken.append(f"{page.name} → {href}")
                elif anchor and anchor not in ids[target]:
                    broken.append(f"{page.name} → {href} (no such section)")
        self.assertEqual(broken, [])

    def test_old_links_of_the_one_page_docs_still_land(self):
        html = (ROOT / "docs" / "docs.html").read_text(encoding="utf-8")
        mapping = json.loads(re.search(r"var map = (\{.*?\});", html).group(1))
        # Used by the website, scripts/migrate-to-docker.sh and older READMEs.
        for old in ("installer", "aujourdhui", "depannage", "api", "migrate", "vers-docker", "routines",
                    "memoire", "telephone", "fichiers", "conversation", "modele", "usage"):
            self.assertIn(old, mapping, old)
            page = mapping[old].split("#")[0]
            self.assertTrue((OUT / page).exists(), mapping[old])

    def test_every_page_is_in_llms_txt_with_its_markdown(self):
        llms = (ROOT / "docs" / "llms.txt").read_text(encoding="utf-8")
        nav = json.loads((ROOT / "docs" / "content" / "nav.json").read_text(encoding="utf-8"))
        for ch in nav:
            for slug in ch["pages"]:
                self.assertIn(f"/docs/{slug}.md)", llms)
                self.assertTrue((OUT / f"{slug}.md").exists())

    def test_the_search_index_covers_sections(self):
        index = json.loads((OUT / "search.json").read_text(encoding="utf-8"))
        self.assertTrue(any(e["s"] == "Le bilan d'ouverture" for e in index))
        self.assertTrue(all(e["u"].split("#")[0] in {p.name for p in OUT.glob("*.html")} for e in index))


class Markdown(unittest.TestCase):
    def test_callouts_tabs_steps_and_endpoints(self):
        html, toc = render("""
> [!WARNING] Attention aux clés
> Une sauvegarde contient **vos clés**.

:::tabs install
@tab Docker
Avec Docker.
@tab Installeur
Avec l'installeur.
:::

:::steps
### Récupérer
Un clone.
### Lancer
Une commande.
:::

:::endpoint POST /api/run/start member
Démarre une réponse.
:::
""")
        self.assertIn('<aside class="callout callout-warning"><p class="callout-label">Attention aux clés</p>', html)
        self.assertIn("<strong>vos clés</strong>", html)
        self.assertIn('data-group="install"', html)
        self.assertEqual(html.count('role="tab"'), 2)
        self.assertIn(" hidden>", html)  # the second panel starts hidden
        self.assertEqual(html.count('<li class="step">'), 2)
        self.assertIn('<span class="ep-method m-post">POST</span>', html)
        self.assertIn("is-member", html)
        self.assertIn((3, "recuperer", "Récupérer"), toc)
        self.assertIn((3, "post-api-run-start", "POST /api/run/start"), toc)

    def test_links_headings_and_escaping(self):
        html, toc = render("## Passer de l'installeur à Docker\n\nVoir [l'API](api.md#conventions), "
                           "et `<script>` <script>alert(1)</script>.\n")
        self.assertIn('id="passer-de-linstalleur-a-docker"', html)
        self.assertEqual(toc[0][2], "Passer de l'installeur à Docker")
        self.assertIn('href="api.html#conventions"', html)
        self.assertNotIn("<script>alert", html)
        self.assertIn("<code>&lt;script&gt;</code>", html)

    def test_a_link_to_a_missing_page_stops_the_build(self):
        with self.assertRaises(SystemExit):
            render("Voir [ailleurs](nulle-part.md).")

    def test_code_is_highlighted_and_shell_prompts_are_not_copied_text(self):
        html, _ = render('```bash\ndocker compose up -d   # lancer\n```\n')
        self.assertIn('<span class="prompt" aria-hidden="true"></span>', html)
        self.assertIn('<span class="tk-flag">-d</span>', html)
        self.assertIn('<span class="tk-com">', html)


if __name__ == "__main__":
    unittest.main()
