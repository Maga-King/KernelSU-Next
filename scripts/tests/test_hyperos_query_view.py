import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))

spec = importlib.util.spec_from_file_location(
    'hyperos_query_view', ROOT / 'scripts/hyperos_query_view.py')
view = importlib.util.module_from_spec(spec)
spec.loader.exec_module(view)

CIL = """(type domain)
(type appdomain)
(typeattribute appdomain)
(typeattributeset appdomain (app untrusted_app))
(type app)
(type untrusted_app)
(type system_server)
(type system_server_startup)
(typepermissive system_server)
(typepermissive app)
(allow appdomain self (process (fork execmem)))
(allow system_server_startup self (process (getattr execmem)))
(allow untrusted_app self (process (execmem)))
(type obj)
(allow app self (process (execmem getattr)))
"""

# Membership as a compiled dump reports it: appdomain holds system_server here,
# so the attribute rule has to be narrowed for the exclusion to take effect.
MEMBERSHIP = """(typeattributeset appdomain (app untrusted_app system_server system_server_startup))
(typeattributeset spare_attribute (app))
"""


def run_view(calf, membership=None):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        washed = root / 'washed/system/etc/selinux'
        washed.mkdir(parents=True)
        (washed / 'plat_sepolicy.cil').write_text(calf)
        ledger = root / 'ledger.json'
        argv = ['view', str(root / 'washed'), str(root / 'view'), str(ledger)]
        if membership is not None:
            dump = root / 'dump.cil'
            dump.write_text(membership)
            argv += ['--membership', str(dump)]
        original = sys.argv
        sys.argv = argv
        try:
            view.main()
        finally:
            sys.argv = original
        return (root / 'view/system/etc/selinux/plat_sepolicy.cil').read_text(), \
            json.loads(ledger.read_text())


class QueryViewTests(unittest.TestCase):
    def test_permissive_markers_are_removed(self):
        text, ledger = run_view(CIL)
        self.assertNotIn('(typepermissive', text)
        removed = [entry for entry in ledger['changes'] if entry['change'] == 'remove_permissive']
        self.assertEqual(sorted(entry['domain'] for entry in removed),
                         ['app', 'system_server'])

    def test_system_service_execmem_is_trimmed_but_other_permissions_kept(self):
        text, ledger = run_view(CIL)
        self.assertIn('(allow system_server_startup self (process (getattr)))', text)
        self.assertNotIn('(allow system_server_startup self (process (getattr execmem)))', text)
        trimmed = [entry for entry in ledger['changes'] if entry['change'] == 'trim_execmem']
        self.assertEqual(len(trimmed), 1)
        self.assertEqual(trimmed[0]['domain'], 'system_server_startup')

    def test_attribute_rule_is_narrowed_when_membership_reaches_an_excluded_domain(self):
        text, ledger = run_view(CIL, MEMBERSHIP)
        self.assertIn('(typeattribute %s)' % view.EXECMEM_VIEW_ATTRIBUTE, text)
        self.assertIn('(and (and appdomain (not system_server)) (not system_server_startup))', text)
        # The narrowed rule must keep every permission the original granted.
        self.assertIn('(allow %s self (process (fork execmem)))' % view.EXECMEM_VIEW_ATTRIBUTE, text)
        narrowed = [entry for entry in ledger['changes'] if entry['change'] == 'narrow_execmem']
        self.assertEqual(len(narrowed), 1)
        self.assertEqual(narrowed[0]['attribute'], 'appdomain')

    def test_attribute_rule_is_left_alone_without_membership_evidence(self):
        text, ledger = run_view(CIL)
        self.assertIn('(allow appdomain self (process (fork execmem)))', text)
        self.assertEqual(ledger['policy']['attributes_with_unknown_membership'], ['appdomain'])
        self.assertIsNone(ledger['policy']['view_attribute'])

    def test_direct_type_allow_keeps_execmem(self):
        text, _ = run_view(CIL)
        self.assertIn('(allow untrusted_app self (process (execmem)))', text)
        self.assertIn('(allow app self (process (execmem getattr)))', text)

    def test_files_without_edits_are_copied_verbatim(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            washed = root / 'washed/system/etc/selinux/mapping'
            washed.mkdir(parents=True)
            (washed / '202404.cil').write_text('(sid kernel)\n')
            argv = ['view', str(root / 'washed'), str(root / 'view'), str(root / 'l.json')]
            original = sys.argv
            sys.argv = argv
            try:
                view.main()
            finally:
                sys.argv = original
            copied = (root / 'view/system/etc/selinux/mapping/202404.cil').read_text()
        self.assertEqual(copied, '(sid kernel)\n')

    def test_membership_parser_reads_flat_member_lists(self):
        with tempfile.TemporaryDirectory() as temp:
            dump = Path(temp) / 'dump.cil'
            dump.write_text(MEMBERSHIP)
            members = view.collect_membership(str(dump))
        self.assertIn('system_server', members['appdomain'])
        self.assertEqual(members['spare_attribute'], {'app'})

    def test_set_expression_nests_one_exclusion_per_domain(self):
        self.assertEqual(view.set_expression('appdomain', ('system_server',)),
                         '(and appdomain (not system_server))')
        self.assertEqual(view.set_expression('appdomain', ('a', 'b')),
                         '(and (and appdomain (not a)) (not b))')


if __name__ == '__main__':
    unittest.main()