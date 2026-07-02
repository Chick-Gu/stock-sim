#!/usr/bin/env python3
"""
A股模拟炒股 · 多维度分析评分引擎 v3.0
==========================================
对每只股票从 5 个维度自动评分（满分 100），生成详细分析报告：
  1. 估值水位 (25分) — PE/PB + PEG 修正
  2. 产业趋势 (20分) — 行业景气度 + 政策催化
  3. 资金面   (20分) — 涨跌幅/量能/追高风险
  4. 基本面   (20分) — 盈利能力/增速/护城河
  5. 技术面   (15分) — K线形态/收盘强度
  6. 时政分析 (20分) — 仅热门科技股，短语精确匹配 + 否定词过滤

v3.0 升级:
  - 估值评分修复 PB>8 不可达 bug，新增 PEG 修正
  - 科技股估值底分从 8 降至 5，PE>300 开始扣分
  - 时政分析改为短语精确匹配 + 否定前缀检测（"补贴退坡"不再误判为正面）
  - 新闻时效性衰减（7天前权重减半）
  - 所有常量提取到 config/settings.py
"""

import json
import sys
from pathlib import Path
from datetime import date as date_cls, datetime, timedelta

# 添加项目根目录到 sys.path
_project_root = Path(__file__).parent.parent.resolve()
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from config.settings import (
    HOT_TECH_CODES, HOT_TECH_NAMES,
    POLICY_POSITIVE, POLICY_NEGATIVE, NEGATION_PREFIXES,
    SECTOR_SCORES, FUNDAMENTAL_SCORES,
    SCORE_HISTORY_PATH, NEWS_CACHE_PATH,
    BUY_THRESHOLD, SELL_THRESHOLD, STOP_LOSS_PCT, TAKE_PROFIT_PCT,
    MAX_HOLD_DAYS, TREND_SELL_THRESHOLD,
    COMMISSION_RATE, COMMISSION_MIN, STAMP_TAX_RATE, TRANSFER_FEE_RATE,
)


# ============================================================
#  评分历史管理（用于趋势反转信号检测）
# ============================================================

