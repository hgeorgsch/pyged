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
characters), and literal blocks ``|-`` (multiline).  Only these three
styles are produced, and only these are parsed back.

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

LINE_RE = re.compile(r"^(\d+) (@[^@]+@ )?(\S+)(?: (.*))?$")

# record type order for canonical output
TYPE_ORDER = ["INDI", "FAM", "NOTE", "OBJE", "REPO", "SOUR", "SUBM",
              "SUBN"]

XREF_RE = re.compile(r"^@([A-Z]+)(\d+)@$")

BOOL_NULL = {"true", "false", "null", "yes", "no", "on", "off", "~", ""}
NUM_RE = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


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
    if re.match(r"^[-?:,\[\]{}#&*!|>'\"%@`]", s):
        return False
    if ": " in s or " #" in s:
        return False
    if s.lower() in BOOL_NULL:
        return False
    if NUM_RE.match(s):
        return False
    return True


def scalar(s):
    """Emit a single-line YAML scalar (newlines escaped)."""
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
    """Parse a single-line YAML scalar as written by scalar()."""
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
        return "".join(out)
    return s


# ---------------------------------------------------------------- dump

def dump_seq(nodes, ind, out):
    """Write a list of nodes as a YAML block sequence."""
    pad = " " * ind
    for tag, val, kids in nodes:
        if not kids:
            out.append(f"{pad}- {tag}: {scalar(val)}")
        else:
            out.append(f"{pad}- {tag}:")
            dump_spec(tag, val, kids, ind + 4, out)


def dump_spec(tag, val, kids, ind, out):
    """Write the mapping spec of a node with children.

    A node without its own value is written as a plain sequence
    (no v:/c: keys); a node with a value uses the v:/c: form.
    """
    if val == "":
        dump_seq(kids, ind, out)
        return
    pad = " " * ind
    if "\n" in val and not val.endswith("\n"):
        out.append(pad + "v: |-")
        for ln in val.split("\n"):
            out.append((" " * (ind + 2) + ln) if ln else "")
    else:
        out.append(pad + "v: " + scalar(val))
    out.append(pad + "c:")
    dump_seq(kids, ind, out)


def dump_value(val, ind, out):
    """Write a top-level `value:` key."""
    if "\n" in val and not val.endswith("\n"):
        out.append(" " * ind + "value: |-")
        for ln in val.split("\n"):
            out.append((" " * (ind + 2) + ln) if ln else "")
    else:
        out.append(" " * ind + "value: " + scalar(val))


def record_frontmatter(xref, rec):
    """Front matter lines for one record (without --- fences)."""
    rtype, root_value, children = rec
    out = [f"xref: {xref}", f"type: {rtype}"]
    if root_value:
        dump_value(root_value, 0, out)
    out.append("record:")
    dump_seq(children, 2, out)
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
        otherwise the v/c mapping form follows.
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
            elif l.startswith(pad + "v: "):
                val = parse_scalar_inline(l[sind + 3:])
                self.i += 1
            elif l.startswith(pad + "c:"):
                self.i += 1
                kids = self.read_seq(sind)
            else:
                break
        return [key, val, kids]

    def _read_literal(self, cind):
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
        while out and out[-1] == "":
            out.pop()
        return "\n".join(out)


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
    rtype, root_value, children = rec
    _emit_line(f"0 {xref} {rtype}", root_value, 0, out, width)
    _emit_nodes(children, 1, out, width)


def emit_head(head, out, width):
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
