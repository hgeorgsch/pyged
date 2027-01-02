# -*- coding: utf-8 -*-
"""Direct-line LaTeX report between two individuals.

Lists the line of descent from one individual to another, either
as brief entries or with full biographies:

    python3 -m pyged.mktexline -i webtrees/hgs.ged \\
        -I @I1@ -T @I9776@ -b -o line.tex
"""

import argparse
import os
import sys

from .gedcom import Gedcom
from .report import Report
from .report.directline import finddescendant, mkqueue
from .report.tex import texChapterBuilder


def main(argv=None):
    """CLI: generate a LaTeX direct-line report."""
    ap = argparse.ArgumentParser(
        description="Generate a LaTeX direct-line report between "
                    "two individuals in a GEDCOM file.")
    ap.add_argument("-o", "--outfile", default="pyged.tex",
                    help="output file name (default: pyged.tex)")
    ap.add_argument("-i", "--gedcom", required=True,
                    help="GEDCOM source file")
    ap.add_argument("-I", "--individual", required=True,
                    help="xref of the root individual")
    ap.add_argument("-T", "--target", required=True,
                    help="xref of the target descendant")
    ap.add_argument("-b", "--bio", action="store_true",
                    help="print individuals with biography")
    ap.add_argument("--author", default=None,
                    help="author for the title page "
                         "(default: the builder's)")
    ap.add_argument("--media-dir", metavar="DIR", default=None,
                    help="media directory for \\graphicspath, so "
                         "images resolve (default: 'media' next to "
                         "the GEDCOM file; 'none' disables)")
    args = ap.parse_args(argv)

    media_dir = args.media_dir
    if media_dir is None:
        media_dir = os.path.join(
            os.path.dirname(os.path.abspath(args.gedcom)), "media")
    if media_dir == "none":
        media_dir = None

    g = Gedcom(args.gedcom)
    a = finddescendant(g, args.individual, args.target)
    if a is None:
        print(f"REFUSED: {args.target} is not a descendant of "
              f"{args.individual}", file=sys.stderr)
        return 2
    q = mkqueue(a)
    bld = texChapterBuilder(args.outfile, author=args.author,
                            graphicspath=media_dir)
    r = Report(g, bld)
    if args.bio:
        r.listbio(q)
    else:
        r.list(q)
    return 0


if __name__ == "__main__":
    sys.exit(main())
