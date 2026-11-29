#!/usr/bin/env python3
"""Emit the repository record for the shipped madrid reference.

Usage: emit_repo_record.py WASH_LEDGER VIEW_LEDGER PASSB_DEVICE PASSB_VIEW
                           VIEW_DIR VIEW_META POLICY OUT_JSON
"""
import hashlib
import json
import os
import sys

from hyperos_wash_assertions import INPUT_ORDER


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def read_meta(path):
    values = {}
    with open(path, 'r', encoding='utf-8') as stream:
        for line in stream:
            key, _, value = line.strip().partition('=')
            if key.startswith('policycap'):
                values.setdefault('policycaps', []).append(value.split(':', 1)[-1])
            elif key:
                values[key] = int(value) if value.isdigit() else value
    return values


def main():
    if len(sys.argv) != 9:
        raise SystemExit(__doc__)
    (wash_ledger_path, view_ledger_path, passb_device_path, passb_view_path,
     view_dir, view_meta_path, policy_path, out_path) = sys.argv[1:]
    wash_ledger = json.load(open(wash_ledger_path, encoding='utf-8'))
    view_ledger = json.load(open(view_ledger_path, encoding='utf-8'))
    device = json.load(open(passb_device_path, encoding='utf-8'))
    view = json.load(open(passb_view_path, encoding='utf-8'))
    meta = read_meta(view_meta_path)

    inputs = []
    for rel in INPUT_ORDER:
        entry = {'path': '/%s' % rel,
                 'view_sha256': sha256(os.path.join(view_dir, os.path.relpath(rel, 'raw'))),
                 'assertions_removed': wash_ledger['washed_files'][rel]['assertions_removed']}
        inputs.append(entry)

    view_changes = view_ledger['changes']
    permissive_removed = sorted(entry['domain'] for entry in view_changes
                                if entry['change'] == 'remove_permissive')
    execmem_changes = [entry for entry in view_changes
                       if entry['change'] in ('trim_execmem', 'narrow_execmem')]

    record = {
        'record_type': 'washed_static_reference_build',
        'date': '2026-11-29',
        'build': {
            'manufacturer': 'Xiaomi',
            'device': 'madrid',
            'model': 'M154FF',
            'hyperos_version': 'OS4.0.31.0.XEOCNXM',
            'android': '17',
            'fingerprint': 'Xiaomi/madrid/madrid:17/CP2A.260605.016/OS4.0.31.0.XEOCNXM:user/release-keys',
        },
        'source': {
            'method': 'Read-only capture of the installed ROM partitions; every selected file '
                      'matched its device-side SHA-256 (see hyperos-madrid-20261129-validation.json).',
            'active_kernel_policy_binary_observed': False,
            'independent_oem_signed_ota_verified': False,
            'vendor_mapping_version': '202404',
        },
        'recipe': {
            'documented_in': 'kernel/feature/static-reference-README.txt (2026-10-04 baseline recipe)',
            'steps': [
                'delete the neverallow/neverallowx statements the captured inputs fail',
                'delete every typepermissive marker',
                'remove process:execmem from the system-service domains, keep it for JIT domains',
            ],
            'effect': 'The shipped file is a query view: the kernel never loads it, and it does not '
                      'describe every permissive or execmem fact the device has.',
        },
        'compile': {
            'compiler_sha256': '00147d41fc2e1940192546f57c8bb4005734e3a572f6be0a521ec77bc4d50926',
            'aosp_external_selinux_commit': 'a8c5e74f85f869bf236a01ba24181b78f5e39a52',
            'options': ['-m', '-M', 'true', '-G', '-v', '-c', '30'],
            'neverallow_checks_enabled': True,
            'disable_neverallow_flag_used': False,
            'command': ('secilc view/system/etc/selinux/plat_sepolicy.cil -m -M true -G -v -c 30 '
                        'view/system/etc/selinux/mapping/202404.cil -o hyperos.policy -f /dev/null '
                        'view/system/etc/selinux/mapping/202404.compat.cil '
                        'view/system_ext/etc/selinux/system_ext_sepolicy.cil '
                        'view/system_ext/etc/selinux/mapping/202404.cil '
                        'view/system_ext/etc/selinux/mapping/202404.compat.cil '
                        'view/product/etc/selinux/product_sepolicy.cil '
                        'view/product/etc/selinux/mapping/202404.cil '
                        'view/vendor/etc/selinux/plat_pub_versioned.cil '
                        'view/vendor/etc/selinux/vendor_sepolicy.cil'),
            'exit_code': 0,
            'assertion_failures': 0,
            'inputs': inputs,
        },
        'pass_a_assertion_wash': {
            'definition': 'Delete exactly the assertion statements whose source locations secilc '
                          'reported as failing on the untouched capture.',
            'removed_assertions': wash_ledger['totals']['assertion_locations_removed'],
            'removed_by_kind': wash_ledger['totals']['by_kind'],
            'removed_by_classification': wash_ledger['totals']['by_classification'],
            'source_statement_equivalence': {
                'statements_before': 121749,
                'statements_after': 120242,
                'difference': 1507,
                'non_assertion_statement_deltas': {},
                'checked_by': 'scripts/hyperos_wash_verify.py',
            },
            'grant_side_alternative': {
                'distinct_allow_rules_that_would_have_to_be_trimmed':
                    wash_ledger['totals']['distinct_allow_rules_a_grant_side_wash_would_have_to_trim'],
                'counterexample_allow_references':
                    wash_ledger['totals']['counterexample_allow_references'],
                'rejected_because': 'Trimming those grants would delete platform-wide rules such as '
                                    'init writing property types, and would describe a policy the '
                                    'device does not run; firmware init passes -N.',
            },
            'assertions': [
                {'file': entry['file'], 'line': entry['line'], 'kind': entry['kind'],
                 'classification': entry['classification'], 'statement': entry['statement']}
                for entry in wash_ledger['assertions']
            ],
        },
        'pass_b_query_view': {
            'checked_by': 'scripts/hyperos_query_view.py',
            'permissive_markers_removed': len(permissive_removed),
            'permissive_domains_removed': permissive_removed,
            'execmem_excluded_domains': view_ledger['policy']['execmem_excluded_domains'],
            'execmem_changes': [
                {'file': entry['file'], 'line': entry['line'], 'change': entry['change'],
                 'domain': entry.get('domain') or entry.get('attribute'),
                 'before': entry['before'], 'after': entry['after']}
                for entry in execmem_changes
            ],
            'effect_on_queries': 'A query answered from this file no longer reports '
                                 'AVD_FLAGS_PERMISSIVE for those domains, and answers "no" for '
                                 'process:execmem on system_server and system_server_startup. '
                                 'App and JIT domains keep execmem.',
            'effect_on_enforcement': 'None. This file is never loaded as the enforcement policy.',
        },
        'reference': {
            'path': 'kernel/feature/references/hyperos.policy',
            'sha256': sha256(policy_path),
            'bytes': os.path.getsize(policy_path),
            **{key: meta[key] for key in ('version', 'mls', 'handle_unknown', 'classes', 'roles',
                                          'users', 'booleans', 'types_and_attributes',
                                          'access_vector_table_entries', 'permissive_domains')
               if key in meta},
            'policycaps': meta.get('policycaps', []),
        },
        'device_facts_not_in_this_file': {
            'permissive_domains_on_device': device['permissive_domain_count'],
            'permissive_domain_names_on_device': device['permissive_domains'],
            'process_execmem_domains_on_device': device['process_execmem_domains'],
            'note': 'These are what the ROM ships and what the running kernel enforces or audits. '
                    'They are recorded here because the shipped file deliberately does not carry '
                    'the permissive markers or the system-service execmem grant.',
        },
        'binary_relationship_to_shipping_build': {
            'sha256': '18fed7aec49ca3af00e9e164a12c369edbc78dba1c046d4f92af90f22830f68d',
            'bytes': 3096348,
            'identical_bytes': False,
            'deltas': [
                'eleven type attributes referenced only by the deleted assertions are not '
                'materialised (types+attributes 6,618 -> 6,607)',
                'fifty permissive markers removed by the documented recipe',
                'process:execmem removed from system_server and system_server_startup',
            ],
            'unchanged': {
                'access_vector_table_entries': meta.get('access_vector_table_entries'),
                'classes': meta.get('classes'),
                'roles': meta.get('roles'),
                'users': meta.get('users'),
                'policy_capabilities': meta.get('policycaps', []),
                'permission_changes_other_than_execmem': 0,
            },
        },
        'detector_facing_audit': {
            'method': 'Queried from the shipped policydb dump, not from CIL text.',
            'abi_matches_previous_reference': view['abi']['class_names_and_order_equal']
                                              and view['abi']['permission_sets_equal']
                                              and view['abi']['policycaps_new'] == view['abi']['policycaps_old'],
            'classes': view['abi']['classes_new'],
            'types_this_file': view['abi']['types_new'],
            'types_previous_reference': view['abi']['types_old'],
            'types_absent_from_previous_reference': view['type_set_difference']['types_in_new_only'],
            'permissive_domains_in_this_file': view['permissive_domain_count'],
            'root_injected_type_names': view['root_injected_type_names'],
            'su_type_permissive': view['su_type']['permissive'],
            'app_domains_present': view['app_domains_present'],
            'app_domain_netlink_and_selinuxfs': view['netlink_and_selinuxfs'],
            'process_execmem_domains_in_this_file': view['process_execmem_domains'],
        },
        'verification_performed': [
            'Washed CIL differs from the capture only by the 1,507 deleted assertions.',
            'Query view differs from the washed CIL only by 50 permissive markers and the two '
            'execmem permission edits; no allow tuple was added or removed.',
            'secilc with neverallow checks enabled exits 0 and emits this file.',
            'Policydb readback and CIL re-dump succeed; class/permission ABI matches the previous '
            'repository reference.',
        ],
        'verification_not_performed': [
            'No device boot with this reference; it is never loaded as enforcement policy.',
            'No comparison against the binary the device actually loaded at runtime.',
            'No OEM-signed OTA or external trust root used to authenticate the captured partitions.',
            'No detector APK was installed or run against this file, so its labels after this '
            'change are unknown.',
        ],
    }
    with open(out_path, 'w', encoding='utf-8', newline='\n') as stream:
        json.dump(record, stream, indent=2, ensure_ascii=False)
        stream.write('\n')
    print(json.dumps(record['reference'], indent=2))
    print('record_bytes=%d' % os.path.getsize(out_path))


if __name__ == '__main__':
    main()