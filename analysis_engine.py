#!/usr/bin/env python3
"""
A股模拟炒股 · 多维度分析评分引擎 v2.3
==========================================
对每只股票从 5 个维度自动评分（满分 100），生成详细分析报告：
  1. 估值水位 (25分) — PE/PB 历史水位判断
  2. 产业趋势 (20分) — 行业景气度 + 政策催化
  3. 资金面   (20分) — 涨跌幅/量能/追高风险
  4. 基本面   (20分) — 盈利能力/增速/护城河
  5. 技术面   (15分) — K线形态/收盘强度
  6. 时政分析 (20分) — 仅热门科技股，基于新闻关键词

v2.3 升级 (科技股专属评分标准):
  - 科技股估值改用「成长性维度」(营收增速预期 + 行业地位) 替代 PE，保留 8 分底
  - 7 只热门科技股已填入行业/基本面预设表
  - 科技股时政分纳入总分（占比等同产业 20 分）
  - 科技股买入门槛降低至 45 分（普通股仍 65/60/62 动态分）
  - 科技股独立评分模型，避免高 PE 天然屏蔽

v2.2 新增:
  - 热门科技股标签：watchlist 中 "hot_tech": true 的标的
  - 时政分析维度：读取 news_cache.json，匹配政策关键词
  - 科技股独立10%仓位池（不占普通20%仓位）
  - 前端展示：热门科技股专区 + 实时消息描述
"""

import json
from pathlib import Path
from datetime import date as date_cls

# ============================================================
#  热门科技股列表（单独10%仓位池 + 时政分析维度）
# ============================================================
HOT_TECH_CODES = {
    "688256", "688041", "603019",
    "002371", "002230", "300024", "002049",
}
HOT_TECH_NAMES = {
    "688256": "寒武纪", "688041": "海光信息", "603019": "中科曙光",
    "002371": "北方华创", "002230": "科大讯飞",
    "300024": "机器人",   "002049": "紫光国微",
}

# 时政关键词 → 评分影响
POLICY_POSITIVE = [
    "补贴", "扶持", "专项债", "新基建", "数字经济",
    "国产替代", "自主创新", "算力枢纽", "人工智能+",
    "半导体产业基金", "科创板", "北交所", "专精特新",
]
POLICY_NEGATIVE = [
    "制裁", "实体清单", "出口管制", "技术封锁",
    "补贴退坡", "反垄断", "数据安全审查",
    "美国限制", "荷兰光刻机", "ASML",
]


# ============================================================
#  评分历史管理（用于趋势反转信号检测）
# ============================================================
SCORE_HISTORY_FILE = Path(__file__).parent / "score_history.json"
# 每个条目: {code: [{"date": "2026-06-24", "score": 81}, ...]}


