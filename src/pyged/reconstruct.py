# -*- coding: utf-8 -*-
"""
reconstruct - rebuild a GEDCOM file from a markdown vault.

Every page in the vault carries its complete GEDCOM record in the
YAML front matter (see pyged.gedcom.yamlged).  This command reads
those records back and emits a canonical GEDCOM file: records sorted
by type and xref, values folded at a fixed width (CONC breaks at
spaces).  HEAD is taken from index.md.

Usage:
    python3 -m pyged.reconstruct VAULT -o out.ged
    python3 -m pyged.reconstruct VAULT --check master.ged

With --check, the master file is canonicalised the same way and the
two texts are compared byte for byte; any difference is reported per
record.  An equal comparison proves that the vault is an exact
mirror of the master.
"""

import argparse
import os
import sys

from .gedcom import yamlged

PAGE_DIRS = ("person", "family", "source", "note", "media",
             "repo", "submitter")


def read_frontmatter(path):
    """Return the front matter dict of a markdown page."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.startswith("---\n"):
        raise ValueError(f"no front matter in {path}")
    end = text.find("\n---\n", 4)
    if end == -1:
        raise ValueError(f"unterminated front matter in {path}")
    return yamlged.parse_frontmatter(text[4:end])


def load_vault(vault):
    """Read all records and the HEAD tree from a vault directory."""
    records = {}
    for sub in PAGE_DIRS:
        d = os.path.join(vault, sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".md"):
                continue
            fm = read_frontmatter(os.path.join(d, fn))
            xref = "@" + fm["xref"] + "@"
            if xref in records:
                raise ValueError(f"duplicate record {xref} in vault")
            records[xref] = [fm["type"], fm.get("value", ""),
                             fm["record"]]
    head = None
    ipath = os.path.join(vault, "index.md")
    if os.path.exists(ipath):
        fm = read_frontmatter(ipath)
        if "gedcom-head" in fm:
            head = ["HEAD", "", fm["gedcom-head"]]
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
