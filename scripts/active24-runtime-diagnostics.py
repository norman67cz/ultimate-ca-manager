#!/usr/bin/env python3
"""Read-only, credential-free runtime inventory; run with python -B inside UCM."""
import json
import os
import pathlib
import re
import stat

TOOLS = ('ssh', 'ssh-keygen', 'scp', 'sftp', 'curl', 'pip', 'pip3')
HOOKS = pathlib.Path('/etc/ucm/dns-hooks')


def inspect_hooks(directory):
    result = {'status': 'unknown', 'entries': []}
    try:
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode):
            return {'status': 'not_a_directory', 'entries': []}
        result['directory_trusted'] = info.st_uid == 0 and not info.st_mode & 0o022
        for number, path in enumerate(sorted(directory.iterdir()), 1):
            # Never print names, content, arguments, environment or symlink targets.
            item = {'entry': number}
            info = path.lstat()
            item['regular_file'] = stat.S_ISREG(info.st_mode)
            item['root_owned_not_group_other_writable'] = info.st_uid == 0 and not info.st_mode & 0o022
            item['executable_bits'] = bool(info.st_mode & 0o111)
            item['text_scan'] = 'not_scanned'
            if item['regular_file'] and info.st_size <= 1024 * 1024:
                # Refuse symlinks and avoid atime writes. Do not retry without O_NOATIME.
                try:
                    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NOATIME | os.O_NONBLOCK)
                    with os.fdopen(fd, 'rb') as handle:
                        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                            raise OSError()
                        data = handle.read(1024 * 1024 + 1)
                    if len(data) <= 1024 * 1024 and b'\x00' not in data:
                        text = data.decode('utf-8', errors='replace')
                        item['text_scan'] = 'heuristic_only'
                        item['references'] = {tool: bool(re.search(r'(?<![\w-])' + re.escape(tool) + r'(?![\w-])', text)) for tool in TOOLS}
                        item['references']['ensurepip'] = 'ensurepip' in text
                        item['references']['proto_default'] = '--proto-default' in text
                        item['references']['negotiate'] = '--negotiate' in text
                except OSError:
                    item['text_scan'] = 'unreadable_without_writes'
            result['entries'].append(item)
        result['status'] = 'inventoried'
    except FileNotFoundError:
        result['status'] = 'absent'
    except OSError:
        result['status'] = 'unavailable'
    return result


def main():
    # Fixed executable locations; never execute tools or inspect shell histories.
    tools = {name: any(os.access(str(pathlib.Path(base) / name), os.X_OK)
                      for base in ('/usr/bin', '/bin', '/usr/local/bin', '/opt/ucm/venv/bin'))
             for name in TOOLS}
    active = {name: 0 for name in TOOLS}
    try:
        for entry in pathlib.Path('/proc').iterdir():
            if not entry.name.isdigit():
                continue
            try:
                # procfs comm contains a process name, never its arguments.
                name = (entry / 'comm').read_text().strip()
                if name in active:
                    active[name] += 1
            except OSError:
                pass
        process_status = 'snapshot_only'
    except OSError:
        process_status = 'unavailable'
    print(json.dumps({
        'schema': 1, 'hooks': inspect_hooks(HOOKS), 'tools_present': tools,
        'process_snapshot': {'status': process_status, 'counts': active},
        'runtime_pip_opt_in': os.environ.get('UCM_ALLOW_RUNTIME_PIP', '').strip() in ('1', 'true', 'yes'),
        'configured_custom_providers': 'NOT_QUERIED',
        'historical_or_indirect_tool_use': 'NOT_DETERMINED',
    }, indent=2))


if __name__ == '__main__':
    main()
