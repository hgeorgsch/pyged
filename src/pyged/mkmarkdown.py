# -*- coding: utf-8 -*-
"""
mkmarkdown - render a GEDCOM file as a hyperlinked markdown vault.

Every record gets one page, named by its xref (e.g. person/I2488.md),
so links remain stable no matter how names or data change.  All output
is plain CommonMark with a small YAML front matter, suitable for
browsing with any markdown tool (Quarto, MystMD, Logseq, ...).

Usage:
    python3 -m pyged.mkmarkdown [-o OUTDIR] [--only @I1@,@F1@,...] file.ged

The --only option renders just the cluster of records reachable from
the given xrefs (persons, their families and kin, cited sources).

This is a trial implementation (2026-12-31).
"""

import argparse
import os
import re
import sys

from .gedcom import Gedcom
from .gedcom import yamlged
from .gedcom.records import Individual, Family, Source, Note


# ------------------------------------------------------------------ dates

MONTHS = {
    "JAN": "januar", "FEB": "februar", "MAR": "mars", "APR": "april",
    "MAY": "mai", "JUN": "juni", "JUL": "juli", "AUG": "august",
    "SEP": "september", "OCT": "oktober", "NOV": "november",
    "DEC": "desember",
}

def norw_date(raw):
    """Prettify a GEDCOM DATE value as Norwegian text."""
    if raw is None:
        return ""
    s = raw.strip()
    m = re.fullmatch(r"(\d{1,2}) ([A-Z]{3}) (\d{3,4})", s)
    if m and m.group(2) in MONTHS:
        return f"{int(m.group(1))}. {MONTHS[m.group(2)]} {m.group(3)}"
    m = re.fullmatch(r"(\d{3,4})", s)
    if m:
        return s
    m = re.fullmatch(r"ABT (\d{3,4})", s)
    if m:
        return f"om lag {m.group(1)}"
    m = re.fullmatch(r"AFT (\d{3,4})", s)
    if m:
        return f"etter {m.group(1)}"
    m = re.fullmatch(r"BEF (\d{3,4})", s)
    if m:
        return f"før {m.group(1)}"
    m = re.fullmatch(r"BET (\d{3,4}) AND (\d{3,4})", s)
    if m:
        return f"mellom {m.group(1)} og {m.group(2)}"
    m = re.fullmatch(r"FROM (\d{3,4}) TO (\d{3,4})", s)
    if m:
        return f"frå {m.group(1)} til {m.group(2)}"
    return s


def clean_place(raw):
    """Trim empty segments from a PLAC value."""
    if raw is None:
        return ""
    parts = [p.strip() for p in raw.split(",")]
    return ", ".join(p for p in parts if p)


# ------------------------------------------------------------------ links

def pref(xref):
    """Strip @ signs from an xref."""
    return xref.strip("@")


def person_name(ind):
    first, last = ind.name()
    n = (first + " " + last).strip()
    return n if n else pref(ind.xref())


def life_years(ind):
    b, d = ind.birth_year(), ind.death_year()
    def f(y): return str(y) if y else "?"
    if b or d:
        return f" ({f(b)}–{f(d)})"
    return ""


def plink(ind):
    """Markdown link to a person page."""
    if ind is None:
        return "ukjend"
    return f"[{person_name(ind)}]({'../person/' + pref(ind.xref()) + '.md'})"


def flink(fam):
    """Markdown link to a family page."""
    return f"[{pref(fam.xref())}]({'../family/' + pref(fam.xref()) + '.md'})"


def slink(sour, page=None):
    """Markdown link to a source page, with optional page reference."""
    label = pref(sour.xref())
    out = f"[{label}]({'../source/' + pref(sour.xref()) + '.md'})"
    if page:
        out += f", {page}"
    return out


# ------------------------------------------------------------- citations

def line_citations(line):
    """Citation string for SOUR children of a line, or None."""
    out = []
    for s in line.children_tags("SOUR"):
        v = s.value()
        page = s.children_single_val("PAGE")
        if v.startswith("@"):
            rec = s._dict.get(v) if hasattr(s, "_dict") else None
            if rec is not None:
                out.append(slink(rec, page))
            else:
                out.append(v + (f", {page}" if page else ""))
        else:
            out.append(v)
    return (" — " + "; ".join(out)) if out else ""


# ------------------------------------------------- gedcom front matter

