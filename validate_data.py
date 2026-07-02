#!/usr/bin/env python3
"""
A股模拟炒股 · 数据校验脚本 v1.0
=================================
每日采集行情后自动运行，检查数据质量：
  1. 价格合理性（非零、非负、在涨跌停范围内）
  2. PE/PB 合理性（非极端异常值）
  3. 数据完整性（必填字段不缺失）
  4. 数据新鲜度（日期是否为今天）
  5. 交叉验证（抽查 N 只与 westock-data 实时对比）

用法: python validate_data.py [market_data.json] [抽查数量]
"""

import json
import os
import sys
import subprocess
from datetime import date, datetime

NODE_BIN   = r"C:\Users\工作\.workbuddy\binaries\node\versions\22.22.2\node.exe"
WESTOCK_JS = r"C:\Users\工作\.workbuddy\plugins\marketplaces\experts\plugins\stock-partner-team\skills\westock-data\scripts\index.js"

# 涨跌停板（主板10%，创业板/科创板20%）
def get_price_limit(code):
    bare = code
    for pfx in ('sh', 'sz', 'bj'):
        if bare.startswith(pfx):
            bare = bare[2:]
            break
    if bare.startswith('300') or bare.startswith('688'):
        return 0.20  # 创业板/科创板 20%
    if bare.startswith('8') or bare.startswith('4'):
        return 0.30  # 北交所 30%
    return 0.10  # 主板 10%


def validate_entry(code, mkt, today_str):
    """校验单条行情数据，返回 (通过?, 问题列表)"""
    issues = []
    name = mkt.get('name', '?')
    price = mkt.get('price', 0)
    pe = mkt.get('pe_ratio', 0)
    pb = mkt.get('pb_ratio', 0)
    chg = mkt.get('change_pct', 0)
    dt = mkt.get('date', '')
    open_p = mkt.get('open', 0)
    high = mkt.get('high', 0)
    low = mkt.get('low', 0)

    # 1. 价格合理性
    if price <= 0:
        issues.append(f"❌ 价格异常: ¥{price}（非正数）")
    if price > 10000:
        issues.append(f"⚠️ 价格极高: ¥{price}（需人工确认）")
    if open_p > 0 and high > 0 and low > 0:
        if not (low <= price <= high):
            issues.append(f"⚠️ 收盘价{price}不在[最低{low}, 最高{high}]区间内")
        if not (low <= open_p <= high):
            issues.append(f"⚠️ 开盘价{open_p}不在[最低{low}, 最高{high}]区间内")

    # 2. 涨跌幅合理性
    limit = get_price_limit(code)
    if abs(chg) > limit * 100 + 1:  # +1 容错
        issues.append(f"❌ 涨跌幅异常: {chg}%（超涨跌停板 ±{limit*100:.0f}%）")

    # 3. PE/PB 合理性
    if pe < 0:
        issues.append(f"ℹ️ PE 为负 ({pe})，公司亏损，估值维度将评 0 分")
    elif pe > 500:
        issues.append(f"⚠️ PE 极高 ({pe})，可能数据异常或强周期股")
    if pb < 0:
        issues.append(f"❌ PB 为负 ({pb})，数据异常")
    elif pb > 20:
        issues.append(f"⚠️ PB 极高 ({pb})，需人工确认")

    # 4. 数据完整性
    required_fields = ['price', 'change_pct', 'name', 'pe_ratio', 'pb_ratio']
    for field in required_fields:
        if field not in mkt:
            issues.append(f"❌ 缺失字段: {field}")

    # 5. 数据新鲜度
    if dt and dt != today_str:
        issues.append(f"⚠️ 数据日期 {dt} 不是今天 ({today_str})，可能使用了缓存数据")

    return len(issues) == 0, issues


