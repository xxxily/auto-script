#!/usr/bin/env python3
"""
脚本统一入口工具 (Unified Script Entry)

功能：
- 自动发现当前目录下的所有 Python 脚本工具
- 提取脚本顶部的文档字符串作为功能描述
- 提供交互式菜单和命令行快捷调用
"""

import os
import sys
import subprocess
import ast
from pathlib import Path

# 排除列表：不作为工具显示的脚本
EXCLUDED_SCRIPTS = {
    Path(__file__).name,
    "__init__.py",
    "setup.py"
}

# 排除目录
EXCLUDED_DIRS = {"bak", "__pycache__", ".git", "venv", ".venv"}

def get_script_description(file_path):
    """从 Python 脚本中提取第一个 docstring 作为描述"""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            tree = ast.parse(f.read())
            doc = ast.get_docstring(tree)
            if doc:
                return doc.split('\n')[0].strip()
    except Exception:
        pass
    return "无描述"

def discover_tools():
    """发现当前目录下的工具脚本"""
    tools = {}
    current_dir = Path(__file__).parent
    
    for item in current_dir.iterdir():
        if item.is_file() and item.suffix == '.py' and item.name not in EXCLUDED_SCRIPTS:
            tools[item.stem] = {
                "path": item,
                "name": item.stem,
                "desc": get_script_description(item)
            }
    return dict(sorted(tools.items()))

def print_menu(tools):
    """打印美化的菜单"""
    print("\n" + "="*50)
    print(f"{'可用脚本工具列表':^46}")
    print("="*50)
    
    for i, (key, info) in enumerate(tools.items(), 1):
        print(f" {i:2}. {info['name']:<25} - {info['desc']}")
    
    print("-" * 50)
    print(f" {'q':>2}. {'退出程序':<25}")
    print("="*50)

def main():
    tools = discover_tools()
    
    # 场景 1: 命令行直接指定脚本名运行 (例如: python run.py clean_md_ads --help)
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd in tools:
            script_path = tools[cmd]["path"]
            args = [sys.executable, str(script_path)] + sys.argv[2:]
            subprocess.run(args)
            return
        elif cmd in ["-h", "--help", "list"]:
            print_menu(tools)
            return

    # 场景 2: 交互式菜单
    while True:
        tools = discover_tools() # 重新发现以支持运行时添加脚本
        print_menu(tools)
        
        choice = input("\n请选择要运行的脚本编号或名称 (输入 q 退出): ").strip().lower()
        
        if choice == 'q':
            print("退出。")
            break
        
        # 处理编号选择
        selected_tool = None
        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(tools):
                selected_tool = list(tools.values())[idx]
        
        # 处理名称选择
        if not selected_tool and choice in tools:
            selected_tool = tools[choice]
            
        if selected_tool:
            print(f"\n🚀 正在启动: {selected_tool['name']}...")
            print("-" * 40)
            try:
                # 使用 subprocess 运行以保持环境隔离
                subprocess.run([sys.executable, str(selected_tool["path"])])
            except KeyboardInterrupt:
                print("\n用户中断运行。")
            except Exception as e:
                print(f"\n运行出错: {e}")
            print("-" * 40)
            input("按回车键返回主菜单...")
        else:
            print("\n❌ 无效的选择，请重新输入。")

if __name__ == "__main__":
    main()
