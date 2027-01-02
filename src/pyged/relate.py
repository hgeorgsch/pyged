# -*- coding: utf-8 -*-
"""
relate - establish relationships in the markdown vault.

Writes both sides of every link directly (no reconciliation
inference needed for its own edits); the integrity module then
validates the whole vault before anything is written.

Usage:
    python3 -m pyged.relate marry VAULT @I1@ @I2@
        Couple two persons; a new family record is created unless
        they are already a couple.

    python3 -m pyged.relate child VAULT @F2942@ @I6481@
        Link a child to a family.

    python3 -m pyged.relate child VAULT @I2488@ @I9999@
        Link a child to a parent: the parent's (single) spouse
        family is used, or a new family record is created.

    --new 'Given /Surname/' creates a missing child as a stub
    with the typed xref; --check MASTER reconciles links against
    the master and prints drift; --dry-run validates and prints
    without writing.

A typo is trivial to correct: everything is text in git - revert
(or edit the few affected pages) and run refresh.
"""

import argparse
import os
import re
import sys

from . import integrity
from . import reconstruct
from .gedcom import yamlged
from . import refresh
from .refresh import rewrite_vault


class RelateError(Exception):
    """Raised when a relationship cannot be established."""
    pass


def _next_xref(records, prefix):
    """Next free numeric id for the prefix; never reuses one."""
    best = 0
    rx = re.compile(r"^@%s(\d+)@$" % prefix)
    for x in records:
        m = rx.match(x)
        if m:
            best = max(best, int(m.group(1)))
    return "@%s%d@" % (prefix, best + 1)


def _stub_person(xref, name):
    """INDI record with a NAME (plus GIVN/SURN when parseable)."""
    m = re.fullmatch(r"(.*?) */(.*)/ ?(.*)", name.strip())
    if m:
        val = " ".join(p for p in (m.group(1).strip(),
                                   "/" + m.group(2).strip() + "/",
                                   m.group(3).strip()) if p)
        kids = [["GIVN", m.group(1).strip(), []],
                ["SURN", m.group(2).strip(), []]]
        return ["INDI", xref, [["NAME", val, kids]]]
    return ["INDI", xref, [["NAME", name.strip(), []]]]


def _require_person(records, x):
    if x not in records:
        raise RelateError("no person %s" % x)
    if records[x][0] != "INDI":
        raise RelateError("%s is not a person" % x)


def _do_marry(records, a, b, report):
    _require_person(records, a)
    _require_person(records, b)
    vf = integrity.family_links(records)
    for f, d in vf.items():
        if (a in d["HUSB"] + d["WIFE"]) and (b in d["HUSB"] + d["WIFE"]):
            report.append(("fixed", "%s and %s are already a couple "
                           "in %s; nothing to do" % (a, b, f)))
            return
    role_a = integrity._role_of(records, a)
    role_b = integrity._role_of(records, b)
    if role_a == role_b:
        raise RelateError("both %s and %s map to the %s role; a "
                          "couple needs one HUSB and one WIFE"
                          % (a, b, role_a))
    fx = _next_xref(records, "F")
    couple = sorted([[role_a, a, []], [role_b, b, []]],
                    key=lambda n: 0 if n[0] == "HUSB" else 1)
    records[fx] = ["FAM", fx, couple]
    for p in (a, b):
        integrity._insert_child(records[p],
                                integrity._new_node("FAMS", fx),
                                ("FAMS",))
    report.append(("fixed", "%s: new family, %s %s + %s %s"
                   % (fx, role_a, a, role_b, b)))


def _family_for_parent(records, p, report):
    """The parent's single spouse family; create one if none."""
    pl = integrity.person_links(records)
    fams = pl.get(p, {}).get("FAMS", [])
    if len(fams) > 1:
        raise RelateError("%s has %d families (%s); give the family "
                          "xref explicitly"
                          % (p, len(fams), ", ".join(fams)))
    if fams:
        return fams[0]
    role = integrity._role_of(records, p)
    fx = _next_xref(records, "F")
    records[fx] = ["FAM", fx, [[role, p, []]]]
    integrity._insert_child(records[p],
                            integrity._new_node("FAMS", fx), ("FAMS",))
    report.append(("fixed", "%s: new family for %s (%s)"
                   % (fx, p, role)))
    return fx


def _do_child(records, target, c, new_name, report):
    if c in records:
        if records[c][0] != "INDI":
            raise RelateError("%s is not a person" % c)
    elif new_name:
        records[c] = _stub_person(c, new_name)
        report.append(("fixed", "%s: new person stub, name %r"
                       % (c, new_name)))
    else:
        raise RelateError("no person %s; create one with "
                          "--new 'Given /Surname/'" % c)
    if target in records and records[target][0] == "FAM":
        fx = target
    elif target in records and records[target][0] == "INDI":
        fx = _family_for_parent(records, target, report)
    else:
        raise RelateError("no family or person %s" % target)
    if c in integrity.family_links(records).get(fx, {}).get("CHIL", []):
        report.append(("fixed", "%s is already a child in %s; "
                       "nothing to do" % (c, fx)))
        return
    integrity._insert_child(records[fx], integrity._new_node("CHIL", c),
                             ("CHIL",))
    integrity._insert_child(records[c], integrity._new_node("FAMC", fx),
                             ("FAMC",), ("FAMS",))
    report.append(("fixed", "%s: added child %s" % (fx, c)))


def main(argv=None):
    """CLI: establish or remove relationships (CLI subcommands)."""
    ap = argparse.ArgumentParser(
        description="Establish relationships in the markdown vault.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pm = sub.add_parser("marry", help="couple two persons "
                         "(new or existing family)")
    pm.add_argument("vault")
    pm.add_argument("a", metavar="@A@")
    pm.add_argument("b", metavar="@B@")
    pc = sub.add_parser("child", help="link a child to a family "
                         "or a parent")
    pc.add_argument("vault")
    pc.add_argument("target", metavar="@F@|@P@")
    pc.add_argument("child", metavar="@C@")
    pc.add_argument("--new", metavar="NAME", default=None,
                    help="create a missing child as a stub with "
                         "this name")
    for p in (pm, pc):
        p.add_argument("--check", metavar="MASTER", default=None,
                       help="reconcile links against this GEDCOM and "
                            "print drift")
        p.add_argument("--dry-run", action="store_true",
                       help="validate and print, write nothing")
    args = ap.parse_args(argv)

    copies = {}
    head, records = reconstruct.load_vault(args.vault, copies)
    report = []
    try:
        if args.cmd == "marry":
            _do_marry(records, args.a, args.b, report)
        else:
            _do_child(records, args.target, args.child, args.new,
                      report)
    except (RelateError, integrity.ConflictError) as e:
        print("error: %s; nothing written" % e, file=sys.stderr)
        return 1

    master = None
    if args.check:
        with open(args.check, encoding="utf-8", newline="") as f:
            _, master = yamlged.parse_gedcom(f.read())
    try:
        report += refresh.note_consensus(records, copies, master,
                                         args.vault)
        _, rep = integrity.reconcile(records, master)
    except integrity.ConflictError as e:
        print("Conflict - nothing written:", file=sys.stderr)
        for line in e.report:
            print(line, file=sys.stderr)
        return 1
    report += rep
    for kind, msg in report:
        print("%s: %s" % (kind, msg))

    if args.dry_run:
        print("dry run - nothing written")
        return 0
    rewrite_vault(head, records, args.vault, master, args.check)
    return 0


if __name__ == "__main__":
    sys.exit(main())
