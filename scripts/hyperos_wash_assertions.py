#!/usr/bin/env python3
"""Pass A of the madrid reference wash (kernel/feature/references/hyperos-madrid-20261129-wash.json).

Derive, from a secilc run with neverallow checking enabled, the set of assertion
statements the captured OEM input set does not satisfy, and write a washed copy
of the same ten CIL inputs with exactly those statements removed. No allow,
allowxperm, type, attribute, class, permission, role, user, bool, genfscon or
context statement is touched: the wash does not change what the kernel would
enforce, only which build-time assertions this OEM build honours.

Usage: hyperos_wash_assertions.py RAW_DIR STRICT_LOG OUT_DIR LEDGER_JSON
"""
import collections
import json
import os
import re
import sys

ASSERT_START = re.compile(r'^\((neverallow|neverallowx)\s')
FAIL = re.compile(r'^(neverallow|neverallowx) check failed at (.+?):(\d+)(?: from (.+):(\d+))?$')
ALLOW = re.compile(r'^    allow(?:xperm)? at (.+?):(\d+)(?: from (.+):(\d+))?$')

# The ten CIL inputs firmware init hands to secilc on this build, in argv order.
INPUT_ORDER = [
    'raw/system/etc/selinux/plat_sepolicy.cil',
    'raw/system/etc/selinux/mapping/202404.cil',
    'raw/system/etc/selinux/mapping/202404.compat.cil',
    'raw/system_ext/etc/selinux/system_ext_sepolicy.cil',
    'raw/system_ext/etc/selinux/mapping/202404.cil',
    'raw/system_ext/etc/selinux/mapping/202404.compat.cil',
    'raw/product/etc/selinux/product_sepolicy.cil',
    'raw/product/etc/selinux/mapping/202404.cil',
    'raw/vendor/etc/selinux/plat_pub_versioned.cil',
    'raw/vendor/etc/selinux/vendor_sepolicy.cil',
]


def scan_statements(path, only_assertions=True):
    """Return {start_line: (end_line, text)} for top-level statements."""
    out = {}
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as stream:
        text = stream.read()
    line = 1
    i = 0
    n = len(text)
    start = None
    start_line = 0
    depth = 0
    in_quote = False
    in_comment = False
    while i < n:
        ch = text[i]
        if ch == '\n':
            line += 1
            in_comment = False
            i += 1
            continue
        if in_comment:
            i += 1
            continue
        if in_quote:
            if ch == '\\':
                i += 2
                continue
            if ch == '"':
                in_quote = False
            i += 1
            continue
        if ch == ';':
            in_comment = True
            i += 1
            continue
        if ch == '"':
            in_quote = True
            i += 1
            continue
        if ch == '(':
            if depth == 0:
                start = (i if ASSERT_START.match(text[i:i + 16]) else None) if only_assertions else i
                start_line = line
            depth += 1
            i += 1
            continue
        if ch == ')':
            depth -= 1
            if depth == 0 and start is not None:
                out[start_line] = (line, text[start:i + 1])
                start = None
            i += 1
            continue
        i += 1
    return out


def parse_log(path):
    """Parse the assertion section of a secilc log or compiler output."""
    entries = []
    current = None
    pending_allow = None
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as stream:
        for raw in stream:
            line = raw.rstrip('\n')
            match = FAIL.match(line)
            if match:
                current = {'kind': match.group(1), 'file': match.group(2),
                           'line': int(match.group(3)), 'from': None,
                           'stmt': '', 'allows': []}
                if match.group(4):
                    current['from'] = '%s:%s' % (match.group(4), match.group(5))
                entries.append(current)
                pending_allow = None
                continue
            if current is None:
                continue
            stripped = line.strip()
            if not stripped or line.startswith('    <root>'):
                continue
            match = ALLOW.match(line)
            if match:
                pending_allow = {'file': match.group(1), 'line': int(match.group(2)),
                                 'from': None, 'stmt': ''}
                if match.group(3):
                    pending_allow['from'] = '%s:%s' % (match.group(3), match.group(4))
                current['allows'].append(pending_allow)
                continue
            if stripped.startswith('('):
                if pending_allow is not None:
                    pending_allow['stmt'] += stripped
                else:
                    current['stmt'] += stripped
    return entries


