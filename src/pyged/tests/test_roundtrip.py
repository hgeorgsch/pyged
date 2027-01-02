# -*- coding: utf-8 -*-
"""Roundtrip: vault renders from GEDCOM and reconstructs to the
same file - the governing criterion, proven on synthetic data.
"""

import contextlib
import io
import os
import shutil
import tempfile
import unittest

from pyged import mkmarkdown
from pyged import reconstruct
from pyged.gedcom import Gedcom, yamlged
from pyged.tests.fixtures import TINY_GED, mini_vault


class Roundtrip(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.gpath, cls.vault, cls.tmp = mini_vault()
        cls.head, cls.records = reconstruct.load_vault(cls.vault)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_mirror_byte_exact(self):
        vault_text = yamlged.emit_gedcom(self.head, self.records)
        master_canon = yamlged.canonicalise(
            open(self.gpath, encoding="utf-8", newline="").read())
        self.assertEqual(vault_text, master_canon)

    def test_record_count_and_types(self):
        self.assertEqual(len(self.records), 7)
        self.assertEqual(self.records["@I1@"][0], "INDI")
        self.assertEqual(self.records["@F1@"][0], "FAM")
        self.assertEqual(self.records["@N1@"][0], "NOTE")
        self.assertEqual(self.records["@S1@"][0], "SOUR")

    def test_links_survive(self):
        fams = [n[1] for n in self.records["@I1@"][2]
                if n[0] == "FAMS"]
        self.assertEqual(fams, ["@F1@"])
        chil = [n[1] for n in self.records["@F1@"][2]
                if n[0] == "CHIL"]
        self.assertEqual(chil, ["@I3@"])

    def test_note_body_resident(self):
        # the note's value lives in its page body, not front matter
        self.assertEqual(self.records["@N1@"][1],
                         "Shared note text.")

    def test_shared_note_copies_collected(self):
        copies = {}
        reconstruct.load_vault(self.vault, copies)
        self.assertIn("@N1@", copies)
        pages = [p for p, _ in copies["@N1@"]]
        self.assertEqual(sorted(pages), ["@I1@", "@I2@"])
        self.assertTrue(all(v == "Shared note text."
                            for _, v in copies["@N1@"]))

    def test_person_page_exists_with_front_matter(self):
        path = os.path.join(self.vault, "person", "I1.md")
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("---\n"))


class ReportTotals(unittest.TestCase):
    """The mkmarkdown report must account for every .md file in the
    vault - index.md included - and leave it mtime-stable across
    re-renders (found when a real render's numbers would not
    reconcile with the files on disk)."""

    def test_totals_match_files_and_index_is_stable(self):
        import glob
        from pyged import mkmarkdown
        gpath, vault, tmp = mini_vault()
        try:
            index = os.path.join(vault, "index.md")
            before = os.stat(index).st_mtime_ns
            with open(gpath, encoding="utf-8", newline="") as f:
                yhead, yrecs = yamlged.parse_gedcom(f.read())
            with contextlib.redirect_stdout(io.StringIO()):
                mkmarkdown.render_vault(
                    Gedcom(gpath), yhead, yrecs, vault)
            mdfiles = glob.glob(os.path.join(vault, "**", "*.md"),
                                recursive=True)
            total = (mkmarkdown.STATS["written"]
                     + mkmarkdown.STATS["unchanged"])
            # bibliography.bib is a generated artifact counted like a page
            self.assertEqual(total, len(mdfiles) + 1)
            self.assertEqual(mkmarkdown.STATS["written"], 0)
            self.assertEqual(os.stat(index).st_mtime_ns, before)
        finally:
            shutil.rmtree(tmp, True)


