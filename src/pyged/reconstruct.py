# -*- coding: utf-8 -*-
"""
reconstruct - rebuild a GEDCOM file from a markdown vault.

Every page in the vault carries its GEDCOM record in the YAML front
matter (see pyged.gedcom.yamlged); long text lives in the page body
(note pages, inline note markers, source-text fences).  This command
reads both back and emits a canonical GEDCOM file: records sorted by
type and xref, values folded at a fixed width.  HEAD is taken from
meta/head.md (with a fallback to index.md).

Usage:
    python3 -m pyged.reconstruct VAULT -o out.ged
    python3 -m pyged.reconstruct VAULT --check master.ged

With --check, the master file is canonicalised the same way and the
two texts are compared byte for byte; any difference is reported per
record.  An equal comparison proves that the vault is an exact
mirror of the master - and that edits made in the vault (e.g. to a
note body) correspond exactly to record changes.
"""

import argparse
import os
import re
import sys

from .gedcom import yamlged
from .gedcom.yamlged import BodyRef

PAGE_DIRS = ("person", "family", "source", "note", "media",
             "repo", "submitter")
BODY_DIRS = ("person", "family", "source")

NOTE_OPEN_RE = re.compile(r"^<!-- note (n\d+) -->$")
NOTE_CLOSE_RE = re.compile(r"^<!-- /note (n\d+) -->$")
COPY_OPEN_RE = re.compile(r"^<!-- copy src=(\w+) -->$")
COPY_CLOSE_RE = re.compile(r"^<!-- /copy src=(\w+) -->$")
# The renderer's provenance callout (CHAN > NOTE "webtrees: <user>")
# is generated display, never user content: it is stripped from
# note-page values and excluded from fence preservation.  Shared
# with mkmarkdown, which emits it.
PROV_OPEN_RE = re.compile(
    r'^::: \{\.callout-note \.provenance( title="[^"]*")?\}$')
TEXT_OPEN_RE = re.compile(r'^::: \{\.source-text id="(t\d+)"\}$')


