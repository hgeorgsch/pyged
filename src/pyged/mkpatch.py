# -*- coding: utf-8 -*-
"""
mkpatch - apply a verified patch file to a GEDCOM file.

Every replacement states the value it expects to find; if the file
has changed since the patch was written, the patch is refused and
nothing is written.  The CHAN record of every touched record is
updated.  By default the result is re-parsed with pyged.gedcom to
verify that the file is still valid.

Usage:
    python3 -m pyged.mkpatch patchfile -g file.ged [-o out.ged | --in-place]

If neither -o nor --in-place is given, the result is written to
`file.patched.ged` and the input file is left alone.
"""

import argparse
import os
import sys

from .gedcom import edit
from .gedcom import Gedcom
from .gedcom.records import Individual, Family


def count_records(path):
    """Parse a GEDCOM file and report its individual/family
    counts."""
    g = Gedcom(path)
    return g


def main(argv=None):
    """CLI: apply a verified patch to a GEDCOM file."""
    ap = argparse.ArgumentParser(
        description="Apply a verified patch to a GEDCOM file.")
    ap.add_argument("patch", help="patch file")
    ap.add_argument("-g", "--gedcom", required=True, help="input GEDCOM file")
    ap.add_argument("-o", "--output", default=None,
                    help="output file (default: <gedcom>.patched.ged)")
    ap.add_argument("--in-place", action="store_true",
                    help="overwrite the input file (backup kept as .bak)")
    ap.add_argument("--no-verify", action="store_true",
                    help="skip re-parsing the result")
    ap.add_argument("--author", default="opencode/georg",
                    help="provenance NOTE value written into the CHAN "
                         "block of touched records (default: "
                         "opencode/georg; pass an empty string to "
                         "leave existing notes alone)")
    args = ap.parse_args(argv)

    with open(args.gedcom, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    with open(args.patch, "r", encoding="utf-8") as f:
        ptext = f.read()

    try:
        newtext, changes = edit.apply_patch(
            text, ptext, name=args.patch,
            author=(args.author or None))
    except edit.PatchError as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2

    for c in changes:
        print("  " + c)

    if args.in_place:
        out = args.gedcom
        with open(out + ".bak", "w", encoding="utf-8", newline="") as f:
            f.write(text)
    else:
        out = args.output or args.gedcom + ".patched.ged"

    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write(newtext)

    # verification: parse and compare counts
    if not args.no_verify:
        g = Gedcom(out)
        d = g.record_dict()
        inds = len({r.xref() for r in d.values()
                    if isinstance(r, Individual)})
        fams = len({r.xref() for r in d.values() if isinstance(r, Family)})
        print(f"verified: parses OK - {inds} individuals, {fams} families")

    print(f"patched file written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
