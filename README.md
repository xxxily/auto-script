# Auto-Script 🔧

一套日常文件管理与清理的 Python 脚本工具集，每个脚本都遵循 **TUI 交互 + CLI 自动化** 双模式设计，内置备份/撤销闭环，安全开箱即用。

## 快速开始

```bash
# 克隆仓库
git clone https://github.com/xxxily/auto-script.git
cd auto-script

# 统一入口启动（交互式菜单）
python run.py

# 或者直接运行单个脚本
python clean_md_ads.py
python cleanup_tools.py
python doc_to_md_converter.py
python rename_filenames.py
```

## 工具列表

| 脚本 | 版本 | 功能 |
|------|------|------|
| `run.py` | - | 统一入口，自动发现所有脚本，提供交互式菜单和 CLI 快捷调用 |
| `clean_md_ads.py` | v4.0 | 清除 Markdown 文件中的超链接，含自动备份/撤销和强力模式 |
| `cleanup_tools.py` | v1.0 | 按名称或 Glob 模式批量匹配并清理文件/目录，带显式备份 |
| `doc_to_md_converter.py` | v1.0 | 将 .doc/.docx 等文档批量转换为 Markdown，异步并发处理 |
| `rename_filenames.py` | v2.0 | 批量替换/删除文件名内容，支持字符串和正则，持久化撤销/重做 |

## 使用方式

每个脚本都支持两种运行模式：

### TUI 交互模式（默认）

不带参数直接运行，进入彩色菜单界面：

```bash
python clean_md_ads.py
```

### CLI 命令行模式

通过子命令和参数进行自动化调用：

```bash
# 预览扫描（不修改文件）
python clean_md_ads.py scan ./docs

# 执行清理（自动备份）
python clean_md_ads.py clean ./docs --dry-run

# 撤销最近一次操作
python clean_md_ads.py restore ./docs

# 查看帮助
python clean_md_ads.py --help
```

统一入口也支持 CLI 快捷调用：

```bash
# 直接通过名称启动任意脚本
python run.py clean_md_ads

# 查看可用脚本列表
python run.py list
```

## 设计原则

- **双模式**：每个脚本同时支持交互式 TUI 和自动化 CLI
- **安全优先**：任何修改操作前必须预览，操作时自动备份，支持完整撤销
- **零依赖**：优先使用 Python 标准库，确保开箱即用（仅 doc_to_md 需要 `markitdown`）
- **递归遍历**：默认递归处理子目录，自动忽略无关路径（`.git`、`node_modules`、`bak` 等）
- **历史记录**：关键操作持久化状态文件，退出后仍可继续撤销或重试

## 目录结构

```
.
├── run.py                    # 统一入口
├── clean_md_ads.py           # Markdown 链接清理工具
├── cleanup_tools.py          # 批量文件清理工具
├── doc_to_md_converter.py    # 文档转 Markdown 转换器
├── rename_filenames.py       # 文件名批量替换工具
├── docs/                     # 文档与开发规范
│   ├── development_guidelines.md
│   └── *.md                  # 各脚本配套文档
├── bak/                      # 备份目录（已忽略，不会提交）
└── .gitignore
```

## 开发规范

所有新脚本应遵循 `docs/development_guidelines.md` 中定义的设计准则，核心要求：
- 脚本顶部写清 docstring（第一行为功能简述，供 `run.py` 自动发现）
- 同时实现 TUI 和 CLI 入口
- 使用 ANSI 配色输出（青色标题、绿色成功、红色错误）
- 提供 scan → exec → restore 操作闭环

## License

MIT
