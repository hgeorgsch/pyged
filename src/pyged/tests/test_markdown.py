# -*- coding: utf-8 -*-
"""Vault display helpers (#30): GEDCOM date qualifiers render as
Norwegian prose instead of leaking raw.

All of it is display-only body text - the front-matter mirrors
keep the record verbatim - so the roundtrip proofs are untouched.
"""

import os
import shutil
import unittest

from pyged import mkmarkdown
from pyged.gedcom import Gedcom
from pyged.tests.fixtures import DATE_GED, SCRATCH, mini_vault


class Dates(unittest.TestCase):
    """norw_date: qualifiers, endpoints and periods (#30)."""

    def test_plain_and_year(self):
        self.assertEqual(mkmarkdown.norw_date("26 MAR 1913"),
                         "26. mars 1913")
        self.assertEqual(mkmarkdown.norw_date("1913"), "1913")

    def test_month_year_endpoint(self):
        self.assertEqual(mkmarkdown.norw_date("MAR 1938"),
                         "mars 1938")

    def test_qualifiers_take_full_dates(self):
        self.assertEqual(mkmarkdown.norw_date("ABT 4 JUL 1953"),
                         "om lag 4. juli 1953")
        self.assertEqual(mkmarkdown.norw_date("BEF 2 FEB 1899"),
                         "før 2. februar 1899")
        self.assertEqual(mkmarkdown.norw_date("AFT 1905"), "etter 1905")

    def test_bet_and(self):
        self.assertEqual(
            mkmarkdown.norw_date("BET 11 JAN 1967 AND 13 JAN 1967"),
            "mellom 11. januar 1967 og 13. januar 1967")

    def test_from_to_periods(self):
        self.assertEqual(
            mkmarkdown.norw_date("FROM 8 MAR 1938 TO 1943"),
            "frå 8. mars 1938 til 1943")
        self.assertEqual(
            mkmarkdown.norw_date("FROM 1 JAN 1900 TO 1905"),
            "frå 1. januar 1900 til 1905")
        self.assertEqual(mkmarkdown.norw_date("FROM 4 JUL 1953"),
                         "frå 4. juli 1953")
        self.assertEqual(mkmarkdown.norw_date("TO 1876"), "til 1876")
        self.assertEqual(mkmarkdown.norw_date("FROM ABT 1900"),
                         "frå om lag 1900")

    def test_year_only_period_unchanged(self):
        # the legacy form keeps its exact output
        self.assertEqual(mkmarkdown.norw_date("FROM 1900 TO 1910"),
                         "frå 1900 til 1910")


class DatePages(unittest.TestCase):
    """Rendered pages: FROM/TO events speak Norwegian (#30)."""

    @classmethod
    def setUpClass(cls):
        cls.gpath, cls.vault, cls.tmp = mini_vault(DATE_GED)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def body(self, page):
        with open(os.path.join(self.vault, *page.split("/")),
                  encoding="utf-8") as f:
            return f.read().split("---\n", 2)[2]

    def test_residence_period_renders(self):
        b = self.body("person/I1.md")
        self.assertIn("frå 1. januar 1900 til 1905", b)
        self.assertNotIn("FROM", b)

    def test_month_year_from_renders(self):
        b = self.body("person/I4.md")
        self.assertIn("frå mars 1938", b)
        self.assertNotIn("FROM MAR", b)

    def test_occupation_renders_employer(self):
        # #34: the AGNC child joins the occupation line
        b = self.body("person/I4.md")
        self.assertIn("Yrke: montør ved BMV: frå mars 1938", b)


if __name__ == "__main__":
    unittest.main()