def fm_block(rec):
    """Front matter lines replicating the full GEDCOM record."""
    rtype, root_value, children = rec
    out = []
    if root_value:
        yamlged.dump_value(root_value, 0, out)
    out.append(f"type: {rtype}")
    out.append("record:")
    yamlged.dump_seq(children, 2, out)
    return out


def record_page(xref, rec, label):
    """Minimal page for record types without a narrative rendering."""
    rtype, root_value, children = rec
    fm = ["---", f"xref: {pref(xref)}", f"type: {rtype}"]
    if root_value:
        yamlged.dump_value(root_value, 0, fm)
    fm.append("record:")
    yamlged.dump_seq(children, 2, fm)
    fm.append("---")
    body = [f"# {label} {pref(xref)} <!-- {pref(xref)} -->", ""]
    if root_value:
        body += [root_value.rstrip("\n"), ""]
    for tag, val, kids in children:
        if val:
            body.append(f"- **{tag}:** " + val.split("\n")[0])
    body.append("")
    return "\n".join(fm + body).rstrip() + "\n"


# ------------------------------------------------------------------ pages

EVENT_LABELS = {
    "BIRT": "Fødd", "CHR": "Døypt", "BAPM": "Døypt", "ADOP": "Adoptert",
    "DEAT": "Døydde", "BURI": "Gravlagd", "CREM": "Kremert",
    "OCCU": "Yrke", "RESI": "Bustad", "EVEN": "Hending",
    "IMMI": "Innvandra", "EMIG": "Utvandra", "NATU": "Statsborgar",
}


def event_text(label, ev, xref, tag):
    date = norw_date(ev.children_single_val("DATE"))
    place = clean_place(ev.children_single_val("PLAC"))
    bits = [label + ":"] if label else []
    if date:
        bits.append(date)
    if place:
        bits.append("i " + place if date else place)
    txt = " ".join(bits) if bits else label
    return f"{txt} <!-- {pref(xref)}:{tag} -->{line_citations(ev)}"


def notes_block(rec, seen_notes):
    """Return (heading, lines) for NOTE children of a record."""
    lines = []
    for n in rec.children_tags("NOTE"):
        v = n.value()
        if v.startswith("@"):
            note = n._dict.get(v) if hasattr(n, "_dict") else None
            if note is not None:
                if note.xref() in seen_notes:
                    continue
                seen_notes.add(note.xref())
                text = note.value_cont().strip()
            else:
                continue
        else:
            text = n.value_cont().strip()
        if text:
            lines.append(text)
    return lines


