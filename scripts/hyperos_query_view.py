#!/usr/bin/env python3
"""Pass B: turn the assertion-clean capture into the query view this fork ships.

kernel/feature/static-reference-README.txt records what the OriginOS baseline
removed on purpose: the `system_server` execmem grant, every permissive marker,
and the grants the platform's own neverallow assertions forbid. Pass A removed
the assertions those grants contradict, so what is left here is the query-view
part:

  * drop every `(typepermissive X)` statement, so a query answered from the
    reference does not report AVD_FLAGS_PERMISSIVE for a domain;
  * drop the `process:execmem` permission from the system-service domains, so a
    query about e.g. `system_server` executable memory answers "no" while the
    JIT domains keep theirs.

This is a view, not a copy: the file stays a query reference that the kernel
never loads. Every edit goes into a ledger so the file stays auditable.

Usage: hyperos_query_view.py WASHED_DIR OUT_DIR LEDGER_JSON [--membership DUMP_CIL]
"""
import json
import os
import re
import sys

from hyperos_wash_assertions import INPUT_ORDER, scan_statements

PERMISSIVE = re.compile(r'^\(typepermissive\s+(\S+)\s*\)$')
ALLOW = re.compile(r'^\(allow\s+(\S+)\s+(\S+)\s+\((\S+)\s+\((.*?)\)\)\)$')
TYPEATTRIBUTE = re.compile(r'^\(typeattribute\s+(\S+)\s*\)$')
TYPEATTRIBUTESET = re.compile(r'^\(typeattributeset\s+(\S+)\s+\(([^()]*)\)\)$')

# System-service domains that must not advertise executable memory in the query
# view. App JIT domains are deliberately absent: the detectors run inside
# app_zygote and ordinary apps need execmem for their own JIT.
EXECMEM_EXCLUDED = ('system_server', 'system_server_startup')
EXECMEM_VIEW_ATTRIBUTE = 'hyperos_query_view_execmem'


def collect_attributes(washed_dir):
    names = set()
    for rel in INPUT_ORDER:
        path = os.path.join(washed_dir, os.path.relpath(rel, 'raw'))
        if not os.path.exists(path):
            continue
        with open(path, 'r', encoding='utf-8', errors='surrogateescape') as stream:
            for line in stream:
                match = TYPEATTRIBUTE.match(line.strip())
                if match:
                    names.add(match.group(1))
    return names


def collect_membership(dump_path):
    """Attribute -> member types, from a compiled policydb CIL dump.

    An attribute the compiler never materialised has no membership line; its
    allow rules are inert in this build, so they are left alone.
    """
    members = {}
    with open(dump_path, 'r', encoding='utf-8', errors='surrogateescape') as stream:
        for line in stream:
            match = TYPEATTRIBUTESET.match(line.strip())
            if match:
                members.setdefault(match.group(1), set()).update(match.group(2).split())
    return members


def set_expression(source, excluded):
    inner = source
    for name in excluded:
        inner = '(and %s (not %s))' % (inner, name)
    return inner


