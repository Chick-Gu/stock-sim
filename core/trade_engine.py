#!/usr/bin/env python3
"""
A股模拟炒股引擎 v2.1 — 分析驱动版 + 科技股10%独立仓位池
=====================================
策略：多维度分析评分驱动买卖（替代旧版"涨幅>2%就买"）

买入流程：
  1. 对观察列表全量5维度评分（估值/产业/资金/基本面/技术）
  2. 筛选评分 >= 动态买入线 的候选
  3. 按评分排序，从高到低买入
  4. 每笔买入附带完整分析报告
  5. 科技股（hot_tech:true）独立10%仓位池，阈值45分（政策利好40分）

卖出流程：
  1. 对持仓全量评分
  2. 触发条件（任一）：
     - 分析驱动: 评分 < 动态卖出线
     - 止损: 亏损 > 7%
     - 止盈: 盈利 > 15%
     - 超时: 持有 > 20天 且评分 < 50
  3. 每笔卖出附带分析报告 + 触发原因
"""
import json
import sys
import os
from datetime import datetime, date, timedelta
from pathlib import Path

# 添加项目根目录到 sys.path
_project_root = Path(__file__).parent.parent.resolve()
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

import core.analysis_engine as ae
from config.settings import (
    HOT_TECH_BUY_THRESHOLD, HOT_TECH_BUY_THRESHOLD_LOOSE,
    HOT_TECH_MAX_HOLDINGS, HOT_TECH_BUDGET_RATIO,
    MAX_HOLDINGS, POSITION_RATIO, MIN_CASH_RESERVE, MIN_CASH_RESERVE_TECH,
)