def load_score_history():
    """加载评分历史，返回 {code: [{"date":..., "score":...}, ...]}"""
    if SCORE_HISTORY_PATH.exists():
        try:
            with open(SCORE_HISTORY_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_score_history(history):
    """保存评分历史（只保留最近30天）"""
    trimmed = {}
    for code, records in history.items():
        trimmed[code] = records[-30:] if isinstance(records, list) else records
    with open(SCORE_HISTORY_PATH, 'w', encoding='utf-8') as f:
        json.dump(trimmed, f, ensure_ascii=False, indent=2)


def update_score_history(code, today_str, score):
    """将今日评分追加到历史记录（同日覆盖最后一条，重复运行幂等）"""
    history = load_score_history()
    records = history.get(code, [])
    records = [r for r in records if r.get('date') != today_str]
    records.append({'date': today_str, 'score': score})
    history[code] = records
    save_score_history(history)


def detect_trend(code, today_score):
    """
    检测评分趋势，返回 (trend_label, drop_points)
    trend_label: 'stable' / 'falling_fast' / 'falling_2day' / 'rising'
    """
    history = load_score_history()
    records = history.get(code, [])
    if len(records) == 0:
        return 'stable', 0

    yesterday_score = records[-1]['score']
    day_drop = today_score - yesterday_score

    two_day_drop = 0
    if len(records) >= 2:
        two_day_drop = today_score - records[-2]['score']

    if day_drop <= -10:
        return 'falling_fast', day_drop
    if two_day_drop <= -15:
        return 'falling_2day', two_day_drop
    if day_drop >= 5:
        return 'rising', day_drop
    return 'stable', day_drop


# ============================================================
#  动态阈值（根据大盘涨跌调整）
# ============================================================

def get_dynamic_thresholds(market_change_pct=None):
    """
    根据大盘涨跌幅返回动态买入/卖出阈值
    market_change_pct: 大盘今日涨跌幅（小数，如 +0.02 表示涨2%）
    返回: (buy_threshold, sell_threshold, stop_loss, take_profit)
    """
    if market_change_pct is None:
        return BUY_THRESHOLD, SELL_THRESHOLD, STOP_LOSS_PCT, TAKE_PROFIT_PCT

    if market_change_pct > 0.015:
        buy, sell = 60, 38
    elif market_change_pct > 0:
        buy, sell = 62, 39
    elif market_change_pct > -0.015:
        buy, sell = 65, 40
    else:
        buy, sell = 65, 42

    return buy, sell, STOP_LOSS_PCT, TAKE_PROFIT_PCT


# ============================================================
#  工具函数
# ============================================================

def get_bare_code(code):
    """去掉前缀，返回裸6位码"""
    for pfx in ('sh', 'sz', 'bj'):
        if code.startswith(pfx):
            return code[2:]
    return code


# ============================================================
#  维度1: 估值水位评分 (满分25) — v3.0 修复 + PEG 修正
# ============================================================

def score_valuation(pe, pb, code=None):
    """
    基于 PE/PB 评分，v3.0 新增 PEG 修正
    修复：PB>8 分支在 elif pb>5 之后不可达的 bug
    """
    detail = []
    score = 0

    if pe is None or pe <= 0:
        score = 0
        detail.append(f"PE={pe}（亏损/无效），估值无法判断，0分")
    elif pe < 10:
        score = 25
        detail.append(f"PE={pe:.1f} 深度低估，满格25分")
    elif pe < 15:
        score = 22
        detail.append(f"PE={pe:.1f} 低估，22分")
    elif pe < 20:
        score = 18
        detail.append(f"PE={pe:.1f} 合理偏低，18分")
    elif pe < 30:
        score = 12
        detail.append(f"PE={pe:.1f} 合理，12分")
    elif pe < 50:
        score = 8
        detail.append(f"PE={pe:.1f} 偏贵，8分")
    elif pe < 100:
        score = 4
        detail.append(f"PE={pe:.1f} 高估，4分")
    else:
        score = 0
        detail.append(f"PE={pe:.1f} 极度高估，0分")

    # PB 修正（v3.0 修复：调整判断顺序，pb>8 先判断）
    if pb and pb > 0:
        if pb > 8:
            score = max(0, score - 5)
            detail.append(f"PB={pb:.2f} 极高，-5分修正")
        elif pb > 5:
            score = max(0, score - 3)
            detail.append(f"PB={pb:.2f} 偏高，-3分修正")
        elif pb < 1:
            score = min(25, score + 3)
            detail.append(f"PB={pb:.2f} 破净，+3分修正")
        elif pb < 2:
            score = min(25, score + 1)
            detail.append(f"PB={pb:.2f} 偏低，+1分修正")

    # PEG 修正（v3.0 新增）
    if code and pe and pe > 0:
        bare = get_bare_code(code)
        fund = FUNDAMENTAL_SCORES.get(bare, {})
        rev_g = fund.get('rev_growth', 0)
        if rev_g > 0:
            peg = pe / rev_g
            if peg < 0.5:
                score = min(25, score + 3)
                detail.append(f"PEG={peg:.2f}（PE/{rev_g}%），极具性价比+3")
            elif peg < 1.0:
                score = min(25, score + 2)
                detail.append(f"PEG={peg:.2f}，性价比良好+2")
            elif peg > 3.0:
                score = max(0, score - 3)
                detail.append(f"PEG={peg:.2f}，估值偏高-3")
            elif peg > 2.0:
                score = max(0, score - 2)
                detail.append(f"PEG={peg:.2f}，估值偏贵-2")

    return score, "; ".join(detail)


def score_valuation_tech(pe, pb, code):
    """
    热门科技股专用估值评分 (满分25)
    v3.0: 底分从 8 降至 5，PE>300 开始扣分
    """
    bare = get_bare_code(code)
    fund = FUNDAMENTAL_SCORES.get(bare, {})
    rev_g = fund.get('rev_growth', 0)

    score = 5  # v3.0: 科技股估值底分降至 5
    detail = [f"科技股估值底分 5（不适用PE绝对值体系）"]

    # 营收增速加分
    if rev_g >= 50:
        score += 10
        detail.append(f"营收增速{rev_g}%，超高速增长+10")
    elif rev_g >= 30:
        score += 7
        detail.append(f"营收增速{rev_g}%，高速增长+7")
    elif rev_g >= 20:
        score += 4
        detail.append(f"营收增速{rev_g}%，稳健增长+4")
    elif rev_g >= 10:
        score += 2
        detail.append(f"营收增速{rev_g}%，温和增长+2")

    # v3.0: PE>300 开始扣分（之前 PE>500 才扣 3 分）
    if pe and pe > 500:
        score -= 5
        detail.append(f"PE={pe:.0f} 极度透支，-5")
    elif pe and pe > 300:
        score -= 3
        detail.append(f"PE={pe:.0f} 明显偏高，-3")
    elif pe and pe > 200:
        score -= 1
        detail.append(f"PE={pe:.0f} 偏高，-1")

    score = max(0, min(25, score))
    return score, "; ".join(detail)


# ============================================================
#  维度2: 产业趋势评分 (满分20)
# ============================================================

def score_sector(code):
    """基于预设行业景气度表评分"""
    bare = get_bare_code(code)
    info = SECTOR_SCORES.get(bare)
    if info:
        return info["score"], f"行业:{info['sector']}，趋势:{info['trend']}，催化:{info['catalyst']}，{info['score']}分"
    return 10, "未匹配行业数据，默认10分"


# ============================================================
#  维度3: 资金面评分 (满分20)
# ============================================================

def score_capital(change_pct, volume=None):
    """基于涨跌幅和量能评分"""
    detail = []
    score = 0

    if change_pct > 5:
        score = 18
        detail.append(f"涨幅+{change_pct:.1f}%，强势资金流入，18分")
    elif change_pct > 2:
        score = 15
        detail.append(f"涨幅+{change_pct:.1f}%，资金积极流入，15分")
    elif change_pct > 0:
        score = 10
        detail.append(f"涨幅+{change_pct:.1f}%，资金温和流入，10分")
    elif change_pct > -2:
        score = 7
        detail.append(f"跌幅{change_pct:.1f}%，资金小幅流出，7分")
    elif change_pct > -5:
        score = 4
        detail.append(f"跌幅{change_pct:.1f}%，资金明显流出，4分")
    else:
        score = 1
        detail.append(f"跌幅{change_pct:.1f}%，资金大幅流出，1分")

    # 追高风险修正
    if change_pct > 8:
        score = max(0, score - 4)
        detail.append(f"涨幅>{change_pct:.0f}%过热，追高风险-4分")
    elif change_pct > 6:
        score = max(0, score - 2)
        detail.append(f"涨幅偏大，追高风险-2分")

    return score, "; ".join(detail)


# ============================================================
#  维度4: 基本面评分 (满分20)
# ============================================================

def score_fundamental(code):
    """基于预设基本面表评分"""
    bare = get_bare_code(code)
    info = FUNDAMENTAL_SCORES.get(bare)
    if info:
        return info["score"], f"净利率{info['net_margin']}%，营收增速{info['rev_growth']}%，{info['note']}，{info['score']}分"
    return 10, "未匹配基本面数据，默认10分"


# ============================================================
#  维度5: 技术面评分 (满分15)
# ============================================================

def score_technical(mkt):
    """基于当日K线形态评分"""
    detail = []
    score = 0
    o = mkt.get('open', 0)
    c = mkt.get('price', 0)
    h = mkt.get('high', 0)
    l = mkt.get('low', 0)
    chg = mkt.get('change_pct', 0)

    if c > 0 and o > 0:
        if c > o and chg > 2:
            score = 12
            detail.append(f"阳线收盘，涨幅+{chg:.1f}%，12分")
        elif c > o:
            score = 8
            detail.append(f"小阳线收盘，涨幅+{chg:.1f}%，8分")
        elif c < o and chg > -2:
            score = 5
            detail.append(f"小阴线收盘，跌幅{chg:.1f}%，5分")
        else:
            score = 2
            detail.append(f"阴线收盘，跌幅{chg:.1f}%，2分")

        # 收盘强度修正
        if h > l and h > 0:
            close_pos = (c - l) / (h - l)
            if close_pos > 0.8:
                score = min(15, score + 3)
                detail.append(f"收盘接近最高价（强度{close_pos:.0%}），+3分")
            elif close_pos < 0.2:
                score = max(0, score - 2)
                detail.append(f"收盘接近最低价（强度{close_pos:.0%}），-2分")
    else:
        score = 5
        detail.append("K线数据不足，默认5分")

    return score, "; ".join(detail)


# ============================================================
#  维度6: 时政分析 (满分20) — v3.0 短语精确匹配 + 否定词过滤
# ============================================================

def load_news_cache():
    """加载 news_cache.json，返回 {code: [news_dict, ...]}"""
    if NEWS_CACHE_PATH.exists():
        try:
            with open(NEWS_CACHE_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _match_keyword_polarity(title, keyword):
    """
    检查关键词是否出现在标题中，并检测否定前缀
    返回: (matched: bool, polarity: 'pos'|'neg'|None)

    v3.0 核心优化：
    - 短语精确匹配（不再是单字子串）
    - 否定前缀检测："补贴退坡" 中 "补贴" 前面有 "退坡" → 判定为负面
    """
    if keyword not in title:
        return False, None

    # 检查关键词前面是否有否定词
    idx = title.index(keyword)
    # 取关键词前面最多 4 个字符作为前缀上下文
    prefix_start = max(0, idx - 6)
    prefix_context = title[prefix_start:idx]

    for neg in NEGATION_PREFIXES:
        if neg in prefix_context:
            return True, 'neg'  # 否定前缀 → 反转为负面

    return True, 'pos'


def _calc_news_freshness_weight(time_str):
    """
    计算新闻时效性权重（v3.0 新增）
    当天: 1.0, 1天前: 0.9, 3天前: 0.7, 7天前: 0.5
    """
    if not time_str:
        return 0.7  # 无日期默认中等权重
    try:
        news_date = datetime.strptime(time_str[:10], '%Y-%m-%d').date()
        days_ago = (date_cls.today() - news_date).days
        if days_ago <= 0:
            return 1.0
        elif days_ago <= 1:
            return 0.9
        elif days_ago <= 3:
            return 0.7
        elif days_ago <= 7:
            return 0.5
        else:
            return 0.3
    except (ValueError, IndexError):
        return 0.7


def score_policy(code):
    """
    对热门科技股进行时政分析评分（满分20）
    v3.0: 短语精确匹配 + 否定前缀检测 + 时效性衰减

    返回: (score, detail_text, news_list)
    """
    if code not in HOT_TECH_CODES:
        return 0, "", []

    news_data = load_news_cache()
    news_list = news_data.get(code, news_data.get(f"sh{code}", news_data.get(f"sz{code}", [])))

    if not news_list:
        return 10, "暂无最新时政资讯，默认10分（中性）", []

    pos_weighted = 0.0  # 加权正面得分
    neg_weighted = 0.0  # 加权负面得分
    matched_news = []

    for item in news_list[:10]:
        title = item.get('title', '') + ' ' + item.get('summary', '')
        time_str = item.get('time', '')
        freshness = _calc_news_freshness_weight(time_str)

        pol = 'neu'

        # 检查正面短语
        for kw in POLICY_POSITIVE:
            matched, kw_polarity = _match_keyword_polarity(title, kw)
            if matched:
                if kw_polarity == 'pos':
                    pos_weighted += freshness
                    pol = 'pos'
                else:
                    neg_weighted += freshness
                    pol = 'neg'
                break  # 每条新闻只匹配第一个命中的关键词

        # 如果没命中正面，再检查负面短语
        if pol == 'neu':
            for kw in POLICY_NEGATIVE:
                matched, kw_polarity = _match_keyword_polarity(title, kw)
                if matched:
                    if kw_polarity == 'neg':
                        neg_weighted += freshness
                        pol = 'neg'
                    else:
                        pos_weighted += freshness
                        pol = 'pos'
                    break

        # 保留最近3条新闻摘要
        if len(matched_news) < 3:
            matched_news.append({
                'title': item.get('title', ''),
                'time': time_str,
                'polarity': pol
            })

    # 评分逻辑（v3.0：基于加权得分）
    score = 10  # 基准分
    detail_parts = []

    if pos_weighted > 0:
        bonus = min(10, round(pos_weighted * 3))
        score += bonus
        detail_parts.append(f"正面信号（加权{pos_weighted:.1f}），+{bonus}分")
    if neg_weighted > 0:
        penalty = min(10, round(neg_weighted * 4))
        score -= penalty
        detail_parts.append(f"负面信号（加权{neg_weighted:.1f}），-{penalty}分")

    score = max(0, min(20, score))

    if not detail_parts:
        detail_parts.append("未检测到明确政策信号，中性")

    detail = f"时政分析：{'; '.join(detail_parts)}，得分{score}/20"
    return score, detail, matched_news


# ============================================================
#  综合分析函数
# ============================================================

def analyze_stock(code, mkt, today_str=None):
    """
    对单只股票进行5维度综合分析
    热门科技股额外附加时政分析维度
    """
    if today_str is None:
        today_str = date_cls.today().isoformat()

    name = mkt.get('name', code)
    price = mkt.get('price', 0)
    chg = mkt.get('change_pct', 0)
    pe = mkt.get('pe_ratio', 0)
    pb = mkt.get('pb_ratio', 0)
    is_hot = code in HOT_TECH_CODES or get_bare_code(code) in HOT_TECH_CODES

    # 5维度评分
    if is_hot:
        val_s, val_d = score_valuation_tech(pe, pb, code)
    else:
        val_s, val_d = score_valuation(pe, pb, code)
    sec_s, sec_d = score_sector(code)
    cap_s, cap_d = score_capital(chg)
    fun_s, fun_d = score_fundamental(code)
    tec_s, tec_d = score_technical(mkt)

    # 时政分析（仅热门科技股）
    pol_s, pol_d, news_list = 0, "", []
    if is_hot:
        pol_s, pol_d, news_list = score_policy(code)

    # 综合总分
    base_total = val_s + sec_s + cap_s + fun_s + tec_s
    if is_hot:
        total = min(100, base_total + pol_s)
    else:
        total = base_total
    adjusted = total

    # 趋势检测
    trend, trend_drop = detect_trend(code, total)

    # 综合建议
    if is_hot:
        if adjusted >= 80:
            rec = "科技股·强势（建议分批）"
        elif adjusted >= 65:
            rec = "科技股·可买入"
        elif adjusted >= 50:
            rec = "科技股·轻仓试探"
        elif adjusted >= 45:
            rec = "科技股·刚好及格·小仓"
        else:
            rec = "科技股·观望"
    else:
        if adjusted >= 75:
            rec = "强烈买入"
        elif adjusted >= 65:
            rec = "买入"
        elif adjusted >= 50:
            rec = "持有/观望"
        elif adjusted >= 40:
            rec = "偏弱观望"
        else:
            rec = "卖出/回避"

    # 政策利好/利空调整
    if is_hot and pol_s >= 15 and total >= 50:
        rec = rec + " ·政策利好"
    if is_hot and pol_s >= 18 and total >= 60:
        rec = "科技股·政策强催化·重点买入"
    if is_hot and pol_s <= 5 and "买入" in rec:
        rec = rec.replace("买入", "谨慎").replace("重点", "")

    # 趋势走坏降级
    if trend in ('falling_fast', 'falling_2day') and total >= 40:
        rec = "趋势走坏·建议减仓"

    analysis_text = (
        f"【{name}({code}) 综合评分 {total}/100 — {rec}】\n"
        f"  当前价 ¥{price:.2f}，涨跌幅 {chg:+.1f}%，PE {pe:.1f}，PB {pb:.2f}\n"
        f"  趋势: {trend}（较昨日{'+' if trend_drop >= 0 else ''}{trend_drop}分）\n"
        f"  ┌ 估值水位 {val_s}/25: {val_d}\n"
        f"  ├ 产业趋势 {sec_s}/20: {sec_d}\n"
        f"  ├ 资金面   {cap_s}/20: {cap_d}\n"
        f"  ├ 基本面   {fun_s}/20: {fun_d}\n"
        f"  └ 技术面   {tec_s}/15: {tec_d}\n"
    )
    if is_hot:
        analysis_text += f"  📢 时政分析 {pol_s}/20: {pol_d}\n"

    return {
        'code': code,
        'name': name,
        'price': price,
        'change_pct': chg,
        'pe': pe,
        'pb': pb,
        'total_score': total,
        'recommendation': rec,
        'trend': trend,
        'trend_drop': trend_drop,
        'is_hot_tech': is_hot,
        'policy_score': pol_s,
        'policy_detail': pol_d,
        'news_list': news_list,
        'dimensions': {
            'valuation': {'score': val_s, 'max': 25, 'detail': val_d},
            'sector':    {'score': sec_s, 'max': 20, 'detail': sec_d},
            'capital':   {'score': cap_s, 'max': 20, 'detail': cap_d},
            'fundamental': {'score': fun_s, 'max': 20, 'detail': fun_d},
            'technical': {'score': tec_s, 'max': 15, 'detail': tec_d},
            'policy':    {'score': pol_s, 'max': 20, 'detail': pol_d} if is_hot else None,
        },
        'analysis_text': analysis_text,
    }


def analyze_watchlist(watchlist, market_data, exclude_codes=None):
    """对观察列表全量评分，返回按评分排序的结果"""
    today_str = date_cls.today().isoformat()
    exclude = set(exclude_codes or [])
    results = []
    for s in watchlist:
        code = s['code']
        bare = get_bare_code(code)
        mkt = market_data.get(code) or market_data.get(f"sh{bare}") or market_data.get(f"sz{bare}")
        if not mkt:
            continue
        if bare in exclude or code in exclude:
            continue
        results.append(analyze_stock(code, mkt, today_str))
    results.sort(key=lambda x: x['total_score'], reverse=True)
    return results


def analyze_holdings(holdings, market_data):
    """对当前持仓全量评分，返回 {code: analysis_result}"""
    today_str = date_cls.today().isoformat()
    results = {}
    for code, h in holdings.items():
        bare = get_bare_code(code)
        mkt = market_data.get(code) or market_data.get(f"sh{bare}") or market_data.get(f"sz{bare}")
        if not mkt:
            mkt = {'name': h['name'], 'price': h['avg_cost'], 'change_pct': 0,
                       'pe_ratio': 0, 'pb_ratio': 0, 'open': h['avg_cost'],
                       'high': h['avg_cost'], 'low': h['avg_cost']}
        results[code] = analyze_stock(code, mkt, today_str)
    return results


# ============================================================
#  涨跌停 / 费用计算
# ============================================================

def get_price_limit_pct(code, name=''):
    """根据股票代码/名称计算涨跌停幅度"""
    bare = get_bare_code(code)
    name_upper = (name or '').upper()
    if 'ST' in name_upper or '*ST' in name_upper:
        return 0.05
    if bare.startswith('300'):
        return 0.20
    if bare.startswith('688'):
        return 0.20
    if (bare.startswith('8') or bare.startswith('4')) and len(bare) == 6:
        return 0.30
    return 0.10


def calc_commission(amount):
    """计算佣金（双边，最低 5 元）"""
    fee = round(amount * COMMISSION_RATE, 2)
    if fee < COMMISSION_MIN:
        fee = COMMISSION_MIN
    return fee


def calc_total_fee(amount, side='sell'):
    """计算交易费用：佣金 + 印花税 + 过户费"""
    commission = calc_commission(amount)
    stamp_tax = round(amount * STAMP_TAX_RATE, 2) if side == 'sell' else 0
    transfer_fee = round(amount * TRANSFER_FEE_RATE, 2)
    return {
        'commission': commission,
        'stamp_tax': stamp_tax,
        'transfer_fee': transfer_fee,
        'total': round(commission + stamp_tax + transfer_fee, 2),
    }


# ============================================================
#  买入/卖出原因生成
# ============================================================

def generate_buy_reason(analysis):
    """生成买入决策的详细分析报告"""
    d = analysis['dimensions']
    trend_note = ""
    if analysis.get('trend') in ('falling_fast', 'falling_2day'):
        trend_note = f"【注意】该股票评分趋势走坏（{analysis['trend']}），较昨日{analysis['trend_drop']:+}分），建议谨慎控制仓位。"
    policy_note = ""
    if analysis.get('is_hot_tech') and analysis.get('policy_score', 0) > 0:
        policy_note = f"时政分析：{analysis.get('policy_detail','')}。"
    hot_tag = "【科技股·专属仓位池】" if analysis.get('is_hot_tech') else ""
    return (
        f"{hot_tag}综合评分{analysis['total_score']}/100（{analysis['recommendation']}）。"
        f"估值{d['valuation']['score']}/25：{d['valuation']['detail']}。"
        f"产业{d['sector']['score']}/20：{d['sector']['detail']}。"
        f"资金{d['capital']['score']}/20：{d['capital']['detail']}。"
        f"基本面{d['fundamental']['score']}/20：{d['fundamental']['detail']}。"
        f"技术{d['technical']['score']}/15：{d['technical']['detail']}。"
        f"{policy_note}{trend_note}"
    )


def generate_sell_reason(analysis, ret_pct, hold_days, trigger):
    """生成卖出决策的详细分析报告"""
    d = analysis['dimensions']
    trend_note = ""
    if analysis.get('trend') in ('falling_fast', 'falling_2day'):
        trend_note = f"【趋势预警】评分趋势走坏（{analysis['trend']}），较昨日{analysis['trend_drop']:+}分），建议尽快减仓。"
    policy_note = ""
    if analysis.get('is_hot_tech') and analysis.get('policy_score', 0) > 0:
        policy_note = f"时政分析：{analysis.get('policy_detail','')}。"
    base = (
        f"综合评分{analysis['total_score']}/100。"
        f"估值{d['valuation']['score']}/25，产业{d['sector']['score']}/20，"
        f"资金{d['capital']['score']}/20，基本面{d['fundamental']['score']}/20，"
        f"技术{d['technical']['score']}/15。"
    )
    if trigger == 'analysis':
        return f"分析驱动卖出：评分{analysis['total_score']}偏低。{policy_note}{trend_note}{base}"
    elif trigger == 'stop_loss':
        return f"止损卖出：亏损{ret_pct*100:.1f}%超过{STOP_LOSS_PCT*100:.0f}%止损线。{base}"
    elif trigger == 'take_profit':
        return f"止盈卖出：盈利{ret_pct*100:.1f}%达到{TAKE_PROFIT_PCT*100:.0f}%止盈线。{base}"
    elif trigger == 'timeout':
        return f"超时清仓：持有{hold_days}天超过{MAX_HOLD_DAYS}天且评分{analysis['total_score']}偏低。{base}"
    return f"卖出。{policy_note}{trend_note}{base}"


# ============================================================
#  收盘后调用：保存今日评分到历史
# ============================================================

def save_daily_scores(analyses, today_str=None):
    """将今日的评分保存到 score_history.json"""
    if today_str is None:
        today_str = date_cls.today().isoformat()
    for a in analyses:
        update_score_history(a['code'], today_str, a['total_score'])


if __name__ == '__main__':
    import json as json_lib
    market_file = _project_root / "market_data.json"
    if not market_file.exists():
        print("market_data.json 不存在，请先运行行情采集或模拟数据生成")
        sys.exit(1)

    with open(market_file, 'r', encoding='utf-8') as f:
        md = json_lib.load(f)

    print("=" * 70)
    print("多维度分析评分引擎 v3.0 — 全量评分")
    print("=" * 70)

    for code, mkt in md.items():
        result = analyze_stock(code, mkt)
        print(result['analysis_text'])
        print(f"  → 建议: {result['recommendation']} | 趋势: {result['trend']} ({result['trend_drop']:+}分)")
        if result['is_hot_tech']:
            print(f"  → 时政: {result['policy_score']}/20 — {result['policy_detail']}")
        print()
