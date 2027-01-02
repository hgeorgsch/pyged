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
from urllib.parse import quote

from . import bibdata
from . import media as mediastore
from .gedcom import Gedcom
from .gedcom import yamlged
from .gedcom.records import Individual, Family, Source, Note
from .reconstruct import PROV_OPEN_RE


# ------------------------------------------------------------------ dates

MONTHS = {
    "JAN": "januar", "FEB": "februar", "MAR": "mars", "APR": "april",
    "MAY": "mai", "JUN": "juni", "JUL": "juli", "AUG": "august",
    "SEP": "september", "OCT": "oktober", "NOV": "november",
    "DEC": "desember",
}

def norw_date(raw):
    """Prettify a GEDCOM DATE value as Norwegian text.

    Qualifiers (ABT/AFT/BEF, BET/AND, FROM/TO) render as
    Norwegian prose, with each endpoint formatted recursively -
    day-month and month-year endpoints included.
    """
    if raw is None:
        return ""
    s = raw.strip()
    m = re.fullmatch(r"FROM (.+?)(?: TO (.+))?", s)
    if m:
        d1 = norw_date(m.group(1))
        if m.group(2):
            return f"frå {d1} til {norw_date(m.group(2))}"
        return f"frå {d1}"
    m = re.fullmatch(r"TO (.+)", s)
    if m:
        return f"til {norw_date(m.group(1))}"
    m = re.fullmatch(r"BET (.+) AND (.+)", s)
    if m:
        return f"mellom {norw_date(m.group(1))} og {norw_date(m.group(2))}"
    m = re.fullmatch(r"ABT (.+)", s)
    if m:
        return f"om lag {norw_date(m.group(1))}"
    m = re.fullmatch(r"AFT (.+)", s)
    if m:
        return f"etter {norw_date(m.group(1))}"
    m = re.fullmatch(r"BEF (.+)", s)
    if m:
        return f"før {norw_date(m.group(1))}"
    m = re.fullmatch(r"(\d{1,2}) ([A-Z]{3}) (\d{3,4})", s)
    if m and m.group(2) in MONTHS:
        return f"{int(m.group(1))}. {MONTHS[m.group(2)]} {m.group(3)}"
    m = re.fullmatch(r"([A-Z]{3}) (\d{3,4})", s)
    if m and m.group(1) in MONTHS:
        return f"{MONTHS[m.group(1)]} {m.group(2)}"
    m = re.fullmatch(r"(\d{3,4})", s)
    if m:
        return s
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
    """The person's display name, or the bare xref when nameless."""
    first, last = ind.name()
    n = (first + " " + last).strip()
    return n if n else pref(ind.xref())


def life_years(ind):
    """The (birth–death) years suffix for a heading ('?' for the
    unknown side; '' when neither is known)."""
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


def kilde_ref(sour, page=None):
    """Reference line(s) for the Kjelder list (issue 23).

    The item keeps the hyperlink for navigation and adds a
    citeproc citation call, `[@S16, page 32]`, so Quarto's CSL
    engine renders the full citation details inline (and the
    complete reference at the page bottom).  Returns markdown
    lines (the list item plus wrapped continuations).
    """
    key = pref(sour.xref())
    link = f"[{key}](../source/{key}.md)"
    cite = f"[@{key}, {page}]" if page else f"[@{key}]"
    return wrap_disp(f"- {link} {cite}", cont="  ")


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
    if children:
        out.append("record:")
        yamlged.dump_seq(children, 2, out)
    else:
        out.append("record: []")
    return out


def record_page(xref, rec, label):
    """Minimal page for record types without a narrative rendering.

    Record values always stay in the front matter here; the body is
    display only (reconstruct never reads it for these pages).
    """
    rtype, root_value, children = rec
    fm = ["---",
          "title: " + yamlged.scalar(f"{label} {pref(xref)}"),
          f"xref: {pref(xref)}", f"type: {rtype}"]
    if root_value:
        yamlged.dump_value(root_value, 0, fm)
    if children:
        fm.append("record:")
        yamlged.dump_seq(children, 2, fm)
    else:
        fm.append("record: []")
    fm.append("---")
    body = [f"# {label} {pref(xref)} <!-- {pref(xref)} -->", ""]
    if root_value:
        body += [root_value.rstrip("\n"), ""]
    for tag, val, kids in children:
        if val:
            body += wrap_disp(f"- **{tag}:** " + val.split("\n")[0])
    provenance(body, (rtype, root_value, children))
    body.append("")
    return "\n".join(fm + body).rstrip("\n") + "\n"


def note_page(xref, rec, label):
    """Page for a NOTE record: the text is the body.

    If the value is body-safe the front matter carries no `value:`
    and reconstruct reads the text from the body (everything after
    the heading).  Unsafe values stay in the front matter.
    """
    rtype, root_value, children = rec
    fm = ["---",
          "title: " + yamlged.scalar(f"{label} {pref(xref)}"),
          f"xref: {pref(xref)}", f"type: {rtype}"]
    body_res = bool(root_value) and yamlged.body_safe(root_value)
    if root_value and not body_res:
        yamlged.dump_value(root_value, 0, fm)
    if children:
        fm.append("record:")
        yamlged.dump_seq(children, 2, fm)
    else:
        fm.append("record: []")
    fm.append("---")
    body = [f"# {label} {pref(xref)} <!-- {pref(xref)} -->", ""]
    if body_res:
        body += yamlged.value_to_body_lines(root_value)
    elif root_value:
        for ln in root_value.rstrip("\n").split("\n"):
            body += wrap_disp(ln)
    provenance(body, rec)
    return "\n".join(fm + body).rstrip("\n") + "\n"


# ------------------------------------------------------------- media pages

def media_meta(rec):
    """(file, form, type, title) of a media record tree.

    The first FILE child decides (the parser's rule); the handful of
    webtrees records carrying a second FILE - a '-smaller' duplicate
    upload - are handled the same way everywhere.
    """
    file_val = form = mtype = titl = None
    for tag, val, kids in rec[2]:
        if tag == "TITL" and val:
            titl = val
        elif tag == "FILE" and val and file_val is None:
            file_val = val
            for t2, v2, k2 in kids:
                if t2 == "FORM" and v2:
                    form = v2
                    mtype = next((v3 for t3, v3, _ in k2
                                  if t3 == "TYPE"), None)
                elif t2 == "TITL" and v2:
                    titl = v2
    return file_val, form, mtype, titl


