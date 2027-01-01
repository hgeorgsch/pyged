# -*- coding: utf-8 -*-
"""
refresh - make the markdown vault self-consistent.

The vault is a faithful GEDCOM editor (see the design criterion in
the README): hand edits in the vault - front matter records and
note bodies - are the truth.  refresh loads the vault (front matter
plus body-resident values), emits the GEDCOM text in memory (the
master file on disk is never touched), and re-renders every page
from it with write-if-changed semantics, so only pages whose bytes
actually change are rewritten.

Usage:
    python3 -m pyged.refresh markdown [--check webtrees/hgs.ged]

--check prints a one-line drift summary against a master GEDCOM;
for the detailed per-record report use
`python3 -m pyged.reconstruct VAULT --check MASTER`.
"""

import argparse
import os
import sys
import tempfile

from . import mkmarkdown
from . import reconstruct
from .gedcom import Gedcom
from .gedcom import yamlged


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Make the markdown vault self-consistent.")
    ap.add_argument("vault", help="vault directory")
    ap.add_argument("--check", metavar="MASTER", default=None,
                    help="print a drift summary against this GEDCOM")
    args = ap.parse_args(argv)

    head, records = reconstruct.load_vault(args.vault)
    text = yamlged.emit_gedcom(head, records)
    yhead, yrecs = yamlged.parse_gedcom(text)

    # pyged's record objects come from a GEDCOM source; write the
    # in-memory text to a scratch file (same data, master untouched)
    fd, tmp = tempfile.mkstemp(suffix=".ged")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        g = Gedcom(tmp)
        mkmarkdown.render_vault(g, yhead, yrecs, args.vault)
    finally:
        os.unlink(tmp)

    print(f"refresh: {len(records)} records, "
          f"{mkmarkdown.STATS['written']} pages written, "
          f"{mkmarkdown.STATS['unchanged']} unchanged")

    if args.check:
        with open(args.check, encoding="utf-8", newline="") as f:
            mtext = f.read()
        _, mrecs = yamlged.parse_gedcom(mtext)
        diffs = [x for x in sorted(set(mrecs) | set(records))
                 if x not in mrecs or x not in records
                 or not yamlged.record_tree_equal(mrecs[x], records[x])]
        if diffs:
            shown = ", ".join(diffs[:10]) + (" ..." if len(diffs) > 10
                                             else "")
            print(f"drift vs {args.check}: {len(diffs)} record(s) "
                  f"({shown}); reconstruct --check for details")
        else:
            print(f"in sync with {args.check}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
