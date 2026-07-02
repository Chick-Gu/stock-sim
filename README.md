# 📈 A股模拟炒股系统 v2.3

基于多维度分析评分的 A 股模拟炒股系统，自动化每日行情采集、智能选股、模拟交易、盘中预警和可视化报告生成。

> ⚠️ 本项目为**模拟炒股**，不涉及真实资金交易，不构成任何投资建议。投资有风险，决策需谨慎。

---

## 系统架构

```
┌─────────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│ daily_runner │───▶│ fetch_market │───▶│ trade_engine │───▶│  dashboard   │
│   主控调度    │    │   行情采集    │    │   交易引擎    │    │  HTML 仪表盘 │
└──────┬──────┘    └──────────────┘    └──────┬───────┘    └──────────────┘
       │                                       │
       ▼                                       ▼
┌─────────────┐                        ┌──────────────┐
│ fetch_news  │                        │ analysis     │
│  科技股资讯  │                        │   引擎(核心)  │
└─────────────┘                        └──────────────┘
                                              ▲
       ┌──────────────────────────────────────┘
       │
┌─────────────┐    ┌──────────────┐
│  intraday   │───▶│   validate   │
│   scanner   │    │    data      │
│  盘中扫描    │    │   数据校验    │
└─────────────┘    └──────────────┘
```

## 核心模块

| 文件 | 功能 | 说明 |
|------|------|------|
| [daily_runner.py](daily_runner.py) | 主控调度 | 每日自动化任务编排：行情采集 → 数据校验 → 资讯抓取 → 模拟交易 → 仪表盘生成 |
| [fetch_market.py](fetch_market.py) | 行情采集 | 调用 `westock-data` 采集 A 股实时行情（价格/PE/PB/涨跌幅/成交量等） |
| [analysis_engine.py](analysis_engine.py) | 分析引擎 | **核心模块** — 5+1 维度评分体系（估值/产业/资金/基本面/技术 + 时政） |
| [trade_engine.py](trade_engine.py) | 交易引擎 | 分析驱动的买卖决策，含 A 股实盘规则（T+1、涨跌停、佣金印花税） |
| [intraday_scanner.py](intraday_scanner.py) | 盘中扫描 | 盘中实时行情监控、评分突变预警、可选自动交易 |
| [fetch_news.py](fetch_news.py) | 资讯采集 | 科技股政策新闻抓取，支持 MCP 数据注入 + 种子数据兜底 |
| [generate_dashboard.py](generate_dashboard.py) | 仪表盘 | 生成自包含 HTML 可视化仪表盘（持仓/评分/净值走势/科技股专区） |
| [validate_data.py](validate_data.py) | 数据校验 | 行情数据质量检查（价格合理性/涨跌停/PE/PB/交叉验证） |

## 数据来源

本系统使用 **westock-data** 作为行情数据源，通过 Node.js 子进程调用：

```
westock-data → 返回 Markdown 表格 → Python 解析为 JSON
```

**采集字段**：股票代码、名称、当前价、涨跌幅、开盘价、最高价、最低价、成交量、PE(TTM)、PB

**采集范围**：
- 观察列表 + 当前持仓的全部股票
- 大盘指数：上证指数（000001）、沪深300（000300）
- 支持沪深主板、创业板、科创板、北交所

## 评分体系

### 5 维度综合评分（满分 100）

| 维度 | 满分 | 评分依据 |
|------|------|---------|
| 🧮 估值水位 | 25 | PE/PB 历史水位判断（科技股改用成长性模型：营收增速） |
| 🌊 产业趋势 | 20 | 行业景气度 + 政策催化（预设行业景气度表） |
| 💰 资金面 | 20 | 涨跌幅 + 量能，含追高风险扣分 |
| 📊 基本面 | 20 | 净利率 + 营收增速 + 护城河（预设基本面表） |
| 📈 技术面 | 15 | K 线形态（阳线/阴线）+ 收盘强度（最高/最低价位置） |

### 科技股专属：+时政分析维度（额外 20 分）

仅对 `hot_tech: true` 的科技股生效，基于 `news_cache.json` 中的新闻关键词匹配：

- **正面关键词**：补贴、扶持、国产替代、自主创新、算力枢纽、人工智能+、半导体产业基金、专精特新……
- **负面关键词**：制裁、实体清单、出口管制、技术封锁、补贴退坡、反垄断……

### 科技股独立评分模型

科技股（寒武纪、海光信息、中科曙光、北方华创、科大讯飞、机器人、紫光国微）采用独立评分逻辑：

- 估值维度：不看 PE 绝对值（科技股 PE 通常 50-300），改用**营收增速**评分
- 买入门槛：**45 分**（普通股 65 分）
- 政策利好时：门槛再降至 **40 分**
- 独立 **20% 仓位池**（不占用普通股票仓位）

## 交易规则

### 买入规则

```
普通股票：5维度评分 ≥ 动态买入线（60~65，随大盘涨跌调整）
科技股票：综合评分 ≥ 45（政策利好 ≥ 40）
仓位限制：普通最多 5 只，科技最多 3 只
单笔上限：总资产的 20%
现金门槛：普通 ¥20,000 / 科技 ¥5,000
涨跌停保护：涨停封板不买入
```