def media_page(xref, rec, label):
    """Page for an OBJE record: the artifact itself.

    The front matter mirrors the record exactly as record_page does
    (reconstruct never reads this body); the body shows the staged
    artifact - images embed, Word documents render as their
    extracted text and embedded images, PDFs and other files as
    download links.
    """
    rtype, root_value, children = rec
    fm = ["---",
          "title: " + yamlged.scalar(f"{label} {pref(xref)}"),
          f"xref: {pref(xref)}", f"type: {rtype}"]
    if root_value:
        yamlged.dump_value(root_value, 0, fm)
    if children:
        fm.append("record:")
        yamlged.dump_seq(children, 2, fm)
    else:
        fm.append("record: []")
    fm.append("---")
    body = [f"# {label} {pref(xref)} <!-- {pref(xref)} -->", ""]

    file_val, form, mtype, titl = media_meta(rec)
    if titl:
        body += [f"**{titl}**", ""]
    if not file_val:
        provenance(body, rec)
        return "\n".join(fm + body).rstrip("\n") + "\n"

    kind = mediastore.classify(file_val, form)
    if kind == "url":
        body += wrap_disp(f"- [{file_val}]({file_val})")
        provenance(body, rec)
        return "\n".join(fm + body).rstrip("\n") + "\n"

    rel = mediastore.media_rel(file_val)
    dst = staged_path(rel)
    if dst is None or not os.path.exists(dst):
        body += wrap_disp(f"- {rel} (fila er ikkje stasjona)")
    elif kind == "image":
        note = media_note_tree(rec)
        if note:
            body += figure_lines(xref, media_href(rel), None, note,
                                 titl or rel)
        else:
            body += [f"![{titl or rel}]({media_href(rel)})"]
    elif kind == "docx":
        body += ["::: {.source-text}"]
        paras = [p for p in mediastore.docx_paragraphs(dst) if p]
        for i, p in enumerate(paras):
            if i:
                body.append("")
            body.append(p)
        body += [":::", ""]
        for i, ext in enumerate(mediastore.docx_image_exts(dst), 1):
            img = f"{pref(xref)}-image{i}{ext}"
            irel = os.path.join(os.path.dirname(rel), img)
            body += [f"![{img}]({media_href(irel)})", ""]
        body += [f"[last ned]({media_href(rel)})"]
    else:
        body += wrap_disp(f"- [last ned]({media_href(rel)})")
    provenance(body, rec)
    return "\n".join(fm + body).rstrip("\n") + "\n"


# -------------------------------------------------------- body values

def collect_body_refs(rec, tags):
    """Move body-safe values of `tags` nodes into the page body.

    Walks the record tree in document order and replaces qualifying
    values with BodyRef placeholders (mutating the tree, which is
    used only for the front matter).  Returns a map id -> original
    value.  Values are excluded when they are xref pointers or not
    body-safe; those stay in the front matter.
    """
    bodymap = {}
    counters = {}

    def walk(nodes, skip=False):
        for nd in nodes:
            if (not skip and nd[0] in tags and nd[1]
                    and not nd[1].startswith("@")
                    and not isinstance(nd[1], yamlged.BodyRef)
                    and yamlged.body_safe(nd[1])):
                tag = nd[0]
                counters[tag] = counters.get(tag, 0) + 1
                bid = tag[0].lower() + str(counters[tag])
                bodymap[bid] = nd[1]
                nd[1] = yamlged.BodyRef(bid)
            # CHAN subtrees stay in the front matter: the
            # provenance notes render in their own callout box
            walk(nd[2], skip or nd[0] == "CHAN")

    walk(rec[2])
    return bodymap


def notes_blocks(g, rec, bodymap, seen_notes):
    """Merknadar blocks for all NOTE nodes in document order.

    Body-resident notes are wrapped in note markers (reconstruct
    reads them back); pointer notes show the referenced record's
    text (display only); front-matter notes show their text.
    """
    values = []

    def walk(nodes, skip=False):
        for nd in nodes:
            if not skip and nd[0] == "NOTE" and nd[1]:
                values.append(nd[1])
            # notes inside CHAN are provenance, not page prose:
            # they render in the provenance callout instead
            walk(nd[2], skip or nd[0] == "CHAN")

    walk(rec[2])
    blocks = []
    for v in values:
        if isinstance(v, yamlged.BodyRef):
            blocks.append([f"<!-- note {v.id} -->"]
                          + yamlged.value_to_body_lines(bodymap[v.id])
                          + [f"<!-- /note {v.id} -->"])
        elif v.startswith("@"):
            x = v.strip()
            if x in seen_notes:
                continue
            seen_notes.add(x)
            note = g.get_record(x)
            if note is not None:
                text = note.value_cont()
                # Editable inline copy of a shared note - but only
                # when the body encoding is exactly reversible, so
                # an unedited copy always equals the record (no
                # silent loss; same rule as note pages' body_safe).
                # Non-reversible values (e.g. trailing newlines)
                # stay display-only.
                if text.strip() and yamlged.body_lines_to_value(
                        yamlged.value_to_body_lines(text)) == text:
                    blocks.append(
                        [f"<!-- copy src={pref(x)} -->"]
                        + yamlged.value_to_body_lines(text)
                        + [f"<!-- /copy src={pref(x)} -->"])
                elif text.strip():
                    blocks.append([ln for l in text.strip().split("\n")
                                   for ln in wrap_disp(l)])
        else:
            blocks.append([ln for l in v.strip().split("\n")
                           for ln in wrap_disp(l)])
    return blocks


def text_blocks(rec, bodymap):
    """Colon-fenced blocks for TEXT nodes, in document order."""
    blocks = []

    def walk(nodes):
        for nd in nodes:
            if nd[0] == "TEXT" and nd[1]:
                if isinstance(nd[1], yamlged.BodyRef):
                    blocks.append(
                        [f'::: {{.source-text id="{nd[1].id}"}}']
                        + yamlged.value_to_body_lines(bodymap[nd[1].id])
                        + [":::"])
                else:
                    blocks.append(["::: {.source-text}"]
                                  + nd[1].rstrip("\n").split("\n")
                                  + [":::"])
            walk(nd[2])

    walk(rec[2])
    return blocks


