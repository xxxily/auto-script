# clean_md_ads.py — Markdown 超链接批量清理工具

清除 Markdown 文件中的所有 `[文本](URL)` 超链接，保留纯文本。不限域名，自动递归子目录，含备份/撤销闭环，支持强力模式。

## 核心特性

- **不限域名**：匹配任意 `https://...` 或 `http://...` 链接
- **两种清理模式**：
  - **普通模式**：仅移除链接标记，提取纯文本 → `[诚信](url)` → `诚信`
  - **强力模式**：文本本身是 URL 时整段删除 → `[demo.com](url)` → 空
- **自动备份**：备份到文件同目录下的 `bak/` 子目录，出错可恢复
- **撤销闭环**：按操作日志逐次回退，普通/强力操作分别记录
- **智能遍历**：递归子目录，自动忽略 `.git`、`node_modules`、`bak`、`.DS_Store` 等无关目录
- **双模式**：CLI 参数 + TUI 交互（默认路径为 `./`）

## 安装

Python 3.6+，无需第三方库。

```bash
chmod +x ~/work/script/clean_md_ads.py
```

## 普通模式 vs 强力模式

| 原始内容 | 普通模式 | 强力模式 |
|---|---|---|
| `[诚信](https://lz13.cn/x)` | `诚信` | `诚信` |
| `[demo.com](https://demo.com/abc)` | `demo.com` | *(整段删除)* |
| `[www.example.org](https://example.org)` | `www.example.org` | *(整段删除)* |
| `[google.com](http://google.com)` | `google.com` | *(整段删除)* |

强力模式识别 URL 文本的规则：以 `http://`、`https://`、`www.` 开头，或形如 `域名.com/` 的文本。

## CLI 使用

### 扫描预览

```bash
clean_md_ads.py scan                        # 扫描当前目录
clean_md_ads.py scan --force                # 强力模式预览
clean_md_ads.py scan /path/to/dir           # 指定目录
```

### 执行清理

```bash
clean_md_ads.py clean                       # 普通清理，自动备份
clean_md_ads.py clean --force               # 强力清理
clean_md_ads.py clean --dry-run /path       # 仅预览
clean_md_ads.py clean --dry-run --force /path
```

### 撤销

```bash
clean_md_ads.py restore                     # 撤销当前目录最近一次操作
clean_md_ads.py restore /path/to/dir        # 撤销指定目录
```

多路径支持：

```bash
clean_md_ads.py scan dir1 dir2 file.md
clean_md_ads.py clean --force path.md /some/dir
clean_md_ads.py restore /some/dir
```

## TUI 交互模式

无参数启动：

```bash
clean_md_ads.py
```

菜单：
```
1. 扫描预览 [./]
2. 执行清理并备份 [./]           ← 普通模式
3. 执行清理并备份（强力模式）[./] ← 强力模式
4. 撤销最近一次清理
5. 退出
```

路径输入默认值为 `./`，直接回车即可。

## 备份机制

每个被处理文件的同目录下自动创建 `bak/`：

```
your_dir/
├── subA/
│   ├── article1.md         ← 处理后
│   └── bak/
│       ├── article1.md     ← 原始备份
│       └── .clean_log.json ← 操作日志
├── subB/
│   └── bak/
│       └── ...
└── root.md
    └── bak/
        └── ...
```

- 每层目录独立维护 `bak/` 和日志
- `clean` 和 `force_clean` 分别记录，可分别撤销
- 可多次执行撤销，逐次回退历史操作
- `bak/` 目录自动排除，不会二次处理

## 忽略目录

自动跳过：`.git`、`.svn`、`.hg`、`.next`、`.nuxt`、`.cache`、`.DS_Store`、`node_modules`、`__pycache__`、`.venv`、`venv`、`dist`、`build`、`.idea`、`.vscode`、`target`、`vendor`、`.tox`、`.mypy_cache`、`bak`、以及所有 `.` 开头的隐藏目录。
