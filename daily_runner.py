#!/usr/bin/env python3
"""
A股模拟炒股 · 每日自动化主控脚本
运行: python daily_runner.py
"""

import json
import subprocess
import sys
import os
from datetime import date, datetime, timedelta
from pathlib import Path

# ─── 路径配置 ───────────────────────────────────────────────
BASE_DIR      = Path(__file__).parent
PORTFOLIO     = BASE_DIR / "portfolio.json"
MARKET_FILE   = BASE_DIR / "market_data.json"
REPORTS_DIR   = BASE_DIR / "reports"
FETCH_SCRIPT    = BASE_DIR / "fetch_market.py"
NEWS_SCRIPT     = BASE_DIR / "fetch_news.py"
ENGINE_SCRIPT   = BASE_DIR / "trade_engine.py"
DASHBOARD_SCRIPT = BASE_DIR / "generate_dashboard.py"
VALIDATE_SCRIPT = BASE_DIR / "validate_data.py"

WESTOCK_JS = r"C:\Users\工作\.workbuddy\plugins\marketplaces\experts\plugins\stock-partner-team\skills\westock-data\scripts\index.js"
NODE_BIN   = r"C:\Users\工作\.workbuddy\binaries\node\versions\22.22.2\node.exe"
PYTHON_BIN = r"C:\Users\工作\.workbuddy\binaries\python\versions\3.13.12\python.exe"

TODAY = date.today().isoformat()


# ─── 2026 A 股交易日历 ───────────────────────────────────────
# 数据源：上海证券交易所《关于2026年部分节假日休市安排的通知》
# (上证公告〔2025〕45号, 2025-12-22 发布)
# 所有休市日期均为"非交易日"。周休（周六/周日）由 is_trading_day() 中的 weekday() 自行判断。
A_SHARE_HOLIDAYS_2026 = {
    '2026-01-01', '2026-01-02', '2026-01-03',                       # 元旦
    '2026-02-15', '2026-02-16', '2026-02-17', '2026-02-18',         # 春节
    '2026-02-19', '2026-02-20', '2026-02-21', '2026-02-22', '2026-02-23',
    '2026-04-04', '2026-04-05', '2026-04-06',                       # 清明
    '2026-05-01', '2026-05-02', '2026-05-03', '2026-05-04', '2026-05-05',  # 劳动节
    '2026-06-19', '2026-06-20', '2026-06-21',                       # 端午
    '2026-09-25', '2026-09-26', '2026-09-27',                       # 中秋
    '2026-10-01', '2026-10-02', '2026-10-03', '2026-10-04',         # 国庆
    '2026-10-05', '2026-10-06', '2026-10-07',
}


# 智能日期：凌晨 0-9 点运行应使用前一交易日作为"今日"（避免过午夜日期漂移）
if datetime.now().hour < 9:
    _y = date.today() - timedelta(days=1)
    if _y.weekday() < 5 and _y.isoformat() not in A_SHARE_HOLIDAYS_2026:
        TODAY = _y.isoformat()
        print(f"[日期智能] 凌晨运行，自动使用前一交易日 {TODAY}")


def log(msg):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def is_trading_day(today=None):
    """
    判断指定日期是否为 A 股交易日
    规则：非周六/周日 且 不在法定节假日表内
    """
    d = today or date.today()
    if d.weekday() >= 5:  # 5=周六, 6=周日
        return False
    if d.isoformat() in A_SHARE_HOLIDAYS_2026:
        return False
    return True


def is_already_run_today():
    """幂等性检查：如果今日报告已生成且 portfolio 含今日交易/净值更新，跳过"""
    report = REPORTS_DIR / f"{TODAY}.md"
    if not report.exists():
        return False
    try:
        pf = json.loads(PORTFOLIO.read_text(encoding='utf-8'))
    except Exception:
        return False
    # 检查 trade_history 是否有今日记录
    for t in pf.get('trade_history', []):
        if t.get('date') == TODAY:
            return True
    # 检查 daily_nav 是否有今日记录
    for n in pf.get('daily_nav', []):
        if n.get('date') == TODAY:
            return True
    return False


