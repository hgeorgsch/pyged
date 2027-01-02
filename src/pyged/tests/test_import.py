# -*- coding: utf-8 -*-
"""The text import tools (issue #24): the mkrecords API and the
importtext driver, ported to py3 and importable.

The smoke proofs from the port are pinned here: both text formats
import, the output reparses as valid GEDCOM, REFN values come out
clean, and a missing source citation writes no empty SOUR lines.
"""

import contextlib
import io
import os
import shutil
import tempfile
import unittest

from pyged import importtext
from pyged.gedcom import Gedcom

SCRATCH = "/tmp/opencode" if os.path.isdir("/tmp/opencode") else None

BASE_GED = "0 HEAD\r\n1 CHAR UTF-8\r\n0 TRLR\r\n"

# numbered ancestors; fields are ;-separated: name, (birth-death),
# <REFN>, [gender], free-text notes
AHN = ("1. Anna /Test/; (1900-1990)\n"
       "2. Ola /Test/; (1870-1930); <ola>; [M]\n"
       "3. Kari /Test/; (1875-)\n")

# descendant list: directives (source./page.), a new couple (. and
# gm.), and their children (numbered)
DESC = ("source. @S17@\n"
        "page. side 32\n"
        ". Ola /Test/; <ola>; [M]\n"
        "gm. Kari /Test/; (1875-); [F]\n"
        "1. Anna /Test/; (1900-1990)\n")


def run_main(argv):
    with contextlib.redirect_stdout(io.StringIO()):
        return importtext.main(argv)


class Import(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgimp-")
        self.base = os.path.join(self.tmp, "base.ged")
        with open(self.base, "w", encoding="utf-8", newline="") as f:
            f.write(BASE_GED)

    def tearDown(self):
        shutil.rmtree(self.tmp, True)

    def import_file(self, text, flag):
        path = os.path.join(self.tmp, "in.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        out = os.path.join(self.tmp, "out.ged")
        rc = run_main(["-i", self.base, "-o", out, flag, path])
        self.assertEqual(rc, 0)
        return Gedcom(out).record_dict(), out

    def test_ahnentafel_import(self):
        r, _ = self.import_file(AHN, "--ancestors")
        self.assertEqual(len(r), 5)  # 3 INDI + 1 FAM + base
        anna = r["@I1@"].gedcom()
        self.assertIn("1 NAME Anna /Test/", anna)
        self.assertIn("2 DATE 1900", anna)
        self.assertIn("2 DATE 1990", anna)
        self.assertIn("1 FAMC @F1@", anna)
        fam = r["@F1@"].gedcom()
        self.assertIn("1 HUSB @I2@", fam)
        self.assertIn("1 WIFE @I3@", fam)
        self.assertIn("1 CHIL @I1@", fam)

    def test_ahnentafel_refn_clean(self):
        """The REFN field <ola> used to keep a stray '>'; the port
        strips the brackets."""
        r, _ = self.import_file(AHN, "--ancestors")
        self.assertIn("1 REFN ola", r["@I2@"].gedcom())
        self.assertNotIn("REFN ola>", r["@I2@"].gedcom())

    def test_descendants_import(self):
        r, out = self.import_file(DESC, "--descendants")
        self.assertEqual(len(r), 5)
        fam = r["@F1@"].gedcom()
        self.assertIn("1 HUSB @I1@", fam)
        self.assertIn("1 WIFE @I2@", fam)
        self.assertIn("1 MARR Y", fam)
        self.assertIn("1 CHIL @I3@", fam)
        # the source./page. directives cite every created record
        # (three individuals and the family)
        with open(out, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count("1 SOUR @S17@"), 4)
        self.assertEqual(text.count("2 PAGE side 32"), 4)

    def test_no_source_writes_no_empty_sour(self):
        path = os.path.join(self.tmp, "in.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(AHN)
        out = os.path.join(self.tmp, "out.ged")
        rc = run_main(["-i", self.base, "-o", out,
                       "--ancestors", path])
        self.assertEqual(rc, 0)
        with open(out, encoding="utf-8") as f:
            self.assertNotIn("1 SOUR\n", f.read())

    def test_neither_flag_refuses(self):
        path = os.path.join(self.tmp, "in.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(AHN)
        out = os.path.join(self.tmp, "out.ged")
        rc = run_main(["-i", self.base, "-o", out, path])
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
