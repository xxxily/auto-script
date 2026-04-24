#!/usr/bin/env python3
"""
文件名批量替换/删除工具 v2.0

对指定目录下所有文件名中的部分内容进行批量替换或删除。
支持 TUI 交互模式和 CLI 参数模式。

核心特点:
  - 递归遍历目录，可指定文件扩展名过滤
  - 支持简单字符串替换和正则表达式替换
  - 操作前预览，防止误操作
  - 持久化操作历史（JSON），退出后可继续撤销/重做
  - 最近 10 次操作可用
"""

import os
import re
import sys
import json
import argparse
from datetime import datetime

# ─── 常量 ────────────────────────────────────────────────────────────────────

IGNORED_DIRS = {
    '.git', '.svn', '.hg', '.next', '.nuxt',
    '.cache', '.DS_Store', 'node_modules', '__pycache__',
    '.venv', 'venv', 'dist', 'build', '.idea', '.vscode',
    'target', 'vendor', '.tox', '.mypy_cache',
    'bak', 'bak_rename', '.Trash',
}

STATE_FILE = os.path.expanduser('~/.rename_filenames_state.json')
MAX_HISTORY = 10
PAIRED_DONE = 'done'
PAIRED_REVERSED = 'reversed'
PAIRED_EXTERNAL = 'external'
PAIRED_UNKNOWN = 'unknown'

undo_history = []
redo_history = []


def _state_path():
    return STATE_FILE


