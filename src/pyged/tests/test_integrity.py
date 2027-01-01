# -*- coding: utf-8 -*-
"""Referential integrity: reconcile() on synthetic record trees.

Ported from the step-7 battery (36 checks).
"""

import unittest

from pyged import integrity
from pyged.tests.fixtures import fam, ind

P = {"@P1@": ind("@P1@", "F"),
     "@P2@": ind("@P2@", "M"),
     "@P3@": ind("@P3@", "F"),
     "@P4@": ind("@P4@", "M")}


def base(missing=(), **over):
    """A complete little population; all link targets exist.
    `missing` drops records (to simulate vault-side deletion)."""
    d = {x: ind(x, rec[2][0][1]) for x, rec in P.items()
         if x not in missing}
    d.update(over)
    return d


def reconcile(vault, master, repair=False):
    return integrity.reconcile(vault, master, repair=repair)


class Establishment(unittest.TestCase):

    def test_person_side_famc(self):
        over = {"@P3@": ind("@P3@", "F", famc=["@F1@"]),
               "@F1@": fam("@F1@", husb="@P4@", wife="@P1@")}
        vault = base(**over)
        master = base(**{"@F1@": fam("@F1@", husb="@P4@",
                                     wife="@P1@")})
        rec, rep = reconcile(vault, master)
        chil = [n[1] for n in rec["@F1@"][2] if n[0] == "CHIL"]
        self.assertIn("@P3@", chil)
        self.assertTrue(any("added CHIL" in m for _, m in rep))

    def test_person_side_fams_role_from_sex(self):
        over = {"@P4@": ind("@P4@", "M", fams=["@F1@"]),
               "@F1@": fam("@F1@", wife="@P1@")}
        vault = base(**over)
        master = base(**{"@F1@": fam("@F1@", wife="@P1@")})
        rec, rep = reconcile(vault, master)
        husb = [n[1] for n in rec["@F1@"][2] if n[0] == "HUSB"]
        self.assertEqual(husb, ["@P4@"])
        self.assertTrue(any("HUSB" in m for _, m in rep))

    def test_family_side_establishment(self):
        over = {"@F1@": fam("@F1@", chil=["@P3@"])}
        vault = base(**over)
        master = base(**{"@F1@": fam("@F1@")})
        rec, rep = reconcile(vault, master)
        fc = [n[1] for n in rec["@P3@"][2] if n[0] == "FAMC"]
        self.assertEqual(fc, ["@F1@"])
        self.assertTrue(any("added FAMC" in m for _, m in rep))

    def test_second_famc_warns(self):
        over = {"@P3@": ind("@P3@", "F", famc=["@F0@"]),
                "@F0@": fam("@F0@", chil=["@P3@"]),
                "@F1@": fam("@F1@", chil=["@P3@"])}
        vault = base(**over)
        master = base(**{"@F0@": fam("@F0@", chil=["@P3@"]),
                         "@F1@": fam("@F1@")})
        rec, rep = reconcile(vault, master)
        fc = [n[1] for n in rec["@P3@"][2] if n[0] == "FAMC"]
        self.assertEqual(fc, ["@F0@", "@F1@"])
        self.assertTrue(any("adoption" in m for k, m in rep
                            if k == "warning"))


class RemovalPropagation(unittest.TestCase):

    def test_family_side_removal(self):
        over = {"@P3@": ind("@P3@", "F", famc=["@F1@"]),
               "@F1@": fam("@F1@", husb="@P4@", wife="@P1@")}
        vault = base(**over)
        master = base(**{"@P3@": ind("@P3@", "F", famc=["@F1@"]),
                         "@F1@": fam("@F1@", husb="@P4@", wife="@P1@",
                                     chil=["@P3@"])})
        rec, rep = reconcile(vault, master)
        fc = [n for n in rec["@P3@"][2] if n[0] == "FAMC"]
        self.assertEqual(fc, [])
        self.assertTrue(any("removed FAMC" in m for _, m in rep))

    def test_person_side_removal(self):
        over = {"@F1@": fam("@F1@", husb="@P4@", wife="@P1@")}
        vault = base(**over)
        master = base(**{"@P4@": ind("@P4@", "M", fams=["@F1@"]),
                         "@F1@": fam("@F1@", husb="@P4@", wife="@P1@")})
        rec, rep = reconcile(vault, master)
        husb = [n for n in rec["@F1@"][2] if n[0] == "HUSB"]
        self.assertEqual(husb, [])
        self.assertTrue(any("removed reference" in m for _, m in rep))


