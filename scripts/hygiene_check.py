"""仓库卫生检查：确认公开仓库里没有本机绝对路径与凭据。

为什么需要它：证据日志是脚本生成的，而生成器可能把环境变量（如 JAVA_HOME
这类 JDK 目录变量）里带盘符的路径原样写进日志。靠人工扫一遍不够，
所以这里做成可复跑断言，扫描结果写 docs/checks/hygiene.log。

检查项（任一命中即 fail，退出码 1）：
1. 盘符绝对路径（任意 <盘符>:\\ 或 <盘符>:/ 形态）—— 与 scripts/sanitize.py 同一正则；
2. UNC 路径；
3. 平台密钥前缀、鉴权头字面量、回环地址、全零地址；
4. 40 位十六进制串（提交号的完整形态）；
5. 未填标记词。

注意：本文件自身在扫描范围内，所以敏感字面量都用字符串拼接构造，
不写字面形态，避免检查器把自己报成违规。

用法：
    python scripts/hygiene_check.py              # 扫全仓
    python scripts/hygiene_check.py docs/checks  # 只扫某个子目录
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from sanitize import find_paths, sanitize  # noqa: E402

SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules"}
SKIP_SUFFIX = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip", ".gz", ".tar", ".pdf", ".woff", ".woff2"}
#: 检查器自己的产物：它会把命中的行号与片段抄进日志，扫自己会自锁（旧日志永远脏）。
SKIP_NAMES = {"hygiene.log", "hygiene-offline.log"}

_LOOPBACK = "local" + "host" + "|127" + r"\.0\.0\.1|" + "0" + r"\.0\.0\.0"

#: 其余红线项。字面量一律拼接，避免自伤。
OTHER_CHECKS = [
    ("platform_key", re.compile("cp" + "h_[A-Za-z0-9]{8,}")),
    ("bearer_header", re.compile("Authorization" + r"\s*:\s*Bearer", re.IGNORECASE)),
    ("loopback", re.compile(r"\b(?:" + _LOOPBACK + r")\b", re.IGNORECASE)),
    ("long_hex", re.compile(r"\b[0-9a-f]{40}\b")),
    ("placeholder", re.compile(r"\b(?:" + "TO" + "DO|" + "FIX" + "ME|" + "XX" + "X" + r")\b")),
]


def _decode(raw: bytes) -> str:
    """非 UTF-8 文件也要扫：PowerShell 重定向产物默认是 UTF-16LE，漏扫等于留洞。"""

    for encoding in ("utf-8", "utf-16", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def iter_files(base: Path):
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIX:
            continue
        if path.name in SKIP_NAMES:
            continue
        yield path


def scan(base: Path) -> tuple[list[tuple[str, int, str, str]], int]:
    """返回 ((相对路径, 行号, 类型, 已脱敏片段) 列表, 扫描文件数)。"""

    hits: list[tuple[str, int, str, str]] = []
    count = 0
    for path in iter_files(base):
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        count += 1
        text = _decode(raw)
        rel = path.relative_to(REPO_ROOT).as_posix() if path.is_relative_to(REPO_ROOT) else str(path)
        for lineno, line in enumerate(text.splitlines(), start=1):
            for found in find_paths(line):
                hits.append((rel, lineno, "abs_path", sanitize(found)[:80]))
            for name, pattern in OTHER_CHECKS:
                found = pattern.search(line)
                if found:
                    hits.append((rel, lineno, name, sanitize(found.group(0))[:80]))
    return hits, count


def main(argv: list[str]) -> int:
    target = Path(argv[1]) if len(argv) > 1 else REPO_ROOT
    if not target.is_absolute():
        target = REPO_ROOT / target

    hits, count = scan(target)
    rel_target = target.relative_to(REPO_ROOT).as_posix() if target.is_relative_to(REPO_ROOT) else str(target)

    lines = [
        "# hygiene check",
        f"# target: {rel_target}",
        f"# files_scanned: {count}",
        f"# hits: {len(hits)}",
        "",
    ]
    for rel, lineno, kind, sample in hits:
        lines.append(f"{rel}:{lineno}: {kind}: {sample}")
    if not hits:
        lines.append("clean: 未发现本机绝对路径、凭据、回环地址、40 位十六进制串或未填标记词")

    out_dir = REPO_ROOT / "docs" / "checks"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "hygiene.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    for rel, lineno, kind, sample in hits:
        print(f"[HIT] {rel}:{lineno} {kind} {sample}")
    print(f"files_scanned={count} hits={len(hits)}")
    return 0 if not hits else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
