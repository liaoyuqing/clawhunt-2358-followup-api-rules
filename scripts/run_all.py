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
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from sanitize import sanitize as sanitize_text  # noqa: E402


def sanitize(text: str) -> str:
    """把本机绝对路径替换成中性标记（按形态脱敏，见 scripts/sanitize.py）。

    只替换已知的三类路径不够：pytest 的 metadata 插件会把 JAVA_HOME 之类的
    环境变量原样打进日志头部，那些路径既不在仓库根也不在解释器前缀下。
    所以这里交给 sanitize_text() 做「盘符/UNC 形态」的通用兜底。
    """

    return sanitize_text(text, REPO_ROOT)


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
    # 应用默认 FOLLOWUP_AUTH_MODE=production（安全默认）。一键复跑要在无密钥环境下跑通，
    # 因此夹具显式降级为 dev；生产部署保持 production 并注入密钥，见 README「身份与角色」。
    os.environ.setdefault("FOLLOWUP_AUTH_MODE", "dev")
    evidence_dir = Path(os.environ.get("SALES_EVIDENCE_DIR") or (REPO_ROOT / "docs" / "checks"))
    evidence_dir.mkdir(parents=True, exist_ok=True)

    run_log = evidence_dir / "run-all.log"
    # 清掉上一轮生成的日志：否则本轮 pytest 里的"证据日志卫生"用例会读到旧日志的旧痕迹，
    # 让一键复跑变成"要跑两遍才对"的脚本。docs/checks/ 是本脚本的产物，由本轮重新生成。
    CHECKS_DIR.mkdir(parents=True, exist_ok=True)
    for stale in CHECKS_DIR.glob("*.log"):
        stale.unlink()

    lines: list[str] = []
    started = datetime.now(timezone.utc).isoformat()
    lines.append(f"# clawhunt-2358 一键复跑日志")
    lines.append(f"# started_at: {started}")
    lines.append(f"# python: {sys.version.split()[0]}")
    lines.append(f"# evidence_dir: docs/checks")
    lines.append("")

    overall = 0

    code, out = run_step(
        "1/7 alembic upgrade head",
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        evidence_dir / "alembic-upgrade.log",
    )
    lines += ["## 1/7 alembic upgrade head", f"exit_code={code}", "", out.strip()[-2000:], ""]
    overall = overall or code

    code, out = run_step(
        "2/7 pytest (full suite)",
        [sys.executable, "-m", "pytest", "-v", "--tb=short"],
        evidence_dir / "pytest-full.log",
    )
    lines += ["## 2/7 pytest (full suite)", f"exit_code={code}", "", out.strip()[-6000:], ""]
    overall = overall or code

    code, out = run_step(
        "3/7 pytest (acceptance criteria only)",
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
    lines += ["## 3/7 pytest (acceptance criteria only)", f"exit_code={code}", "", out.strip()[-4000:], ""]
    overall = overall or code

    code, out = run_step(
        "4/7 database facts",
        [sys.executable, "scripts/db_facts.py"],
        evidence_dir / "db-facts.log",
    )
    lines += ["## 4/7 database facts", f"exit_code={code}", "", out.strip()[-3000:], ""]
    overall = overall or code

    code, out = run_step(
        "5/7 acceptance criteria probe (real API calls)",
        [sys.executable, "scripts/ac_probe.py"],
        evidence_dir / "ac-probe.log",
    )
    lines += ["## 5/7 acceptance criteria probe", f"exit_code={code}", "", out.strip()[-4000:], ""]
    overall = overall or code

    code, out = run_step(
        "6/7 auth mode matrix probe",
        [sys.executable, "scripts/auth_probe.py"],
        evidence_dir / "auth-probe.log",
    )
    lines += ["## 6/7 auth mode matrix probe", f"exit_code={code}", "", out.strip()[-3000:], ""]
    overall = overall or code

    code, out = run_step(
        "7/7 hygiene check (no local absolute paths in evidence)",
        [sys.executable, "scripts/hygiene_check.py"],
        evidence_dir / "hygiene.log",
    )
    lines += ["## 7/7 hygiene check", f"exit_code={code}", "", out.strip()[-3000:], ""]
    overall = overall or code

    lines += ["", f"# finished_at: {datetime.now(timezone.utc).isoformat()}", f"# overall_exit_code={overall}"]
    run_log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n证据已写入 {evidence_dir}")
    print(f"overall_exit_code={overall}")
    return overall


if __name__ == "__main__":
    raise SystemExit(main())