def person_page(g, ind, yrec):
    """Render one person page; return markdown text."""
    x = ind.xref()
    seen_notes = set()
    out = []
    first, last = ind.name()
    out.append("---")
    out.append("title: " + yamlged.scalar(person_name(ind)
                                         + life_years(ind)))
    out.append(f"xref: {pref(x)}")
    if first:
        out.append("given: " + yamlged.scalar(first))
    if last:
        out.append("surname: " + yamlged.scalar(last))
    if ind.birth_year():
        out.append(f"birth: {ind.birth_year()}")
    if ind.death_year():
        out.append(f"death: {ind.death_year()}")
    out.extend(fm_block(yrec))
    out.append("---")
    out.append("")
    out.append(f"# {person_name(ind)}{life_years(ind)} <!-- {pref(x)} -->")
    out.append("")

    # Intro sentence
    b, d = ind.birth_year(), ind.death_year()
    if b and d:
        out.append(f"*{person_name(ind)}* vart fødd i {b} og døydde i {d}.")
    elif b:
        out.append(f"*{person_name(ind)}* vart fødd i {b}.")
    elif d:
        out.append(f"*{person_name(ind)}* døydde i {d}.")
    if out[-1]:
        out.append("")

    # Facts
    facts = []
    for tag in ("BIRT", "CHR", "BAPM", "ADOP", "DEAT", "BURI", "CREM"):
        for ev in ind.children_tags(tag):
            facts.append("- " + event_text(EVENT_LABELS[tag], ev, x, tag))
    for ev in ind.children_tags("OCCU"):
        val = ev.value().strip()
        label = f"Yrke: {val}" if val else "Yrke"
        facts.append("- " + event_text(label, ev, x, "OCCU"))
    for ev in ind.children_tags("RESI"):
        facts.append("- " + event_text("Bustad", ev, x, "RESI"))
    for ev in ind.children_tags("EVEN"):
        typ = ev.children_single_val("TYPE")
        facts.append("- " + event_text(
            f"Hending ({typ})" if typ else "Hending", ev, x, "EVEN"))
    if facts:
        out.append("## Fakta")
        out.append("")
        out.extend(facts)
        out.append("")

    # Relations (ASSO)
    assos = []
    for a in ind.children_tags("ASSO"):
        v = a.value()
        rec = a._dict.get(v) if (v.startswith("@") and hasattr(a, "_dict")) else None
        rel = None
        for c in a.children_lines():
            if c.tag() == "RELA":
                rel = c.value()
        if rec is not None and hasattr(rec, "name"):
            assos.append(f"- {rel or 'samanheng'}: {plink(rec)}")
        elif rel:
            assos.append(f"- {rel}: {v}")
    if assos:
        out.append("## Samanhengar")
        out.append("")
        out.extend(assos)
        out.append("")

    # Families
    pfams = ind.parent_families()
    spfams = [f for f in ind.families()]
    if pfams or spfams:
        out.append("## Familier")
        out.append("")
        for fam in pfams:
            dad, mum = fam.husband(), fam.wife()
            out.append(f"- Foreldre: {plink(dad)} og {plink(mum)} "
                       f"({flink(fam)})")
            out.append(f"  <!-- {pref(x)}:FAMC:{pref(fam.xref())} -->")
        for fam in spfams:
            spouse = fam.wife() if fam.husband() is ind else fam.husband()
            marr = ""
            for m in fam.children_tags("MARR"):
                d = norw_date(m.children_single_val("DATE"))
                p = clean_place(m.children_single_val("PLAC"))
                if d:
                    marr = f" {d}" + (f" i {p}" if p else "")
                    break
            if marr:
                lead = f"Gift{marr} med "
            else:
                lead = "Gift med "
            out.append(f"- {lead}{plink(spouse)} "
                       f"({flink(fam)})"
                       f" <!-- {pref(x)}:FAMS:{pref(fam.xref())} -->")
            for c in fam.children():
                cy = c.birth_year()
                out.append(f"  - {plink(c)}"
                           f" ({cy if cy else '?'})"
                           f" <!-- {pref(c.xref())}:FAMC:{pref(fam.xref())} -->")
        out.append("")

    # Sources
    srcs = []
    for s in ind.children_tags("SOUR"):
        v = s.value()
        page = s.children_single_val("PAGE")
        if v.startswith("@"):
            rec = s._dict.get(v) if hasattr(s, "_dict") else None
            if rec is not None:
                srcs.append(slink(rec, page))
        elif v.strip():
            srcs.append(v.strip())
    if srcs:
        out.append("## Kjelder")
        out.append("")
        for s in srcs:
            out.append(f"- {s}")
        out.append("")

    # Notes
    nlines = notes_block(ind, seen_notes)
    if nlines:
        out.append("## Merknadar")
        out.append("")
        for t in nlines:
            out.append(t)
            out.append("")

    return "\n".join(out).rstrip() + "\n"


FAM_EVENT_LABELS = {"MARR": "Gift", "ENGA": "Forlova", "DIV": "Skilt",
                    "DIVF": "Søksmål om skilsmisse", "ANUL": "Annullert"}


def family_page(g, fam, yrec):
    """Render one family page; return markdown text."""
    x = fam.xref()
    seen_notes = set()
    dad, mum = fam.husband(), fam.wife()
    out = []
    out.append("---")
    out.append(f"xref: {pref(x)}")
    out.extend(fm_block(yrec))
    out.append("---")
    out.append("")
    out.append(f"# Familien {pref(x)} <!-- {pref(x)} -->")
    out.append("")
    out.append(f"{plink(dad)} × {plink(mum)}")
    out.append("")

    for tag in ("MARR", "ENGA", "DIV", "DIVF", "ANUL"):
        for ev in fam.children_tags(tag):
            out.append("- " + event_text(FAM_EVENT_LABELS[tag], ev, x, tag))
    out.append("")

    kids = fam.children()
    if kids:
        out.append("## Born")
        out.append("")
        for c in kids:
            cy = c.birth_year()
            out.append(f"- {plink(c)} ({cy if cy else '?'})"
                       f" <!-- {pref(c.xref())}:CHIL -->")
        out.append("")

    srcs = []
    for s in fam.children_tags("SOUR"):
        v = s.value()
        page = s.children_single_val("PAGE")
        if v.startswith("@"):
            rec = s._dict.get(v) if hasattr(s, "_dict") else None
            if rec is not None:
                srcs.append(slink(rec, page))
    if srcs:
        out.append("## Kjelder")
        out.append("")
        out.extend(f"- {s}" for s in srcs)
        out.append("")

    nlines = notes_block(fam, seen_notes)
    if nlines:
        out.append("## Merknadar")
        out.append("")
        for t in nlines:
            out.append(t)
            out.append("")

    return "\n".join(out).rstrip() + "\n"


