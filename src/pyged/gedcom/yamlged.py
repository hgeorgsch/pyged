# -*- coding: utf-8 -*-
"""
yamlged - canonical GEDCOM <-> YAML front matter conversion.

This module converts GEDCOM records to and from a structured YAML
encoding.  CONT/CONC continuations are merged into the logical value
on read; on write the value is re-folded canonically (CONC splits at
spaces, never mid-word unless a word exceeds the line budget).

Record encoding
---------------

A record is a tree of nodes [tag, value, children].  In YAML, a list
of nodes is a block sequence where each item is a single-pair mapping
``TAG: spec``.  The spec of a node is

  - a scalar, if the node has no children (the node's value), or
  - a block mapping with the optional key ``v`` (the node's own
    value) and the key ``c`` (the sequence of child nodes).

The sequence form preserves the order of repeated, interleaved tags
exactly.  The root value of a record (e.g. the text of a NOTE) is
carried by the top-level front matter key ``value:``.

Scalar styles are: plain (safe values only), double-quoted (special
characters), folded blocks ``>-`` (long values, wrapped at single
spaces), and literal blocks ``|-`` (values folded style cannot
represent byte-exactly).  Only these styles are produced, and only
these are parsed back.

Body-resident values
--------------------

Long text (NOTE records, inline NOTE structures, source TEXT) can be
stored in the markdown body instead of front matter.  A node whose
value lives in the body carries ``body: <id>`` in front matter and a
BodyRef placeholder in the tree; the page body holds the text between
``<!-- note n1 -->`` markers (or inside ``::: {.source-text}``
fences), encoded as follows: each logical line of the value is a
paragraph line wrapped at 78 columns; a newline between two logical
lines is a CommonMark hard break (trailing backslash); a blank
logical line is a blank body line.  body_safe() values guarantee the
encoding is byte-exact and unambiguous; unsafe values stay in front
matter.

Canonical GEDCOM output
-----------------------

emit_gedcom() writes records in canonical order (by record type,
then xref prefix, then numeric id) and folds long values at WIDTH
total characters, breaking at spaces.  The space at a break goes to
the start of the continuation value, matching webtrees' convention.
"""

import re

# maximum total line length for emitted GEDCOM lines
WIDTH = 248

# maximum line width in front matter / body text
FM_WIDTH = 80

LINE_RE = re.compile(r"^(\d+) (@[^@]+@ )?(\S+)(?: (.*))?$")

# record type order for canonical output
TYPE_ORDER = ["INDI", "FAM", "NOTE", "OBJE", "REPO", "SOUR", "SUBM",
              "SUBN"]

XREF_RE = re.compile(r"^@([A-Z]+)(\d+)@$")

BOOL_NULL = {"true", "false", "null", "yes", "no", "on", "off", "~", ""}
NUM_RE = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")
SEXAGESIMAL_RE = re.compile(r"^[-+]?\d+(:\d+)+(\.\d+)?$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{1,2}(-\d{1,2}|([Tt ].*)?)$")


# ----------------------------------------------------------------- parse

