# -*- coding: utf-8 -*-
"""Media rendering: staging (#25), media pages (#26), the source
artifact section (#27), person/family embeds (#28).

All media content is display-only body text - the front-matter
mirrors are untouched - so the roundtrip proofs must stay green
with media on; one test asserts exactly that, and one that refresh
stays a fixpoint (the staging decisions live in the vault itself).
"""

import contextlib
import io
import os
import shutil
import unittest

from pyged import mkmarkdown
from pyged import refresh
from pyged import reconstruct
from pyged.gedcom import yamlged
from pyged.tests.fixtures import MEDIA_GED, PNG_BYTES, media_vault


def body(vault, page):
    """The body (below the front matter) of a vault page."""
    with open(os.path.join(vault, *page.split("/")),
              encoding="utf-8") as f:
        return f.read().split("---\n", 2)[2]


class Staging(unittest.TestCase):
    """#25: only referenced files are staged, write-if-changed."""

    @classmethod
    def setUpClass(cls):
        cls.gpath, cls.vault, cls.mdir, cls.tmp = media_vault()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_referenced_files_staged(self):
        staged = os.path.join(self.vault, "media-files")
        for rel in ("photos/test1.jpg", "photos/test3.jpg",
                    "docs/test2.docx", "docs/test4.pdf",
                    "docs/M2-image1.png"):
            self.assertTrue(os.path.exists(os.path.join(staged, rel)),
                            rel)

    def test_staged_bytes_match_source(self):
        p = os.path.join(self.vault, "media-files", "photos",
                         "test1.jpg")
        with open(p, "rb") as f:
            self.assertEqual(f.read(), PNG_BYTES)

    def test_unreferenced_file_not_staged(self):
        self.assertFalse(os.path.exists(os.path.join(
            self.vault, "media-files", "photos", "unref.jpg")))

    def test_second_render_copies_nothing(self):
        """Re-renders must not touch staged files (mtime stable)."""
        p = os.path.join(self.vault, "media-files", "photos",
                         "test1.jpg")
        before = os.stat(p).st_mtime_ns
        with contextlib.redirect_stdout(io.StringIO()):
            mkmarkdown.main([self.gpath, "-o", self.vault,
                             "--media-dir", self.mdir])
        self.assertEqual(os.stat(p).st_mtime_ns, before)

    def test_gitignore_lists_media_files(self):
        with open(os.path.join(self.vault, ".gitignore"),
                  encoding="utf-8") as f:
            self.assertIn("media-files/", f.read())

    def test_cluster_render_stages_only_cluster_media(self):
        """A cluster without media links stages nothing."""
        _, vault, _, tmp = media_vault(only="@I4@")
        try:
            staged = os.path.join(vault, "media-files")
            self.assertFalse(os.path.isdir(staged)
                             and os.listdir(staged))
        finally:
            shutil.rmtree(tmp, True)

    def test_missing_file_renders_note(self):
        ged = MEDIA_GED.replace(
            "0 TRLR",
            "0 @M6@ OBJE\r\n1 FILE photos/gone.jpg\r\n"
            "2 FORM jpg\r\n3 TYPE photo\r\n0 TRLR")
        _, vault, _, tmp = media_vault(ged_text=ged)
        try:
            self.assertIn("fila er ikkje stasjona",
                          body(vault, "media/M6.md"))
        finally:
            shutil.rmtree(tmp, True)


class MediaPages(unittest.TestCase):
    """#26: the media page shows the artifact itself."""

    @classmethod
    def setUpClass(cls):
        _, cls.vault, _, cls.tmp = media_vault()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_image_page_embeds(self):
        b = body(self.vault, "media/M1.md")
        self.assertIn("**Testbilete**", b)
        self.assertIn("![](../media-files/photos/test1.jpg)", b)

    def test_docx_page_transcribes(self):
        b = body(self.vault, "media/M2.md")
        self.assertIn("::: {.source-text}", b)
        self.assertIn("Første avsnitt.\n\nAndre avsnitt.", b)
        self.assertIn("![M2-image1.png]"
                      "(../media-files/docs/M2-image1.png)", b)
        self.assertIn("[last ned](../media-files/docs/test2.docx)", b)

    def test_pdf_page_links(self):
        b = body(self.vault, "media/M4.md")
        self.assertIn("[last ned](../media-files/docs/test4.pdf)", b)

    def test_url_page_links_externally(self):
        b = body(self.vault, "media/M5.md")
        self.assertIn("(https://example.com/pic.jpg)", b)
        self.assertNotIn("media-files", b)


