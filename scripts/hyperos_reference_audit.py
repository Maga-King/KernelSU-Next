#!/usr/bin/env python3
"""Pass B: detector-facing audit of the washed reference.

Checks the policy facts that the four captured detector APKs can observe
through the reference, and the ABI invariants KernelSU enforces before it uses
a static reference at all. Every check is answered from the compiled policydb
dump, not from the CIL sources, so the answer describes the file that would
ship.

Usage: hyperos_reference_audit.py WASH_DUMP OLD_DUMP OUT_JSON
"""
import collections
import json
import re
import sys

CLASS = re.compile(r'^\(class (\S+) \((.*)\)\)$')
CLASSORDER = re.compile(r'^\(classorder \((.*)\)\)$')
ALLOW = re.compile(r'^\(allow (\S+) (\S+) \((\S+) \((.*)\)\)\)$')
TYPE = re.compile(r'^\(type (\S+)\)$')
ATTR = re.compile(r'^\(typeattribute (\S+)\)$')
PERMISSIVE = re.compile(r'^\(typepermissive (\S+)\)$')
POLICYCAP = re.compile(r'^\(policycap (\S+)\)$')

APP_DOMAINS = ['untrusted_app', 'untrusted_app_25', 'untrusted_app_27', 'untrusted_app_29',
               'untrusted_app_30', 'untrusted_app_32', 'untrusted_app_34',
               'priv_app', 'priv_app_36', 'platform_app', 'platform_app_36',
               'system_app', 'isolated_app', 'ephemeral_app', 'app_zygote',
               'system_server', 'zygote', 'audioserver', 'cameraserver', 'radio']
ROOT_MARKERS = re.compile(r'(^|_)(ksu|kernelsu|susfs|apatch|magisk|shamiko|zygisk)(_|$)', re.I)


def parse(path):
    classes = []
    classorder = []
    allows = {}
    types = set()
    attrs = set()
    permissive = []
    caps = []
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as stream:
        for line in stream:
            line = line.rstrip('\n')
            match = CLASS.match(line)
            if match:
                perms = match.group(2).split()
                classes.append((match.group(1), perms))
                continue
            match = CLASSORDER.match(line)
            if match:
                classorder = match.group(1).split()
                continue
            match = ALLOW.match(line)
            if match:
                source, target, cls, perms = match.groups()
                if target == 'self':
                    target = source
                allows[(source, target, cls)] = set(perms.split())
                continue
            match = TYPE.match(line)
            if match:
                types.add(match.group(1))
                continue
            match = ATTR.match(line)
            if match:
                attrs.add(match.group(1))
                continue
            match = PERMISSIVE.match(line)
            if match:
                permissive.append(match.group(1))
                continue
            match = POLICYCAP.match(line)
            if match:
                caps.append(match.group(1))
                continue
    return {'classes': classes, 'classorder': classorder, 'allows': allows,
            'types': types, 'attributes': attrs, 'permissive': permissive,
            'policycaps': caps}


def perms_for(policy, source, target, cls):
    return sorted(policy['allows'].get((source, target, cls), set()))


def holders(policy, cls, perm):
    return sorted({source for (source, target, c), perms in policy['allows'].items()
                   if c == cls and perm in perms and target == source})


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    wash_path, old_path, out_path = sys.argv[1:]
    new = parse(wash_path)
    old = parse(old_path)

    abi = {
        'classes_new': len(new['classes']),
        'classes_old': len(old['classes']),
        'class_names_and_order_equal': [name for name, _ in new['classes']] ==
                                      [name for name, _ in old['classes']],
        'classorder_equal': new['classorder'] == old['classorder'],
        'permission_sets_equal': all(a[1] == b[1] for a, b in zip(new['classes'], old['classes'])),
        'policycaps_new': new['policycaps'],
        'policycaps_old': old['policycaps'],
        'types_new': len(new['types']),
        'types_old': len(old['types']),
        'attributes_new': len(new['attributes']),
        'attributes_old': len(old['attributes']),
    }
    per_class_perm_diff = [[name, a, b] for (name, a), (_, b)
                           in zip(new['classes'], old['classes']) if a != b]

    app_presence = {domain: domain in new['types'] for domain in APP_DOMAINS}
    netlink = {}
    execmem = sorted({source for (source, target, cls), perms in new['allows'].items()
                      if cls == 'process' and 'execmem' in perms and target == source})
    for domain in APP_DOMAINS:
        if domain not in new['types']:
            continue
        netlink[domain] = {
            'netlink_route_socket': perms_for(new, domain, domain, 'netlink_route_socket'),
            'selinuxfs_file': perms_for(new, domain, 'selinuxfs', 'file'),
            'selinuxfs_dir': perms_for(new, domain, 'selinuxfs', 'dir'),
        }

    # What the four captured samples can observe differently after the update.
    old_app = {}
    for domain in APP_DOMAINS:
        if domain not in new['types']:
            continue
        old_app[domain] = {
            'present_in_previous_reference': domain in old['types'],
            'netlink_route_socket': perms_for(old, domain, domain, 'netlink_route_socket'),
            'selinuxfs_file': perms_for(old, domain, 'selinuxfs', 'file'),
        }
    type_diff = {
        'types_in_new_only': len(new['types'] - old['types']),
        'types_in_previous_only': len(old['types'] - new['types']),
        'attributes_in_new_only': len(new['attributes'] - old['attributes']),
        'types_in_previous_only_share': round(
            len(old['types'] - new['types']) / max(1, len(old['types'])), 6),
    }
    permissive_diff = {
        'added': sorted(set(new['permissive']) - set(old['permissive'])),
        'removed': sorted(set(old['permissive']) - set(new['permissive'])),
    }
    # KernelSU/root exposure surface, stated explicitly for the report.
    su_state = {
        'type_declared': 'su' in new['types'],
        'permissive': 'su' in new['permissive'],
        'permissive_in_previous_reference': 'su' in old['permissive'],
    }

    # KernelSU injects its own types and rules into the live policy; a reference
    # must not carry them, or a query on the device answers from a policy that
    # never exists on this ROM.
    root_marked_types = sorted(name for name in new['types'] | new['attributes']
                               if ROOT_MARKERS.search(name))
    root_marked_permissive = sorted(name for name in new['permissive']
                                    if ROOT_MARKERS.search(name))

    report = {
        'record_type': 'detector_facing_reference_audit',
        'inputs': {'washed_policydb_dump': wash_path, 'previous_reference_dump': old_path},
        'abi': abi,
        'abi_permission_differences': per_class_perm_diff,
        'app_domains_present': app_presence,
        'permissive_domains': sorted(new['permissive']),
        'permissive_domain_count': len(new['permissive']),
        'permissive_domains_previous_reference': sorted(old['permissive']),
        'netlink_and_selinuxfs': netlink,
        'app_domains_in_previous_reference': old_app,
        'type_set_difference': type_diff,
        'permissive_difference': permissive_diff,
        'su_type': su_state,
        'process_execmem_domains': execmem,
        'root_injected_type_names': root_marked_types,
        'root_injected_permissive_domains': root_marked_permissive,
    }
    with open(out_path, 'w', encoding='utf-8', newline='\n') as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write('\n')
    print(json.dumps({k: report[k] for k in ('abi', 'permissive_domain_count',
                                             'process_execmem_domains',
                                             'root_injected_type_names')}, indent=2))
    print('permissive:', ', '.join(sorted(new['permissive'])))


if __name__ == '__main__':
    main()