def merknadar(out, blocks):
    """Append the Merknadar section for rendered note blocks."""
    if not blocks:
        return
    out.append("## Merknadar")
    out.append("")
    for b in blocks:
        out += b
        out.append("")


def provenance_blocks(rec):
    """Callout box lines for the NOTE nodes inside CHAN subtrees.

    The webtrees provenance notes (CHAN > NOTE "webtrees: <user>")
    are record data, not page prose: they render in a callout at
    the bottom of the page.  A "webtrees: " prefix on every note
    is folded into the box title; anything else keeps its full
    text under a neutral title.  Returns None when there is
    nothing to show.
    """
    values = []

    def walk(nodes, in_chan=False):
        for nd in nodes:
            if in_chan and nd[0] == "NOTE" and nd[1]:
                values.append(nd[1])
            walk(nd[2], in_chan or nd[0] == "CHAN")

    walk(rec[2])
    if not values:
        return None
    stripped = [v.strip() for v in values]
    if all(v.startswith("webtrees: ") for v in stripped):
        title = "Endra i webtrees"
        lines = []
        for v in stripped:
            lines += v[len("webtrees: "):].strip().split("\n")
    elif all(re.match(r"^opencode/\S+$", v) for v in stripped):
        title = "Endra med opencode"
        lines = []
        for v in stripped:
            lines += v.split("/", 1)[1].split("\n")
    else:
        title = "Proveniens"
        lines = []
        for v in stripped:
            lines += v.split("\n")
    return [f'::: {{.callout-note .provenance title="{title}"}}'] \
        + lines + [":::"]


def provenance(out, rec):
    """Append the provenance callout when the record has one."""
    b = provenance_blocks(rec)
    if b:
        out += [""] + b


# ------------------------------------------------------------------ media

# The vault being rendered (set by render_vault); pages sit one
# level below it, so staged files always link as ../media-files/.
STATE = {"vault": None}


def staged_path(rel):
    """Path of a staged file in the vault being rendered, or None
    when rendering without a vault (direct page-render calls)."""
    v = STATE["vault"]
    return os.path.join(v, "media-files", rel) if v else None


def media_href(rel):
    """Markdown link target of a staged file (percent-encoded; the
    GEDCOM paths contain spaces and non-ASCII)."""
    return "../media-files/" + quote(rel)


def obje_use(o):
    """The embed switch of an OBJE link: _USE on the link wins, then
    _USE on the media record, else photos are used and the rest not
    (webtrees' semantics, cf. gedcom/media.py)."""
    rec = getattr(o, "_record", None)
    for node in (o, rec):
        u = node.children_single_tag("_USE") if node is not None else None
        if u is not None:
            return u.value().strip() == "Y"
    return (o.get_type() or "").strip().lower() == "photo"


def obje_media_xref(o):
    """The xref of the media record an OBJE link points to, or None
    for inline OBJE structures."""
    v = o.value().strip()
    return v if v.startswith("@") else None


def media_note(o):
    """The descriptive NOTE text of a media record, or None.

    CHAN provenance notes are nested deeper and never surface
    here; xref-linked notes (none in the master) are skipped.
    """
    rec = getattr(o, "_record", None)
    n = rec.children_single_tag("NOTE") if rec is not None else None
    if n is None or (n.value() or "").strip().startswith("@"):
        return None
    text = " ".join(n.value_cont().split())
    return text or None


def media_note_tree(rec):
    """The descriptive NOTE text of a media record tree, or None."""
    for tag, val, kids in rec[2]:
        if tag == "NOTE" and val and not val.strip().startswith("@"):
            text = val
            for t, v, _ in kids:
                if t == "CONT":
                    text += "\n" + (v or "")
                elif t == "CONC":
                    text += (v or "")
            text = " ".join(text.split())
            return text or None
    return None


def figure_lines(xref, href, title, note, alt):
    """Markdown lines for an image as a captioned figure (issue 31).

    The caption pairs the image with its title and its descriptive
    NOTE; the fig- id makes it a crossreferenceable Quarto figure
    («Figur N»).  Without anything to caption, the image stays a
    plain (implicit) figure.
    """
    if title and note:
        cap = f"**{title.rstrip('.')}.** {note}"
    elif title:
        cap = f"**{title}**"
    elif note:
        cap = note
    else:
        return [f"![{alt}]({href})"]
    # empty alt: with a caption paragraph, a non-empty alt makes
    # pandoc nest an implicit figure inside the Quarto float
    lines = [f"![]({href})", ""]
    lines += wrap_disp(cap)
    if xref:
        return [f"::: {{#fig-{pref(xref)}}}"] + lines + [":::"]
    return lines


def obje_link_lines(o):
    """Markdown lines for an OBJE link on a person or family page:
    an image embed when the file is staged and the record is marked
    for use, a link to the media page otherwise.  None when there is
    nothing to show."""
    f = o.get_file()
    if not f:
        return None
    title = (o.get_title() or "").strip()
    kind = mediastore.classify(f, o.get_form())
    if kind == "url":
        return wrap_disp(f"- [{title or f}]({f})")
    rel = mediastore.media_rel(f)
    dst = staged_path(rel)
    if dst is None or not os.path.exists(dst):
        return wrap_disp(f"- {title or rel} "
                         f"({rel} - fila er ikkje stasjona)")
    x = obje_media_xref(o)
    if kind == "image" and obje_use(o):
        return figure_lines(x, media_href(rel), title,
                            media_note(o), title or rel)
    label = title or rel
    if x is not None:
        return wrap_disp(f"- [{label}](../media/{pref(x)}.md)")
    return wrap_disp(f"- [{label}](<{media_href(rel)}>)")


def media_section(out, rec):
    """Append the Media section for a record's level-1 OBJE links."""
    meds = [m for m in (obje_link_lines(o)
                        for o in rec.children_tags("OBJE")) if m]
    if not meds:
        return
    out.append("## Media")
    out.append("")
    for m in meds:
        out += m
        out.append("")


