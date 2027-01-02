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


def _mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def note_consensus(records, copies, base, vault):
    """Reconcile edits to inline shared-note copies.

    Copies (<!-- copy src=N1 --> blocks) are editable aliases of a
    note record's text; rendered copies always equal the record.
    Copies and record together witness each other - consensus or
    conflict, never last-writer-wins:

    - all copies equal the record: stable.
    - a lone deviant COPY (the other copies and the record agree):
      the copy is the edit - it is propagated to the record and
      so to every page.
    - a lone deviant RECORD (all copies agree with each other):
      who moved last decides.  File mtimes are the witness (the
      side edited after the other wins); when mtimes cannot
      order the edits, the master (last export, via --check)
      decides - copies at the export state mean the record was
      edited (record wins); record at the export state means the
      copies were edited (copies win).
    - deviants on both sides, or nothing can order the edits:
      hard conflict, nothing written, pages named.

    Returns report entries; mutates records.
    """
    PAGE_DIR = {"INDI": "person", "FAM": "family", "SOUR": "source"}

    def where(p):
        if p == "<record>":
            return "the note page"
        r = records.get(p)
        d = PAGE_DIR.get(r[0], "?") if r is not None else "?"
        return "%s/%s.md" % (d, p[1:-1])

    def path_of(p):
        return os.path.join(vault, where(p)) if p != "<record>" \
            else os.path.join(vault, "note", xref[1:-1] + ".md")

    report = []
    for xref in sorted(copies):
        rec = records.get(xref)
        if rec is None or rec[0] != "NOTE":
            raise integrity.ConflictError(
                ["copy of a missing note %s; nothing written" % xref])
        rval = rec[1]
        entries = list(copies[xref])
        if all(c == rval for _, c in entries):
            continue
        bval = base[xref][1] if (base is not None
                                 and xref in base) else None

        def conflict(lines):
            raise integrity.ConflictError(
                ["note %s: conflicting texts; nothing written" % xref]
                + lines)

        def record_wins():
            report.append(("fixed", "note %s: record-side edit "
                           "kept; copies follow" % xref))

        def copies_win(val, pages):
            rec[1] = val
            report.append(("fixed", "note %s: edited on %s, "
                           "propagated to the record"
                           % (xref, ", ".join(where(p)
                                              for p in pages))))

        def mtime_order(pages):
            """(record_newer, copies_newer) - exactly one may be
            True; (False, False) means mtimes cannot order."""
            npt = _mtime(path_of("<record>"))
            cmts = [_mtime(path_of(p)) for p in pages]
            if npt is None or None in cmts:
                return (False, False)
            if npt > max(cmts):
                return (True, False)
            if min(cmts) > npt:
                return (False, True)
            return (False, False)

        # a single copy: mtime or the master can break the tie
        if len(entries) == 1:
            page, cval = entries[0]
            rec_new, cp_new = mtime_order([page])
            if rec_new:
                record_wins()
                continue
            if cp_new:
                copies_win(cval, [page])
                continue
            if bval is None:
                conflict(["  the copy on %s differs from the "
                          "record and nothing can order the "
                          "edits; edit the note page note/%s.md "
                          "to match, or run with --check"
                          % (where(page), xref[1:-1])])
            if cval == bval:
                record_wins()
                continue
            if rval == bval:
                copies_win(cval, [page])
                continue
            conflict(["  %s and the note page were both edited"
                      % where(page)])

        groups = {}
        for p, c in entries:
            groups.setdefault(c, []).append(p)
        groups.setdefault(rval, []).append("<record>")
        maj_val, maj_pages = max(groups.items(),
                                 key=lambda kv: len(kv[1]))
        deviants = [(v, ps) for v, ps in groups.items()
                    if v != maj_val]

        if len(maj_pages) >= 2 and len(deviants) == 1:
            dval, dpages = deviants[0]
            if "<record>" not in dpages:
                # a lone deviant copy: it is the edit
                copies_win(dval, dpages)
                continue
            # lone deviant record: who moved last?
            rec_new, cp_new = mtime_order(
                [p for p, _ in entries])
            if rec_new:
                record_wins()
                continue
            if cp_new:
                copies_win(maj_val, [p for p, _ in entries])
                continue
            if bval is None:
                conflict(["  all copies differ from the note page "
                          "and nothing can order the edits; run "
                          "with --check"])
            if maj_val == bval:
                record_wins()
                continue
            if dval == bval:
                copies_win(maj_val, [p for p, _ in entries])
                continue
            conflict(["  the note page and all copies were edited"])

        conflict(["  %s: %r"
                  % (", ".join(where(p) for p in ps),
                     v[:50] + "...") for v, ps in
                  sorted(groups.items(),
                         key=lambda kv: sorted(kv[1]))])
    return report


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
    """CLI: make the markdown vault self-consistent."""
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

    copies = {}
    head, records = reconstruct.load_vault(args.vault, copies)
    try:
        report = note_consensus(records, copies, master, args.vault)
        _, rep = integrity.reconcile(records, master,
                                     repair=args.repair_links)
        report += rep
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
