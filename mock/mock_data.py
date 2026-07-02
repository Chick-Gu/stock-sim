#!/usr/bin/env python3
"""
A股模拟炒股 · 模拟数据生成器
==============================
生成 portfolio.json / market_data.json / news_cache.json 用于测试和演示。
不依赖外部 API，可离线运行。

用法: python -m mock.mock_data
"""

import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

_project_root = Path(__file__).parent.parent.resolve()
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from config.settings import (
    PROJECT_ROOT, RUNTIME_DIR, SECTOR_SCORES, FUNDAMENTAL_SCORES,
    HOT_TECH_CODES, HOT_TECH_NAMES,
    PORTFOLIO_PATH, MARKET_DATA_PATH, NEWS_CACHE_PATH,
)


# ═══════════════════════════════════════════
#  观察列表定义
# ═══════════════════════════════════════════

WATCHLIST = [
    # 医药
    {"code": "603259", "name": "药明康德", "sector": "CXO"},
    {"code": "600276", "name": "恒瑞医药", "sector": "创新药"},
    # 半导体
    {"code": "688981", "name": "中芯国际", "sector": "半导体代工"},
    # 热门科技股
    {"code": "688256", "name": "寒武纪",   "sector": "AI芯片",   "hot_tech": True},
    {"code": "688041", "name": "海光信息", "sector": "国产CPU",  "hot_tech": True},
    {"code": "603019", "name": "中科曙光", "sector": "算力基础设施", "hot_tech": True},
    {"code": "002371", "name": "北方华创", "sector": "半导体设备", "hot_tech": True},
    {"code": "002230", "name": "科大讯飞", "sector": "AI应用",   "hot_tech": True},
    {"code": "300024", "name": "机器人",   "sector": "机器人/AI", "hot_tech": True},
    {"code": "002049", "name": "紫光国微", "sector": "IC设计",   "hot_tech": True},
    # 新能源
    {"code": "300750", "name": "宁德时代", "sector": "动力电池"},
    {"code": "002594", "name": "比亚迪",   "sector": "新能源汽车"},
    # 消费
    {"code": "600519", "name": "贵州茅台", "sector": "高端白酒"},
    {"code": "000651", "name": "格力电器", "sector": "家电"},
    {"code": "000333", "name": "美的集团", "sector": "家电"},
    # 金融
    {"code": "600036", "name": "招商银行", "sector": "银行"},
    {"code": "601318", "name": "中国平安", "sector": "保险"},
    {"code": "600030", "name": "中信证券", "sector": "券商"},
    {"code": "300059", "name": "东方财富", "sector": "互联网金融"},
    # 公用事业
    {"code": "600900", "name": "长江电力", "sector": "水电"},
    # 周期
    {"code": "600031", "name": "三一重工", "sector": "工程机械"},
    # 地产
    {"code": "000002", "name": "万科A",   "sector": "房地产"},
]


# ═══════════════════════════════════════════
#  模拟行情基准价（基于真实股价范围）
# ═══════════════════════════════════════════

PRICE_BASE = {
    "603259": 118.0,   # 药明康德
    "600276": 48.0,    # 恒瑞医药
    "688981": 52.0,    # 中芯国际
    "688256": 1450.0,  # 寒武纪
    "688041": 335.0,   # 海光信息
    "603019": 95.0,    # 中科曙光
    "002371": 320.0,   # 北方华创
    "002230": 41.0,    # 科大讯飞
    "300024": 18.0,    # 机器人
    "002049": 84.0,    # 紫光国微
    "300750": 185.0,   # 宁德时代
    "002594": 265.0,   # 比亚迪
    "600519": 1520.0,  # 贵州茅台
    "000651": 38.0,    # 格力电器
    "000333": 62.0,    # 美的集团
    "600036": 38.0,    # 招商银行
    "601318": 52.0,    # 中国平安
    "600030": 29.0,    # 中信证券
    "300059": 16.0,    # 东方财富
    "600900": 28.0,    # 长江电力
    "600031": 18.0,    # 三一重工
    "000002": 8.5,     # 万科A
}

PE_BASE = {
    "603259": 25.0, "600276": 45.0, "688981": 240.0,
    "688256": 280.0, "688041": 85.0, "603019": 65.0,
    "002371": 55.0, "002230": 120.0, "300024": 180.0,
    "002049": 42.0, "300750": 22.0, "002594": 35.0,
    "600519": 28.0, "000651": 7.0, "000333": 12.0,
    "600036": 6.5, "601318": 8.0, "600030": 18.0,
    "300059": 25.0, "600900": 16.0, "600031": 14.0,
    "000002": -5.0,
}

