# -*- coding: utf-8 -*-
"""Narrative LaTeX reports: ancestor table, descendants, individuals.

Run as a module, e.g.:

    python3 -m pyged.mkreport -i webtrees/hgs.ged -I @I666@ -N 5

The output compiles with the llbook package from the repository's
texinputs/ directory (TEXINPUTS=.../pyged/texinputs: pdflatex).
"""

import argparse
import os
import sys

from .gedcom import Gedcom
from .report import Report
from .report.tex import texBuilder, texChapterBuilder


def main(argv=None):
    """CLI: generate a narrative LaTeX report."""
    ap = argparse.ArgumentParser(
        description="Generate a narrative LaTeX report from a "
                    "GEDCOM file.")
    ap.add_argument("-o", "--outfile", default="pyged.tex",
                    help="output file name (default: pyged.tex)")
    ap.add_argument("-i", "--gedcom", required=True,
                    help="GEDCOM source file")
    ap.add_argument("-I", "--individual", default=None,
                    help="xref of the individual to report from")
    ap.add_argument("-T", "--title", default=None,
                    help="title for the report or chapter")
    ap.add_argument("-N", "--max-gen", type=int, default=5,
                    help="number of generations to include "
                         "(default: 5)")
    ap.add_argument("-D", "--descendants", action="store_true",
                    help="make a descendants report")
    ap.add_argument("-c", "--chapter", action="store_true",
                    help="make a chapter rather than a standalone "
                         "report")
    ap.add_argument("-s", "--section", action="store_true",
                    help="make a section rather than a standalone "
                         "report")
    ap.add_argument("-m", "--individuals", action="store_true",
                    help="list the given individual xrefs")
    ap.add_argument("--author", default=None,
                    help="author for the title page "
                         "(default: the builder's)")
    ap.add_argument("--media-dir", metavar="DIR", default=None,
                    help="media directory for \\graphicspath, so "
                         "images resolve (default: 'media' next to "
                         "the GEDCOM file; 'none' disables)")
    ap.add_argument("xrefs", nargs="*",
                    help="individuals to list (with -m)")
    args = ap.parse_args(argv)

    media_dir = args.media_dir
    if media_dir is None:
        media_dir = os.path.join(
            os.path.dirname(os.path.abspath(args.gedcom)), "media")
    if media_dir == "none":
        media_dir = None
    kwargs = {"author": args.author, "graphicspath": media_dir}

    g = Gedcom(args.gedcom)
    if args.chapter:
        bld = texChapterBuilder(args.outfile, headertype="chapter",
                                **kwargs)
    elif args.section:
        bld = texChapterBuilder(args.outfile, headertype="section",
                                **kwargs)
    else:
        bld = texBuilder(args.outfile, **kwargs)
    r = Report(g, bld)
    if args.individuals:
        r.indireport(args.xrefs, header=args.title)
    elif args.descendants:
        r.descendants(args.individual, args.max_gen,
                      header=args.title)
    else:
        r.stamtavle(args.individual, args.max_gen, header=args.title)
    return 0


if __name__ == "__main__":
    sys.exit(main())
