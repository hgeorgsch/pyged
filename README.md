# pyged - GEDCOM parser and report generator

This project provides the `pyged` package for python.
providing a portfolio of scripts as well as two library
modules.

+ `pyged.gedcom` is a simple GEDCOM parser library
+ `pyged.report` is a library to produce reports, particularly in
  TeX format, from GEDCOM files parsed by the above library.

The report generator is original work, while the GEDCOM parser
was originally a fork of
[dijxtra's project](https://github.com/dijxtra/simplepyged),
which in turn was based on 
[another project](http://ilab.cs.byu.edu/cs460/2006w/assignments/program1.html).
Several changes have been made to the parser, with an object
oriented data model mirroring the GEDCOM model.
It still only recognises a subset of GEDCOM 5.5 tags.

## Design criterion: the vault is a faithful GEDCOM editor

The markdown vault (`mkmarkdown`/`reconstruct`/`refresh`) is not a
rendered view of a GEDCOM file - the two are representations of
one database, and editing either must stay lossless.  "Faithful"
is defined operationally and enforced by proofs, not by intention:

1. **No model conversion** - a page's YAML front matter *is* the
   GEDCOM record, order-preserving and duplicate-safe.  One
   syntactic mapping: GEDCOM pointers are written `%%key%%`
   (`yamlged.yaml_value`/`gedcom_value` at the YAML boundary),
   because pandoc parses `@key@`-shaped strings as citations -
   the mapping is symmetric, hand-written `@key@` still parses,
   and the reconstruction proofs cover it.
2. **No silent loss or normalization** - record ordering, dialect
   and custom tags ride through verbatim; nothing is "tidied".
3. **Byte-exact reconstruction** - `reconstruct --check` proves
   the vault rebuilds the canonical master exactly.
4. **Standard-YAML equivalence** - front matter parses to the
   same data under any standard YAML parser (verified with
   PyYAML across all 20k+ pages).

Consequence for all future work: every feature that edits or
transforms data must preserve these invariants.  Values with
several homes (e.g. a shared note rendered on several pages)
follow consensus-or-conflict - never last-writer-wins.  The hot
loop is rapid vault self-consistency (`refresh`); reconciling to
the GEDCOM master is batch.

## Working with the vault

The editor loop has three layers; all commands run from the
genealogy repository with `PYTHONPATH=.../pyged/src`:

```sh
# render the vault from the master (first time)
python3 -m pyged.mkmarkdown webtrees/hgs.ged -o markdown

# the editing hot loop: reconcile vault edits in place
python3 -m pyged.refresh markdown --check webtrees/hgs.ged

# prove the vault still mirrors the master
python3 -m pyged.reconstruct markdown --check webtrees/hgs.ged
```

Media records render as pages showing their artifact - images
embed, Word documents as their extracted text and images, PDFs
and other files as download links; source pages collect their
OBJE artifacts under Vedlegg, and person/family pages embed
photos (`_USE N` and non-photos stay links) - each embed as a
captioned Quarto figure: the media title and its descriptive
NOTE form the caption, so many images per page stay readable.
All of it is
display-only body content, so the roundtrip proofs are
unaffected.  The files are staged from the GEDCOM's media tree
into `<vault>/media-files/` (gitignored; only what the rendered
pages reference, write-if-changed, `--media-dir none` disables):

```sh
python3 -m pyged.mkmarkdown webtrees/hgs.ged -o markdown \
    --media-dir webtrees/media      # the default
```

The «Kjelder» sections cite through Quarto's citation engine:
each rendering writes `bibliography.bib` next to the pages (one
entry per source - the curated `_TEX` entry, or a clean fallback
built from AUTH/TITL/PUBL), and the Kjelder items are citeproc
citation calls.  The generated `_quarto.yml` declares
`bibliography: bibliography.bib` and `lang: nn` - both are
suggested defaults, free to change; a user-owned `_quarto.yml`
that predates them must carry the two keys (mkmarkdown prints
notes when they are missing - without the bibliography key the
citations render literally as `[@S16]`).

`refresh` is the day-to-day command: it loads the vault, applies
hand edits (front matter, note bodies, inline shared-note
copies), reconciles every INDI-FAM link (establishment and
removal propagate to the other side; role conflicts, dangling
pointers and genuinely ambiguous edits abort with nothing
written), re-renders changed pages and writes the updated
GEDCOM.  `--check MASTER` additionally reports drift against the
master (the three-way base that makes link edits unambiguous);
`--repair-links` fixes one-sided links inherited from the master
(refresh itself only reports them - record creation is not its
job).  One-sided links are errors by policy.

`relate` establishes relationships and writes both sides
directly:

```sh
python3 -m pyged.relate marry markdown @I1@ @I2@
python3 -m pyged.relate child markdown @F2942@ @I6481@
python3 -m pyged.relate child markdown @I2488@ @I9999@ \
    --new 'Given /Surname/'
```

`marry` couples two persons (a new family unless they already
are one); `child` links a child to a family, or to a parent via
their single spouse family (created when there is none);
`--new` creates a missing child as a stub; `--dry-run` validates
and prints without writing.

Master-side edits go through the verified patch pipeline
(`mkpatch`), never by hand.  A patch card is a text file of
stanzas; `mkpatch` applies it to the GEDCOM and reports every
change:

```text
--- @F2942@ MARR
replace DATE 15 FEB 1873 15 FEB 1776
add SOUR @S751@

--- @I666@
add FAMC @X3023@

--- new @I10270@ INDI
NAME New /Person/
SEX F
```

Stanza headers address a record (`--- @X@`), an event
(`--- @X@ MARR`), the HEAD record (`--- HEAD`), or a sweep over
every record (`--- every CHAN`).  Operations are `replace TAG
OLD NEW`, `add TAG VALUE [before TAG]` (with indented lines as
nested children), `replace-value OLD NEW` (event stanza, edits
the event line itself), and `delete TAG [VALUE]` (all matches
without a value; the unique match with one; in an event stanza
the whole event subtree is searched), and `retag TAG NEWTAG
TEMPLATE` (renames matching lines, keeping level and position;
TEMPLATE may contain `{}` for the old value - portability
mapping of custom tags to standard ones).  Explicit stanzas
refuse when nothing matches; sweeps are lenient and never touch
CHAN (mechanical cleanup keeps historical change dates).  Stanzas
record what they changed in the change log, and every touched
record gets an updated CHAN (except HEAD and sweeps).

The proofs are executable: `python3 -m unittest discover -s
src/pyged/tests -t src` runs the suite that pins the criterion -
roundtrip on a synthetic vault, referential integrity, relate
behaviour, shared-note consensus, and the patch language.

## LaTeX reports

Beside the vault, pyged generates targeted narrative LaTeX
reports from the same GEDCOM (issue #29).  All commands are
modules (`python3 -m pyged.<tool>`); nothing is installed onto
the path:

```sh
# ancestor table (stamtavle) for one person, 5 generations
python3 -m pyged.mkreport -i webtrees/hgs.ged -I @I666@ -N 5

# descendants report / listed individuals
python3 -m pyged.mkreport -i ... -I @I1@ -D
python3 -m pyged.mkreport -i ... -m @I1@ @I2@

# the direct line between two people, with biographies
python3 -m pyged.mktexline -i ... -I @I1@ -T @I9776@ -b

# the same line as plain text
python3 -m pyged.mkline -i ... -I @I1@ -T @I9776@

# TikZ pedigree/descendant graphs (compile with LuaLaTeX)
python3 -m pyged.mkgraph -i ... -I @I666@ -N 4
```

The report drivers take `--author` (title page) and
`--media-dir` (default: `media` next to the GEDCOM, like
mkmarkdown; `'none'` disables) which puts a `\graphicspath` in
the preamble so the media records' FILE paths resolve; images
follow the same `_USE` curation switch as the vault.  Reports
cite sources as `\cite{<xref>}` and emit a matching `.bib`
alongside the `.tex` - keys are the bare xrefs, consistent with
the `_TEX` entries in the master.

The output uses the repo's own `llbook` LaTeX package; compile
with

```sh
TEXINPUTS=.../pyged/texinputs: pdflatex report.tex
bibtex report && pdflatex report.tex && pdflatex report.tex
```

Graph output (`mkgraph`) needs `lualatex` instead (TikZ graph
drawing).  Chapters and sections (`mkreport -c` / `-s`) are
fragments for a parent document: the `\graphicspath` hint is
written as a comment to move into the parent's preamble.

Multi-file books share one history: pass the same dict as
`Report(gedcom, builder, history=h)` to every chapter's Report
(the `mktex.py`-style builds), and a person already reported in
an earlier chapter is cross-referenced - «Erik Hansson (sjå
nr. 12)», hyperlinked to the original entry's label - instead
of being re-reported in full.  Labels are the xrefs
(`\label{@I8973@}`), so references resolve across the combined
book.  Private histories (the default) behave as before.

Two narration conventions: death renders as the dagger (†)
where the report narrates it - event listings and child lines -
and the word «død» elsewhere (notes, source quotes: «døde»,
«dødsannonse») is never rewritten; death is narrated last among
an entry's events, after the life events and before burial.

## Large site builds

Rendering the full site with quarto runs one pandoc conversion
per page (20,000+ pages for a large tree).  Pandoc can segfault
nondeterministically under load - on one machine, three bare
crashes in under 400 pages while other work competed for CPU,
but only one in 20,001 pages on an otherwise idle box, and the
crashing page always renders fine on retry.  `tools/pandoc-retry`
wraps pandoc for exactly this: it retries the conversion, saves
the crashing inputs under `$PANDOC_RETRY_LOG` (default
`/tmp/pandoc-crashes`) for later minimisation, and gives up only
after 5 consecutive segfaults on the same input.  Point quarto at
it with

```sh
QUARTO_PANDOC=/path/to/tools/pandoc-retry quarto render
```

The wrapper needs the path to quarto's bundled pandoc in
`PANDOC_RETRY_PANDOC` when quarto is installed elsewhere than
`/opt/quarto`.  Do not run heavy CPU work in parallel with a
full render.

Quarto's own runtime (deno) has shown the same nondeterministic
segfault behaviour when preparing large projects for `quarto
preview` (crashes twice, then serves fine on the third run);
retry the preview command when it dies during "Preparing to
preview".

One known, benign warning: `Invalid URI ... Saksk%F8bing ... in
attribute 'href'`.  The gravminderegistrering.dk record (media
M146, source S658) is stored with Latin-1 percent-escapes (%F8 =
ø), which the 2011-era server requires - the UTF-8 form (%C3%B8)
returns HTTP 500.  WHATWG URL rules reject the stored form, so
Quarto's validator warns; browsers are lenient and the link
works.  Do not "fix" the URL.

(The `Citeproc: citation ... not found` warning class described
here earlier is gone: front-matter pointers are now written
`%%key%%`, so pandoc never sees citation-shaped values - see the
design section and issue #33.)

## Text import

Bulk data entry from simple text formats (issue #24) - for the
transcription session where a source yields a whole family group
or ahnentafel at once:

```sh
# ahnentafel: numbered ancestors
python3 -m pyged.importtext -i base.ged -o out.ged \
    -s "@S17@" -p "page:32" --ancestors ahn.txt

# descendant list: couples, marriages, children
python3 -m pyged.importtext -i base.ged -o out.ged \
    -s "@S17@" --descendants desc.txt
```

Both formats use `;`-separated fields per person - name,
`(birth-death)` years, `<REFN>`, `[gender]`, and free-text notes:

```text
1. Anna /Test/; (1900-1990); [F] notattekst
```

The descendant list additionally numbers children, supports
`gm.`/`g.` for spouses and marriage dates, and `source.`/`page.`
directives (see `pyged.gedcom.mkrecords` for the full grammar).
The formats and this tool are under construction - new records
are added directly to the output file, so review it as an
evidence card before it touches the master.

## Documentation and Examples

+ Documentation under `docs/`
+ Examples under `examples/`

Documentation and examples are generally long out of date. (**TODO**)
If you want to use `pyged`, please get in touch and I'll see
what I can do in terms of documentation.

API documentation for the maintained modules (the vault
pipeline and the gedcom library) is built from the docstrings
by [pdoc](https://pdoc.dev) on every push to master and
published to GitHub Pages; see `.github/workflows/docs.yml`.

## License

All code is licensed under GPL v.3 or newer.


## Some comments on design

First of all, many attempts have been made to simplify the
code.
In particular, this is evident in the gedcom module.
We have a new common superclass of the
`Gedcom` and `Line` classes, to unify the structure
and provide some related functionality once and for all.
Several attributes from the `Gedcom` class have been 
removed, and are instead generated on the fly by accessor methods.

Some objects which used to be lists are now generators instead,
based on the idea that most of the time, all you want is the
iterator.

The parser methods have been simplified and also changed to comply
more closely with the Gedcom standard.  Whitespace in the value field 
is no longer stripped, and whitespace is now allowed inside xref strings.

In this simplification, we have strived to retain compatibility.
However, in the case of the event classes, this was not possible.
The comma separated place strings are now split into a list of 
strings, to make it easier to use the hierarchical structure
recommended by Gedcom.  To represent dates, we have created a
new `Date` class to handle the many forms of approximate
dates supported in Gedcom.  All use of event objects must be
updated accordingly.

## Version History

+ v0.2.1.  Bugfix in metadata
+ v0.2.0.  First version released on PyPI - still rudimentary and undocumented.
+ v0.1.1.  Preliminary version, debugging the packaging info for PyPI
+ v0.1.  Unreleased versions, available on github.