def load_json(path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_json(data, path):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def normalize_code(code):
    """统一 code 格式：优先保留带前缀版本，如无前缀则加前缀"""
    if code.startswith(('sh', 'sz', 'bj', 'hk', 'us')):
        return code
    if code.startswith('6'):
        return f'sh{code}'
    if code.startswith(('0', '3')):
        return f'sz{code}'
    if code.startswith(('4', '8')):
        return f'bj{code}'
    return f'sh{code}'


def build_lookup(market_data):
    """构建支持带前缀和裸码双向查找的 lookup 表"""
    lookup = {}
    for k, v in market_data.items():
        lookup[k] = v
        for pfx in ('sh', 'sz', 'bj'):
            if k.startswith(pfx):
                bare = k[2:]
                if bare not in lookup:
                    lookup[bare] = v
    return lookup


def apply_trading(portfolio, market_data, today_str):
    """
    分析驱动的交易引擎
    返回: (txns, total_new, hv_new, cum_ret, all_analyses)
    """
    today = datetime.strptime(today_str, '%Y-%m-%d').date()
    txns = []
    mkt = build_lookup(market_data)
    all_analyses = {}  # code -> analysis result，用于报告和仪表盘

    # ═══════════════════════════════════════════
    #  STEP 1: 对持仓评分 → 决定卖出
    # ═══════════════════════════════════════════
    print("\n📊 [分析] 持仓评分中...")

    # 计算大盘涨跌幅（用于动态阈值 B优化）
    market_change_pct = None
    idx_mkt = mkt.get('sh000001') or mkt.get('000001')
    if idx_mkt:
        market_change_pct = idx_mkt.get('change_pct', 0) / 100.0
    buy_threshold, sell_threshold, _, _ = ae.get_dynamic_thresholds(market_change_pct)
    mkt_note = f"大盘{market_change_pct*100:+.1f}%" if market_change_pct is not None else "大盘数据缺失"
    print(f"  [动态阈值] {mkt_note} → 买入线={buy_threshold} 卖出线={sell_threshold}")

    to_sell = []
    for code, h in list(portfolio['holdings'].items()):
        bare = ae.get_bare_code(code)
        mkt_item = mkt.get(code) or mkt.get(bare) or mkt.get(normalize_code(code))
        if not mkt_item:
            print(f"  [WARN] 持仓 {code}({h['name']}) 今日无行情，跳过评分")
            continue

        # 分析评分
        analysis = ae.analyze_stock(code, mkt_item)
        all_analyses[code] = analysis
        score = analysis['total_score']
        trend = analysis.get('trend', 'stable')

        cur = mkt_item['price']
        cost = h['avg_cost']
        ret = (cur - cost) / cost
        buy_d = datetime.strptime(h['buy_date'], '%Y-%m-%d').date()
        days = (today - buy_d).days

        print(f"  {h['name']}({code}) 评分 {score}/100 — {analysis['recommendation']} | 趋势:{trend}({analysis.get('trend_drop','0'):+}分) | 盈亏 {ret*100:+.1f}% | 持有{days}天")

        # T+1 规则（A 股硬性规定）：当天买入的股票，下一个交易日才能卖出
        if days < 1:
            print(f"  🔒 [T+1] {h['name']}({code}) 买入{days}天，T+1锁定期内不评估卖出")
            continue

        # 卖出判断（A优化：趋势走坏时提前预警）
        effective_sell_threshold = sell_threshold
        if trend in ('falling_fast', 'falling_2day'):
            effective_sell_threshold = min(sell_threshold, ae.TREND_SELL_THRESHOLD)
            print(f"  ⚠️ 趋势预警: {trend}，卖出线从{sell_threshold}收紧至{effective_sell_threshold}")

        trigger = None
        if score < effective_sell_threshold:
            trigger = 'analysis'
        elif ret <= ae.STOP_LOSS_PCT:
            trigger = 'stop_loss'
        elif ret >= ae.TAKE_PROFIT_PCT:
            trigger = 'take_profit'
        elif days >= ae.MAX_HOLD_DAYS and score < 50:
            trigger = 'timeout'

        if trigger:
            reason = ae.generate_sell_reason(analysis, ret, days, trigger)
            to_sell.append((code, reason, cur, h, trigger))

    # 执行卖出
    today_sold_bare = set()  # T+0 防护：记录今日已卖出的股票，STEP2 不得立即买回
    for code, reason, price, h, trigger in to_sell:
        shares = h['shares']
        proceeds_gross = round(shares * price, 2)
        pnl_gross = round(proceeds_gross - shares * h['avg_cost'], 2)
        # A股卖出费用：佣金 + 印花税 + 过户费（单边）
        sell_fee = ae.calc_total_fee(proceeds_gross, side='sell')
        net_proceeds = round(proceeds_gross - sell_fee['total'], 2)
        net_pnl = round(net_proceeds - shares * h['avg_cost'], 2)
        portfolio['cash'] = round(portfolio['cash'] + net_proceeds, 2)
        t = {
            'date': today_str, 'type': '卖出', 'code': code,
            'name': h['name'], 'shares': shares,
            'price': round(price, 2),
            'amount': proceeds_gross,         # 毛成交额
            'net_amount': net_proceeds,        # 扣费后到账
            'fee': sell_fee,                   # 费用明细
            'pnl': pnl_gross,                  # 毛盈亏
            'net_pnl': net_pnl,                # 净盈亏
            'reason': reason,
            'trigger': trigger,
            'analysis': all_analyses.get(code, {}).get('dimensions', {}),
            'score': all_analyses.get(code, {}).get('total_score', 0),
        }
        txns.append(t)
        portfolio['transactions'].append(t)
        # trade_history 幂等：同日同 code 同 type 只保留一笔（替换原 trigger='init' 占位记录）
        hist = portfolio.setdefault('trade_history', [])
        dup_idx = next(
            (i for i, h in enumerate(hist)
             if h.get('date') == t['date'] and h.get('code') == t['code'] and h.get('type') == t['type']),
            None
        )
        if dup_idx is not None:
            hist[dup_idx] = t
        else:
            hist.append(t)
        del portfolio['holdings'][code]
        today_sold_bare.add(ae.get_bare_code(code))
        sign = '+' if net_pnl >= 0 else ''
        print(f"  🔴 [卖出] {h['name']}({code}) {shares}股 @ ¥{price:.2f} | 毛{('+¥' if pnl_gross>=0 else '-¥')}{abs(pnl_gross):.0f} 净{sign}¥{net_pnl:.0f} 费¥{sell_fee['total']} | 评分{t['score']} | 触发:{trigger}")

    # ═══════════════════════════════════════════
    #  STEP 2: 对观察列表评分 → 决定买入（普通股票）
    # ═══════════════════════════════════════════
    print("\n📊 [分析] 观察列表评分中...")
    holding_bare = {ae.get_bare_code(c) for c in portfolio['holdings']}

    # ═══════════════════════════════════════════
    #  自愈：检查 trade_history 是否有缺失的买入记录，如有则补回
    # ═══════════════════════════════════════════
    latest_buy_by_code = {}
    for t in portfolio.get('trade_history', []):
        if t.get('type') == '买入':
            code = t.get('code')
            if code not in latest_buy_by_code or t.get('date', '') > latest_buy_by_code[code].get('date', ''):
                latest_buy_by_code[code] = t
    orphan_holdings = holding_bare - {ae.get_bare_code(c) for c in latest_buy_by_code.keys()}
    if orphan_holdings:
        for code, h in list(portfolio['holdings'].items()):
            if ae.get_bare_code(code) not in orphan_holdings:
                continue
            # 重建买入记录
            cost_gross = round(h['shares'] * h['avg_cost'], 2)
            fee = ae.calc_total_fee(cost_gross, side='buy')
            t = {
                'date': h.get('buy_date', today_str),
                'type': '买入',
                'code': code,
                'name': h['name'],
                'shares': h['shares'],
                'price': round(h['avg_cost'], 2),
                'amount': cost_gross,
                'net_amount': round(cost_gross + fee['total'], 2),
                'fee': fee,
                'pnl': 0,
                'reason': '自愈：交易记录缺失，已根据 holdings 重建',
                'trigger': 'self_heal',
                'analysis': {},
                'score': 0,
                'is_hot_tech': h.get('is_hot_tech', False),
            }
            hist = portfolio.setdefault('trade_history', [])
            dup_idx = next(
                (i for i, x in enumerate(hist)
                 if x.get('date') == t['date'] and x.get('code') == t['code'] and x.get('type') == t['type']),
                None
            )
            if dup_idx is not None:
                hist[dup_idx] = t
            else:
                hist.append(t)
            # 同步更新 transactions 数组（保持两个数组一致）
            txns_list = portfolio.setdefault('transactions', [])
            tx_dup_idx = next(
                (i for i, x in enumerate(txns_list)
                 if x.get('date') == t['date'] and x.get('code') == t['code'] and x.get('type') == t['type']),
                None
            )
            if tx_dup_idx is not None:
                txns_list[tx_dup_idx] = t
            else:
                txns_list.append(t)
            print(f"  🩹 [自愈] {h['name']}({code}) {h['shares']}股 @ ¥{h['avg_cost']:.2f} 买入记录已重建")

    candidates = []
    hot_tech_candidates = []   # 科技股候选（独立通道）

    for s in portfolio.get('watchlist', []):
        code = s['code']
        bare = ae.get_bare_code(code)
        if bare in holding_bare:
            continue  # 已持仓跳过
        # T+0 防护：今天已卖出的股票不能立即买回（A 股 T+1 实质）
        if bare in today_sold_bare:
            print(f"  ⏸️ [T+0防护] {s.get('name','')}({code}) 今日已卖出，下一交易日才可买回")
            continue

        mkt_item = mkt.get(code) or mkt.get(bare) or mkt.get(normalize_code(code))
        if not mkt_item:
            continue

        analysis = ae.analyze_stock(code, mkt_item)
        all_analyses[code] = analysis
        is_hot = s.get('hot_tech', False) or analysis.get('is_hot_tech', False)

        if is_hot:
            # 科技股：独立通道，阈值 45（v2.3 降门槛）
            # 若时政政策利好(pol_s>=15)，再降 5 分
            ht_threshold = HOT_TECH_BUY_THRESHOLD
            if analysis.get('policy_score', 0) >= 15:
                ht_threshold = HOT_TECH_BUY_THRESHOLD_LOOSE
            if analysis['total_score'] >= ht_threshold:
                hot_tech_candidates.append(analysis)
                print(f"  🔋 {analysis['name']}({code}) [科技股] 评分 {analysis['total_score']}/100 — 达到科技股买入线{ht_threshold}")
            else:
                if analysis['total_score'] >= 38:
                    print(f"  ⏳ {analysis['name']}({code}) [科技股] 评分 {analysis['total_score']}/100 — 接近科技股买入线，观望")
        else:
            # 普通股票
            if analysis['total_score'] >= buy_threshold:
                candidates.append(analysis)
                print(f"  ✅ {analysis['name']}({code}) 评分 {analysis['total_score']}/100 — 达到买入线{buy_threshold}")
            else:
                # 只打印高分但未达线的
                if analysis['total_score'] >= 55:
                    print(f"  ⏳ {analysis['name']}({code}) 评分 {analysis['total_score']}/100 — 接近买入线，观望")

    # 按评分排序，从高到低买入（普通）
    candidates.sort(key=lambda x: x['total_score'], reverse=True)

    hv = sum(portfolio['holdings'][c]['shares'] * mkt.get(c, mkt.get(ae.get_bare_code(c), {'price': 0}))['price']
             for c in portfolio['holdings'] if c in mkt or ae.get_bare_code(c) in mkt)
    total = portfolio['cash'] + hv
    budget = total * POSITION_RATIO  # 每笔仓位 20% 总资产

    for analysis in candidates:
        if len(portfolio['holdings']) >= MAX_HOLDINGS:
            print(f"  ⛔ 持仓已达上限5只，停止普通买入")
            break
        if portfolio['cash'] < MIN_CASH_RESERVE:
            print(f"  ⛔ 现金不足¥20,000，停止普通买入")
            break

        code = analysis['code']
        price = analysis['price']
        # A股涨跌停价格检查：买入时遇到涨停封板无法成交，跌停价格挂单要排队
        limit_pct = ae.get_price_limit_pct(code, analysis.get('name', ''))
        prev_close = mkt.get(code, mkt.get(ae.get_bare_code(code), {})).get('prev_close') or mkt.get(code, mkt.get(ae.get_bare_code(code), {})).get('open') or price
        if prev_close:
            up_limit = round(prev_close * (1 + limit_pct), 2)
            down_limit = round(prev_close * (1 - limit_pct), 2)
            # 涨停：buy 不上（被封板）；跌停：buy 不到合理价（可能继续跌），但 A 股 T+1 下可以博反弹
            # 简化处理：涨停价 ≥ 现价 则不买（挂单也成交不了）
            if price >= up_limit:
                print(f"  ⏸️  [涨跌停] {analysis['name']}({code}) 当前价¥{price:.2f} >= 涨停价¥{up_limit:.2f}(+{limit_pct*100:.0f}%)，挂单无法成交，跳过")
                continue
        spend = min(budget, portfolio['cash'] * 0.95)
        shares = int(spend / price / 100) * 100
        if shares < 100:
            print(f"  ⏸️  [整手] {analysis['name']}({code}) ¥{price:.2f}×100股=¥{price*100:.0f} 超出预算 ¥{spend:.0f}，跳过")
            continue

        # A股买入费用：佣金 + 过户费（无印花税）
        buy_fee = ae.calc_total_fee(shares * price, side='buy')
        cost_gross = round(shares * price, 2)
        cost_total = round(cost_gross + buy_fee['total'], 2)
        # 现金必须覆盖 成交额+费用
        if portfolio['cash'] < cost_total:
            shares = max(100, int((portfolio['cash'] - 100) / (price * (1 + ae.COMMISSION_RATE)) / 100) * 100)
            if shares < 100:
                continue
            cost_gross = round(shares * price, 2)
            buy_fee = ae.calc_total_fee(cost_gross, side='buy')
            cost_total = round(cost_gross + buy_fee['total'], 2)
        portfolio['cash'] = round(portfolio['cash'] - cost_total, 2)
        portfolio['holdings'][code] = {
            'name': analysis['name'], 'shares': shares,
            'avg_cost': round(price, 2), 'buy_date': today_str,
            'is_hot_tech': False,
        }

        reason = ae.generate_buy_reason(analysis)
        t = {
            'date': today_str, 'type': '买入', 'code': code,
            'name': analysis['name'], 'shares': shares,
            'price': round(price, 2), 'amount': cost_gross,    # 毛成交额
            'net_amount': cost_total,                          # 含费用总成本
            'fee': buy_fee,                                    # 费用明细
            'pnl': 0, 'reason': reason,
            'trigger': 'analysis',
            'analysis': analysis['dimensions'],
            'score': analysis['total_score'],
        }
        txns.append(t)
        portfolio['transactions'].append(t)
        # trade_history 幂等：同日同 code 同 type 只保留一笔（替换原 trigger='init' 占位记录）
        hist = portfolio.setdefault('trade_history', [])
        dup_idx = next(
            (i for i, h in enumerate(hist)
             if h.get('date') == t['date'] and h.get('code') == t['code'] and h.get('type') == t['type']),
            None
        )
        if dup_idx is not None:
            hist[dup_idx] = t
        else:
            hist.append(t)
        print(f"  🟢 [买入] {analysis['name']}({code}) {shares}股 @ ¥{price:.2f} | 毛¥{cost_gross:.0f} 费¥{buy_fee['total']} 总¥{cost_total:.0f} | 评分{analysis['total_score']}/100")

    # ═══════════════════════════════════════════
    #  STEP 2B: 科技股独立10%仓位池买入（v2.3 阈值45）
    # ═══════════════════════════════════════════
    if hot_tech_candidates:
        print("\n📊 [分析] 科技股独立通道评分中...")
        # 排序：先按"价格可买性"（价低优先），再按评分
        # 因为科创板单股价格差异巨大（寒武纪 1453 vs 紫光国微 84），
        # 10万本金下高价股根本买不起100股，优先买得起的再买高分的
        hot_tech_candidates.sort(key=lambda a: (a['price'] * 100, -a['total_score']))

        # 科技股独立预算：总资产的20%（v2.3 提升至20%，原 10% 难以买入高价科创板）
        hot_tech_budget = round(total * HOT_TECH_BUDGET_RATIO, 2)
        # 已用于科技股的金额
        hot_tech_spent = 0
        # 当前已持有的科技股数量
        hot_tech_holding_count = sum(
            1 for c, h in portfolio['holdings'].items()
            if h.get('is_hot_tech', False) or ae.get_bare_code(c) in ae.HOT_TECH_CODES
        )
        HOT_TECH_MAX = HOT_TECH_MAX_HOLDINGS  # 最多持有3只科技股

        print(f"  [科技股池] 预算¥{hot_tech_budget:,.0f}（占总资产15%）| 已用¥{hot_tech_spent:,.0f} | 已持仓{hot_tech_holding_count}只")
        print(f"  [科技股池] 当前现金¥{portfolio['cash']:,.0f} | 候选{len(hot_tech_candidates)}只 | 上限{HOT_TECH_MAX}只")

        for analysis in hot_tech_candidates:
            if hot_tech_spent >= hot_tech_budget:
                print(f"  ⛔ 科技股预算¥{hot_tech_budget:,.0f}已用完，停止科技股买入")
                break
            if hot_tech_holding_count >= HOT_TECH_MAX:
                print(f"  ⛔ 科技股持仓已达上限{HOT_TECH_MAX}只，停止科技股买入")
                break
            if portfolio['cash'] < MIN_CASH_RESERVE_TECH:
                print(f"  ⛔ 现金不足¥5,000，停止科技股买入")
                break

            code = analysis['code']
            price = analysis['price']
            # A股涨跌停价格检查（科技股大多为 688xxx/300xxx，按 20% 计算）
            limit_pct = ae.get_price_limit_pct(code, analysis.get('name', ''))
            prev_close = mkt.get(code, mkt.get(ae.get_bare_code(code), {})).get('prev_close') or mkt.get(code, mkt.get(ae.get_bare_code(code), {})).get('open') or price
            if prev_close:
                up_limit = round(prev_close * (1 + limit_pct), 2)
                if price >= up_limit:
                    print(f"  ⏸️  [涨跌停] {analysis['name']}({code}) 当前价¥{price:.2f} >= 涨停价¥{up_limit:.2f}(+{limit_pct*100:.0f}%)，挂单无法成交，跳过")
                    continue
            # 科技股单只分配：剩余预算与现金的较小者，但保证 ≥100 股
            # 高价科创板（如寒武纪1453、海光337）单只就要吃大头
            remaining_budget = hot_tech_budget - hot_tech_spent
            # 至少要能买 100 股 = price * 100
            min_100_cost = price * 100
            # 候选中还能买几只
            remaining_slots = max(1, HOT_TECH_MAX - hot_tech_holding_count)
            # 单只可分配 = min(剩余预算/剩余名额, 现金 50%)
            max_per = min(remaining_budget / remaining_slots, portfolio['cash'] * 0.50)
            # 如果 min_100 > max_per 但剩余预算充足，则允许这只独占剩余
            if min_100_cost > max_per and min_100_cost <= remaining_budget and min_100_cost <= portfolio['cash'] * 0.95:
                max_per = min(remaining_budget, portfolio['cash'] * 0.95)
            spend = max_per
            shares = int(spend / price / 100) * 100
            if shares < 100:
                print(f"  ⚠️ {analysis['name']}({code}) 价¥{price:.0f}×100股=¥{min_100_cost:,.0f} > 单只预算¥{max_per:,.0f} 且 > 现金95%，跳过")
                continue

            cost_gross = round(shares * price, 2)
            # A股买入费用：佣金 + 过户费
            buy_fee = ae.calc_total_fee(cost_gross, side='buy')
            cost_total = round(cost_gross + buy_fee['total'], 2)
            if portfolio['cash'] < cost_total:
                print(f"  ⚠️ {analysis['name']}({code}) 现金不足覆盖含费总成本¥{cost_total:.0f}，跳过")
                continue
            portfolio['cash'] = round(portfolio['cash'] - cost_total, 2)
            hot_tech_spent += cost_gross
            hot_tech_holding_count += 1
            portfolio['holdings'][code] = {
                'name': analysis['name'], 'shares': shares,
                'avg_cost': round(price, 2), 'buy_date': today_str,
                'is_hot_tech': True,
            }

            reason = ae.generate_buy_reason(analysis)
            t = {
                'date': today_str, 'type': '买入', 'code': code,
                'name': analysis['name'], 'shares': shares,
                'price': round(price, 2), 'amount': cost_gross,
                'net_amount': cost_total,
                'fee': buy_fee,
                'pnl': 0, 'reason': reason,
                'trigger': 'analysis',
                'analysis': analysis['dimensions'],
                'score': analysis['total_score'],
                'is_hot_tech': True,
            }
            txns.append(t)
            portfolio['transactions'].append(t)
            # trade_history 幂等
            hist = portfolio.setdefault('trade_history', [])
            dup_idx = next(
                (i for i, h in enumerate(hist)
                 if h.get('date') == t['date'] and h.get('code') == t['code'] and h.get('type') == t['type']),
                None
            )
            if dup_idx is not None:
                hist[dup_idx] = t
            else:
                hist.append(t)
            print(f"  🔋 [科技股买入] {analysis['name']}({code}) {shares}股 @ ¥{price:.2f} | 毛¥{cost_gross:.0f} 费¥{buy_fee['total']} 总¥{cost_total:.0f} | 评分{analysis['total_score']}/100")

    # ═══════════════════════════════════════════
    #  STEP 3: 净值快照 + 保存评分历史
    # ═══════════════════════════════════════════
    hv_new = round(sum(
        portfolio['holdings'][c]['shares'] * mkt.get(c, mkt.get(ae.get_bare_code(c), {'price': 0}))['price']
        for c in portfolio['holdings']
    ), 2)
    total_new = round(portfolio['cash'] + hv_new, 2)
    init = portfolio['initial_capital']
    cum_ret = round((total_new - init) / init * 100, 2)

    # update-or-append：同日多次运行只保留最后一条，避免净值图出现重复日期
    nav_entry = {
        'date': today_str, 'total_assets': total_new,
        'cash': portfolio['cash'], 'holdings_value': hv_new,
        'cumulative_return': cum_ret
    }
    existing_idx = next(
        (i for i, n in enumerate(portfolio['daily_nav']) if n.get('date') == today_str),
        None
    )
    if existing_idx is not None:
        portfolio['daily_nav'][existing_idx] = nav_entry
        print(f"  [净值] {today_str} 已有净值记录，已覆盖为最新值 ¥{total_new:,.2f}")
    else:
        portfolio['daily_nav'].append(nav_entry)

    # 保存今日评分到历史（用于趋势检测）
    ae.save_daily_scores(list(all_analyses.values()), today_str)
    print(f"  [历史] 今日评分已保存到 score_history.json")

    return txns, total_new, hv_new, cum_ret, all_analyses


def make_report(portfolio, txns, market_data, today_str, total_new, hv_new, cum_ret, all_analyses):
    """生成 MD 日报"""
    mkt = build_lookup(market_data)
    d_obj = datetime.strptime(today_str, '%Y-%m-%d')
    date_cn = d_obj.strftime('%Y年%m月%d日')
    init = portfolio['initial_capital']
    total_pnl = round(total_new - init, 2)

    # 计算动态阈值（用于报告展示 B优化）
    market_change_pct = None
    for k in ('sh000001', '000001'):
        if k in market_data:
            market_change_pct = market_data[k].get('change_pct', 0) / 100.0
            break
    dyn_buy, dyn_sell, _, _ = ae.get_dynamic_thresholds(market_change_pct)
    mkt_label = f"大盘{market_change_pct*100:+.1f}%" if market_change_pct is not None else "大盘数据缺失"

    L = [
        f"# 📈 A股模拟炒股日报 · {date_cn}",
        "",
        f"> **起始资金** ¥{init:,.0f}　｜　**策略** 多维度分析评分驱动　｜　**日期** {today_str}",
        f"> **买入线** 评分≥{dyn_buy}（动态·{mkt_label}）　｜　**分析卖出** 评分<{dyn_sell}　｜　**止损** {ae.STOP_LOSS_PCT*100:.0f}%　**止盈** {ae.TAKE_PROFIT_PCT*100:.0f}%",
        "",
        "---", "",
        "## 📊 今日分析概览", "",
        f"> 对 **{len(all_analyses)}** 只股票进行了5维度分析评分（估值/产业/资金/基本面/技术）",
        "",
    ]

    # 评分排行
    if all_analyses:
        sorted_analyses = sorted(all_analyses.values(), key=lambda x: x['total_score'], reverse=True)
        L += ["| 排名 | 股票 | 评分 | 估值 | 产业 | 资金 | 基本面 | 技术 | 建议 |",
              "|------|------|------|------|------|------|--------|------|------|"]
        for i, a in enumerate(sorted_analyses, 1):
            d = a['dimensions']
            hot_tag = " 🔋" if a.get('is_hot_tech') else ""
            L.append(
                f"| {i} | {a['name']}{hot_tag}({a['code']}) | **{a['total_score']}** | "
                f"{d['valuation']['score']}/25 | {d['sector']['score']}/20 | "
                f"{d['capital']['score']}/20 | {d['fundamental']['score']}/20 | "
                f"{d['technical']['score']}/15 | {a['recommendation']} |"
            )
        L.append("")

    # 交易操作
    L += ["---", "", "## 🔄 今日交易操作", ""]
    if txns:
        for t in txns:
            icon = "🟢" if t['type'] == '买入' else "🔴"
            hot_tag = " [科技股]" if t.get('is_hot_tech') else ""
            pnl_extra = ""
            if t['type'] == '卖出' and t.get('pnl', 0) != 0:
                s = '+' if t['pnl'] >= 0 else ''
                pnl_extra = f"　｜　本次盈亏 **{s}¥{t['pnl']:,.0f}**"
            L += [
                f"### {icon} {t['type']}{hot_tag} · {t['name']} `{t['code']}` — 评分 **{t.get('score', 'N/A')}/100**",
                f"- 成交价 **¥{t['price']:.2f}**　｜　数量 **{t['shares']:,}股**　｜　金额 ¥{t['amount']:,.0f}{pnl_extra}",
                f"- **操作原因**：{t['reason']}",
                "",
            ]
    else:
        L += ["今日**无交易操作**（无股票达到买入/卖出阈值，持仓观望）", ""]

    # 持仓明细
    L += ["---", "", "## 📊 当前持仓明细", ""]
    if portfolio['holdings']:
        L += [
            "| 名称 | 代码 | 股数 | 成本价 | 现价 | 持仓盈亏 | 收益率 | 评分 | 买入日 |",
            "|------|------|------|-------|------|---------|--------|------|-------|",
        ]
        for code, h in portfolio['holdings'].items():
            cur = mkt.get(code, mkt.get(ae.get_bare_code(code), {'price': h['avg_cost']}))['price']
            pnl = (cur - h['avg_cost']) * h['shares']
            pct = (cur - h['avg_cost']) / h['avg_cost'] * 100
            ps = f"{'+' if pnl>=0 else ''}¥{pnl:,.0f}"
            pp = f"{'+' if pct>=0 else ''}{pct:.1f}%"
            score = all_analyses.get(code, {}).get('total_score', '—')
            hot_tag = " 🔋" if h.get('is_hot_tech') else ""
            L.append(
                f"| {h['name']}{hot_tag} | {code} | {h['shares']:,} "
                f"| ¥{h['avg_cost']:.2f} | ¥{cur:.2f} | {ps} | {pp} | {score} | {h['buy_date']} |"
            )
    else:
        L += ["当前**空仓**，持有全部现金观望。"]

    # 账户总览
    s_pnl = '+' if total_pnl >= 0 else ''
    s_ret = '+' if cum_ret >= 0 else ''
    L += [
        "", "---", "", "## 💰 账户总览", "",
        "| 指标 | 数值 |", "|------|------|",
        f"| 📦 现金余额 | ¥{portfolio['cash']:,.2f} |",
        f"| 📈 持仓市值 | ¥{hv_new:,.2f} |",
        f"| 💎 总资产 | **¥{total_new:,.2f}** |",
        f"| 💹 累计盈亏 | **{s_pnl}¥{total_pnl:,.2f}** |",
        f"| 📊 累计收益率 | **{s_ret}{cum_ret:.2f}%** |",
        "",
    ]

    # 净值走势
    nav = portfolio.get('daily_nav', [])
    if len(nav) >= 2:
        recent = nav[-min(10, len(nav)):]
        L += ["---", "", "## 📉 净值走势（最近10天）", "",
              "| 日期 | 总资产 | 累计收益率 |", "|------|--------|-----------|"]
        for n in recent:
            rs = f"{'+' if n['cumulative_return']>=0 else ''}{n['cumulative_return']:+.2f}%"
            L.append(f"| {n['date']} | ¥{n['total_assets']:,.2f} | {rs} |")
        L.append("")

    L += [
        "", "---", "", "## 📋 策略规则", "",
        f"- **买入条件**：5维度综合评分 ≥ {dyn_buy}/100（动态·{mkt_label}）",
        f"- **分析卖出**：持仓评分 < {dyn_sell}/100",
        f"- **趋势预警卖出**：评分趋势走坏（单日跌≥10分或连续2日跌≥15分）时，卖出线收紧至{ae.TREND_SELL_THRESHOLD}",
        f"- **止损**：亏损 > {ae.STOP_LOSS_PCT*100:.0f}%",
        f"- **止盈**：盈利 > {ae.TAKE_PROFIT_PCT*100:.0f}%",
        f"- **超时清仓**：持有 > {ae.MAX_HOLD_DAYS}天 且评分 < 50",
        "- **普通仓位控制**：每笔 ≤ 总资产20%，最多5只",
        "- **科技股仓位**：独立10%总仓位池，v2.3 阈值45分（政策利好40分），最多3只 [🔋标注]",
        "",
        "### 5维度评分体系（满分100）",
        "| 维度 | 满分 | 评分依据 |",
        "|------|------|---------|",
        "| 估值水位 | 25 | PE/PB历史水位（科技股改用成长性：营收增速） |",
        "| 产业趋势 | 20 | 行业景气度+政策催化（预设表） |",
        "| 资金面 | 20 | 涨跌幅+量能，追高扣分 |",
        "| 基本面 | 20 | 净利率+营收增速+护城河（预设表） |",
        "| 技术面 | 15 | K线形态+收盘强度 |",
        "| 时政分析 | 20 | 仅科技股，新闻关键词匹配 |",
        "",
        "---", "",
        "> ⚠️ 以上为**模拟炒股**记录，行情数据来自真实A股市场，不构成任何投资建议。投资有风险，决策需谨慎。",
    ]
    return "\n".join(L)


def main():
    if len(sys.argv) < 3:
        print("用法: python trade_engine.py <portfolio.json> <market_data.json> [report_dir]")
        sys.exit(1)

    portfolio_path = sys.argv[1]
    market_path = sys.argv[2]
    report_dir = sys.argv[3] if len(sys.argv) > 3 else str(Path(portfolio_path).parent / 'reports')

    today_str = date.today().strftime('%Y-%m-%d')
    # 智能日期：凌晨 0-9 点运行的应视为"昨日"（前一交易日）的收盘数据
    # 因为自动化是 15:35 跑（收盘后），凌晨跑属于"次日凌晨回填"
    if datetime.now().hour < 9:
        yesterday = date.today() - timedelta(days=1)
        # 简化判断：昨天是工作日（不区分节假日，子进程由 daily_runner 调度）
        if yesterday.weekday() < 5:
            today_str = yesterday.strftime('%Y-%m-%d')
            print(f"[日期智能] 凌晨运行，自动使用前一交易日 {today_str}")
    print(f"[引擎 v2.1 启动] {today_str} — 分析驱动模式 + 科技股10%池")
    print(f"[策略] 买入线{ae.BUY_THRESHOLD}分 | 分析卖出<{ae.SELL_THRESHOLD}分 | 止损{ae.STOP_LOSS_PCT*100:.0f}% | 止盈{ae.TAKE_PROFIT_PCT*100:.0f}%")
    print(f"[策略] 科技股专属线≤{ae.HOT_TECH_BUY_THRESHOLD if hasattr(ae,'HOT_TECH_BUY_THRESHOLD') else 55}分 | 总额度10% | 上限3只")
    # 注意：buy/sell_threshold 在函数内部动态计算，这里仅打印默认值

    portfolio = load_json(portfolio_path)
    market_data = load_json(market_path)
    print(f"[引擎] 当前持仓 {len(portfolio['holdings'])} 只，行情 {len(market_data)} 只")

    # ═══════════════════════════════════════════
    #  启动一致性检查：trade_history vs holdings 是否对齐
    # ═══════════════════════════════════════════
    holding_codes = set(portfolio['holdings'].keys())
    # 只看当前 still-holding 的股票 buy_date：持仓中每只应有最新一笔买入记录
    latest_buy_by_code = {}
    for t in portfolio.get('trade_history', []):
        if t.get('type') == '买入':
            code = t.get('code')
            # 保留最新的一笔（按 date 排序）
            if code not in latest_buy_by_code or t.get('date', '') > latest_buy_by_code[code].get('date', ''):
                latest_buy_by_code[code] = t
    orphan_holdings = holding_codes - set(latest_buy_by_code.keys())
    if orphan_holdings:
        print(f"⚠️ [一致性] {len(orphan_holdings)} 只持仓缺少 trade_history 买入记录: {orphan_holdings}")
        print(f"    建议先执行数据修复脚本：_fix_holdings.py")
    else:
        print(f"  [一致性] ✅ 持仓({len(holding_codes)}) 与 trade_history 完全对齐")

    txns, total_new, hv_new, cum_ret, all_analyses = apply_trading(portfolio, market_data, today_str)

    Path(report_dir).mkdir(parents=True, exist_ok=True)
    rpath = str(Path(report_dir) / f"{today_str}.md")
    report = make_report(portfolio, txns, market_data, today_str, total_new, hv_new, cum_ret, all_analyses)

    with open(rpath, 'w', encoding='utf-8') as f:
        f.write(report)
    save_json(portfolio, portfolio_path)

    # 保存分析结果用于仪表盘
    analysis_path = str(Path(report_dir) / f"{today_str}_analysis.json")
    analysis_save = {k: v for k, v in all_analyses.items()}
    with open(analysis_path, 'w', encoding='utf-8') as f:
        json.dump(analysis_save, f, ensure_ascii=False, indent=2)

    print(f"\n[引擎] 操作 {len(txns)} 笔 | 总资产 ¥{total_new:,.2f} | 累计收益 {cum_ret:+.2f}%")
    print(f"[引擎] 报告: {rpath}")
    print(f"[引擎] 分析: {analysis_path}")
    print("\n" + "=" * 60)
    print(report)


if __name__ == '__main__':
    main()