def read_page(path):
    """Return (front matter dict, body text) of a markdown page."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    fm_lines, body_lines = yamlged.page_split(text)
    return yamlged.parse_frontmatter("\n".join(fm_lines)), \
        "\n".join(body_lines)


def note_body_value(body_text):
    """The root value of a NOTE page: the body after the heading.

    The renderer's trailing provenance callout is generated
    display, not value text; it is stripped before conversion.
    (A body-resident value can never contain a line starting
    with ":::", so the pattern cannot occur in real values.)
    """
    lines = body_text.rstrip("\n").split("\n")
    for i in range(len(lines) - 1, -1, -1):
        if PROV_OPEN_RE.match(lines[i]):
            if lines and lines[-1].strip() == ":::":
                del lines[i:]
                while lines and lines[-1] == "":
                    lines.pop()
            break
    if not lines or not lines[0].startswith("# "):
        raise ValueError("note page without heading")
    lines = lines[1:]
    if lines and lines[0] == "":
        lines = lines[1:]
    return yamlged.body_lines_to_value(lines)


def collect_body_values(body_text, where):
    """Map body markers of a page to their values."""
    notes = {}
    texts = {}
    lines = body_text.split("\n")
    i = 0
    n = len(lines)
    while i < n:
        m = NOTE_OPEN_RE.match(lines[i])
        if m:
            bid = m.group(1)
            buf = []
            i += 1
            while i < n and not NOTE_CLOSE_RE.match(lines[i]):
                buf.append(lines[i])
                i += 1
            if i >= n:
                raise ValueError(f"{where}: unterminated note {bid}")
            notes[bid] = yamlged.body_lines_to_value(buf)
            i += 1
            continue
        m = TEXT_OPEN_RE.match(lines[i])
        if m:
            bid = m.group(1)
            buf = []
            i += 1
            while i < n and lines[i] != ":::":
                buf.append(lines[i])
                i += 1
            if i >= n:
                raise ValueError(f"{where}: unterminated source text {bid}")
            texts[bid] = yamlged.body_lines_to_value(buf)
            i += 1
            continue
        i += 1
    return notes, texts


def resolve_tree(nodes, notes, texts, where):
    """Replace BodyRef placeholders with the values from the body."""
    for nd in nodes:
        if isinstance(nd[1], BodyRef):
            src = texts if nd[1].id.startswith("t") else notes
            if nd[1].id not in src:
                raise ValueError(f"{where}: missing body text "
                                 f"{nd[1].id}")
            nd[1] = src[nd[1].id]
        resolve_tree(nd[2], notes, texts, where)


def collect_copies(body_text, where, copies):
    """Gather inline shared-note copy blocks: copies[xref] gains
    (where, value) pairs.  Display-only for reconstruct; refresh
    reconciles edits to copies by consensus."""
    lines = body_text.split("\n")
    i = 0
    n = len(lines)
    while i < n:
        m = COPY_OPEN_RE.match(lines[i])
        if m:
            buf = []
            i += 1
            while i < n and not COPY_CLOSE_RE.match(lines[i]):
                buf.append(lines[i])
                i += 1
            if i >= n:
                raise ValueError(f"{where}: unterminated copy of "
                                  f"note {m.group(1)}")
            copies.setdefault("@" + m.group(1) + "@", []).append(
                (where, yamlged.body_lines_to_value(buf)))
        i += 1


def load_vault(vault, copies=None):
    """Read all records and the HEAD tree from a vault directory.

    With a copies dict, inline shared-note copies are gathered
    into it (xref -> [(record-xref-of-page, value), ...]).
    """
    records = {}
    for sub in PAGE_DIRS:
        d = os.path.join(vault, sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".md"):
                continue
            path = os.path.join(d, fn)
            fm, body = read_page(path)
            xref = "@" + fm["xref"] + "@"
            if xref in records:
                raise ValueError(f"duplicate record {xref} in vault")
            if copies is not None and sub in BODY_DIRS:
                collect_copies(body, xref, copies)
            rtype = fm["type"]
            root_value = fm.get("value", "")
            if "value" not in fm and rtype == "NOTE":
                root_value = note_body_value(body)
            tree = fm["record"]
            if sub in BODY_DIRS:
                notes, texts = collect_body_values(body, xref)
                resolve_tree(tree, notes, texts, xref)
            records[xref] = [rtype, root_value, tree]
    head = None
    for hp in (os.path.join(vault, "meta", "head.md"),
               os.path.join(vault, "index.md")):
        if not os.path.exists(hp):
            continue
        fm, _ = read_page(hp)
        if "gedcom-head" in fm:
            head = ["HEAD", "", fm["gedcom-head"]]
        break
    return head, records


def compare(master_text, vault_text):
    """Compare two canonical GEDCOM texts; return list of differences."""
    if master_text == vault_text:
        return []
    mh, mr = yamlged.parse_gedcom(master_text)
    vh, vr = yamlged.parse_gedcom(vault_text)
    diffs = []
    for xref in sorted(set(mr) - set(vr)):
        diffs.append(f"missing from vault: {xref}")
    for xref in sorted(set(vr) - set(mr)):
        diffs.append(f"extra in vault: {xref}")
    for xref in sorted(set(mr) & set(vr)):
        if not yamlged.record_tree_equal(mr[xref], vr[xref]):
            diffs.append(f"differs: {xref}")
    if (mh is None) != (vh is None) or (
            mh is not None and not yamlged.record_tree_equal(mh, vh)):
        diffs.append("differs: HEAD")
    if not diffs:
        diffs.append("texts differ in formatting only")
    return diffs


def main(argv=None):
    """CLI: rebuild a GEDCOM file from a markdown vault."""
    ap = argparse.ArgumentParser(
        description="Rebuild a GEDCOM file from a markdown vault.")
    ap.add_argument("vault", help="vault directory")
    ap.add_argument("-o", "--output", default=None,
                    help="output GEDCOM file")
    ap.add_argument("--check", metavar="MASTER", default=None,
                    help="canonicalise MASTER and compare with the "
                         "reconstruction")
    ap.add_argument("--width", type=int, default=yamlged.WIDTH,
                    help="maximum line width (default %d)"
                         % yamlged.WIDTH)
    args = ap.parse_args(argv)

    head, records = load_vault(args.vault)
    vault_text = yamlged.emit_gedcom(head, records, width=args.width)

    if args.check:
        with open(args.check, encoding="utf-8", newline="") as f:
            master_text = f.read()
        master_canon = yamlged.canonicalise(master_text,
                                            width=args.width)
        diffs = compare(master_canon, vault_text)
        if not diffs:
            print(f"OK: vault is an exact mirror of {args.check} "
                  f"({len(records)} records)")
            return 0
        print(f"DRIFT between vault and {args.check}:")
        for d in diffs[:50]:
            print("  " + d)
        if len(diffs) > 50:
            print(f"  ... and {len(diffs) - 50} more")
        return 1

    out = args.output or "reconstructed.ged"
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write(vault_text)
    print(f"{len(records)} records reconstructed to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