class FenceScan(unittest.TestCase):
    """The fence scanner: renderer closers are never openers.

    A bare `:::` closing a renderer-owned fence (.source-text,
    provenance) used to be read as the opening line of a user
    fence - spurious "unterminated fence" warnings on source
    pages, and worse: with two renderer fences, the closers would
    mispair and preserve the text between them as a user fence.
    """

    def scan(self, lines, label="vault/testpage.md"):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            preserved, remaining = mkmarkdown.extract_fences(
                lines, label=label)
        return preserved, remaining, err.getvalue()

    def test_renderer_close_not_an_opener(self):
        # the 14-page case: source-text block last in the body
        lines = ["# Media S909", "",
                 "::: {.source-text id=\"t1\"}",
                 "Tekst.", ":::", ""]
        preserved, remaining, err = self.scan(lines)
        self.assertEqual(preserved, [])
        self.assertEqual(err, "")
        self.assertEqual(remaining, lines)

    def test_two_renderer_fences_do_not_mispair(self):
        lines = ["::: {.source-text id=\"t1\"}", "A.", ":::",
                 "::: {.source-text id=\"t2\"}", "B.", ":::"]
        preserved, remaining, err = self.scan(lines)
        self.assertEqual(preserved, [])
        self.assertEqual(err, "")

    def test_user_fence_still_preserved(self):
        lines = ["<!-- x -->", "",
                 "::: {.callout}", "hand-added", ":::", ""]
        preserved, _, err = self.scan(lines)
        self.assertEqual(preserved,
                         [("<!-- x -->",
                           ["::: {.callout}", "hand-added", ":::"])])
        self.assertEqual(err, "")

    def test_unterminated_user_fence_warns_with_label(self):
        # a genuinely unterminated user fence is real data loss
        # (the re-render drops it): warn, and name the page
        lines = ["::: {.callout}", "hand-added", ""]
        preserved, _, err = self.scan(lines, label="person/I1.md")
        self.assertEqual(preserved, [])
        self.assertIn("person/I1.md", err)
        self.assertIn("unterminated fence", err)
        self.assertIn("::: {.callout}", err)


class PointerMapping(unittest.TestCase):
    """#33: front-matter pointers are written %%key%%.

    Pandoc parses @key@-shaped strings as citations, so record
    mirrors written for renderers must not carry them: yaml_value
    maps pointers at the YAML boundary, gedcom_value maps them
    back - and old-style hand-written @key@ values still parse.
    """

    def test_pointer_emission_and_roundtrip(self):
        s = yamlged.scalar("@I30@")
        self.assertEqual(s, '"%%I30%%"')
        self.assertEqual(yamlged.parse_scalar_inline(s), "@I30@")

    def test_non_pointers_unchanged(self):
        for v in ("Oddvar /Schaathun/", "victor@sinside.net",
                  "page: 17", "50%", "@"):
            self.assertEqual(
                yamlged.parse_scalar_inline(yamlged.scalar(v)), v)

    def test_percent_text_is_not_reversed(self):
        # inner must be letter-first: a genuine %%50%% text value
        # cannot collide with the pointer mapping
        self.assertEqual(
            yamlged.parse_scalar_inline(yamlged.scalar("%%50%%")),
            "%%50%%")

    def test_old_style_pointer_still_parses(self):
        self.assertEqual(
            yamlged.parse_scalar_inline('"@I30@"'), "@I30@")

    def test_record_frontmatter_maps_pointers(self):
        rec = ("INDI", "",
               [("FAMS", "@F1@", []), ("NOTE", "@N1@", [])])
        fm = "\n".join(yamlged.record_frontmatter("@I1@", rec))
        self.assertNotIn("@F1@", fm)
        self.assertIn('"%%F1%%"', fm)
        # and the parse restores the GEDCOM pointers
        parsed = yamlged.parse_frontmatter(fm)
        values = [v for tag, v, _ in parsed["record"]]
        self.assertEqual(values, ["@F1@", "@N1@"])