def artifact_lines(o):
    """Markdown lines for an OBJE link on a source page: images
    embed, Word documents render their text inline with a link to
    the full document page, everything else is a download link.
    Returns None for URLs and unshowable objects."""
    f = o.get_file()
    if not f:
        return None
    kind = mediastore.classify(f, o.get_form())
    if kind == "url":
        return None
    title = (o.get_title() or "").strip()
    rel = mediastore.media_rel(f)
    dst = staged_path(rel)
    if dst is None or not os.path.exists(dst):
        return wrap_disp(f"- {title or rel} "
                         f"({rel} - fila er ikkje stasjona)")
    href = media_href(rel)
    head = [f"**{title}**", ""] if title else []
    x = obje_media_xref(o)
    pagelink = (f"[heile dokumentet](../media/{pref(x)}.md)"
                if x is not None else None)
    if kind == "image":
        return figure_lines(x, href, title, media_note(o),
                            title or rel)
    if kind == "docx":
        paras = [p for p in mediastore.docx_paragraphs(dst) if p]
        lines = head + ["::: {.source-text}"]
        for i, p in enumerate(paras):
            if i:
                lines.append("")
            lines.append(p)
        lines += [":::", ""]
        links = [pagelink, f"[last ned]({href})"] if pagelink \
            else [f"[last ned]({href})"]
        lines.append(" ".join(links))
        return lines
    if pagelink:
        return head + wrap_disp(
            f"- [{title or rel}]({href}) ({pagelink})")
    return head + wrap_disp(f"- [{title or rel}]({href})")



# ------------------------------------------------------------- wrapping

def wrap_disp(text, width=78, cont="  "):
    """Wrap display-only prose at width; HTML comments stay atomic.

    Continuation lines are indented with cont (two spaces keep
    them inside the list item).  Unbreakable tokens (long URLs)
    may exceed the width.
    """
    if len(text) <= width:
        return [text]
    words = []
    for p in re.split(r"(<!--.*?-->)", text):
        if p.startswith("<!--"):
            words.append(p)
        else:
            words.extend(w for w in p.split(" ") if w)
    lines = []
    cur = None
    for w in words:
        cand = w if cur is None else cur + " " + w
        limit = width if not lines else width - len(cont)
        if cur is not None and len(cand) > limit:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    if cur is not None:
        lines.append(cur)
    return [lines[0]] + [cont + l for l in lines[1:]]


# ------------------------------------------------------------------ pages

EVENT_LABELS = {
    "BIRT": "Fødd", "CHR": "Døypt", "BAPM": "Døypt", "ADOP": "Adoptert",
    "DEAT": "Døydde", "BURI": "Gravlagd", "CREM": "Kremert",
    "OCCU": "Yrke", "RESI": "Bustad", "EVEN": "Hending",
    "IMMI": "Innvandra", "EMIG": "Utvandra", "NATU": "Statsborgar",
}


def event_text(label, ev, xref, tag, extra=None):
    """One fact line; extra extends the anchor (owning family xref
    for family events rendered on a person page)."""
    date = norw_date(ev.children_single_val("DATE"))
    place = clean_place(ev.children_single_val("PLAC"))
    bits = [label + ":"] if label else []
    if date:
        bits.append(date)
    if place:
        bits.append("i " + place if date else place)
    txt = " ".join(bits) if bits else label
    anchor = f"{pref(xref)}:{tag}" + (f":{extra}" if extra else "")
    return f"{txt} <!-- {anchor} -->{line_citations(ev)}"


def child_born(c):
    """Derived birth text for a child line (display only; the data
    lives in the child's own record)."""
    for ev in c.children_tags("BIRT"):
        d = norw_date(ev.children_single_val("DATE"))
        p = clean_place(ev.children_single_val("PLAC"))
        if d and p:
            return f"fødd {d} i {p}"
        if d:
            return f"fødd {d}"
        if p:
            return f"fødd i {p}"
    return None


