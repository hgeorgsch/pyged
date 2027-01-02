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


# A media fixture: a photo (embedded on the person page), a hidden
# photo (_USE N, linked but not embedded), a Word document attached
# to the source, a PDF, and an external URL.  M1 also cites S1, so
# the source page lists it under Tilknytta media.
MEDIA_GED = TINY_GED.replace(
    "1 FAMS @F1@\r\n1 NOTE @N1@\r\n0 @I2@",
    "1 FAMS @F1@\r\n1 OBJE @M1@\r\n1 OBJE @M4@\r\n"
    "1 NOTE @N1@\r\n0 @I2@"
).replace(
    "1 FAMS @F1@\r\n1 NOTE @N1@\r\n0 @I3@",
    "1 FAMS @F1@\r\n1 OBJE @M2@\r\n1 OBJE @M3@\r\n2 _USE N\r\n"
    "1 NOTE @N1@\r\n0 @I3@"
).replace(
    "1 TITL Test source",
    "1 TITL Test source\r\n1 OBJE @M2@"
).replace(
    "0 TRLR",
    "0 @M1@ OBJE\r\n"
    "1 FILE photos/test1.jpg\r\n2 FORM jpg\r\n3 TYPE photo\r\n"
    "2 TITL Testbilete\r\n1 NOTE Frå venstre Anna og Bo\r\n"
    "1 SOUR @S1@\r\n"
    "0 @M2@ OBJE\r\n"
    "1 FILE docs/test2.docx\r\n2 FORM docx\r\n3 TYPE electronic\r\n"
    "2 TITL Testdokument\r\n1 CHAN\r\n2 DATE 1 JAN 2020\r\n"
    "0 @M3@ OBJE\r\n"
    "1 FILE photos/test3.jpg\r\n2 FORM jpg\r\n3 TYPE photo\r\n"
    "2 TITL Skjult bilet\r\n"
    "0 @M4@ OBJE\r\n"
    "1 FILE docs/test4.pdf\r\n2 FORM pdf\r\n3 TYPE document\r\n"
    "2 TITL Testrapport\r\n"
    "0 @M5@ OBJE\r\n"
    "1 FILE https://example.com/pic.jpg\r\n2 FORM jpg\r\n"
    "0 TRLR"
)

# A minimal 1x1 transparent PNG (the media tree needs real bytes,
# valid enough for Quarto, but the renderer never decodes them).
PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c626001000000ffff03000006000557"
    "bfabd40000000049454e44ae426082")

# A minimal Word document: two paragraphs, one embedded image.
DOCX_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/'
    'wordprocessingml/2006/main"><w:body>'
    '<w:p><w:r><w:t>Første avsnitt.</w:t></w:r></w:p>'
    '<w:p><w:r><w:t>Andre avsnitt.</w:t></w:r></w:p>'
    '</w:body></w:document>')


def make_media_tree(path):
    """Create the media directory MEDIA_GED's FILE paths resolve
    against, including an unreferenced file staging must skip."""
    import zipfile
    os.makedirs(os.path.join(path, "photos"), exist_ok=True)
    os.makedirs(os.path.join(path, "docs"), exist_ok=True)
    with open(os.path.join(path, "photos", "test1.jpg"), "wb") as f:
        f.write(PNG_BYTES)
    with open(os.path.join(path, "photos", "test3.jpg"), "wb") as f:
        f.write(PNG_BYTES)
    with open(os.path.join(path, "photos", "unref.jpg"), "wb") as f:
        f.write(PNG_BYTES)
    with open(os.path.join(path, "docs", "test4.pdf"), "wb") as f:
        f.write(b"%PDF-1.4 test\n")
    with zipfile.ZipFile(os.path.join(path, "docs", "test2.docx"),
                         "w") as z:
        z.writestr("word/document.xml", DOCX_XML)
        z.writestr("word/media/image1.png", PNG_BYTES)


def media_vault(ged_text=MEDIA_GED, only=None, subdir="mvault"):
    """Render a mini vault with media staging, as mkmarkdown main
    does it.  Returns (gedcom_path, vault_path, media_path, tmpdir).
    """
    tmp = tempfile.mkdtemp(dir=SCRATCH, prefix="pgmedia-")
    gpath = os.path.join(tmp, "master.ged")
    with open(gpath, "w", encoding="utf-8", newline="") as f:
        f.write(ged_text)
    mdir = os.path.join(tmp, "media")
    make_media_tree(mdir)
    vault = os.path.join(tmp, subdir)
    argv = [gpath, "-o", vault, "--media-dir", mdir]
    if only:
        argv += ["--only", only]
    with contextlib.redirect_stdout(io.StringIO()):
        mkmarkdown.main(argv)
    return gpath, vault, mdir, tmp