def parse_gedcom(text):
    """Parse GEDCOM text.

    Returns (head, records) where head is a node [tag, value,
    children] for the HEAD record (or None) and records is a dict
    xref -> [type, root_value, children].
    """
    text = text.replace("\r\n", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()

    head = None
    records = {}
    stack = []
    cur = None          # current root node
    cur_xref = None

    for l in lines:
        m = LINE_RE.match(l)
        if m is None:
            raise ValueError("malformed GEDCOM line: %r" % l)
        lev = int(m.group(1))
        xref = (m.group(2) or "").strip()
        tag = m.group(3)
        val = m.group(4) or ""

        if lev == 0:
            stack = []
            cur_xref = None
            if tag == "HEAD":
                head = ["HEAD", val, []]
                stack = [(0, head)]
                cur = head
            elif tag == "TRLR":
                cur = None
            else:
                cur = [tag, val, []]
                records[xref] = cur
                cur_xref = xref
                stack = [(0, cur)]
            continue

        if cur is None:
            continue

        while len(stack) > 1 and stack[-1][0] >= lev:
            stack.pop()
        parent = stack[-1][1]

        if tag == "CONT":
            parent[1] += "\n" + val
        elif tag == "CONC":
            parent[1] += val
        else:
            node = [tag, val, []]
            parent[2].append(node)
            stack.append((lev, node))

    return head, records


def sort_key(xref):
    """Canonical sort key for an xref: (type rank, prefix, number)."""
    m = XREF_RE.match(xref)
    if m:
        return (m.group(1), int(m.group(2)))
    return (xref, -1)


def ordered_records(records):
    """Records in canonical order."""
    def key(item):
        """Sort key: record type rank, then xref."""
        xref, rec = item
        try:
            trank = TYPE_ORDER.index(rec[0])
        except ValueError:
            trank = len(TYPE_ORDER)
        p, n = sort_key(xref)
        return (trank, p, n)
    return sorted(records.items(), key=key)


# ------------------------------------------------------------- scalars

def _plain(s):
    """True if s can be written as a plain YAML scalar."""
    if s == "" or "\n" in s:
        return False
    if s != s.strip():
        return False
    if s.endswith(":"):
        return False
    if re.match(r"^[-?:,\[\]{}#&*!|>'\"%@`]", s):
        return False
    if ": " in s or " #" in s:
        return False
    if s.lower() in BOOL_NULL:
        return False
    if NUM_RE.match(s):
        return False
    # YAML 1.1 implicit types (PyYAML et al): sexagesimal numbers,
    # timestamps, .inf/.nan - all must be quoted to stay strings.
    if SEXAGESIMAL_RE.match(s):
        return False
    if TIMESTAMP_RE.match(s):
        return False
    if s.lower() in (".inf", ".nan"):
        return False
    return True


_PTR_RE = re.compile(r"@([A-Za-z][A-Za-z0-9_]*)@")
_YAML_PTR_RE = re.compile(r"%%([A-Za-z][A-Za-z0-9_]*)%%")


def yaml_value(s):
    """Map a GEDCOM pointer to its vault YAML form (issue 33).

    Pandoc parses `@key@`-shaped strings as citations, so front
    matter written for renderers must not carry them: pointers
    are written as `%%key%%` and mapped back on parse.  Values
    that are not whole pointers pass through unchanged.
    """
    m = _PTR_RE.fullmatch(s)
    return f"%%{m.group(1)}%%" if m else s


def gedcom_value(s):
    """Inverse of yaml_value(): `%%key%%` back to `@key@`.

    Values written by hand in the old form (`@key@`) are already
    valid pointers and pass through unchanged.
    """
    m = _YAML_PTR_RE.fullmatch(s)
    return f"@{m.group(1)}@" if m else s


def scalar(s):
    """Emit a single-line YAML scalar (newlines escaped)."""
    s = yaml_value(s)
    if _plain(s):
        return s
    return ('"' + s.replace("\\", "\\\\").replace('"', '\\"')
            .replace("\n", "\\n").replace("\t", "\\t") + '"')


def scalar_multiline(s):
    """Emit a multiline YAML value; returns a list of lines."""
    if "\n" in s and not s.endswith("\n"):
        out = ["|-"]
        for ln in s.split("\n"):
            out.append(ln)
        return out
    # single line, or trailing newline (quote to preserve it)
    return [scalar(s.replace("\n", "\\n"))]


def parse_scalar_inline(s):
    """Parse a single-line YAML scalar as written by scalar().

    The inverse of scalar(), including the pointer mapping:
    `%%key%%` values come back as GEDCOM pointers `@key@`.
    """
    if s.startswith('"'):
        assert s.endswith('"'), "unterminated string: %r" % s
        body = s[1:-1]
        out = []
        i = 0
        while i < len(body):
            c = body[i]
            if c == "\\" and i + 1 < len(body):
                n = body[i + 1]
                if n == "n":
                    out.append("\n")
                elif n == "t":
                    out.append("\t")
                else:
                    out.append(n)
                i += 2
            else:
                out.append(c)
                i += 1
        return gedcom_value("".join(out))
    return gedcom_value(s)


# ------------------------------------------------------------- wrapping

def wrap_line(line, width):
    """Wrap one logical line into segments of at most width chars.

    Breaks only at single spaces (never inside a space run); the
    break space is consumed by the fold (in YAML folded scalars) or
    re-added by the body reader, so segments carry no trailing
    space.  A segment with no single-space break point is emitted
    as is, even if longer than width.
    """
    if len(line) <= width:
        return [line]
    out = []
    rest = line
    while len(rest) > width:
        cut = -1
        for i in range(min(width - 1, len(rest) - 2), 0, -1):
            if (rest[i] == " " and rest[i - 1] != " "
                    and rest[i + 1] != " "):
                cut = i
                break
        if cut == -1:
            break
        out.append(rest[:cut])
        rest = rest[cut + 1:]
    out.append(rest)
    return out


def fold_safe(val):
    """True if val can be a YAML folded (>-) scalar byte-exactly."""
    if val.endswith("\n"):
        return False
    for ln in val.split("\n"):
        if ln == "":
            continue
        if ln[0] in " \t" or ln[-1] in " \t":
            return False
    return True


def literal_safe(val):
    """True if val can be a literal (|-/|+) scalar byte-exactly.

    Whitespace-only lines are ambiguous with blank lines in literal
    blocks, and a line indented less than the first content line
    (i.e. any leading whitespace when later lines have none) ends
    the block in standard YAML.  Values with either must be quoted.
    """
    for ln in val.split("\n"):
        if ln != "" and ln.strip() == "":
            return False
        if ln[:1] in (" ", "\t"):
            return False
    return True


def dump_folded(val, ind, out):
    """Write val as a folded (>-) block; lines go to indent ind."""
    pad = " " * (ind + 2)
    budget = FM_WIDTH - ind - 2
    prev_content = False
    pending = 0
    for ln in val.split("\n"):
        if ln == "":
            pending += 1
            continue
        # k blank lines encode k newlines: 1 for the line break
        # itself plus one per blank logical line (leading blanks
        # count 1:1, there is no preceding line break to fold)
        blanks = pending if not prev_content else 1 + pending
        for _ in range(blanks):
            out.append("")
        pending = 0
        prev_content = True
        for seg in wrap_line(ln, budget):
            out.append(pad + seg)


def read_folded(lines):
    """Fold block lines (as collected by the reader) back to a value."""
    out = ""
    pending = 0
    started = False
    for ln in lines:
        if ln == "":
            pending += 1
            continue
        ln = ln.rstrip()
        if not started:
            out = "\n" * pending + ln
            started = True
        elif pending:
            out += "\n" * pending + ln
        else:
            out += " " + ln
        pending = 0
    return out


# ------------------------------------------------------- body-res values

class BodyRef(object):
    """Placeholder for a node value that lives in the page body."""

    __slots__ = ("id",)

    def __init__(self, bid):
        self.id = bid

    def __repr__(self):
        return "BodyRef(%r)" % self.id

    def __eq__(self, other):
        return isinstance(other, BodyRef) and other.id == self.id


def body_safe(val):
    """True if val can be stored in the page body byte-exactly."""
    if not val or val.endswith("\n") or val.startswith("\n"):
        return False
    for ln in val.split("\n"):
        if ln.endswith("\\"):
            return False
        if "<!--" in ln:
            return False
        if ln.startswith(":::"):
            return False
    return True


def value_to_body_lines(val, width=FM_WIDTH - 2):
    """Encode a value as body text lines (inverse of the reader)."""
    out = []
    lines = val.split("\n")
    for i, ln in enumerate(lines):
        if ln == "":
            out.append("")
            continue
        segs = wrap_line(ln, width)
        if i < len(lines) - 1:
            segs[-1] += "\\"
        out.extend(segs)
    return out


def body_lines_to_value(lines):
    """Rebuild the value from body text lines.

    Wrapped continuation lines join with a single space (the break
    space, consumed by wrap_line); a trailing backslash is a hard
    break (newline); a blank line is a blank logical line.  The
    final segment of a logical line is taken verbatim, so genuine
    trailing spaces survive.
    """
    out = []
    cur = None
    for ln in lines:
        if ln == "":
            if cur is not None:
                out.append(cur)
                cur = None
            out.append("")
        elif ln.endswith("\\"):
            cur = (cur.rstrip() + " " + ln[:-1]) if cur is not None \
                else ln[:-1]
            out.append(cur)
            cur = None
        else:
            cur = ln if cur is None else cur.rstrip() + " " + ln
    if cur is not None:
        out.append(cur)
    return "\n".join(out)


# ---------------------------------------------------------------- dump

def dump_val(val, ind, out, key):
    """Write a `key: <value>` block choosing the scalar style.

    Styles: inline scalar, folded (>-) for long or multiline values,
    literal (|-) when folding is not byte-exact, quoted escape for
    values with a trailing newline.
    """
    pad = " " * ind
    prefix = pad + key + ": "
    if "\n" not in val:
        s = scalar(val)
        if len(prefix) + len(s) <= FM_WIDTH:
            out.append(prefix + s)
            return
    if fold_safe(val):
        out.append(pad + key + ": >-")
        dump_folded(val, ind, out)
        return
    if val.endswith("\n") and literal_safe(val):
        out.append(pad + key + ": |+")
        # the block itself ends with a line break, so the final
        # (empty) split field is not emitted
        for ln in val.split("\n")[:-1]:
            out.append((" " * (ind + 2) + ln) if ln else "")
        return
    if "\n" in val and literal_safe(val):
        out.append(pad + key + ": |-")
        for ln in val.split("\n"):
            out.append((" " * (ind + 2) + ln) if ln else "")
        return
    out.append(prefix + scalar(val))


def dump_seq(nodes, ind, out):
    """Write a list of nodes as a YAML block sequence."""
    pad = " " * ind
    for tag, val, kids in nodes:
        if isinstance(val, BodyRef) or kids:
            out.append(f"{pad}- {tag}:")
            dump_spec(tag, val, kids, ind + 4, out)
        elif len(pad) + len(tag) + len(scalar(val)) <= FM_WIDTH - 4:
            out.append(f"{pad}- {tag}: {scalar(val)}")
        else:
            out.append(f"{pad}- {tag}:")
            dump_val(val, ind + 4, out, "v")


def dump_spec(tag, val, kids, ind, out):
    """Write the mapping spec of a node with children.

    A node without its own value is written as a plain sequence
    (no v:/c: keys); a node with a value uses the v:/c: form; a node
    whose value lives in the page body uses body:/c:.
    """
    if val == "" and not isinstance(val, BodyRef):
        dump_seq(kids, ind, out)
        return
    pad = " " * ind
    if isinstance(val, BodyRef):
        out.append(pad + "body: " + val.id)
    else:
        dump_val(val, ind, out, "v")
    if kids:
        out.append(pad + "c:")
        dump_seq(kids, ind, out)


def dump_value(val, ind, out):
    """Write a top-level `value:` key."""
    dump_val(val, ind, out, "value")


def record_frontmatter(xref, rec):
    """Front matter lines for one record (without --- fences)."""
    rtype, root_value, children = rec
    out = [f"xref: {xref}", f"type: {rtype}"]
    if root_value:
        dump_value(root_value, 0, out)
    if children:
        out.append("record:")
        dump_seq(children, 2, out)
    else:
        out.append("record: []")
    return out


# ---------------------------------------------------------------- read

class _YamlReader(object):
    """Parser for the YAML subset written above."""

    def __init__(self, lines):
        self.lines = lines
        self.i = 0

    def _at(self, ind, prefix):
        return self.i < len(self.lines) and \
            self.lines[self.i].startswith(" " * ind + prefix)

    def read_seq(self, ind):
        """Read a block sequence of nodes at indent ind."""
        items = []
        pad = " " * ind
        while self.i < len(self.lines):
            l = self.lines[self.i]
            if l == pad + "-" or l.startswith(pad + "- "):
                pass
            elif l.strip() == "" and not l.startswith(pad):
                # blank line outside literal blocks: skip
                if not self._in_literal(ind):
                    self.i += 1
                    continue
            elif not l.startswith(pad + "- "):
                break
            m = re.match(r"^( *)- (\S+): ?(.*)$", l)
            if m is None:
                raise ValueError("bad sequence item: %r" % l)
            key, rest = m.group(2), m.group(3)
            self.i += 1
            if rest != "":
                items.append([key, parse_scalar_inline(rest), []])
            else:
                items.append(self.read_spec(key, ind + 4))
        return items

    def _in_literal(self, ind):
        # a literal block's lines are indented deeper than ind
        return False

    def read_spec(self, key, sind):
        """Read the spec of a node with children.

        A sequence at sind means a value-less node (no v:/c:);
        otherwise the v/body/c mapping form follows.
        """
        pad = " " * sind
        if self.i < len(self.lines) and \
                self.lines[self.i].startswith(pad + "- "):
            return [key, "", self.read_seq(sind)]
        val = ""
        kids = []
        while self.i < len(self.lines):
            l = self.lines[self.i]
            if l.startswith(pad + "v: |-"):
                self.i += 1
                val = self._read_literal(sind + 2)
            elif l.startswith(pad + "v: |+"):
                self.i += 1
                val = self._read_literal(sind + 2, keep=True)
            elif l.startswith(pad + "v: >-"):
                self.i += 1
                val = self._read_folded(sind + 2)
            elif l.startswith(pad + "v: "):
                val = parse_scalar_inline(l[sind + 3:])
                self.i += 1
            elif l.startswith(pad + "body: "):
                val = BodyRef(l[sind + 6:].strip())
                self.i += 1
            elif l.startswith(pad + "c:"):
                self.i += 1
                kids = self.read_seq(sind)
            else:
                break
        return [key, val, kids]

    def _read_folded(self, cind):
        return read_folded(self._collect_block(cind))

    def _read_literal(self, cind, keep=False):
        lines = self._collect_block(cind, keep)
        if keep:
            # |+: the block's final line break is part of the value
            return "\n".join(lines) + "\n"
        return "\n".join(lines)

    def _collect_block(self, cind, keep=False):
        """Collect the dedented lines of a block scalar."""
        out = []
        while self.i < len(self.lines):
            l = self.lines[self.i]
            if l.strip() == "":
                out.append("")
                self.i += 1
                continue
            if not l.startswith(" " * cind):
                break
            out.append(l[cind:])
            self.i += 1
        # drop trailing blank lines that belong to the next construct
        # (kept for |+ blocks, where they encode trailing newlines)
        if not keep:
            while out and out[-1] == "":
                out.pop()
        return out


def parse_frontmatter(text):
    """Parse front matter text (without --- fences).

    Returns a dict of top-level keys; `record` is a list of nodes,
    `value` a string (may be absent).
    """
    lines = [l for l in text.split("\n")]
    r = _YamlReader(lines)
    out = {}
    while r.i < len(lines):
        l = lines[r.i]
        if l.strip() == "":
            r.i += 1
            continue
        m = re.match(r"^(\S+): ?(.*)$", l)
        if m is None:
            raise ValueError("bad front matter line: %r" % l)
        key, rest = m.group(1), m.group(2)
        if key in ("record", "gedcom-head"):
            r.i += 1
            out[key] = r.read_seq(2)
        elif key == "value":
            if rest == "|-":
                r.i += 1
                out[key] = r._read_literal(2)
            elif rest == "|+":
                r.i += 1
                out[key] = r._read_literal(2, keep=True)
            elif rest == ">-":
                r.i += 1
                out[key] = r._read_folded(2)
            elif rest != "":
                out[key] = parse_scalar_inline(rest)
                r.i += 1
            else:
                out[key] = ""
                r.i += 1
        else:
            out[key] = rest
            r.i += 1
    return out


# ---------------------------------------------------------- emit gedcom

def fold_chunks(text, budget):
    """Split text into chunks of at most budget characters.

    Breaks at spaces; the space stays at the start of the following
    chunk.  A word longer than budget is hard-broken.
    """
    if text == "":
        return [""]
    chunks = []
    rest = text
    while len(rest) > budget:
        cut = rest.rfind(" ", 1, budget + 1)
        if cut == -1:
            cut = budget
        chunks.append(rest[:cut])
        rest = rest[cut:]
    chunks.append(rest)
    return chunks


def _emit_line(prefix, val, level, out, width):
    """Emit `prefix value` with CONT/CONC folding."""
    if val == "":
        out.append(prefix)
        return
    paras = val.split("\n")
    conc = f"{level + 1} CONC"
    cont = f"{level + 1} CONT"
    b = width - len(prefix) - 1
    cb = width - len(conc) - 1
    tb = width - len(cont) - 1

    def emit_chunks(chunks, cprefix, cbb):
        """Emit value chunks as CONC continuation lines."""
        for ch in chunks:
            for j, cc in enumerate(fold_chunks(ch, cbb)):
                out.append(cprefix + " " + cc if cc != "" else cprefix)

    first = fold_chunks(paras[0], b)
    out.append(prefix + " " + first[0] if first[0] != "" else prefix)
    emit_chunks(first[1:], conc, cb)
    for p in paras[1:]:
        pcs = fold_chunks(p, tb)
        for j, pc in enumerate(pcs):
            if j == 0:
                out.append(cont + " " + pc if pc != "" else cont)
            else:
                out.append(conc + " " + pc if pc != "" else conc)


def _emit_nodes(nodes, level, out, width):
    for tag, val, kids in nodes:
        _emit_line(f"{level} {tag}", val, level, out, width)
        _emit_nodes(kids, level + 1, out, width)


def emit_record(xref, rec, out, width):
    """Emit one record's lines into out (edit.py's emit format)."""
    rtype, root_value, children = rec
    _emit_line(f"0 {xref} {rtype}", root_value, 0, out, width)
    _emit_nodes(children, 1, out, width)


def emit_head(head, out, width):
    """Emit the HEAD record's lines into out."""
    _emit_line("0 HEAD", head[1], 0, out, width)
    _emit_nodes(head[2], 1, out, width)


def emit_gedcom(head, records, width=WIDTH):
    """Emit canonical GEDCOM text (CRLF line endings)."""
    out = []
    if head is not None:
        emit_head(head, out, width)
    for xref, rec in ordered_records(records):
        emit_record(xref, rec, out, width)
    out.append("0 TRLR")
    return "\r\n".join(out) + "\r\n"


# ------------------------------------------------------------ pages

def page_split(text):
    """Split a markdown page into (front matter lines, body lines)."""
    if not text.startswith("---\n"):
        raise ValueError("page does not start with front matter")
    end = text.find("\n---\n", 4)
    if end == -1:
        raise ValueError("unterminated front matter")
    fm = text[4:end].split("\n")
    body = text[end + 5:].rstrip("\n").split("\n")
    return fm, body


def page_join(fm, body):
    """Inverse of page_split; the page ends with a single newline."""
    return "---\n" + "\n".join(fm) + "\n---\n" + "\n".join(body) + "\n"


# ---------------------------------------------------------------- round

def canonicalise(text, width=WIDTH):
    """Canonical GEDCOM form of the given GEDCOM text."""
    head, records = parse_gedcom(text)
    return emit_gedcom(head, records, width)


def record_tree_equal(a, b):
    """Deep equality of two nodes."""
    if a[0] != b[0] or a[1] != b[1]:
        return False
    if len(a[2]) != len(b[2]):
        return False
    return all(record_tree_equal(x, y) for x, y in zip(a[2], b[2]))