def save_state():
    trimmed_undo = undo_history[-MAX_HISTORY:]
    trimmed_redo = redo_history[-MAX_HISTORY:]
    data = {'undo': trimmed_undo, 'redo': trimmed_redo, 'version': 2}
    with open(_state_path(), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_state():
    global undo_history, redo_history
    undo_history.clear()
    redo_history.clear()
    path = _state_path()
    if not os.path.exists(path):
        return

    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (json.JSONDecodeError, IOError):
        return

    ops = data.get('undo', [])
    for op in ops:
        if op.get('pairs'):
            for pair in op['pairs']:
                old_exists = os.path.exists(pair['old_path'])
                new_exists = os.path.exists(pair['new_path'])
                if new_exists and not old_exists:
                    pair['state'] = PAIRED_DONE
                elif old_exists and not new_exists:
                    pair['state'] = PAIRED_REVERSED
                elif old_exists and new_exists:
                    pair['state'] = PAIRED_EXTERNAL
                else:
                    pair['state'] = PAIRED_UNKNOWN
            undo_history.append(op)

    redo_ops = data.get('redo', [])
    for op in redo_ops:
        if op.get('pairs'):
            for pair in op['pairs']:
                old_exists = os.path.exists(pair['old_path'])
                new_exists = os.path.exists(pair['new_path'])
                if new_exists and not old_exists:
                    pair['state'] = PAIRED_DONE
                elif old_exists and not new_exists:
                    pair['state'] = PAIRED_REVERSED
                elif old_exists and new_exists:
                    pair['state'] = PAIRED_EXTERNAL
                else:
                    pair['state'] = PAIRED_UNKNOWN
            redo_history.append(op)


# ─── core ────────────────────────────────────────────────────────────────────


def op_summary(op):
    pair_count = len(op['pairs'])
    done_count = sum(1 for p in op['pairs'] if p.get('state') == PAIRED_DONE)
    return (f"[{op['mode']}] '{op['pattern']}' -> "
            f"'{op['replacement']}' ({done_count}/{pair_count} 已执行)")


def resolve_path(path_str):
    path_str = path_str.strip().strip('"').strip("'")
    path_str = os.path.expanduser(path_str)
    return os.path.normpath(os.path.abspath(path_str))


def collect_files(target_dir, extensions=None):
    target_dir = resolve_path(target_dir)
    if not os.path.isdir(target_dir):
        return []

    ext_set = None
    if extensions:
        ext_set = {e if e.startswith('.') else f'.{e}' for e in extensions}

    files = []
    for root, dirs, filenames in os.walk(target_dir):
        dirs[:] = sorted([
            d for d in dirs
            if d not in IGNORED_DIRS and not d.startswith('.')
        ])
        for fn in filenames:
            if ext_set:
                _, ext = os.path.splitext(fn)
                if ext.lower() not in ext_set:
                    continue
            files.append(os.path.join(root, fn))
    return sorted(files)


def collect_dirs(target_dir):
    dirs = []
    target_dir = resolve_path(target_dir)
    if not os.path.isdir(target_dir):
        return []
    for root, dirnames, _ in os.walk(target_dir, topdown=True):
        dirnames[:] = sorted([
            d for d in dirnames
            if d not in IGNORED_DIRS and not d.startswith('.')
        ])
        for d in dirnames:
            dirs.append(os.path.join(root, d))
    return sorted(dirs)




def calc_rename_pairs(files, pattern, replacement, use_regex=False):
    pairs, conflicts, skipped = [], [], []
    existing = set(files)
    new_targets = set()

    for old_path in files:
        dirname, basename = os.path.dirname(old_path), os.path.basename(old_path)

        if use_regex:
            new_basename = re.sub(pattern, replacement, basename)
        else:
            new_basename = basename.replace(pattern, replacement)

        if new_basename == basename:
            skipped.append(old_path)
            continue

        new_path = os.path.join(dirname, new_basename)

        if new_path in existing and new_path != old_path:
            conflicts.append({
                'old_path': old_path, 'new_path': new_path,
                'reason': f"目标文件已存在: {new_basename}"
            })
            continue

        if new_path in new_targets:
            conflicts.append({
                'old_path': old_path, 'new_path': new_path,
                'reason': f"批量内冲突: {new_basename} 已在本批次中"
            })
            continue

        new_targets.add(new_path)
        pairs.append({'old_path': old_path, 'new_path': new_path})
    return pairs, conflicts, skipped


def execute_renames(pairs):
    success, failed = 0, []
    for pair in pairs:
        try:
            os.rename(pair['old_path'], pair['new_path'])
            pair['state'] = PAIRED_DONE
            success += 1
        except Exception as e:
            pair['state'] = PAIRED_UNKNOWN
            failed.append({'pair': pair, 'error': str(e)})
    return success, failed


def undo_last_operation():
    global undo_history, redo_history
    if not undo_history:
        return False, "没有可撤销的操作"

    op = undo_history.pop()
    undone, failed = 0, []

    for pair in reversed(op['pairs']):
        if pair['state'] != PAIRED_DONE:
            continue
        try:
            if os.path.exists(pair['new_path']):
                os.rename(pair['new_path'], pair['old_path'])
                pair['state'] = PAIRED_REVERSED
                undone += 1
            else:
                pair['state'] = PAIRED_EXTERNAL
                failed.append(pair['new_path'])
        except Exception as e:
            pair['state'] = PAIRED_UNKNOWN
            failed.append(f"{pair['new_path']}: {e}")

    redo_history.insert(0, op)
    redo_history = redo_history[:MAX_HISTORY]
    save_state()
    if failed:
        return True, f"撤销 {undone} 个，{len(failed)} 个失败（文件可能已被移动或删除）"
    return True, f"已撤销 {undone} 个重命名"


def redo_last_operation():
    global undo_history, redo_history
    if not redo_history:
        return False, "没有可重做的操作"

    op = redo_history.pop(0)
    redone, failed = 0, []

    for pair in op['pairs']:
        if pair['state'] != PAIRED_REVERSED:
            continue
        try:
            if os.path.exists(pair['old_path']):
                os.rename(pair['old_path'], pair['new_path'])
                pair['state'] = PAIRED_DONE
                redone += 1
            else:
                pair['state'] = PAIRED_EXTERNAL
                failed.append(pair['old_path'])
        except Exception as e:
            pair['state'] = PAIRED_UNKNOWN
            failed.append(f"{pair['old_path']}: {e}")

    undo_history.append(op)
    undo_history = undo_history[-MAX_HISTORY:]
    save_state()
    if failed:
        return True, f"重做 {redone} 个，{len(failed)} 个失败"
    return True, f"已重做 {redone} 个重命名"


# ─── preview ─────────────────────────────────────────────────────────────────

def preview_renames(pairs, conflicts, skipped, target_dir):
    file_count = sum(1 for p in pairs if not p.get('is_dir'))
    dir_count = sum(1 for p in pairs if p.get('is_dir'))
    total = len(pairs) + len(conflicts) + len(skipped)
    print(f"\n{'='*70}")
    print(f"  预览: 共扫描 {total} 个项目 ({file_count} 个文件, {dir_count} 个目录)")
    print(f"{'='*70}")

    if pairs:
        print(f"\n  [将重命名] {len(pairs)} 个项目:")
        for p in pairs:
            suffix = '/' if p.get('is_dir') else ''
            old_bn = os.path.basename(p['old_path'])
            new_bn = os.path.basename(p['new_path'])
            rel = os.path.relpath(p['old_path'], target_dir)
            print(f"    {rel}{suffix}")
            print(f"      {old_bn}{suffix}")
            print(f"      {'→'} {new_bn}{suffix}")

    if conflicts:
        print(f"\n  [冲突 - 跳过] {len(conflicts)} 个项目 (目标已存在):")
        for c in conflicts:
            print(f"    {os.path.basename(c['old_path'])} — {c['reason']}")

    if skipped:
        print(f"\n  [无需变更] {len(skipped)} 个项目")
        if len(skipped) <= 10:
            for s in skipped:
                print(f"    {os.path.relpath(s, target_dir)}")
        else:
            for s in skipped[:5]:
                print(f"    {os.path.relpath(s, target_dir)}")
            print(f"    ... 及其他 {len(skipped) - 5} 个文件")

    print()
    return pairs


# ─── TUI ─────────────────────────────────────────────────────────────────────

def tui_input(prompt):
    return input(f"\033[1;32m{prompt}\033[0m").strip()


def tui_box(title, lines, width=70):
    border = "\033[1;36m+" + "-" * (width - 2) + "+\033[0m"
    print(f"\n{border}")
    print(f"\033[1;36m{title.center(width - 2)}\033[0m")
    print(border)
    for line in lines:
        print(f"  {line}")
    print(border)


def tui_menu(title, options):
    print(f"\n\033[1;36m{'='*70}\033[0m")
    print(f"\033[1;33m{title}\033[0m")
    print(f"\033[1;36m{'='*70}\033[0m")
    for i, opt in enumerate(options):
        print(f"  {i}. {opt}")
    print()
    max_choice = len(options) - 1
    choice_display = f"0-{max_choice}" if max_choice > 0 else "0"
    while True:
        raw = tui_input(f"选择 ({choice_display}, q 退出): ")
        if raw.lower() in ('q', 'quit', 'exit'):
            return 0
        if raw.isdigit() and 0 <= int(raw) <= max_choice:
            return int(raw)
        print("  无效输入，请重试。")


def tui_status(msg):
    print(f"\n\033[1;33m▸ {msg}\033[0m")


def tui_success(msg):
    print(f"\n\033[1;32m✓ {msg}\033[0m")


def tui_error(msg):
    print(f"\n\033[1;31m✗ {msg}\033[0m")


def _history_summary():
    if undo_history or redo_history:
        return f"历史 ({len(undo_history)} 可撤销 / {len(redo_history)} 可重做)"
    return "历史 (无)"


def tui_loop():
    load_state()
    target_dir = './'
    extensions = ''

    state_count = len(undo_history)
    state_hint = f"加载 {state_count} 条操作历史" if state_count else "无历史数据"

    print("\033[2J\033[H")
    tui_box(f"文件名批量替换/删除工具 v2.0", [
        "递归遍历目录，批量替换/删除文件名中的内容",
        "支持简单字符串和正则表达式模式",
        f"操作历史持久化，退出后仍可撤销 ({_history_summary()})",
        f"启动状态: {state_hint}",
    ])

    while True:
        undo_label = f"撤销 ({len(undo_history)} 可撤销)"
        redo_label = f"重做 ({len(redo_history)} 可重做)" if redo_history else "重做 (空)"

        choice = tui_menu("主菜单", [
            "退出",
            f"字符串替换  [{target_dir}]",
            f"正则替换     [{target_dir}]",
            "设置目录",
            "设置文件扩展名过滤 (当前: 全部)" if not extensions else f"设置文件扩展名过滤 (当前: {extensions})",
            undo_label,
            redo_label,
            "查看操作历史",
        ])

        if choice == 0:
            print("  再见。")
            break

        elif choice == 1:
            _tui_do_replace(target_dir, extensions, use_regex=False)

        elif choice == 2:
            _tui_do_replace(target_dir, extensions, use_regex=True)

        elif choice == 3:
            raw = tui_input(f"请输入目标目录 (Enter = {target_dir}): ")
            if raw:
                resolved = resolve_path(raw)
                if os.path.isdir(resolved):
                    target_dir = raw
                    tui_success(f"目录已设为: {resolved}")
                else:
                    tui_error(f"目录不存在: {resolved}")

        elif choice == 4:
            raw = tui_input(
                f"请输入扩展名（逗号分隔，如 .md,.txt；留空=全部，Enter = 当前): "
            )
            if raw or extensions:
                extensions = raw.strip()

        elif choice == 5:
            if undo_history:
                ok, msg = undo_last_operation()
                if ok:
                    tui_success(msg)
                else:
                    tui_error(msg)
            else:
                tui_status("没有可撤销的操作")

        elif choice == 6:
            if redo_history:
                ok, msg = redo_last_operation()
                if ok:
                    tui_success(msg)
                else:
                    tui_error(msg)
            else:
                tui_status("没有可重做的操作")

        elif choice == 7:
            _tui_show_history()

        input("\n  按回车继续...")


def _tui_do_replace(target_dir, extensions, use_regex):
    global undo_history, redo_history
    if use_regex:
        pattern = tui_input(f"请输入正则表达式: ")
    else:
        pattern = tui_input(f"请输入要查找的字符串: ")

    if not pattern:
        tui_error("查找字符串不能为空")
        return

    replacement = tui_input(f"请输入替换字符串 (留空=删除): ")

    if replacement == '':
        confirm = tui_input(f"确认要删除文件名中的 '{pattern}' 吗? (Y/n): ")
    else:
        confirm = tui_input(f"确认将 '{pattern}' 替换为 '{replacement}'? (Y/n): ")

    if confirm.lower() not in ('y', ''):
        tui_status("已取消")
        return

    tui_status("正在扫描文件和目录，请稍候...")
    sys.stdout.flush()

    ext_list = [e.strip() for e in extensions.split(',') if e.strip()] if extensions else None
    files = collect_files(target_dir, ext_list)
    dirs = collect_dirs(target_dir)

    print("\033[1A\033[K")

    if not files and not dirs:
        tui_status("未找到匹配的文件或目录")
        return

    file_pairs, file_conflicts, file_skipped = calc_rename_pairs(files, pattern, replacement, use_regex)
    dir_pairs, dir_conflicts, dir_skipped = calc_rename_pairs(dirs, pattern, replacement, use_regex)

    dir_pairs.sort(key=lambda p: p['old_path'].count(os.sep), reverse=True)

    for p in dir_pairs:
        p['is_dir'] = True

    all_pairs = file_pairs + dir_pairs
    all_conflicts = file_conflicts + dir_conflicts
    all_skipped = file_skipped + dir_skipped

    preview_renames(all_pairs, all_conflicts, all_skipped, resolve_path(target_dir))

    if not all_pairs:
        tui_status("没有需要重命名的文件或目录")
        return

    confirm_exec = tui_input(f"确认执行 {len(all_pairs)} 个重命名? (Y/n): ")
    if confirm_exec.lower() not in ('y', ''):
        tui_status("已取消")
        return

    success, failed = execute_renames(all_pairs)

    op = {
        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'target_dir': resolve_path(target_dir),
        'mode': 'regex' if use_regex else 'replace',
        'pattern': pattern,
        'replacement': replacement,
        'pairs': all_pairs,
    }
    undo_history.append(op)
    undo_history = undo_history[-MAX_HISTORY:]
    redo_history.clear()
    save_state()

    tui_success(f"完成: {success} 个成功, {len(failed)} 个失败")
    if failed:
        for f in failed:
            tui_error(f"  {f['pair']['old_path']}: {f['error']}")


def _tui_show_history():
    if not undo_history and not redo_history:
        tui_status("暂无操作历史")
        return

    print(f"\n\033[1;36m{'='*70}\033[0m")
    print(f"\033[1;33m  操作历史 (撤销栈)\033[0m")
    print(f"\033[1;36m{'='*70}\033[0m")
    for i, op in enumerate(reversed(undo_history), 1):
        print(f"  [{len(undo_history)-i}] {op['timestamp']} {op_summary(op)}")

    if redo_history:
        print(f"\n\033[1;36m{'='*70}\033[0m")
        print(f"\033[1;33m  操作历史 (重做栈)\033[0m")
        print(f"\033[1;36m{'='*70}\033[0m")
        for i, op in enumerate(redo_history, 1):
            print(f"  [{i}] {op['timestamp']} {op_summary(op)}")


# ─── CLI ─────────────────────────────────────────────────────────────────────

def cli_scan(args):
    ext_list = _parse_extensions(args.extensions)
    files = collect_files(args.target_dir, ext_list)
    dirs = collect_dirs(args.target_dir)

    file_pairs, file_conflicts, file_skipped = calc_rename_pairs(
        files, args.pattern, args.replace or '', args.regex
    )
    dir_pairs, dir_conflicts, dir_skipped = calc_rename_pairs(
        dirs, args.pattern, args.replace or '', args.regex
    )
    dir_pairs.sort(key=lambda p: p['old_path'].count(os.sep), reverse=True)
    for p in dir_pairs:
        p['is_dir'] = True

    all_pairs = file_pairs + dir_pairs
    all_conflicts = file_conflicts + dir_conflicts
    all_skipped = file_skipped + dir_skipped
    preview_renames(all_pairs, all_conflicts, all_skipped, resolve_path(args.target_dir))

    fc = sum(1 for p in all_pairs if not p.get('is_dir'))
    dc = sum(1 for p in all_pairs if p.get('is_dir'))
    print(f"共扫描 {len(files)} 个文件、{len(dirs)} 个目录，{len(all_pairs)} 个需要重命名（{fc} 个文件, {dc} 个目录）。")


def cli_execute(args):
    global undo_history
    load_state()

    ext_list = _parse_extensions(args.extensions)
    files = collect_files(args.target_dir, ext_list)
    dirs = collect_dirs(args.target_dir)

    file_pairs, file_conflicts, file_skipped = calc_rename_pairs(
        files, args.pattern, args.replace or '', args.regex
    )
    dir_pairs, dir_conflicts, dir_skipped = calc_rename_pairs(
        dirs, args.pattern, args.replace or '', args.regex
    )
    dir_pairs.sort(key=lambda p: p['old_path'].count(os.sep), reverse=True)
    for p in dir_pairs:
        p['is_dir'] = True

    all_pairs = file_pairs + dir_pairs
    all_conflicts = file_conflicts + dir_conflicts
    all_skipped = file_skipped + dir_skipped

    preview_renames(all_pairs, all_conflicts, all_skipped, resolve_path(args.target_dir))

    if not all_pairs:
        print("没有需要重命名的文件或目录。")
        return

    fc = sum(1 for p in all_pairs if not p.get('is_dir'))
    dc = sum(1 for p in all_pairs if p.get('is_dir'))
    print(f"即将重命名 {len(all_pairs)} 个项目（{fc} 个文件, {dc} 个目录）。")

    if not args.yes:
        confirm = input("确认执行? (Y/n): ").strip().lower()
        if confirm not in ('y', ''):
            print("已取消。")
            return

    success, failed = execute_renames(all_pairs)

    op = {
        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'target_dir': resolve_path(args.target_dir),
        'mode': 'regex' if args.regex else 'replace',
        'pattern': args.pattern,
        'replacement': args.replace or '',
        'pairs': all_pairs,
    }
    undo_history.append(op)
    undo_history = undo_history[-MAX_HISTORY:]
    redo_history.clear()
    save_state()

    print(f"\n完成: {success} 个成功, {len(failed)} 个失败。")


def cli_undo(args):
    load_state()
    n = args.count or 1
    for i in range(n):
        if not undo_history:
            print(f"已撤销 {i} 次，无更多可撤销操作。")
            break
        ok, msg = undo_last_operation()
        print(f"  [{i+1}] {msg}")


def cli_redo(args):
    load_state()
    n = args.count or 1
    for i in range(n):
        if not redo_history:
            print(f"已重做 {i} 次，无更多可重做操作。")
            break
        ok, msg = redo_last_operation()
        print(f"  [{i+1}] {msg}")


def cli_history(args):
    load_state()
    if not undo_history and not redo_history:
        print("暂无操作历史。")
        return

    if undo_history:
        print("撤销栈:")
        for i, op in enumerate(reversed(undo_history), 1):
            print(f"  [{len(undo_history)-i}] {op['timestamp']} {op_summary(op)}")

    if redo_history:
        print("\n重做栈:")
        for i, op in enumerate(redo_history, 1):
            print(f"  [{i}] {op['timestamp']} {op_summary(op)}")


def _parse_extensions(ext_str):
    if not ext_str:
        return None
    return [e.strip() for e in ext_str.split(',') if e.strip()]


def build_cli_parser():
    parser = argparse.ArgumentParser(
        description='文件名批量替换/删除工具 — 支持 TUI 和 CLI 模式',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s                                # 启动 TUI 交互模式
  %(prog)s scan ./docs --ext .md -p "草稿" -r "终稿"    # 预览替换
  %(prog)s scan ./docs --ext .md -p '\\d+' -r "" --regex        # 预览正则删除数字
  %(prog)s exec ./docs --ext .md -p "草稿" -r "终稿" --yes      # 执行
  %(prog)s undo -c 2                      # 撤销最近 2 次操作
  %(prog)s redo                           # 重做
  %(prog)s history                        # 查看操作历史
        """
    )

    sub = parser.add_subparsers(dest='command')

    p_scan = sub.add_parser('scan', help='预览重命名结果')
    p_scan.add_argument('target_dir', help='目标目录')
    p_scan.add_argument('--pattern', '-p', required=True, help='查找的字符串或正则')
    p_scan.add_argument('--replace', '-r', default='', help='替换字符串（留空=删除）')
    p_scan.add_argument('--regex', action='store_true', help='使用正则表达式')
    p_scan.add_argument('--extensions', '--ext', '-e', default='', help='文件扩展名过滤，逗号分隔，如 .md,.txt')

    p_exec = sub.add_parser('exec', help='预览并执行重命名')
    p_exec.add_argument('target_dir', help='目标目录')
    p_exec.add_argument('--pattern', '-p', required=True, help='查找的字符串或正则')
    p_exec.add_argument('--replace', '-r', default='', help='替换字符串（留空=删除）')
    p_exec.add_argument('--regex', action='store_true', help='使用正则表达式')
    p_exec.add_argument('--extensions', '--ext', '-e', default='', help='文件扩展名过滤')
    p_exec.add_argument('--yes', '-y', action='store_true', help='跳过确认，直接执行')

    p_undo = sub.add_parser('undo', help='撤销最近的操作')
    p_undo.add_argument('--count', '-c', type=int, default=1, help='撤销次数 (默认 1)')

    p_redo = sub.add_parser('redo', help='重做已撤销的操作')
    p_redo.add_argument('--count', '-c', type=int, default=1, help='重做次数 (默认 1)')

    sub.add_parser('history', help='查看操作历史')

    return parser


# ─── Main ────────────────────────────────────────────────────────────────────

def main():
    if len(sys.argv) == 1:
        tui_loop()
        return

    parser = build_cli_parser()
    args = parser.parse_args()

    if args.command == 'scan':
        cli_scan(args)
    elif args.command == 'exec':
        cli_execute(args)
    elif args.command == 'undo':
        cli_undo(args)
    elif args.command == 'redo':
        cli_redo(args)
    elif args.command == 'history':
        cli_history(args)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