### 卖出规则

| 触发条件 | 阈值 |
|---------|------|
| 分析驱动卖出 | 评分 < 动态卖出线（38~42） |
| 趋势预警卖出 | 评分趋势走坏（单日跌≥10分或连续2日跌≥15分）→ 卖出线收紧至 50 |
| 止损 | 亏损 > 7% |
| 止盈 | 盈利 > 15% |
| 超时清仓 | 持有 > 20天 且评分 < 50 |

### 动态阈值

系统根据上证指数当日涨跌幅自动调整买入/卖出阈值：

| 大盘表现 | 买入线 | 卖出线 |
|---------|--------|--------|
| 涨 > 1.5% | 60 | 38 |
| 小涨 | 62 | 39 |
| 小跌 | 65 | 40 |
| 跌 > 1.5% | 65 | 42 |

### A 股实盘规则

- **T+1**：当天买入的股票，下一个交易日才能卖出
- **涨跌停**：主板 ±10%，创业板/科创板 ±20%，北交所 ±30%，ST ±5%
- **交易费用**：佣金万 2.5（最低 5 元）+ 印花税万 5（卖出单边）+ 过户费万分之 0.1

## 盘中扫描

`intraday_scanner.py` 支持盘中多次运行：

```bash
# 开盘后 30 分钟保存基线
python intraday_scanner.py --save-base

# 盘中多次对比基线，输出预警
python intraday_scanner.py --compare

# 对比基线 + 自动交易（14:50 尾盘推荐）
python intraday_scanner.py --compare --auto-trade
```

**预警规则**：
- 🔴 持仓评分单小时跌 ≥ 8 分 → 紧急减仓预警
- 🟡 持仓评分单小时跌 ≥ 5 分 → 关注预警
- 🟢 观察列表评分单小时涨 ≥ 8 分 → 买入机会
- 📈 价格单小时涨跌幅 ≥ 5% → 价格异动

## 输出产物

每次运行自动生成：

| 产物 | 路径 | 说明 |
|------|------|------|
| 日报 | `reports/YYYY-MM-DD.md` | Markdown 格式日报（评分排行、交易操作、持仓明细、账户总览） |
| HTML 仪表盘 | `reports/YYYY-MM-DD.html` | 自包含 HTML 可视化仪表盘（持仓卡片、净值走势图、科技股专区） |
| 分析数据 | `reports/YYYY-MM-DD_analysis.json` | 结构化分析结果（供仪表盘和历史回溯使用） |
| 盘中预警 | `reports/intraday_alert_YYYY-MM-DD.md` | 盘中评分突变预警报告 |
| 盘中交易 | `reports/intraday_txn_YYYY-MM-DD.md` | 盘中自动交易记录 |

## 快速开始

### 环境要求

- Python 3.10+
- Node.js 22+（用于 westock-data 行情采集）
- westock-data 行情插件

### 运行

```bash
# 每日自动化（推荐：收盘后运行）
python daily_runner.py

# 手动采集行情
python fetch_market.py portfolio.json market_data.json

# 手动执行交易引擎
python trade_engine.py portfolio.json market_data.json reports/

# 生成仪表盘
python generate_dashboard.py

# 数据校验
python validate_data.py market_data.json 5
```

### 自动化调度

系统设计为每日自动运行，建议调度时间：
- **15:35**（收盘后）— `daily_runner.py` 完整流程
- **09:30**（开盘后30分钟）— `intraday_scanner.py --save-base` 保存基线
- **10:30 / 13:30 / 14:50** — `intraday_scanner.py --compare [--auto-trade]` 盘中扫描

## 数据文件

| 文件 | 说明 |
|------|------|
| `portfolio.json` | 组合状态：持仓、现金、观察列表、交易历史、每日净值 |
| `market_data.json` | 最新行情数据缓存 |
| `news_cache.json` | 科技股新闻缓存（7 天滚动窗口） |
| `score_history.json` | 评分历史（30 天滚动窗口，用于趋势检测） |
| `analysis_data.json` | 深度分析数据（产业分析、估值定价、风险提示） |

## 项目结构

```
stock-sim/
├── daily_runner.py          # 主控调度
├── fetch_market.py          # 行情采集
├── fetch_news.py            # 资讯采集
├── analysis_engine.py       # 分析评分引擎（核心）
├── trade_engine.py          # 交易引擎
├── intraday_scanner.py      # 盘中扫描
├── generate_dashboard.py    # HTML 仪表盘生成
├── validate_data.py         # 数据校验
├── portfolio.json           # 组合状态
├── market_data.json         # 行情缓存
├── news_cache.json          # 新闻缓存
├── score_history.json       # 评分历史
├── analysis_data.json       # 深度分析数据
├── stock-analysis-guide.html    # 分析指南页
├── guide-detail-*.html          # 各维度详细指南
├── reports/                 # 输出目录
│   ├── YYYY-MM-DD.md        # 日报
│   ├── YYYY-MM-DD.html      # 仪表盘
│   ├── YYYY-MM-DD_analysis.json
│   ├── intraday_alert_*.md  # 盘中预警
│   └── intraday_txn_*.md    # 盘中交易
└── README.md
```

## License

MIT
