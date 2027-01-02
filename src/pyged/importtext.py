# -*- coding: utf-8 -*-
"""Import simple text files into a GEDCOM file.

Two formats are supported (see pyged.gedcom.mkrecords, which does
the parsing): an ahnentafel (--ancestors) and a descendant list
(--descendants).  Run as a module:

    python3 -m pyged.importtext -i base.ged -o out.ged \\
        -s "@S17@" -p "page:32" --ancestors ahnentafel.txt
"""

import argparse
import sys

from .gedcom import Gedcom
from .gedcom.mkrecords import parse_ahnentafel, parse_desc


def main(argv=None):
    """CLI: import a text file into a GEDCOM file."""
    ap = argparse.ArgumentParser(
        description="Import a simple text file (ahnentafel or "
                    "descendant list) into a GEDCOM file.")
    ap.add_argument("-i", "--gedcom", required=True,
                    help="GEDCOM file to import into")
    ap.add_argument("-o", "--outfile", required=True,
                    help="GEDCOM file to write the result to")
    ap.add_argument("-s", "--source", default=None,
                    help="citation (source xref) for all the data")
    ap.add_argument("-p", "--source-page", default=None,
                    help="page reference for the citation")
    ap.add_argument("-x", "--submitter", default=None,
                    help="xref of the submitter record")
    ap.add_argument("-A", "--ancestors", action="store_true",
                    help="import ahnentafel text files")
    ap.add_argument("-D", "--descendants", action="store_true",
                    help="import descendant-list text files")
    ap.add_argument("textfiles", nargs="+",
                    help="text files to import")
    args = ap.parse_args(argv)

    if args.ancestors == args.descendants:
        print("REFUSED: exactly one of --ancestors or --descendants "
              "is required", file=sys.stderr)
        return 2

    parse = parse_ahnentafel if args.ancestors else parse_desc
    g = Gedcom(args.gedcom)
    for fn in args.textfiles:
        parse(fn, dict=g, source=args.source, page=args.source_page,
              subm=args.submitter)
    g._print(args.outfile)
    return 0


if __name__ == "__main__":
    sys.exit(main())