class DeletionCleanup(unittest.TestCase):

    def test_deleted_person(self):
        over = {"@F1@": fam("@F1@", chil=["@P3@"], husb="@P4@")}
        vault = base(missing=("@P3@",), **over)
        master = base(**{"@F1@": fam("@F1@", chil=["@P3@"],
                                     husb="@P4@")})
        rec, rep = reconcile(vault, master)
        chil = [n for n in rec["@F1@"][2] if n[0] == "CHIL"]
        self.assertEqual(chil, [])
        self.assertTrue(any("deleted" in m for _, m in rep))

    def test_deleted_family(self):
        over = {"@P3@": ind("@P3@", "F", famc=["@F1@"])}
        vault = base(**over)
        master = base(**{"@P3@": ind("@P3@", "F", famc=["@F1@"]),
                         "@F1@": fam("@F1@", chil=["@P3@"])})
        rec, rep = reconcile(vault, master)
        fc = [n for n in rec["@P3@"][2] if n[0] == "FAMC"]
        self.assertEqual(fc, [])
        self.assertTrue(any("deleted" in m for _, m in rep))


class Conflicts(unittest.TestCase):

    def test_dangling_pointer(self):
        vault = {"@P1@": ind("@P1@", "F", fams=["@F9@"])}
        with self.assertRaises(integrity.ConflictError) as cm:
            reconcile(vault, {})
        self.assertIn("no such record", "\n".join(cm.exception.report))

    def test_no_sex_spouse(self):
        over = {"@P1@": ind("@P1@", fams=["@F1@"]),
                "@F1@": fam("@F1@")}
        vault = base(**over)
        master = base(**{"@F1@": fam("@F1@")})
        with self.assertRaises(integrity.ConflictError) as cm:
            reconcile(vault, master)
        self.assertIn("no SEX", "\n".join(cm.exception.report))

    def test_occupied_role(self):
        over = {"@P4@": ind("@P4@", "M", fams=["@F1@"]),
               "@F1@": fam("@F1@", husb="@P2@", wife="@P1@")}
        vault = base(**over)
        master = base(**{"@F1@": fam("@F1@", husb="@P2@", wife="@P1@")})
        with self.assertRaises(integrity.ConflictError) as cm:
            reconcile(vault, master)
        self.assertIn("already has HUSB", "\n".join(cm.exception.report))

    def test_two_husb(self):
        over = {"@F1@": fam("@F1@", extra=[["HUSB", "@P4@", []],
                                           ["HUSB", "@P2@", []]])}
        vault = base(**over)
        with self.assertRaises(integrity.ConflictError) as cm:
            reconcile(vault, {})
        self.assertIn("HUSB", "\n".join(cm.exception.report))

    def test_duplicate_links_deduped(self):
        over = {"@P3@": ind("@P3@", "F", famc=["@F1@", "@F1@"]),
                "@F1@": fam("@F1@", chil=["@P3@", "@P3@"])}
        vault = base(**over)
        rec, rep = reconcile(vault, {})
        fc = [n[1] for n in rec["@P3@"][2] if n[0] == "FAMC"]
        chil = [n[1] for n in rec["@F1@"][2] if n[0] == "CHIL"]
        self.assertEqual(fc, ["@F1@"])
        self.assertEqual(chil, ["@P3@"])
        self.assertTrue(any("duplicate" in m for _, m in rep))


class InheritedOneSided(unittest.TestCase):

    def test_reported_not_fixed(self):
        over = {"@F1@": fam("@F1@", chil=["@P3@"])}
        vault = base(**over)
        master = base(**dict(over))
        rec, rep = reconcile(vault, master)
        fc = [n for n in rec["@P3@"][2] if n[0] == "FAMC"]
        self.assertEqual(fc, [])
        self.assertTrue(any("one-sided" in m and k == "error"
                            for k, m in rep))

    def test_repair_establishes_inverse(self):
        over = {"@F1@": fam("@F1@", chil=["@P3@"])}
        vault = base(**over)
        master = base(**dict(over))
        rec, rep = reconcile(vault, master, repair=True)
        fc = [n[1] for n in rec["@P3@"][2] if n[0] == "FAMC"]
        self.assertEqual(fc, ["@F1@"])
        self.assertTrue(any("added FAMC" in m for k, m in rep
                            if k == "fixed"))


if __name__ == "__main__":
    unittest.main()
