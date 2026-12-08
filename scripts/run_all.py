"""一键复跑入口：建表 → 跑测试 → 导出机器可读证据。

用法（在仓库根目录）：
    python scripts/run_all.py

连接串只从环境变量读：
    SALES_DATABASE_URL         应用连接串（默认与 SALES_TEST_DATABASE_URL 同源）
    SALES_TEST_DATABASE_URL    测试连接串，缺省复用 SALES_DATABASE_URL
    SALES_EVIDENCE_DIR         证据输出目录，缺省 docs/checks

产出：
    docs/checks/ac-states.log      逐条 AC 的判据与实测值（机器可读）
    docs/checks/pytest-full.log    完整测试输出
    docs/checks/db-facts.log       数据库与表结构实测
    docs/checks/run-all.log        本脚本的总日志
退出码：0 全绿；非 0 表示某一步失败（细节在日志里）。
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# Windows 控制台默认 GBK，这里统一把标准输出切到 UTF-8，避免中文日志刷屏时报编码错误。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKS_DIR = REPO_ROOT / "docs" / "checks"

def sanitize(text: str) -> str:
    """把本机绝对路径替换成中性标记。

    证据日志会进公开仓库，机器上的绝对路径不应外泄（交付红线之一）。
    这里把仓库根目录与 Python 解释器路径替换成 <repo> / <python> / <venv>。
    """

    out = text
    if sys.executable:
        out = out.replace(sys.executable, "<python>")
    if sys.prefix:
        out = out.replace(sys.prefix, "<venv>")
    for raw in (str(REPO_ROOT), str(REPO_ROOT).replace("/", "\\")):
        if raw:
            out = out.replace(raw, "<repo>")
    return out


def run_step(title: str, argv: list[str], log_path: Path) -> tuple[int, str]:
    print(f"\n=== {title} ===")
    print("$ " + " ".join(str(a).replace(str(REPO_ROOT), "<repo>") for a in argv))
    child_env = dict(os.environ)
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        argv,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=child_env,
    )
    output = sanitize((proc.stdout or "") + (proc.stderr or ""))
    print(output[-4000:])
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(output, encoding="utf-8")
    return proc.returncode, output


def main() -> int:
    database_url = os.environ.get("SALES_DATABASE_URL") or os.environ.get("SALES_TEST_DATABASE_URL") or ""
    if not database_url:
        print("缺少环境变量 SALES_DATABASE_URL（见 README「准备测试库」）")
        return 2

    os.environ["SALES_DATABASE_URL"] = database_url
    os.environ.setdefault("SALES_TEST_DATABASE_URL", database_url)
    evidence_dir = Path(os.environ.get("SALES_EVIDENCE_DIR") or (REPO_ROOT / "docs" / "checks"))
    evidence_dir.mkdir(parents=True, exist_ok=True)

    run_log = evidence_dir / "run-all.log"
    lines: list[str] = []
    started = datetime.now(timezone.utc).isoformat()
    lines.append(f"# clawhunt-2358 一键复跑日志")
    lines.append(f"# started_at: {started}")
    lines.append(f"# python: {sys.version.split()[0]}")
    lines.append(f"# evidence_dir: docs/checks")
    lines.append("")

    overall = 0

    code, out = run_step(
        "1/6 alembic upgrade head",
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        evidence_dir / "alembic-upgrade.log",
    )
    lines += ["## 1/6 alembic upgrade head", f"exit_code={code}", "", out.strip()[-2000:], ""]
    overall = overall or code

    code, out = run_step(
        "2/6 pytest (full suite)",
        [sys.executable, "-m", "pytest", "-v", "--tb=short"],
        evidence_dir / "pytest-full.log",
    )
    lines += ["## 2/6 pytest (full suite)", f"exit_code={code}", "", out.strip()[-6000:], ""]
    overall = overall or code

    code, out = run_step(
        "3/6 pytest (acceptance criteria only)",
        [
            sys.executable,
            "-m",
            "pytest",
            "-v",
            "tests/test_api_follow_ups.py",
            "-k",
            "ac1 or ac2 or ac3 or ac4",
        ],
        evidence_dir / "pytest-ac.log",
    )
    lines += ["## 3/6 pytest (acceptance criteria only)", f"exit_code={code}", "", out.strip()[-4000:], ""]
    overall = overall or code

    code, out = run_step(
        "4/6 database facts",
        [sys.executable, "scripts/db_facts.py"],
        evidence_dir / "db-facts.log",
    )
    lines += ["## 4/6 database facts", f"exit_code={code}", "", out.strip()[-3000:], ""]
    overall = overall or code

    code, out = run_step(
        "5/6 acceptance criteria probe (real API calls)",
        [sys.executable, "scripts/ac_probe.py"],
        evidence_dir / "ac-probe.log",
    )
    lines += ["## 5/6 acceptance criteria probe", f"exit_code={code}", "", out.strip()[-4000:], ""]
    overall = overall or code

    code, out = run_step(
        "6/6 auth mode matrix probe",
        [sys.executable, "scripts/auth_probe.py"],
        evidence_dir / "auth-probe.log",
    )
    lines += ["## 6/6 auth mode matrix probe", f"exit_code={code}", "", out.strip()[-3000:], ""]
    overall = overall or code

    lines += ["", f"# finished_at: {datetime.now(timezone.utc).isoformat()}", f"# overall_exit_code={overall}"]
    run_log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n证据已写入 {evidence_dir}")
    print(f"overall_exit_code={overall}")
    return overall


if __name__ == "__main__":
    raise SystemExit(main())