class SourceArtifacts(unittest.TestCase):
    """#27: source pages render their OBJE artifacts and list the
    media records citing them."""

    @classmethod
    def setUpClass(cls):
        _, cls.vault, _, cls.tmp = media_vault()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_vedlegg_transcribes_docx(self):
        b = body(self.vault, "source/S1.md")
        self.assertIn("## Vedlegg", b)
        self.assertIn("**Testdokument**", b)
        self.assertIn("Første avsnitt.", b)
        self.assertIn("[heile dokumentet](../media/M2.md)", b)
        self.assertIn("[last ned](../media-files/docs/test2.docx)", b)

    def test_citing_media_listed_as_related(self):
        b = body(self.vault, "source/S1.md")
        self.assertIn("## Tilknytta media", b)
        self.assertIn("- [Testbilete](../media/M1.md)", b)


class PersonEmbeds(unittest.TestCase):
    """#28: level-1 OBJE links embed photos; _USE N and non-photos
    stay links."""

    @classmethod
    def setUpClass(cls):
        _, cls.vault, _, cls.tmp = media_vault()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_photo_embeds(self):
        b = body(self.vault, "person/I1.md")
        self.assertIn("## Media", b)
        # the caption carries the title; the alt stays empty so
        # pandoc does not nest an implicit figure in the float
        self.assertIn("![](../media-files/photos/test1.jpg)", b)

    def test_photo_is_a_captioned_figure(self):
        # #31: the embed pairs the image with title and NOTE as a
        # crossreferenceable Quarto figure
        b = body(self.vault, "person/I1.md")
        self.assertIn("::: {#fig-M1}", b)
        self.assertIn("**Testbilete.** Frå venstre Anna og Bo", b)
        self.assertIn(":::", b)

    def test_media_page_shows_note_caption(self):
        # the media page already titles the image in bold; the
        # NOTE becomes the figure caption there
        b = body(self.vault, "media/M1.md")
        self.assertIn("::: {#fig-M1}", b)
        self.assertIn("Frå venstre Anna og Bo", b)

    def test_pdf_stays_a_link(self):
        b = body(self.vault, "person/I1.md")
        self.assertIn("- [Testrapport](../media/M4.md)", b)
        self.assertNotIn("![Testrapport]", b)

    def test_use_n_excludes_the_embed(self):
        b = body(self.vault, "person/I2.md")
        self.assertIn("- [Skjult bilet](../media/M3.md)", b)
        self.assertNotIn("![Skjult bilet]", b)

    def test_docx_links_to_media_page(self):
        b = body(self.vault, "person/I2.md")
        self.assertIn("- [Testdokument](../media/M2.md)", b)


class RoundtripWithMedia(unittest.TestCase):
    """Media content is display-only: the mirror stays byte-exact
    and refresh stays a fixpoint."""

    @classmethod
    def setUpClass(cls):
        cls.gpath, cls.vault, _, cls.tmp = media_vault()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_mirror_byte_exact(self):
        head, records = reconstruct.load_vault(self.vault)
        vault_text = yamlged.emit_gedcom(head, records)
        master = yamlged.canonicalise(
            open(self.gpath, encoding="utf-8", newline="").read())
        self.assertEqual(vault_text, master)

    def test_refresh_is_fixpoint(self):
        import glob
        pages = glob.glob(os.path.join(self.vault, "**", "*.md"),
                          recursive=True)
        before = {p: os.stat(p).st_mtime_ns for p in pages}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            refresh.main([self.vault, "--check", self.gpath])
        self.assertIn("0 pages written", out.getvalue())
        after = {p: os.stat(p).st_mtime_ns for p in pages}
        self.assertEqual(before, after)
