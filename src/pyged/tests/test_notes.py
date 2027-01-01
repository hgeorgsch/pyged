# -*- coding: utf-8 -*-
"""Shared-note copy consensus: never last-writer-wins.

Ported from the step-5 battery (27 checks).  Scenarios follow the
pinned semantics: stable; lone deviant copy is the edit; lone
deviant record decided by mtime, then by the master; genuinely
ambiguous -> hard conflict.
"""

import os
import shutil
import tempfile
import unittest

from pyged import refresh
from pyged import integrity
from pyged.tests.fixtures import ind
from pyged.tests.fixtures import SCRATCH


def setup_vault(persons=("@P1@",), note_text="old", mtimes=None):
    """A tmp vault with note/N1.md and person/Pn.md files whose
    mtimes are set from `mtimes` ({page-or-record: epoch})."""
    vault = tempfile.mkdtemp(dir=SCRATCH, prefix="pgnote-")
    os.makedirs(os.path.join(vault, "note"))
    os.makedirs(os.path.join(vault, "person"))
    pages = {"<record>": "note/N1.md"}
    for p in persons:
        pages[p] = "person/%s.md" % p[1:-1]
    for p, rel in pages.items():
        path = os.path.join(vault, rel)
        with open(path, "w", encoding="utf-8") as f:
            f.write("x\n")
        if mtimes and p in mtimes:
            os.utime(path, (mtimes[p], mtimes[p]))
    return vault, pages


def addCleanup_dir(tc, vault):
    tc.addCleanup(shutil.rmtree, vault, True)


class Consensus(unittest.TestCase):

    def setUp(self):
        self.records = {"@P1@": ind("@P1@", "F"),
                        "@P2@": ind("@P2@", "M"),
                        "@N1@": ["NOTE", "old text", []]}

    def consensus(self, copies, base=None, vault=None):
        base_recs = None
        if base is not None:
            base_recs = {"@N1@": ["NOTE", base, []]}
        return refresh.note_consensus(self.records, copies,
                                      base_recs, vault or "/nonexistent")

    def test_stable_no_report(self):
        rep = self.consensus({"@N1@": [("@P1@", "old text"),
                                       ("@P2@", "old text")]})
        self.assertEqual(rep, [])
        self.assertEqual(self.records["@N1@"][1], "old text")

    def test_lone_deviant_copy_is_the_edit(self):
        rep = self.consensus({"@N1@": [("@P1@", "new text"),
                                       ("@P2@", "old text")]})
        self.assertEqual(self.records["@N1@"][1], "new text")
        self.assertTrue(any("propagated" in m for _, m in rep))

    def test_two_agreeing_copies_no_witness_conflict(self):
        # all copies agree with each other but not with the
        # record: that is a record-side deviant, and majority
        # does NOT decide it - who moved last does, and here
        # nothing can order the edits (no mtimes, no master)
        with self.assertRaises(integrity.ConflictError):
            self.consensus({"@N1@": [("@P1@", "new text"),
                                     ("@P2@", "new text")]})

    def test_lone_deviant_record_older_copies_win(self):
        vault, _ = setup_vault(persons=("@P1@", "@P2@"),
                               mtimes={"<record>": 100,
                                       "@P1@": 200, "@P2@": 150})
        addCleanup_dir(self, vault)
        rep = self.consensus({"@N1@": [("@P1@", "new text"),
                                        ("@P2@", "new text")]},
                             vault=vault)
        self.assertEqual(self.records["@N1@"][1], "new text")

    def test_lone_deviant_record_newer_record_wins(self):
        vault, _ = setup_vault(persons=("@P1@", "@P2@"),
                               mtimes={"<record>": 300,
                                       "@P1@": 200, "@P2@": 150})
        addCleanup_dir(self, vault)
        rep = self.consensus({"@N1@": [("@P1@", "new text"),
                                        ("@P2@", "new text")]},
                             vault=vault)
        self.assertEqual(self.records["@N1@"][1], "old text")
        self.assertTrue(any("record-side" in m for _, m in rep))

    def test_record_deviant_master_ties(self):
        # mtimes cannot order; master saw the copies' value ->
        # the record moved -> record wins
        vault, _ = setup_vault(persons=("@P1@", "@P2@"),
                               mtimes={"<record>": 100,
                                       "@P1@": 100, "@P2@": 100})
        addCleanup_dir(self, vault)
        rep = self.consensus({"@N1@": [("@P1@", "new text"),
                                        ("@P2@", "new text")]},
                             base="new text", vault=vault)
        self.assertEqual(self.records["@N1@"][1], "old text")

    def test_record_deviant_master_saw_record(self):
        # master saw the record's value -> the copies moved ->
        # copies win
        vault, _ = setup_vault(persons=("@P1@", "@P2@"),
                               mtimes={"<record>": 100,
                                       "@P1@": 100, "@P2@": 100})
        addCleanup_dir(self, vault)
        rep = self.consensus({"@N1@": [("@P1@", "new text"),
                                        ("@P2@", "new text")]},
                             base="old text", vault=vault)
        self.assertEqual(self.records["@N1@"][1], "new text")

    def test_both_sides_deviant_conflict(self):
        with self.assertRaises(integrity.ConflictError) as cm:
            self.consensus({"@N1@": [("@P1@", "edit one"),
                                      ("@P2@", "edit two")]})
        msg = "\n".join(cm.exception.report)
        self.assertIn("conflicting texts", msg)
        self.assertIn("person/P1.md", msg)
        self.assertIn("person/P2.md", msg)

    def test_lone_record_deviant_no_witness_conflict(self):
        vault, _ = setup_vault(persons=("@P1@", "@P2@"),
                               mtimes={"<record>": 100,
                                       "@P1@": 100, "@P2@": 100})
        addCleanup_dir(self, vault)
        with self.assertRaises(integrity.ConflictError):
            self.consensus({"@N1@": [("@P1@", "new text"),
                                     ("@P2@", "new text")]},
                           vault=vault)      # no master base


