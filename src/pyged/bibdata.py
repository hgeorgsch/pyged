# -*- coding: utf-8 -*-
"""Bibliography data for the vault's citation engine (issue 23).

Quarto renders citations with citeproc; pyged only generates the
data: `bibliography.bib`, one entry per source record - the curated
`_TEX` entry, or a clean `@misc` fallback built from the AUTH,
TITL and PUBL fields.  The citation formatting itself belongs to
the CSL engine, exactly as the TeX report pipeline (report.tex)
delegates to BibTeX.
"""

import re

# Canonical field order for re-emitted entries.
FIELD_ORDER = ("author", "editor", "title", "journal", "volume",
               "number", "publisher", "month", "year", "pages",
               "note")

_FIELD_RX = re.compile(r"(\w+)\s*=\s*")


def parse_bibtex(text):
    """Parse a `_TEX` BibTeX entry into (type, fields, quoted).

    fields maps field names to values with the outer braces or
    quotes stripped; quoted is the set of names whose value was
    double-quoted (corporate authors, which citation engines
    must not invert).  Returns (None, {}, set()) when text does
    not look like an entry at all.
    """
    if "{" not in text:
        return None, {}, set()
    etype, _, body = text.partition("{")
    etype = etype.strip().lstrip("@").strip()
    _, _, body = body.partition(",")
    fields, quoted = {}, set()
    pos = 0
    while True:
        m = _FIELD_RX.search(body, pos)
        if m is None:
            break
        name = m.group(1).lower()
        pos = m.end()
        rest = body[pos:]
        if rest.startswith("{"):
            value, pos = _read_braced(body, pos)
        elif rest.startswith('"'):
            value, pos = _read_quoted(body, pos)
            quoted.add(name)
        else:
            end = rest.find(",")
            end = len(rest) if end == -1 else end
            value = rest[:end].strip()
            pos += end
        fields[name] = value.strip()
    if not fields:
        return None, {}, set()
    return etype or None, fields, quoted


def _read_braced(body, pos):
    """Read a {...} value at body[pos]; return (value, next pos)."""
    depth = 0
    for i in range(pos, len(body)):
        if body[i] == "{":
            depth += 1
        elif body[i] == "}":
            depth -= 1
            if depth == 0:
                return body[pos + 1:i], i + 1
    return body[pos + 1:], len(body)


def _read_quoted(body, pos):
    """Read a "..." value at body[pos]; return (value, next pos)."""
    end = body.find('"', pos + 1)
    end = len(body) if end == -1 else end
    return body[pos + 1:end], min(end + 1, len(body))


def tex_text(s):
    """Normalise light TeX markup for a citation engine.

    En dashes and escaped spaces have no meaning outside TeX;
    `\\emph{...}` is kept - citeproc renders it as emphasis.
    """
    s = s.replace("--", "\u2013")
    s = s.replace("\\ ", " ")
    return s.strip()


def bib_entry(source):
    """BibTeX entry text for one source record.

    The `_TEX` entry is used when present and parseable; the title
    is wrapped in double braces so the CSL style's English
    headline-case rules cannot mangle Norwegian titles, and a
    year-like PUBL value fills in a missing year.  An
    unparseable `_TEX` value is passed through verbatim (the
    report pipeline's convention), and sources without one get an
    `@misc` fallback from AUTH/TITL/PUBL.  The key is the bare
    xref, matching the report pipeline's `\\cite` convention.
    """
    tex = source.children_single_tag("_TEX")
    if tex is not None and tex.value_cont().strip():
        text = tex.value_cont()
        etype, fields, quoted = parse_bibtex(text)
        if etype is not None:
            if "year" not in fields:
                y = _year_like(source)
                if y:
                    fields["year"] = y
            return _emit(etype, source, fields, quoted)
        return "@" + text.strip()
    return _fallback(source)


def _emit(etype, source, f, quoted):
    """Re-emit parsed `_TEX` fields as a normalised entry."""
    key = source.xref().strip("@")
    out = [f"@{etype}{{{key},"]
    names = [n for n in FIELD_ORDER if n in f]
    names += [n for n in f if n not in FIELD_ORDER]
    for n in names:
        v = tex_text(f[n])
        if n in quoted:
            out.append(f'  {n} = "{{{v}}}",')
        elif n == "title":
            out.append(f"  {n} = {{{{{v}}}}},")
        else:
            out.append(f"  {n} = {{{v}}},")
    out.append("}")
    return "\n".join(out)


def _fallback(source):
    """A clean `@misc` entry from the AUTH/TITL/PUBL fields."""
    key = source.xref().strip("@")
    out = [f"@misc{{{key},"]
    author = _val(source, "AUTH")
    if author:
        out.append(f"  author = {{{author}}},")
    title = _val(source, "TITL")
    if title:
        out.append(f"  title = {{{{{title}}}}},")
    publ = _val(source, "PUBL")
    if publ:
        out.append(f"  note = {{{publ.rstrip('.')}}},")
    url = _media_url(source)
    if url:
        out.append(f"  url = {{{url}}},")
    out.append("}")
    return "\n".join(out)


def _year_like(rec):
    """The PUBL value when it is a bare year (or range), else None."""
    v = _val(rec, "PUBL")
    return v if (v and re.fullmatch(r"\d{4}(-\d{4})?", v)) else None


def _media_url(source):
    """The first external (http) media URL on the source, or None."""
    for obje in source.children_tags("OBJE"):
        u = obje.get_url()
        if u and u.startswith("http"):
            return u
    return None


def _val(rec, tag):
    """A trimmed single child value, or None when absent/empty."""
    v = rec.children_single_val(tag)
    return v.strip() if (v is not None and v.strip()) else None
