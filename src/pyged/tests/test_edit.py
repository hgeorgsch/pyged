# -*- coding: utf-8 -*-
"""Patch language: replace/add/new/delete, HEAD stanzas, every sweeps.

Ported from the step-10 battery (16 checks) that qualified the
master-cleanup patch card.
"""

import unittest

from pyged.gedcom import edit

GED = "\n".join([
    "0 HEAD",
    "1 SOUR pyged",
    "1 DEST DISKETTE",
    "1 GEDC",
    "2 VERS 5.5.1",
    "0 @I1@ INDI",
    "1 NAME Anna /Test/",
    "1 SEX F",
    "1 CHAN",
    "2 DATE 01 JAN 2020",
    "3 TIME 10:00:00",
    "2 _WT_USER georg",
    "0 @I2@ INDI",
    "1 NAME Bo /Test/",
    "1 SEX M",
    "1 CHAN",
    "2 DATE 02 JAN 2020",
    "3 TIME 11:00:00",
    "0 @I3@ INDI",
    "1 NAME C /NoChan/",
    "0 @F1@ FAM",
    "1 HUSB @I2@",
    "1 CHIL @I99@",
    "1 CHAN",
    "2 DATE 03 JAN 2020",
    "2 _WT_USER georg",
    "2 _WT_USER dup",
    "0 TRLR",
])


def apply(patch, ged=GED, author=None):
    return edit.apply_patch(ged, patch, author=author)


class Delete(unittest.TestCase):

    def test_delete_by_value(self):
        t, ch = apply("--- @I1@ CHAN\ndelete _WT_USER georg\n")
        i1 = t.split("0 @I2@")[0]
        self.assertNotIn("_WT_USER", i1)
        self.assertNotIn("01 JAN 2020", t)      # CHAN touched

    def test_delete_missing_refuses(self):
        with self.assertRaises(edit.PatchError) as cm:
            apply("--- @I2@ CHAN\ndelete _WT_USER\n")
        self.assertIn("no _WT_USER", str(cm.exception))

    def test_delete_all_matches(self):
        t, ch = apply("--- @F1@ CHAN\ndelete _WT_USER\n")
        f1 = t.split("0 @F1@")[1]
        self.assertEqual(f1.count("_WT_USER"), 0)

    def test_delete_by_value_unique_match(self):
        t, ch = apply("--- @F1@ CHAN\ndelete _WT_USER georg\n")
        f1 = t.split("0 @F1@")[1]
        self.assertEqual(f1.count("_WT_USER"), 1)
        self.assertIn("dup", f1)

    def test_delete_ambiguous_refuses(self):
        dup = GED.replace("2 _WT_USER dup", "2 _WT_USER georg")
        with self.assertRaises(edit.PatchError) as cm:
            apply("--- @F1@ CHAN\ndelete _WT_USER georg\n", dup)
        self.assertIn("ambiguous", str(cm.exception))


class DeleteRecord(unittest.TestCase):

    """--- delete @X@ removes a whole record; refused while any
    line outside the block still points at the xref."""

    def test_delete_unreferenced(self):
        t, ch = apply("--- delete @I3@\n")
        self.assertNotIn("@I3@", t)
        self.assertIn("deleted record @I3@", ch)

    def test_delete_referenced_refuses(self):
        with self.assertRaises(edit.PatchError) as cm:
            apply("--- delete @I2@\n")
        self.assertIn("still referenced", str(cm.exception))

    def test_delete_after_redirect(self):
        t, ch = apply(
            "--- @F1@\nreplace HUSB\n  old @I2@\n  new @I1@\n"
            "--- delete @I2@\n")
        self.assertNotIn("@I2@", t)
        self.assertIn("HUSB @I1@", t)

    def test_delete_missing_record_refuses(self):
        with self.assertRaises(edit.PatchError) as cm:
            apply("--- delete @I99@\n")
        self.assertIn("no such record", str(cm.exception))


class AddQuotedAndAnchor(unittest.TestCase):

    """add with a quoted value is verbatim (commas and spaces);
    child values keep alignment spaces beyond the separating one;
    `before` may name another tag when no same-tag value matches."""

    def test_quoted_value_keeps_commas(self):
        t, ch = apply('--- @I3@\nadd NOTE "a, b, c"\n')
        self.assertIn("1 NOTE a, b, c", t)

    def test_quoted_value_with_aligned_children(self):
        t, ch = apply(
            '--- @I3@\nadd _TEX "book{S1,"\n'
            '  CONT    author = {A},\n  CONT }\n')
        self.assertIn("1 _TEX book{S1,", t)
        self.assertIn("2 CONT    author = {A},", t)
        self.assertIn("2 CONT }", t)

    def test_add_before_other_tag(self):
        t, ch = apply("--- @I1@\nadd NOTE x before CHAN\n")
        i1 = t.split("0 @I2@")[0]
        self.assertLess(i1.index("1 NOTE x"), i1.index("1 CHAN"))

    def test_add_before_no_anchor_refuses(self):
        with self.assertRaises(edit.PatchError) as cm:
            apply("--- @I1@\nadd NOTE x before NOPE\n")
        self.assertIn("cannot add", str(cm.exception))


