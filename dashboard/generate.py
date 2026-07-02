#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股模拟炒股 — 美观HTML仪表盘生成器 v1.1
读取 portfolio.json + market_data.json，生成自包含HTML仪表盘
"""

import json, os, sys
from datetime import datetime, date
from pathlib import Path

_project_root = Path(__file__).parent.parent.resolve()
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

import core.analysis_engine as ae

# ═══════════════════════════════════════════════════
#  数据工具
# ═══════════════════════════════════════════════════

def normalize_code(code):
    c = str(code).strip()
    if c.startswith(('sh', 'sz', 'SH', 'SZ')):
        return c[2:]
    return c

def lookup_market(market_data, code):
    bare = normalize_code(code)
    for key in [code, f'sh{bare}', f'sz{bare}', bare]:
        if key in market_data:
            return market_data[key]
    return None

def load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)

def fmt_money(v):
    if abs(v) >= 10000:
        return f"¥{v/10000:.2f}万"
    return f"¥{v:,.2f}"

def fmt_pct(v):
    sign = '+' if v >= 0 else ''
    return f"{sign}{v:.2f}%"

def color_class(v):
    return 'profit' if v >= 0 else 'loss'

# ═══════════════════════════════════════════════════
#  自动分析引擎
# ═══════════════════════════════════════════════════

def auto_analyze(holding, mkt, code, portfolio, today_str):
    """为每只持仓生成多维度自动分析"""
    if not mkt:
        return [("数据", "暂无行情数据", "neutral")]

    analyses = []
    pe = mkt.get('pe_ratio', 0) or 0
    pb = mkt.get('pb_ratio', 0) or 0
    chg = mkt.get('change_pct', 0) or 0
    price = mkt.get('price', 0)
    cost = holding['avg_cost']
    shares = holding['shares']
    value = shares * price
    pnl = (price - cost) * shares
    pnl_pct = (price - cost) / cost * 100 if cost > 0 else 0

    # ── 估值分析 ──
    if pe < 0:
        analyses.append(("📊 估值", f"PE为负（亏损企业），不适用PE估值；PB {pb:.2f}", "risk"))
    elif pe > 100:
        analyses.append(("📊 估值", f"PE {pe:.1f} 极高，估值靠远期预期支撑，泡沫风险大；PB {pb:.2f}", "risk"))
    elif pe > 50:
        analyses.append(("📊 估值", f"PE {pe:.1f} 偏高，需关注盈利增速是否能消化估值；PB {pb:.2f}", "warning"))
    elif pe > 25:
        analyses.append(("📊 估值", f"PE {pe:.1f} 中等偏高；PB {pb:.2f}", "neutral"))
    elif pe > 10:
        analyses.append(("📊 估值", f"PE {pe:.1f} 合理区间；PB {pb:.2f}", "positive"))
    else:
        analyses.append(("📊 估值", f"PE {pe:.1f} 偏低，估值有吸引力；PB {pb:.2f}", "positive"))

    # ── 动能分析 ──
    vol = mkt.get('volume', 0)
    if chg > 5:
        analyses.append(("🚀 动能", f"当日涨幅 +{chg:.1f}%，强势上涨；成交量 {vol/10000:.0f}万手", "positive"))
    elif chg > 2:
        analyses.append(("🚀 动能", f"当日涨幅 +{chg:.1f}%，偏强；成交量 {vol/10000:.0f}万手", "positive"))
    elif chg > 0:
        analyses.append(("🚀 动能", f"当日涨幅 +{chg:.1f}%，温和上行；成交量 {vol/10000:.0f}万手", "neutral"))
    elif chg > -3:
        analyses.append(("🚀 动能", f"当日跌幅 {chg:.1f}%，小幅调整；成交量 {vol/10000:.0f}万手", "warning"))
    else:
        analyses.append(("🚀 动能", f"当日跌幅 {chg:.1f}%，明显走弱；成交量 {vol/10000:.0f}万手", "risk"))

    # ── 盈亏分析 ──
    if pnl > 0:
        analyses.append(("💰 盈亏", f"浮盈 {fmt_money(pnl)}（+{pnl_pct:.1f}%），距止盈线(+12%)还差 {12-pnl_pct:.1f}pp", "positive"))
    elif pnl < 0:
        stop_dist = 5 - abs(pnl_pct)
        if stop_dist < 2:
            analyses.append(("💰 盈亏", f"浮亏 {fmt_money(abs(pnl))}（{pnl_pct:.1f}%），距止损线(-5%)仅 {stop_dist:.1f}pp，需警惕", "risk"))
        else:
            analyses.append(("💰 盈亏", f"浮亏 {fmt_money(abs(pnl))}（{pnl_pct:.1f}%），距止损线(-5%)还有 {stop_dist:.1f}pp", "warning"))
    else:
        analyses.append(("💰 盈亏", "持平（买入当日）", "neutral"))

    # ── 持仓分析 ──
    total_assets = portfolio['cash'] + sum(
        h['shares'] * (lookup_market(market_data_global, c) or {}).get('price', h['avg_cost'])
        for c, h in portfolio['holdings'].items()
    ) if market_data_global else portfolio['cash'] + value
    weight = value / total_assets * 100 if total_assets > 0 else 0

    buy_date = holding.get('buy_date', today_str)
    try:
        days_held = (datetime.strptime(today_str, '%Y-%m-%d').date() -
                     datetime.strptime(buy_date, '%Y-%m-%d').date()).days
    except:
        days_held = 0

    if weight > 25:
        analyses.append(("📦 仓位", f"占比 {weight:.1f}%（{fmt_money(value)}），仓位偏重，注意分散风险", "warning"))
    elif weight > 10:
        analyses.append(("📦 仓位", f"占比 {weight:.1f}%（{fmt_money(value)}），仓位适中", "neutral"))
    else:
        analyses.append(("📦 仓位", f"占比 {weight:.1f}%（{fmt_money(value)}），仓位较轻", "positive"))

    if days_held >= 12:
        analyses.append(("⏰ 持期", f"已持有 {days_held} 天，接近15天超时阈值", "warning"))
    elif days_held >= 8:
        analyses.append(("⏰ 持期", f"已持有 {days_held} 天", "neutral"))
    else:
        analyses.append(("⏰ 持期", f"已持有 {days_held} 天，新建仓", "positive"))

    return analyses


# ═══════════════════════════════════════════════════
#  CSS
# ═══════════════════════════════════════════════════

CSS = """
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;background:#f0f2f5;color:#1e293b;line-height:1.6;font-size:14px}
.container{max-width:1200px;margin:0 auto;padding:20px}