class SingleCopy(unittest.TestCase):

    def setUp(self):
        self.records = {"@P1@": ind("@P1@", "F"),
                        "@N1@": ["NOTE", "old text", []]}

    def consensus(self, copies, base=None, vault=None):
        base_recs = None
        if base is not None:
            base_recs = {"@N1@": ["NOTE", base, []]}
        return refresh.note_consensus(self.records, copies,
                                      base_recs, vault or "/nonexistent")

    def test_copy_newer_wins(self):
        vault, _ = setup_vault(mtimes={"<record>": 100,
                                       "@P1@": 200})
        addCleanup_dir(self, vault)
        rep = self.consensus({"@N1@": [("@P1@", "new text")]},
                             vault=vault)
        self.assertEqual(self.records["@N1@"][1], "new text")

    def test_record_newer_wins(self):
        vault, _ = setup_vault(mtimes={"<record>": 200,
                                       "@P1@": 100})
        addCleanup_dir(self, vault)
        rep = self.consensus({"@N1@": [("@P1@", "new text")]},
                             vault=vault)
        self.assertEqual(self.records["@N1@"][1], "old text")

    def test_master_saw_copy_record_moved(self):
        vault, _ = setup_vault(mtimes={"<record>": 100,
                                       "@P1@": 100})
        addCleanup_dir(self, vault)
        rep = self.consensus({"@N1@": [("@P1@", "new text")]},
                             base="new text", vault=vault)
        self.assertEqual(self.records["@N1@"][1], "old text")

    def test_master_saw_record_copy_moved(self):
        vault, _ = setup_vault(mtimes={"<record>": 100,
                                       "@P1@": 100})
        addCleanup_dir(self, vault)
        rep = self.consensus({"@N1@": [("@P1@", "new text")]},
                             base="old text", vault=vault)
        self.assertEqual(self.records["@N1@"][1], "new text")

    def test_both_moved_conflict(self):
        vault, _ = setup_vault(mtimes={"<record>": 100,
                                       "@P1@": 100})
        addCleanup_dir(self, vault)
        with self.assertRaises(integrity.ConflictError):
            self.consensus({"@N1@": [("@P1@", "new text")]},
                           base="third text", vault=vault)

    def test_no_witness_conflict(self):
        with self.assertRaises(integrity.ConflictError) as cm:
            self.consensus({"@N1@": [("@P1@", "new text")]})
        self.assertIn("nothing can order",
                      "\n".join(cm.exception.report))


class MissingNote(unittest.TestCase):

    def test_copy_of_missing_note(self):
        records = {"@P1@": ind("@P1@", "F")}
        with self.assertRaises(integrity.ConflictError) as cm:
            refresh.note_consensus(
                records, {"@N1@": [("@P1@", "x")]}, None, "/x")
        self.assertIn("missing note", "\n".join(cm.exception.report))


if __name__ == "__main__":
    unittest.main()
