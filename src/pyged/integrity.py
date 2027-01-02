# -*- coding: utf-8 -*-
"""
integrity - referential integrity for INDI<->FAM links.

Invariant: every INDI-FAM link is two-sided (FAMC<->CHIL,
FAMS<->HUSB/WIFE) and no pointer dangles.  One-sided links are
errors, full stop (decision 2027-01-01).

reconcile() reconciles the vault's link sets against the master
GEDCOM as the last-known-consistent base:

- link present on one vault side only, absent in master
  -> establishment: generate the inverse side.
- link present in master, missing on one vault side
  -> removal made on that side: propagate it to the other side.
- link identical to a one-sided state in master
  -> inherited master error: reported (with --repair-links the
  inverse side is established instead).
- record present in master, deleted in the vault
  -> all references to it are cleaned up.
- dangling pointers (target record in neither vault nor master)
  -> conflict, nothing written.
- role conflicts (no SEX for a spouse placement, occupied role,
  two HUSB/WIFE) -> conflict, nothing written.

The three-way base makes link-existence edits unambiguous; the
only genuine conflicts are role assignments.  A second FAMC is
allowed with a warning (adoption).  Generated tags are placed
deterministically (after the last same-kind tag, FAMC before
FAMS, HUSB before WIFE, else appended).

reconcile() mutates the records in place and returns a report:
a list of (kind, message) pairs with kind in fixed/warning/error.
ConflictError carries .report with human-readable lines.

Without a master base, reconcile() reports one-sided links
(cannot disambiguate establishment from removal) and still
checks structure, but changes nothing.
"""

LINK_TAGS = ("HUSB", "WIFE", "CHIL", "FAMC", "FAMS")


class ConflictError(Exception):
    """Reconciliation conflict; .report holds report lines."""

    def __init__(self, report):
        Exception.__init__(self, "\n".join(report))
        self.report = report


def person_links(records):
    """{xref: {"FAMC": [...], "FAMS": [...]}} for INDI records."""
    out = {}
    for x, rec in records.items():
        if rec[0] != "INDI":
            continue
        d = {"FAMC": [], "FAMS": []}
        for n in rec[2]:
            if n[0] in d:
                d[n[0]].append(n[1].strip())
        out[x] = d
    return out


def family_links(records):
    """{xref: {"HUSB": [...], "WIFE": [...], "CHIL": [...]}}."""
    out = {}
    for x, rec in records.items():
        if rec[0] != "FAM":
            continue
        d = {"HUSB": [], "WIFE": [], "CHIL": []}
        for n in rec[2]:
            if n[0] in d:
                d[n[0]].append(n[1].strip())
        out[x] = d
    return out


def _remove_links(rec, tags, value):
    """Remove child link nodes with tag in tags and value.

    Returns how many were removed.
    """
    before = len(rec[2])
    rec[2] = [n for n in rec[2]
              if not (n[0] in tags and n[1].strip() == value)]
    return before - len(rec[2])


def _insert_child(rec, node, after, before=()):
    """Insert node deterministically: after the last child whose
    tag is in after; else before the first child whose tag is in
    before; else append at the end."""
    idx = None
    for i, n in enumerate(rec[2]):
        if n[0] in after:
            idx = i
    if idx is None and before:
        for i, n in enumerate(rec[2]):
            if n[0] in before:
                idx = i - 1
                break
    if idx is None:
        rec[2].append(node)
    else:
        rec[2].insert(idx + 1, node)


def _new_node(tag, value):
    return [tag, value, []]


def _role_of(records, a):
    """HUSB/WIFE from the person's SEX; conflict if no SEX."""
    for n in records[a][2]:
        if n[0] == "SEX":
            v = n[1].strip().upper()
            if v == "M":
                return "HUSB"
            if v == "F":
                return "WIFE"
            break
    raise ConflictError(
        ["cannot place %s in a family: no SEX (set SEX, or make "
         "the link on the family side instead)" % a])