def source_page(g, src, src_rec):
    """Render one source page; return markdown text."""
    x = src.xref()
    seen_notes = set()
    out = []
    title = None
    for t in src.children_tags("TITL"):
        title = t.value_cont().strip()
    out.append("---")
    out.append(f'xref: {pref(x)}')
    if title:
        out.append("title: " + yamlged.scalar(title))
    out.extend(fm_block(src_rec))
    out.append("---")
    out.append("")
    out.append(f"# {title or pref(x)} <!-- {pref(x)} -->")
    out.append("")

    for p in src.children_tags("PUBL"):
        out.append(f"**Utgjeving:** {p.value_cont().strip()}")
        out.append("")
    for r in src.children_tags("REPO"):
        v = r.value()
        if v.startswith("@"):
            rec = r._dict.get(v) if hasattr(r, "_dict") else None
            if rec is not None:
                out.append(f"**Arkiv:** {rec.value_cont().strip()}")
                out.append("")

    for t in src.children_tags("TEXT"):
        out.append("```text")
        out.append(t.value_cont().strip("\n"))
        out.append("```")
        out.append("")

    # Media links (typically URLs to Digitalarkivet etc.)
    urls = []
    for o in src.children_tags("OBJE"):
        f = getattr(o, "_file", None)
        if f and f.startswith("http"):
            urls.append(f)
        elif f:
            urls.append(f)
    if urls:
        out.append("## Lenker")
        out.append("")
        for u in urls:
            if u.startswith("http"):
                out.append(f"- [{u}]({u})")
            else:
                out.append(f"- {u}")
        out.append("")

    nlines = notes_block(src, seen_notes)
    if nlines:
        out.append("## Merknadar")
        out.append("")
        for t in nlines:
            out.append(t)
            out.append("")
    return "\n".join(out).rstrip() + "\n"


# ------------------------------------------------------------------ index

NORM = {"å": "å", "æ": "æ", "ø": "ø"}  # keep; sort key below


def sortkey_name(ind):
    first, last = ind.name()
    return (last.lower(), first.lower(), pref(ind.xref()))


def write_lists(g, outdir, inds):
    os.makedirs(os.path.join(outdir, "list"), exist_ok=True)
    path = os.path.join(outdir, "list", "personer.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("---\ntitle: \"Personar\"\n---\n\n# Personar\n\n")
        for ind in sorted(inds, key=sortkey_name):
            first, last = ind.name()
            disp = (last + ", " + first) if last else person_name(ind)
            f.write(f"- [{disp}]({'../person/' + pref(ind.xref()) + '.md'})"
                    f"{life_years(ind)}\n")
    path = os.path.join(outdir, "list", "kjelder.md")
    srcs = unique_records(g, Source)
    with open(path, "w", encoding="utf-8") as f:
        f.write("---\ntitle: \"Kjelder\"\n---\n\n# Kjelder\n\n")
        for s in sorted(srcs, key=lambda s: pref(s.xref())):
            title = None
            for t in s.children_tags("TITL"):
                title = t.value_cont().strip()
            f.write(f"- [{title or pref(s.xref())}]"
                    f"({'../source/' + pref(s.xref()) + '.md'})\n")


