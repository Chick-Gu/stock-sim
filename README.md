# 📈 A股模拟炒股系统 v3.0

基于多维度分析评分的 A 股模拟炒股系统，自动化每日行情采集、智能选股、模拟交易、盘中预警和可视化报告生成。

> ⚠️ 本项目为**模拟炒股**，不涉及真实资金交易，不构成任何投资建议。投资有风险，决策需谨慎。

---

## 一键运行

```bash
# 生成模拟数据 + 运行分析 + 生成仪表盘 + 自动打开浏览器
python run.py

# 仅生成模拟数据
python run.py --mock

# 运行但不打开浏览器
python run.py --no-open

# 使用已有真实数据运行
python run.py --real
```

## 系统架构

```
run.py (一键入口)
  ├── mock/mock_data.py        → 生成模拟数据
  ├── core/analysis_engine.py  → 5+1 维度评分
  ├── core/trade_engine.py     → 买卖决策执行
  └── dashboard/generate.py    → HTML 仪表盘

orchestrator/daily_runner.py (每日自动化)
  ├── data/fetch_market.py     → 行情采集 (westock-data)
  ├── data/fetch_news.py       → 科技股资讯
  ├── data/validate_data.py    → 数据校验
  ├── core/trade_engine.py     → 模拟交易
  └── dashboard/generate.py    → 仪表盘

orchestrator/intraday_scanner.py (盘中扫描)
  └── core/analysis_engine.py  → 实时评分对比
```

## 目录结构

```
stock-sim/
├── run.py                     # 一键运行入口
├── config/
│   └── settings.py            # 全局配置（常量、阈值、费率、路径）
├── core/
│   ├── analysis_engine.py     # 分析评分引擎（核心算法）
│   └── trade_engine.py        # 交易引擎（买卖决策）
├── data/
│   ├── fetch_market.py        # 行情采集（westock-data）
│   ├── fetch_news.py          # 科技股资讯采集
│   └── validate_data.py       # 数据校验
├── dashboard/
│   └── generate.py            # HTML 仪表盘生成
├── orchestrator/
│   ├── daily_runner.py        # 每日自动化主控
│   └── intraday_scanner.py    # 盘中扫描预警
├── mock/
│   └── mock_data.py           # 模拟数据生成器
├── reports/                   # 生成的报告（gitignore）
├── stock-analysis-guide.html  # 分析指南
├── guide-detail-*.html        # 各维度详细指南
└── README.md
```

## 评分体系（v3.0 优化）

### 5 维度综合评分（满分 100）

| 维度 | 满分 | 评分依据 |
|------|------|---------|
| 🧮 估值水位 | 25 | PE/PB + PEG 修正（科技股改用成长性模型） |
| 🌊 产业趋势 | 20 | 行业景气度 + 政策催化（预设表） |
| 💰 资金面 | 20 | 涨跌幅 + 量能，含追高风险扣分 |
| 📊 基本面 | 20 | 净利率 + 营收增速 + 护城河（预设表） |
| 📈 技术面 | 15 | K 线形态 + 收盘强度 |

### v3.0 算法优化

**估值评分修复**：
- 修复 PB>8 分支不可达 bug（调整判断顺序）
- 新增 PEG 修正：PEG<1 加分，PEG>2 扣分
- 科技股底分从 8 降至 5，PE>300 开始扣分

**时政分析优化**（核心改进）：
- **短语精确匹配**：从单字子串改为短语匹配（"补贴加码" vs "补贴退坡"）
- **否定前缀检测**：关键词前出现否定词（退坡/取消/缩减等）时反转极性
- **时效性衰减**：7 天前的新闻权重减半，避免过期信息影响评分
- **加权评分**：基于新闻新鲜度加权计算正面/负面得分

### 科技股专属模型

科技股（寒武纪、海光信息、中科曙光、北方华创、科大讯飞、机器人、紫光国微）：
- 估值维度：不看 PE 绝对值，改用**营收增速**评分
- 买入门槛：**45 分**（普通股 65 分），政策利好时降至 **40 分**
- 独立 **20% 仓位池**，最多持有 3 只

## 交易规则

### 买入规则

```
普通股票：5维度评分 ≥ 动态买入线（60~65，随大盘涨跌调整）
科技股票：综合评分 ≥ 45（政策利好 ≥ 40）
仓位限制：普通最多 5 只，科技最多 3 只
单笔上限：总资产的 20%
涨跌停保护：涨停封板不买入
```

### 卖出规则

| 触发条件 | 阈值 |
|---------|------|
| 分析驱动卖出 | 评分 < 动态卖出线（38~42） |
| 趋势预警卖出 | 评分趋势走坏 → 卖出线收紧至 50 |
| 止损 | 亏损 > 7% |
| 止盈 | 盈利 > 15% |
| 超时清仓 | 持有 > 20天 且评分 < 50 |

### A 股实盘规则

- **T+1**：当天买入，下一交易日才能卖出
- **涨跌停**：主板 ±10%，创业板/科创板 ±20%，北交所 ±30%，ST ±5%
- **交易费用**：佣金万 2.5（最低 5 元）+ 印花税万 5（卖出单边）+ 过户费万分之 0.1

## 盘中扫描

```bash
# 开盘后 30 分钟保存基线
python -m orchestrator.intraday_scanner --save-base

# 盘中多次对比基线，输出预警
python -m orchestrator.intraday_scanner --compare

# 对比基线 + 自动交易（14:50 尾盘推荐）
python -m orchestrator.intraday_scanner --compare --auto-trade
```

**预警规则**：
- 🔴 持仓评分单小时跌 ≥ 8 分 → 紧急减仓预警
- 🟡 持仓评分单小时跌 ≥ 5 分 → 关注预警
- 🟢 观察列表评分单小时涨 ≥ 8 分 → 买入机会
- 📈 价格单小时涨跌幅 ≥ 5% → 价格异动

## 每日自动化

```bash
# 收盘后运行完整流程
python -m orchestrator.daily_runner
```

执行流程：行情采集 → 数据校验 → 资讯抓取 → 模拟交易 → 仪表盘生成

## 数据来源

- **行情**：westock-data（Node.js 插件），采集价格/PE/PB/涨跌幅/成交量
- **资讯**：tdx-connector MCP + 种子数据兜底
- **覆盖**：沪深主板、创业板、科创板、北交所 + 上证指数/沪深300

## 环境要求

- Python 3.10+
- Node.js 22+（仅真实行情采集需要）
- westock-data 行情插件（仅真实行情采集需要）

## License

MIT