def load_score_history():
    """加载评分历史，返回 {code: [{"date":..., "score":...}, ...]}"""
    if SCORE_HISTORY_FILE.exists():
        try:
            with open(SCORE_HISTORY_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_score_history(history):
    """保存评分历史（只保留最近30天）"""
    trimmed = {}
    for code, records in history.items():
        trimmed[code] = records[-30:] if isinstance(records, list) else records
    with open(SCORE_HISTORY_FILE, 'w', encoding='utf-8') as f:
        json.dump(trimmed, f, ensure_ascii=False, indent=2)


def update_score_history(code, today_str, score):
    """将今日评分追加到历史记录（同日覆盖最后一条，重复运行幂等）"""
    history = load_score_history()
    records = history.get(code, [])
    # 先去重：删除所有同一天的旧记录，再追加新记录
    records = [r for r in records if r.get('date') != today_str]
    records.append({'date': today_str, 'score': score})
    history[code] = records
    save_score_history(history)


def detect_trend(code, today_score):
    """
    检测评分趋势，返回 (trend_label, drop_points)
    trend_label: 'stable' / 'falling_fast' / 'falling_2day' / 'rising'
    drop_points: 与昨日相比的变动点数（负=跌）
    """
    history = load_score_history()
    records = history.get(code, [])
    if len(records) == 0:
        return 'stable', 0

    # 昨日评分（最近一条历史记录）
    yesterday_score = records[-1]['score']
    day_drop = today_score - yesterday_score

    # 连续2日累计跌幅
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
    base_buy = 65
    base_sell = 40
    base_sl = -0.07
    base_tp = 0.15

    if market_change_pct is None:
        return base_buy, base_sell, base_sl, base_tp

    # 大盘涨 → 更积极买入（降低买入线），更宽容卖出（降低卖出线=更难触发卖出）
    # 大盘跌 → 更保守买入（提高买入线），更严格卖出（提高卖出线=更容易触发卖出）
    if market_change_pct > 0.015:   # 大盘涨超1.5%
        buy = 60
        sell = 38
    elif market_change_pct > 0:     # 大盘小涨
        buy = 62
        sell = 39
    elif market_change_pct > -0.015:  # 大盘小跌
        buy = 65
        sell = 40
    else:                               # 大盘跌超1.5%
        buy = 65
        sell = 42

    return buy, sell, base_sl, base_tp


# ============================================================
#  预设评分表（基于圆桌专家历史分析，可定期更新）
# ============================================================

# 行业景气度评分（满分20）
# 来源：产业策略师 + 信号派首席的历史分析结论
SECTOR_SCORES = {
    # 医药
    "603259": {"score": 16, "sector": "CXO", "trend": "政策出清+出海加速", "catalyst": "生物安全法案搁浅，起诉国防部"},
    "600276": {"score": 14, "sector": "创新药", "trend": "集采出清+创新药出海", "catalyst": "EMA受理，152亿美金BD合作"},
    # 半导体
    "688981": {"score": 18, "sector": "半导体代工", "trend": "国产替代+AI超级周期", "catalyst": "台积电涨价传导，牵头国产供应链中心"},
    # 热门科技股 v2.3 — 独立评分口径（高估值高增长）
    "688256": {"score": 17, "sector": "AI芯片", "trend": "国产算力核心+大模型推理爆发", "catalyst": "昇腾/海光替代海外GPU，H20受限利好", "tech": True},
    "688041": {"score": 17, "sector": "国产CPU/GPU", "trend": "信创+服务器国产化", "catalyst": "运营商集采中标，x86授权稳定", "tech": True},
    "603019": {"score": 16, "sector": "算力基础设施", "trend": "东数西算+智算中心建设", "catalyst": "智算服务器订单爆满，液冷渗透", "tech": True},
    "002371": {"score": 18, "sector": "半导体设备", "trend": "国产替代最受益环节", "catalyst": "刻蚀/薄膜沉积份额突破", "tech": True},
    "002230": {"score": 15, "sector": "AI应用/大模型", "trend": "星火大模型商业化落地", "catalyst": "教育/医疗/政企订单加速", "tech": True},
    "300024": {"score": 14, "sector": "机器人/AI", "trend": "人形机器人产业化前夜", "catalyst": "Optimus/Figure量产预期", "tech": True},
    "002049": {"score": 15, "sector": "IC设计/FPGA", "trend": "特种IC+AIoT需求回升", "catalyst": "国产FPGA进入服务器市场", "tech": True},
    # 新能源
    "300750": {"score": 10, "sector": "动力电池", "trend": "产能过剩缓解中", "catalyst": "储能放量，但竞争加剧"},
    "002594": {"score": 11, "sector": "新能源汽车", "trend": "销量增长但价格战", "catalyst": "海外扩张+智能化"},
    # 消费
    "600519": {"score": 14, "sector": "高端白酒", "trend": "消费韧性强但增速放缓", "catalyst": "品牌护城河，提价预期"},
    "000651": {"score": 12, "sector": "家电", "trend": "温和复苏", "catalyst": "以旧换新政策+海外增长"},
    "000333": {"score": 13, "sector": "家电", "trend": "多元化+海外扩张", "catalyst": "ToB业务增长，全球化"},
    # 金融
    "600036": {"score": 10, "sector": "银行", "trend": "低估值但息差承压", "catalyst": "零售银行龙头，分红稳定"},
    "601318": {"score": 9,  "sector": "保险", "trend": "寿险承压+投资波动", "catalyst": "低估值修复预期"},
    "600030": {"score": 10, "sector": "券商", "trend": "成交量依赖", "catalyst": "牛市弹性大，但周期性强"},
    "300059": {"score": 10, "sector": "互联网金融", "trend": "成交量依赖", "catalyst": "牛市弹性+基金代销"},
    # 公用事业
    "600900": {"score": 12, "sector": "水电", "trend": "红利防御+现金流稳定", "catalyst": "来水偏丰，高分红"},
    # 周期
    "600031": {"score": 10, "sector": "工程机械", "trend": "周期底部+出海", "catalyst": "基建政策+海外市场"},
    # 地产
    "000002": {"score": 4,  "sector": "房地产", "trend": "行业下行+去库存", "catalyst": "政策松绑但基本面仍弱"},
}

# 基本面评分（满分20）
# 来源：财报研究员 + 估值分析师的历史分析结论
FUNDAMENTAL_SCORES = {
    "603259": {"score": 18, "net_margin": 37.4, "rev_growth": 20.6, "note": "CXO龙头，净利率37%，营收增速20%+，利空出清"},
    "600276": {"score": 16, "net_margin": 28.0, "rev_growth": 14.7, "note": "创新药占比62%+，BD出海，增速20%+"},
    "688981": {"score": 8,  "net_margin": 7.7,  "rev_growth": 16.5, "note": "净利率仅7.7%，重资产烧钱，PE 240x"},
    # 热门科技股 v2.3 — 成长性优先（高增长可对冲低净利）
    "688256": {"score": 14, "net_margin": 18.0, "rev_growth": 65.0, "note": "AI算力龙头，营收增速60%+，高研发投入", "tech": True},
    "688041": {"score": 15, "net_margin": 25.0, "rev_growth": 45.0, "note": "CPU国产替代，营收增速40%+，高毛利", "tech": True},
    "603019": {"score": 13, "net_margin": 12.0, "rev_growth": 30.0, "note": "智算服务器放量，营收增速30%+", "tech": True},
    "002371": {"score": 14, "net_margin": 20.0, "rev_growth": 40.0, "note": "半导体设备国产替代，订单饱满", "tech": True},
    "002230": {"score": 12, "net_margin": 8.0,  "rev_growth": 25.0, "note": "星火大模型商业化早期，营收增速25%+", "tech": True},
    "300024": {"score": 10, "net_margin": 5.0,  "rev_growth": 20.0, "note": "机器人业务起量中，净利率仍低", "tech": True},
    "002049": {"score": 13, "net_margin": 22.0, "rev_growth": 28.0, "note": "FPGA/特种IC双轮驱动，盈利稳定", "tech": True},
    "300750": {"score": 14, "net_margin": 12.0, "rev_growth": 15.0, "note": "动力电池全球龙头，但增速放缓"},
    "002594": {"score": 14, "net_margin": 5.5,  "rev_growth": 25.0, "note": "新能源车销量第一，增速快但利润薄"},
    "600519": {"score": 17, "net_margin": 52.0, "rev_growth": 12.0, "note": "净利率52%，品牌护城河极深"},
    "000651": {"score": 13, "net_margin": 13.0, "rev_growth": 8.0,  "note": "空调龙头，高分红但增长慢"},
    "000333": {"score": 14, "net_margin": 10.0, "rev_growth": 10.0, "note": "多元化好，海外增长稳定"},
    "600036": {"score": 15, "net_margin": 42.0, "rev_growth": 6.0,  "note": "零售银行龙头，ROE高，分红稳"},
    "601318": {"score": 12, "net_margin": 15.0, "rev_growth": 5.0,  "note": "保险龙头，寿险承压"},
    "600030": {"score": 12, "net_margin": 30.0, "rev_growth": 8.0,  "note": "券商龙头，周期性强"},
    "300059": {"score": 12, "net_margin": 25.0, "rev_growth": 10.0, "note": "互联网金融平台，牛市弹性大"},
    "600900": {"score": 15, "net_margin": 40.0, "rev_growth": 5.0,  "note": "水电垄断，现金流极稳定"},
    "600031": {"score": 10, "net_margin": 8.0,  "rev_growth": 5.0,  "note": "周期底部，出海增量"},
    "000002": {"score": 5,  "net_margin": -10.0,"rev_growth": -20.0, "note": "地产下行，亏损中"},
}


def get_bare_code(code):
    """去掉前缀，返回裸6位码"""
    for pfx in ('sh', 'sz', 'bj'):
        if code.startswith(pfx):
            return code[2:]
    return code


# ============================================================
#  维度1: 估值水位评分 (满分25)
# ============================================================

def score_valuation(pe, pb):
    """基于 PE/PB 评分"""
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

    # PB 修正
    if pb and pb > 0:
        if pb < 1:
            score = min(25, score + 3)
            detail.append(f"PB={pb:.2f} 破净，+3分修正")
        elif pb < 2:
            score = min(25, score + 1)
            detail.append(f"PB={pb:.2f} 偏低，+1分修正")
        elif pb > 5:
            score = max(0, score - 3)
            detail.append(f"PB={pb:.2f} 偏高，-3分修正")
        elif pb > 8:
            score = max(0, score - 5)
            detail.append(f"PB={pb:.2f} 极高，-5分修正")

    return score, "; ".join(detail)


def score_valuation_tech(pe, pb, code):
    """
    热门科技股专用估值评分 (满分25)
    普通 PE 体系对科技股天然不友好（PE>100 直接 0 分）
    改为：成长性维度 — 不看 PE/PB 绝对值，看涨跌幅/趋势动能/资金行为
    保留 8 分底，剩余 17 分看市场认可度
    """
    # 优先用 FUNDAMENTAL_SCORES 里的营收增速信息
    bare = get_bare_code(code)
    fund = FUNDAMENTAL_SCORES.get(bare, {})
    rev_g = fund.get('rev_growth', 0)

    score = 8  # 科技股估值底
    detail = [f"科技股估值底分 8（不适用PE绝对值体系）"]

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

    # PE 不再扣分（科技股正常PE 50-300），仅在极端情况提示
    if pe and pe > 500:
        score -= 3
        detail.append(f"PE={pe:.0f} 极度透支，-3")
    elif pe and pe > 300:
        score += 0
        detail.append(f"PE={pe:.0f} 偏高但成长性可消化，不扣分")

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

    # 追高风险修正：涨幅过大反而扣分（避免追涨）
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
            close_pos = (c - l) / (h - l)  # 0=最低价收盘, 1=最高价收盘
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
#  维度6: 时政分析 (满分20，仅热门科技股)
# ============================================================

def load_news_cache():
    """加载 news_cache.json，返回 {code: [news_dict, ...]}"""
    cache_file = Path(__file__).parent / "news_cache.json"
    if cache_file.exists():
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def score_policy(code):
    """
    对热门科技股进行时政分析评分（满分20）
    基于 news_cache.json 中的最新新闻，匹配政策关键词
    返回: (score, detail_text, news_list)
    """
    if code not in HOT_TECH_CODES:
        return 0, "", []

    news_data = load_news_cache()
    news_list = news_data.get(code, news_data.get(f"sh{code}", news_data.get(f"sz{code}", [])))

    if not news_list:
        return 10, "暂无最新时政资讯，默认10分（中性）", []

    pos_count = 0
    neg_count = 0
    matched_news = []
    for item in news_list[:10]:
        title = item.get('title', '') + ' ' + item.get('summary', '')
        pol = 'neu'
        for kw in POLICY_POSITIVE:
            if kw in title:
                pos_count += 1
                pol = 'pos'
                break
        for kw in POLICY_NEGATIVE:
            if kw in title:
                neg_count += 1
                pol = 'neg'
                break
        # 保留最近3条新闻摘要
        if len(matched_news) < 3:
            matched_news.append({
                'title': item.get('title', ''),
                'time': item.get('time', ''),
                'polarity': pol
            })

    # 评分逻辑
    score = 10  # 基准分
    detail_parts = []
    if pos_count > 0:
        score += min(10, pos_count * 3)
        detail_parts.append(f"正面政策信号{pos_count}条，+{min(10, pos_count*3)}分")
    if neg_count > 0:
        score -= min(10, neg_count * 4)
        detail_parts.append(f"负面政策信号{neg_count}条，-{min(10, neg_count*4)}分")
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
    返回: {
        'code', 'name', 'price', 'change_pct', 'pe', 'pb',
        'total_score', 'dimensions': {...},
        'recommendation': '买入/持有/卖出/观望',
        'analysis_text': '详细分析文本',
        'trend': 'stable'/'rising'/'falling_fast'/'falling_2day',
        'trend_drop': <int, 与昨日相比变动点数>,
        'is_hot_tech': bool,
        'policy_score': int,       # 仅科技股
        'policy_detail': str,       # 仅科技股
        'news_list': [{'title','time','polarity'}],  # 仅科技股
    }
    """
    if today_str is None:
        today_str = date_cls.today().isoformat()

    name = mkt.get('name', code)
    price = mkt.get('price', 0)
    chg = mkt.get('change_pct', 0)
    pe = mkt.get('pe_ratio', 0)
    pb = mkt.get('pb_ratio', 0)
    is_hot = code in HOT_TECH_CODES or get_bare_code(code) in HOT_TECH_CODES

    # 5维度评分（科技股估值改用成长性模型）
    if is_hot:
        val_s, val_d = score_valuation_tech(pe, pb, code)
    else:
        val_s, val_d = score_valuation(pe, pb)
    sec_s, sec_d = score_sector(code)
    cap_s, cap_d = score_capital(chg)
    fun_s, fun_d = score_fundamental(code)
    tec_s, tec_d = score_technical(mkt)

    # 时政分析（仅热门科技股）
    pol_s, pol_d, news_list = 0, "", []
    if is_hot:
        pol_s, pol_d, news_list = score_policy(code)

    # 综合总分（v2.3：科技股把时政分纳入总分）
    base_total = val_s + sec_s + cap_s + fun_s + tec_s
    if is_hot:
        # 科技股 6 维合计（100 分封顶）
        total = min(100, base_total + pol_s)
    else:
        total = base_total
    adjusted = total

    # 趋势检测（A优化：趋势反转信号）
    trend, trend_drop = detect_trend(code, total)

    # 综合建议（v2.3 科技股分级：45/55/65/75）
    if is_hot:
        # 科技股买入门槛 45 分（普通股是 65/60/62 动态分）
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

    # 政策强烈利好时升级科技股建议
    if is_hot and pol_s >= 15 and total >= 50:
        rec = rec + " ·政策利好"
    if is_hot and pol_s >= 18 and total >= 60:
        rec = "科技股·政策强催化·重点买入"

    # 政策利空时降级
    if is_hot and pol_s <= 5 and "买入" in rec:
        rec = rec.replace("买入", "谨慎").replace("重点", "")

    # 趋势走坏时降级建议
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
    """
    对观察列表全量评分，返回按评分排序的结果
    exclude_codes: 需排除的代码（如已持仓）
    """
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
    """
    对当前持仓全量评分，返回 {code: analysis_result}
    """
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
#  买入/卖出决策生成
# ============================================================

BUY_THRESHOLD = 65      # 评分 >= 65 才考虑买入（默认，动态可调）
SELL_THRESHOLD = 40     # 持仓评分 < 40 触发分析驱动卖出（默认，动态可调）
STOP_LOSS_PCT = -0.07   # 止损线 -7%
TAKE_PROFIT_PCT = 0.15  # 止盈线 +15%
MAX_HOLD_DAYS = 20      # 超时天数

# 趋势走坏时的卖出线（比 SELL_THRESHOLD 更严格）
TREND_SELL_THRESHOLD = 50  # 趋势走坏时，评分<50就触发预警卖出


# ═══════════════════════════════════════════
#  A股交易费用（实盘规则）
# ═══════════════════════════════════════════
COMMISSION_RATE = 0.00025    # 佣金 万二点五（双边收取）
COMMISSION_MIN = 5.0         # 最低 5 元
STAMP_TAX_RATE = 0.0005      # 印花税 万五（2023-08-28 起减半，卖出单边收取）
TRANSFER_FEE_RATE = 0.00001  # 过户费 万分之零点一（沪深双向）


# ═══════════════════════════════════════════
#  A股涨跌停板幅度（实盘规则）
# ═══════════════════════════════════════════
# 主板（沪深）±10%
# 创业板（300xxx）、科创板（688xxx）±20%
# 北交所（8xxxxx、4xxxxx）±30%
# ST/*ST 股 ±5%
# 上市首日不限（44% / -36% / ±64%）— 简化处理按板块规则
def get_price_limit_pct(code, name=''):
    """根据股票代码/名称计算涨跌停幅度"""
    bare = get_bare_code(code)
    name_upper = (name or '').upper()
    # ST 股
    if 'ST' in name_upper or '*ST' in name_upper:
        return 0.05
    # 创业板 300xxx
    if bare.startswith('300'):
        return 0.20
    # 科创板 688xxx
    if bare.startswith('688'):
        return 0.20
    # 北交所 8xxxxx / 4xxxxx
    if (bare.startswith('8') or bare.startswith('4')) and len(bare) == 6:
        return 0.30
    # 主板（沪深）默认
    return 0.10


def calc_commission(amount):
    """计算佣金（双边，最低 5 元）"""
    fee = round(amount * COMMISSION_RATE, 2)
    if fee < COMMISSION_MIN:
        fee = COMMISSION_MIN
    return fee


def calc_total_fee(amount, side='sell'):
    """计算卖出时总费用：佣金 + 印花税 + 过户费（买入无印花税）"""
    commission = calc_commission(amount)
    stamp_tax = round(amount * STAMP_TAX_RATE, 2) if side == 'sell' else 0
    transfer_fee = round(amount * TRANSFER_FEE_RATE, 2)
    return {
        'commission': commission,
        'stamp_tax': stamp_tax,
        'transfer_fee': transfer_fee,
        'total': round(commission + stamp_tax + transfer_fee, 2),
    }


def generate_buy_reason(analysis):
    """生成买入决策的详细分析报告"""
    d = analysis['dimensions']
    trend_note = ""
    if analysis.get('trend') in ('falling_fast', 'falling_2day'):
        trend_note = f"【注意】该股票评分趋势走坏（{analysis['trend']}），较昨日{analysis['trend_drop']:+}分），建议谨慎控制仓位。"
    policy_note = ""
    if analysis.get('is_hot_tech') and analysis.get('policy_score', 0) > 0:
        policy_note = f"时政分析：{analysis.get('policy_detail','')}。"
    hot_tag = "【科技股·专属10%仓位池】" if analysis.get('is_hot_tech') else ""
    return (
        f"{hot_tag}综合评分{analysis['total_score']}/100（{analysis['recommendation']}）。"
        f"估值{d['valuation']['score']}/25：{d['valuation']['detail']}。"
        f"产业{d['sector']['score']}/20：{d['sector']['detail']}。"
        f"资金{d['capital']['score']}/20：{d['capital']['detail']}。"
        f"基本面{d['fundamental']['score']}/20：{d['fundamental']['detail']}。"
        f"技术{d['technical']['score']}/15：{d['technical']['detail']}。"
        f"{policy_note}"
        f"{trend_note}"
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
    """
    将今日的评分保存到 score_history.json
    analyses: list of analysis results (from analyze_stock)
    """
    if today_str is None:
        today_str = date_cls.today().isoformat()
    for a in analyses:
        update_score_history(a['code'], today_str, a['total_score'])


if __name__ == '__main__':
    # 自测
    import json as json_lib
    with open('market_data.json', 'r', encoding='utf-8') as f:
        md = json_lib.load(f)

    print("=" * 70)
    print("多维度分析评分引擎 v2.2 — 观察列表全量评分")
    print("=" * 70)

    for code, mkt in md.items():
        result = analyze_stock(code, mkt)
        print(result['analysis_text'])
        print(f"  → 建议: {result['recommendation']} | 趋势: {result['trend']} ({result['trend_drop']:+}分)")
        if result['is_hot_tech']:
            print(f"  → 时政: {result['policy_score']}/20 — {result['policy_detail']}")
        print()