def plan_file(rel, source, attributes, state):
    """Return (edits, changes) for one file without touching the filesystem."""
    edits = {}
    changes = []
    statements = scan_statements(source, only_assertions=False)
    with open(source, 'r', encoding='utf-8', errors='surrogateescape') as stream:
        lines = stream.readlines()

    for start_line in sorted(statements):
        end_line = statements[start_line][0]
        statement = ' '.join(''.join(lines[start_line - 1:end_line]).split())

        permissive = PERMISSIVE.match(statement)
        if permissive:
            edits[start_line] = []
            changes.append({'file': rel, 'line': start_line, 'change': 'remove_permissive',
                            'domain': permissive.group(1), 'before': statement,
                            'after': None})
            continue

        allow = ALLOW.match(statement)
        if not allow:
            continue
        source_type, target_type, tclass, perms = allow.groups()
        permission_list = perms.split()
        if tclass != 'process' or 'execmem' not in permission_list:
            continue
        kept = [perm for perm in permission_list if perm != 'execmem']

        if source_type in EXECMEM_EXCLUDED:
            if not kept:
                edits[start_line] = []
            else:
                edits[start_line] = ['(allow %s %s (%s (%s)))'
                                     % (source_type, target_type, tclass, ' '.join(kept))]
            changes.append({'file': rel, 'line': start_line, 'change': 'trim_execmem',
                            'domain': source_type, 'before': statement,
                            'after': edits[start_line][0] if edits[start_line] else None})
            continue

        if source_type not in attributes:
            continue

        members = state['membership'].get(source_type)
        excluded_members = sorted(set(EXECMEM_EXCLUDED) & (members or set()))
        if not excluded_members:
            # Either the attribute has no member among the excluded domains, or
            # the compiler never materialised it, so its rule grants nothing in
            # this build. Either way the statement is left untouched.
            if members is None:
                state['unresolved_attributes'].add(source_type)
            continue

        replacement = []
        if not state['view_attribute_emitted']:
            replacement.append('(typeattribute %s)' % EXECMEM_VIEW_ATTRIBUTE)
            state['view_attribute_emitted'] = True
        replacement.append('(typeattributeset %s %s)'
                           % (EXECMEM_VIEW_ATTRIBUTE,
                              set_expression(source_type, excluded_members)))
        replacement.append('(allow %s %s (%s (%s)))'
                           % (EXECMEM_VIEW_ATTRIBUTE, target_type, tclass,
                              ' '.join(permission_list)))
        edits[start_line] = replacement
        changes.append({'file': rel, 'line': start_line, 'change': 'narrow_execmem',
                        'attribute': source_type, 'excluded': excluded_members,
                        'before': statement,
                        'after': ' '.join(replacement)})
    return edits, changes, statements, lines


def main():
    argv = sys.argv[1:]
    membership_dump = None
    if '--membership' in argv:
        index = argv.index('--membership')
        membership_dump = argv[index + 1]
        del argv[index:index + 2]
    if len(argv) != 3:
        raise SystemExit(__doc__)
    washed_dir, out_dir, ledger_path = (os.path.abspath(p) for p in argv)
    attributes = collect_attributes(washed_dir)
    state = {'view_attribute_emitted': False,
             'membership': collect_membership(membership_dump) if membership_dump else {},
             'unresolved_attributes': set()}

    entries = []
    rewritten = []
    for rel in INPUT_ORDER:
        source = os.path.join(washed_dir, os.path.relpath(rel, 'raw'))
        if not os.path.exists(source):
            continue
        target = os.path.join(out_dir, os.path.relpath(rel, 'raw'))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        edits, changes, statements, lines = plan_file(rel, source, attributes, state)
        if not edits:
            with open(source, 'rb') as src, open(target, 'wb') as dst:
                dst.write(src.read())
            continue
        rewritten.append(rel)
        entries.extend(changes)
        with open(target, 'w', encoding='utf-8', errors='surrogateescape', newline='\n') as stream:
            number = 1
            while number <= len(lines):
                if number in edits:
                    for line in edits[number]:
                        stream.write(line + '\n')
                    number = statements[number][0] + 1
                    continue
                stream.write(lines[number - 1])
                number += 1

    ledger = {
        'record_type': 'query_view_wash',
        'washed_dir': os.path.basename(washed_dir.rstrip(os.sep)),
        'view_dir': os.path.basename(out_dir.rstrip(os.sep)),
        'policy': {
            'permissive_markers_removed': True,
            'execmem_excluded_domains': list(EXECMEM_EXCLUDED),
            'membership_source': os.path.basename(membership_dump) if membership_dump else None,
            'attributes_with_unknown_membership': sorted(state['unresolved_attributes']),
            'view_attribute': EXECMEM_VIEW_ATTRIBUTE if state['view_attribute_emitted'] else None,
        },
        'files_rewritten': rewritten,
        'changes': entries,
    }
    with open(ledger_path, 'w', encoding='utf-8', newline='\n') as stream:
        json.dump(ledger, stream, indent=2, ensure_ascii=False)
        stream.write('\n')

    counts = {}
    for entry in entries:
        counts[entry['change']] = counts.get(entry['change'], 0) + 1
    print(json.dumps({'files_rewritten': len(rewritten), 'changes': counts,
                      'view_attribute': ledger['policy']['view_attribute']}, indent=2))


if __name__ == '__main__':
    main()