PB_BASE = {
    "603259": 4.5, "600276": 6.0, "688981": 3.2,
    "688256": 28.0, "688041": 12.0, "603019": 5.5,
    "002371": 8.0, "002230": 5.0, "300024": 3.5,
    "002049": 6.0, "300750": 4.0, "002594": 5.5,
    "600519": 9.0, "000651": 1.4, "000333": 2.8,
    "600036": 0.9, "601318": 1.0, "600030": 1.2,
    "300059": 3.5, "600900": 2.0, "600031": 1.8,
    "000002": 0.6,
}


def _add_prefix(code):
    """为裸代码添加市场前缀"""
    if code.startswith("6"):
        return f"sh{code}"
    if code.startswith(("0", "3")):
        return f"sz{code}"
    if code.startswith(("4", "8")):
        return f"bj{code}"
    return f"sh{code}"


def generate_market_data():
    """生成模拟行情数据"""
    market = {}
    today = date.today().isoformat()

    for stock in WATCHLIST:
        code = stock["code"]
        name = stock["name"]
        base_price = PRICE_BASE.get(code, 50.0)
        base_pe = PE_BASE.get(code, 20.0)
        base_pb = PB_BASE.get(code, 2.0)

        # 随机波动 ±3%
        change_pct = random.uniform(-3.0, 3.0)
        price = round(base_price * (1 + change_pct / 100), 2)

        # OHLC
        open_price = round(base_price * (1 + random.uniform(-1, 1) / 100), 2)
        high = round(max(price, open_price) * (1 + random.uniform(0, 1.5) / 100), 2)
        low = round(min(price, open_price) * (1 - random.uniform(0, 1.5) / 100), 2)

        # PE/PB 随价格变化
        pe = round(base_pe * (base_price / price), 1) if base_pe > 0 else base_pe
        pb = round(base_pb * (base_price / price), 2) if base_pb > 0 else base_pb

        # 成交量
        volume = random.randint(50000, 500000) * 100

        prefixed = _add_prefix(code)
        entry = {
            "code": prefixed,
            "name": name,
            "price": price,
            "change_pct": round(change_pct, 2),
            "open": open_price,
            "high": high,
            "low": low,
            "volume": volume,
            "pe_ratio": pe,
            "pb_ratio": pb,
            "date": today,
        }
        market[prefixed] = entry
        # 同时保存裸码 key
        market[code] = entry

    # 添加大盘指数
    for idx_code, idx_name in [("000001", "上证指数"), ("000300", "沪深300")]:
        change = random.uniform(-2.0, 2.0)
        base_val = 3200.0 if idx_code == "000001" else 3800.0
        price = round(base_val * (1 + change / 100), 2)
        prefixed = f"sh{idx_code}"
        entry = {
            "code": prefixed,
            "name": idx_name,
            "price": price,
            "change_pct": round(change, 2),
            "open": round(base_val * (1 + random.uniform(-0.5, 0.5) / 100), 2),
            "high": round(price * 1.005, 2),
            "low": round(price * 0.995, 2),
            "volume": random.randint(200000000, 400000000),
            "pe_ratio": 0,
            "pb_ratio": 0,
            "date": today,
        }
        market[prefixed] = entry
        market[idx_code] = entry

    return market


def generate_news_cache():
    """生成模拟科技股新闻"""
    today = date.today()
    news = {}

    # 正面新闻模板
    positive_templates = [
        "{name}：新一代芯片流片成功，性能大幅提升",
        "国产替代加速，{name}中标多个智算中心订单",
        "{name}与头部大模型厂商达成战略合作",
        "{name}：2026年Q1营收同比大增，业绩超预期",
        "国家大基金三期注资，{name}直接受益",
        "{name}：专精特新企业，获政策扶持加码",
    ]

    # 负面新闻模板
    negative_templates = [
        "美国扩大实体清单，{name}面临供应链风险",
        "半导体出口管制升级，{name}部分设备受限",
    ]

    # 中性新闻模板
    neutral_templates = [
        "{name}：例行公告，无重大事项",
        "机构调研{name}，关注下半年订单情况",
    ]

    for code in HOT_TECH_CODES:
        name = HOT_TECH_NAMES.get(code, "未知")
        items = []

        # 生成 3-5 条新闻
        n = random.randint(3, 5)
        for i in range(n):
            r = random.random()
            if r < 0.5:
                title = random.choice(positive_templates).format(name=name)
                pol = "pos"
            elif r < 0.7:
                title = random.choice(negative_templates).format(name=name)
                pol = "neg"
            else:
                title = random.choice(neutral_templates).format(name=name)
                pol = "neu"

            days_ago = random.randint(0, 5)
            news_date = (today - timedelta(days=days_ago)).strftime("%Y-%m-%d")

            items.append({
                "title": title,
                "time": news_date,
                "source": random.choice(["公司公告", "行业新闻", "券商研报", "财经媒体"]),
                "polarity": pol,
            })

        news[code] = items

    return news