class QuartoDefaults(unittest.TestCase):
    """The generated _quarto.yml: preview must nest under project.

    A top-level preview key is silently ignored by Quarto, which
    then listens on a random port - pin the correct shape.
    """

    def test_preview_nested_under_project(self):
        self.assertRegex(mkmarkdown.QUARTO_YML, r"(?m)^  preview:")
        self.assertNotRegex(mkmarkdown.QUARTO_YML, r"(?m)^preview:")

    def test_defaults_carry_lang_and_bibliography(self):
        # pyged writes only what it needs to write; the language
        # and bibliography choices live in _quarto.yml (the
        # user's to change), not in the pages
        self.assertRegex(mkmarkdown.QUARTO_YML,
                         r"(?m)^lang: nn$")
        self.assertRegex(mkmarkdown.QUARTO_YML,
                         r"(?m)^bibliography: bibliography\.bib$")

    def test_notice_for_misplaced_preview(self):
        # an existing user-owned file with a top-level preview key
        # gets a stderr note, never a rewrite
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "_quarto.yml")
            with open(p, "w", encoding="utf-8") as f:
                f.write("project:\n  type: website\n"
                        "preview:\n  port: 4242\n")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                mkmarkdown.write_quarto(tmp)
            with open(p, encoding="utf-8") as f:
                self.assertEqual(f.read(),
                                 "project:\n  type: website\n"
                                 "preview:\n  port: 4242\n")
        self.assertIn("project:", err.getvalue())
        self.assertIn("preview", err.getvalue())


class ReversibilityGuard(unittest.TestCase):
    """A shared note whose body encoding is not exactly reversible
    renders display-only - no editable copy marker (the guard that
    caught the silent-loss bug in the first implementation)."""

    @classmethod
    def setUpClass(cls):
        # a note value whose line ends with a backslash cannot be
        # encoded reversibly in a copy block (the trailing
        # backslash would read back as a hard break), so other
        # pages render the copy display-only - no editable copy
        # marker, no silent loss
        ged = TINY_GED.replace(
            "0 @N1@ NOTE Shared note text.",
            "0 @N1@ NOTE Shared note text ending in backslash\\")
        cls.gpath, cls.vault, cls.tmp = mini_vault(ged)
        copies = {}
        reconstruct.load_vault(cls.vault, copies)
        cls.copies = copies
        cls.head, cls.records = reconstruct.load_vault(cls.vault)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_no_copy_marker_for_nonreversible(self):
        self.assertNotIn("@N1@", self.copies)
        body = ""
        for sub in ("person", "family"):
            d = os.path.join(self.vault, sub)
            for fn in os.listdir(d):
                body += open(os.path.join(d, fn),
                             encoding="utf-8").read()
        self.assertNotIn("<!-- copy src=", body)

    def test_still_a_mirror(self):
        vault_text = yamlged.emit_gedcom(self.head, self.records)
        master_canon = yamlged.canonicalise(
            open(self.gpath, encoding="utf-8", newline="").read())
        self.assertEqual(vault_text, master_canon)


