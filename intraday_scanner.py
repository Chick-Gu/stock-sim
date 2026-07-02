#!/usr/bin/env python3
"""
A股模拟炒股 · 盘中扫描脚本 v1.2
================================
盘中多次运行，检测持仓/观察列表评分突变，输出预警；
同时将实时行情同步到 market_data.json 并重新生成仪表盘 HTML。
可选 --auto-trade 启用盘中自动交易（复用 trade_engine.apply_trading）。

用法:
  python intraday_scanner.py              # 默认模式：对比昨收评分
  python intraday_scanner.py --save-base  # 保存当前评分为基线（开盘后30分钟调用）
  python intraday_scanner.py --compare    # 对比基线并输出预警 + 同步行情 + 刷仪表盘（盘中多次调用）
  python intraday_scanner.py --compare --auto-trade  # 对比基线+预警，同时调用交易引擎自动买卖

预警规则:
  - 持仓评分单小时跌≥8分  → 🔴紧急减仓预警
  - 持仓评分单小时跌≥5分  → 🟡关注预警
  - 观察列表评分单小时涨≥8分 → 🟢关注买入机会
  - 价格单小时涨跌幅≥5%   → 📈价格异动

自动交易规则（仅 --auto-trade 模式生效，14:50尾盘推荐）:
  - 卖出：评分<40 / 亏损>7% / 盈利>15% / 持有>20天且评分<50
  - 买入：观察列表评分≥65分，按评分从高到低买，每笔≤总资产20%，最多持仓5只
  - 科技股：独立通道，评分≥45分（政策利好≥40分），最多3只
  - 与 15:35 daily_runner 允许重复决策（用户已知情）
"""

import json
import sys
import os
import subprocess
from datetime import datetime, date
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analysis_engine as ae

PORTFOLIO    = Path(__file__).parent / "portfolio.json"
MARKET_FILE  = Path(__file__).parent / "market_data.json"
BASELINE_FILE = Path(__file__).parent / "reports" / "intraday_baseline.json"
ALERT_FILE   = Path(__file__).parent / "reports" / f"intraday_alert_{date.today().isoformat()}.md"
DASHBOARD_SCRIPT = Path(__file__).parent / "generate_dashboard.py"
PYTHON_BIN   = r"C:\Users\工作\.workbuddy\binaries\python\versions\3.13.12\python.exe"
WESTOCK_JS   = r"C:\Users\工作\.workbuddy\plugins\marketplaces\experts\plugins\stock-partner-team\skills\westock-data\scripts\index.js"
NODE_BIN     = r"C:\Users\工作\.workbuddy\binaries\node\versions\22.22.2\node.exe"


def add_market_prefix(code):
    """为裸代码添加市场前缀"""
    if code.startswith(("sh", "sz", "bj", "hk", "us")):
        return code
    # 指数代码
    INDEX_CODES = {'000001', '000300', '000016', '000905', '000852', '399001', '399006', '399005'}
    if code in INDEX_CODES:
        return f"sz{code}" if code.startswith("399") else f"sh{code}"
    if code.startswith("6"):
        return f"sh{code}"
    if code.startswith(("0", "3")):
        return f"sz{code}"
    if code.startswith(("4", "8")):
        return f"bj{code}"
    return f"sh{code}"


