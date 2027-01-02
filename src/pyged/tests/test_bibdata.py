# -*- coding: utf-8 -*-
"""Bibliography data (#23): the bibliography.bib generator
(bibdata) and the citeproc citation calls in the Kjelder lists.

The formatting itself belongs to Quarto's citation engine; these
tests pin the data side - `_TEX` entries re-emitted with case
protection and Unicode dashes, the AUTH/TITL/PUBL fallback - and
the vault integration (front matter, citation calls, the .bib
file itself).
"""

import contextlib
import io
import os
import shutil
import tempfile
import unittest

from pyged import bibdata
from pyged import mkmarkdown
from pyged.gedcom import Gedcom
from pyged.tests.fixtures import CITE_GED, SCRATCH


def render_vault(ged_text):
    """Render a mini vault from ged_text, as mkmarkdown main does.

    Returns (gedcom_path, vault_path, tmpdir).
    """
    tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgcite-")
    gpath = os.path.join(tmp, "master.ged")
    with open(gpath, "w", encoding="utf-8", newline="") as f:
        f.write(ged_text)
    vault = os.path.join(tmp, "vault")
    with contextlib.redirect_stdout(io.StringIO()):
        mkmarkdown.main([gpath, "-o", vault, "--media-dir", "none"])
    return gpath, vault, tmp


def read(vault, name):
    with open(os.path.join(vault, *name.split("/")),
              encoding="utf-8") as f:
        return f.read()


class ParseBibtex(unittest.TestCase):

    def test_brace_quote_and_bare_values(self):
        text = ('book{S1,\n'
                '    author = "{Some Institute}",\n'
                '     title = {A Title},\n'
                '      year = 2020,\n'
                '}')
        etype, fields, quoted = bibdata.parse_bibtex(text)
        self.assertEqual(etype, "book")
        # the braced group inside the quotes is kept: it is the
        # case protection, and _emit re-emits it verbatim
        self.assertEqual(fields, {"author": "{Some Institute}",
                                  "title": "A Title",
                                  "year": "2020"})
        self.assertEqual(quoted, {"author"})

    def test_nested_braces_survive(self):
        etype, fields, quoted = bibdata.parse_bibtex(
            "misc{S1,\n    title = {A \\emph{Book} Title},\n}")
        self.assertEqual(fields["title"], "A \\emph{Book} Title")

    def test_garbage_is_rejected(self):
        self.assertEqual(bibdata.parse_bibtex("not an entry"),
                         (None, {}, set()))


class BibEntry(unittest.TestCase):
    """One entry per source record, key = the bare xref."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            p = os.path.join(tmp, "c.ged")
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(CITE_GED)
            cls.g = Gedcom(p)

    def test_tex_entry_title_is_case_protected(self):
        bib = bibdata.bib_entry(self.g.get("@S2@"))
        self.assertIn("title = {{Test Book}}", bib)
        self.assertIn("author = {A. Author}", bib)
        self.assertIn("year = {2020}", bib)
        self.assertTrue(bib.startswith("@book{S2,\n"))

    def test_dashes_and_tex_spaces_normalised(self):
        bib = bibdata.bib_entry(self.g.get("@S2@"))
        self.assertNotIn("--", bib)
        self.assertNotIn("\\ ", bib)

    def test_fallback_from_auth_titl_publ(self):
        bib = bibdata.bib_entry(self.g.get("@S3@"))
        self.assertTrue(bib.startswith("@misc{S3,\n"))
        self.assertIn("author = {C. Author},", bib)
        self.assertIn("title = {{Test Side}},", bib)
        self.assertIn("note = {Some publication},", bib)

    def test_fallback_with_title_only(self):
        bib = bibdata.bib_entry(self.g.get("@S1@"))
        self.assertIn("title = {{Test source}},", bib)

    def test_year_filled_from_year_like_publ(self):
        # the _TEX entry has no year; the PUBL value is one
        bib = bibdata.bib_entry(self.g.get("@S5@"))
        self.assertIn("year = {1930},", bib)

    def test_prose_publ_is_not_a_year(self):
        # S3's PUBL is prose: the fallback keeps it as a note,
        # and no invented year appears
        bib = bibdata.bib_entry(self.g.get("@S3@"))
        self.assertNotIn("year", bib)

    def test_unparseable_tex_passes_verbatim(self):
        # The report pipeline's convention: _TEX is trusted as-is
        # when it cannot be parsed into fields.
        self.assertEqual(bibdata.bib_entry(self.g.get("@S4@")),
                         "@oops{S4}")


class KildeRef(unittest.TestCase):
    """The Kjelder list items: navigation link + citation call."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            p = os.path.join(tmp, "c.ged")
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(CITE_GED)
            cls.g = Gedcom(p)

    def test_link_and_citation_with_page(self):
        lines = mkmarkdown.kilde_ref(self.g.get("@S2@"), "page: 17")
        self.assertEqual(lines, ["- [S2](../source/S2.md) "
                                 "[@S2, page: 17]"])

    def test_citation_without_page(self):
        lines = mkmarkdown.kilde_ref(self.g.get("@S2@"))
        self.assertEqual(lines, ["- [S2](../source/S2.md) [@S2]"])


class VaultCitations(unittest.TestCase):
    """The rendered vault: bibliography.bib and the citation calls."""

    @classmethod
    def setUpClass(cls):
        cls.gpath, cls.vault, cls.tmp = render_vault(CITE_GED)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_bibliography_bib_written(self):
        bib = read(self.vault, "bibliography.bib")
        self.assertIn("@book{S2,", bib)
        self.assertIn("@misc{S1,", bib)
        self.assertIn("@misc{S3,", bib)

    def test_person_page_cites_with_clean_front_matter(self):
        page = read(self.vault, "person/I1.md")
        # the bibliography/lang config lives in _quarto.yml, not
        # in the pages
        self.assertNotIn("bibliography:", page)
        self.assertNotIn("\nlang:", page)
        self.assertIn("- [S1](../source/S1.md) [@S1, page: 17]", page)

    def test_family_page_cites(self):
        page = read(self.vault, "family/F1.md")
        self.assertNotIn("bibliography:", page)
        self.assertIn("- [S2](../source/S2.md) [@S2]", page)

    def test_second_render_is_stable(self):
        before = read(self.vault, "bibliography.bib")
        with contextlib.redirect_stdout(io.StringIO()):
            mkmarkdown.main([self.gpath, "-o", self.vault,
                             "--media-dir", "none"])
        self.assertEqual(read(self.vault, "bibliography.bib"), before)


if __name__ == "__main__":
    unittest.main()
