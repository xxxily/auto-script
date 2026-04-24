# DOC/DOCX 转 Markdown 转换器

将 `.doc`/`.docx` 文件批量转换为 `.md` 格式，基于 [markitdown](https://github.com/microsoft/markitdown) 库。

## 安装依赖

```bash
pip install markitdown rich
```

## CLI 模式

```bash
# 启动 TUI 交互模式（无参数时自动进入）
python3 doc_to_md_converter.py

# 预览待转换文件
python3 doc_to_md_converter.py scan ./docs

# 预览并显示已存在文件（跳过项）
python3 doc_to_md_converter.py scan ./docs --recreate

# 执行转换（需确认）
python3 doc_to_md_converter.py convert ./docs

# 重新转换已存在的文件
python3 doc_to_md_converter.py convert ./docs --recreate

# 10 并发，跳过确认直接执行
python3 doc_to_md_converter.py convert ./docs -c 10 --yes

# 查看版本
python3 doc_to_md_converter.py --version
```

## TUI 模式

直接运行无参数：

```bash
python3 doc_to_md_converter.py
```

主菜单选项：
- **设置目录** — 指定要扫描的目标目录
- **设置并发数** — 调整异步并发池大小（默认 5）
- **Recreate 模式** — 开关：是否覆盖已存在的 .md 文件
- **预览文件列表** — 扫描并显示所有 .doc/.docx 文件及对应的输出路径
- **执行转换** — 确认后开始批量转换，实时显示进度
- **清除状态** — 删除持久化状态文件

## 输出规则

源文件路径 → 输出路径：

```
/some/path/file.docx         → /some/path/md_output/file.md
/some/path/sub/file.docx     → /some/path/sub/md_output/file.md
/some/path/a/b/c/file.docx   → /some/path/a/b/c/md_output/file.md
```

- `md_output/` 目录会在每个源文件所在层级自动创建
- 若目标 `.md` 已存在则**跳过**（除非启用 `--recreate`）

## 状态持久化

转换进度自动保存到 `~/.doc_to_md_state.json`，中断后可恢复。

## 忽略目录

自动跳过以下目录及其内容：

```
bak, .git, .svn, .hg, .next, .nuxt, .cache, .DS_Store,
node_modules, __pycache__, .venv, venv, dist, build,
.idea, .vscode, target, vendor, .tox, .mypy_cache
```
