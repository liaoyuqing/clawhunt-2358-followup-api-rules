"""生成验收状态截图（真 PNG）。

做法：
1. 复用 scripts/ac_probe.py 的真实接口调用结果（同一份实测数据，避免两处口径不一致）；
2. 渲染成一个本地 HTML 页面；
3. 用本机 Edge 的 headless 模式截图（Playwright 驱动，指向已安装的 msedge 可执行文件）。

截图只包含虚构数据与接口返回码，不含任何连接串或口令。

用法：
    python scripts/make_screenshot.py

依赖：
    pip install playwright
    本机装有 Edge 或 Chrome（自动探测可执行文件路径）
找不到浏览器时退出码 2 并说明原因；截图不是合法 PNG 时退出码 1。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from html import escape
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from sqlalchemy import text  # noqa: E402

from ac_probe import _probe  # noqa: E402
# 应用默认 FOLLOWUP_AUTH_MODE=production（安全默认，缺密钥起不来）。
# 本脚本是免密钥的联调夹具，导入 app.* 之前显式降级为 dev；生产部署不会走这条路径。
os.environ.setdefault("FOLLOWUP_AUTH_MODE", "dev")
from app.config import get_settings  # noqa: E402
from app.db import create_db_engine  # noqa: E402


def _browser_candidates() -> list[str]:
    """浏览器可执行文件的常见安装位置。

    路径全部由环境变量（ProgramFiles 等）拼出来，仓库里不写死任何本机绝对路径。
    找不到对应环境变量时返回空列表，调用方会提示「未找到浏览器」。
    """

    program_files = os.environ.get("ProgramFiles", "")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", "")
    if not program_files and not program_files_x86:
        return []
    return [
        os.path.join(program_files_x86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(program_files, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(program_files, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(program_files_x86, "Google", "Chrome", "Application", "chrome.exe"),
    ]


def find_browser() -> str | None:
    """探测本机浏览器可执行文件（优先 Edge）。"""

    for candidate in _browser_candidates():
        if candidate and Path(candidate).exists():
            return candidate
    import shutil

    for name in ("msedge", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def render_html(rows: list[dict[str, str]], facts: dict[str, str]) -> str:
    trs = "".join(
        "<tr><td><b>{ac}</b></td><td>{crit}</td><td>{obs}</td></tr>".format(
            ac=escape(row["ac"]),
            crit=escape(row["requirement"]),
            obs=escape(row["observed"]),
        )
        for row in rows
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>clawhunt-2358 acceptance states</title>
<style>
body{{font-family:"Microsoft YaHei",Segoe UI,sans-serif;padding:26px 30px;background:#fff;color:#1b1b1b;margin:0}}
h1{{font-size:23px;border-bottom:3px solid #0052d9;padding-bottom:9px;margin:0 0 4px}}
.sub{{color:#555;font-size:13px;margin:8px 0 16px}}
table{{border-collapse:collapse;width:100%;font-size:12.5px}}
th,td{{border:1px solid #c8ced8;padding:7px 9px;text-align:left;vertical-align:top}}
th{{background:#eaf1fb}}
code{{background:#f3f4f6;padding:1px 5px;border-radius:3px}}
.facts{{margin-top:16px;font-size:12.5px;color:#333;background:#f8fafc;border:1px solid #dde3ec;padding:10px 12px}}
.facts td{{border:none;padding:2px 6px 2px 0}}
</style></head><body>
<h1>clawhunt-2358 · 验收标准实测状态</h1>
<div class="sub">跟进记录接口与有效跟进判定规则（S3-SALES-012）· 全部数值来自本次真实接口调用</div>
<table><thead><tr><th style="width:130px">AC</th><th style="width:34%">判据</th><th>实测结果</th></tr></thead>
<tbody>{trs}</tbody></table>
<div class="facts"><table>
<tr><td><b>数据库</b></td><td>{escape(facts["database"])}（PostgreSQL {escape(facts["server_version"])}）</td>
    <td><b>生成时间</b></td><td>{escape(facts["generated_at"])}</td></tr>
<tr><td><b>表</b></td><td>{escape(facts["tables"])}</td>
    <td><b>Alembic</b></td><td>{escape(facts["alembic"])}</td></tr>
<tr><td><b>证据文件</b></td><td colspan="3"><code>docs/checks/ac-probe.log</code> · <code>docs/checks/ac-states.log</code> · <code>docs/checks/pytest-ac.log</code> · <code>docs/checks/pytest-full.log</code> · <code>docs/checks/run-all.log</code></td></tr>
</table></div>
</body></html>
"""


def main() -> int:
    browser = find_browser()
    if browser is None:
        print("未找到 Edge 或 Chrome，无法生成截图")
        return 2

    out_dir = Path(os.environ.get("SALES_EVIDENCE_DIR") or (REPO_ROOT / "docs" / "checks"))
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = _probe()
    failed = [r for r in rows if not r["ok"]]

    url = os.environ.get("SALES_DATABASE_URL") or get_settings().database_url
    engine = create_db_engine(url)
    with engine.connect() as conn:
        facts = {
            "database": str(conn.execute(text("select current_database()")).scalar_one()),
            "server_version": str(conn.execute(text("show server_version")).scalar_one()),
            "tables": ", ".join(
                conn.execute(
                    text(
                        "select table_name from information_schema.tables where table_schema='public' "
                        "and table_name like 'sales_%' order by table_name"
                    )
                ).scalars()
            ),
            "alembic": str(conn.execute(text("select version_num from alembic_version")).scalar_one()),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
    engine.dispose()

    html_path = out_dir / "ac-states.html"
    html_path.write_text(render_html(rows, facts), encoding="utf-8")

    png_path = out_dir / "ac-states.png"
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("缺少 playwright，无法生成截图：pip install playwright")
        return 2

    with sync_playwright() as p:
        browser_obj = p.chromium.launch(executable_path=browser, headless=True, args=["--no-sandbox"])
        page = browser_obj.new_page(viewport={"width": 1400, "height": 900})
        page.goto(html_path.resolve().as_uri())
        page.screenshot(path=str(png_path), full_page=True)
        browser_obj.close()

    if not png_path.exists():
        print("截图生成失败")
        return 1

    magic = png_path.read_bytes()[:8].hex()
    if magic != "89504e470d0a1a0a":
        print("生成的图片不是合法 PNG:", magic)
        return 1

    print(f"截图已生成: {png_path} ({png_path.stat().st_size} bytes, PNG magic {magic[:8]})")
    print(f"HTML 原稿: {html_path}")
    for row in rows:
        print(f"  [{'PASS' if row['ok'] else 'FAIL'}] {row['ac']}: {row['observed']}")
    print(f"total={len(rows)} pass={len(rows) - len(failed)} fail={len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
