# -*- coding: utf-8 -*-
"""TikZ graph figures from a GEDCOM file: relationship graphs,
pedigrees and descendant trees.  The output needs LuaLaTeX
(TikZ graph drawing):

    python3 -m pyged.mkgraph -i webtrees/hgs.ged -I @I666@ -N 4
"""

import argparse
import sys

from .gedcom import Gedcom
from .report.graph import Graph, finddescendant
from .report.tex import texBuilder


def main(argv=None):
    """CLI: generate a TikZ graph figure from a GEDCOM file."""
    ap = argparse.ArgumentParser(
        description="Generate a TikZ graph figure from a GEDCOM "
                    "file (compile with LuaLaTeX).")
    ap.add_argument("-o", "--outfile", default="pyged.tex",
                    help="output file name (default: pyged.tex)")
    ap.add_argument("-i", "--gedcom", required=True,
                    help="GEDCOM source file")
    ap.add_argument("-I", "--individual", default=None,
                    help="xref of the root individual (graph or "
                         "pedigree)")
    ap.add_argument("-T", "--target", default=None,
                    help="xref of the target (relationship graph "
                         "with -I)")
    ap.add_argument("-N", "--ngen", type=int, default=None,
                    help="number of generations (pedigree with -I, "
                         "descendants with -T)")
    ap.add_argument("-F", "--figure", action="store_true",
                    help="make a figure rather than a standalone "
                         "document")
    args = ap.parse_args(argv)

    if not ((args.individual and args.target)
            or (args.individual and args.ngen)
            or (args.target and args.ngen)):
        ap.error("need -I and -T (relationship), -I and -N "
                 "(pedigree), or -T and -N (descendants)")
    if args.individual and args.target:
        g = Gedcom(args.gedcom)
        if finddescendant(g, args.individual, args.target) is None:
            print(f"REFUSED: {args.target} is not a descendant of "
                  f"{args.individual}", file=sys.stderr)
            return 2
    else:
        g = Gedcom(args.gedcom)

    r = Graph(g, texBuilder(args.outfile), figure=args.figure)
    if args.individual and args.target:
        r.mkgraph(args.individual, args.target)
    elif args.individual and args.ngen:
        r.mkpedigree(args.individual, args.ngen)
    else:
        r.mkdescendants(args.target, args.ngen)
    return 0


if __name__ == "__main__":
    sys.exit(main())
