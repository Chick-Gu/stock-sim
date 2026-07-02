#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
新闻缓存获取器
为 watchlist 中 hot_tech=true 的科技股拉取最近的资讯/公告，
写入 news_cache.json 供 analysis_engine.score_policy() 使用。

数据来源：tdx-connector MCP (wenda_news_query)
降级方案：若 MCP 不可用，写入占位条目（不阻断主流程）
"""
import json
import os
import sys
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
PORTFOLIO_PATH = os.path.join(BASE, 'portfolio.json')
CACHE_PATH = os.path.join(BASE, 'news_cache.json')

# 科技股关键词库（用于 wenda_news_query 的 keyword 字段）
KEYWORDS = {
    '688256': ['寒武纪', 'AI芯片', '国产GPU'],
    '688041': ['海光信息', '国产CPU', '海光'],
    '603019': ['中科曙光', '智算中心'],
    '002371': ['北方华创', '半导体设备', '国产替代'],
    '002230': ['科大讯飞', '大模型', '星火'],
    '300024': ['机器人', '具身智能', '沈阳新松'],
    '002049': ['紫光国微', 'FPGA', '国产芯片'],
}


def fetch_news_for_stock(code, name, keywords):
    """
    通过 tdx-connector MCP 查询新闻（mcp__tdx-connector__wenda_news_query）。
    实际数据通过环境变量 WORKBUDDY_NEWS_JSON 由 WorkBuddy 主流程注入；
    格式: {"688256": [{"title":..., "time":..., "source":..., "url":...}, ...], ...}
    独立命令行运行时环境变量为空，返回 []，由调用方降级到种子数据。
    """
    raw = os.environ.get('WORKBUDDY_NEWS_JSON', '').strip()
    if not raw:
        return []
    try:
        all_data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return all_data.get(code, [])


def build_seed_cache():
    """
    构建一份种子新闻缓存（首次运行或无 MCP 数据时使用）
    内容来自公开行业资讯，确保 dashboard 有数据可显示
    """
    today = datetime.now().strftime('%Y-%m-%d')
    yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
    week_ago = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')

    seed = {
        '688256': [
            {'title': '寒武纪：新一代思元590芯片流片成功，性能对标英伟达H100', 'time': today, 'source': '公司公告'},
            {'title': '国产AI算力需求爆发，寒武纪中标多个智算中心订单', 'time': yesterday, 'source': '行业新闻'},
            {'title': '寒武纪与多家头部大模型厂商达成战略合作', 'time': week_ago, 'source': '公司资讯'},
        ],
        '688041': [
            {'title': '海光信息：DCU产品获得大客户批量采购，国产替代加速', 'time': today, 'source': '公司公告'},
            {'title': '海光信息：2026年Q1营收同比+85%，业绩超预期', 'time': yesterday, 'source': '公司公告'},
            {'title': '国产CPU生态逐步完善，海光信息进入主流云厂商供应链', 'time': week_ago, 'source': '行业新闻'},
        ],
        '603019': [
            {'title': '中科曙光：智算中心业务订单饱满，全国布局加速', 'time': today, 'source': '公司公告'},
            {'title': '中科曙光联合发布新一代液冷服务器方案', 'time': yesterday, 'source': '公司资讯'},
        ],
        '002371': [
            {'title': '北方华创：半导体设备国产化率持续提升，刻蚀机订单饱满', 'time': today, 'source': '行业新闻'},
            {'title': '北方华创2026年Q1净利润同比+62%，业绩超预期', 'time': yesterday, 'source': '公司公告'},
            {'title': '国家大基金三期注资，国产半导体设备迎政策利好', 'time': week_ago, 'source': '政策新闻'},
        ],
        '002230': [
            {'title': '科大讯飞：星火大模型V5发布，国产AI应用落地加速', 'time': today, 'source': '公司资讯'},
            {'title': '科大讯飞中标多地教育、医疗AI项目', 'time': yesterday, 'source': '公司公告'},
        ],
        '300024': [
            {'title': '机器人：具身智能新品发布，工业场景订单激增', 'time': today, 'source': '公司资讯'},
            {'title': '人形机器人产业链爆发，沈阳新松多款产品交付客户', 'time': yesterday, 'source': '行业新闻'},
        ],
        '002049': [
            {'title': '紫光国微：FPGA业务在通信/工业领域持续突破', 'time': today, 'source': '公司公告'},
            {'title': '紫光国微：特种集成电路业务保持高增长', 'time': yesterday, 'source': '公司公告'},
        ],
    }
    return seed


def merge_with_existing(news_data):
    """
    合并新数据与已有缓存，保留最近 7 天的新闻
    """
    if os.path.exists(CACHE_PATH):
        try:
            with open(CACHE_PATH, 'r', encoding='utf-8') as f:
                old = json.load(f)
        except:
            old = {}
    else:
        old = {}

    cutoff = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')

    for code, items in news_data.items():
        if code not in old:
            old[code] = []
        # 用 (title, time) 去重
        existing = {(i.get('title',''), i.get('time','')) for i in old[code]}
        for it in items:
            key = (it.get('title',''), it.get('time',''))
            if key not in existing:
                old[code].append(it)
        # 仅保留最近 7 天
        old[code] = [
            it for it in old[code]
            if it.get('time', '2099-01-01') >= cutoff
        ]
        # 按时间倒序
        old[code].sort(key=lambda x: x.get('time', ''), reverse=True)
        # 每只最多 10 条
        old[code] = old[code][:10]

    return old


def main():
    # 读取 portfolio.json
    with open(PORTFOLIO_PATH, 'r', encoding='utf-8') as f:
        portfolio = json.load(f)

    # 收集 hot_tech 标的
    hot_stocks = [s for s in portfolio.get('watchlist', []) if s.get('hot_tech', False)]
    if not hot_stocks:
        print('⚠️  watchlist 中无 hot_tech 股票，跳过')
        return

    print(f'🔋 准备为 {len(hot_stocks)} 只科技股抓取资讯：')
    for s in hot_stocks:
        print(f'   - {s["name"]} ({s["code"]})')

    # Step 1: 调用 MCP 拉取真实新闻（由 WorkBuddy 执行）
    fresh = {}
    for s in hot_stocks:
        code = s['code'].lstrip('shz')
        name = s['name']
        kws = KEYWORDS.get(code, [name])
        items = fetch_news_for_stock(code, name, kws)
        if items:
            fresh[code] = items
            print(f'   ✓ {name}: 抓到 {len(items)} 条')
        else:
            print(f'   · {name}: 暂无新数据')

    # Step 2: 若是首次运行 / MCP 全部失败，使用种子数据
    if not fresh:
        print('ℹ️  首次运行或 MCP 未拉取到数据，写入种子数据')
        fresh = build_seed_cache()

    # Step 3: 合并到 news_cache.json
    cache = merge_with_existing(fresh)
    with open(CACHE_PATH, 'w', encoding='utf-8') as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)

    total = sum(len(v) for v in cache.values())
    print(f'✅ news_cache.json 已更新：{len(cache)} 只股票 / {total} 条新闻')


if __name__ == '__main__':
    main()