/* Header */
.hero{background:linear-gradient(135deg,#667eea 0%,#764ba2 100%);color:#fff;padding:32px;border-radius:16px;margin-bottom:24px;box-shadow:0 8px 32px rgba(102,126,234,.3)}
.hero h1{font-size:28px;font-weight:700;margin-bottom:6px}
.hero .sub{font-size:15px;opacity:.9}
.hero .meta{display:flex;gap:24px;margin-top:16px;flex-wrap:wrap}
.hero .meta-item{background:rgba(255,255,255,.15);padding:8px 16px;border-radius:8px;font-size:13px;backdrop-filter:blur(4px)}

/* Summary Cards */
.summary-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;margin-bottom:24px}
.summary-card{background:#fff;border-radius:12px;padding:20px;box-shadow:0 2px 8px rgba(0,0,0,.06);transition:transform .2s,box-shadow .2s}
.summary-card:hover{transform:translateY(-2px);box-shadow:0 4px 16px rgba(0,0,0,.1)}
.summary-card .label{font-size:13px;color:#64748b;margin-bottom:8px}
.summary-card .value{font-size:26px;font-weight:700;color:#1e293b}
.summary-card .sub{font-size:12px;margin-top:4px}
.summary-card .icon{float:right;font-size:28px;opacity:.2}

/* Section */
.section{background:#fff;border-radius:12px;padding:24px;margin-bottom:20px;box-shadow:0 2px 8px rgba(0,0,0,.06)}
.section h2{font-size:18px;font-weight:700;margin-bottom:16px;color:#1e293b;display:flex;align-items:center;gap:8px}
.section h2 .badge{font-size:12px;font-weight:400;color:#64748b;background:#f1f5f9;padding:2px 10px;border-radius:10px}

/* Holdings */
.holdings-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:16px}
.holding-card{border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;transition:border-color .2s}
.holding-card:hover{border-color:#6366f1}
.holding-header{padding:16px;display:flex;justify-content:space-between;align-items:center}
.holding-name{font-size:16px;font-weight:700}
.holding-code{font-size:12px;color:#64748b;margin-left:8px}
.holding-pnl-badge{padding:4px 12px;border-radius:6px;font-size:13px;font-weight:600}
.holding-body{padding:0 16px 16px}
.holding-stats{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:12px}
.stat-item{text-align:center;padding:8px;background:#f8fafc;border-radius:6px}
.stat-item .stat-label{font-size:11px;color:#64748b;margin-bottom:2px}
.stat-item .stat-value{font-size:14px;font-weight:600}
.holding-reason{background:#f0f4ff;border-left:3px solid #6366f1;padding:8px 12px;border-radius:0 6px 6px 0;font-size:12px;color:#475569;margin-bottom:12px}
.holding-analysis{border-top:1px solid #f1f5f9;padding-top:12px}
.analysis-title{font-size:12px;font-weight:600;color:#64748b;margin-bottom:8px;text-transform:uppercase;letter-spacing:.5px}
.analysis-item{display:flex;align-items:flex-start;gap:8px;padding:4px 0;font-size:12px}
.analysis-tag{display:inline-block;padding:1px 6px;border-radius:3px;font-size:11px;font-weight:600;white-space:nowrap;min-width:70px;text-align:center}
.tag-positive{background:#d1fae5;color:#065f46}
.tag-warning{background:#fef3c7;color:#92400e}
.tag-risk{background:#fee2e2;color:#991b1b}
.tag-neutral{background:#e0e7ff;color:#3730a3}

/* Transactions */
.txn-table{width:100%;border-collapse:collapse;font-size:13px}
.txn-table th{text-align:left;padding:10px 12px;background:#f8fafc;color:#64748b;font-weight:600;border-bottom:2px solid #e2e8f0;white-space:nowrap}
.txn-table td{padding:10px 12px;border-bottom:1px solid #f1f5f9}
.txn-table tr:hover{background:#f8fafc}
.txn-type{padding:2px 8px;border-radius:4px;font-size:12px;font-weight:600}
.txn-buy{background:#d1fae5;color:#065f46}
.txn-sell{background:#fee2e2;color:#991b1b}
.txn-pnl-positive{color:#059669;font-weight:600}
.txn-pnl-negative{color:#dc2626;font-weight:600}
.txn-reason{font-size:12px;color:#64748b;max-width:280px}

/* Chart */
.chart-container{position:relative;width:100%}
.chart-svg{width:100%;height:auto;display:block}
.chart-legend{display:flex;gap:16px;margin-top:8px;font-size:12px;color:#64748b}
.chart-legend span{display:flex;align-items:center;gap:4px}
.legend-dot{width:12px;height:3px;border-radius:2px}

/* Watchlist */
.watchlist-table{width:100%;border-collapse:collapse;font-size:13px}
.watchlist-table th{text-align:right;padding:8px 10px;background:#f8fafc;color:#64748b;font-weight:600;border-bottom:2px solid #e2e8f0}
.watchlist-table th:first-child{text-align:left}
.watchlist-table td{text-align:right;padding:8px 10px;border-bottom:1px solid #f1f5f9}
.watchlist-table td:first-child{text-align:left}
.watchlist-table tr:hover{background:#f8fafc}
.wl-change-positive{color:#059669;font-weight:600}
.wl-change-negative{color:#dc2626;font-weight:600}
.wl-held{background:#f0f4ff}

/* Strategy */
.strategy-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
.strategy-item{padding:12px;background:#f8fafc;border-radius:8px;border-left:3px solid #6366f1}
.strategy-item .strat-label{font-size:12px;color:#64748b;margin-bottom:4px}
.strategy-item .strat-value{font-size:14px;font-weight:600;color:#1e293b}

/* Expert Analysis */
.expert-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:16px}
.expert-card{border:1px solid #e2e8f0;border-radius:12px;padding:16px}
.expert-card-header{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.expert-avatar{width:36px;height:36px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:18px;flex-shrink:0}
.expert-name{font-size:14px;font-weight:700}
.expert-title{font-size:12px;color:#64748b}
.expert-content{font-size:12px;color:#475569;line-height:1.7}
.expert-content strong{color:#1e293b}
.expert-content em{color:#dc2626;font-style:normal;font-weight:600}

/* Deep Analysis */
.deep-analysis{margin-bottom:20px}
.da-card{background:#fff;border-radius:14px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,.06);margin-bottom:20px;border:1px solid #e2e8f0}
.da-card-header{padding:18px 24px;display:flex;justify-content:space-between;align-items:center;background:linear-gradient(135deg,#f8fafc 0%,#f1f5f9 100%);border-bottom:1px solid #e2e8f0}
.da-stock-name{font-size:18px;font-weight:700;color:#1e293b}
.da-stock-code{font-size:13px;color:#64748b;margin-left:8px}
.da-verdict-badge{padding:6px 16px;border-radius:20px;font-size:13px;font-weight:700}
.da-verdict-positive{background:#d1fae5;color:#065f46}
.da-verdict-warning{background:#fef3c7;color:#92400e}
.da-verdict-risk{background:#fee2e2;color:#991b1b}
.da-verdict-neutral{background:#e0e7ff;color:#3730a3}
.da-body{padding:20px 24px}
.da-section-title{font-size:13px;font-weight:700;color:#6366f1;margin-bottom:10px;display:flex;align-items:center;gap:6px;text-transform:uppercase;letter-spacing:.5px}
.da-grid{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-bottom:16px}
.da-panel{background:#f8fafc;border-radius:10px;padding:14px}
.da-panel-title{font-size:12px;font-weight:600;color:#64748b;margin-bottom:8px}
.da-panel-text{font-size:13px;color:#334155;line-height:1.7}
.da-panel-text strong{color:#1e293b}
.da-metrics-row{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:16px}
.da-metric-chip{padding:6px 12px;border-radius:8px;font-size:12px;background:#f1f5f9}
.da-metric-chip .mc-label{color:#64748b;margin-right:4px}
.da-metric-chip .mc-value{font-weight:700;color:#1e293b}
.da-metric-positive .mc-value{color:#059669}
.da-metric-risk .mc-value{color:#dc2626}
.da-metric-neutral .mc-value{color:#475569}
.da-catalysts{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:16px}
.da-catalyst-list{list-style:none;padding:0}
.da-catalyst-item{display:flex;align-items:flex-start;gap:8px;padding:6px 0;font-size:12px;color:#475569;line-height:1.6}
.da-catalyst-icon{font-size:14px;flex-shrink:0;margin-top:1px}
.da-catalyst-positive .da-catalyst-icon{color:#059669}
.da-catalyst-risk .da-catalyst-icon{color:#dc2626}
.da-risk-box{background:#fef2f2;border:1px solid #fecaca;border-radius:10px;padding:14px;margin-bottom:16px}
.da-risk-box .da-section-title{color:#dc2626}
.da-risk-list{list-style:none;padding:0}
.da-risk-item{display:flex;align-items:flex-start;gap:8px;padding:4px 0;font-size:12px;color:#991b1b;line-height:1.6}
.da-risk-item::before{content:"⚠";flex-shrink:0}
.da-track-box{background:#f0f4ff;border:1px solid #c7d2fe;border-radius:10px;padding:14px}
.da-track-box .da-section-title{color:#4338ca}
.da-track-list{list-style:none;padding:0;display:flex;flex-wrap:wrap;gap:8px}
.da-track-item{background:#fff;padding:4px 10px;border-radius:6px;font-size:12px;color:#4338ca;border:1px solid #e0e7ff}

/* Portfolio Diagnosis */
.diagnosis-card{background:linear-gradient(135deg,#1e293b 0%,#334155 100%);color:#e2e8f0;border-radius:14px;padding:24px;margin-bottom:20px;box-shadow:0 4px 16px rgba(30,41,59,.2)}
.diagnosis-card h2{color:#fff;font-size:18px;margin-bottom:16px}
.diagnosis-item{padding:12px 0;border-bottom:1px solid rgba(255,255,255,.1)}
.diagnosis-item:last-child{border-bottom:none}
.diagnosis-label{font-size:12px;color:#94a3b8;margin-bottom:4px;display:flex;align-items:center;gap:6px}
.diagnosis-text{font-size:14px;color:#e2e8f0;line-height:1.7}
.diagnosis-text strong{color:#fbbf24}
.diagnosis-text em{color:#f87171;font-style:normal;font-weight:600}

/* Score Ranking Table */
.score-table{width:100%;border-collapse:collapse;font-size:13px}
.score-table th{text-align:center;padding:8px 10px;background:#f8fafc;color:#64748b;font-weight:600;border-bottom:2px solid #e2e8f0;white-space:nowrap}
.score-table th:first-child{text-align:left}
.score-table td{text-align:center;padding:8px 10px;border-bottom:1px solid #f1f5f9}
.score-table td:first-child{text-align:left}
.score-table tr:hover{background:#f8fafc}
.score-total{font-weight:700;font-size:15px}
.score-bar{display:inline-block;width:40px;height:6px;border-radius:3px;background:#e2e8f0;vertical-align:middle;margin-right:4px;overflow:hidden}
.score-bar-fill{height:100%;border-radius:3px}
.score-badge{padding:2px 8px;border-radius:4px;font-size:11px;font-weight:600}
.score-strong{background:#d1fae5;color:#065f46}
.score-buy{background:#dbeafe;color:#1e40af}
.score-hold{background:#fef3c7;color:#92400e}
.score-weak{background:#fee2e2;color:#991b1b}
.score-sell{background:#fecaca;color:#7f1d1d}

/* Score Progress Bars in Holdings */
.score-radars{display:grid;grid-template-columns:repeat(5,1fr);gap:6px;margin-top:10px;padding-top:10px;border-top:1px solid #f1f5f9}
.score-radar-item{text-align:center}
.score-radar-label{font-size:10px;color:#64748b;margin-bottom:4px}
.score-radar-bar{width:100%;height:6px;border-radius:3px;background:#e2e8f0;overflow:hidden}
.score-radar-fill{height:100%;border-radius:3px;transition:width .3s}
.score-radar-value{font-size:11px;font-weight:600;margin-top:3px;color:#475569}

/* Hot Tech Section */
.hot-tech-section{background:linear-gradient(135deg,#fef3c7 0%,#fde68a 50%,#fbbf24 100%);border-radius:14px;padding:24px;margin-bottom:20px;box-shadow:0 4px 16px rgba(251,191,36,.15);border:1px solid rgba(251,191,36,.3)}
.hot-tech-section h2{color:#78350f;font-size:18px;font-weight:700;margin-bottom:16px;display:flex;align-items:center;gap:8px}
.hot-tech-section h2 .badge{font-size:12px;font-weight:400;color:#92400e;background:rgba(255,255,255,.5);padding:2px 10px;border-radius:10px}
.hot-tech-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px}
.hot-tech-card{background:#fff;border-radius:12px;padding:18px;box-shadow:0 2px 8px rgba(120,53,15,.1);border:1px solid rgba(251,191,36,.2);transition:transform .2s,box-shadow .2s}
.hot-tech-card:hover{transform:translateY(-2px);box-shadow:0 4px 16px rgba(120,53,15,.2)}
.hot-tech-header{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;padding-bottom:12px;border-bottom:1px dashed #fbbf24}
.hot-tech-name{font-size:16px;font-weight:700;color:#1e293b}
.hot-tech-code{font-size:12px;color:#64748b;margin-left:6px}
.hot-tech-body{padding:0}
.hot-tech-stats{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:12px}
.hot-tech-stats .stat-item{background:linear-gradient(135deg,#fffbeb 0%,#fef3c7 100%);border:1px solid rgba(251,191,36,.2)}
.policy-badge{display:inline-block;padding:2px 8px;border-radius:4px;font-size:11px;font-weight:600;margin-left:4px}
.badg-pos{background:#d1fae5;color:#065f46}
.badg-neg{background:#fee2e2;color:#991b1b}
.badg-neu{background:#e0e7ff;color:#3730a3}
.hot-tech-news-label{font-size:12px;font-weight:600;color:#92400e;margin-bottom:6px;padding-top:6px;border-top:1px solid rgba(251,191,36,.2)}
.hot-tech-news{display:flex;flex-direction:column;gap:6px}
.news-item{display:flex;align-items:flex-start;gap:8px;padding:6px 8px;background:#fffbeb;border-radius:6px;transition:background .2s}
.news-item:hover{background:#fef3c7}
.news-dot{width:6px;height:6px;border-radius:50%;flex-shrink:0;margin-top:7px}
.news-title{font-size:12px;color:#1e293b;line-height:1.5}
.news-time{font-size:10px;color:#94a3b8;margin-top:2px}

/* Footer */
.footer{text-align:center;padding:20px;font-size:12px;color:#94a3b8}

/* Responsive */
@media(max-width:768px){
  .holdings-grid{grid-template-columns:1fr}
  .holding-stats{grid-template-columns:repeat(2,1fr)}
  .hero h1{font-size:22px}
  .summary-card .value{font-size:22px}
}

/* Animations */
@keyframes fadeIn{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:translateY(0)}}
.section,.summary-card,.holding-card{animation:fadeIn .4s ease-out}
.profit{color:#059669}
.loss{color:#dc2626}
"""

# ═══════════════════════════════════════════════════
#  HTML 生成
# ═══════════════════════════════════════════════════

market_data_global = None  # 全局引用，供 auto_analyze 使用

def generate_hero(date_str, day_count, portfolio):
    return f"""
    <div class="hero">
      <h1>📈 A股模拟炒股日报</h1>
      <div class="sub">{date_str} · 第 {day_count} 个交易日 · 初始资金 ¥100,000</div>
      <div class="meta">
        <div class="meta-item">💼 总资产 {fmt_money(portfolio['cash'] + sum_holding_value(portfolio))}</div>
        <div class="meta-item">💵 现金 {fmt_money(portfolio['cash'])}</div>
        <div class="meta-item">📊 持仓 {len(portfolio['holdings'])} 只</div>
        <div class="meta-item">🔄 累计交易 {len(portfolio['transactions'])} 笔</div>
      </div>
    </div>"""

def sum_holding_value(portfolio):
    total = 0
    for code, h in portfolio['holdings'].items():
        mkt = lookup_market(market_data_global, code) if market_data_global else None
        price = mkt['price'] if mkt else h['avg_cost']
        total += h['shares'] * price
    return total

def generate_summary_cards(portfolio, metrics):
    total_assets = metrics['total_assets']
    cash = portfolio['cash']
    holdings_val = metrics['holdings_value']
    cum_ret = metrics['cum_return']
    cum_pnl = total_assets - portfolio['initial_capital']

    ret_color = 'profit' if cum_ret >= 0 else 'loss'
    ret_sign = '+' if cum_ret >= 0 else ''

    return f"""
    <div class="summary-grid">
      <div class="summary-card">
        <span class="icon">💰</span>
        <div class="label">总资产</div>
        <div class="value">{fmt_money(total_assets)}</div>
        <div class="sub">初始 ¥100,000</div>
      </div>
      <div class="summary-card">
        <span class="icon">💵</span>
        <div class="label">可用现金</div>
        <div class="value">{fmt_money(cash)}</div>
        <div class="sub">占比 {cash/total_assets*100:.1f}%</div>
      </div>
      <div class="summary-card">
        <span class="icon">📊</span>
        <div class="label">持仓市值</div>
        <div class="value">{fmt_money(holdings_val)}</div>
        <div class="sub">占比 {holdings_val/total_assets*100:.1f}%</div>
      </div>
      <div class="summary-card">
        <span class="icon">📈</span>
        <div class="label">累计盈亏</div>
        <div class="value {ret_color}">{ret_sign}{fmt_money(cum_pnl)}</div>
        <div class="sub {ret_color}">{ret_sign}{cum_ret:.2f}%</div>
      </div>
    </div>"""

def generate_holdings(portfolio, today_str):
    if not portfolio['holdings']:
        return '<div class="section"><h2>当前持仓</h2><p style="color:#64748b;text-align:center;padding:20px">暂无持仓</p></div>'

    cards = []
    for code, h in portfolio['holdings'].items():
        mkt = lookup_market(market_data_global, code)
        if not mkt:
            continue

        price = mkt['price']
        cost = h['avg_cost']
        shares = h['shares']
        value = shares * price
        pnl = (price - cost) * shares
        pnl_pct = (price - cost) / cost * 100
        chg = mkt.get('change_pct', 0)
        pe = mkt.get('pe_ratio', 0) or 0
        pb = mkt.get('pb_ratio', 0) or 0

        pnl_color = 'profit' if pnl >= 0 else 'loss'
        pnl_sign = '+' if pnl >= 0 else ''
        chg_color = 'wl-change-positive' if chg >= 0 else 'wl-change-negative'
        chg_sign = '+' if chg >= 0 else ''

        # 自动分析
        analyses = auto_analyze(h, mkt, code, portfolio, today_str)
        analysis_html = ""
        for label, text, level in analyses:
            analysis_html += f'<div class="analysis-item"><span class="analysis-tag tag-{level}">{label}</span><span>{text}</span></div>'

        # 5维度评分进度条
        ae_result = ae.analyze_stock(code, mkt)
        ae_d = ae_result['dimensions']
        def bar_fill(score, max_score):
            pct = score / max_score * 100
            if pct >= 80: color = '#10b981'
            elif pct >= 60: color = '#3b82f6'
            elif pct >= 40: color = '#f59e0b'
            else: color = '#ef4444'
            return f'<div class="score-radar-fill" style="width:{pct:.0f}%;background:{color}"></div>'

        score_badge_class = 'score-strong' if ae_result['total_score'] >= 75 else 'score-buy' if ae_result['total_score'] >= 65 else 'score-hold' if ae_result['total_score'] >= 50 else 'score-weak' if ae_result['total_score'] >= 40 else 'score-sell'
        radar_html = f"""
        <div class="score-radars">
          <div class="score-radar-item">
            <div class="score-radar-label">估值 {ae_d['valuation']['score']}/25</div>
            <div class="score-radar-bar">{bar_fill(ae_d['valuation']['score'], 25)}</div>
          </div>
          <div class="score-radar-item">
            <div class="score-radar-label">产业 {ae_d['sector']['score']}/20</div>
            <div class="score-radar-bar">{bar_fill(ae_d['sector']['score'], 20)}</div>
          </div>
          <div class="score-radar-item">
            <div class="score-radar-label">资金 {ae_d['capital']['score']}/20</div>
            <div class="score-radar-bar">{bar_fill(ae_d['capital']['score'], 20)}</div>
          </div>
          <div class="score-radar-item">
            <div class="score-radar-label">基本面 {ae_d['fundamental']['score']}/20</div>
            <div class="score-radar-bar">{bar_fill(ae_d['fundamental']['score'], 20)}</div>
          </div>
          <div class="score-radar-item">
            <div class="score-radar-label">技术 {ae_d['technical']['score']}/15</div>
            <div class="score-radar-bar">{bar_fill(ae_d['technical']['score'], 15)}</div>
          </div>
        </div>
        <div style="text-align:center;margin-top:8px">
          <span class="score-badge {score_badge_class}" style="font-size:13px">综合评分 {ae_result['total_score']}/100 — {ae_result['recommendation']}</span>
        </div>"""

        cards.append(f"""
        <div class="holding-card">
          <div class="holding-header">
            <div>
              <span class="holding-name">{h['name']}</span>
              <span class="holding-code">{code}</span>
            </div>
            <div class="holding-pnl-badge" style="background:{'#d1fae5' if pnl>=0 else '#fee2e2'};color:{'#065f46' if pnl>=0 else '#991b1b'}">
              {pnl_sign}{pnl_pct:.1f}%
            </div>
          </div>
          <div class="holding-body">
            <div class="holding-stats">
              <div class="stat-item"><div class="stat-label">现价</div><div class="stat-value">¥{price:.2f}</div></div>
              <div class="stat-item"><div class="stat-label">成本</div><div class="stat-value">¥{cost:.2f}</div></div>
              <div class="stat-item"><div class="stat-label">持仓</div><div class="stat-value">{shares}股</div></div>
              <div class="stat-item"><div class="stat-label">市值</div><div class="stat-value">{fmt_money(value)}</div></div>
            </div>
            <div class="holding-stats">
              <div class="stat-item"><div class="stat-label">当日涨跌</div><div class="stat-value {chg_color}">{chg_sign}{chg:.1f}%</div></div>
              <div class="stat-item"><div class="stat-label">PE</div><div class="stat-value">{pe:.1f}</div></div>
              <div class="stat-item"><div class="stat-label">PB</div><div class="stat-value">{pb:.2f}</div></div>
              <div class="stat-item"><div class="stat-label">浮盈亏</div><div class="stat-value {pnl_color}">{pnl_sign}{fmt_money(pnl)}</div></div>
            </div>
            <div class="holding-reason">📌 买入原因：{h.get('buy_reason', '趋势追踪买入')}</div>
            <div class="holding-analysis">
              <div class="analysis-title">🔍 多维度分析</div>
              {analysis_html}
              {radar_html}
            </div>
          </div>
        </div>""")

    return f'<div class="section"><h2>当前持仓 <span class="badge">{len(portfolio["holdings"])} 只</span></h2><div class="holdings-grid">{"".join(cards)}</div></div>'


def generate_score_ranking(portfolio):
    """生成5维度评分排行表"""
    results = []
    held_bare = {normalize_code(c) for c in portfolio['holdings']}

    for s in portfolio.get('watchlist', []):
        mkt = lookup_market(market_data_global, s['code'])
        if not mkt:
            continue
        analysis = ae.analyze_stock(s['code'], mkt)
        analysis['_held'] = normalize_code(s['code']) in held_bare
        results.append(analysis)

    results.sort(key=lambda x: x['total_score'], reverse=True)

    def score_class(score):
        if score >= 75: return 'score-strong'
        if score >= 65: return 'score-buy'
        if score >= 50: return 'score-hold'
        if score >= 40: return 'score-weak'
        return 'score-sell'

    def bar_color(score, max_score):
        pct = score / max_score
        if pct >= 0.8: return '#10b981'
        if pct >= 0.6: return '#3b82f6'
        if pct >= 0.4: return '#f59e0b'
        return '#ef4444'

    rows = []
    for i, a in enumerate(results, 1):
        d = a['dimensions']
        sc = score_class(a['total_score'])
        held_tag = ' <span style="color:#6366f1;font-size:10px">[持仓]</span>' if a.get('_held') else ''
        rows.append(f"""
        <tr>
          <td>{i}. {a['name']}{held_tag}<span style="color:#94a3b8;font-size:11px;margin-left:4px">{a['code']}</span></td>
          <td><span class="score-badge {sc}">{a['total_score']}</span></td>
          <td>{d['valuation']['score']}<span style="color:#cbd5e1">/25</span></td>
          <td>{d['sector']['score']}<span style="color:#cbd5e1">/20</span></td>
          <td>{d['capital']['score']}<span style="color:#cbd5e1">/20</span></td>
          <td>{d['fundamental']['score']}<span style="color:#cbd5e1">/20</span></td>
          <td>{d['technical']['score']}<span style="color:#cbd5e1">/15</span></td>
          <td><span class="score-badge {sc}">{a['recommendation']}</span></td>
        </tr>""")

    return f"""
    <div class="section">
      <h2>📊 5维度评分排行 <span class="badge">{len(results)} 只股票</span></h2>
      <p style="font-size:12px;color:#64748b;margin-bottom:12px">买入线 ≥ <strong style="color:#3b82f6">65分</strong> ｜ 分析卖出 < <strong style="color:#ef4444">40分</strong> ｜ 满分100（估值25+产业20+资金20+基本面20+技术15）</p>
      <div style="overflow-x:auto">
        <table class="score-table">
          <thead><tr>
            <th>股票</th><th>总分</th><th>估值<br><small>25</small></th><th>产业<br><small>20</small></th><th>资金<br><small>20</small></th><th>基本面<br><small>20</small></th><th>技术<br><small>15</small></th><th>建议</th>
          </tr></thead>
          <tbody>{"".join(rows)}</tbody>
        </table>
      </div>
    </div>"""


def generate_transactions(portfolio):
    if not portfolio['transactions']:
        return '<div class="section"><h2>交易记录</h2><p style="color:#64748b;text-align:center;padding:20px">暂无交易</p></div>'

    rows = []
    for t in reversed(portfolio['transactions']):
        txn_class = 'txn-buy' if t['type'] == '买入' else 'txn-sell'
        pnl_html = ''
        if t['type'] == '卖出' and t.get('pnl', 0) != 0:
            pnl_class = 'txn-pnl-positive' if t['pnl'] >= 0 else 'txn-pnl-negative'
            sign = '+' if t['pnl'] >= 0 else ''
            pnl_html = f'<td class="{pnl_class}">{sign}{fmt_money(t["pnl"])}</td>'
        else:
            pnl_html = '<td style="color:#cbd5e1">—</td>'

        rows.append(f"""
        <tr>
          <td>{t['date']}</td>
          <td><span class="txn-type {txn_class}">{t['type']}</span></td>
          <td>{t['name']}<span style="color:#94a3b8;font-size:11px;margin-left:4px">{t['code']}</span></td>
          <td>{t['shares']}</td>
          <td>¥{t['price']:.2f}</td>
          <td>{fmt_money(t['amount'])}</td>
          {pnl_html}
          <td class="txn-reason">{t.get('reason', '')}</td>
        </tr>""")

    return f"""
    <div class="section">
      <h2>交易记录 <span class="badge">{len(portfolio["transactions"])} 笔</span></h2>
      <div style="overflow-x:auto">
        <table class="txn-table">
          <thead><tr>
            <th>日期</th><th>类型</th><th>股票</th><th>数量</th><th>价格</th><th>金额</th><th>盈亏</th><th>原因</th>
          </tr></thead>
          <tbody>{"".join(rows)}</tbody>
        </table>
      </div>
    </div>"""


def generate_nav_chart(portfolio):
    nav_points = portfolio.get('daily_nav', [])
    if len(nav_points) < 2:
        nav_points = [
            {"date": portfolio.get('start_date', ''), "total_assets": portfolio['initial_capital'], "cumulative_return": 0},
            {"date": datetime.now().strftime('%Y-%m-%d'), "total_assets": portfolio['cash'] + sum_holding_value(portfolio), "cumulative_return": 0}
        ]

    # 去重（同一天的只保留最后一个）
    seen = {}
    for p in nav_points:
        seen[p['date']] = p
    nav_points = list(seen.values())

    if len(nav_points) < 2:
        return '<div class="section"><h2>资产走势</h2><p style="color:#64748b;text-align:center;padding:20px">数据不足，至少需要2个交易日</p></div>'

    W, H = 760, 280
    PAD_L, PAD_R, PAD_T, PAD_B = 60, 20, 20, 40
    chart_w = W - PAD_L - PAD_R
    chart_h = H - PAD_T - PAD_B

    values = [p['total_assets'] for p in nav_points]
    min_v = min(values + [portfolio['initial_capital']]) * 0.98
    max_v = max(values + [portfolio['initial_capital']]) * 1.02
    v_range = max_v - min_v if max_v > min_v else 1

    n = len(nav_points)
    def x(i):
        if n <= 1: return PAD_L
        return PAD_L + chart_w * i / (n - 1)
    def y(v):
        return PAD_T + chart_h * (1 - (v - min_v) / v_range)

    # Grid lines
    grid_lines = ""
    for i in range(5):
        gy = PAD_T + chart_h * i / 4
        gv = max_v - v_range * i / 4
        grid_lines += f'<line x1="{PAD_L}" y1="{gy:.1f}" x2="{W-PAD_R}" y2="{gy:.1f}" stroke="#f1f5f9" stroke-width="1"/>'
        grid_lines += f'<text x="{PAD_L-8}" y="{gy+4:.1f}" text-anchor="end" font-size="10" fill="#94a3b8">{gv/10000:.1f}万</text>'

    # Initial capital reference line
    init_y = y(portfolio['initial_capital'])
    ref_line = f'<line x1="{PAD_L}" y1="{init_y:.1f}" x2="{W-PAD_R}" y2="{init_y:.1f}" stroke="#cbd5e1" stroke-width="1" stroke-dasharray="4,4"/>'
    ref_line += f'<text x="{W-PAD_R-4}" y="{init_y-4:.1f}" text-anchor="end" font-size="9" fill="#94a3b8">初始资金</text>'

    # NAV line
    path_d = " ".join(f"{x(i):.1f},{y(p['total_assets']):.1f}" for i, p in enumerate(nav_points))
    area_d = f"M {x(0):.1f},{H-PAD_B} L {path_d.replace(' ', ' L ')} L {x(n-1):.1f},{H-PAD_B} Z"

    # Data points
    dots = ""
    for i, p in enumerate(nav_points):
        dx, dy = x(i), y(p['total_assets'])
        color = '#10b981' if p['total_assets'] >= portfolio['initial_capital'] else '#ef4444'
        dots += f'<circle cx="{dx:.1f}" cy="{dy:.1f}" r="4" fill="{color}" stroke="#fff" stroke-width="2"/>'

    # X-axis labels
    x_labels = ""
    for i, p in enumerate(nav_points):
        lx = x(i)
        x_labels += f'<text x="{lx:.1f}" y="{H-PAD_B+16}" text-anchor="middle" font-size="10" fill="#94a3b8">{p["date"][5:]}</text>'

    latest = nav_points[-1]
    latest_color = '#10b981' if latest['total_assets'] >= portfolio['initial_capital'] else '#ef4444'

    svg = f"""
    <svg class="chart-svg" viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg">
      <defs><linearGradient id="navGrad" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#6366f1" stop-opacity="0.2"/>
        <stop offset="100%" stop-color="#6366f1" stop-opacity="0"/>
      </linearGradient></defs>
      {grid_lines}
      {ref_line}
      <path d="{area_d}" fill="url(#navGrad)"/>
      <polyline points="{path_d}" fill="none" stroke="#6366f1" stroke-width="2.5" stroke-linejoin="round"/>
      {dots}
      {x_labels}
      <text x="{W-PAD_R}" y="{y(latest['total_assets'])-12:.1f}" text-anchor="end" font-size="12" font-weight="700" fill="{latest_color}">{fmt_money(latest['total_assets'])}</text>
    </svg>"""

    return f"""
    <div class="section">
      <h2>资产走势 <span class="badge">{len(nav_points)} 个数据点</span></h2>
      <div class="chart-container">{svg}</div>
      <div class="chart-legend">
        <span><span class="legend-dot" style="background:#6366f1"></span>总资产</span>
        <span><span class="legend-dot" style="background:#cbd5e1;border:1px dashed #94a3b8"></span>初始资金 ¥100,000</span>
        <span><span class="legend-dot" style="background:#10b981"></span>盈利</span>
        <span><span class="legend-dot" style="background:#ef4444"></span>亏损</span>
      </div>
    </div>"""


def generate_watchlist(portfolio):
    held_codes = {normalize_code(c) for c in portfolio['holdings']}
    rows = []
    for s in portfolio.get('watchlist', []):
        mkt = lookup_market(market_data_global, s['code'])
        if not mkt:
            continue
        price = mkt['price']
        chg = mkt.get('change_pct', 0)
        pe = mkt.get('pe_ratio', 0) or 0
        pb = mkt.get('pb_ratio', 0) or 0
        chg_color = 'wl-change-positive' if chg >= 0 else 'wl-change-negative'
        chg_sign = '+' if chg >= 0 else ''
        held_class = 'wl-held' if normalize_code(s['code']) in held_codes else ''
        rows.append(f"""
        <tr class="{held_class}">
          <td>{s['name']}<span style="color:#94a3b8;font-size:11px;margin-left:4px">{s['code']}</span></td>
          <td>¥{price:.2f}</td>
          <td class="{chg_color}">{chg_sign}{chg:.2f}%</td>
          <td>{pe:.1f}</td>
          <td>{pb:.2f}</td>
        </tr>""")

    return f"""
    <div class="section">
      <h2>观察列表 <span class="badge">{len(portfolio.get('watchlist', []))} 只</span></h2>
      <div style="overflow-x:auto">
        <table class="watchlist-table">
          <thead><tr><th>股票</th><th>现价</th><th>涨跌</th><th>PE</th><th>PB</th></tr></thead>
          <tbody>{"".join(rows)}</tbody>
        </table>
      </div>
    </div>"""


def generate_strategy():
    return """
    <div class="section">
      <h2>策略规则 · 分析驱动 v2.1</h2>
      <div class="strategy-grid">
        <div class="strategy-item"><div class="strat-label">🟢 主池买入</div><div class="strat-value">5维度评分 ≥ 65/100<br>持仓 &lt; 5只<br>现金 &gt; ¥2万</div></div>
        <div class="strategy-item" style="border-left-color:#f59e0b;background:linear-gradient(135deg,#fffbeb,#fef3c7)"><div class="strat-label">🔋 科技股买入</div><div class="strat-value">综合评分 ≥ 55/100<br>专属预算 10% 总资产<br>最多 3 只</div></div>
        <div class="strategy-item"><div class="strat-label">📊 分析卖出</div><div class="strat-value">主池 &lt; 40<br>科技股 &lt; 35</div></div>
        <div class="strategy-item"><div class="strat-label">🔴 止损线</div><div class="strat-value">亏损 &gt; 7%</div></div>
        <div class="strategy-item"><div class="strat-label">💰 止盈线</div><div class="strat-value">盈利 &gt; 15%</div></div>
        <div class="strategy-item"><div class="strat-label">⏰ 超时清仓</div><div class="strat-value">持有 &gt; 20天<br>且评分 &lt; 50</div></div>
        <div class="strategy-item"><div class="strat-label">📦 单笔仓位</div><div class="strat-value">主池 20% / 笔<br>科技池 10% 总额度</div></div>
        <div class="strategy-item"><div class="strat-label">📰 时政加权</div><div class="strat-value">仅科技股<br>±0~20 分加成</div></div>
      </div>
      <div style="margin-top:16px;padding:12px;background:#f8fafc;border-radius:8px">
        <div style="font-size:13px;font-weight:600;color:#475569;margin-bottom:8px">📋 5维度评分体系（满分100）</div>
        <div style="display:grid;grid-template-columns:repeat(5,1fr);gap:8px;font-size:12px">
          <div style="text-align:center"><div style="font-weight:700;color:#6366f1">估值水位</div><div style="color:#64748b">25分</div><div style="color:#94a3b8;font-size:11px;margin-top:2px">PE/PB<br>历史水位</div></div>
          <div style="text-align:center"><div style="font-weight:700;color:#6366f1">产业趋势</div><div style="color:#64748b">20分</div><div style="color:#94a3b8;font-size:11px;margin-top:2px">行业景气度<br>政策催化</div></div>
          <div style="text-align:center"><div style="font-weight:700;color:#6366f1">资金面</div><div style="color:#64748b">20分</div><div style="color:#94a3b8;font-size:11px;margin-top:2px">涨跌幅<br>量能/追高</div></div>
          <div style="text-align:center"><div style="font-weight:700;color:#6366f1">基本面</div><div style="color:#64748b">20分</div><div style="color:#94a3b8;font-size:11px;margin-top:2px">净利率<br>增速/护城河</div></div>
          <div style="text-align:center"><div style="font-weight:700;color:#6366f1">技术面</div><div style="color:#64748b">15分</div><div style="color:#94a3b8;font-size:11px;margin-top:2px">K线形态<br>收盘强度</div></div>
        </div>
      </div>
    </div>"""


def generate_expert_analysis(expert_reports):
    """生成专家分析区域"""
    if not expert_reports:
        return ""

    avatars = {
        '产业策略师': ('🌊', '#e0f2fe', '#0369a1'),
        '信号派首席': ('📡', '#ede9fe', '#6d28d9'),
        '估值分析师': ('🧮', '#fef3c7', '#b45309'),
        '逆向投资人': ('🏔️', '#fce7f3', '#be185d'),
        '财报研究员': ('🔬', '#d1fae5', '#047857'),
        '短线冲浪手': ('⚡', '#fef9c3', '#a16207'),
    }

    cards = []
    for report in expert_reports:
        title = report.get('title', '')
        avatar, bg, color = avatars.get(title, ('👤', '#f1f5f9', '#475569'))
        content = report.get('content', '')[:500] + '...' if len(report.get('content', '')) > 500 else report.get('content', '')
        cards.append(f"""
        <div class="expert-card">
          <div class="expert-card-header">
            <div class="expert-avatar" style="background:{bg};color:{color}">{avatar}</div>
            <div><div class="expert-name">{report.get('name','')}</div><div class="expert-title">{title}</div></div>
          </div>
          <div class="expert-content">{content}</div>
        </div>""")

    return f'<div class="section"><h2>🎯 多维度深度分析 <span class="badge">{len(expert_reports)} 位专家</span></h2><div class="expert-grid">{"".join(cards)}</div></div>'


def generate_deep_analysis(analysis_data, portfolio):
    """为每只持仓生成多维度深度分析卡"""
    if not analysis_data or 'stocks' not in analysis_data:
        return ""

    cards = []
    for code, stock_data in analysis_data['stocks'].items():
        # 检查这只股票是否在当前持仓中
        bare_code = normalize_code(code)
        in_holdings = any(normalize_code(c) == bare_code for c in portfolio['holdings'])
        if not in_holdings:
            continue

        ind = stock_data.get('industry', {})
        val = stock_data.get('valuation', {})
        metrics = stock_data.get('metrics', [])
        catalysts = stock_data.get('policy_catalysts', [])
        risks = stock_data.get('risks', [])
        tracking = stock_data.get('tracking', [])

        # 产业分析 + 估值分析 双栏
        ind_verdict = ind.get('verdict', '')
        ind_level = ind.get('verdict_level', 'neutral')
        val_verdict = val.get('verdict', '')
        val_level = val.get('verdict_level', 'neutral')

        # 关键指标 chips
        metrics_html = ""
        for m in metrics:
            ml = m.get('level', 'neutral')
            metrics_html += f'<div class="da-metric-chip da-metric-{ml}"><span class="mc-label">{m["label"]}</span><span class="mc-value">{m["value"]}</span></div>'

        # 催化剂
        catalysts_html = ""
        for c in catalysts:
            ctype = c.get('type', 'positive')
            icon = "✅" if ctype == 'positive' else "⛔"
            catalysts_html += f'<li class="da-catalyst-{ctype}"><span class="da-catalyst-icon">{icon}</span><span>{c["text"]}</span></li>'

        # 风险
        risks_html = ""
        for r in risks:
            risks_html += f'<li class="da-risk-item"><span>{r}</span></li>'

        # 跟踪点
        track_html = ""
        for t in tracking:
            track_html += f'<span class="da-track-item">📌 {t}</span>'

        # 估值数据行
        pe_str = f"PE(TTM) {val.get('pe_ttm', 0):.1f}" if val.get('pe_ttm') else ""
        pb_str = f"PB {val.get('pb', 0):.2f}" if val.get('pb') else ""
        peg_str = f"PEG {val.get('peg', 0):.2f}" if val.get('peg') else "PEG N/A"
        pct_str = f"历史{val.get('pe_percentile', 0)}%分位"
        target_str = f"目标价 ¥{val.get('target_price', 0):.0f}（+{val.get('upside', 0):.1f}%）"

        cards.append(f"""
        <div class="da-card">
          <div class="da-card-header">
            <div>
              <span class="da-stock-name">{stock_data['name']}</span>
              <span class="da-stock-code">{code}</span>
            </div>
            <div style="display:flex;gap:8px">
              <span class="da-verdict-badge da-verdict-{ind_level}">🌊 产业：{ind_verdict}</span>
              <span class="da-verdict-badge da-verdict-{val_level}">🧮 估值：{val_verdict}</span>
            </div>
          </div>
          <div class="da-body">
            <!-- 关键指标 -->
            <div class="da-metrics-row">{metrics_html}</div>

            <!-- 产业 + 估值 双栏 -->
            <div class="da-grid">
              <div class="da-panel">
                <div class="da-section-title">🌊 产业分析</div>
                <div class="da-panel-title">产业链位置</div>
                <div class="da-panel-text">{ind.get('position', '')}</div>
                <div class="da-panel-title" style="margin-top:8px">产业趋势</div>
                <div class="da-panel-text">{ind.get('trend', '')}</div>
                <div class="da-panel-title" style="margin-top:8px">近期催化剂</div>
                <div class="da-panel-text">{ind.get('catalyst', '')}</div>
                <div class="da-panel-title" style="margin-top:8px">景气度排序</div>
                <div class="da-panel-text">{ind.get('chain_rank', '')}</div>
                <div class="da-panel-text" style="margin-top:8px;font-size:12px;color:#64748b">{ind.get('detail', '')}</div>
              </div>
              <div class="da-panel">
                <div class="da-section-title">🧮 估值定价</div>
                <div class="da-panel-text" style="font-size:16px;font-weight:700;margin-bottom:8px">
                  {pe_str} · {pb_str} · {peg_str}
                </div>
                <div class="da-panel-text" style="color:#6366f1;font-weight:600;margin-bottom:8px">{pct_str}</div>
                <div class="da-panel-text" style="color:#059669;font-weight:600;margin-bottom:8px">{target_str}</div>
                <div class="da-panel-title">EPS 斜率</div>
                <div class="da-panel-text">TTM ¥{val.get('eps_ttm', 0):.2f} → 2026E ¥{val.get('eps_2026e', 0):.2f} → 2027E ¥{val.get('eps_2027e', 0):.2f}</div>
                <div class="da-panel-text" style="margin-top:8px;font-size:12px;color:#64748b">{val.get('detail', '')}</div>
              </div>
            </div>

            <!-- 政策催化剂 -->
            <div class="da-section-title">📋 政策与时讯</div>
            <ul class="da-catalyst-list" style="margin-bottom:16px">{catalysts_html}</ul>

            <!-- 风险 -->
            <div class="da-risk-box">
              <div class="da-section-title">⚠️ 风险提示</div>
              <ul class="da-risk-list">{risks_html}</ul>
            </div>

            <!-- 跟踪点 -->
            <div class="da-track-box">
              <div class="da-section-title">🔍 持续跟踪</div>
              <div class="da-track-list">{track_html}</div>
            </div>
          </div>
        </div>""")

    # 组合诊断
    diag = analysis_data.get('portfolio_diagnosis', {})
    diag_html = ""
    if diag:
        diag_html = f"""
        <div class="diagnosis-card">
          <h2>🏥 组合诊断</h2>
          <div class="diagnosis-item">
            <div class="diagnosis-label">📊 综合判断</div>
            <div class="diagnosis-text">{diag.get('summary', '')}</div>
          </div>
          <div class="diagnosis-item">
            <div class="diagnosis-label">🧮 估值分析师视角</div>
            <div class="diagnosis-text">{diag.get('valuation_view', '')}</div>
          </div>
          <div class="diagnosis-item">
            <div class="diagnosis-label">🌊 产业策略师视角</div>
            <div class="diagnosis-text">{diag.get('industry_view', '')}</div>
          </div>
          <div class="diagnosis-item">
            <div class="diagnosis-label">⚠️ 核心风险</div>
            <div class="diagnosis-text"><em>{diag.get('key_risk', '')}</em></div>
          </div>
        </div>"""

    return f"""
    <div class="deep-analysis">
      {diag_html}
      {"".join(cards)}
    </div>"""


def generate_hot_tech_section(portfolio, date_str):
    """
    生成热门科技股专区 HTML
    读取 news_cache.json，展示科技股实时消息
    """
    # 从 watchlist 中找出 hot_tech 标的和已持仓科技股
    hot_codes = set()
    hot_info = {}
    for s in portfolio.get('watchlist', []):
        if s.get('hot_tech', False):
            bare = s['code'].lstrip('shz')
            hot_codes.add(bare)
            hot_info[bare] = {'code': s['code'], 'name': s['name'], 'in_watch': True}

    # 也检查持仓中的科技股
    for code in portfolio.get('holdings', {}):
        bare = code.lstrip('shz')
        if bare in ae.HOT_TECH_CODES:
            hot_codes.add(bare)
            if bare not in hot_info:
                h = portfolio['holdings'][code]
                hot_info[bare] = {'code': code, 'name': h['name'], 'in_watch': False}

    if not hot_info:
        return ""

    # 读取行情
    mkt = {}
    try:
        with open(os.path.join(os.path.dirname(__file__), 'market_data.json'), 'r', encoding='utf-8') as f:
            mkt = json.load(f)
    except:
        pass

    # 读取新闻缓存
    news_cache = {}
    cache_path = os.path.join(os.path.dirname(__file__), 'news_cache.json')
    try:
        with open(cache_path, 'r', encoding='utf-8') as f:
            news_cache = json.load(f)
    except:
        pass;

    cards = []
    for bare, info in hot_info.items():
        code = info['code']
        name = info['name']
        # 找行情
        m = None
        for k in [code, f"sh{bare}", f"sz{bare}"]:
            if k in mkt:
                m = mkt[k]
                break;
        if not m:
            continue;

        price = m.get('price', 0)
        chg = m.get('change_pct', 0)
        chg_color = '#059669' if chg >= 0 else '#dc2626'
        chg_sign = '+' if chg >= 0 else ''

        # 分析评分
        try:
            ae_result = ae.analyze_stock(code, m)
            total_score = ae_result['total_score']
            policy_score = ae_result.get('policy_score', 0)
            news_list = ae_result.get('news_list', [])
        except:
            total_score = 0
            policy_score = 0
            news_list = [];

        # 如果没有实时新闻，用缓存
        if not news_list:
            cached = news_cache.get(code, news_cache.get(f"sh{bare}", news_cache.get(f"sz{bare}", [])))
            for item in cached[:5]:
                title = item.get('title', '')
                pol = 'neu'
                for kw in ae.POLICY_POSITIVE:
                    if kw in title:
                        pol = 'pos'
                        break;
                if pol == 'neu':
                    for kw in ae.POLICY_NEGATIVE:
                        if kw in title:
                            pol = 'neg'
                            break;
                news_list.append({
                    'title': title,
                    'time': item.get('time', item.get('pub_time', '')),
                    'polarity': pol,
                });

        # 新闻 HTML
        news_html = ""
        for n in news_list[:5]:
            dot_color = '#10b981' if n['polarity'] == 'pos' else ('#ef4444' if n['polarity'] == 'neg' else '#9ca3af')
            news_html += f'<div class="news-item"><span class="news-dot" style="background:{dot_color}"></span><div><div class="news-title">{n["title"]}</div><div class="news-time">{n["time"]}</div></div></div>';

        pol_badge = ""
        if policy_score >= 15:
            pol_badge = f'<span class="policy-badge badg-pos">时政加分 {policy_score}/20</span>'
        elif policy_score <= 5:
            pol_badge = f'<span class="policy-badge badg-neg">时政风险 {policy_score}/20</span>'
        elif policy_score > 0:
            pol_badge = f'<span class="policy-badge badg-neu">时政中性 {policy_score}/20</span>'

        cards.append(f"""
        <div class="hot-tech-card">
          <div class="hot-tech-header">
            <div style="display:flex;align-items:center;gap:8px">
              <span class="hot-tech-name">{name}</span>
              <span class="hot-tech-code">{code}</span>
              {pol_badge}
            </div>
            <div style="display:flex;align-items:center;gap:12px">
              <span style="font-size:18px;font-weight:700;color:#1e293b">¥{price:.2f}</span>
              <span style="font-size:13px;font-weight:600;color:{chg_color}">{chg_sign}{chg:.1f}%</span>
            </div>
          </div>
          <div class="hot-tech-body">
            <div class="hot-tech-stats">
              <div class="stat-item"><div class="stat-label">综合评分</div><div class="stat-value">{total_score}/100</div></div>
              <div class="stat-item"><div class="stat-label">时政评分</div><div class="stat-value">{policy_score}/20</div></div>
            </div>
            <div class="hot-tech-news-label">📰 实时消息</div>
            <div class="hot-tech-news">{news_html if news_html else '<div style="font-size:12px;color:#94a3b8;padding:8px 0">暂无最新消息</div>'}</div>
          </div>
        </div>""");

    return f'''
    <div class="hot-tech-section">
      <h2>🔋 热门科技股 · 专属10%仓位池 <span class="badge">{len(cards)} 只</span></h2>
      <div class="hot-tech-grid">{"".join(cards)}</div>
    </div>'''


def generate_html(portfolio, market_data, date_str, expert_reports=None, analysis_data=None):
    global market_data_global
    market_data_global = market_data

    # 计算指标
    holdings_value = sum_holding_value(portfolio)
    total_assets = portfolio['cash'] + holdings_value
    cum_return = (total_assets - portfolio['initial_capital']) / portfolio['initial_capital'] * 100

    metrics = {
        'total_assets': total_assets,
        'holdings_value': holdings_value,
        'cum_return': cum_return,
    }

    # 计算交易日数
    try:
        start = datetime.strptime(portfolio['start_date'], '%Y-%m-%d').date()
        today = datetime.strptime(date_str, '%Y-%m-%d').date()
        day_count = (today - start).days + 1
    except:
        day_count = 1

    hero = generate_hero(date_str, day_count, portfolio)
    summary = generate_summary_cards(portfolio, metrics)
    holdings = generate_holdings(portfolio, date_str)
    hot_tech = generate_hot_tech_section(portfolio, date_str)
    score_ranking = generate_score_ranking(portfolio)
    deep_analysis = generate_deep_analysis(analysis_data, portfolio) if analysis_data else ""
    transactions = generate_transactions(portfolio)
    chart = generate_nav_chart(portfolio)
    watchlist = generate_watchlist(portfolio)
    strategy = generate_strategy()

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>A股模拟炒股日报 - {date_str}</title>
  <style>{CSS}</style>
</head>
<body>
<div class="container">
  {hero}
  {summary}
  {deep_analysis}
  {holdings}
  {hot_tech}
  {score_ranking}
  {transactions}
  {chart}
  {watchlist}
  {strategy}
  <div class="section" style="text-align:center">
    <h2>📚 分析指南</h2>
    <p style="font-size:13px;color:#64748b;margin-bottom:16px">想了解 6 维度评分标准（估值/产业/资金/基本面/技术/时政）如何计算？查看完整买入/卖出分析指南。</p>
    <a href="../docs/stock-analysis-guide.html" style="display:inline-block;padding:12px 24px;background:#6366f1;color:#fff;border-radius:8px;text-decoration:none;font-weight:600">查看 6 维度分析指南 →</a>
  </div>
  <div class="footer">
    <p>⚠️ 以上内容为模拟炒股，行情数据来自真实A股市场，不构成任何投资建议。投资有风险，决策需谨慎。</p>
    <p>生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} · 自动化交易系统 v2.3 · 分析驱动+科技股专区 · 数据来源：westock-data</p>
  </div>
</div>
</body>
</html>"""


# ═══════════════════════════════════════════════════
#  Main
# ═══════════════════════════════════════════════════

if __name__ == '__main__':
    base = os.path.dirname(os.path.abspath(__file__))
    portfolio = load_json(os.path.join(base, 'portfolio.json'))
    market_data = load_json(os.path.join(base, 'market_data.json'))
    date_str = datetime.now().strftime('%Y-%m-%d')

    # 加载深度分析数据（如果存在）
    analysis_path = os.path.join(base, 'analysis_data.json')
    analysis_data = None
    if os.path.exists(analysis_path):
        try:
            analysis_data = load_json(analysis_path)
        except:
            pass

    html = generate_html(portfolio, market_data, date_str, analysis_data=analysis_data)

    reports_dir = os.path.join(base, 'reports')
    os.makedirs(reports_dir, exist_ok=True)
    output_path = os.path.join(reports_dir, f'{date_str}.html')
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(html)

    print(f"✅ 仪表盘已生成：{output_path}")
    print(f"   总资产：¥{portfolio['cash'] + sum_holding_value(portfolio):,.2f}")
    print(f"   持仓：{len(portfolio['holdings'])} 只")
    print(f"   交易：{len(portfolio['transactions'])} 笔")
    if analysis_data:
        print(f"   深度分析：{len(analysis_data.get('stocks', {}))} 只股票 · 含组合诊断")