def fetch_intraday_prices(codes):
    """用 westock-data 获取实时行情（盘中调用，返回当前价格）"""
    prefixed = [add_market_prefix(c) for c in codes]
    joined = ",".join(prefixed)
    cmd    = [NODE_BIN, WESTOCK_JS, "quote", joined]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        out = result.stdout
    except Exception as e:
        print(f"[WARN] 盘中行情获取失败: {e}")
        return {}

    market = {}
    header = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.split("|")]
        cells = [c for c in cells if c != ""]
        if not cells:
            continue
        if cells[0] == "code":
            header = cells
        elif cells[0].startswith("---"):
            continue
        elif header and len(cells) >= len(header):
            d = dict(zip(header, cells))
            try:
                raw_code = d.get("code", "")
                market[raw_code] = {
                    "code":       raw_code,
                    "name":       d.get("name", ""),
                    "price":      float(d.get("price", 0)),
                    "change_pct": float(d.get("change_percent", 0)),
                    "open":       float(d.get("open", 0)),
                    "high":       float(d.get("high", 0)),
                    "low":        float(d.get("low", 0)),
                    "volume":     int(d.get("volume", 0)),
                    "pe_ratio":   float(d.get("pe_ratio", 0)),
                    "pb_ratio":   float(d.get("pb_ratio", 0)),
                    "date":       date.today().isoformat(),
                }
            except Exception:
                pass

    # 兼容裸代码查询（去市场前缀的key）
    market_compat = dict(market)
    for k, v in list(market.items()):
        raw = k
        for pfx in ("sh", "sz", "bj"):
            if raw.startswith(pfx):
                market_compat[raw[len(pfx):]] = v
                break
    return market_compat


def get_yesterday_scores():
    """从 score_history.json 读取昨日评分"""
    history = ae.load_score_history()
    result  = {}
    for code, records in history.items():
        if records:
            result[code] = records[-1]["score"]
    return result


def save_baseline(scores):
    """保存当前评分为盘中基线"""
    BASELINE_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "time": datetime.now().strftime("%H:%M:%S"),
        "date": date.today().isoformat(),
        "scores": scores
    }
    with open(BASELINE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"[基线] 已保存盘中基线到 {BASELINE_FILE}")