def fetch_market():
    """调用 fetch_market.py 获取最新行情"""
    log("📡 开始采集今日行情...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    r = subprocess.run(
        [PYTHON_BIN, "-X", "utf8", str(FETCH_SCRIPT), str(PORTFOLIO), str(MARKET_FILE)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, env=env
    )
    print(r.stdout)
    if r.returncode != 0:
        log(f"❌ 行情采集失败: {r.stderr[:300]}")
        return False
    log("✅ 行情采集完成")
    return True


def run_engine():
    """调用 trade_engine.py 执行模拟交易"""
    log("🤖 开始模拟交易...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    r = subprocess.run(
        [PYTHON_BIN, "-X", "utf8", str(ENGINE_SCRIPT),
         str(PORTFOLIO), str(MARKET_FILE), str(REPORTS_DIR)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, env=env
    )
    print(r.stdout)
    if r.returncode != 0:
        log(f"❌ 交易引擎失败: {r.stderr[:300]}")
        return False
    log("✅ 模拟交易完成")
    return True


def fetch_news():
    """拉取科技股资讯，写入 news_cache.json"""
    log("📰 开始抓取科技股资讯...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    r = subprocess.run(
        [PYTHON_BIN, "-X", "utf8", str(NEWS_SCRIPT)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, env=env, cwd=str(BASE_DIR)
    )
    print(r.stdout)
    if r.returncode != 0:
        log(f"⚠️ 资讯抓取失败（已使用种子数据兜底）: {r.stderr[:200]}")
        return False
    log("✅ 科技股资讯缓存更新")
    return True


def generate_dashboard():
    """生成美观HTML仪表盘"""
    log("🎨 开始生成HTML仪表盘...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    r = subprocess.run(
        [PYTHON_BIN, "-X", "utf8", str(DASHBOARD_SCRIPT)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, env=env, cwd=str(BASE_DIR)
    )
    print(r.stdout)
    if r.returncode != 0:
        log(f"⚠️ 仪表盘生成失败: {r.stderr[:300]}")
        return False
    log("✅ HTML仪表盘生成完成")
    return True


def print_summary():
    """读取今日报告并输出摘要"""
    rpath = REPORTS_DIR / f"{TODAY}.md"
    if not rpath.exists():
        log("⚠️ 未找到今日报告")
        return
    with open(rpath, 'r', encoding='utf-8') as f:
        content = f.read()
    # 提取账户总览部分
    lines = content.split('\n')
    in_summary = False
    summary_lines = []
    for line in lines:
        if '## 💰 账户总览' in line:
            in_summary = True
        elif in_summary and line.startswith('## '):
            break
        if in_summary:
            summary_lines.append(line)
    log("=" * 50)
    log(f"📊 今日 [{TODAY}] 模拟账户摘要")
    log("=" * 50)
    for l in summary_lines:
        if l.strip():
            print(l)
    log(f"📄 完整报告: {rpath}")


def validate_data():
    """运行数据校验脚本，返回 True 表示数据可安全使用"""
    log("🔍 开始数据校验...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    r = subprocess.run(
        [PYTHON_BIN, "-X", "utf8", str(VALIDATE_SCRIPT), str(MARKET_FILE), "5"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, env=env, cwd=str(BASE_DIR)
    )
    print(r.stdout)
    if r.returncode != 0:
        log("⚠️ 数据校验发现问题，但将继续执行（请人工检查）")
        return False
    log("✅ 数据校验通过")
    return True


def main():
    log(f"🚀 A股模拟炒股自动化任务启动 [{TODAY}]")

    if not is_trading_day():
        wd_name = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][date.today().weekday()]
        if date.today().weekday() >= 5:
            log(f"⏸️ 今日为{wd_name}，A 股休市，跳过模拟交易")
        elif TODAY in A_SHARE_HOLIDAYS_2026:
            log(f"⏸️ 今日为法定节假日（{TODAY}），A 股休市，跳过模拟交易")
        else:
            log("⏸️ 今日非交易日，跳过模拟交易")
        return

    # 幂等性检查：防止同日多次运行（自动化 + 手动）导致重复交易
    if is_already_run_today():
        log(f"⏸️ 今日 [{TODAY}] 已运行过（trade_history/daily_nav 含今日记录），跳过")
        log("   如需重跑，请先删除 reports/{TODAY}.md 或清空 portfolio 中的今日交易记录")
        return

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    # Step 1: 采集行情
    ok = fetch_market()
    if not ok:
        log("⚠️ 行情采集失败，尝试用上次行情数据继续...")
        if not MARKET_FILE.exists():
            log("❌ 无可用行情数据，任务终止")
            return

    # Step 2: 数据校验（采集后、交易前）
    validate_data()

    # Step 2.5: 抓取科技股资讯（用于 hot_tech_section）
    fetch_news()

    # Step 3: 运行交易引擎
    ok = run_engine()
    if not ok:
        log("❌ 交易引擎执行失败，任务终止")
        return

    # Step 4: 生成HTML仪表盘
    generate_dashboard()

    # Step 5: 输出摘要
    print_summary()
    log("🎉 今日模拟炒股任务完成！")
    log(f"📊 HTML仪表盘: {REPORTS_DIR / f'{TODAY}.html'}")


if __name__ == "__main__":
    main()