def main():
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    raw_dir, log_path, out_dir, ledger_path = (os.path.abspath(p) for p in sys.argv[1:])
    entries = parse_log(log_path)

    by_file = collections.defaultdict(set)
    for entry in entries:
        by_file[entry['file']].add(entry['line'])

    statements = {}
    missing = []
    for rel in by_file:
        source = os.path.join(raw_dir, os.path.relpath(rel, 'raw'))
        statements[rel] = scan_statements(source)
        for line in by_file[rel]:
            if line not in statements[rel]:
                missing.append('%s:%d' % (rel, line))

    allow_origin = collections.defaultdict(set)
    trim_rules = set()
    for entry in entries:
        key = (entry['file'], entry['line'])
        for allow in entry['allows']:
            allow_origin[key].add(allow['file'])
            trim_rules.add((allow['file'], allow['line'],
                            ' '.join(allow['stmt'].split()) or '(attribute expansion)'))

    kind_counts = collections.Counter()
    classification = collections.Counter()
    detail = []
    washed_files = {}
    os.makedirs(out_dir, exist_ok=True)

    for rel in sorted(by_file):
        source = os.path.join(raw_dir, os.path.relpath(rel, 'raw'))
        target = os.path.join(out_dir, os.path.relpath(rel, 'raw'))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        removals = {line: statements[rel][line] for line in by_file[rel]
                    if line in statements[rel]}
        with open(source, 'r', encoding='utf-8', errors='surrogateescape') as stream:
            lines = stream.readlines()
        written = 0
        with open(target, 'w', encoding='utf-8', errors='surrogateescape', newline='\n') as stream:
            number = 1
            while number <= len(lines):
                if number in removals:
                    end, stmt = removals[number]
                    kind = stmt.lstrip('(').split(None, 1)[0]
                    kind_counts[kind] += 1
                    origins = allow_origin[(rel, number)]
                    if not origins:
                        cls = 'no_counterexample_listed'
                    elif origins - {'raw/vendor/etc/selinux/vendor_sepolicy.cil',
                                    'raw/vendor/etc/selinux/plat_pub_versioned.cil'}:
                        cls = 'platform_or_product_grant_also_matches'
                    else:
                        cls = 'vendor_grant_only'
                    classification[cls] += 1
                    detail.append({'id': '%04d' % (len(detail) + 1), 'file': rel,
                                   'line': number, 'kind': kind,
                                   'statement': ' '.join(stmt.split())[:800],
                                   'counterexample_allow_files': sorted(origins),
                                   'classification': cls})
                    stream.write('; [wash] assertion %04d removed (%s at %s:%d); see '
                                 'hyperos-madrid-20261129-wash.json\n'
                                 % (len(detail), kind, os.path.basename(rel), number))
                    number = end + 1
                    continue
                stream.write(lines[number - 1])
                number += 1
        washed_files[rel] = {'assertions_removed': len(removals),
                             'washed_path': os.path.relpath(target, out_dir)}
        written += len(removals)

    # The washed set must stay a complete, self-contained build input: copy the
    # selected files that carried no failing assertion verbatim.
    for rel in INPUT_ORDER:
        target = os.path.join(out_dir, os.path.relpath(rel, 'raw'))
        if rel in washed_files:
            continue
        source = os.path.join(raw_dir, os.path.relpath(rel, 'raw'))
        if not os.path.exists(source):
            # Only a partial input set (a synthetic or reduced capture) reaches
            # this branch; the firmware's ten files are all present on a full run.
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(source, 'rb') as src, open(target, 'wb') as dst:
            dst.write(src.read())
        washed_files[rel] = {'assertions_removed': 0, 'washed_path': os.path.relpath(target, out_dir)}

    ledger = {
        'record_type': 'neverallow_assertion_wash',
        'raw_dir': raw_dir,
        'strict_log': os.path.basename(log_path),
        'washed_root': os.path.basename(out_dir),
        'washed_files': washed_files,
        'totals': {
            'assertion_locations_removed': len(detail),
            'by_kind': dict(kind_counts),
            'by_classification': dict(classification),
            'files_rewritten': len(by_file),
            'grant_statements_modified': 0,
            'unresolved_locations': missing,
            'distinct_allow_rules_a_grant_side_wash_would_have_to_trim': len(trim_rules),
            'counterexample_allow_references': sum(len(e['allows']) for e in entries),
        },
        'assertions': detail,
    }
    with open(ledger_path, 'w', encoding='utf-8', newline='\n') as stream:
        json.dump(ledger, stream, indent=2, ensure_ascii=False)
        stream.write('\n')
    print(json.dumps(ledger['totals'], indent=2))


if __name__ == '__main__':
    main()