class ChanAuthor(unittest.TestCase):

    """A touching patch with an author maintains the CHAN provenance
    NOTE: webtrees: <user> / opencode/<user> values are updated to
    the author, missing notes are added, foreign notes are kept."""

    def test_author_replaces_webtrees_note(self):
        ged = GED.replace("3 TIME 10:00:00\n2 _WT_USER georg",
                         "3 TIME 10:00:00\n2 NOTE webtrees: georg")
        t, ch = apply("--- @I1@\n", ged=ged, author="opencode/georg")
        i1 = t.split("0 @I2@")[0]
        self.assertIn("2 NOTE opencode/georg", i1)
        self.assertNotIn("webtrees: georg", i1)

    def test_author_adds_note_when_missing(self):
        t, ch = apply("--- @I2@\n", author="opencode/georg")
        i2 = t.split("0 @I2@")[1].split("0 @I3@")[0]
        self.assertIn("2 NOTE opencode/georg", i2)

    def test_author_on_new_chan(self):
        t, ch = apply("--- @I3@\n", author="opencode/georg")
        i3 = t.split("0 @I3@")[1].split("0 @F1@")[0]
        self.assertIn("1 CHAN", i3)
        self.assertIn("2 NOTE opencode/georg", i3)

    def test_author_on_new_record(self):
        t, ch = apply(
            "--- new @I9@ INDI\nNAME Nine /Test/\n",
            author="opencode/georg")
        i9 = t.split("0 @I9@")[1].split("0 TRLR")[0]
        self.assertIn("1 CHAN", i9)
        self.assertIn("2 NOTE opencode/georg", i9)

    def test_no_author_keeps_notes(self):
        t, ch = apply("--- @I2@\n")
        i2 = t.split("0 @I2@")[1].split("0 @I3@")[0]
        self.assertNotIn("NOTE", i2)

    def test_foreign_note_kept_and_ours_added(self):
        ged = GED.replace("3 TIME 10:00:00\n2 _WT_USER georg",
                         "3 TIME 10:00:00\n2 NOTE edited by hand")
        t, ch = apply("--- @I1@\n", ged=ged, author="opencode/georg")
        i1 = t.split("0 @I2@")[0]
        self.assertIn("2 NOTE edited by hand", i1)
        self.assertIn("2 NOTE opencode/georg", i1)


class Head(unittest.TestCase):

    def test_head_delete(self):
        t, ch = apply("--- HEAD\ndelete DEST\n")
        self.assertNotIn("DEST", t)


class Retag(unittest.TestCase):

    def test_retag_event_subtree_keeps_level(self):
        t, ch = apply(
            "--- @I1@ CHAN\nretag _WT_USER NOTE webtrees: {}\n")
        i1 = t.split("0 @I2@")[0]
        self.assertIn("2 NOTE webtrees: georg", i1)
        self.assertNotIn("_WT_USER", i1)
        self.assertIn("3 TIME", i1)             # DATE/TIME regenerated
        self.assertNotIn("01 JAN 2020", i1)     # explicit CHAN touch

    def test_retag_all_matches_with_template(self):
        t, ch = apply(
            "--- @F1@ CHAN\nretag _WT_USER NOTE webtrees: {}\n")
        f1 = t.split("0 @F1@")[1]
        self.assertEqual(f1.count("NOTE webtrees: "), 2)
        self.assertIn("webtrees: georg", f1)
        self.assertIn("webtrees: dup", f1)

    def test_retag_constant_template(self):
        t, ch = apply(
            "--- @I1@ CHAN\nretag _WT_USER NOTE x\n")
        self.assertIn("2 NOTE x", t)

    def test_retag_missing_refuses(self):
        with self.assertRaises(edit.PatchError) as cm:
            apply("--- @I2@ CHAN\nretag _WT_USER NOTE webtrees: {}\n")
        self.assertIn("no _WT_USER", str(cm.exception))

    def test_retag_sweep_lenient(self):
        # I3 has no CHAN: skipped silently; no CHAN dates touched
        t, ch = apply(
            "--- every CHAN\nretag _WT_USER NOTE webtrees: {}\n")
        self.assertNotIn("_WT_USER", t)
        self.assertIn("01 JAN 2020", t)
        self.assertIn("03 JAN 2020", t)
        self.assertTrue(any("(every CHAN)" in c for c in ch))


class EverySweep(unittest.TestCase):

    def test_sweep_lenient_no_chan_touch(self):
        t, ch = apply("--- every CHAN\ndelete _WT_USER\n")
        self.assertEqual(t.count("_WT_USER"), 0)
        self.assertIn("01 JAN 2020", t)         # historical dates kept
        self.assertIn("02 JAN 2020", t)
        self.assertIn("03 JAN 2020", t)
        self.assertIn("@I3@", t)                # no-CHAN record skipped
        self.assertTrue(any("(every CHAN)" in c for c in ch))

    def test_sweep_noop_tag(self):
        t, ch = apply("--- every DEAT\ndelete DATE\n")
        self.assertIn("DATE 01 JAN 2020", t)

    def test_sweep_duplicate_events(self):
        dup = GED.replace(
            "0 @I2@ INDI\n1 NAME Bo /Test/\n1 SEX M\n1 CHAN",
            "0 @I2@ INDI\n1 NAME Bo /Test/\n1 SEX M\n1 CHAN\n"
            "2 DATE 04 JAN 2020\n2 _WT_USER admin\n1 CHAN")
        t, ch = apply("--- every CHAN\ndelete _WT_USER\n", dup)
        self.assertEqual(t.count("_WT_USER"), 0)


class Regression(unittest.TestCase):

    def test_add_before_anchor(self):
        t, ch = apply("--- @F1@\nadd CHIL @I3@ before @I99@\n")
        self.assertIn("1 CHIL @I3@", t)
        self.assertLess(t.index("CHIL @I3@"), t.index("CHIL @I99@"))

    def test_add_nested_and_new(self):
        t, ch = apply(
            "--- @F1@\nadd MARR\n  DATE 1 JAN 2021\n\n"
            "--- new @I9@ INDI\nNAME New /Person/\nSEX F\n")
        self.assertIn("2 DATE 1 JAN 2021", t)
        self.assertIn("0 @I9@ INDI", t)
        self.assertIn("1 NAME New /Person/", t)


if __name__ == "__main__":
    unittest.main()