# A report fixture: citations on events (the @misc BibTeX path
# via S1, the _TEX path via S2) and a three-person direct line.
REPORT_GED = TINY_GED.replace(
    "2 DATE 1 JAN 1900",
    "2 DATE 1 JAN 1900\r\n2 SOUR @S1@\r\n3 PAGE page:17", 1
).replace(
    "1 MARR\r\n2 DATE 2 FEB 1899",
    "1 MARR\r\n2 DATE 2 FEB 1899\r\n2 SOUR @S2@\r\n3 PAGE page:1900", 1
).replace(
    "0 TRLR",
    "0 @S2@ SOUR\r\n"
    "1 TITL Test Book\r\n"
    "1 _TEX book{S2,\r\n"
    "2 CONT     author = {A. Author},\r\n"
    "2 CONT      title = {Test Book},\r\n"
    "2 CONT       year = 2020,\r\n"
    "2 CONT }\r\n"
    "0 TRLR"
)


# A death fixture for the TeX report (#5, #6): death events on
# the reported person (event narration) and on her child (child-
# line narration), a prose note carrying død-words that must ride
# through verbatim instead of being rewritten to daggers, and an
# undated occupation + burial so tests can pin death narrated
# last (after life events, before burial) rather than merely in
# chronological order.
DEATH_GED = TINY_GED.replace(
    "1 FAMS @F1@\r\n1 NOTE @N1@\r\n0 @I2@",
    "1 OCCU montør\r\n"
    "1 DEAT\r\n2 DATE 15 APR 1950\r\n2 PLAC Bergen, Hordaland\r\n"
    "1 BURI\r\n2 DATE 20 APR 1950\r\n"
    "1 NOTE Han døde i Bergen, sjå dødsannonse.\r\n"
    "1 FAMS @F1@\r\n1 NOTE @N1@\r\n0 @I2@", 1
).replace(
    "0 @I3@ INDI\r\n1 NAME C /Test/\r\n1 SEX F\r\n1 FAMC @F1@",
    "0 @I3@ INDI\r\n1 NAME C /Test/\r\n1 SEX F\r\n1 FAMC @F1@\r\n"
    "1 DEAT\r\n2 DATE 3 MAR 1975", 1
)


# A citation fixture for the vault (#23): record-level sources on
# the person (plain fields, with page) and the family (_TEX
# entry), plus fallback-field and corporate-author sources in
# the bibliography.
CITE_GED = TINY_GED.replace(
    "1 FAMS @F1@\r\n1 NOTE @N1@\r\n0 @I2@",
    "1 FAMS @F1@\r\n1 SOUR @S1@\r\n2 PAGE page: 17\r\n"
    "1 NOTE @N1@\r\n0 @I2@", 1
).replace(
    "0 @F1@ FAM\r\n1 HUSB @I2@",
    "0 @F1@ FAM\r\n1 SOUR @S2@\r\n1 HUSB @I2@", 1
).replace(
    "0 TRLR",
    "0 @S2@ SOUR\r\n"
    "1 TITL Test Book\r\n"
    "1 _TEX book{S2,\r\n"
    "2 CONT     author = {A. Author},\r\n"
    "2 CONT      title = {Test Book},\r\n"
    "2 CONT       year = 2020,\r\n"
    "2 CONT }\r\n"
    "0 @S3@ SOUR\r\n"
    "1 TITL Test Side\r\n"
    "1 AUTH C. Author\r\n"
    "1 PUBL Some publication.\r\n"
    "0 @S4@ SOUR\r\n"
    "1 TITL Broken entry\r\n"
    "1 _TEX oops{S4}\r\n"
    "0 @S5@ SOUR\r\n"
    "1 TITL Yearless Book\r\n"
    "1 PUBL 1930\r\n"
    "1 _TEX book{S5,\r\n"
    "2 CONT      title = {Yearless Book},\r\n"
    "2 CONT }\r\n"
    "0 TRLR"
)


# A date fixture: a residence with a FROM/TO period (day-month
# endpoints), an occupation with a month-year FROM, and a year-only
# TO on a third person - the forms that used to leak raw (#30).
# The occupation also carries an employer (#34).
DATE_GED = TINY_GED.replace(
    "1 FAMS @F1@\r\n1 NOTE @N1@\r\n0 @I2@",
    "1 FAMS @F1@\r\n"
    "1 RESI\r\n2 DATE FROM 1 JAN 1900 TO 1905\r\n"
    "2 PLAC Bergen, Hordaland, Norge\r\n"
    "1 NOTE @N1@\r\n0 @I2@"
).replace(
    "0 @I4@ INDI\r\n1 NAME D /Test/\r\n1 SEX F",
    "0 @I4@ INDI\r\n1 NAME D /Test/\r\n1 SEX F\r\n"
    "1 OCCU montør\r\n2 AGNC BMV\r\n2 DATE FROM MAR 1938"
)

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