def generate_portfolio(market_data):
    """生成初始 portfolio.json"""
    today = date.today().isoformat()

    # 选择 3 只股票作为初始持仓
    initial_holdings = [
        ("000651", "格力电器", 500, 37.11),
        ("603259", "药明康德", 100, 115.40),
        ("600900", "长江电力", 300, 27.80),
    ]

    holdings = {}
    transactions = []
    total_cost = 0

    for code, name, shares, cost in initial_holdings:
        prefixed = _add_prefix(code)
        holdings[prefixed] = {
            "name": name,
            "shares": shares,
            "avg_cost": cost,
            "buy_date": (date.today() - timedelta(days=random.randint(1, 7))).strftime("%Y-%m-%d"),
            "is_hot_tech": code in HOT_TECH_CODES,
        }
        amount = round(shares * cost, 2)
        total_cost += amount
        transactions.append({
            "date": (date.today() - timedelta(days=random.randint(1, 7))).strftime("%Y-%m-%d"),
            "type": "买入",
            "code": prefixed,
            "name": name,
            "shares": shares,
            "price": cost,
            "amount": amount,
            "net_amount": amount,
            "fee": {"commission": 5.0, "stamp_tax": 0, "transfer_fee": 0.01, "total": 5.01},
            "pnl": 0,
            "reason": f"模拟初始建仓 — {name}",
            "trigger": "init",
            "analysis": {},
            "score": 65,
        })

    initial_capital = 100000
    cash = round(initial_capital - total_cost - 20, 2)  # 扣除交易费用

    portfolio = {
        "initialized": True,
        "start_date": (date.today() - timedelta(days=7)).strftime("%Y-%m-%d"),
        "initial_capital": initial_capital,
        "cash": cash,
        "holdings": holdings,
        "transactions": transactions,
        "trade_history": transactions.copy(),
        "daily_nav": [
            {
                "date": (date.today() - timedelta(days=i)).strftime("%Y-%m-%d"),
                "total_assets": round(initial_capital * (1 + random.uniform(-0.02, 0.03)), 2),
                "cash": cash,
                "holdings_value": round(total_cost * (1 + random.uniform(-0.02, 0.03)), 2),
                "cumulative_return": round(random.uniform(-2, 3), 2),
            }
            for i in range(7, 0, -1)
        ],
        "watchlist": WATCHLIST,
    }

    return portfolio


def main():
    print("=" * 50)
    print("🎲 A股模拟炒股 · 模拟数据生成器")
    print("=" * 50)

    # 确保 runtime 目录存在
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

    # 生成行情数据
    print("\n📊 生成模拟行情数据...")
    market = generate_market_data()
    with open(MARKET_DATA_PATH, 'w', encoding='utf-8') as f:
        json.dump(market, f, ensure_ascii=False, indent=2)
    print(f"   ✅ {len(WATCHLIST)} 只股票 + 2 只指数 → {MARKET_DATA_PATH.name}")

    # 生成新闻缓存
    print("\n📰 生成模拟科技股新闻...")
    news = generate_news_cache()
    with open(NEWS_CACHE_PATH, 'w', encoding='utf-8') as f:
        json.dump(news, f, ensure_ascii=False, indent=2)
    total_news = sum(len(v) for v in news.values())
    print(f"   ✅ {len(news)} 只科技股 / {total_news} 条新闻 → {NEWS_CACHE_PATH.name}")

    # 生成组合数据
    print("\n💼 生成模拟组合数据...")
    portfolio = generate_portfolio(market)
    with open(PORTFOLIO_PATH, 'w', encoding='utf-8') as f:
        json.dump(portfolio, f, ensure_ascii=False, indent=2)
    print(f"   ✅ 初始资金 ¥{portfolio['initial_capital']:,.0f}，{len(portfolio['holdings'])} 只持仓 → {PORTFOLIO_PATH.name}")

    print("\n" + "=" * 50)
    print("✅ 模拟数据生成完成！")
    print(f"   行情: {MARKET_DATA_PATH}")
    print(f"   新闻: {NEWS_CACHE_PATH}")
    print(f"   组合: {PORTFOLIO_PATH}")
    print("=" * 50)

    return portfolio, market, news


if __name__ == '__main__':
    main()
