#!/usr/bin/env python3
"""
行情采集脚本 v1.0
从 westock-data 读取真实行情，输出 market_data.json 供交易引擎使用
运行: python fetch_market.py <portfolio.json> <output_market.json>
"""

import json
import subprocess
import sys
import re
from datetime import date
from pathlib import Path

WESTOCK_JS = r"C:\Users\工作\.workbuddy\plugins\marketplaces\experts\plugins\stock-partner-team\skills\westock-data\scripts\index.js"
NODE_BIN   = r"C:\Users\工作\.workbuddy\binaries\node\versions\22.22.2\node.exe"


def query_quotes(codes):
    """批量查询行情，返回 {code: {price, change_pct, name}} 字典"""
    joined = ",".join(codes)
    cmd    = [NODE_BIN, WESTOCK_JS, "quote", joined]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        out = result.stdout
    except Exception as e:
        print(f"  [WARN] 行情查询失败: {e}")
        return {}

    # 解析 Markdown 表格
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
                # strip prefix (sh/sz/bj) for internal storage
                code_key = raw_code.lstrip("shzb")
                # use raw_code as key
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
            except Exception as ex:
                print(f"  [WARN] 解析行 {cells[:3]} 失败: {ex}")
    return market


def main():
    if len(sys.argv) < 3:
        print("用法: python fetch_market.py <portfolio.json> <output_market.json>")
        sys.exit(1)

    portfolio_path = sys.argv[1]
    output_path    = sys.argv[2]

    with open(portfolio_path, 'r', encoding='utf-8') as f:
        portfolio = json.load(f)

    # 合并观察列表和当前持仓
    watchcodes  = [s["code"] for s in portfolio.get("watchlist", [])]
    holdcodes   = list(portfolio.get("holdings", {}).keys())
    all_codes_6 = list(set(watchcodes + holdcodes))

    # 同时采集大盘指数（用于动态阈值计算）
    index_codes = ['000001', '000300']  # 上证指数、沪深300
    all_codes_6 = list(set(all_codes_6 + index_codes))

    # 加市场前缀
    # 指数代码特殊处理：000001=上证指数, 000300=沪深300, 000016=上证50, 000905=中证500 等
    INDEX_CODES = {'000001', '000300', '000016', '000905', '000852', '399001', '399006', '399005'}
    def add_prefix(code):
        if code.startswith(("sh", "sz", "bj", "hk", "us")):
            return code
        if code in INDEX_CODES:
            # 上证系列指数用 sh，深证系列用 sz
            if code.startswith("399"):
                return f"sz{code}"
            return f"sh{code}"
        if code.startswith("6"):
            return f"sh{code}"
        if code.startswith(("0", "3")):
            return f"sz{code}"
        if code.startswith(("4", "8")):
            return f"bj{code}"
        return f"sh{code}"

    all_codes = [add_prefix(c) for c in all_codes_6]
    print(f"[采集] 采集 {len(all_codes)} 只股票行情...")

    # 分批查询（每批10只）
    market = {}
    batch_size = 10
    for i in range(0, len(all_codes), batch_size):
        batch = all_codes[i:i+batch_size]
        print(f"  批次 {i//batch_size+1}: {','.join(batch)}")
        m = query_quotes(batch)
        market.update(m)

    # 同时保存带前缀和裸码两份 key，避免下游 trade_engine 在裸码/带前缀之间反复查找
    market_compat = dict(market)
    for k, v in list(market.items()):
        for pfx in ("sh", "sz", "bj"):
            if k.startswith(pfx):
                bare = k[2:]
                if bare not in market_compat:
                    market_compat[bare] = v
                break

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(market_compat, f, ensure_ascii=False, indent=2)

    print(f"[采集] 完成，已保存到 {output_path}，共 {len(market_compat)} 条（含裸码兼容key）")
    return market_compat


if __name__ == "__main__":
    main()