def write_index(g, outdir, inds, fams, srcs, yhead):
    path = os.path.join(outdir, "index.md")
    fm = ['---', 'title: "Slektsarkivet"', 'gedcom-head:']
    yamlged.dump_seq(yhead[2], 2, fm)
    fm.append('---')
    body = ["", "# Slektsarkivet", ""]
    body.append(f"Generert frå GEDCOM-arkivet. "
                f"{len(inds)} personar, {len(fams)} familier, "
                f"{len(srcs)} kjelder.\n\n")
    body.append("- [Personar](list/personer.md)\n")
    body.append("- [Kjelder](list/kjelder.md)\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(fm + body))


# ------------------------------------------------------------- clustering

def cluster(g, xrefs):
    """Expand a set of xrefs to a tight cluster of related records.

    From each given person: the person, their parent families (with
    parents), their spouse families (with spouse and children), and
    all cited sources.  Family members are included as pages, but not
    expanded further.
    """
    persons, fams, sources = set(), set(), set()
    queue = []

    def person_sources(rec):
        for s in rec.children_tags("SOUR"):
            v = s.value()
            if v.startswith("@"):
                r = rec._dict.get(v) if hasattr(rec, "_dict") else None
                if r is not None:
                    sources.add(r.xref())

    def family_sources(fam):
        for tag in ("MARR", "ENGA", "DIV", "DIVF"):
            for ev in fam.children_tags(tag):
                person_sources(ev)
        person_sources(fam)

    def add_family(fam):
        if fam is None or fam.xref() in fams:
            return
        fams.add(fam.xref())
        family_sources(fam)
        for p in (fam.husband(), fam.wife()):
            if p is not None:
                persons.add(p.xref())
        for c in fam.children():
            persons.add(c.xref())

    def expand_person(ind):
        if ind is None or ind.xref() in persons:
            return
        persons.add(ind.xref())
        person_sources(ind)
        for fam in ind.parent_families():
            add_family(fam)
        for fam in ind.families():
            add_family(fam)

    for x in xrefs:
        x = x if x.startswith("@") else "@" + x.strip("@") + "@"
        rec = g.get_record(x)
        if rec is None:
            print(f"Warning: no record {x}", file=sys.stderr)
            continue
        if isinstance(rec, Individual):
            expand_person(rec)
        elif isinstance(rec, Family):
            add_family(rec)
        else:
            sources.add(rec.xref())
    return persons, fams, sources


def unique_records(g, cls):
    """All unique records of a class, ignoring REFN aliases."""
    seen = set()
    out = []
    for r in g.record_dict().values():
        if isinstance(r, cls) and r.xref() not in seen:
            seen.add(r.xref())
            out.append(r)
    return out


# ------------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Render a GEDCOM file as a markdown vault.")
    ap.add_argument("gedcom", help="GEDCOM file")
    ap.add_argument("-o", "--output", default="markdown",
                    help="output directory (default: markdown)")
    ap.add_argument("--only", default=None,
                    help="comma-separated xrefs; render only their cluster")
    args = ap.parse_args(argv)

    with open(args.gedcom, encoding="utf-8", newline="") as f:
        text = f.read()
    yhead, yrecs = yamlged.parse_gedcom(text)
    g = Gedcom(args.gedcom)
    inds = unique_records(g, Individual)
    fams = unique_records(g, Family)
    srcs = unique_records(g, Source)

    if args.only:
        px, fx, sx = cluster(g, [x.strip() for x in args.only.split(",")])
        inds = [i for i in inds if i.xref() in px]
        fams = [f for f in fams if f.xref() in fx]
        srcs = [s for s in srcs if s.xref() in sx]

    for sub in ("person", "family", "source", "note", "media",
                "repo", "submitter", "list"):
        os.makedirs(os.path.join(args.output, sub), exist_ok=True)

    for ind in inds:
        p = os.path.join(args.output, "person", pref(ind.xref()) + ".md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(person_page(g, ind, yrecs[ind.xref()]))
    for fam in fams:
        p = os.path.join(args.output, "family", pref(fam.xref()) + ".md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(family_page(g, fam, yrecs[fam.xref()]))
    for s in srcs:
        p = os.path.join(args.output, "source", pref(s.xref()) + ".md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(source_page(g, s, yrecs[s.xref()]))

    if not args.only:
        for sub, rtype, label in (("note", "NOTE", "Notat"),
                                  ("media", "OBJE", "Media"),
                                  ("repo", "REPO", "Arkiv"),
                                  ("submitter", "SUBM", "Innsendar")):
            n = 0
            for xref, rec in yrecs.items():
                if rec[0] != rtype:
                    continue
                p = os.path.join(args.output, sub, pref(xref) + ".md")
                with open(p, "w", encoding="utf-8") as f:
                    f.write(record_page(xref, rec, label))
                n += 1
        write_lists(g, args.output, inds)
        write_index(g, args.output, inds, fams, srcs, yhead)

    print(f"{len(inds)} personar, {len(fams)} familier, "
          f"{len(srcs)} kjelder skrivne til {args.output}/")


if __name__ == "__main__":
    main()
