# -*- coding: utf-8 -*-
"""Roundtrip: vault renders from GEDCOM and reconstructs to the
same file - the governing criterion, proven on synthetic data.
"""

import os
import shutil
import unittest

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


if __name__ == "__main__":
    unittest.main()