def _pairs(vp, vf):
    """All (person, kind, family) pairs mentioned on either side."""
    pairs = set()
    for a, d in vp.items():
        for f in d["FAMC"]:
            pairs.add((a, "FAMC", f))
        for f in d["FAMS"]:
            pairs.add((a, "FAMS", f))
    for f, d in vf.items():
        for a in d["HUSB"] + d["WIFE"]:
            pairs.add((a, "FAMS", f))
        for a in d["CHIL"]:
            pairs.add((a, "FAMC", f))
    return pairs


def _family_side(fl, f, a, kind):
    d = fl.get(f)
    if not d:
        return False
    if kind == "FAMC":
        return a in d["CHIL"]
    return a in d["HUSB"] or a in d["WIFE"]


def _establish_family_side(records, a, kind, f, report):
    """Person side has the link; generate the family side."""
    if kind == "FAMC":
        _insert_child(records[f], _new_node("CHIL", a), ("CHIL",))
        report.append(("fixed", "%s: added CHIL %s (link established)"
                       % (f, a)))
        return
    role = _role_of(records, a)
    taken = [n[1].strip() for n in records[f][2] if n[0] == role]
    if taken:
        raise ConflictError(
            ["role conflict: %s already has %s %s; cannot add %s"
             % (f, role, taken[0], a)])
    if role == "HUSB":
        _insert_child(records[f], _new_node("HUSB", a),
                      ("HUSB",), ("WIFE",))
    else:
        _insert_child(records[f], _new_node("WIFE", a),
                      ("HUSB", "WIFE"))
    report.append(("fixed", "%s: added %s %s (link established)"
                   % (f, role, a)))


def _establish_person_side(records, a, kind, f, report):
    """Family side has the link; generate the person side."""
    if kind == "FAMC":
        if any(n[0] == "FAMC" for n in records[a][2]):
            report.append(("warning", "%s: second FAMC (%s) - "
                           "adoption?  allowed" % (a, f)))
        _insert_child(records[a], _new_node("FAMC", f),
                      ("FAMC",), ("FAMS",))
    else:
        _insert_child(records[a], _new_node("FAMS", f), ("FAMS",))
    report.append(("fixed", "%s: added %s %s (link established)"
                   % (a, kind, f)))


