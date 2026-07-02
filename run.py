#!/usr/bin/env python3
"""
A股模拟炒股 · 一键运行脚本
============================
生成模拟数据 → 运行分析引擎 → 执行交易 → 生成仪表盘 → 自动打开

用法:
  python run.py              # 默认：模拟数据 + 运行 + 打开仪表盘
  python run.py --mock       # 仅生成模拟数据
  python run.py --no-open    # 运行但不自动打开浏览器
  python run.py --real       # 使用已有真实数据运行（需先手动采集行情）
"""

import json
import sys
import os
import webbrowser
import argparse
from datetime import date
from pathlib import Path

# 确保项目根目录在 sys.path 中
PROJECT_ROOT = Path(__file__).parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import (
    PORTFOLIO_PATH, MARKET_DATA_PATH, NEWS_CACHE_PATH,
    SCORE_HISTORY_PATH, REPORTS_DIR,
)


def log(msg):
    """带时间戳的日志输出"""
    from datetime import datetime
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def step_generate_mock():
    """步骤1: 生成模拟数据"""
    log("🎲 Step 1: 生成模拟数据...")
    from mock.mock_data import main as gen_main
    gen_main()
    log("✅ 模拟数据就绪")


def step_run_analysis():
    """步骤2: 运行分析引擎 + 交易引擎"""
    log("📊 Step 2: 运行分析评分引擎...")

    # 加载数据
    with open(PORTFOLIO_PATH, 'r', encoding='utf-8') as f:
        portfolio = json.load(f)
    with open(MARKET_DATA_PATH, 'r', encoding='utf-8') as f:
        market_data = json.load(f)

    import core.analysis_engine as ae
    import core.trade_engine as te

    today_str = date.today().isoformat()

    # 分析所有观察列表
    watchlist = portfolio.get('watchlist', [])
    all_analyses = {}
    for s in watchlist:
        code = s['code']
        bare = ae.get_bare_code(code)
        mkt = market_data.get(code) or market_data.get(f"sh{bare}") or market_data.get(f"sz{bare}")
        if mkt:
            result = ae.analyze_stock(code, mkt, today_str)
            all_analyses[code] = result

    log(f"   评分完成：{len(all_analyses)} 只股票")

    # 打印评分排行
    sorted_results = sorted(all_analyses.values(), key=lambda x: x['total_score'], reverse=True)
    print("\n   📋 评分排行:")
    print(f"   {'排名':<4} {'股票':<12} {'评分':<6} {'建议':<20}")
    print(f"   {'─'*4} {'─'*12} {'─'*6} {'─'*20}")
    for i, r in enumerate(sorted_results[:10], 1):
        hot = "🔋" if r.get('is_hot_tech') else "  "
        print(f"   {i:<4} {r['name']}{hot} {r['total_score']:<6} {r['recommendation']}")

    # 执行交易
    log("\n🤖 Step 3: 执行模拟交易...")
    txns, total_new, hv_new, cum_ret, _ = te.apply_trading(portfolio, market_data, today_str)

    if txns:
        for t in txns:
            icon = "🟢买" if t['type'] == '买入' else "🔴卖"
            pnl = f" | 净盈亏 ¥{t['net_pnl']:+,.0f}" if t.get('net_pnl', 0) != 0 else ""
            log(f"   {icon} {t['name']}({t['code']}) {t['shares']}股 @ ¥{t['price']:.2f}{pnl}")
    else:
        log("   ⏸️ 无交易操作（未达买卖阈值）")

    # 保存评分历史
    ae.save_daily_scores(list(all_analyses.values()), today_str)

    # 生成 MD 报告
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report = te.make_report(portfolio, txns, market_data, today_str, total_new, hv_new, cum_ret, all_analyses)
    report_path = REPORTS_DIR / f"{today_str}.md"
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write(report)

    # 保存分析结果
    analysis_path = REPORTS_DIR / f"{today_str}_analysis.json"
    with open(analysis_path, 'w', encoding='utf-8') as f:
        json.dump(all_analyses, f, ensure_ascii=False, indent=2)

    log(f"   总资产: ¥{total_new:,.2f} | 累计收益: {cum_ret:+.2f}%")
    log(f"   报告: {report_path.name}")

    return portfolio, market_data, all_analyses


def step_generate_dashboard(portfolio=None, market_data=None, all_analyses=None):
    """步骤4: 生成 HTML 仪表盘"""
    log("🎨 Step 4: 生成 HTML 仪表盘...")

    if portfolio is None:
        with open(PORTFOLIO_PATH, 'r', encoding='utf-8') as f:
            portfolio = json.load(f)
    if market_data is None:
        with open(MARKET_DATA_PATH, 'r', encoding='utf-8') as f:
            market_data = json.load(f)

    from dashboard.generate import generate_html

    today_str = date.today().isoformat()

    # 加载深度分析数据（如果存在）
    analysis_data = None
    analysis_path = REPORTS_DIR / f"{today_str}_analysis.json"
    if analysis_path.exists():
        with open(analysis_path, 'r', encoding='utf-8') as f:
            analysis_data = json.load(f)

    html = generate_html(portfolio, market_data, today_str, analysis_data=analysis_data)

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    output_path = REPORTS_DIR / f"{today_str}.html"
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(html)

    log(f"   ✅ 仪表盘: {output_path}")
    return output_path


def step_open_dashboard(html_path):
    """步骤5: 用浏览器打开仪表盘"""
    log("🌐 Step 5: 打开仪表盘...")
    url = html_path.resolve().as_uri()
    webbrowser.open(url)
    log(f"   ✅ 已在浏览器中打开: {url}")


def main():
    parser = argparse.ArgumentParser(description="A股模拟炒股 · 一键运行")
    parser.add_argument("--mock", action="store_true", help="仅生成模拟数据")
    parser.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--real", action="store_true", help="使用已有真实数据运行")
    args = parser.parse_args()

    print()
    print("═" * 50)
    print("  📈 A股模拟炒股系统 v3.0 · 一键运行")
    print("═" * 50)
    print()

    # Step 1: 生成模拟数据（除非 --real 模式）
    if not args.real:
        step_generate_mock()
    else:
        # 检查数据文件是否存在
        if not PORTFOLIO_PATH.exists() or not MARKET_DATA_PATH.exists():
            log("❌ --real 模式需要 portfolio.json 和 market_data.json")
            log("   请先运行: python -m data.fetch_market portfolio.json market_data.json")
            sys.exit(1)
        log("📁 使用已有真实数据...")

    if args.mock:
        log("✅ --mock 模式，仅生成数据，退出")
        return

    # Step 2-3: 分析 + 交易
    portfolio, market_data, all_analyses = step_run_analysis()

    # Step 4: 生成仪表盘
    html_path = step_generate_dashboard(portfolio, market_data, all_analyses)

    # Step 5: 打开浏览器
    if not args.no_open:
        step_open_dashboard(html_path)

    print()
    print("═" * 50)
    print("  🎉 运行完成！")
    print(f"  📊 仪表盘: {html_path}")
    print(f"  📄 报告: {REPORTS_DIR / f'{date.today().isoformat()}.md'}")
    print("═" * 50)
    print()


if __name__ == '__main__':
    main()
