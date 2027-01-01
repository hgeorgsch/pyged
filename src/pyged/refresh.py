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

from . import integrity
from . import mkmarkdown
from . import reconstruct
from .gedcom import Gedcom
from .gedcom import yamlged


def rewrite_vault(head, records, vault, master=None, check=None):
    """Emit records in memory and re-render the vault (shared by
    refresh and relate).  Master is the optional drift base; check
    its path for the drift report."""
    text = yamlged.emit_gedcom(head, records)
    yhead, yrecs = yamlged.parse_gedcom(text)

    # pyged's record objects come from a GEDCOM source; write the
    # in-memory text to a scratch file (same data, master untouched)
    fd, tmp = tempfile.mkstemp(suffix=".ged")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        g = Gedcom(tmp)
        mkmarkdown.render_vault(g, yhead, yrecs, vault)
    finally:
        os.unlink(tmp)

    print(f"refresh: {len(records)} records, "
          f"{mkmarkdown.STATS['written']} pages written, "
          f"{mkmarkdown.STATS['unchanged']} unchanged")

    if master is not None:
        diffs = [x for x in sorted(set(master) | set(records))
                 if x not in master or x not in records
                 or not yamlged.record_tree_equal(master[x], records[x])]
        if diffs:
            shown = ", ".join(diffs[:10]) + (" ..." if len(diffs) > 10
                                             else "")
            print(f"drift vs {check}: {len(diffs)} record(s) "
                  f"({shown}); reconstruct --check for details")
        else:
            print(f"in sync with {check}")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Make the markdown vault self-consistent.")
    ap.add_argument("vault", help="vault directory")
    ap.add_argument("--check", metavar="MASTER", default=None,
                    help="reconcile links against this GEDCOM and "
                         "print a drift summary")
    ap.add_argument("--repair-links", action="store_true",
                    help="also repair one-sided links inherited "
                         "from the master (establish the inverse)")
    args = ap.parse_args(argv)

    master = None
    if args.check:
        with open(args.check, encoding="utf-8", newline="") as f:
            mtext = f.read()
        _, master = yamlged.parse_gedcom(mtext)

    head, records = reconstruct.load_vault(args.vault)
    try:
        _, report = integrity.reconcile(records, master,
                                        repair=args.repair_links)
    except integrity.ConflictError as e:
        print("Conflict - nothing written:", file=sys.stderr)
        for line in e.report:
            print(line, file=sys.stderr)
        return 1
    for kind, msg in report:
        print("%s: %s" % (kind, msg))
    rewrite_vault(head, records, args.vault, master, args.check)
    return 0


if __name__ == "__main__":
    sys.exit(main())
