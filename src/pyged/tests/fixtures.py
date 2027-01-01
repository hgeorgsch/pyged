# -*- coding: utf-8 -*-
"""Test fixtures: a small synthetic GEDCOM and a mini-vault builder.

The batteries that proved the design during development ran against
a 20,000-page scratch vault; these fixtures reproduce the same
machinery on a handful of records so the proofs run in seconds.
"""

import contextlib
import io
import os
import tempfile

from pyged import mkmarkdown
from pyged import reconstruct
from pyged.gedcom import Gedcom
from pyged.gedcom import yamlged

# A small family: I1 (M) x I2 (F) with child I3, a marriage, a
# shared note referenced from I1 and I2, and a source with a TEXT.
# CRLF on purpose - the real master file is CRLF.
TINY_GED = "\r\n".join([
    "0 HEAD",
    "1 SOUR pyged test",
    "1 DEST DISKETTE",
    "1 GEDC",
    "2 VERS 5.5.1",
    "0 @I1@ INDI",
    "1 NAME Anna /Test/",
    "1 SEX F",
    "1 BIRT",
    "2 DATE 1 JAN 1900",
    "1 FAMS @F1@",
    "1 NOTE @N1@",
    "0 @I2@ INDI",
    "1 NAME Bo /Test/",
    "1 SEX M",
    "1 FAMS @F1@",
    "1 NOTE @N1@",
    "0 @I3@ INDI",
    "1 NAME C /Test/",
    "1 SEX F",
    "1 FAMC @F1@",
    "0 @I4@ INDI",
    "1 NAME D /Test/",
    "1 SEX F",
    "0 @F1@ FAM",
    "1 HUSB @I2@",
    "1 WIFE @I1@",
    "1 MARR",
    "2 DATE 2 FEB 1899",
    "1 CHIL @I3@",
    "0 @N1@ NOTE Shared note text.",
    "1 CHAN",
    "2 DATE 1 JAN 2020",
    "0 @S1@ SOUR",
    "1 TITL Test source",
    "1 TEXT",
    "2 CONT A source text line.",
    "0 TRLR",
    "",
])


# Scratch directory for test artifacts: /tmp/opencode when it
# exists (the local sandbox), else the system default (CI runners).
SCRATCH = "/tmp/opencode" if os.path.isdir("/tmp/opencode") else None


def ind(x, sex=None, famc=(), fams=(), extra=()):
    """An INDI record tree."""
    kids = []
    if sex:
        kids.append(["SEX", sex, []])
    kids.extend([["FAMC", f, []] for f in famc])
    kids.extend([["FAMS", f, []] for f in fams])
    kids.extend(extra)
    return ["INDI", x, kids]


def fam(x, husb=None, wife=None, chil=(), extra=()):
    """A FAM record tree."""
    kids = []
    if husb:
        kids.append(["HUSB", husb, []])
    if wife:
        kids.append(["WIFE", wife, []])
    kids.extend([["CHIL", c, []] for c in chil])
    kids.extend(extra)
    return ["FAM", x, kids]


def mini_vault(ged_text=TINY_GED, subdir="vault"):
    """Render a mini vault from GEDCOM text.

    Returns (gedcom_path, vault_path, tmpdir) - the caller must
    keep tmpdir alive (or use the MiniVault context manager).
    """
    tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgtest-")
    gpath = os.path.join(tmp, "master.ged")
    with open(gpath, "w", encoding="utf-8", newline="") as f:
        f.write(ged_text)
    yhead, yrecs = yamlged.parse_gedcom(ged_text)
    g = Gedcom(gpath)
    vault = os.path.join(tmp, subdir)
    with contextlib.redirect_stdout(io.StringIO()):
        mkmarkdown.render_vault(g, yhead, yrecs, vault)
    return gpath, vault, tmp


def load(vault, copies=None):
    """load_vault with an optional copies dict."""
    return reconstruct.load_vault(vault, copies)


def links(records, xref):
    """(FAMC list, FAMS list) of an INDI record."""
    fc = [n[1] for n in records[xref][2] if n[0] == "FAMC"]
    fs = [n[1] for n in records[xref][2] if n[0] == "FAMS"]
    return fc, fs


def famref(records, xref):
    """(HUSB, WIFE, CHIL list) of a FAM record."""
    d = {"HUSB": None, "WIFE": None, "CHIL": []}
    for n in records[xref][2]:
        if n[0] in ("HUSB", "WIFE") and d[n[0]] is None:
            d[n[0]] = n[1]
        elif n[0] == "CHIL":
            d["CHIL"].append(n[1])
    return d["HUSB"], d["WIFE"], d["CHIL"]
