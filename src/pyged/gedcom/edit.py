# -*- coding: utf-8 -*-
#
# Gedcom 5.5 Parser
#
# Copyright (C) 2011 Hans Georg Schaathun (hg [ at ] schaathun.net)
# Copyright (C) 2026 the pyged project
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA  02111-1307, USA.

"""
Non-interactive, verified editing of Gedcom files.

A patch is a plain text file of stanzas describing precise changes.
Every replacement states the value it expects to find; the patch is
refused if the file has changed.  Lines that are not touched are
preserved byte for byte.

Stanza forms
-----------

    --- @F2942@ MARR            modify the MARR event of record @F2942@
    replace DATE
      old 15 FEB 1873
      new 15 FEB 1776
    add SOUR @S751@
      OBJE @M933@

    --- @I6481@                 modify record @I6481@ itself
    add CHR
      DATE 15 FEB 1786
      SOUR @S772@
        OBJE @M938@

    --- new @I10270@ INDI       create a new record
    NAME Marta Nilsdtr /Skreien/
    SEX F
    CHR
      DATE 31 MAR 1777
    FAMC @F2942@

    --- delete @S457@           delete the record outright; refused
                                if any line outside it still points
                                at the xref

Operations
----------

replace TAG   replace the value of child line TAG; requires indented
              `old` and `new` lines; the old value must match exactly.
replace-value replace the value of the target line itself (use when
              the event line carries a value, e.g. `1 DEAT Y`).
add TAG ...   append a child line.  A quoted value ("add TAG "v"")
              is taken verbatim - commas, spaces and all; unquoted
              values are comma-separated, adding one line each, in
              order.  `add TAG v before w` inserts the new line(s)
              before an existing `TAG w` line instead of appending
              (w may also be another tag, e.g. CHAN - the insertion
              anchors on that line).  Indented lines beneath the
              add become children of the added line (indent step =
              one level); spaces between a child's tag and value
              beyond the separating one are preserved.
delete TAG [VALUE]
              delete the child line(s) with TAG (matching VALUE
              when given).  In an explicit stanza a match is
              required or the patch is refused; in an `every`
              sweep, records without a match are skipped.

Stanza headers may also address the HEAD record (`--- HEAD`) or
sweep every record (`--- every <TAG>` applies the stanza body to
the level-1 <TAG> event of every record that has one).

For `new` stanzas the body is written verbatim below the record
header; body indent 0 gives level 1, each indent step adds a level.
The CHAN record of every modified or created record is updated
automatically - except in `every` sweeps (mechanical cleanup
keeps the historical change dates) and for HEAD.
"""

import re
import datetime


class PatchError(Exception):
    """Raised when a patch cannot be applied safely."""


LINE_RE = re.compile(r"^(\d+) (\S+)(?: (.*))?$")


def parse_ged_line(s):
    """Split a GEDCOM line into (level, tag, value)."""
    m = LINE_RE.match(s)
    if m is None:
        raise PatchError(f"malformed GEDCOM line: {s!r}")
    return int(m.group(1)), m.group(2), (m.group(3) or "")


class GedcomFile(object):
    """A GEDCOM file held as a list of lines, indexed by record."""

    def __init__(self, text):
        if "\r\n" in text:
            self.newline = "\r\n"
        else:
            self.newline = "\n"
        # drop trailing blank line
        self.lines = text.split(self.newline)
        if self.lines and self.lines[-1] == "":
            self.lines.pop()
        self.blocks = {}
        self.trlr = None
        self.head = None
        self._index()

    def _index(self):
        start = xref = None
        for i, l in enumerate(self.lines):
            if l.startswith("0 "):
                if xref is not None:
                    self.blocks[xref] = (start, i)
                if l.startswith("0 HEAD"):
                    self.head = i
                m = re.match(r"^0 (@[^@]+@) (\S+)", l)
                if m:
                    xref, start = m.group(1), i
                elif l == "0 TRLR":
                    self.trlr = i
                    xref = None
                else:
                    xref = None
        if xref is not None:
            self.blocks[xref] = (start, len(self.lines))

    def text(self):
        """The file as text, with its original newline style."""
        return self.newline.join(self.lines) + self.newline

    def block(self, xref):
        """The (start, end) line-index range of a record's block."""
        if xref == "HEAD":
            if self.head is None:
                raise PatchError("no HEAD record")
            end = len(self.lines)
            for i in range(self.head + 1, len(self.lines)):
                if self.lines[i].startswith("0 "):
                    end = i
                    break
            return (self.head, end)
        if xref not in self.blocks:
            raise PatchError(f"no such record: {xref}")
        return self.blocks[xref]

    def event(self, xref, tag):
        """Locate an event line; return (index, level) or raise."""
        start, end = self.block(xref)
        for i in range(start + 1, end):
            lev, t, _ = parse_ged_line(self.lines[i])
            if lev == 1 and t == tag:
                return i, lev
        raise PatchError(f"no {tag} event in {xref}")

    def event_end(self, index, level):
        """Index one past the last line belonging to the event."""
        for i in range(index + 1, len(self.lines)):
            lev = int(LINE_RE.match(self.lines[i]).group(1))
            if lev <= level:
                return i
        return len(self.lines)


