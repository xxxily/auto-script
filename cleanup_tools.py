#!/usr/bin/env python3
"""
cleanup_tools.py — 批量删除文件/目录的工具 v1.0

功能:
- 根据确切名称或 Glob 模式批量匹配文件和目录。
- 将匹配项移动到目标起始目录下的显式备份目录中 (_cleanup_bak_YYYYMMDD_HHMMSS)。
- 在备份目录内生成 metadata.json 记录原始绝对路径。
- 提供“撤销/恢复”功能，可原路还原被移动的文件。
- 兼容 Windows 和 macOS。
- 支持 TUI 交互模式和 CLI 参数模式。
"""

import argparse
import datetime
import json
import os
import pathlib
import shutil
import sys
from collections import deque

# ─── 常量定义 ────────────────────────────────────────────────────────────────

BAK_PREFIX = "_cleanup_bak_"
METADATA_FILE = "metadata.json"
BAK_FILES_DIR = "files"

# ─── 核心逻辑 ────────────────────────────────────────────────────────────────


def resolve_path(path_str):
    path_str = path_str.strip().strip('"').strip("'")
    path_str = os.path.expanduser(path_str)
    return os.path.normpath(os.path.abspath(path_str))


def find_matches(target_dir, pattern):
    """
    在 target_dir 中查找匹配 pattern 的文件和目录。
    自动排除备份目录本身。
    """
    target_path = pathlib.Path(target_dir)
    matches = []

    # 使用 rglob 支持递归匹配，或者 glob 支持当前层级
    # 为了灵活性，我们尝试处理可能的通配符
    try:
        # 如果 pattern 包含 **/ 则自动切换为 rglob 风格逻辑
        if "**" in pattern:
            raw_matches = list(target_path.rglob(pattern.replace("**/", "")))
        else:
            # 默认使用通用匹配（包含递归查找所有层级匹配该模式的项）
            raw_matches = list(target_path.rglob(pattern))
    except Exception as e:
        print(f"  [错误] 匹配模式无效: {e}")
        return []

    # 过滤掉备份目录及其子内容
    for p in raw_matches:
        # 排除备份目录及其下的任何文件
        parts = p.relative_to(target_path).parts
        if any(part.startswith(BAK_PREFIX) for part in parts):
            continue
        matches.append(p.resolve())

    # 排序：先处理子项，后处理父项（如果是删除）
    # 但由于我们要移动，如果是移动父目录，子目录会自动跟着走
    # 所以我们需要先处理“最顶层”的匹配项，避免移动了父目录后找不到子项
    matches.sort(key=lambda x: len(x.parts))

    final_matches = []
    processed_paths = set()

    for m in matches:
        # 检查是否已经作为某个父目录的一部分被包含了
        is_sub_item = False
        for parent in processed_paths:
            try:
                m.relative_to(parent)
                is_sub_item = True
                break
            except ValueError:
                continue

        if not is_sub_item:
            final_matches.append(m)
            processed_paths.add(m)

    return final_matches