def reconcile(records, master=None, repair=False):
    """Reconcile INDI<->FAM links in the vault against the master.

    Mutates records in place and returns the report as a list of
    (kind, message) pairs.  Raises ConflictError on conflicts, in
    which case nothing must be written.
    """
    report = []

    def fixed(msg):
        """Record a message as a completed fix."""
        report.append(("fixed", msg))

    def warning(msg):
        """Record a message as a warning."""
        report.append(("warning", msg))

    def error(msg):
        """Record a message as a blocking error."""
        report.append(("error", msg))

    # -- deleted records: clean up references -------------------
    if master is not None:
        for x in sorted(master):
            if x in records:
                continue
            if master[x][0] == "INDI":
                for f, frec in sorted(records.items()):
                    if frec[0] == "FAM":
                        n = _remove_links(frec,
                                          ("HUSB", "WIFE", "CHIL"), x)
                        if n:
                            fixed("%s deleted; removed %d "
                                  "reference(s) from %s" % (x, n, f))
            elif master[x][0] == "FAM":
                for a, arec in sorted(records.items()):
                    if arec[0] == "INDI":
                        n = _remove_links(arec, ("FAMC", "FAMS"), x)
                        if n:
                            fixed("%s deleted; removed %d "
                                  "reference(s) from %s" % (x, n, a))

    # -- dangling pointers and type mismatches -------------------
    vp, vf = person_links(records), family_links(records)
    dangling = []
    for a, d in vp.items():
        for kind in ("FAMC", "FAMS"):
            for f in d[kind]:
                if f not in records:
                    dangling.append("%s %s -> %s (no such record)"
                                    % (a, kind, f))
                elif records[f][0] != "FAM":
                    dangling.append("%s %s -> %s (not a FAM record)"
                                    % (a, kind, f))
    for f, d in vf.items():
        for role in ("HUSB", "WIFE", "CHIL"):
            for a in d[role]:
                if a not in records:
                    dangling.append("%s %s -> %s (no such record)"
                                    % (f, role, a))
                elif records[a][0] != "INDI":
                    dangling.append("%s %s -> %s (not an INDI record)"
                                    % (f, role, a))
    if dangling:
        raise ConflictError(
            ["dangling or mistyped pointer(s); nothing written:"]
            + ["  " + x for x in sorted(dangling)])

    # -- duplicate link nodes: keep the first, report ------------
    for x, rec in records.items():
        seen = set()
        out = []
        removed = 0
        for n in rec[2]:
            if n[0] in LINK_TAGS:
                k = (n[0], n[1].strip())
                if k in seen:
                    removed += 1
                    continue
                seen.add(k)
            out.append(n)
        if removed:
            rec[2][:] = out
            fixed("%s: removed %d duplicate link(s)" % (x, removed))

    # -- link reconciliation -------------------------------------
    mp, mf = (person_links(master), family_links(master)) \
        if master is not None else ({}, {})
    for a, kind, f in sorted(_pairs(vp, vf)):
        v_p = f in vp.get(a, {}).get(kind, ())
        v_f = _family_side(vf, f, a, kind)
        if v_p and v_f:
            continue
        if master is None:
            # no base: cannot disambiguate establishment from
            # removal; report only
            if v_p:
                error("one-sided link (no master to reconcile "
                      "against): %s %s -> %s" % (a, kind, f))
            else:
                error("one-sided link (no master to reconcile "
                      "against): %s lists %s, %s has no %s"
                      % (f, a, a, kind))
            continue
        m_p = f in mp.get(a, {}).get(kind, ())
        m_f = _family_side(mf, f, a, kind)
        if v_p and not v_f:
            if m_f:
                # removal was made on the family side: propagate
                _remove_links(records[a], (kind,), f)
                fixed("%s: removed %s %s (removed on the family "
                      "side)" % (a, kind, f))
            elif m_p:
                # inherited one-sided state (master error)
                if repair:
                    _establish_family_side(records, a, kind, f,
                                           report)
                else:
                    error("one-sided link inherited from master: "
                          "%s has %s %s but %s does not list %s "
                          "(--repair-links establishes the "
                          "inverse)" % (a, kind, f, f, a))
            else:
                _establish_family_side(records, a, kind, f, report)
        elif v_f and not v_p:
            if m_p:
                # removal was made on the person side: propagate
                tags = ("CHIL",) if kind == "FAMC" \
                    else ("HUSB", "WIFE")
                _remove_links(records[f], tags, a)
                fixed("%s: removed reference to %s (removed on the "
                      "person side)" % (f, a))
            elif m_f:
                if repair:
                    _establish_person_side(records, a, kind, f,
                                           report)
                else:
                    error("one-sided link inherited from master: "
                          "%s lists %s but %s has no %s "
                          "(--repair-links establishes the "
                          "inverse)" % (f, a, a, kind))
            else:
                _establish_person_side(records, a, kind, f, report)

    # -- structural checks ---------------------------------------
    for f, d in family_links(records).items():
        for role in ("HUSB", "WIFE"):
            if len(d[role]) > 1:
                raise ConflictError(
                    ["%s has %d %s records (%s); only one is "
                     "allowed - nothing written"
                     % (f, len(d[role]), role, ", ".join(d[role]))])
    for a, d in person_links(records).items():
        if len(d["FAMC"]) > 1:
            warning("%s has %d parent families (%s) - adoption?"
                    % (a, len(d["FAMC"]), ", ".join(d["FAMC"])))

    return records, report
