# -*- coding: utf-8 -*-
"""relate: marry/child write both sides, stubs, aborts.

Ported from the step-8 battery (31 checks).
"""

import unittest

from pyged import integrity
from pyged import relate
from pyged.tests.fixtures import fam, famref, ind, links


def population(**over):
    """Four persons, sexes set, no families yet."""
    d = {"@P1@": ind("@P1@", "F"),
         "@P2@": ind("@P2@", "M"),
         "@P3@": ind("@P3@", "F"),
         "@P4@": ind("@P4@", "M")}
    d.update(over)
    return d


class Marry(unittest.TestCase):

    def test_marry_creates_family_both_sides(self):
        r = population()
        report = []
        relate._do_marry(r, "@P2@", "@P1@", report)
        fx = [x for x in r if r[x][0] == "FAM"]
        self.assertEqual(len(fx), 1)
        h, w, chil = famref(r, fx[0])
        self.assertEqual((h, w, chil), ("@P2@", "@P1@", []))
        self.assertEqual(links(r, "@P1@"), ([], [fx[0]]))
        self.assertEqual(links(r, "@P2@"), ([], [fx[0]]))

    def test_marry_already_couple_noop(self):
        r = population()
        r["@F1@"] = fam("@F1@", husb="@P2@", wife="@P1@")
        r["@P1@"] = ind("@P1@", "F", fams=["@F1@"])
        r["@P2@"] = ind("@P2@", "M", fams=["@F1@"])
        report = []
        relate._do_marry(r, "@P2@", "@P1@", report)
        self.assertEqual([x for x in r if r[x][0] == "FAM"],
                         ["@F1@"])
        self.assertTrue(any("already a couple" in m
                            for _, m in report))

    def test_marry_same_role_refuses(self):
        r = population()
        with self.assertRaises(relate.RelateError) as cm:
            relate._do_marry(r, "@P2@", "@P4@", [])
        self.assertIn("HUSB", str(cm.exception))

    def test_marry_no_sex_conflict(self):
        r = population()
        r["@P1@"] = ind("@P1@")            # no SEX
        with self.assertRaises(integrity.ConflictError):
            relate._do_marry(r, "@P2@", "@P1@", [])

    def test_marry_missing_person(self):
        r = population()
        with self.assertRaises(relate.RelateError) as cm:
            relate._do_marry(r, "@P2@", "@I9@", [])
        self.assertIn("no person", str(cm.exception))

    def test_marry_not_a_person(self):
        r = population()
        r["@X1@"] = fam("@X1@")
        with self.assertRaises(relate.RelateError):
            relate._do_marry(r, "@P2@", "@X1@", [])


class Child(unittest.TestCase):

    def test_child_to_family_both_sides(self):
        r = population()
        r["@F1@"] = fam("@F1@", husb="@P2@", wife="@P1@")
        report = []
        relate._do_child(r, "@F1@", "@P3@", None, report)
        self.assertEqual(links(r, "@P3@"), (["@F1@"], []))
        self.assertEqual(famref(r, "@F1@")[2], ["@P3@"])
        self.assertTrue(any("added child" in m for _, m in report))

    def test_child_already_there_noop(self):
        r = population()
        r["@F1@"] = fam("@F1@", chil=["@P3@"])
        r["@P3@"] = ind("@P3@", "F", famc=["@F1@"])
        report = []
        relate._do_child(r, "@F1@", "@P3@", None, report)
        self.assertTrue(any("already a child" in m
                            for _, m in report))

    def test_child_via_parent_single_family(self):
        r = population()
        r["@F1@"] = fam("@F1@", husb="@P2@", wife="@P1@")
        r["@P1@"] = ind("@P1@", "F", fams=["@F1@"])
        report = []
        relate._do_child(r, "@P1@", "@P3@", None, report)
        self.assertEqual(famref(r, "@F1@")[2], ["@P3@"])
        self.assertEqual(links(r, "@P3@"), (["@F1@"], []))

    def test_child_via_parent_two_families_refuses(self):
        r = population()
        r["@F1@"] = fam("@F1@", husb="@P2@", wife="@P1@")
        r["@F2@"] = fam("@F2@", husb="@P4@", wife="@P1@")
        r["@P1@"] = ind("@P1@", "F", fams=["@F1@", "@F2@"])
        with self.assertRaises(relate.RelateError) as cm:
            relate._do_child(r, "@P1@", "@P3@", None, [])
        self.assertIn("give the family xref", str(cm.exception))

    def test_child_via_parent_creates_family(self):
        r = population()
        report = []
        relate._do_child(r, "@P2@", "@P3@", None, report)
        fx = [x for x in r if r[x][0] == "FAM"]
        self.assertEqual(len(fx), 1)
        self.assertEqual(famref(r, fx[0]), ("@P2@", None, ["@P3@"]))
        self.assertEqual(links(r, "@P2@"), ([], [fx[0]]))

    def test_child_missing_without_new_refuses(self):
        r = population()
        r["@F1@"] = fam("@F1@", husb="@P2@", wife="@P1@")
        with self.assertRaises(relate.RelateError) as cm:
            relate._do_child(r, "@F1@", "@I9@", None, [])
        self.assertIn("--new", str(cm.exception))

    def test_child_new_stub(self):
        r = population()
        r["@F1@"] = fam("@F1@", husb="@P2@", wife="@P1@")
        report = []
        relate._do_child(r, "@F1@", "@I9@", "Erik /Ny/", report)
        self.assertIn("@I9@", r)
        name = [n for n in r["@I9@"][2] if n[0] == "NAME"][0]
        self.assertEqual(name[1], "Erik /Ny/")
        nested = [n[0] for n in name[2]]
        self.assertEqual(nested, ["GIVN", "SURN"])
        self.assertEqual(links(r, "@I9@"), (["@F1@"], []))

    def test_next_xref_never_reuses(self):
        r = population()
        r["@F1@"] = fam("@F1@")
        r["@F10@"] = fam("@F10@")
        self.assertEqual(relate._next_xref(r, "F"), "@F11@")
        r["@I7@"] = ind("@I7@", "F")
        self.assertEqual(relate._next_xref(r, "I"), "@I8@")


if __name__ == "__main__":
    unittest.main()