def execute_cleanup(target_dir, matches):
    """
    执行清理：创建备份目录并移动文件。
    """
    if not matches:
        return None, 0

    target_path = pathlib.Path(target_dir).resolve()
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_dir_name = f"{BAK_PREFIX}{timestamp}"
    bak_dir = target_path / bak_dir_name
    bak_files_root = bak_dir / BAK_FILES_DIR

    bak_dir.mkdir(parents=True, exist_ok=True)
    bak_files_root.mkdir(parents=True, exist_ok=True)

    metadata = {
        "timestamp": timestamp,
        "target_dir": str(target_path.resolve()),
        "operations": [],
    }

    count = 0
    for m in matches:
        try:
            rel_path = m.relative_to(target_path)
            dest_path = bak_files_root / rel_path

            # 确保目标父目录存在
            dest_path.parent.mkdir(parents=True, exist_ok=True)

            # 移动
            shutil.move(str(m), str(dest_path))

            metadata["operations"].append(
                {
                    "original_path": str(m),
                    "rel_path": str(rel_path),
                    "bak_path": str(dest_path),
                }
            )
            count += 1
        except Exception as e:
            print(f"  [失败] 无法移动 {m}: {e}")

    # 保存元数据
    with open(bak_dir / METADATA_FILE, "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    return str(bak_dir), count


def execute_restore(bak_dir):
    """
    根据 metadata.json 恢复文件。
    """
    bak_path = pathlib.Path(bak_dir)
    meta_path = bak_path / METADATA_FILE

    if not meta_path.exists():
        return False, "备份目录中未找到 metadata.json"

    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            metadata = json.load(f)
    except Exception as e:
        return False, f"读取元数据失败: {e}"

    success_count = 0
    fail_count = 0

    # 恢复时按记录顺序的反序（或者说原本的结构深度）来操作可能更稳妥
    # 但因为我们移动时是保持了结构的，所以直接按记录原路移回即可
    for op in reversed(metadata["operations"]):
        orig = op["original_path"]
        curr = op["bak_path"]

        if not os.path.exists(curr):
            print(f"  [警告] 备份文件不存在: {curr}")
            fail_count += 1
            continue

        # 确保原始目录存在
        os.makedirs(os.path.dirname(orig), exist_ok=True)

        try:
            if os.path.exists(orig):
                print(f"  [警告] 目标路径已存在，跳过: {orig}")
                fail_count += 1
                continue

            shutil.move(curr, orig)
            success_count += 1
        except Exception as e:
            print(f"  [错误] 恢复 {orig} 失败: {e}")
            fail_count += 1

    return True, f"恢复完成: {success_count} 个成功, {fail_count} 个失败"


# ─── TUI 辅助函数 ────────────────────────────────────────────────────────────


def tui_print_box(title, lines, width=70):
    border = f"\033[1;36m+{'-' * (width - 2)}+\033[0m"
    print(f"\n{border}")
    print(f"\033[1;36m| {title.center(width - 4)} |\033[0m")
    print(border)
    for line in lines:
        print(f"  {line}")
    print(border)


def tui_input(prompt):
    return input(f"\033[1;32m{prompt}\033[0m").strip()


def tui_menu(title, options):
    print(f"\n\033[1;36m{'=' * 70}\033[0m")
    print(f"\033[1;33m{title}\033[0m")
    print(f"\033[1;36m{'=' * 70}\033[0m")
    for i, opt in enumerate(options):
        print(f"  {i}. {opt}")
    print()
    max_choice = len(options) - 1
    while True:
        raw = tui_input(f"选择 (0-{max_choice}, q 退出): ")
        if raw.lower() in ("q", "quit", "exit"):
            return 0
        if raw.isdigit() and 0 <= int(raw) <= max_choice:
            return int(raw)
        print("  无效选择，请重试。")


def find_all_bak_dirs(target_dir):
    target_path = pathlib.Path(target_dir)
    baks = sorted(target_path.glob(f"{BAK_PREFIX}*"), reverse=True)
    return [str(b) for b in baks if b.is_dir()]


# ─── 主循环与入口 ──────────────────────────────────────────────────────────────


def tui_loop():
    target_dir = "./"
    pattern = ""

    print("\033[2J\033[H")
    tui_print_box(
        "批量清理工具 (Cleanup Tools) v1.0",
        [
            "功能：按名称或通配符匹配，并将文件移动到显式备份目录",
            "安全：支持跨平台恢复，执行前强制预览",
            "提示：若不再需要备份，请手动删除生成目录",
        ],
    )

    while True:
        choice = tui_menu(
            "主菜单",
            [
                "退出",
                f"扫描预览 [{target_dir}] (模式: {pattern or '未设置'})",
                f"执行清理 [{target_dir}] (模式: {pattern or '未设置'})",
                "设置目标目录",
                "设置匹配模式 (支持 Glob, 如 *.tmp, temp_*)",
                "撤销/恢复 (查找最近的备份)",
            ],
        )

        if choice == 0:
            print("  再见。")
            break

        elif choice == 1:
            if not pattern:
                print("  [错误] 请先设置匹配模式。")
                continue
            matches = find_matches(target_dir, pattern)
            print(f"\n  匹配到 {len(matches)} 个项:")
            for m in matches:
                rel = os.path.relpath(m, resolve_path(target_dir))
                tag = "[目录]" if os.path.isdir(m) else "[文件]"
                print(f"    {tag} {rel}")
            print(f"\n  共计 {len(matches)} 项。")

        elif choice == 2:
            if not pattern:
                print("  [错误] 请先设置匹配模式。")
                continue
            matches = find_matches(target_dir, pattern)
            if not matches:
                print("  未找到匹配项。")
                continue

            print(f"\n  即将清理 {len(matches)} 个项...")
            confirm = tui_input("确认执行并备份? (Y/n): ")
            if confirm.lower() in ("y", ""):
                bak_dir, count = execute_cleanup(target_dir, matches)
                print(f"\n\033[1;32m✓ 已将 {count} 个项移动至备份目录:\033[0m")
                print(f"  {bak_dir}")
                print(
                    "\n\033[1;33m提示：您可以手动检查该目录。如果确认不再需要，请手动将其彻底删除。"
                )
                print("若需恢复，请使用本脚本的“撤销/恢复”功能。\033[0m")
            else:
                print("  已取消操作。")

        elif choice == 3:
            raw = tui_input(f"请输入目录路径 (Enter = {target_dir}): ")
            if raw:
                if os.path.isdir(resolve_path(raw)):
                    target_dir = raw
                    print(f"  目录已设为: {resolve_path(raw)}")
                else:
                    print("  [错误] 目录不存在。")
            else:
                target_dir = "./"

        elif choice == 4:
            raw = tui_input("请输入匹配模式 (如 *.log, temp_dir): ")
            if raw:
                pattern = raw
                print(f"  模式已设为: {pattern}")

        elif choice == 5:
            baks = find_all_bak_dirs(target_dir)
            if not baks:
                print("  未找到可恢复的备份。")
                continue

            print("\n  找到以下备份:")
            for i, b in enumerate(baks):
                print(f"    {i}. {os.path.basename(b)}")

            idx_str = tui_input(f"请选择要恢复的编号 (默认 0, q 返回): ")
            if idx_str.lower() == "q":
                continue

            try:
                idx = int(idx_str or "0")
                if 0 <= idx < len(baks):
                    ok, msg = execute_restore(baks[idx])
                    if ok:
                        print(f"\n  \033[1;32m{msg}\033[0m")
                    else:
                        print(f"\n  \033[1;31m{msg}\033[0m")
                else:
                    print("  编号超出范围。")
            except ValueError:
                print("  输入无效。")

        input("\n  按回车键继续...")


def cli_main():
    parser = argparse.ArgumentParser(description="批量清理工具 (Cleanup Tools)")
    sub = parser.add_subparsers(dest="command", help="子命令")

    # Scan
    p_scan = sub.add_parser("scan", help="预览匹配项")
    p_scan.add_argument("target_dir", help="起始目录")
    p_scan.add_argument("-p", "--pattern", required=True, help="匹配模式 (Glob)")

    # Exec
    p_exec = sub.add_parser("exec", help="执行清理并备份")
    p_exec.add_argument("target_dir", help="起始目录")
    p_exec.add_argument("-p", "--pattern", required=True, help="匹配模式 (Glob)")
    p_exec.add_argument("-y", "--yes", action="store_true", help="跳过确认")

    # Restore
    p_restore = sub.add_parser("restore", help="恢复备份")
    p_restore.add_argument("bak_dir", help="备份目录路径")

    args = parser.parse_args()

    if args.command == "scan":
        matches = find_matches(args.target_dir, args.pattern)
        print(f"找到 {len(matches)} 个匹配项:")
        for m in matches:
            print(f"  {m}")

    elif args.command == "exec":
        matches = find_matches(args.target_dir, args.pattern)
        if not matches:
            print("未找到匹配项。")
            return

        if not args.yes:
            confirm = input(f"即将移动 {len(matches)} 个项到备份目录，确认? (Y/n): ")
            if confirm.lower() not in ("y", ""):
                print("已取消。")
                return

        bak_dir, count = execute_cleanup(args.target_dir, matches)
        print(f"已清理 {count} 个项。备份目录: {bak_dir}")

    elif args.command == "restore":
        ok, msg = execute_restore(args.bak_dir)
        print(msg)
    else:
        parser.print_help()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        tui_loop()
    else:
        cli_main()
