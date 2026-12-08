"""离线确定性复跑：SQLite 临时文件，零外部依赖，不连 PostgreSQL。

用法（仓库根目录）：
    python scripts/run_offline.py

四步，任一步失败即整体失败：
1. pytest -q -m "not pg"：规则层 + 状态机 + API 全链路 + 鉴权矩阵（SQLite 临时文件）；
2. pytest -m "not pg" -k "ac1 or ac2 or ac3 or ac4"：只跑四条验收标准，证明核心 AC
   在离线路径真跑（产出 pytest-ac-offline.log，评审可直接对照用例数与结果）；
3. auth_probe.py：鉴权模式矩阵实测（真实启动应用并请求），产出 auth-modes.log；
4. hygiene_check.py：仓库卫生断言（无本机绝对路径/凭据/回环地址）。

不需要数据库、不需要网络、不需要任何密钥。
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKS_DIR = REPO_ROOT / "docs" / "checks"


sys.path.insert(0, str(REPO_ROOT / "scripts"))

from sanitize import sanitize as sanitize_text  # noqa: E402


def sanitize(text: str) -> str:
    """按形态脱敏任意本机绝对路径（见 scripts/sanitize.py）。"""

    return sanitize_text(text, REPO_ROOT)


def run(argv: list[str], env: dict[str, str]) -> tuple[int, str]:
    print("$ " + " ".join(argv))
    proc = subprocess.run(
        argv, cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env
    )
    output = sanitize((proc.stdout or "") + (proc.stderr or ""))
    print(output)
    return proc.returncode, output


def main() -> int:
    env = dict(os.environ)
    # 强制离线：移除 PG 连接串，让 conftest 回落到 SQLite 临时文件。
    for key in (
        "SALES_TEST_DATABASE_URL",
        "SALES_DATABASE_URL",
        "FOLLOWUP_AUTH_SECRET",
    ):
        env.pop(key, None)
    # 应用默认 FOLLOWUP_AUTH_MODE=production（安全默认，缺密钥起不来）。
    # 这里显式降级为 dev，只为让「免密钥一键复跑」成立：本机联调夹具，不代表生产默认。
    env["FOLLOWUP_AUTH_MODE"] = "dev"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    CHECKS_DIR.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).isoformat()
    overall = 0

    code1, out1 = run([sys.executable, "-m", "pytest", "tests", "-q", "-m", "not pg"], env)
    (CHECKS_DIR / "offline-test.log").write_text(
        "\n".join(
            [
                "# clawhunt-2358 offline deterministic run (SQLite, no PostgreSQL)",
                f"# started_at: {started}",
                f"# python: {sys.version.split()[0]}",
                '# command: python -m pytest tests -q -m "not pg"',
                f"# exit_code: {code1}",
                "",
            ]
        )
        + out1
        + "\n",
        encoding="utf-8",
    )
    overall = overall or code1

    code1b, out1b = run(
        [sys.executable, "-m", "pytest", "tests", "-q", "-m", "not pg", "-k", "ac1 or ac2 or ac3 or ac4", "-v"],
        env,
    )
    (CHECKS_DIR / "pytest-ac-offline.log").write_text(
        "\n".join(
            [
                "# clawhunt-2358 acceptance criteria on the offline path (SQLite, no PostgreSQL)",
                f"# started_at: {datetime.now(timezone.utc).isoformat()}",
                '# command: python -m pytest tests -q -m "not pg" -k "ac1 or ac2 or ac3 or ac4" -v',
                "# note: the pg marker is declared in pytest.ini but no test currently uses it,",
                "#       so this selection is the same set of tests the PostgreSQL path runs.",
                f"# exit_code: {code1b}",
                "",
            ]
        )
        + out1b
        + "\n",
        encoding="utf-8",
    )
    overall = overall or code1b

    code2, out2 = run([sys.executable, "scripts/auth_probe.py"], env)
    (CHECKS_DIR / "auth-probe.log").write_text(
        "\n".join(
            [
                "# clawhunt-2358 auth mode matrix probe",
                f"# started_at: {datetime.now(timezone.utc).isoformat()}",
                f"# exit_code: {code2}",
                "",
            ]
        )
        + out2
        + "\n",
        encoding="utf-8",
    )
    overall = overall or code2

    code3, out3 = run([sys.executable, "scripts/hygiene_check.py"], env)
    (CHECKS_DIR / "hygiene-offline.log").write_text(
        "\n".join(
            [
                "# clawhunt-2358 hygiene check (offline evidence)",
                f"# started_at: {datetime.now(timezone.utc).isoformat()}",
                f"# exit_code: {code3}",
                "",
            ]
        )
        + out3
        + "\n",
        encoding="utf-8",
    )
    overall = overall or code3

    print(
        "evidence: docs/checks/offline-test.log, docs/checks/pytest-ac-offline.log, "
        "docs/checks/auth-modes.log, docs/checks/auth-probe.log, docs/checks/hygiene.log"
    )
    print(f"overall_exit_code={overall}")
    return overall


if __name__ == "__main__":
    raise SystemExit(main())
