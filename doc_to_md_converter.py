#!/usr/bin/env python3
"""
文档转 Markdown 转换器

将 .doc/.docx 等文件批量转换为 .md 格式（使用 markitdown 库）。
支持 CLI 参数模式和 TUI 交互模式。

核心特点:
  - 递归遍历目录，支持自定义文件扩展名过滤
  - 输出到扫描根目录的 md_output/ 子目录，保留子目录结构
  - 异步并发池处理（默认 5 并发，可配置）
  - 失败文件自动重试，支持手动重试失败项
  - 操作状态持久化（JSON），中断后可恢复
"""

import os
import sys
import json
import time
import argparse
import asyncio
import shutil
import subprocess
from datetime import datetime
from pathlib import PurePath
from dataclasses import dataclass, asdict
from typing import List, Optional

# ─── 常量 ────────────────────────────────────────────────────────────────────

IGNORED_DIRS = {
    'bak', '.git', '.svn', '.hg', '.next', '.nuxt',
    '.cache', '.DS_Store', 'node_modules', '__pycache__',
    '.venv', 'venv', 'dist', 'build', '.idea', '.vscode',
    'target', 'vendor', '.tox', '.mypy_cache',
}

DEFAULT_EXTENSIONS = ['.doc', '.docx']
STATE_FILE = os.path.expanduser('~/.doc_to_md_state.json')
MAX_RETRIES = 2

# ─── Rich support (with fallback) ────────────────────────────────────────────

try:
    from rich.console import Console
    from rich.progress import (
        Progress, SpinnerColumn, TextColumn, BarColumn,
        TaskProgressColumn, TimeElapsedColumn
    )
    from rich.table import Table
    from rich.panel import Panel
    from rich import box
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False