def load_baseline():
    """加载盘中基线"""
    if not BASELINE_FILE.exists():
        return None, {}
    with open(BASELINE_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("time", "?"), data.get("scores", {})


def generate_alert_md(alerts, scan_time):
    """生成盘中预警MD报告"""
    ALERT_FILE.parent.mkdir(parents=True, exist_ok=True)
    now   = datetime.now().strftime("%H:%M")
    lines = [
        f"# 📡 盘中预警 · {date.today().isoformat()} {now}",
        "",
        f"> 扫描时间：{scan_time}　｜　对比基线：盘中开盘基线",
        "",
        "---",
        ""
    ]

    if not alerts:
        lines += ["暂无显著变化，持仓评分稳定。", ""]
    else:
        # 按紧急度排序
        severity_order = {"🔴": 0, "🟡": 1, "🟢": 2, "📈": 3}
        alerts.sort(key=lambda x: severity_order.get(x[0], 99))
        for icon, code, name, msg in alerts:
            lines += [f"### {icon} {name} `{code}`", f"- {msg}", ""]

    lines += [
        "---", "",
        "> ⚠️ 盘中预警仅供参考，不构成交易建议。",
    ]

    with open(ALERT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"[预警] 报告已保存到 {ALERT_FILE}")
    return str(ALERT_FILE)


def save_market_data(mkt):
    """将盘中行情的带前缀条目合并写入 market_data.json（覆盖同 code 项）"""
    # mkt 里既有 "sh600900" 也有 "600900" 裸码，只保留带前缀的
    prefixed_items = {k: v for k, v in mkt.items() if k.startswith(("sh", "sz", "bj"))}

    existing = {}
    if MARKET_FILE.exists():
        try:
            with open(MARKET_FILE, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            pass

    # 合并：用盘中实时数据覆盖同 key，保留大盘中未出现的其他条目
    existing.update(prefixed_items)
    with open(MARKET_FILE, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)
    print(f"[同步] 已将 {len(prefixed_items)} 条实时行情写入 market_data.json")


def regenerate_dashboard():
    """调用 generate_dashboard.py 重新生成 HTML 仪表盘"""
    print("[仪表盘] 重新生成前端仪表盘...")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    r = subprocess.run(
        [PYTHON_BIN, "-X", "utf8", str(DASHBOARD_SCRIPT)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, env=env, cwd=str(DASHBOARD_SCRIPT.parent)
    )
    print(r.stdout)
    if r.returncode != 0:
        print(f"[仪表盘] ⚠️ 生成失败: {r.stderr[:300]}")
    else:
        print("[仪表盘] ✅ 已刷新")


def run_scan(mode="compare", auto_trade=False):
    """
    mode:
      save_base — 采集行情并保存为基线（开盘后30分钟调用一次）
      compare    — 采集行情，对比基线，输出预警（盘中多次调用）
    auto_trade:
      True  — compare 模式结束后，自动调用 trade_engine.apply_trading 买卖（仅14:50推荐）
    """
    with open(PORTFOLIO, "r", encoding="utf-8") as f:
        portfolio = json.load(f)

    # 合并持仓+观察列表代码
    watchcodes = [s["code"] for s in portfolio.get("watchlist", [])]
    holdcodes  = list(portfolio.get("holdings", {}).keys())
    all_codes  = list(set(watchcodes + holdcodes))
    print(f"[扫描] 目标 {len(all_codes)} 只：持仓{len(portfolio.get('holdings',{}))}只 + 观察{len(portfolio.get('watchlist',[]))}只")

    # 采集盘中行情
    print("[扫描] 采集中...")
    mkt = fetch_intraday_prices(all_codes)
    if not mkt:
        print("[扫描] ❌ 行情获取失败，退出")
        return

    # 评分
    print("[扫描] 评分中...")
    today_str = date.today().isoformat()
    analyses  = {}
    for code in all_codes:
        item = mkt.get(code)
        if not item:
            continue
        analyses[code] = ae.analyze_stock(code, item, today_str)

    scores = {code: a["total_score"] for code, a in analyses.items()}

    if mode == "save_base":
        save_baseline(scores)
        # 保存行情并刷新仪表盘
        save_market_data(mkt)
        regenerate_dashboard()
        print("[扫描] ✅ 基线已保存，等待下次对比")
        return

    # compare 模式：对比基线
    base_time, base_scores = load_baseline()
    if not base_scores:
        print("[扫描] ⚠️ 未找到基线，先保存基线")
        save_baseline(scores)
        save_market_data(mkt)
        regenerate_dashboard()
        return

    print(f"[扫描] 对比基线（{base_time}）...")

    alerts = []
    for code, analysis in analyses.items():
        score     = analysis["total_score"]
        name      = analysis["name"]
        base_score = base_scores.get(code)
        if base_score is None:
            continue

        drop = score - base_score

        # 持仓预警（更严格）
        if code in portfolio.get("holdings", {}):
            if drop <= -8:
                alerts.append(("🔴", code, name, f"评分较基线跌{drop}分（{base_score}→{score}），建议考虑减仓"))
            elif drop <= -5:
                alerts.append(("🟡", code, name, f"评分较基线跌{drop}分（{base_score}→{score}），建议关注"))
            # 价格异动
            chg = analysis.get("change_pct", 0)
            if abs(chg) >= 5:
                alerts.append(("📈", code, name, f"价格异动 {chg:+.1f}%，评分{score}"))

        # 观察列表机会（评分大涨）
        else:
            if drop >= 8:
                alerts.append(("🟢", code, name, f"评分较基线涨+{drop}分（{base_score}→{score}），可关注买入机会"))

    # 输出预警
    scan_time = datetime.now().strftime("%H:%M:%S")
    if alerts:
        print(f"\n[预警] 发现 {len(alerts)} 条变化：")
        for icon, code, name, msg in alerts:
            print(f"  {icon} {name}({code}): {msg}")
        report_path = generate_alert_md(alerts, scan_time)
        print(f"[预警] 详细报告: {report_path}")
    else:
        print("\n[扫描] ✅ 无显著变化")

    # 将实时行情同步到 market_data.json 并刷新仪表盘
    save_market_data(mkt)
    regenerate_dashboard()

    # ═══════════════════════════════════════════
    #  自动交易（--auto-trade 模式，仅14:50推荐）
    # ═══════════════════════════════════════════
    if auto_trade:
        print("\n" + "=" * 50)
        print(f"[自动交易] 启用模式 — 复用 trade_engine.apply_trading 决策")
        print(f"[自动交易] 时点 {scan_time}，与 15:35 daily_runner 允许重复决策")

        # 把盘中行情写入 market_data.json（apply_trading 需要 mkt 来自文件）
        # save_market_data 已经写过，apply_trading 自己也会读 mkt 文件；
        # 但 apply_trading 不读文件，只接收参数，所以我们从已同步的 mkt 变量传入
        try:
            import trade_engine as te
            # 在调用前再次 load 最新 portfolio（防御并发）
            with open(PORTFOLIO, "r", encoding="utf-8") as f:
                p_now = json.load(f)
            # 取最新 mkt：合并盘中实时数据 + 文件中已有的大盘/科技股指数
            mkt_for_trade = dict(mkt)  # 已含持仓+观察
            # 关键：apply_trading 内部会从 mkt 找 sh000001 / 000001 计算大盘涨跌幅
            # 盘中扫描没拉大盘，这里兜底：尝试从文件补充
            try:
                with open(MARKET_FILE, "r", encoding="utf-8") as f:
                    file_mkt = json.load(f)
                for k, v in file_mkt.items():
                    if k not in mkt_for_trade and (k.startswith("sh000") or k.startswith("sz399") or k == "000001"):
                        mkt_for_trade[k] = v
            except Exception:
                pass

            txns, total_new, hv_new, cum_ret, all_analyses = te.apply_trading(
                p_now, mkt_for_trade, today_str
            )
            # 写回 portfolio.json（不写 daily_nav 留给 15:35 daily_runner）
            with open(PORTFOLIO, "w", encoding="utf-8") as f:
                json.dump(p_now, f, ensure_ascii=False, indent=2)

            if txns:
                print(f"\n[自动交易] ✅ 执行 {len(txns)} 笔操作")
                for t in txns:
                    icon = "🟢买" if t['type'] == '买入' else "🔴卖"
                    pnl = f"+¥{t['pnl']:,.0f}" if t.get('pnl', 0) != 0 else ""
                    print(f"  {icon} {t['name']}({t['code']}) {t['shares']}股 @ ¥{t['price']:.2f} | 评分{t.get('score',0)} | {t['trigger']} {pnl}")
            else:
                print(f"\n[自动交易] ⏸️ 无操作（未达买卖阈值）")

            # 写盘中交易记录到独立MD报告（不覆盖 daily_runner 的报告）
            intraday_txn_path = Path(__file__).parent / "reports" / f"intraday_txn_{date.today().isoformat()}.md"
            intraday_txn_path.parent.mkdir(parents=True, exist_ok=True)
            with open(intraday_txn_path, "a", encoding="utf-8") as f:
                f.write(f"\n## 盘中自动交易 · {scan_time}\n\n")
                if txns:
                    for t in txns:
                        icon = "🟢" if t['type'] == '买入' else "🔴"
                        pnl = f"+¥{t['pnl']:,.0f}" if t.get('pnl', 0) != 0 else ""
                        f.write(f"- {icon} **{t['type']}** {t['name']}({t['code']}) {t['shares']}股 @ ¥{t['price']:.2f} | 评分{t.get('score',0)} | {t['trigger']} {pnl}\n")
                        f.write(f"  - 原因：{t.get('reason','')[:200]}\n")
                else:
                    f.write("- 无操作（未达买卖阈值）\n")
                f.write(f"\n- 总资产：¥{total_new:,.2f} | 持仓：{len(p_now['holdings'])} 只\n")
                f.write(f"\n---\n")
            print(f"[自动交易] 记录: {intraday_txn_path}")

            # 刷新仪表盘（用最新 portfolio）
            regenerate_dashboard()

        except Exception as e:
            print(f"[自动交易] ❌ 失败: {e}")
            import traceback
            traceback.print_exc()


if __name__ == "__main__":
    mode = "compare"
    if "--save-base" in sys.argv:
        mode = "save_base"
    elif "--compare" in sys.argv:
        mode = "compare"
    elif len(sys.argv) > 1:
        mode = sys.argv[1]

    auto_trade = "--auto-trade" in sys.argv

    run_scan(mode, auto_trade=auto_trade)
