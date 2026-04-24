#!/usr/bin/env python3
"""
清除 Markdown 文件中的超链接，只保留链接文本。
支持 TUI 交互模式和 CLI 参数模式，含备份/撤销闭环。
"""

import re
import os
import shutil
import json
import argparse
import sys
from datetime import datetime
from pathlib import PurePath
from collections import defaultdict

LINK_PATTERN = re.compile(r'\[(.+?)\]\((https?://[^\)]+)\)')
TEXT_URL_PATTERN = re.compile(
    r'^(https?://|www\.|[\w-]+(\.[a-z]{2,})+(?:/|:\d+)?|[\w-]+\.[a-z]{2,}/)',
    re.IGNORECASE
)
BAK_DIR_NAME = 'bak'
LOG_FILE_NAME = '.clean_log.json'

IGNORED_DIRS = {
    'bak', '.git', '.svn', '.hg', '.next', '.nuxt',
    '.cache', '.DS_Store', 'node_modules', '__pycache__',
    '.venv', 'venv', 'dist', 'build', '.idea', '.vscode',
    'target', 'vendor', '.tox', '.mypy_cache',
}


def resolve_normalized(path_str):
    path_str = path_str.strip().strip('"').strip("'")
    path_str = os.path.expanduser(path_str)
    return os.path.normpath(os.path.abspath(path_str))


def collect_md_files_paths(paths):
    flat = []
    for p in paths:
        p = resolve_normalized(p)
        if os.path.isfile(p) and p.endswith('.md'):
            if BAK_DIR_NAME not in PurePath(p).parts:
                flat.append(p)
        elif os.path.isdir(p):
            for root, _dirs, files in os.walk(p):
                parts = PurePath(root).parts
                if any(d in IGNORED_DIRS or d.startswith('.') for d in parts):
                    continue
                _dirs[:] = [
                    d for d in sorted(_dirs)
                    if d not in IGNORED_DIRS and not d.startswith('.')
                ]
                for fn in files:
                    if fn.endswith('.md'):
                        fp = os.path.join(root, fn)
                        if os.path.basename(os.path.dirname(fp)) != BAK_DIR_NAME:
                            flat.append(fp)
    return flat


def _find_base_dirs(paths):
    bases = set()
    for p in paths:
        p = resolve_normalized(p)
        if os.path.isfile(p):
            p = os.path.dirname(p)
        bases.add(p)
    roots = []
    for b in sorted(bases):
        if not any(b.startswith(r + os.sep) for r in roots):
            roots.append(b)
    return roots


def bak_dir_for(filepath):
    return os.path.join(os.path.dirname(filepath), BAK_DIR_NAME)


def bak_path_for(filepath):
    return os.path.join(bak_dir_for(filepath), os.path.basename(filepath))


def backup_file(filepath):
    bdir = bak_dir_for(filepath)
    dest = bak_path_for(filepath)
    os.makedirs(bdir, exist_ok=True)
    shutil.copy2(filepath, dest)


def restore_file(filepath):
    bak = bak_path_for(filepath)
    if os.path.exists(bak):
        shutil.copy2(bak, filepath)
        return True
    return False


def _is_text_url(text):
    cleaned = text.strip()
    return bool(TEXT_URL_PATTERN.match(cleaned))


def _link_replacement(m, force=False):
    text, url = m.group(1), m.group(2)
    if force and _is_text_url(text):
        return ''
    return text


def find_extract(content, force=False):
    results = []
    for m in LINK_PATTERN.finditer(content):
        line_no = content[:m.start()].count('\n') + 1
        line_start = content.rfind('\n', 0, m.start()) + 1
        line_end = content.find('\n', m.end())
        if line_end == -1:
            line_end = len(content)
        full_line = content[line_start:line_end]
        text, url = m.group(1), m.group(2)
        if force and _is_text_url(text):
            replacement = ''
        else:
            replacement = text
        after = LINK_PATTERN.sub(lambda mm: _link_replacement(mm, force), full_line)
        results.append({
            'line': line_no,
            'text': text,
            'url': url,
            'force_deleted': force and _is_text_url(text),
            'original_line': full_line,
            'cleaned_line': after,
        })
    return results