if not RICH_AVAILABLE:
    class Console:
        def print(self, *args, **kwargs):
            print(*args, **kwargs)
        def log(self, *args, **kwargs):
            print(*args, **kwargs)

    class Progress:
        def __init__(self, *args, **kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def add_task(self, description, total=None):
            return 0
        def update(self, task_id, advance=1, completed=None):
            self._count = getattr(self, '_count', 0) + 1
        def remove_task(self, task_id):
            pass

    class Table:
        def __init__(self, title=None, box=None):
            self.title = title
            self.columns = []
            self.rows = []
            self.col_styles = []
        def add_column(self, header, justify=None, style=None, **kwargs):
            self.columns.append(header)
            self.col_styles.append({'justify': justify, 'style': style})
        def add_row(self, *cells):
            self.rows.append(cells)
        def __str__(self):
            if not self.rows:
                return ''
            col_widths = [len(c) for c in self.columns]
            for row in self.rows:
                for i, cell in enumerate(row):
                    clean = str(cell).replace('[', '').replace(']', '')
                    col_widths[i] = max(col_widths[i], len(clean))
            sep = '+-' + '-+-'.join('-' * w for w in col_widths) + '-+'
            header = '| ' + ' | '.join(self.columns[i].ljust(col_widths[i]) for i in range(len(self.columns))) + ' |'
            lines = [self.title or '', sep, header, sep]
            for row in self.rows:
                cleaned = [str(c).replace('[', '').replace(']', '').replace('green', '').replace('red', '').replace('yellow', '').replace('cyan', '') for c in row]
                line = '| ' + ' | '.join(cleaned[i].ljust(col_widths[i]) for i in range(len(cleaned))) + ' |'
                lines.append(line)
            lines.append(sep)
            return '\n'.join(lines)

    class Panel:
        @staticmethod
        def fit(content, title=None):
            return content

    class Prompt:
        @staticmethod
        def ask(text, **kwargs):
            return input(text)

    class IntPrompt:
        @staticmethod
        def ask(text, **kwargs):
            s = input(text)
            try:
                return int(s)
            except ValueError:
                return kwargs.get('default', 5)

    class Confirm:
        @staticmethod
        def ask(text, **kwargs):
            return input(text).lower() == 'y'

console = Console(log_path=False, log_time_format="[%X]")

# ─── 数据类 ─────────────────────────────────────────────────────────────────

@dataclass
class Task:
    id: int
    source_path: str
    target_path: str
    status: str
    error: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    duration: Optional[float] = None
    retries: int = 0


# ─── 核心函数 ──────────────────────────────────────────────────────────────

def resolve_normalized(path_str: str) -> str:
    """规范化路径。"""
    path_str = path_str.strip().strip('"').strip("'")
    path_str = os.path.expanduser(path_str)
    return os.path.normpath(os.path.abspath(path_str))


def discover_doc_files(directory: str, extensions: Optional[List[str]] = None) -> List[str]:
    """递归扫描目录下所有指定扩展名的文件。"""
    directory = resolve_normalized(directory)
    if not os.path.isdir(directory):
        return []

    ext_set = set(DEFAULT_EXTENSIONS)
    if extensions:
        ext_set = {e if e.startswith('.') else f'.{e}' for e in extensions}

    files = []
    for root, dirs, filenames in os.walk(directory):
        parts = PurePath(root).parts
        if any(d in IGNORED_DIRS or d.startswith('.') for d in parts):
            continue
        dirs[:] = sorted([
            d for d in dirs
            if d not in IGNORED_DIRS and not d.startswith('.')
        ])
        for fn in filenames:
            if any(fn.lower().endswith(ext) for ext in ext_set):
                files.append(os.path.join(root, fn))
    return sorted(files)


def calc_target_path(source_path: str, base_dir: str) -> str:
    """计算目标 .md 文件路径。

    /path/to/file.docx → /path/to/md_output/file.md
    /path/to/sub/file.docx → /path/to/md_output/sub/file.md
    """
    md_output_dir = os.path.join(base_dir, 'md_output')
    rel_to_base = os.path.relpath(source_path, base_dir)
    rel_dir = os.path.dirname(rel_to_base)

    if rel_dir:
        sub_dir = os.path.join(md_output_dir, rel_dir)
        target = os.path.join(sub_dir, os.path.splitext(os.path.basename(source_path))[0] + '.md')
    else:
        target = os.path.join(md_output_dir, os.path.splitext(os.path.basename(source_path))[0] + '.md')

    return target


def build_tasks(source_dir: str, recreate: bool = False, extensions: Optional[List[str]] = None) -> List[Task]:
    """构建待处理任务列表。"""
    source_dir = resolve_normalized(source_dir)
    files = discover_doc_files(source_dir, extensions=extensions)

    tasks = []
    task_id = 1
    for fp in files:
        target = calc_target_path(fp, source_dir)
        if os.path.exists(target) and not recreate:
            status = 'skipped'
        else:
            status = 'pending'
        tasks.append(Task(
            id=task_id,
            source_path=fp,
            target_path=target,
            status=status,
        ))
        task_id += 1

    return tasks


def convert_single_file(task: Task) -> Task:
    """执行单个文件转换，内置重试机制。"""
    task.start_time = time.time()
    task.retries = 0

    for attempt in range(MAX_RETRIES + 1):
        task.status = 'running'
        task.retries = attempt

        try:
            target_dir = os.path.dirname(task.target_path)
            os.makedirs(target_dir, exist_ok=True)
            source_ext = os.path.splitext(task.source_path)[1].lower()

            if source_ext == '.doc':
                if sys.platform == 'darwin':
                    result = subprocess.run(
                        ['textutil', '-convert', 'txt', '-stdout', task.source_path],
                        capture_output=True, check=True, timeout=30,
                    )
                    content = result.stdout.decode('utf-8')
                elif shutil.which('antiword'):
                    result = subprocess.run(
                        ['antiword', '-m', 'utf-8', task.source_path],
                        capture_output=True, check=True, timeout=30,
                    )
                    content = result.stdout.decode('utf-8')
                else:
                    task.status = 'failed'
                    task.error = '.doc 文件需要 macOS (内置textutil) 或安装 antiword'
                    task.end_time = time.time()
                    task.duration = task.end_time - task.start_time
                    return task
            else:
                from markitdown import MarkItDown
                converter = MarkItDown()
                md_result = converter.convert(task.source_path)
                content = md_result.text_content

            with open(task.target_path, 'w', encoding='utf-8') as f:
                f.write(content)

            task.status = 'success'
            task.end_time = time.time()
            task.duration = task.end_time - task.start_time
            return task

        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            if attempt < MAX_RETRIES:
                task.error = f'[{attempt+1}/{MAX_RETRIES}] 转换失败，等待重试...'
                time.sleep(1)
            else:
                raw_error = e.stderr.decode('utf-8', errors='ignore') if isinstance(e, subprocess.CalledProcessError) else str(e)
                task.status = 'failed'
                task.error = f'超时或命令失败: {raw_error[:200]}'

        except Exception as e:
            if attempt < MAX_RETRIES:
                task.error = f'[{attempt+1}/{MAX_RETRIES}] {str(e)[:100]}'
                time.sleep(1)
            else:
                task.status = 'failed'
                task.error = str(e)[:300]

    task.end_time = time.time()
    task.duration = task.end_time - task.start_time
    return task




# ─── 状态持久化 ─────────────────────────────────────────────────────────────

def save_state(tasks: List[Task]) -> None:
    data = {
        'tasks': [asdict(t) for t in tasks],
        'last_updated': datetime.now().isoformat(),
    }
    with open(STATE_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_state() -> List[Task]:
    if not os.path.exists(STATE_FILE):
        return []
    try:
        with open(STATE_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        tasks = []
        for td in data.get('tasks', []):
            task = Task(**td)
            if task.status == 'running':
                task.status = 'pending'
            tasks.append(task)
        return tasks
    except (json.JSONDecodeError, IOError):
        return []


def clear_state() -> None:
    if os.path.exists(STATE_FILE):
        os.remove(STATE_FILE)


def retry_failed(source_dir: str, concurrency: int = 5) -> None:
    """重试所有失败的任务。"""
    tasks = load_state()
    if not tasks:
        tui_status("无状态记录，请从状态文件恢复或重新执行转换")
        return

    failed = [t for t in tasks if t.status == 'failed']
    if not failed:
        tui_status("没有失败的任务")
        return

    source_dir = resolve_normalized(source_dir or os.path.dirname(failed[0].source_path))
    tui_error(f"找到 {len(failed)} 个失败文件，开始重试 (并发 {concurrency})...")

    # Convert with progress (reuse existing pipeline)
    _run_conversion_loop(failed, tasks, concurrency, source_dir)


# ─── TUI 辅助 ──────────────────────────────────────────────────────────────

def tui_input(prompt: str) -> str:
    return input(f'\033[1;32m{prompt}\033[0m').strip()


def tui_box(title: str, lines: List[str], width: int = 64) -> None:
    border = "\033[1;36m+" + "-" * (width - 2) + "+\033[0m"
    print(f"\n{border}")
    print(f"\033[1;36m{title.center(width - 2)}\033[0m")
    print(border)
    for line in lines:
        print(f"  {line}")
    print(border)


def tui_menu(title: str, options: List[str]) -> int:
    print(f"\n\033[1;36m{'='*64}\033[0m")
    print(f"\033[1;33m{title}\033[0m")
    print(f"\033[1;36m{'='*64}\033[0m")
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


def tui_status(msg: str) -> None:
    print(f"\n\033[1;33m▸ {msg}\033[0m")


def tui_success(msg: str) -> None:
    print(f"\n\033[1;32m✓ {msg}\033[0m")


def tui_error(msg: str) -> None:
    print(f"\n\033[1;31m✗ {msg}\033[0m")


def _rel_path(fp: str, base: str) -> str:
    return os.path.relpath(fp, base)


# ─── TUI 主循环 ────────────────────────────────────────────────────────────

def tui_loop():
    target_dir = './'
    concurrency = 5
    recreate = False
    extensions = list(DEFAULT_EXTENSIONS)

    print("\033[2J\033[H")
    tui_box("文档转 Markdown 转换器", [
        "基于 markitdown 库，支持多种文件格式",
        "递归扫描，输出到扫描根目录的 md_output/",
        "异步并发池处理，失败文件自动重试",
        "操作状态持久化，退出后仍可继续",
    ])

    while True:
        mode_label = "\033[1;32m开启\033[0m" if recreate else "关闭"
        ext_display = '全部' if not extensions else ','.join(extensions)
        options = [
            "退出",
            "设置目录      [{}]".format(target_dir),
            "设置并发数      [{}]".format(concurrency),
            "Recreate 模式    [{}]".format(mode_label),
            "设置文件类型    [{}]".format(ext_display),
            "预览(scan)文件列表",
            "执行转换",
            "重试失败文件",
            "清除状态",
        ]

        choice = tui_menu("主菜单", options)

        if choice == 0:
            print("  再见。")
            break

        elif choice == 1:
            raw = tui_input(f"请输入目标目录 (Enter = {target_dir}): ")
            if raw:
                resolved = resolve_normalized(raw)
                if os.path.isdir(resolved):
                    target_dir = raw
                    tui_success(f"目录已设为: {resolved}")
                else:
                    tui_error(f"目录不存在: {resolved}")

        elif choice == 2:
            raw = tui_input(f"请输入并发数 (Enter = {concurrency}): ")
            if raw:
                try:
                    val = int(raw)
                    if val >= 1:
                        concurrency = val
                        tui_success(f"并发数已设为: {val}")
                    else:
                        tui_error("并发数必须 >= 1")
                except ValueError:
                    tui_error("请输入有效数字")

        elif choice == 3:
            recreate = not recreate
            label = "开启" if recreate else "关闭"
            tui_success(f"Recreate 模式已{label}")

        elif choice == 4:
            raw = tui_input(
                f"请输入扩展名（逗号分隔，如 .doc,.docx,.pptx；留空=全部，Enter = 当前): "
            )
            if raw or extensions:
                extensions = [e.strip() for e in raw.split(',') if e.strip()] if raw.strip() else []
                label = ','.join(extensions) if extensions else '全部'
                tui_success(f"文件类型已设为: {label}")

        elif choice == 5:
            resolved = resolve_normalized(target_dir)
            files = discover_doc_files(resolved, extensions=extensions if extensions else None)
            if not files:
                tui_status("未找到匹配的文件")
                continue

            print(f"\n\033[1;36m{'='*70}\033[0m")
            print(f"\033[1;33m  发现 {len(files)} 个文件\033[0m")
            print(f"\033[1;36m{'='*70}\033[0m")

            for i, fp in enumerate(files, 1):
                target = calc_target_path(fp, resolved)
                rel_src = _rel_path(fp, resolved)
                rel_tgt = _rel_path(target, resolved)
                exists = os.path.exists(target)
                skip_flag = f" \033[1;33m[跳过]\033[0m" if (exists and not recreate) else ""
                print(f"  {i:3d}. {rel_src}{skip_flag}")
                print(f"       → {rel_tgt}")

            print()

        elif choice == 6:
            resolved = resolve_normalized(target_dir)
            files = discover_doc_files(resolved, extensions=extensions if extensions else None)
            if not files:
                tui_status("未找到匹配的文件")
                continue

            tasks = build_tasks(resolved, recreate=recreate, extensions=extensions if extensions else None)
            pending = [t for t in tasks if t.status == 'pending']
            skipped = [t for t in tasks if t.status == 'skipped']

            if not pending:
                tui_status("所有文件已存在（打开 Recreate 可强制重新转换）")
                continue

            print(f"\n\033[1;36m{'='*70}\033[0m")
            print(f"\033[1;33m  共 {len(tasks)} 个文件, 待转换 {len(pending)}, 跳过 {len(skipped)}\033[0m")
            print(f"\033[1;36m{'='*70}\033[0m")

            for t in tasks:
                rel_src = _rel_path(t.source_path, resolved)
                rel_tgt = _rel_path(t.target_path, resolved)
                if t.status == 'skipped':
                    print(f"  [{t.id}] {rel_src}")
                    print(f"       → {rel_tgt} \033[1;33m[目标已存在，跳过]\033[0m")
                else:
                    print(f"  [{t.id}] {rel_src}")
                    print(f"       → {rel_tgt}")

            print()
            confirm = tui_input(f"确认执行转换 ({len(pending)} 个文件, 并发 {concurrency})? (Y/n): ")
            if confirm.lower() not in ('y', ''):
                tui_status("已取消")
                continue

            tasks_for_run = [t for t in tasks if t.status == 'pending']
            _run_conversion_loop(tasks_for_run, concurrency, resolved)

        elif choice == 7:
            failed_tasks = load_state()
            failed_tasks = [t for t in failed_tasks if t.status == 'failed']
            if not failed_tasks:
                tui_status("没有失败的任务需要重试")
                continue

            tui_status(f"找到 {len(failed_tasks)} 个失败的转换，开始重试...")
            for ft in failed_tasks:
                print(f"  - {_rel_path(ft.source_path, resolved)}")
            print()
            confirm = tui_input(f"确认重试 {len(failed_tasks)} 个文件? (Y/n): ")
            if confirm.lower() not in ('y', ''):
                tui_status("已取消")
                continue

            for ft in failed_tasks:
                ft.status = 'pending'
                ft.error = None
            _run_conversion_loop(failed_tasks, concurrency, resolved)

        elif choice == 8:
            if os.path.exists(STATE_FILE):
                os.remove(STATE_FILE)
                tui_success("状态已清除")
            else:
                tui_status("无状态文件")

        input("\n  按回车继续...")


def _run_conversion_loop(pending_tasks: List[Task], concurrency: int, source_dir: str) -> None:
    if not pending_tasks:
        tui_status("没有待转换的任务")
        return

    tui_status(f"开始转换 {len(pending_tasks)} 个文件...")

    async def _run_async():
        semaphore = asyncio.Semaphore(concurrency)

        if RICH_AVAILABLE:
            with Progress(
                SpinnerColumn(),
                TextColumn("[cyan]{task.description}"),
                BarColumn(bar_width=30),
                TaskProgressColumn(text_format="[green]{task.completed}/{task.total}[/green] ({task.percentage:.0f}%)"),
                TimeElapsedColumn(),
                console=console,
                expand=True,
            ) as progress:
                overall = progress.add_task("总进度 ", total=len(pending_tasks))

                async def sem_task(task):
                    async with semaphore:
                        name = os.path.basename(task.source_path)
                        if len(name) > 30:
                            name = name[:27] + "…"
                        console.log(f"[cyan]→ {name}[/cyan]")
                        await asyncio.get_event_loop().run_in_executor(
                            None, convert_single_file, task
                        )
                        if task.status == 'success':
                            console.log(f"[green]✓[/green] {name}")
                        else:
                            console.log(f"[red]✗[/red] {name}: {task.error}")
                        progress.update(overall, advance=1)

                await asyncio.gather(*(sem_task(t) for t in pending_tasks))
        else:
            for idx, task in enumerate(pending_tasks, 1):
                result = convert_single_file(task)
                status_color = '32' if result.status == 'success' else '31'
                status_label = "成功" if result.status == 'success' else f"失败: {result.error}"
                dur = f"{result.duration:.1f}s" if result.duration else '-'
                name = os.path.basename(result.source_path)
                print(f"\033[1;{status_color}m  [{idx}/{len(pending_tasks)}] {name} ({dur}) {status_label}\033[0m")

    asyncio.run(_run_async())

    save_state(pending_tasks)

    success_count = sum(1 for t in pending_tasks if t.status == 'success')
    failed_count = sum(1 for t in pending_tasks if t.status == 'failed')
    total_elapsed = sum(t.duration or 0 for t in pending_tasks if t.duration)

    tui_success(f"转换完成: 成功 {success_count}, 失败 {failed_count}, 总用时 {total_elapsed:.1f}s")

    if failed_count:
        print(f"\n\033[1;31m失败文件 ({failed_count}):")
        for t in pending_tasks:
            if t.status == 'failed':
                print(f"    {_rel_path(t.source_path, source_dir)}: {t.error}")
        print('\033[0m')

    if RICH_AVAILABLE:
        table = Table(box=box.ROUNDED)
        table.add_column("状态", justify="center")
        table.add_column("耗时", justify="right")
        table.add_column("文件", style="white")
        for t in pending_tasks:
            status_color = "green" if t.status == "success" else "red"
            duration = f"{t.duration:.1f}s" if t.duration else "-"
            rel = _rel_path(t.source_path, source_dir)
            if len(rel) > 60:
                rel = "..." + rel[-57:]
            status = '成功' if t.status == 'success' else f'失败(重试{t.retries or 0}次)'
            table.add_row(f"[{status_color}]{status}[/{status_color}]", duration, rel)
        console.print(table)


# ─── CLI 模式 ──────────────────────────────────────────────────────────────


def cli_scan(args):
    source_dir = resolve_normalized(args.path)
    if not os.path.isdir(source_dir):
        print(f"\033[1;31m✗ 目录不存在: {source_dir}\033[0m")
        return

    exts = _parse_ext(args.ext)
    files = discover_doc_files(source_dir, extensions=exts if exts else None)
    if not files:
        print("未找到匹配文件。")
        return

    print(f"\n\033[1;36m{'='*70}\033[0m")
    print(f"\033[1;33m  发现 {len(files)} 个文件\033[0m")
    print(f"\033[1;36m{'='*70}\033[0m")

    for i, fp in enumerate(files, 1):
        target = calc_target_path(fp, source_dir)
        rel_src = _rel_path(fp, source_dir)
        rel_tgt = _rel_path(target, source_dir)
        exists = os.path.exists(target)
        flag = f" \033[1;33m[跳过]\033[0m" if (exists and not args.recreate) else ""
        print(f"  {i:3d}. {rel_src}{flag}")
        print(f"       → {rel_tgt}")

    print()
    print(f"共 {len(files)} 个文件。")


def cli_convert(args):
    source_dir = resolve_normalized(args.path)
    if not os.path.isdir(source_dir):
        print(f"\033[1;31m✗ 目录不存在: {source_dir}\033[0m")
        return

    exts = _parse_ext(args.ext)
    files = discover_doc_files(source_dir, extensions=exts if exts else None)
    if not files:
        print("未找到匹配文件。")
        return

    recreate = getattr(args, 'recreate', False)
    concurrency = getattr(args, 'concurrency', 5)

    tasks = build_tasks(source_dir, recreate=recreate, extensions=exts if exts else None)
    pending = [t for t in tasks if t.status == 'pending']

    if not pending:
        print("  所有文件已存在（使用 --recreate 强制重新转换）。")
        return

    print(f"\n\033[1;36m{'='*70}\033[0m")
    print(f"\033[1;33m  共 {len(tasks)} 个文件, 待转换 {len(pending)}\033[0m")
    print(f"\033[1;36m{'='*70}\033[0m")

    for t in tasks:
        rel_src = _rel_path(t.source_path, source_dir)
        rel_tgt = _rel_path(t.target_path, source_dir)
        if t.status == 'skipped':
            print(f"  [{t.id}] {rel_src} \033[1;33m→ 跳过\033[0m")
        else:
            print(f"  [{t.id}] {rel_src}")
            print(f"       → {rel_tgt}")

    print()

    if not getattr(args, 'yes', False):
        confirm = input("\033[1;32m确认执行转换 (Y/n): \033[0m").strip().lower()
        if confirm not in ('y', ''):
            print("  已取消。")
            return

    _run_conversion_loop(pending, concurrency, source_dir)


def cli_retry(args):
    """从状态文件读取失败任务并重试。"""
    source_dir = resolve_normalized(args.path) if args.path else None
    failed_tasks = load_state()
    failed_tasks = [t for t in failed_tasks if t.status == 'failed']
    if not failed_tasks:
        print("没有失败的任务需要重试。")
        return

    concurrency = getattr(args, 'concurrency', 5)
    print(f"\n\033[1;31m找到 {len(failed_tasks)} 个失败文件:\033[0m")
    for ft in failed_tasks:
        print(f"  - {_rel_path(ft.source_path, source_dir or '.')}: {ft.error}")
    print()

    for ft in failed_tasks:
        ft.status = 'pending'
        ft.error = None

    if source_dir is None:
        source_dir = os.path.dirname(failed_tasks[0].source_path)

    print(f"\033[1;32m开始重试 ({len(failed_tasks)} 个, 并发 {concurrency})\033[0m")
    _run_conversion_loop(failed_tasks, concurrency, source_dir)


def _parse_ext(ext_str):
    if not ext_str:
        return None
    return [e.strip() for e in ext_str.split(',') if e.strip()]


def build_cli_parser():
    parser = argparse.ArgumentParser(
        description='文档转 Markdown 转换器 — 支持 TUI 和 CLI 模式',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s                                # 启动 TUI 交互模式
  %(prog)s scan ./docs                    # 预览待转换文件
  %(prog)s scan ./docs --ext .doc,.docx   # 指定文件类型
  %(prog)s convert ./docs                 # 执行转换（需确认）
  %(prog)s convert ./docs --ext .pdf,.docx --recreate  # 指定类型并强制重新转换
  %(prog)s convert ./docs -c 10 --yes     # 10 并发，跳过确认
  %(prog)s retry ./docs                   # 重试上次失败的文件
        """
    )
    parser.add_argument('--version', '-v', action='version', version='doc_to_md_converter v1.0')

    sub = parser.add_subparsers(dest='command')

    p_scan = sub.add_parser('scan', help='预览待转换文件列表')
    p_scan.add_argument('path', help='目标目录')
    p_scan.add_argument('--recreate', '-r', action='store_true', help='显示需重新转换的文件')
    p_scan.add_argument('--ext', '-e', default='', help='文件扩展名（逗号分隔，默认 .doc,.docx）')

    p_convert = sub.add_parser('convert', help='执行转换')
    p_convert.add_argument('path', help='目标目录')
    p_convert.add_argument('--ext', '-e', default='', help='文件扩展名（逗号分隔，默认 .doc,.docx）')
    p_convert.add_argument('--recreate', '-r', action='store_true', help='重新转换已存在的文件')
    p_convert.add_argument('--concurrency', '-c', type=int, default=5, help='并发数（默认 5）')
    p_convert.add_argument('--yes', '-y', action='store_true', help='跳过确认，直接执行')

    p_retry = sub.add_parser('retry', help='重试上次失败的文件')
    p_retry.add_argument('path', nargs='?', default=None, help='原扫描目录（可选，从状态文件读取）')
    p_retry.add_argument('--concurrency', '-c', type=int, default=5, help='并发数（默认 5）')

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
    elif args.command == 'convert':
        cli_convert(args)
    elif args.command == 'retry':
        cli_retry(args)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