def cross_validate(market_data, sample_codes):
    """交叉验证：抽查几只股票与 westock-data 实时对比"""
    results = []
    if not sample_codes:
        return results

    joined = ",".join(sample_codes)
    cmd = [NODE_BIN, WESTOCK_JS, "quote", joined]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        out = result.stdout
    except Exception as e:
        print(f"  [WARN] 交叉验证查询失败: {e}")
        return results

    # 解析实时数据
    live_data = {}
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
            code = d.get("code", "")
            try:
                live_data[code] = {
                    "price": float(d.get("price", 0)),
                    "change_pct": float(d.get("change_percent", 0)),
                    "pe_ratio": float(d.get("pe_ratio", 0)),
                    "pb_ratio": float(d.get("pb_ratio", 0)),
                }
            except:
                pass

    # 对比
    for code in sample_codes:
        stored = market_data.get(code)
        live = live_data.get(code)
        if not stored or not live:
            results.append((code, "⚠️", "无法获取数据对比"))
            continue

        diffs = []
        if abs(stored.get('price', 0) - live['price']) > 0.01:
            diffs.append(f"价格: 存储¥{stored['price']} vs 实时¥{live['price']}")
        if abs(stored.get('change_pct', 0) - live['change_pct']) > 0.05:
            diffs.append(f"涨跌幅: 存储{stored['change_pct']}% vs 实时{live['change_pct']}%")
        if abs(stored.get('pe_ratio', 0) - live['pe_ratio']) > 0.5:
            diffs.append(f"PE: 存储{stored['pe_ratio']} vs 实时{live['pe_ratio']}")

        if diffs:
            results.append((code, "❌", " | ".join(diffs)))
        else:
            results.append((code, "✅", f"价格¥{live['price']} 涨跌{live['change_pct']}% PE{live['pe_ratio']} 全部一致"))

    return results


def main():
    data_file = sys.argv[1] if len(sys.argv) > 1 else "market_data.json"
    sample_n = int(sys.argv[2]) if len(sys.argv) > 2 else 5

    with open(data_file, 'r', encoding='utf-8') as f:
        market_data = json.load(f)

    today_str = date.today().isoformat()
    print("=" * 60)
    print(f"🔍 数据校验报告 — {today_str}")
    print(f"   数据文件: {data_file}")
    print(f"   股票数量: {len(market_data)}")
    print("=" * 60)

    # ── Phase 1: 逐条校验 ──
    print("\n📊 Phase 1: 逐条数据校验")
    print("-" * 60)
    all_pass = True
    warning_count = 0
    error_count = 0

    for code, mkt in market_data.items():
        ok, issues = validate_entry(code, mkt, today_str)
        name = mkt.get('name', '?')
        price = mkt.get('price', 0)
        if not ok:
            all_pass = False
            for issue in issues:
                print(f"  {code} {name} ¥{price}: {issue}")
                if issue.startswith("❌"):
                    error_count += 1
                elif issue.startswith("⚠️"):
                    warning_count += 1

    if all_pass:
        print("  ✅ 全部通过，无异常")
    print(f"\n  汇总: {error_count} 个错误, {warning_count} 个警告")

    # ── Phase 2: 交叉验证 ──
    print(f"\n📊 Phase 2: 交叉验证（抽查 {sample_n} 只 vs westock-data 实时）")
    print("-" * 60)
    codes = list(market_data.keys())[:sample_n]
    results = cross_validate(market_data, codes)
    for code, status, msg in results:
        name = market_data.get(code, {}).get('name', '?')
        print(f"  {status} {code} {name}: {msg}")

    # ── Phase 3: 结论 ──
    print("\n" + "=" * 60)
    if error_count == 0:
        print("✅ 数据校验通过，可以安全用于交易")
    else:
        print(f"❌ 发现 {error_count} 个严重错误，建议修复后再交易")
    if warning_count > 0:
        print(f"⚠️ {warning_count} 个警告，请留意但不影响交易")
    print("=" * 60)

    return 0 if error_count == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
