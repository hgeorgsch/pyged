# -*- coding: utf-8 -*-
"""The LaTeX report generator (issue #29): driver modules, cite
and BibTeX key agreement, builder options, and graceful refusals.

The output compiles with the repo's texinputs/ (llbook) - proven
manually with pdflatex+bibtex (reports) and lualatex (graphs);
these tests pin the generator's invariants without running TeX.
"""

import contextlib
import io
import os
import re
import shutil
import tempfile
import unittest

from pyged import mkgraph, mkline, mkreport, mktexline
from pyged.gedcom import Gedcom
from pyged.report import Report
from pyged.report.tex import (char_escape, makeBibtex,
                              makeBibtexMisc, texBuilder,
                              texChapterBuilder)
from pyged.tests.fixtures import (DEATH_GED, REPORT_GED, TINY_GED)

SCRATCH = "/tmp/opencode" if os.path.isdir("/tmp/opencode") else None

CITE_RE = re.compile(r"\\cite(?:\[[^\]]*\])?\{([^}]+)\}")
BIBKEY_RE = re.compile(r"@\w+\{([^,]+),")


def run(main, argv):
    """Run a driver quietly; return its exit code."""
    with contextlib.redirect_stdout(io.StringIO()):
        return main(argv)


class BuilderOptions(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgtex-")

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def test_graphicspath_and_author_in_standalone_preamble(self):
        p = os.path.join(self.tmp, "r.tex")
        b = texBuilder(p, author="Test Author", graphicspath="media")
        b.preamble("Tittel")
        b.postamble()
        with open(p, encoding="utf-8") as f:
            t = f.read()
        self.assertIn("\\graphicspath{{media/}}", t)
        self.assertIn("\\author{Test Author}", t)

    def test_graphicspath_is_a_comment_in_chapters(self):
        """\\graphicspath is preamble-only; a chapter file lands in
        the document body and must not break the build."""
        p = os.path.join(self.tmp, "c.tex")
        b = texChapterBuilder(p, headertype="chapter",
                             graphicspath="media")
        b.preamble("Kapittel")
        b.postamble()
        with open(p, encoding="utf-8") as f:
            t = f.read()
        self.assertIn("% \\graphicspath{{media/}}", t)
        self.assertNotIn("\n\\graphicspath", t)


class BibtexKeys(unittest.TestCase):

    def test_misc_key_without_at(self):
        """The @misc fallback writes the key as the bare xref,
        matching the \\cite keys (companion to the 7900a0b fix)."""
        self.assertTrue(makeBibtexMisc("@S9@", title="T")
                       .startswith("@misc{S9,"))

    def test_bibtex_from_tex_entry(self):
        tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgtex-")
        try:
            gpath = os.path.join(tmp, "r.ged")
            with open(gpath, "w", encoding="utf-8", newline="") as f:
                f.write(REPORT_GED)
            g = Gedcom(gpath)
            bib = makeBibtex(g.get("@S2@"))
            self.assertTrue(bib.startswith("@book{S2,"))
            self.assertIn("author = {A. Author}", bib)
        finally:
            shutil.rmtree(tmp, True)


class Stamtavle(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgtex-")
        cls.gpath = os.path.join(cls.tmp, "r.ged")
        with open(cls.gpath, "w", encoding="utf-8", newline="") as f:
            f.write(REPORT_GED)
        cls.tex = os.path.join(cls.tmp, "s.tex")
        argv = ["-i", cls.gpath, "-I", "@I1@", "-N", "3",
                "-o", cls.tex,
                "--media-dir", "media", "--author", "Test Author"]
        cls.rc = run(mkreport.main, argv)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_runs_and_writes(self):
        self.assertEqual(self.rc, 0)
        with open(self.tex, encoding="utf-8") as f:
            self.assertIn("\\PersonHeader", f.read())

    def test_cite_keys_match_bib_keys(self):
        with open(self.tex, encoding="utf-8") as f:
            tex = f.read()
        with open(self.tex[:-4] + ".bib", encoding="utf-8") as f:
            bib = f.read()
        cites = set(CITE_RE.findall(tex))
        bibkeys = set(BIBKEY_RE.findall(bib))
        self.assertTrue(cites, "no citations in the report")
        self.assertTrue(cites <= bibkeys, cites - bibkeys)
        self.assertFalse(any("@" in c for c in cites))
        self.assertNotIn("@misc{@", bib)

    def test_both_bibtex_paths_exercised(self):
        """S1 (no _TEX) emits @misc; S2 (_TEX) passes through."""
        with open(self.tex[:-4] + ".bib", encoding="utf-8") as f:
            bib = f.read()
        self.assertIn("@misc{S1,", bib)
        self.assertIn("@book{S2,", bib)


class DeathNarration(unittest.TestCase):
    """#5: the dagger is emitted only where the report narrates a
    death (event listings, child lines); the word «død» in prose
    (døde, dødsannonse) rides through verbatim."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgtex-")
        cls.gpath = os.path.join(cls.tmp, "d.ged")
        with open(cls.gpath, "w", encoding="utf-8", newline="") as f:
            f.write(DEATH_GED)
        cls.tex = os.path.join(cls.tmp, "d.tex")
        argv = ["-o", cls.tex, "-i", cls.gpath, "-I", "@I1@",
                "--media-dir", "none"]
        cls.rc = run(mkreport.main, argv)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    @staticmethod
    def flat():
        with open(DeathNarration.tex, encoding="utf-8") as f:
            return re.sub(r"\s+", " ", f.read())

    def test_dagger_at_death_event(self):
        # I1's own death, narrated in the vitals of her entry
        self.assertRegex(self.flat(),
                         r"\$\\dagger\$ 15\.\\ april 1950")

    def test_dagger_in_child_line(self):
        # I3's death on the child line of I1's family section
        self.assertRegex(self.flat(),
                         r"\$\\dagger\$ 3\.\\ mars 1975")

    def test_prose_død_words_verbatim(self):
        tex = self.flat()
        self.assertIn("Han døde i Bergen, sjå dødsannonse.", tex)
        self.assertNotIn("$\\dagger$e", tex)
        self.assertNotIn("$\\dagger$sannonse", tex)

    def test_char_escape_never_rewrites_død(self):
        for s in ("død", "døde", "dødsannonse", "avdød",
                  "Må vera død"):
            self.assertEqual(char_escape(s), s)

    def test_death_narrated_last(self):
        # #6: death leaves the vitals paragraph and is narrated
        # after the life events, with burial after it - the
        # occupation has no date, so chronological sorting alone
        # would put it after the dated death
        tex = self.flat()
        occu = tex.index("ontør")   # capitalised at sentence start
        deat = tex.index("$\\dagger$")
        buri = tex.index("gravlagd")
        self.assertLess(occu, deat,
                        "occupation must precede the death")
        self.assertLess(deat, buri,
                        "death must precede the burial")


class SharedHistoryBook(unittest.TestCase):
    """#3: reports sharing one history dict form one book; an
    individual reported in an earlier file is cross-referenced
    (hyperlinked repeat header) instead of duplicated."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgtex-")
        cls.gpath = os.path.join(cls.tmp, "x.ged")
        with open(cls.gpath, "w", encoding="utf-8", newline="") as f:
            f.write(TINY_GED)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def chapter(self, out, xrefs, history):
        """Write one chapter file with its own Report."""
        tex = os.path.join(self.tmp, out)
        g = Gedcom(self.gpath)
        r = Report(g, texChapterBuilder(tex, headertype="section"),
                   history=history)
        r.indireport(xrefs, header="Test")
        with open(tex, encoding="utf-8") as f:
            return f.read()

    def test_cross_file_reference(self):
        h = {}
        a = self.chapter("a.tex", ["@I1@", "@I3@"], h)
        b = self.chapter("b.tex", ["@I3@"], h)
        self.assertIn("\\PersonHeader{2}{C Test}{@I3@}", a)
        # chapter b cross-references the entry in chapter a:
        # the original number, hyperlinked to the entry's label
        self.assertIn("\\PersonRepeat{2}{1}{C Test}{@I3@}", b)
        self.assertNotIn("\\PersonHeader", b)
        self.assertNotIn("dotter til", b)  # no duplicated biography

    def test_passing_reference_hyperlinked(self):
        a = self.chapter("a.tex", ["@I1@", "@I3@"], {})
        # I3's entry names her mother in passing; the reference
        # to I1's entry (number 1) is hyperlinked to its label
        self.assertIn("(\\hyperref[@I1@]{\\textsc{1}})", a)

    def test_same_file_repeat_unchanged(self):
        # within one report, a repeated individual still gets the
        # repeat header pointing at its own first entry
        a = self.chapter("a.tex", ["@I3@", "@I3@"], {})
        self.assertIn("\\PersonHeader{1}{C Test}{@I3@}", a)
        self.assertIn("\\PersonRepeat{1}{2}{C Test}{@I3@}", a)


class DirectLine(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgtex-")
        cls.gpath = os.path.join(cls.tmp, "r.ged")
        with open(cls.gpath, "w", encoding="utf-8", newline="") as f:
            f.write(REPORT_GED)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_mkline_writes_the_line(self):
        out = os.path.join(self.tmp, "line.txt")
        rc = run(mkline.main,
                 ["-i", self.gpath, "-I", "@I1@", "-T", "@I3@",
                  "-o", out])
        self.assertEqual(rc, 0)
        with open(out, encoding="utf-8") as f:
            self.assertRegex(f.read(), r"^1\. ")

    def test_mkline_refuses_non_descendant(self):
        rc = run(mkline.main,
                 ["-i", self.gpath, "-I", "@I1@", "-T", "@I4@"])
        self.assertEqual(rc, 2)

    def test_mktexline_writes_chapter(self):
        out = os.path.join(self.tmp, "l.tex")
        rc = run(mktexline.main,
                 ["-i", self.gpath, "-I", "@I1@", "-T", "@I3@",
                  "-o", out])
        self.assertEqual(rc, 0)
        with open(out, encoding="utf-8") as f:
            self.assertIn("Anna", f.read())

    def test_mktexline_refuses_non_descendant(self):
        out = os.path.join(self.tmp, "bad.tex")
        rc = run(mktexline.main,
                 ["-i", self.gpath, "-I", "@I1@", "-T", "@I4@",
                  "-o", out])
        self.assertEqual(rc, 2)

    def test_mkgraph_runs(self):
        out = os.path.join(self.tmp, "g.tex")
        rc = run(mkgraph.main,
                 ["-i", self.gpath, "-I", "@I1@", "-T", "@I3@",
                  "-o", out])
        self.assertEqual(rc, 0)
        with open(out, encoding="utf-8") as f:
            self.assertIn("\\graph", f.read())

    def test_mkgraph_refuses_non_descendant(self):
        rc = run(mkgraph.main,
                 ["-i", self.gpath, "-I", "@I1@", "-T", "@I4@"])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