def person_page(g, ind, yrec, bodymap):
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
        out += wrap_disp(f"*{person_name(ind)}* vart fødd i {b} "
                         f"og døydde i {d}.")
    elif b:
        out += wrap_disp(f"*{person_name(ind)}* vart fødd i {b}.")
    elif d:
        out += wrap_disp(f"*{person_name(ind)}* døydde i {d}.")
    if out[-1]:
        out.append("")

    # Facts
    facts = []
    for tag in ("BIRT", "CHR", "BAPM", "ADOP"):
        for ev in ind.children_tags(tag):
            facts += wrap_disp("- " + event_text(
                EVENT_LABELS[tag], ev, x, tag))
    # Family events are derived display: the data lives in the
    # family records, edits happen on the family pages.  The
    # anchor carries the owning family.
    spfams = [f for f in ind.families()]
    for fam in spfams:
        for tag in ("MARR", "ENGA", "DIV", "DIVF", "ANUL"):
            for ev in fam.children_tags(tag):
                facts += wrap_disp("- " + event_text(
                    FAM_EVENT_LABELS[tag], ev, x, tag,
                    extra=pref(fam.xref())))
    for tag in ("DEAT", "BURI", "CREM"):
        for ev in ind.children_tags(tag):
            facts += wrap_disp("- " + event_text(
                EVENT_LABELS[tag], ev, x, tag))
    for ev in ind.children_tags("OCCU"):
        val = ev.value().strip()
        agnc = (ev.children_single_val("AGNC") or "").strip()
        head = f"Yrke: {val}" if val else "Yrke"
        if agnc:
            head += f" ved {agnc}"
        facts += wrap_disp("- " + event_text(head, ev, x, "OCCU"))
    for ev in ind.children_tags("RESI"):
        facts += wrap_disp("- " + event_text("Bustad", ev, x, "RESI"))
    for ev in ind.children_tags("EVEN"):
        typ = ev.children_single_val("TYPE")
        facts += wrap_disp("- " + event_text(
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
            assos += wrap_disp(f"- {rel or 'samanheng'}: {plink(rec)}")
        elif rel:
            assos += wrap_disp(f"- {rel}: {v}")
    if assos:
        out.append("## Samanhengar")
        out.append("")
        out.extend(assos)
        out.append("")

    # Families
    pfams = ind.parent_families()
    if pfams or spfams:
        out.append("## Familier")
        out.append("")
        for fam in pfams:
            dad, mum = fam.husband(), fam.wife()
            out += wrap_disp(f"- Foreldre: {plink(dad)} og {plink(mum)} "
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
            out += wrap_disp(f"- {lead}{plink(spouse)} "
                             f"({flink(fam)})"
                             f" <!-- {pref(x)}:FAMS:{pref(fam.xref())} -->")
            for c in fam.children():
                cy = c.birth_year()
                out += wrap_disp(f"  - {plink(c)}"
                                 f" ({child_born(c) or (cy if cy else '?')})"
                                 f" <!-- {pref(c.xref())}:FAMC:"
                                 f"{pref(fam.xref())} -->", cont="    ")
        out.append("")

    # Media
    media_section(out, ind)

    # Sources
    srcs = []
    for s in ind.children_tags("SOUR"):
        v = s.value()
        page = s.children_single_val("PAGE")
        if v.startswith("@"):
            rec = s._dict.get(v) if hasattr(s, "_dict") else None
            if rec is not None:
                srcs.append(kilde_ref(rec, page))
        elif v.strip():
            srcs.append([f"- {v.strip()}"])
    if srcs:
        out.append("## Kjelder")
        out.append("")
        for s in srcs:
            out += s
        out.append("")

    # Notes
    merknadar(out, notes_blocks(g, yrec, bodymap, seen_notes))
    provenance(out, yrec)

    return "\n".join(out).rstrip("\n") + "\n"


FAM_EVENT_LABELS = {"MARR": "Gift", "ENGA": "Forlova", "DIV": "Skilt",
                    "DIVF": "Søksmål om skilsmisse", "ANUL": "Annullert"}


def family_page(g, fam, yrec, bodymap):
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
    out += wrap_disp(f"{plink(dad)} × {plink(mum)}", cont="")
    out.append("")

    for tag in ("MARR", "ENGA", "DIV", "DIVF", "ANUL"):
        for ev in fam.children_tags(tag):
            out += wrap_disp("- " + event_text(
                FAM_EVENT_LABELS[tag], ev, x, tag))
    out.append("")

    kids = fam.children()
    if kids:
        out.append("## Born")
        out.append("")
        for c in kids:
            cy = c.birth_year()
            out += wrap_disp(f"- {plink(c)} "
                             f"({child_born(c) or (cy if cy else '?')})"
                             f" <!-- {pref(c.xref())}:CHIL -->")
        out.append("")

    # Media
    media_section(out, fam)

    srcs = []
    for s in fam.children_tags("SOUR"):
        v = s.value()
        page = s.children_single_val("PAGE")
        if v.startswith("@"):
            rec = s._dict.get(v) if hasattr(s, "_dict") else None
            if rec is not None:
                srcs.append(kilde_ref(rec, page))
    if srcs:
        out.append("## Kjelder")
        out.append("")
        for s in srcs:
            out += s
        out.append("")

    merknadar(out, notes_blocks(g, yrec, bodymap, seen_notes))
    provenance(out, yrec)

    return "\n".join(out).rstrip("\n") + "\n"


def source_page(g, src, src_rec, bodymap, citing=None):
    """Render one source page; return markdown text.

    citing is an optional list of (media xref, title) pairs: media
    records citing this source, listed as related links.
    """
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
        out += wrap_disp(f"**Utgjeving:** {p.value_cont().strip()}")
        out.append("")
    for r in src.children_tags("REPO"):
        v = r.value()
        if v.startswith("@"):
            rec = r._dict.get(v) if hasattr(r, "_dict") else None
            if rec is not None:
                out += wrap_disp(f"**Arkiv:** {rec.value_cont().strip()}")
                out.append("")

    for b in text_blocks(src_rec, bodymap):
        out += b
        out.append("")

    # Artifacts and links (OBJE children of the source)
    urls, vedlegg = [], []
    for o in src.children_tags("OBJE"):
        f = o.get_file()
        if f and mediastore.classify(f, o.get_form()) == "url":
            urls.append(f)
        else:
            lines = artifact_lines(o)
            if lines:
                vedlegg.append(lines)
    if vedlegg:
        out.append("## Vedlegg")
        out.append("")
        for b in vedlegg:
            out += b
            out.append("")
    if urls:
        out.append("## Lenker")
        out.append("")
        for u in urls:
            out += wrap_disp(f"- [{u}]({u})")
        out.append("")
    if citing:
        out.append("## Tilknytta media")
        out.append("")
        for mx, mtitle in citing:
            out += wrap_disp(f"- [{mtitle or pref(mx)}]"
                             f"(../media/{pref(mx)}.md)")
        out.append("")

    merknadar(out, notes_blocks(g, src_rec, bodymap, seen_notes))
    provenance(out, src_rec)
    return "\n".join(out).rstrip("\n") + "\n"


# ------------------------------------------------------------------ index

NORM = {"å": "å", "æ": "æ", "ø": "ø"}  # keep; sort key below


def sortkey_name(ind):
    """Person list sort key: surname, given name, xref."""
    first, last = ind.name()
    return (last.lower(), first.lower(), pref(ind.xref()))


def write_lists(g, outdir, inds):
    """Write the list pages (Personar, Kjelder)."""
    os.makedirs(os.path.join(outdir, "list"), exist_ok=True)
    path = os.path.join(outdir, "list", "personer.md")
    text = '---\ntitle: "Personar"\n---\n\n# Personar\n\n'
    for ind in sorted(inds, key=sortkey_name):
        first, last = ind.name()
        disp = (last + ", " + first) if last else person_name(ind)
        text += (f"- [{disp}]({'../person/' + pref(ind.xref()) + '.md'})"
                 f"{life_years(ind)}\n")
    write_text(path, text)
    path = os.path.join(outdir, "list", "kjelder.md")
    srcs = unique_records(g, Source)
    text = '---\ntitle: "Kjelder"\n---\n\n# Kjelder\n\n'
    for s in sorted(srcs, key=lambda s: pref(s.xref())):
        title = None
        for t in s.children_tags("TITL"):
            title = t.value_cont().strip()
        text += (f"- [{title or pref(s.xref())}]"
                 f"({'../source/' + pref(s.xref()) + '.md'})\n")
    write_text(path, text)


def write_head(outdir, yhead):
    """Write meta/head.md (generated; holds the HEAD record)."""
    d = os.path.join(outdir, "meta")
    os.makedirs(d, exist_ok=True)
    fm = ["---", "xref: HEAD", "type: HEAD", "gedcom-head:"]
    yamlged.dump_seq(yhead[2], 2, fm)
    fm.append("---")
    body = ["", "# GEDCOM-hovud", ""]
    write_text(os.path.join(d, "head.md"), "\n".join(fm + body))


def write_gitignore(outdir):
    """Keep staged media out of git: append media-files/ to the
    vault's .gitignore unless it is already excluded."""
    p = os.path.join(outdir, ".gitignore")
    old = ""
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            old = f.read()
    if "media-files" in old:
        return
    with open(p, "a", encoding="utf-8") as f:
        if old and not old.endswith("\n"):
            f.write("\n")
        f.write("media-files/\n")
    print("media-files/ lagt til i .gitignore")


def write_quarto(outdir):
    """Write _quarto.yml and quarto.css if they are missing.

    Ownership = existence: once written (and committed), these files
    are the user's; mkmarkdown never overwrites them.
    """
    p = os.path.join(outdir, "_quarto.yml")
    if not os.path.exists(p):
        with open(p, "w", encoding="utf-8") as f:
            f.write(QUARTO_YML)
        print("_quarto.yml skrive (endre fritt; blir ikkje overskriven)")
    else:
        with open(p, encoding="utf-8") as f:
            old = f.read()
        if "media-files" not in old:
            print('Note: legg til "resources: media-files" under '
                  '"project:" i _quarto.yml, så kopierer Quarto '
                  "dei stasjonerte mediafilene til nettstaden.",
                  file=sys.stderr)
        if "\nlang:" not in old:
            print('Note: legg til "lang: nn" i _quarto.yml, så blir '
                  "Quarto sine eige ord (t.d. «Referansar»-"
                  "overskrifta) nynorske på heile nettstaden.",
                  file=sys.stderr)
        if "bibliography:" not in old:
            print('Note: legg til "bibliography: bibliography.bib" i '
                  "_quarto.yml, elles renderer sitata bokstavleg "
                  "([@S16]) i Kjelder-listene.", file=sys.stderr)
        if re.search(r"(?m)^preview:", old):
            print('Note: flytt "preview:" inn under "project:" i '
                  "_quarto.yml - på toppnivå ignorerer Quarto han "
                  "og vel ein tilfeldig port (3000-8000).",
                  file=sys.stderr)
    p = os.path.join(outdir, "quarto.css")
    if not os.path.exists(p):
        with open(p, "w", encoding="utf-8") as f:
            f.write(QUARTO_CSS)
        print("quarto.css skrive (endre fritt; blir ikkje overskriven)")


QUARTO_YML = """\
# Generert av pyged mkmarkdown; berre skrive når fila manglar.
# Slett fila og kør mkmarkdown på nytt for å regenerere
# standardoppsettet.  Endringar her blir aldri overskrivne.
# Nynorsk språk: lokaliserer Quarto sine eigne ord (t.d. søk,
# «Referansar»-overskrifta) på alle sider.  bibliography er
# sitatmotoren sine data (mkmarkdown skriv bibliography.bib ved
# sida av sidene).  Begge er forslag - endre fritt.
lang: nn
bibliography: bibliography.bib
project:
  type: website
  # kopier dei stasjonerte mediafilene (mkmarkdown --media-dir) til
  # nettstaden; sjølvbygde sider finn dei i media-files/
  resources: media-files
  # preview MÅ ligge under project: - på toppnivå ignorerer Quarto
  # han og vel ein tilfeldig port (3000-8000)
  preview:
    port: 4242
    host: 127.0.0.1
  render:
    - "*.md"
    - "!meta"
website:
  title: "Slektsarkivet"
  navbar:
    left:
      - text: Forside
        href: index.html
      - text: Personar
        href: list/personer.html
      - text: Kjelder
        href: list/kjelder.html
    search: true
  # Ikkje set site-url: nettstaden kan då flyttast til ei vilkårlig
  # URL utan endringar.  Set han berre når adressa er fast.
format:
  html:
    css: quarto.css
"""

QUARTO_CSS = """\
/* Generert av pyged mkmarkdown; berre skrive når fila manglar. */

/* ::: {.source-text} - transkribert kjeldetekst */
.source-text {
  background: #f7f7f4;
  border-left: 3px solid #9db4d0;
  padding: 0.4em 1em;
}

/* Vault-fences (::: {.todo}, {.story}, {.question}, ...) */
.todo {
  background: #fff8e1;
  border-left: 3px solid #c77700;
  padding: 0.4em 1em;
}
.story {
  background: #f2f7ef;
  border-left: 3px solid #7aa35c;
  padding: 0.4em 1em;
}
.question {
  background: #fdf0f0;
  border-left: 3px solid #b04a4a;
  padding: 0.4em 1em;
}
"""


def write_bib(g, outdir):
    """Write bibliography.bib: one citation entry per source record.

    Always regenerated in full, also on cluster renders - any
    page may cite any source, so a partial render must never
    shrink the bibliography.
    """
    srcs = unique_records(g, Source)
    text = "".join(bibdata.bib_entry(s) + "\n" for s in srcs)
    write_text(os.path.join(outdir, "bibliography.bib"), text)


def write_index(g, outdir, inds, fams, srcs):
    """Write index.md, but only if the user does not own it yet."""
    path = os.path.join(outdir, "index.md")
    if os.path.exists(path):
        # never rewritten (ownership = existence), but still a page
        # on disk - count it so the report totals match the vault
        STATS["unchanged"] += 1
        return
    fm = ['---', 'title: "Slektsarkivet"']
    fm.append('---')
    body = ["", "# Slektsarkivet", ""]
    body.append(f"Generert frå GEDCOM-arkivet. "
                f"{len(inds)} personar, {len(fams)} familier, "
                f"{len(srcs)} kjelder.\n\n")
    body.append("- [Personar](list/personer.md)\n")
    body.append("- [Kjelder](list/kjelder.md)\n")
    write_text(path, "\n".join(fm + body))


# ------------------------------------------------------ vault fences

FENCE_OPEN_RE = re.compile(r"^(:::+)(.*)$")
FENCE_CLOSE_RE = re.compile(r"^(::+)\s*$")
COMMENT_RE = re.compile(r"<!--.*?-->")
OUR_TEXT_RE = re.compile(r'^::: \{\.source-text( id="t\d+")?\}$')


def extract_fences(body_lines, label=None):
    """Pull vault-owned fences out of an existing page body.

    Returns (preserved, remaining) where preserved is a list of
    (anchor, fence_lines) - the anchor being the last HTML comment
    seen before the fence - and remaining the lines that are not
    part of a preserved fence.  Fences written by the renderer
    (.source-text, provenance) are not preserved: they are
    regenerated - and their closing lines are swallowed too, so a
    bare `:::` is never mistaken for the opening line of a user
    fence (which produced spurious "unterminated fence" warnings
    and could mispair the closers of two renderer fences).
    """
    preserved = []
    remaining = []
    anchor = None
    pending = None     # colons of an open renderer-owned fence
    i = 0
    n = len(body_lines)
    while i < n:
        l = body_lines[i]
        if l.strip() == "## Utvidelsar":
            # fences parked in the orphan section stay orphans
            anchor = None
        if pending is not None:
            c = FENCE_CLOSE_RE.match(l)
            if c and len(c.group(1)) >= pending:
                # the closing line of a renderer-owned fence
                remaining.append(l)
                pending = None
                i += 1
                continue
        m = FENCE_OPEN_RE.match(l)
        if m and (OUR_TEXT_RE.match(l) or PROV_OPEN_RE.match(l)):
            # renderer-owned: regenerated, not preserved - but its
            # closing line still needs swallowing (pending above)
            pending = len(m.group(1))
        elif m:
            rest = m.group(2).strip()
            cols = len(m.group(1))
            if rest == "" or rest.startswith("{"):
                j = i + 1
                while j < n:
                    c = FENCE_CLOSE_RE.match(body_lines[j])
                    if c and len(c.group(1)) >= cols:
                        break
                    j += 1
                if j < n:
                    preserved.append((anchor, body_lines[i:j + 1]))
                    i = j + 1
                    continue
                print(f"Warning: {label or 'page'}: unterminated fence "
                      f"dropped:\n  " + l, file=sys.stderr)
        for c in COMMENT_RE.finditer(l):
            anchor = c.group(0)
        remaining.append(l)
        i += 1
    return preserved, remaining


def _insert_anchor(anchor):
    """The line a preserved fence is re-inserted after."""
    m = re.match(r"^<!-- note (n\d+) -->$", anchor)
    if m:
        # never insert between note markers: use the closing marker
        return f"<!-- /note {m.group(1)} -->"
    return anchor


def insert_fences(body_lines, preserved, label):
    """Re-insert preserved fences into a freshly rendered body."""
    orphans = []
    for anchor, flines in preserved:
        target = _insert_anchor(anchor) if anchor else None
        idx = -1
        if target:
            for k, l in enumerate(body_lines):
                if target in l:
                    idx = k
                    break
        if idx >= 0:
            body_lines[idx + 1:idx + 1] = [""] + flines + [""]
        else:
            orphans.append(flines)
    if orphans:
        body_lines += ["", "## Utvidelsar", ""]
        for flines in orphans:
            body_lines += flines + [""]
        print(f"Warning: {label}: {len(orphans)} fence(s) without "
              f"anchor moved to Utvidelsar", file=sys.stderr)


STATS = {"written": 0, "unchanged": 0}


def write_text(path, text):
    """Write text to path only when the bytes differ (mtime-stable)."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                STATS["unchanged"] += 1
                return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    STATS["written"] += 1
    return True


def write_page(path, text):
    """Write a generated page, preserving vault-owned fences.

    Writes only when the final bytes differ from the file on disk,
    so unchanged pages keep their mtime - incremental builders
    (Quarto) and git see only real changes.
    """
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = f.read()
        if old != text:
            try:
                _, old_body = yamlged.page_split(old)
            except ValueError:
                old_body = None
            if old_body is not None:
                preserved, _ = extract_fences(old_body, label=path)
                if preserved:
                    fm, body = yamlged.page_split(text)
                    insert_fences(body, preserved, path)
                    text = yamlged.page_join(fm, body)
        return write_text(path, text)
    return write_text(path, text)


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
        """Add the sources cited by rec to the cluster."""
        for s in rec.children_tags("SOUR"):
            v = s.value()
            if v.startswith("@"):
                r = rec._dict.get(v) if hasattr(rec, "_dict") else None
                if r is not None:
                    sources.add(r.xref())

    def family_sources(fam):
        """Add the family's own and event-cited sources."""
        for tag in ("MARR", "ENGA", "DIV", "DIVF"):
            for ev in fam.children_tags(tag):
                person_sources(ev)
        person_sources(fam)

    def add_family(fam):
        """Add a family and its members to the cluster."""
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
        """Add a person to the cluster, then their parent and
        spouse families."""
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

def render_vault(g, yhead, yrecs, outdir, only=None):
    """Render the whole vault (or a cluster) from record trees.

    Shared by mkmarkdown (rendering a GEDCOM file) and refresh
    (rendering the vault's own records).  Returns counts via
    STATS (pages written vs unchanged).
    """
    STATS["written"] = STATS["unchanged"] = 0
    STATE["vault"] = outdir
    inds = unique_records(g, Individual)
    fams = unique_records(g, Family)
    srcs = unique_records(g, Source)

    if only:
        px, fx, sx = cluster(g, only)
        inds = [i for i in inds if i.xref() in px]
        fams = [f for f in fams if f.xref() in fx]
        srcs = [s for s in srcs if s.xref() in sx]

    # Media records citing a source become that source page's
    # related list (the front scans, typically).
    citing = {}
    for xref, rec in yrecs.items():
        if rec[0] != "OBJE":
            continue
        for tag, val, _ in rec[2]:
            if tag == "SOUR" and val and val.startswith("@"):
                title = media_meta(rec)[3]
                citing.setdefault(val, []).append((xref, title))

    for sub in ("person", "family", "source", "note", "media",
                "repo", "submitter", "list", "meta"):
        os.makedirs(os.path.join(outdir, sub), exist_ok=True)

    for ind in inds:
        yrec = yrecs[ind.xref()]
        bodymap = collect_body_refs(yrec, ("NOTE",))
        p = os.path.join(outdir, "person", pref(ind.xref()) + ".md")
        write_page(p, person_page(g, ind, yrec, bodymap))
    for fam in fams:
        yrec = yrecs[fam.xref()]
        bodymap = collect_body_refs(yrec, ("NOTE",))
        p = os.path.join(outdir, "family", pref(fam.xref()) + ".md")
        write_page(p, family_page(g, fam, yrec, bodymap))
    for s in srcs:
        yrec = yrecs[s.xref()]
        bodymap = collect_body_refs(yrec, ("TEXT", "NOTE"))
        p = os.path.join(outdir, "source", pref(s.xref()) + ".md")
        write_page(p, source_page(g, s, yrec, bodymap,
                                  citing=citing.get(s.xref())))
    write_bib(g, outdir)

    if not only:
        for sub, rtype, label in (("note", "NOTE", "Notat"),
                                  ("media", "OBJE", "Media"),
                                  ("repo", "REPO", "Arkiv"),
                                  ("submitter", "SUBM", "Innsendar")):
            for xref, rec in yrecs.items():
                if rec[0] != rtype:
                    continue
                p = os.path.join(outdir, sub, pref(xref) + ".md")
                if rtype == "NOTE":
                    write_page(p, note_page(xref, rec, label))
                elif rtype == "OBJE":
                    write_page(p, media_page(xref, rec, label))
                else:
                    write_page(p, record_page(xref, rec, label))
        write_lists(g, outdir, inds)
        write_head(outdir, yhead)
        write_index(g, outdir, inds, fams, srcs)
        write_quarto(outdir)
        write_gitignore(outdir)

    return len(inds), len(fams), len(srcs)


def warn_drift(gedcom_path, yrecs, outdir):
    """Warn when the target vault has drifted from the GEDCOM file.

    Rendering from the GEDCOM would silently overwrite hand edits
    in the vault; this makes the situation visible.  Cheap check:
    load the vault records and compare trees with the master's.
    """
    if not os.path.isdir(os.path.join(outdir, "person")):
        return
    try:
        from . import reconstruct
        _, vrecs = reconstruct.load_vault(outdir)
    except Exception as e:
        print(f"Warning: could not check vault drift ({e})",
              file=sys.stderr)
        return
    diffs = []
    for xref in sorted(set(yrecs) | set(vrecs)):
        a = yrecs.get(xref)
        b = vrecs.get(xref)
        if (a is None or b is None
                or not yamlged.record_tree_equal(a, b)):
            diffs.append(xref)
    if diffs:
        shown = ", ".join(diffs[:10]) + (" ..." if len(diffs) > 10 else "")
        print(f"Warning: vault has {len(diffs)} record(s) that differ "
              f"from {gedcom_path} (e.g. {shown}).", file=sys.stderr)
        print("Rendering from the GEDCOM would overwrite these "
              "edits; consider 'python3 -m pyged.refresh' instead.",
              file=sys.stderr)


def stage_media(g, media_dir, outdir, only=None):
    """Stage the media files the upcoming render will reference from
    media_dir into <outdir>/media-files/ (mirroring the GEDCOM
    paths, write-if-changed) and extract docx images.

    Full renders stage every media record (each gets a page);
    cluster renders stage only what the rendered pages reference.
    Returns (n_staged, n_missing).
    """
    if not os.path.isdir(media_dir):
        print(f"Warning: media directory {media_dir} not found - "
              "media render without staged files", file=sys.stderr)
        return 0, 0
    recs = g.record_dict()
    if only:
        px, fx, sx = cluster(g, only)
        wanted = set()
        for x in px | fx | sx:
            rec = recs.get(x)
            if rec is None:
                continue
            for o in rec.children_tags("OBJE"):
                v = o.value().strip()
                if v.startswith("@"):
                    wanted.add(v)
    else:
        wanted = set(x for x, r in recs.items() if r.tag() == "OBJE")

    n = nmiss = 0
    for x in sorted(wanted):
        rec = recs.get(x)
        if rec is None:
            continue
        ft = rec.children_single_tag("FILE")
        if ft is None:
            continue
        f = ft.value_cont().strip()
        form = None
        fl = ft.children_single_tag("FORM")
        if fl is not None:
            form = fl.value()
        kind = mediastore.classify(f, form)
        if kind == "url":
            continue
        rel = mediastore.media_rel(f)
        src = os.path.join(media_dir, rel)
        if not os.path.exists(src):
            nmiss += 1
            print(f"Warning: media file not found: {rel}",
                  file=sys.stderr)
            continue
        dst = os.path.join(outdir, "media-files", rel)
        if mediastore.stage_file(src, dst):
            n += 1
        if kind == "docx":
            mediastore.extract_docx_images(src, pref(x),
                                           os.path.dirname(dst))
    return n, nmiss


def main(argv=None):
    """CLI: render a GEDCOM file as a markdown vault."""
    ap = argparse.ArgumentParser(
        description="Render a GEDCOM file as a markdown vault.")
    ap.add_argument("gedcom", help="GEDCOM file")
    ap.add_argument("-o", "--output", default="markdown",
                    help="output directory (default: markdown)")
    ap.add_argument("--only", default=None,
                    help="comma-separated xrefs; render only their cluster")
    ap.add_argument("--media-dir", metavar="DIR", default=None,
                    help="directory the FILE paths resolve against; "
                         "its files are staged into <output>/"
                         "media-files/ (default: 'media' next to the "
                         "GEDCOM file; 'none' disables staging)")
    args = ap.parse_args(argv)

    with open(args.gedcom, encoding="utf-8", newline="") as f:
        text = f.read()
    yhead, yrecs = yamlged.parse_gedcom(text)
    warn_drift(args.gedcom, yrecs, args.output)
    g = Gedcom(args.gedcom)
    only = [x.strip() for x in args.only.split(",")] if args.only else None

    media_dir = args.media_dir
    if media_dir is None:
        media_dir = os.path.join(
            os.path.dirname(os.path.abspath(args.gedcom)), "media")
    if media_dir != "none":
        n, nmiss = stage_media(g, media_dir, args.output, only=only)
        if n or nmiss:
            print(f"media: {n} file(s) staged, {nmiss} missing "
                  f"-> {os.path.join(args.output, 'media-files')}")

    render_vault(g, yhead, yrecs, args.output, only=only)

    print(f"{STATS['written']} pages written, "
          f"{STATS['unchanged']} unchanged "
          f"({len(yrecs)} records in {args.output}/)")


if __name__ == "__main__":
    main()
