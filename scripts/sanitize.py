"""证据日志脱敏：把任意本机绝对路径替换成中性标记。

背景（红线）：docs/checks/ 会随仓库公开，日志里不能出现本机绝对路径。
早期版本只替换「仓库根目录 / Python 解释器 / venv 前缀」三种已知路径，
但 pytest 的 metadata 插件会把进程环境变量原样打进日志头部——
例如某台机器的 JAVA_HOME 指向一个带盘符的 JDK 目录，就直接泄漏了。

所以这里改成「按形态」脱敏：不管路径来自哪个环境变量、哪个工具，
只要形如 <盘符>:\... 或 <盘符>:/... 一律替换成 <path>。
不枚举变量名，换台机器换个变量也不会漏。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

#: 盘符开头的绝对路径。前面不能紧跟字母数字，避免把 http:// 之类的协议前缀误伤。
DRIVE_PATH_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s'\"<>|,;)\]]*")

#: UNC 路径（两个反斜杠 + 主机名 + 共享名）。同样按形态脱敏。
UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9._$-]+(?:\\[^\s'\"<>|,;)\]]*)?")

MARKER = "<path>"


def redact_paths(text: str) -> str:
    """把任意形态的本机绝对路径替换成 <path>。"""

    out = DRIVE_PATH_RE.sub(MARKER, text)
    out = UNC_PATH_RE.sub(MARKER, out)
    return out


def sanitize(text: str, repo_root: Path | str | None = None) -> str:
    """脱敏：先替换已知的三类路径，再按形态兜底替换任意盘符/UNC 路径。"""

    out = text
    if sys.executable:
        out = out.replace(sys.executable, "<python>")
    if sys.prefix:
        out = out.replace(sys.prefix, "<venv>")
    if repo_root is not None:
        for raw in (str(repo_root), str(repo_root).replace("/", "\\")):
            if raw:
                out = out.replace(raw, "<repo>")
    return redact_paths(out)


def find_paths(text: str) -> list[str]:
    """返回文本里残留的所有盘符/UNC 路径（卫生检查用，正常应为空）。"""

    return DRIVE_PATH_RE.findall(text) + UNC_PATH_RE.findall(text)
