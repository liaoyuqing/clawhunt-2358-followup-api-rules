"""卫生回归用例：证据日志里不得出现本机绝对路径与其它红线内容。

这条用例是为了防止「生成器把环境变量里的本机路径写进日志」再次发生：
pytest 的 metadata 插件会把 JDK 目录变量之类的值原样打进日志头部，
所以只脱敏仓库根/解释器前缀是不够的——必须按「盘符形态」通用脱敏。

样例路径用字符串拼接构造，避免本文件自身被卫生检查命中。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from sanitize import find_paths, sanitize  # noqa: E402

CHECKS_DIR = REPO_ROOT / "docs" / "checks"

_D = "D" + ":"
_E = "E" + ":"
_F = "F" + ":"
_S = "\\"


def _samples() -> list[str]:
    return [
        f"metadata: {{'JDK_HOME': '{_D}{_S}{_S}dev{_S}{_S}jdk-17'}}",
        f"at {_E}{_S}work{_S}repo{_S}tests{_S}conftest.py:27",
        f"config {_D}/work/repo/app.py loaded",
        f'traceback (most recent call last): File "{_F}{_S}tmp{_S}x.py", line 3',
    ]


@pytest.mark.parametrize("sample", _samples())
def test_any_drive_letter_path_is_redacted(sample):
    """任意盘符路径都要被脱敏，不依赖于它是哪个环境变量。"""

    assert find_paths(sample), "样例本身应含盘符路径"
    assert find_paths(sanitize(sample)) == []


@pytest.mark.parametrize(
    "sample",
    [
        "see https://example.invalid/docs and http://host/path",
        "started_at: 2026-12-08T04:23:17.656473+00:00",
        "python: 3.11.9",
        "43 passed in 2.65s",
    ],
)
def test_non_paths_are_untouched(sample):
    """协议前缀、时间戳、版本号不能被误伤。"""

    assert find_paths(sample) == []
    assert sanitize(sample) == sample


def test_evidence_logs_have_no_absolute_paths():
    """docs/checks/ 下已生成的日志不得残留盘符绝对路径。"""

    if not CHECKS_DIR.exists():
        pytest.skip("尚未生成 docs/checks，跳过")

    logs = sorted(CHECKS_DIR.glob("*.log"))
    if not logs:
        pytest.skip("docs/checks 下没有日志，跳过")

    offenders = []
    for log in logs:
        text = log.read_text(encoding="utf-8", errors="replace")
        for found in find_paths(text):
            offenders.append(f"{log.name}: {found}")
    assert offenders == [], "证据日志里仍有本机绝对路径: " + "; ".join(offenders)


def test_hygiene_scanner_reads_non_utf8_files(tmp_path):
    """非 UTF-8（例如 PowerShell 重定向出的 UTF-16LE）文件也必须被扫到。"""

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from hygiene_check import scan  # noqa: E402

    sample = "log line: " + _D + _S + "scratch" + _S + "run.out"
    target = tmp_path / "capture.out"
    target.write_bytes(sample.encode("utf-16"))
    hits, count = scan(tmp_path)
    assert count == 1
    assert any(kind == "abs_path" for _, _, kind, _ in hits)