class ProvenanceBox(unittest.TestCase):
    """CHAN > NOTE provenance renders in a bottom callout box."""

    @classmethod
    def setUpClass(cls):
        ged = TINY_GED.replace(
            "1 FAMS @F1@\r\n1 NOTE @N1@\r\n0 @I2@",
            "1 FAMS @F1@\r\n1 CHAN\r\n2 DATE 2 JAN 2020\r\n"
            "2 NOTE webtrees: georg\r\n1 NOTE @N1@\r\n0 @I2@").replace(
            "1 CHAN\r\n2 DATE 1 JAN 2020\r\n0 @S1@",
            "1 CHAN\r\n2 DATE 1 JAN 2020\r\n"
            "2 NOTE webtrees: admin\r\n0 @S1@")
        cls.gpath, cls.vault, cls.tmp = mini_vault(ged)
        cls.head, cls.records = reconstruct.load_vault(cls.vault)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_box_on_person_page(self):
        page = open(os.path.join(self.vault, "person", "I1.md"),
                    encoding="utf-8").read()
        self.assertIn('::: {.callout-note .provenance '
                      'title="Endra i webtrees"}', page)
        self.assertIn("\ngeorg\n", page)
        # last non-empty line closes the box
        lines = [l for l in page.rstrip("\n").split("\n") if l]
        self.assertEqual(lines[-1], ":::")

    def test_not_in_merknadar(self):
        page = open(os.path.join(self.vault, "person", "I1.md"),
                    encoding="utf-8").read()
        body = page.split("---\n", 2)[2]
        # in the body the value shows once (in the box)
        self.assertEqual(body.count("webtrees"), 1)
        self.assertIn("Endra i webtrees", body)
        # and the notes section is not where it is
        self.assertNotIn("## Merknadar\n\nwebtrees", body)

    def test_front_matter_inline_value(self):
        page = open(os.path.join(self.vault, "person", "I1.md"),
                    encoding="utf-8").read()
        fm = page.split("---\n")[1]
        self.assertIn('NOTE: "webtrees: georg"', fm)
        self.assertNotIn("body: n", fm.split("CHAN")[1].split(")")[0]
                         if "body:" in fm else "")

    def test_note_page_box_stripped_from_value(self):
        page = open(os.path.join(self.vault, "note", "N1.md"),
                    encoding="utf-8").read()
        self.assertIn('title="Endra i webtrees"', page)
        # the note value itself round-tripped unchanged
        self.assertEqual(self.records["@N1@"][1], "Shared note text.")

    def test_mirror(self):
        vault_text = yamlged.emit_gedcom(self.head, self.records)
        master_canon = yamlged.canonicalise(
            open(self.gpath, encoding="utf-8", newline="").read())
        self.assertEqual(vault_text, master_canon)

    def test_box_not_preserved_as_fence(self):
        from pyged import mkmarkdown
        page = open(os.path.join(self.vault, "person", "I1.md"),
                    encoding="utf-8").read()
        body = page.split("---\n", 2)[2]
        preserved, _ = mkmarkdown.extract_fences(
            body.rstrip("\n").split("\n"))
        self.assertEqual(preserved, [])

    def test_generic_title_without_prefix(self):
        from pyged import mkmarkdown
        rec = ["INDI", "@I9@", [["CHAN", "",
                                [["NOTE", "edited by hand", []]]]]]
        b = mkmarkdown.provenance_blocks(rec)
        self.assertIn('title="Proveniens"', b[0])
        self.assertIn("edited by hand", b[1])

    def test_opencode_title(self):
        from pyged import mkmarkdown
        rec = ["INDI", "@I9@", [["CHAN", "",
                                [["NOTE", "opencode/georg", []]]]]]
        b = mkmarkdown.provenance_blocks(rec)
        self.assertIn('title="Endra med opencode"', b[0])
        self.assertIn("georg", b[1])


class InlineCitations(unittest.TestCase):
    """Kjelder lists the source title inline, not just the link
    (issue 23)."""

    @classmethod
    def setUpClass(cls):
        ged = TINY_GED.replace(
            "1 FAMS @F1@\r\n1 NOTE @N1@\r\n0 @I2@",
            "1 FAMS @F1@\r\n1 SOUR @S1@\r\n1 NOTE @N1@\r\n0 @I2@").replace(
            "1 CHIL @I3@\r\n0 @N1@",
            "1 CHIL @I3@\r\n1 SOUR @S1@\r\n2 PAGE 42\r\n0 @N1@")
        cls.gpath, cls.vault, cls.tmp = mini_vault(ged)
        cls.head, cls.records = reconstruct.load_vault(cls.vault)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_person_kilder_cites(self):
        page = open(os.path.join(self.vault, "person", "I1.md"),
                    encoding="utf-8").read()
        self.assertIn("## Kjelder", page)
        self.assertIn("- [S1](../source/S1.md) [@S1]", page)

    def test_family_kilder_keeps_page_ref(self):
        page = open(os.path.join(self.vault, "family", "F1.md"),
                    encoding="utf-8").read()
        self.assertIn("- [S1](../source/S1.md) [@S1, 42]", page)

    def test_mirror(self):
        vault_text = yamlged.emit_gedcom(self.head, self.records)
        master_canon = yamlged.canonicalise(
            open(self.gpath, encoding="utf-8", newline="").read())
        self.assertEqual(vault_text, master_canon)


if __name__ == "__main__":
    unittest.main()
