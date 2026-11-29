import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))

spec = importlib.util.spec_from_file_location(
    'hyperos_wash_assertions', ROOT / 'scripts/hyperos_wash_assertions.py')
wash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wash)

verify_spec = importlib.util.spec_from_file_location(
    'hyperos_wash_verify', ROOT / 'scripts/hyperos_wash_verify.py')
verify = importlib.util.module_from_spec(verify_spec)
verify_spec.loader.exec_module(verify)

CIL = """(class file (read write))
(classorder (file))
(type dom)
(type obj)
(type obj2)
(allow dom obj (file (read)))
(allow dom obj2 (file (write)))
(neverallow dom obj (file (read)))
(neverallowx dom obj2 (file (ioctl ((range 0x1 0x2)))))
(allow dom obj2 (file (read)))
"""

LOG = """neverallow check failed at raw/system/etc/selinux/test.cil:8
  (neverallow dom obj (file (read)))
    <root>
    allow at raw/system/etc/selinux/test.cil:6
      (allow dom obj (file (read)))

neverallowx check failed at raw/system/etc/selinux/test.cil:9
  (neverallowx dom obj2 (file (ioctl ((range 0x1 0x2)))))
"""


class AssertionScanTests(unittest.TestCase):
    def test_scan_reports_line_spans_for_assertions_only(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'test.cil'
            path.write_text(CIL)
            found = wash.scan_statements(str(path))
        self.assertEqual(sorted(found), [8, 9])
        self.assertTrue(found[8][1].startswith('(neverallow dom obj'))

    def test_multiline_assertion_keeps_its_full_span(self):
        text = '(neverallow dom\n  obj\n  (file (read)))\n(allow dom obj (file (read)))\n'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'test.cil'
            path.write_text(text)
            found = wash.scan_statements(str(path))
        self.assertEqual(found[1][0], 3)

    def test_comment_and_quotes_do_not_break_paren_tracking(self):
        text = '; (neverallow a b (file (read)))\n(allow dom obj (file (read)))\n'
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'test.cil'
            path.write_text(text)
            found = wash.scan_statements(str(path))
        self.assertEqual(found, {})

    def test_parse_log_keeps_counterexample_allow_origins(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'strict.log'
            path.write_text(LOG)
            entries = wash.parse_log(str(path))
        self.assertEqual([e['kind'] for e in entries], ['neverallow', 'neverallowx'])
        self.assertEqual(entries[0]['line'], 8)
        self.assertEqual(entries[0]['allows'][0]['line'], 6)
        self.assertEqual(entries[1]['allows'], [])


class WashRunTests(unittest.TestCase):
    def test_wash_removes_assertions_and_keeps_grants(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            raw = root / 'raw/system/etc/selinux'
            raw.mkdir(parents=True)
            (raw / 'test.cil').write_text(CIL)
            log = root / 'strict.log'
            log.write_text(LOG)
            ledger = root / 'ledger.json'
            out = root / 'washed'
            argv = sys.argv
            sys.argv = ['wash', str(root / 'raw'), str(log), str(out), str(ledger)]
            try:
                wash.main()
            finally:
                sys.argv = argv
            washed = (out / 'system/etc/selinux/test.cil').read_text()
            record = json.loads(ledger.read_text())

        self.assertEqual(record['totals']['assertion_locations_removed'], 2)
        self.assertEqual(record['totals']['grant_statements_modified'], 0)
        self.assertNotIn('(neverallow dom obj', washed)
        self.assertNotIn('(neverallowx dom obj2', washed)
        self.assertIn('(allow dom obj (file (read)))', washed)
        self.assertIn('(allow dom obj2 (file (write)))', washed)
        self.assertEqual(washed.count('; [wash]'), 2)

    def test_wash_classifies_vendor_only_counterexamples(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            raw = root / 'raw/vendor/etc/selinux'
            raw.mkdir(parents=True)
            (raw / 'vendor_sepolicy.cil').write_text(CIL)
            log = root / 'strict.log'
            log.write_text(LOG.replace('raw/system/etc/selinux/test.cil',
                                       'raw/vendor/etc/selinux/vendor_sepolicy.cil'))
            ledger = root / 'ledger.json'
            argv = sys.argv
            sys.argv = ['wash', str(root / 'raw'), str(log), str(root / 'washed'), str(ledger)]
            try:
                wash.main()
            finally:
                sys.argv = argv
            record = json.loads(ledger.read_text())
        self.assertEqual(record['totals']['by_classification'], {'vendor_grant_only': 1,
                                                                 'no_counterexample_listed': 1})

    def test_verbatim_copy_stage_is_skipped_outside_the_known_input_set(self):
        # The wash driver copies only the ten firmware inputs it knows about, so
        # a synthetic file that is not one of them is not expected in the output.
        self.assertEqual(len(wash.INPUT_ORDER), 10)
        self.assertTrue(all(path.startswith('raw/') for path in wash.INPUT_ORDER))


class VerifyTests(unittest.TestCase):
    def test_statement_stream_ignores_comments(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'test.cil'
            path.write_text('; comment (allow a b (file (read)))\n(allow dom obj (file (read)))\n')
            stream = verify.statements(str(path))
        self.assertEqual(stream, [('allow', '(allow dom obj (file (read)))')])

    def test_skip_lines_drops_only_the_listed_statement(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'test.cil'
            path.write_text(CIL)
            stream = verify.statements(str(path), frozenset({8, 9}))
        kinds = [kind for kind, _ in stream]
        self.assertNotIn('neverallow', kinds)
        self.assertNotIn('neverallowx', kinds)
        self.assertEqual(kinds.count('allow'), 3)


if __name__ == '__main__':
    unittest.main()