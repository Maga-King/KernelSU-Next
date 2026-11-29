#!/usr/bin/env python3
"""Pass A integrity check.

Prove that each washed CIL is the captured CIL with exactly the failing
assertion statements deleted and nothing else changed: no allow, allowxperm,
type, attribute, class, permission, role, user, bool, genfscon, context,
constraint, mlsconstrain or sid statement may differ, and statement order must
be preserved.

Usage: verify_wash.py RAW_DIR WASHED_DIR LEDGER_JSON
"""
import collections
import json
import os
import sys

from hyperos_wash_assertions import INPUT_ORDER


def statements(path, skip_lines=frozenset()):
    """Ordered [(kind, normalised_text)] for every top-level statement."""
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as stream:
        text = stream.read()
    result = []
    i = 0
    n = len(text)
    depth = 0
    start = None
    start_line = 0
    line = 1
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
                start = i
                start_line = line
            depth += 1
            i += 1
            continue
        if ch == ')':
            depth -= 1
            if depth == 0 and start is not None:
                if start_line not in skip_lines:
                    stmt = ' '.join(text[start:i + 1].split())
                    result.append((stmt.lstrip('(').split(None, 1)[0], stmt))
                start = None
            i += 1
            continue
        i += 1
    return result


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    raw_dir, washed_dir, ledger_path = (os.path.abspath(p) for p in sys.argv[1:])
    with open(ledger_path, 'r', encoding='utf-8') as stream:
        ledger = json.load(stream)

    removed = collections.defaultdict(set)
    for entry in ledger['assertions']:
        removed[entry['file']].add(entry['line'])

    problems = []
    total_raw = total_washed = total_removed = 0
    kind_before = collections.Counter()
    kind_after = collections.Counter()

    for rel in INPUT_ORDER:
        raw_path = os.path.join(raw_dir, os.path.relpath(rel, 'raw'))
        washed_path = os.path.join(washed_dir, os.path.relpath(rel, 'raw'))
        raw_stream = statements(raw_path)
        expected = statements(raw_path, removed[rel])
        washed_stream = statements(washed_path)
        total_raw += len(raw_stream)
        total_washed += len(washed_stream)
        total_removed += len(removed[rel])
        for kind, _ in raw_stream:
            kind_before[kind] += 1
        for kind, _ in washed_stream:
            kind_after[kind] += 1

        if expected != washed_stream:
            diffs = 0
            for index, (want, got) in enumerate(zip(expected, washed_stream)):
                if want != got:
                    diffs += 1
                    if diffs <= 3:
                        problems.append('%s: statement %d differs\n  expected %r\n  got      %r'
                                        % (rel, index + 1, want, got))
            if len(expected) != len(washed_stream):
                problems.append('%s: statement count %d != %d'
                                % (rel, len(expected), len(washed_stream)))
            if not diffs and len(expected) == len(washed_stream):
                problems.append('%s: unexplained ordering difference' % rel)

    removed_kinds = {kind: kind_before[kind] - kind_after[kind]
                     for kind in set(kind_before) | set(kind_after)
                     if kind_before[kind] - kind_after[kind]}
    non_assertion_kinds_changed = {kind: delta for kind, delta in removed_kinds.items()
                                   if kind not in ('neverallow', 'neverallowx')}

    report = {
        'files_checked': len(INPUT_ORDER),
        'statements_raw': total_raw,
        'statements_washed': total_washed,
        'assertions_removed': total_removed,
        'removed_by_kind': removed_kinds,
        'non_assertion_statement_deltas': non_assertion_kinds_changed,
        'problems': problems,
    }
    print(json.dumps(report, indent=2))
    return 1 if problems or non_assertion_kinds_changed else 0


if __name__ == '__main__':
    sys.exit(main())
