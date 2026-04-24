# rename_filenames.py — 文件名批量替换/删除工具

对指定目录下所有文件名的部分内容进行批量替换或删除。

## 功能

- **递归遍历** — 自动深入子目录，自动忽略 `.git`、`node_modules` 等无关目录
- **扩展名过滤** — 指定只处理 `.md`、`.txt` 等特定类型的文件
- **两种替换模式** — 简单字符串替换 / 正则表达式替换（留空即删除）
- **预览先行** — 任何实际修改前，完整展示哪些文件会被重命名、哪些有冲突
- **持久化撤销/重做** — 最近 10 次操作保存在 JSON 中，退出后仍可 `undo` / `redo`
- **冲突检测** — 目标文件已存在 / 批量内同名碰撞自动标记冲突并跳过

## 安装

```bash
chmod +x rename_filenames.py
# 可选：加入 PATH
ln -s $(pwd)/rename_filenames.py /usr/local/bin/rename
```

## TUI 模式

直接运行：

```
./rename_filenames.py
```

菜单：
```
  0. 退出
  1. 字符串替换  [./]
  2. 正则替换     [./]
  3. 设置目录
  4. 设置文件扩展名过滤
  5. 撤销 (N 可撤销)
  6. 重做 (N 可重做)
  7. 查看操作历史
```

## CLI 模式

### 预览

```bash
# 将 "草稿" 替换为 "终稿"
./rename_filenames.py scan ./docs -p "草稿" -r "终稿"

# 删除文件名中的所有数字（正则）
./rename_filenames.py scan ./docs -p '\d+' -r "" --regex

# 只处理 .md 文件
./rename_filenames.py scan ./docs -e .md -p "v1" -r "v2"
```

### 执行

```bash
# 预览 + 交互确认
./rename_filenames.py exec ./docs -p "草稿" -r "终稿"

# 跳过确认，直接执行
./rename_filenames.py exec ./docs -p "草稿" -r "终稿" --yes

# 正则删除文件名中的日期部分
./rename_filenames.py exec ./docs -p '\d{8}_' -r "" --regex
```

### 撤销/重做

```bash
# 撤销最近 1 次操作
./rename_filenames.py undo

# 撤销最近 3 次
./rename_filenames.py undo -c 3

# 重做
./rename_filenames.py redo
./rename_filenames.py redo -c 2
```

### 查看历史

```bash
./rename_filenames.py history
```

## 撤销机制

操作历史持久化存储在 `~/.rename_filenames_state.json` 文件中：

- **启动** 时自动加载并校验（如果文件已被外部移动则标记状态）
- **每次操作** 后自动保存
- 最多保留最近 **10** 次操作
- 退出后仍可使用 `undo` / `redo` — 但超过 10 次的旧操作会被丢弃

## 与 clean_md_ads.py 的区别

| | `clean_md_ads.py` | `rename_filenames.py` |
|---|---|---|
| **操作对象** | 文件内容（清除 Markdown 链接） | 文件名（批量替换/删除） |
| **撤销方案** | 磁盘备份文件 + JSON 日志 | 持久化文件名映射（JSON） |
| **跨会话撤销** | 依赖备份文件存在 | 独立 JSON 文件，无需备份 |
| **冲突检测** | 无 | 目标已存在 + 批量内碰撞 |
| **正则支持** | 固定模式 | 字符串 + 正则 |

## 使用建议

1. 先 `scan` 预览，确认无误再 `exec`
2. 操作完成后随时可以 `undo` 反悔
3. CLI 模式下每次 `exec` 的撤销可在后续 TUI 中使用，反之亦然
4. 扩展 `max_history` 常量可调整历史记录上限