class Patch(object):
    """A parsed patch file."""

    # A CHAN-level NOTE recording the editing tool and user
    # ("webtrees: <user>" from the webtrees export, "opencode/<user>"
    # from this patch pipeline) is provenance data: when a patch
    # touches a record, the note must name the patcher.
    PROV_NOTE_RE = re.compile(r"^(webtrees: \S+|opencode/\S+)$")

    def __init__(self, text, name="patch", author=None):
        self.name = name
        self.author = author
        self.stanzas = []
        for st in self._split_stanzas(text):
            self.stanzas.append(self._parse_stanza(st))

    def _split_stanzas(self, text):
        out, cur = [], []
        for l in text.splitlines():
            if l.startswith("#") or not l.strip():
                if not cur:
                # comments/blank lines between stanzas are dropped
                # (comments inside stanzas are kept for context)
                    continue
                if l.startswith("#"):
                    cur.append(l)
                continue
            if l.startswith("--- "):
                if cur:
                    out.append(cur)
                cur = [l]
            else:
                if not cur:
                    raise PatchError("content before first stanza header")
                cur.append(l)
        if cur:
            out.append(cur)
        return out

    def _parse_stanza(self, lines):
        header = lines[0][4:].strip()
        if header.startswith("new "):
            m = re.match(r"new (@[^@]+@) (\S+)$", header)
            if not m:
                raise PatchError(f"bad new-record header: {header!r}")
            body = self._parse_body(lines[1:])
            return ("new", m.group(1), m.group(2), body)

        m = re.match(r"delete (@[^@]+@)$", header)
        if m:
            if len(lines) > 1 and any(
                    l.strip() and not l.startswith("#")
                    for l in lines[1:]):
                raise PatchError(
                    f"record-deletion stanza takes no body: "
                    f"{m.group(1)}")
            return ("delete-record", m.group(1), None, None)

        if header == "HEAD":
            return ("mod", "HEAD", None,
                    self._parse_ops(lines[1:], "HEAD"))

        m = re.match(r"every (\S+)$", header)
        if m:
            return ("every", None, m.group(1),
                    self._parse_ops(lines[1:], "every " + m.group(1)))

        m = re.match(r"(@[^@]+@)(?: (\S+))?$", header)
        if not m:
            raise PatchError(f"bad stanza header: {header!r}")
        xref, event = m.group(1), m.group(2)
        return ("mod", xref, event, self._parse_ops(lines[1:], xref))

    def _parse_ops(self, lines, where):
        """Parse the operation lines of a stanza body."""
        ops = []
        i = 0
        while i < len(lines):
            l = lines[i]
            if l.startswith("#"):
                i += 1
                continue
            if not l.startswith(" "):
                kw = l.split()[0]
                if kw == "replace":
                    tag = l.split(None, 1)[1]
                    old = new = None
                    j = i + 1
                    while j < len(lines) and lines[j].startswith(" "):
                        v = lines[j].strip()
                        if v.startswith("old "):
                            old = v[4:]
                        elif v.startswith("new"):
                            new = v[4:] if len(v) > 3 else ""
                        j += 1
                    if old is None or new is None:
                        raise PatchError(
                            f"replace {tag} without old/new in {where}")
                    ops.append(("replace", tag, old, new))
                    i = j
                elif kw == "replace-value":
                    old = new = None
                    j = i + 1
                    while j < len(lines) and lines[j].startswith(" "):
                        v = lines[j].strip()
                        if v.startswith("old "):
                            old = v[4:]
                        elif v.startswith("new"):
                            new = v[4:] if len(v) > 3 else ""
                        j += 1
                    if old is None or new is None:
                        raise PatchError(
                            f"replace-value without old/new in {where}")
                    ops.append(("replace-value", old, new))
                    i = j
                elif kw == "add":
                    ops.append(self._parse_add(l))
                    i += 1
                elif kw == "delete":
                    rest = l.split(None, 1)
                    if len(rest) < 2 or not rest[1].strip():
                        raise PatchError(
                            f"delete requires a tag in {where}")
                    bits = rest[1].split(None, 1)
                    value = bits[1].strip() if len(bits) > 1 else None
                    ops.append(("delete", bits[0], value))
                    i += 1
                elif kw == "retag":
                    bits = l.split(None, 3)
                    if len(bits) < 4 or not bits[3].strip():
                        raise PatchError(
                            f"retag requires TAG NEWTAG TEMPLATE "
                            f"(with {{}} for the old value) in {where}")
                    ops.append(("retag", bits[1], bits[2],
                                bits[3].strip()))
                    i += 1
                else:
                    raise PatchError(f"unknown operation: {l!r}")
            else:
                # continuation of a preceding add: nested child lines
                ops.append(("add-nested", self._parse_body([l])))
                i += 1
        return ops

    def _parse_add(self, l):
        rest = l.split(None, 1)[1] if len(l.split(None, 1)) > 1 else ""
        m = re.match(r"(\S+)(?: (.*))?$", rest)
        tag = m.group(1)
        vals = m.group(2) or ""
        before = None
        bm = re.search(r"\s+before\s+(\S+)$", vals)
        if bm:
            before = bm.group(1)
            vals = vals[:bm.start()].rstrip()
        if vals.startswith('"'):
            # quoted value(s): verbatim, commas and spaces and all
            values = re.findall(r'"([^"]*)"', vals)
        else:
            values = ([v.strip() for v in vals.split(",")]
                      if vals.strip() else [""])
        return ("add", tag, values, before)

    def _parse_body(self, lines):
        """Parse indented body into [(indent, TAG, value)] tuples.
        Spaces between TAG and value beyond the separating one are
        preserved, so aligned continuation values can be written."""
        out = []
        for l in lines:
            if l.startswith("#"):
                continue
            indent = len(l) - len(l.lstrip())
            s = l.strip()
            if not s:
                continue
            m = re.match(r"(\S+)(?: (.*))?$", s)
            tag = m.group(1)
            val = m.group(2) or ""
            out.append((indent, tag, val))
        return out

    # -- application ------------------------------------------------

    def apply(self, gf):
        """Apply all stanzas to a GedcomFile; return list of changes."""
        changes = []
        seen_new = set()
        for kind, xref, a, b in self.stanzas:
            if kind == "new":
                if xref in gf.blocks:
                    raise PatchError(f"record {xref} already exists")
                if xref in seen_new:
                    raise PatchError(f"record {xref} created twice")
                seen_new.add(xref)
                self._apply_new(gf, xref, a, b, changes)
            elif kind == "delete-record":
                self._apply_delete_record(gf, xref, changes)
            elif kind == "every":
                self._apply_every(gf, a, b, changes)
            else:
                self._apply_mod(gf, xref, a, b, changes,
                                touch=(xref != "HEAD"))
        return changes

    def _apply_delete_record(self, gf, xref, changes):
        """Delete a record block outright.  Refused when any line
        outside the block still points at the xref, so a merge must
        redirect every citation before deleting the loser."""
        if xref == "HEAD":
            raise PatchError("cannot delete HEAD")
        start, end = gf.block(xref)
        for i, l in enumerate(gf.lines):
            if start <= i < end:
                continue
            if xref in l:
                raise PatchError(
                    f"cannot delete {xref}: still referenced "
                    f"by {l!r}")
        del gf.lines[start:end]
        gf._index()
        changes.append(f"deleted record {xref}")

    def _all_events(self, gf, xref, tag):
        """All level-1 event lines with the tag, in file order."""
        start, end = gf.block(xref)
        out = []
        for i in range(start + 1, end):
            lev, t, _ = parse_ged_line(gf.lines[i])
            if lev == 1 and t == tag:
                out.append(i)
        return out

    def _apply_every(self, gf, event, ops, changes):
        """Apply a stanza body to every level-1 event with the tag,
        in every record that has one.  A record may hold several
        (e.g. webtrees exported duplicate CHAN blocks) - all of
        them are swept, processed in reverse so that line
        deletions do not shift pending event indexes.  Delete ops
        are lenient (records without a match are skipped) and
        CHAN is not touched - mechanical cleanup keeps the
        historical change dates."""
        n = 0
        for xref in sorted(gf.blocks):
            before = len(changes)
            for ei in reversed(self._all_events(gf, xref, event)):
                self._apply_mod(gf, xref, event, ops, changes,
                                touch=False, lenient=True,
                                event_index=ei)
            if len(changes) > before:
                n += 1
        changes.append(f"(every {event}): {n} record(s) changed")

    def _chan_time(self):
        now = datetime.datetime.now()
        return (now.strftime("%d %b %Y").upper(), now.strftime("%H:%M:%S"))

    def _touch_chan(self, gf, xref, changes):
        """Create or update the CHAN block of a record.  With an
        author set, the provenance NOTE (webtrees: <user> or
        opencode/<user>) is updated to it - or added when absent -
        so the note always names who made the change CHAN records."""
        start, end = gf.block(xref)
        date, time = self._chan_time()
        ci = None
        for i in range(start + 1, end):
            lev, t, _ = parse_ged_line(gf.lines[i])
            if lev == 1 and t == "CHAN":
                ci = i
                break
        if ci is None:
            block = ["1 CHAN", f"2 DATE {date}", f"3 TIME {time}"]
            if self.author:
                block.append(f"2 NOTE {self.author}")
            gf.lines[end:end] = block
            gf._index()
            changes.append(f"{xref}: CHAN added")
            return
        ce = gf.event_end(ci, 1)
        # keep any other sub-lines (e.g. _WT_USER) in their original order
        head, tail = [], []
        for i in range(ci + 1, ce):
            lev, t, v = parse_ged_line(gf.lines[i])
            if (lev, t) in ((2, "DATE"), (3, "TIME")):
                continue
            (head if lev == 2 else tail).append(gf.lines[i])
        if self.author:
            prov = [k for k, l in enumerate(head)
                    if parse_ged_line(l)[:2] == (2, "NOTE")
                    and self.PROV_NOTE_RE.match(
                        parse_ged_line(l)[2] or "")]
            if prov:
                head[prov[0]] = f"2 NOTE {self.author}"
            else:
                head.insert(0, f"2 NOTE {self.author}")
        newblock = (["1 CHAN", f"2 DATE {date}", f"3 TIME {time}"]
                    + head + tail)
        gf.lines[ci:ce] = newblock
        gf._index()
        changes.append(f"{xref}: CHAN updated")

    def _apply_new(self, gf, xref, rtype, body, changes):
        base = gf.trlr if gf.trlr is not None else len(gf.lines)
        out = [f"0 {xref} {rtype}"]
        for indent, tag, val in body:
            level = 1 + indent // 2
            out.append(f"{level} {tag}" + (f" {val}" if val else ""))
        date, time = self._chan_time()
        out += ["1 CHAN", f"2 DATE {date}", f"3 TIME {time}"]
        if self.author:
            out.append(f"2 NOTE {self.author}")
        gf.lines[base:base] = out
        gf._index()
        changes.append(f"{xref}: new {rtype} record ({len(out)-1} lines)")

    def _apply_mod(self, gf, xref, event, ops, changes, touch=True,
                   lenient=False, event_index=None):
        i = 0
        while i < len(ops):
            op = ops[i]
            if op[0] == "replace":
                _, tag, old, new = op
                self._do_replace(gf, xref, event, tag, old, new, changes)
                i += 1
            elif op[0] == "replace-value":
                _, old, new = op
                if event is None:
                    raise PatchError(
                        f"replace-value requires an event in {xref}")
                ei, elevel = gf.event(xref, event)
                lev, t, v = parse_ged_line(gf.lines[ei])
                if v != old:
                    raise PatchError(
                        f"{xref} {event}: value is {v!r}, expected {old!r}")
                gf.lines[ei] = f"{lev} {t}" + (f" {new}" if new else "")
                changes.append(f"{xref} {event}: value {old!r} -> {new!r}")
                i += 1
            elif op[0] == "add":
                _, tag, values, before = op
                # gather following add-nested ops as children
                children = []
                j = i + 1
                while j < len(ops) and ops[j][0] == "add-nested":
                    for indent, t2, v2 in ops[j][1]:
                        children.append((indent, t2, v2))
                    j += 1
                self._do_add(gf, xref, event, tag, values, before,
                             children, changes)
                i = j
            elif op[0] == "delete":
                _, tag, value = op
                self._do_delete(gf, xref, event, tag, value, changes,
                                lenient=lenient, event_index=event_index)
                i += 1
            elif op[0] == "retag":
                _, tag, newtag, template = op
                self._do_retag(gf, xref, event, tag, newtag, template,
                               changes, lenient=lenient,
                               event_index=event_index)
                i += 1
            elif op[0] == "add-nested":
                raise PatchError(f"nested lines without add in {xref}")
            else:
                raise PatchError(f"unknown op {op[0]!r}")

        if touch:
            self._touch_chan(gf, xref, changes)

    def _do_delete(self, gf, xref, event, tag, value, changes,
                   lenient=False, event_index=None):
        """Delete line(s) with TAG (matching VALUE when given).
        In an event stanza the whole event subtree is searched (the
        tag may be nested, e.g. CHAN > DATE > _WT_USER); in a bare
        record stanza only direct children.  Without a value all
        matches are deleted; with a value the match must be unique.
        Lenient mode (every sweeps) skips silently when there is
        nothing to delete.  event_index scopes to a specific event
        line (every sweeps visit duplicate events one by one)."""
        start, end = gf.block(xref)
        nested = False
        if event:
            if event_index is not None:
                ei = event_index
                elevel = parse_ged_line(gf.lines[ei])[0]
            else:
                ei, elevel = gf.event(xref, event)
            ee = gf.event_end(ei, elevel)
            lo, hi = ei + 1, ee
            nested = True
        else:
            lo, hi = start + 1, end
        hits = []
        for i in range(lo, hi):
            lev, t, v = parse_ged_line(gf.lines[i])
            if t != tag or (value is not None and v != value):
                continue
            if (nested and lev > elevel) or (not nested and lev == 1):
                hits.append((i, v))
        if not hits:
            if lenient:
                return
            raise PatchError(
                f"{xref}{' ' + event if event else ''}: "
                f"no {tag} to delete")
        if value is not None and len(hits) > 1:
            raise PatchError(
                f"{xref}{' ' + event if event else ''}: "
                f"ambiguous {tag} = {value!r}")
        for i, _ in reversed(hits):
            gf.lines.pop(i)
        gf._index()
        changes.append(
            f"{xref}{' ' + event if event else ''}: "
            f"deleted {tag}"
            + (f" {hits[0][1]!r}" if len(hits) == 1
               else f" x{len(hits)}"))

    def _do_retag(self, gf, xref, event, tag, newtag, template,
                  changes, lenient=False, event_index=None):
        """Retag line(s) with TAG to NEWTAG, keeping level and
        position; the new value is TEMPLATE with every {} replaced
        by the old value (portability mapping of custom tags to
        standard ones, e.g. _WT_USER -> NOTE 'webtrees: {}').
        Search rules like delete: whole event subtree in an event
        stanza, direct children in a bare record stanza; lenient
        mode (every sweeps) skips when nothing matches."""
        start, end = gf.block(xref)
        nested = False
        if event:
            if event_index is not None:
                ei = event_index
                elevel = parse_ged_line(gf.lines[ei])[0]
            else:
                ei, elevel = gf.event(xref, event)
            ee = gf.event_end(ei, elevel)
            lo, hi = ei + 1, ee
            nested = True
        else:
            lo, hi = start + 1, end
        hits = []
        for i in range(lo, hi):
            lev, t, v = parse_ged_line(gf.lines[i])
            if t != tag:
                continue
            if (nested and lev > elevel) or (not nested and lev == 1):
                hits.append((i, lev, v))
        if not hits:
            if lenient:
                return
            raise PatchError(
                f"{xref}{' ' + event if event else ''}: "
                f"no {tag} to retag")
        for i, lev, v in hits:
            newval = template.replace("{}", v)
            gf.lines[i] = f"{lev} {newtag}" \
                + (f" {newval}" if newval else "")
        changes.append(
            f"{xref}{' ' + event if event else ''}: "
            f"retagged {tag} -> {newtag}"
            + (f" x{len(hits)}" if len(hits) > 1 else ""))

    def _do_replace(self, gf, xref, event, tag, old, new, changes):
        start, end = gf.block(xref)
        if event:
            ei, elevel = gf.event(xref, event)
            ee = gf.event_end(ei, elevel)
            want_level = elevel + 1
            lo, hi = ei + 1, ee
        else:
            want_level = 1
            lo, hi = start + 1, end
        hits = []
        for i in range(lo, hi):
            lev, t, v = parse_ged_line(gf.lines[i])
            if lev == want_level and t == tag:
                hits.append((i, v))
        matches = [(i, v) for i, v in hits if v == old]
        if len(matches) == 0:
            found = [v for _, v in hits]
            raise PatchError(
                f"{xref}{' ' + event if event else ''}: "
                f"{tag} is {found!r}, expected {old!r}")
        if len(matches) > 1:
            raise PatchError(
                f"{xref}: ambiguous {tag} = {old!r}")
        i, _ = matches[0]
        gf.lines[i] = f"{want_level} {tag}" + (f" {new}" if new else "")
        changes.append(
            f"{xref}{' ' + event if event else ''}: "
            f"{tag} {old!r} -> {new!r}")

    def _do_add(self, gf, xref, event, tag, values, before, children,
                changes):
        start, end = gf.block(xref)
        if event:
            ei, elevel = gf.event(xref, event)
            ee = gf.event_end(ei, elevel)
            base_level = elevel + 1
        else:
            base_level = 1
            # append at end of record block
            ei = None
            ee = end

        if before is not None:
            # find the anchor line among level-(base_level) TAG
            # lines: first a same-tag line whose value matches
            # `before`; failing that, a line whose TAG is `before`
            # (e.g. CHAN, so a new tag can be inserted before it)
            anchor = None
            lo = ei + 1 if ei is not None else start + 1
            hi = ee if ei is not None else end
            for i in range(lo, hi):
                lev, t, v = parse_ged_line(gf.lines[i])
                if lev == base_level and t == tag and v == before:
                    anchor = i
                    break
            if anchor is None:
                for i in range(lo, hi):
                    lev, t, _ = parse_ged_line(gf.lines[i])
                    if lev == base_level and t == before:
                        anchor = i
                        break
            if anchor is None:
                raise PatchError(
                    f"{xref}: cannot add {tag} before {before}: "
                    f"no such line")
            ins = anchor
        else:
            ins = ee

        out = []
        for n, val in enumerate(values):
            out.append(f"{base_level} {tag}" + (f" {val}" if val else ""))
            if children:
                for indent, t2, v2 in children:
                    lv = base_level + indent // 2
                    out.append(f"{lv} {t2}" + (f" {v2}" if v2 else ""))
        gf.lines[ins:ins] = out
        gf._index()
        changes.append(
            f"{xref}{' ' + event if event else ''}: "
            f"added {tag} {', '.join(v for v in values if v)}")


def apply_patch(gedcom_text, patch_text, name="patch", author=None):
    """Apply a patch to GEDCOM text; return (new_text, changes)."""
    gf = GedcomFile(gedcom_text)
    p = Patch(patch_text, name=name, author=author)
    changes = p.apply(gf)
    return gf.text(), changes