def do_clean(content, force=False):
    return LINK_PATTERN.sub(lambda m: _link_replacement(m, force), content)


def load_log(bdir):
    log_path = os.path.join(bdir, LOG_FILE_NAME)
    if os.path.exists(log_path):
        with open(log_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None


def save_log(bdir, log):
    log_path = os.path.join(bdir, LOG_FILE_NAME)
    os.makedirs(bdir, exist_ok=True)
    with open(log_path, 'w', encoding='utf-8') as f:
        json.dump(log, f, ensure_ascii=False, indent=2)


def _rel_path(fp, base_dirs):
    for bd in base_dirs:
        if fp.startswith(bd + os.sep):
            return os.path.relpath(fp, bd)
    return os.path.basename(fp)


def scan_mode(paths, force=False):
    files = collect_md_files_paths(paths)
    if not files:
        print("未找到 .md 文件。")
        return 0
    base_dirs = _find_base_dirs(paths)
    total_links = 0
    files_with_links = 0
    for fp in files:
        with open(fp, 'r', encoding='utf-8') as f:
            content = f.read()
        matches = find_extract(content, force=force)
        if matches:
            files_with_links += 1
            total_links += len(matches)
            rel = _rel_path(fp, base_dirs)
            mode_tag = "[强力]" if force else ""
            print(f"\n  {rel}  ({len(matches)} 处){mode_tag}")
            for m in matches:
                if m.get('force_deleted'):
                    print(f"    行{m['line']}: 【删除】[{m['text']}]({m['url'][:55]}...)")
                else:
                    print(f"    行{m['line']}: [{m['text']}]({m['url'][:55]}...) -> {m['text']}")
    print(f"\n共扫描 {len(files)} 个 .md 文件，{files_with_links} 个含链接，共 {total_links} 处。")
    return total_links


def clean_mode(paths, dry_run=False, force=False):
    files = collect_md_files_paths(paths)
    if not files:
        print("未找到 .md 文件。")
        return
    base_dirs = _find_base_dirs(paths)
    print(f"找到 {len(files)} 个 .md 文件。\n")

    file_results = []
    total_skipped = 0

    for fp in files:
        with open(fp, 'r', encoding='utf-8') as f:
            content = f.read()
        matches = find_extract(content, force=force)
        if not matches:
            total_skipped += 1
            continue
        rel = _rel_path(fp, base_dirs)
        file_results.append({'file': fp, 'rel': rel, 'matches': matches})

    total_files = len(file_results)
    total_links = sum(len(fr['matches']) for fr in file_results)

    if total_files == 0:
        print("  所有文件均无链接。")
        print(f"\n{'='*60}")
        print(f"扫描完成: 无需要清理的链接。")
        return

    for fr in file_results:
        fp, rel, matches = fr['file'], fr['rel'], fr['matches']
        if not dry_run:
            backup_file(fp)
            with open(fp, 'r', encoding='utf-8') as f:
                content = f.read()
            with open(fp, 'w', encoding='utf-8') as f:
                f.write(do_clean(content, force=force))

        tag = '' if not force else ' [强力]'
        print(f"  {'[预览]' if dry_run else '[已清理]'} {rel} ({len(matches)}处){tag}")
        for m in matches:
            if m.get('force_deleted'):
                print(f"    行{m['line']}: 【删除】[{m['text']}]({m['url'][:55]}...)")
            else:
                print(f"    行{m['line']}: [{m['text']}]({m['url'][:55]}...) -> {m['text']}")

    if not dry_run:
        logs_by_bdir = defaultdict(list)
        for fr in file_results:
            bdir = bak_dir_for(fr['file'])
            logs_by_bdir[bdir].append({
                'file': fr['file'],
                'links': [{'line': m['line'], 'text': m['text'], 'url': m['url'], 'force_deleted': m.get('force_deleted', False)} for m in fr['matches']],
            })
        for bdir, entries in logs_by_bdir.items():
            log = load_log(bdir) or {'operations': []}
            log['operations'].append({
                'timestamp': datetime.now().isoformat(),
                'action': 'force_clean' if force else 'clean',
                'files': entries,
            })
            save_log(bdir, log)

    print(f"\n{'='*60}")
    mode = "预览" if dry_run else "清理"
    extra = " (强力模式)" if force else ""
    print(f"{mode}完成{extra}: 扫描 {len(files)} 个文件，处理 {total_files} 个，跳过 {total_skipped} 个，共清理 {total_links} 个链接。")
    if not dry_run:
        printed = set()
        for fr in file_results:
            bdir = bak_dir_for(fr['file'])
            if bdir not in printed:
                rel = os.path.relpath(bdir, base_dirs[0]) if base_dirs else os.path.relpath(bdir)
                print(f"  备份: {rel}")
                printed.add(bdir)


def _restore_single_bdir(bdir):
    log = load_log(bdir)
    if not log or not log.get('operations'):
        return False
    last_op = log['operations'][-1]
    if last_op.get('action') not in ('clean', 'force_clean'):
        return False

    count = 0
    for entry in last_op['files']:
        fp = entry['file']
        if restore_file(fp):
            count += 1
            print(f"  [恢复] {fp}")
        else:
            print(f"  [跳过] {fp} 无备份。")

    if count > 0:
        log['operations'].pop()
        save_log(bdir, log)
    return count > 0


def _find_all_bak_dirs(paths):
    found = set()
    for p in paths:
        p = resolve_normalized(p)
        if os.path.isfile(p):
            bdir = bak_dir_for(p)
            if os.path.isdir(bdir):
                found.add(bdir)
        elif os.path.isdir(p):
            found.add(os.path.join(p, BAK_DIR_NAME))
            for root, _dirs, _files in os.walk(p):
                if any(d in IGNORED_DIRS or d.startswith('.') for d in PurePath(root).parts):
                    continue
                bdir = os.path.join(root, BAK_DIR_NAME)
                if os.path.isdir(bdir):
                    found.add(bdir)
    return sorted(found)


def restore_mode(paths):
    restored_any = False
    bak_dirs = _find_all_bak_dirs(paths)
    if not bak_dirs:
        return False
    for bdir in bak_dirs:
        if _restore_single_bdir(bdir):
            restored_any = True
    return restored_any


def tui_loop():
    default_path = './'
    print("\x1b[2J\x1b[H")
    _tui_print_box("Markdown 链接清理工具 v4.0", [
        "清除所有 [文本](URL) 超链接，保留纯文本",
        "含自动备份 / 撤销闭环",
        "自动忽略 .node_modules/bak 等无关目录",
        "[强力模式] 文本本身为 URL 时整段删除",
    ])

    while True:
        choice = _tui_menu("主菜单", [
            "退出",
            f"扫描预览 [{default_path}]",
            f"执行清理并备份 [{default_path}]",
            f"执行清理并备份（强力模式）[{default_path}]",
            "撤销最近一次清理",
        ])
        if choice in (0, 'q'):
            print("  再见。")
            break
        elif choice == 1:
            raw = _tui_input(f"请输入路径 (Enter = {default_path}): ")
            paths = [resolve_normalized(raw or default_path)]
            if not os.path.exists(paths[0]):
                print("  路径不存在。")
                continue
            scan_mode(paths, force=False)
        elif choice == 2:
            raw = _tui_input(f"请输入路径 (Enter = {default_path}): ")
            paths = [resolve_normalized(raw or default_path)]
            if not os.path.exists(paths[0]):
                print("  路径不存在。")
                continue
            files = collect_md_files_paths(paths)
            print(f"\n  共找到 {len(files)} 个 .md 文件。")
            confirm = _tui_input("确认执行清理? (Y/n): ")
            if confirm.lower() in ('y', ''):
                clean_mode(paths, force=False)
            else:
                print("  已取消。")
        elif choice == 3:
            raw = _tui_input(f"请输入路径 (Enter = {default_path}): ")
            paths = [resolve_normalized(raw or default_path)]
            if not os.path.exists(paths[0]):
                print("  路径不存在。")
                continue
            files = collect_md_files_paths(paths)
            print(f"\n  共找到 {len(files)} 个 .md 文件。")
            print("  强力模式: [demo.com](https://demo.com) 整段删除")
            confirm = _tui_input("确认执行强力清理? (Y/n): ")
            if confirm.lower() in ('y', ''):
                clean_mode(paths, force=True)
            else:
                print("  已取消。")
        elif choice == 4:
            raw = _tui_input(f"请输入路径 (Enter = {default_path}): ")
            paths = [resolve_normalized(raw or default_path)]
            if not os.path.exists(paths[0]):
                print("  路径不存在。")
                continue
            bak_dirs = _find_all_bak_dirs(paths)
            for bdir in bak_dirs:
                log = load_log(bdir)
                if log and log.get('operations'):
                    last_op = log['operations'][-1]
                    file_count = len(last_op.get('files', []))
                    ts = last_op.get('timestamp', '未知时间')
                    label = "强力" if last_op.get('action') == 'force_clean' else '普通'
                    print(f"\n  找到待撤销操作 [{label}] ({ts}): {file_count} 个文件")
                    for entry in last_op.get('files', []):
                        fname = entry.get('file', '')
                        link_count = len(entry.get('links', []))
                        print(f"    {os.path.basename(fname)} ({link_count}处)")
            confirm = _tui_input("确认撤销? (Y/n): ")
            if confirm.lower() in ('y', ''):
                restore_mode(paths)
            else:
                print("  已取消。")
            input("\n  按回车继续...")


def _tui_print_centered(text, width=64):
    padded = text.center(width)
    print(f"\x1b[1;36m{padded}\x1b[0m")


def _tui_print_box(title, lines, width=64):
    print("\x1b[1;36m+" + "-" * (width - 2) + "+\x1b[0m")
    _tui_print_centered(title, width)
    print("\x1b[1;36m+" + "-" * (width - 2) + "+\x1b[0m")
    for line in lines:
        print(f"  {line}")
    print("\x1b[1;36m+" + "-" * (width - 2) + "+\x1b[0m\n")


def _tui_input(prompt):
    return input(f"\x1b[1;32m{prompt}\x1b[0m").strip()


def _tui_menu(title, options, allow_zero=True):
    print(f"\n\x1b[1;36m{'='*64}\x1b[0m")
    print(f"\x1b[1;33m{title}\x1b[0m")
    print(f"\x1b[1;36m{'='*64}\x1b[0m")
    for i, opt in enumerate(options):
        print(f"  {i}. {opt}")
    print()
    max_choice = len(options) - 1
    choice_display = f"0-{max_choice}" if max_choice > 0 else "0"
    while True:
        choice_str = _tui_input(f"选择 ({choice_display}, q 退出): ")
        if choice_str.lower() in ('q', 'quit', 'exit'):
            return 0
        if choice_str.isdigit() and 0 <= int(choice_str) <= max_choice:
            return int(choice_str)
        print("  无效输入，请重试。")


def main():
    if len(sys.argv) == 1:
        tui_loop()
        return

    parser = argparse.ArgumentParser(description='清除 Markdown 文件中的超链接，保留文本。')
    sub = parser.add_subparsers(dest='command')

    p_scan = sub.add_parser('scan', help='扫描预览')
    p_scan.add_argument('paths', nargs='+', help='文件或目录路径')
    p_scan.add_argument('--force', '-f', action='store_true', help='强力模式预览')

    p_clean = sub.add_parser('clean', help='执行清理，自动备份')
    p_clean.add_argument('paths', nargs='+', help='文件或目录路径')
    p_clean.add_argument('--dry-run', '-n', action='store_true', help='仅预览')
    p_clean.add_argument('--force', '-f', action='store_true', help='强力模式')

    p_restore = sub.add_parser('restore', help='撤销最近一次清理')
    p_restore.add_argument('paths', nargs='+', help='文件或目录路径')

    args = parser.parse_args()
    if args.command == 'scan':
        scan_mode(args.paths, force=args.force)
    elif args.command == 'clean':
        clean_mode(args.paths, dry_run=args.dry_run, force=args.force)
    elif args.command == 'restore':
        ok = restore_mode(args.paths)
        sys.exit(0 if ok else 1)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
