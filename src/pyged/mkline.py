# -*- coding: utf-8 -*-
"""Plain-text line of descent between two individuals:

    python3 -m pyged.mkline -i webtrees/hgs.ged -I @I1@ -T @I9776@
"""

import argparse
import sys

from .gedcom import Gedcom
from .report.directline import finddescendant, mklines


def main(argv=None):
    """CLI: print a plain-text line of descent."""
    ap = argparse.ArgumentParser(
        description="Print the direct line of descent between two "
                    "individuals in a GEDCOM file, as plain text.")
    ap.add_argument("-o", "--outfile", default=None,
                    help="output file name (default: stdout)")
    ap.add_argument("-i", "--gedcom", required=True,
                    help="GEDCOM source file")
    ap.add_argument("-I", "--individual", required=True,
                    help="xref of the root individual")
    ap.add_argument("-T", "--target", required=True,
                    help="xref of the target descendant")
    args = ap.parse_args(argv)

    g = Gedcom(args.gedcom)
    a = finddescendant(g, args.individual, args.target)
    if a is None:
        print(f"REFUSED: {args.target} is not a descendant of "
              f"{args.individual}", file=sys.stderr)
        return 2
    text = "\n".join(mklines(a)) + "\n"
    if args.outfile:
        with open(args.outfile, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
