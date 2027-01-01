# -*- coding: utf-8 -*-
"""Media staging and Word-document extraction for the vault.

mkmarkdown embeds media on the vault pages from <vault>/media-files/;
this module classifies FILE values, stages the referenced files there
(mirroring their GEDCOM paths, write-if-changed so re-renders do not
touch unchanged files), and extracts the text and embedded images of
Word documents - standard library only.
"""

import os
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff",
              ".bmp", ".webp"}

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def classify(file_val, form=None):
    """The kind of a FILE value: 'url', 'image', 'docx', 'pdf' or
    'other'.  The extension decides; FORM is the fallback."""
    v = (file_val or "").strip()
    if re.match(r"^(https?|ftp)://", v, re.I):
        return "url"
    ext = os.path.splitext(v)[1].lower()
    if ext.endswith("_original"):
        # webtrees keeps pristine upload copies as name.jpg_original
        ext = ext[:-len("_original")]
    if ext in IMAGE_EXTS:
        return "image"
    f = (form or "").strip().lower()
    if ext == ".docx" or f == "docx":
        return "docx"
    if ext == ".pdf" or f == "pdf":
        return "pdf"
    return "other"


def media_rel(file_val):
    """Path of a FILE value inside the staged media-files/ tree."""
    return file_val.strip().replace("\\", "/")


def stage_file(src, dst):
    """Copy src to dst unless the same content is already there.

    Media files are never edited in place, so a size match is taken
    as byte identity (rsync --size-only semantics).  Returns True
    when a copy was made.
    """
    if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src):
        return False
    d = os.path.dirname(dst)
    if d:
        os.makedirs(d, exist_ok=True)
    shutil.copyfile(src, dst)
    return True


def stage_bytes(data, dst):
    """Write data to dst unless the same bytes are already there."""
    if os.path.exists(dst) and os.path.getsize(dst) == len(data):
        with open(dst, "rb") as f:
            if f.read() == data:
                return False
    d = os.path.dirname(dst)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(dst, "wb") as f:
        f.write(data)
    return True


def docx_paragraphs(path):
    """The paragraph texts of a Word document, in order.

    Reads word/document.xml and joins each paragraph's text runs;
    formatting and images are ignored (the words are the point).
    """
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    return ["".join(t.text or "" for t in p.iter(W_NS + "t"))
            for p in root.iter(W_NS + "p")]


def docx_image_exts(path):
    """Extensions of the images embedded in a Word document, in
    deterministic (sorted internal name) order - the names the
    renderer gives them: <xref>-image<N>.<ext>."""
    with zipfile.ZipFile(path) as z:
        names = sorted(n for n in z.namelist()
                       if n.startswith("word/media/"))
    return [(os.path.splitext(n)[1] or ".bin").lower() for n in names]


def extract_docx_images(src_docx, xref, dstdir):
    """Extract a document's embedded images as <xref>-image<N>.<ext>
    into dstdir, skipping files already extracted.  Returns the file
    names (without directory)."""
    out = []
    with zipfile.ZipFile(src_docx) as z:
        names = sorted(n for n in z.namelist()
                       if n.startswith("word/media/"))
        for i, n in enumerate(names, 1):
            ext = (os.path.splitext(n)[1] or ".bin").lower()
            base = f"{xref}-image{i}{ext}"
            stage_bytes(z.read(n), os.path.join(dstdir, base))
            out.append(base)
    return out
