# -*- coding: utf-8 -*-
"""评分逻辑 V10：价格位置 / 波动 / 流动性 / 基本面 / 长期趋势 / 趋势下跌风险 / 回撤风险，七维加权 → 总分、等级、动作。

V2 相对 V1 的变化（2026-11，经全市场 5583 只离线回测验证）：
- 波动性输入由「近 1 年振幅」改为「近 3 个自然年振幅中位数」，避免单一年份异常误判
  （回测案例：平安银行近 1 年 23.72% 被打 20 分，3 年中位 60.52% 应得 100 分档）；
- 新增第五维「长期位置与趋势」(long_term, 15%)：多年偏离位置分 × 中枢趋势门控系数，
  年度高点连续下移且中枢比 <0.9 时双确认封顶，识别下降趋势中的「伪低估」
  （回测案例：汤姆猫 A/做T → B/波段，学大教育 B → C）；
- 新增风险护栏：ST/退市名称股、报价日滞后于数据日的停牌股，动作一律封顶「观察」。
上市不足 3 年的新股按可得年份计算；仅 1 年有效中枢时 LT 给中性 60，不伪造趋势。

V3 相对 V2 的变化（2026-11，全市场 5583 只离线回测：触发 343 只、0 误伤）：
- 新增输入 rec.price_pct_5y：现价在近 5 年 (high+low)/2 价格带中的历史分位，
  由 enricher/calculator 在数据生成端统一计算；自然年不足 3 年为 None，不伪造；
- 主护栏 high_pct_loss：分位 >70% 且 TTM 净利（net_profit_ttm_yi）为负，
  动作封顶「观察」——爆炒抬高中枢后仍处历史高位的亏损股（案例：利欧股份 做T→观察）；
- 兜底护栏 loss_no_hist：分位不可得且 TTM 亏损，同样封顶「观察」（次新亏损股）；
- 分位 ≤70% 的深跌亏损股不触发（案例：汤姆猫 38.4% 分位保持波段）；
  TTM 盈利股无论分位多高都不触发（案例：小商品城/浦发银行）。
两条护栏与既有护栏一致，只压动作、不改总分与等级，flag 追加进 risk_flags。

V4 相对 V3 的变化（2026-11，全市场 5583 只离线回测：三重确认 104 只、数据不足不伪造）：
- 新增第六维「趋势下跌风险」(trend_risk, 12%)：均线结构 35% + 中期暴跌 35% + 中枢回归 30%，
  识别「均线空头 + 中期暴跌 + 中枢回归」的下落飞刀，弥补价格位置维把深跌当低估的盲区
  （回测案例：工业富联/聚辰股份 A/做T 被降级；汤姆猫均线翻多 tr=74.7 不误伤）；
- 权重由五维调整为六维：价格 16%/波动 22%/流动性 22%/基本面 14%/LT 14%/趋势风险 12%；
- 三重确认护栏 trend_decline：均线全空头且 chg_60<=-25% 且中枢深度回归，动作封顶「观察」，
  只压动作不改分；次新股 ma60/中期跌幅缺失时对应子分给中性 60，不伪造趋势。

V5 相对 V4 的变化（2026-11，全市场 5583 只离线回测）：波动性与长期趋势的观察窗口由近 3 年
扩展到近 10 个自然年，与数据端已落地的 10 年逐年振幅/中枢口径对齐。
- 波动性：近 10 个自然年振幅的中位数（有效年份不足 2 个回退当年振幅），熨平单一年份异常
  （回测：626 只波动分变化，477 只上调/149 只下调；贵州茅台 40→80）；
- 长期趋势 LT：有效年数 n 扩到 10，年序权重线性递减（年序 k 权重 (n-k+1)/Σ，近 3 年合计约
  一半权重），中枢比改为当年中枢/最老可得年份中枢；下降趋势封顶沿用双确认——10 年中枢比
  <0.9 且近 3 年年度高点严格下移才封 40（模式 A，回测封顶 558 只；众泰汽车 10 年中枢比 0.189
  被门控系数压到 40，即使近 3 年高点不严格下移也不额外封顶）；
- 仅 1 年有效中枢仍给中性 60；等级迁移 A 22→7、B 1953→1134、C 3270→4022、D 338→420。
V4 的 trend_risk 维持中期口径（ma60/chg_120/当年中枢），不在本次十年化范围内。

V6 相对 V5 的变化（2026-11，全市场 5583 只离线回测，均衡档经用户确认；新输入缺失一律回退旧口径）：
- 价格位置维融合 10 年年度中枢分位（0.6 当年偏离 + 0.4 十年分位）：本地日线最早仅 2021 年，
  故分位基于 centers 年中枢序列（center=年内高低均值），有效自然年不足 3 年为 None，
  与当年偏离秩相关仅 0.148，抓出 672 只「当年深度低估但十年高位」的伪低估股（案例：紫金矿业 100→68）；
- 流动性维加入换手率修正（0.7 成交额分 + 0.3 近 20 日均换手分）：成交额保底不丢做 T 容量语义，
  换手与成交额秩相关仅 0.415，修正创业板/北交所「额小但活跃」的低估（971 只拉低、3240 只拉高）；
- 基本面维融合 ROE 十年质量（0.6 当期 + 0.4 十年）：ROE 中位数基础分 + 亏损年数调整（中位数抗
  爆炸值，68.6% 股票 ROE 变异系数>0.5 说明单期不稳），无 roe_history 的 5 只回退当期口径
  （案例：众泰汽车 60→42、贵州茅台 60→76）；
- 六维权重与等级阈值不变，V1~V4 护栏只压动作不改分的体系完全不动；
  等级迁移 A 7→2、B 1131→1225、C 4024→3999、D 421→357。

V7 相对 V6 的变化（2026-11，全市场 5583 只离线回测，折中分层经用户确认；只压动作不改分）：
- 新增连续亏损护栏，弥补「十年中位数稀释近期恶化」的盲区（起因：东方日升 2024/2025 连续
  ROE -29.88%/-32.75%、TTM 仍亏 33 亿，却因高波动高流动性低位置评 A/做T）；
- 命中条件：近 2 个年份连续的年报 ROE 均为负，且 TTM 归母净利仍为负；roe 历史不足/年份
  不连续/TTM 缺失一律不触发，两年负但 TTM 已转正的反转股放行（回测 97 只放行）；
- 分层压制：轻度封顶「波段」（flag consecutive_loss），重度封顶「观察」
  （flag consecutive_loss_severe，重度=两年 ROE 均值<=-20% 或 TTM 亏损>=10 亿）；
- 全市场命中 860 只，A/B 级 116 只；实际动作变化 32 只（做T→观察 1、波段→观察 31），
  等级与总分零变化，V1~V6 既有 flags 零回归。

V8 相对 V7 的变化（2026-11，全市场 5583 只离线回测，换手主导档经用户确认；只动流动性维权重）：
- 流动性融合由 0.7 成交额 + 0.3 换手改为 0.3 成交额 + 0.7 换手。起因：原权重下流动性分与
  流通市值秩相关 0.482，30 亿以下小市值桶中位仅 32 分，523 只「小市值+换手≥3%」活跃股被压到
  60 分以下，而 85 只换手不足 1% 的大市值股凭绝对成交额拿 60+；换手率≈成交额/流通市值
  （秩相关 0.914），提权重即把市值视角放到主导；
- 全量重算等级迁移 669 只（升 540/降 129，C→B 465 只为主；离线近似模拟为 672，5 只阈值
  边界股因六维取整再加权的浮点口径差异落到阈值另一侧，以生产 scorer 实际结果为准）；做 T 硬护栏
  （成交额≥1 亿）独立于维度权重不变，日成交不足 1 亿的票仍不可能获得「做T」动作；
- 其余五维、等级阈值、V1~V7 护栏全部不动。

V9 相对 V8 的变化（2026-11，全市场 5583 只离线回测，方案三经用户确认；治根+护栏双管齐下）：
- 起因：A 级 9 只中 5 只为上市不足 2 年的次新股且上市以来全部腰斩（-59%~-66%）；上市首年桶
  A+B 占比 91.9%、n=2 桶 66.4%，而 n>=5 老股桶仅 24.6%——「数据不足回退」口径让次新只占便宜。
- 口径修正（只作用于有效自然年 n<3，n>=3 的 5332 只老股零影响）：
  1) 长期趋势：n=1 由中性 60 封顶 40、n=2 封顶 50（无趋势证据不再白送保底分）；
  2) 价格位置：十年分位缺失时改用「上市以来价格分位」(price_pct_ipo，真实日线、不伪造)
     按 0.6/0.4 融合，两者皆无才回退纯当年口径；
  3) 波动性：有效振幅年<3 时 ×0.85（样本短且含新股炒作水分）。
- 次新回撤护栏（只压动作不改分）：n<3 且上市以来回撤 >=50% 封顶观察
  （flag new_stock_deep_drop），30%~50% 封顶波段（flag new_stock_drop），回撤字段缺失不触发。
- 离线模拟：等级 A 9→4（5 只次新全部降到 B 74~77 分）、B→C 82 只，无新进 A、D 不变；
  护栏命中 243 只（重度 189/轻度 54），实际动作变化 127 只；n=1 桶 A+B 91.9%→56.3%。

V10 相对 V9 的变化（2026-11，全市场 5584 只离线回测，方案A经用户确认；只动评分合成，护栏体系不变）：
- 起因：V1~V9 的风险信号（ST/连亏/次新深跌等）全部是「只压动作、不改总分与等级」的护栏，
  评分评级本身对风险无感知——A 级票可以带著 -60% 的最差年度回撤照样评 A；而数据端
  yearly_drawdown（近 10 个自然年年度最大回撤，前复权收盘口径，全市场 100% 覆盖）长期闲置。
- 新增第七维「回撤风险」(risk_control, 10%)：0.7×年度 MDD 中位数分档 + 0.3×最差年度 MDD 分档，
  分越高越安全。阈值按全市场分位标定（A 股年度 MDD 中位数 -38.4%、最差年中位数 -56.3%，
  绝对阈值会让 90% 票落入高风险档而失去区分度）；深跌年（MDD<=-30%）占比 >=60%/80% 分别
  封顶 62/55，次新 n=1/n=2 安全分封顶 65/72（样本短不给高安全评价，与 V9 次新修正同思路）；
  yearly_drawdown 缺失返回 None，总分按中性 55 兜底，不伪造。
- 旧六维权重等比 ×0.9 后与新维合成：价格 14.4%/波动 19.8%/流动 19.8%/基本面 12.6%/
  长趋 12.6%/风跌 10.8%/风控 10%；等级阈值（85/70/55）与 V1~V9 全部动作护栏不变。
- 离线模拟：719 只等级迁移（12.9%），A 8→1（盘龙药业 85.2 留 A）、B→C 559、C→D 36、
  D→C 91（低波动防御股，动作仍受既有护栏约束）；风险子分中位 54.8，与总分秩相关 -0.319、
  与风跌维 +0.436，信息增量独立不冗余。
"""

import statistics

# 动作严重度排序（用于"就低不就高"的护栏）
ACTION_RANK = {"回避": 1, "观察": 2, "波段": 3, "做T": 4}
RANK_ACTION = {v: k for k, v in ACTION_RANK.items()}
GRADE_ACTION = {"A": "做T", "B": "波段", "C": "观察", "D": "回避"}

# V3 主护栏阈值：近 5 年价格分位高于该值且 TTM 亏损 → 封顶观察
HIGH_PCT_5Y_THRESHOLD = 70.0

# V10 七维权重（和为 1）：V4 旧六维等比 ×0.9，新增 risk_control 占 10%
WEIGHTS = {
    "price_pos": 0.144,
    "volatility": 0.198,
    "liquidity": 0.198,
    "fundamental": 0.126,
    "long_term": 0.126,
    "trend_risk": 0.108,
    "risk_control": 0.10,
}

# V10 第七维 risk_control：年度最大回撤风险画像（0-100，越高越安全）
RC_W_MED = 0.7                  # 年度 MDD 中位数子分权重
RC_W_WORST = 0.3                # 最差年度 MDD 子分权重
RC_MED_BANDS = ((-30, 90), (-35, 78), (-40, 62), (-45, 45))
RC_MED_FLOOR = 25
RC_WORST_BANDS = ((-45, 90), (-52, 76), (-58, 58), (-65, 38))
RC_WORST_FLOOR = 20
RC_DEEP_MID_RATIO = 0.6         # 深跌年（MDD<=-30%）占比中档阈值
RC_DEEP_HIGH_RATIO = 0.8        # 深跌年占比高档阈值
RC_DEEP_MID_CAP = 62.0
RC_DEEP_HIGH_CAP = 55.0
RC_N1_CAP = 65.0                # 仅 1 个有效年：样本太短，安全分封顶
RC_N2_CAP = 72.0                # 仅 2 个有效年
RC_NEUTRAL = 55.0               # yearly_drawdown 缺失时的中性兜底（不伪造）

# V4 第六维 trend_risk：三个子信号权重（和为 1），100=趋势安全、低分=下跌风险高
TR_W_MA = 0.35
TR_W_CRASH = 0.35
TR_W_REVERSION = 0.30
TR_NEUTRAL = 60
# 中期暴跌分档：区间涨跌幅阈值 → 分（从严到宽兜底）
CRASH_BANDS = ((-40, 15), (-30, 30), (-20, 45), (-10, 60), (0, 75))
CRASH_POSITIVE = 90
CRASH_W_60, CRASH_W_120 = 0.6, 0.4
# 中枢回归三档阈值：peak_dev=年内高点相对中枢偏离，cur_dev=现价偏离，dd_high=自年内高点回撤
REVERSION_DEEP = {"peak_dev": 40.0, "cur_dev": 5.0, "dd_high": -35.0}
REVERSION_MID = {"peak_dev": 30.0, "cur_dev": 10.0, "dd_high": -25.0}
REVERSION_PARTIAL = {"peak_dev": 25.0, "cur_dev": 15.0}
# 三重确认护栏：全空头 + chg_60 跌破该值 + 深度回归 → 动作封顶观察
TREND_TRIPLE_CHG60 = -25.0

# V5 十年化窗口：波动性与 LT 统一观察近 10 个自然年（数据端 centers/yearly_amplitude 即 10 年）
LONG_WINDOW_YEARS = 10
# LT 趋势门控：中枢比 r = 当年中枢 / 最老可得年份中枢，落在不同区间乘不同系数
TREND_FACTOR_BANDS = ((1.10, 1.0), (1.00, 0.95), (0.90, 0.85), (0.80, 0.60))
TREND_FACTOR_FLOOR = 0.40
LT_NEUTRAL = 60          # 数据不足时的中性分
LOWER_HIGH_CAP = 40      # 下降趋势双确认后的 LT 封顶值

# V6 三维度增强（2026-11，全市场 5583 只离线回测，均衡档经用户确认）：
# 价格位置融合 10 年年度中枢分位、基本面融合 ROE 十年质量、流动性加入换手率修正
V6_POS_LONG_W = 0.4          # 价格位置：0.6 当年偏离 + 0.4 十年中枢分位
V6_FUND_LONG_W = 0.4         # 基本面：0.6 当期口径 + 0.4 ROE 十年质量
# V8 调整（2026-11，用户确认换手主导）：流动性改为 0.3 成交额 + 0.7 换手，
# 换手率≈成交额/流通市值（全市场秩相关 0.914），提升权重即把市值视角放到主导位置，
# 修正绝对成交额对小市值股的系统性低估（30亿以下桶流动性中位仅 32 分）。
V6_LIQ_AMOUNT_W = 0.3        # 流动性：0.3 成交额分（资金容量兜底）+ 0.7 换手率分（市值化活跃度）
V6_LIQ_TURNOVER_W = 0.7
# 10 年中枢分位 → 便宜度分档（分位越低越便宜→高分）
PCT10_BANDS = ((10, 100), (30, 80), (50, 60), (70, 40), (90, 20))
# 20 日均换手率（%）→ 活跃分档
TURNOVER_BANDS = ((5, 100), (3, 80), (1.5, 60), (0.8, 40))
# ROE 十年中位数 → 基础分档
ROE_MED_BANDS = ((15, 90), (10, 75), (5, 60), (0, 45))
ROE_MED_FLOOR = 30
# 亏损年数调整（在中位数基础分上加减后 clip 到 0-100）
ROE_LOSS_ADJ = {0: 10, 1: 5, 2: 0, 3: -5}

# V7 连续亏损护栏：近 2 个连续年报 ROE 双负且 TTM 仍亏损（只压动作不改分）。
# 重度分层（满足其一）：两年 ROE 均值 <= 该阈值，或 TTM 净亏损 >= 该绝对值（亿元）
CONSEC_LOSS_SEVERE_AVG_ROE = -20.0
CONSEC_LOSS_SEVERE_TTM = -10.0

# V9 次新股修正（2026-11，全市场 5583 只离线回测，方案三经用户确认）：
# 根因——有效自然年不足时，LT 白送中性 60、价格位置回退纯当年偏离（深跌即满分）、
# 波动仅 1~2 年样本而新股天然高振幅，导致上市首年桶 A+B 占比 91.9%、老股桶仅 24.6%。
# 口径修正只作用于有效年数不足的股票，n>=3 完全不受影响。
LT_CAP_SINGLE_YEAR = 40.0    # n=1：LT 由中性 60 封顶到 40（无趋势证据不给保底红利）
LT_CAP_TWO_YEAR = 50.0       # n=2：LT 封顶 50
VOL_NEW_STOCK_FACTOR = 0.85  # 有效振幅年<3：波动分 ×0.85（新股高波动含炒作水分，样本不稳）
# V9 次新回撤护栏（只压动作不改分）：有效年 n<该值 且 上市以来回撤触档
NEW_STOCK_MAX_YEARS = 3
NEW_STOCK_DD_SEVERE = -50.0  # 回撤>=50% → 封顶观察
NEW_STOCK_DD_MILD = -30.0    # 回撤 30%~50% → 封顶波段


def _lt_weights(keys):
    """V5 年序权重：按有效年条目的时间顺序线性递减。

    keys 为升序年序列表（1=当年，可能因 not_listed 不连续，如 [1..7,10]）；
    越近的年份权重越大，第 i 个（0 基）权重 (n-i)/(1+...+n)。
    连续 n=3 时为 0.5/0.333/0.167，与 V4 的 0.5/0.3/0.2 近似同构。
    """
    n = len(keys)
    total = n * (n + 1) / 2.0
    return {k: (n - i) / total for i, k in enumerate(keys)}


def price_position_score(dev1):
    if dev1 is None:
        return None, None
    d = dev1
    if d <= -20:
        return 100, "深度低估"
    if d <= -10:
        return 80, "偏低"
    if d <= 0:
        return 60, "中枢下方"
    if d <= 10:
        return 40, "中枢附近"
    if d <= 20:
        return 20, "偏高"
    return 0, "高位"


def volatility_score(amp):
    if amp is None:
        return None, None
    a = amp
    if a >= 60:
        return 100, "高波动"
    if a >= 45:
        return 80, "较高波动"
    if a >= 35:
        return 60, "中等波动"
    if a >= 25:
        return 40, "较低波动"
    return 20, "低波动"


def liquidity_score(amount):
    if amount is None:
        return None, None
    m = amount
    if m >= 10:
        return 100, "极活跃"
    if m >= 5:
        return 80, "活跃"
    if m >= 1:
        return 60, "合格"
    if m >= 0.5:
        return 40, "偏低"
    return 20, "不活跃"


def fundamental_score(rec):
    """V1.0 临时规则：无基本面 → 中性 50；有基本面 → 优80/中60/差40。"""
    fund = rec.get("fundamental_detail")
    if not fund:
        return 50
    roe = None
    np_yoy = None
    prof = fund.get("profitability") or {}
    growth = fund.get("growth") or {}
    roe = prof.get("roe")
    np_yoy = growth.get("net_profit_yoy")
    pe = rec.get("pe")

    bad = (roe is not None and roe < 5) or (np_yoy is not None and np_yoy < -20)
    good = (
        (roe is not None and roe >= 15)
        and (np_yoy is None or np_yoy >= 0)
        and (pe is None or (0 < pe <= 40))
    )
    if good:
        return 80
    if bad:
        return 40
    return 60


# --------------------------------------------------------------------------
# V6 三维度增强：10 年中枢分位 / 换手率修正 / ROE 十年质量
# 所有新输入缺失一律返回 None，由融合函数回退 V5 旧口径，宁缺毋滥
# --------------------------------------------------------------------------

def price_pct_10y_score(pct):
    """10 年年度中枢分位 → 便宜度子分（分位越低越便宜→高分）；None 透传。"""
    if pct is None:
        return None
    for threshold, score in PCT10_BANDS:
        if pct <= threshold:
            return score
    return 0


def turnover_liquidity_score(turnover20):
    """20 日均换手率（%）→ 活跃子分；None 透传由调用方回退纯成交额。"""
    if turnover20 is None:
        return None
    for threshold, score in TURNOVER_BANDS:
        if turnover20 >= threshold:
            return score
    return 20


def roe_quality_score(quality):
    """ROE 十年质量子分：中位数基础分 + 亏损年数调整，clip 到 0-100。

    输入为 calculator.roe_quality_summary 的产物；缺失/无中位数返回 None，
    由基本面融合函数回退当期口径。
    """
    if not quality or quality.get("median") is None:
        return None
    med = quality["median"]
    base = ROE_MED_FLOOR
    for threshold, score in ROE_MED_BANDS:
        if med >= threshold:
            base = score
            break
    loss_years = quality.get("loss_years") or 0
    adj = ROE_LOSS_ADJ.get(loss_years, -15)
    return max(0, min(100, base + adj))


def price_position_score_v6(rec):
    """价格位置维 V6：0.6 当年偏离分 + 0.4 十年中枢分位分。

    当年偏离缺失→维度不可计（None）；十年分位缺失（次新/不足 3 个有效年）
    →V9 改用「上市以来价格分位」(rec.price_pct_ipo) 按同权重融合，给次新一个
    真实历史参照，避免深跌即满分；两者皆无才回退纯当年口径。
    返回 (融合分或 None, 当年标签, 明细 dict)。
    """
    dev1 = (rec.get("centers") or {}).get("1", {}).get("deviation_pct")
    current, tag = price_position_score(dev1)
    if current is None:
        return None, tag, {"current": None, "p10_score": None,
                           "price_pct_10y": rec.get("price_pct_10y"),
                           "price_pct_ipo": rec.get("price_pct_ipo")}
    long_score = price_pct_10y_score(rec.get("price_pct_10y"))
    long_source = "p10"
    if long_score is None:
        # V9：次新股十年分位不可得，用上市以来真实日线分位替代
        long_score = price_pct_10y_score(rec.get("price_pct_ipo"))
        long_source = "since_ipo" if long_score is not None else None
    if long_score is None:
        return float(current), tag, {"current": current, "p10_score": None,
                                     "price_pct_10y": rec.get("price_pct_10y"),
                                     "price_pct_ipo": rec.get("price_pct_ipo"),
                                     "long_source": None}
    blended = round((1.0 - V6_POS_LONG_W) * current + V6_POS_LONG_W * long_score, 1)
    return blended, tag, {"current": current, "p10_score": long_score,
                          "price_pct_10y": rec.get("price_pct_10y"),
                          "price_pct_ipo": rec.get("price_pct_ipo"),
                          "long_source": long_source}


def liquidity_score_v6(rec):
    """流动性维 V8：0.3 成交额分 + 0.7 换手子分（V6 原 0.7/0.3，V8 换手主导）。

    成交额缺失→维度不可计（None）；换手率缺失→回退纯成交额分。
    标签沿用成交额口径（做 T 容量语义不变）。返回 (融合分或 None, 标签, 明细 dict)。
    """
    amount_score, tag = liquidity_score(rec.get("amount_yi"))
    if amount_score is None:
        return None, None, {"amount_score": None, "turnover_score": None,
                            "turnover_20": None}
    turnover20 = (rec.get("turnover_avg") or {}).get("20")
    turn_score = turnover_liquidity_score(turnover20)
    if turn_score is None:
        return float(amount_score), tag, {"amount_score": amount_score,
                                          "turnover_score": None,
                                          "turnover_20": None}
    blended = round(amount_score * V6_LIQ_AMOUNT_W
                    + turn_score * V6_LIQ_TURNOVER_W, 1)
    return blended, tag, {"amount_score": amount_score,
                          "turnover_score": turn_score,
                          "turnover_20": turnover20}


def fundamental_score_v6(rec):
    """基本面维 V6：0.6 当期口径分 + 0.4 ROE 十年质量分。

    无 ROE 十年历史（5 只）→回退当期口径。返回 (融合分, 明细 dict)。
    """
    current = fundamental_score(rec)
    long_score = roe_quality_score(rec.get("roe_quality"))
    if long_score is None:
        return float(current), {"current": current, "roe_quality_score": None}
    blended = round((1.0 - V6_FUND_LONG_W) * current
                    + V6_FUND_LONG_W * long_score, 1)
    return blended, {"current": current, "roe_quality_score": long_score}


def _cap(action, max_rank):
    rank = min(ACTION_RANK[action], max_rank)
    return RANK_ACTION[rank]


def median_amplitude_long(rec):
    """V5：近 10 个自然年振幅的中位数；有效年份不足 2 个时回退近 1 年振幅。

    返回 (振幅值或 None, 参与中位计算的年数)。次新股按实际上市年数参与，不伪造年份。
    """
    ya = rec.get("yearly_amplitude") or {}
    vals = [ya[str(k)] for k in range(1, LONG_WINDOW_YEARS + 1)
            if isinstance(ya.get(str(k)), (int, float))]
    if len(vals) >= 2:
        return statistics.median(vals), len(vals)
    return rec.get("amplitude_1y_pct"), len(vals)


def _valid_center_entries(rec):
    """取近 10 年状态有效、含中枢与偏离的年条目，返回 {年序: entry}。"""
    centers = rec.get("centers") or {}
    out = {}
    for k in range(1, LONG_WINDOW_YEARS + 1):
        e = centers.get(str(k))
        if e and e.get("status") == "ok" and e.get("center") is not None \
                and e.get("deviation_pct") is not None:
            out[k] = e
    return out


def _trend_factor(ratio):
    for threshold, factor in TREND_FACTOR_BANDS:
        if ratio >= threshold:
            return factor
    return TREND_FACTOR_FLOOR


def long_term_score(rec):
    """第五维（0-100，V5 十年化）：多年偏离位置分 × 中枢趋势门控系数。

    观察窗口为近 10 个自然年内全部有效年条目（次新股按实际上市年数参与）；
    位置分复用 price_position_score 的阈值表，年序权重线性递减（见 _lt_weights）；
    趋势系数由中枢比 r=当年中枢/最老可得年份中枢决定；
    下降趋势双确认（模式 A）：r<0.9 且近 3 年年度高点严格下移时 LT 封顶 LOWER_HIGH_CAP，
    近 3 年已企稳的老下跌股只受门控系数约束、不额外封顶。返回 (分数, 明细 dict)。
    """
    entries = _valid_center_entries(rec)
    n = len(entries)
    if n == 0:
        return LT_NEUTRAL, {"note": "no_history", "years": 0}
    keys = sorted(entries)
    weights = _lt_weights(keys)
    blended_dev = sum(entries[k]["deviation_pct"] * weights[k] for k in keys)
    pos_score = price_position_score(blended_dev)[0]
    if n == 1:
        # V9：仅 1 个有效年（上市首年）无趋势证据，由中性 60 封顶到 40，
        # 不再让次新在 LT 维白拿高于老股均值（37）的保底分
        return LT_CAP_SINGLE_YEAR, {
            "note": "single_year_capped", "years": 1,
            "blended_dev": round(blended_dev, 2),
        }
    oldest = max(entries)
    oldest_center = entries[oldest]["center"]
    ratio = entries[1]["center"] / oldest_center if oldest_center else 1.0
    factor = _trend_factor(ratio)
    lt = round(pos_score * factor, 1)
    if n == 2:
        # V9：仅 2 个有效年，趋势样本不足，封顶 50
        lt = min(lt, LT_CAP_TWO_YEAR)
    # 模式 A：10 年中枢比<0.9 且近 3 年（年序 1/2/3）年度高点严格下移，双确认封顶
    lower_highs = (
        n >= 3
        and all(entries.get(k, {}).get("high") is not None for k in (1, 2, 3))
        and entries[1]["high"] < entries[2]["high"] < entries[3]["high"]
    )
    capped = bool(lower_highs and ratio < 0.90)
    if capped:
        lt = min(lt, LOWER_HIGH_CAP)
    return lt, {
        "years": n,
        "blended_dev": round(blended_dev, 2),
        "center_ratio": round(ratio, 3),
        "pos": pos_score,
        "factor": factor,
        "capped": capped,
        "new_stock_capped": n == 2,
    }


def _is_risk_name(name):
    return bool(name) and ("ST" in name or "退" in name)


def _ttm_net_loss(rec):
    """TTM 归母净利为负（亿元）；字段缺失视为无法判定，不按亏损处理。"""
    v = rec.get("net_profit_ttm_yi")
    if v is None:
        return False
    try:
        return float(v) < 0
    except (TypeError, ValueError):
        return False


def consecutive_loss_info(rec):
    """V7 连续亏损护栏判定（纯函数，输入全部来自 rec）。

    命中需同时满足：
    1. roe_quality.last_two 为两个年份连续的年报，且两年 ROE 均 < 0；
    2. TTM 归母净利为负（确认仍在亏损，已反转的公司放行）。
    数据不足/年份不连续/TTM 缺失一律返回 None（宁缺毋滥，不触发）。
    重度 severe：两年 ROE 均值 <= -20% 或 TTM 净亏损 >= 10 亿（满足其一）。
    返回 {"severe", "years", "roes", "ttm"} 或 None。
    """
    last_two = ((rec.get("roe_quality") or {}).get("last_two")) or []
    if len(last_two) < 2:
        return None
    y1, r1 = last_two[0]["year"], last_two[0]["roe"]
    y2, r2 = last_two[1]["year"], last_two[1]["roe"]
    if y2 - y1 != 1 or not (isinstance(r1, (int, float)) and isinstance(r2, (int, float))):
        return None
    if not (r1 < 0 and r2 < 0):
        return None
    ttm = rec.get("net_profit_ttm_yi")
    if not isinstance(ttm, (int, float)) or ttm >= 0:
        return None
    severe = ((r1 + r2) / 2.0 <= CONSEC_LOSS_SEVERE_AVG_ROE
              or ttm <= CONSEC_LOSS_SEVERE_TTM)
    return {"severe": severe, "years": (y1, y2), "roes": (r1, r2), "ttm": ttm}


def new_stock_drop_info(rec):
    """V9 次新股回撤护栏判定（纯函数，输入全部来自 rec）。

    命中需同时满足：
    1. centers 有效自然年数 n < NEW_STOCK_MAX_YEARS（上市不足 3 年，数据不足不伪造）；
    2. rec.drawdown_since_ipo 为数值（数据端由上市以来真实日线高点算得，缺失不触发）。
    分层：回撤 <= -50% 重度（封顶观察）；<= -30% 轻度（封顶波段）。
    返回 {"severe", "years", "drawdown"} 或 None。
    """
    n = len(_valid_center_entries(rec))
    if n == 0 or n >= NEW_STOCK_MAX_YEARS:
        return None
    dd = rec.get("drawdown_since_ipo")
    if not isinstance(dd, (int, float)):
        return None
    if dd <= NEW_STOCK_DD_SEVERE:
        return {"severe": True, "years": n, "drawdown": dd}
    if dd <= NEW_STOCK_DD_MILD:
        return {"severe": False, "years": n, "drawdown": dd}
    return None


# --------------------------------------------------------------------------
# V4 第六维：趋势下跌风险（均线空头 + 中期暴跌 + 中枢回归）
# --------------------------------------------------------------------------

def _ma_trend_score(rec):
    """均线结构子分：100=全多头安全，20=全空头且价在 ma20 下方；均线不足给中性。

    返回 (分数, 标签, {"below_ma20": bool/None})。
    """
    ma = ((rec.get("technical") or {}).get("ma") or {})
    m5, m10, m20, m60 = ma.get("ma5"), ma.get("ma10"), ma.get("ma20"), ma.get("ma60")
    if None in (m5, m10, m20):
        return TR_NEUTRAL, "no_data", {"below_ma20": None}
    price = rec.get("price")
    below_ma20 = price is not None and price < m20
    if m60 is not None and m5 < m10 < m20 < m60:
        return (20 if below_ma20 else 35), "full_bear", {"below_ma20": below_ma20}
    if m5 < m10 < m20:
        return 40, "short_bear", {"below_ma20": below_ma20}
    if m60 is not None and m5 > m10 > m20 > m60:
        return 95, "full_bull", {"below_ma20": below_ma20}
    return 65, "mixed", {"below_ma20": below_ma20}


def _chg_band(v):
    """中期涨跌幅分档；None 透传由调用方决定回退方式。"""
    if v is None:
        return None
    for threshold, score in CRASH_BANDS:
        if v <= threshold:
            return score
    return CRASH_POSITIVE


def _crash_score(rec):
    """中期暴跌子分：chg_60/chg_120 各分档后按 0.6/0.4 混合。

    单边缺失时回退另一周期；两者皆缺（次新股）给中性，不伪造。
    返回 (分数, 标签)。
    """
    momentum = ((rec.get("technical") or {}).get("momentum") or {})
    s60 = _chg_band(momentum.get("chg_60"))
    s120 = _chg_band(momentum.get("chg_120"))
    if s60 is None and s120 is None:
        return TR_NEUTRAL, "no_data"
    if s60 is None:
        return s120, "only_120"
    if s120 is None:
        return s60, "only_60"
    return round(s60 * CRASH_W_60 + s120 * CRASH_W_120, 1), "blend"


def _reversion_score(rec):
    """中枢回归子分：衡量年内泡沫高点向当年中枢回落的进程。

    peak_dev=年内高点相对中枢偏离（泡沫幅度），cur_dev=现价相对中枢偏离，
    dd_high=现价自年内高点回撤。数据不足给中性。返回 (分数, 标签, 明细 dict)。
    """
    c1 = (rec.get("centers") or {}).get("1") or {}
    high, center = c1.get("high"), c1.get("center")
    price, cur_dev = rec.get("price"), c1.get("deviation_pct")
    if high is None or not center or price is None or cur_dev is None:
        return TR_NEUTRAL, "no_data", {}
    peak_dev = (high / center - 1.0) * 100.0
    dd_high = (price / high - 1.0) * 100.0
    detail = {"peak_dev": round(peak_dev, 1), "cur_dev": cur_dev,
              "dd_high": round(dd_high, 1)}
    if (peak_dev >= REVERSION_DEEP["peak_dev"]
            and cur_dev <= REVERSION_DEEP["cur_dev"]
            and dd_high <= REVERSION_DEEP["dd_high"]):
        return 20, "deep_reversion", detail
    if (peak_dev >= REVERSION_MID["peak_dev"]
            and cur_dev <= REVERSION_MID["cur_dev"]
            and dd_high <= REVERSION_MID["dd_high"]):
        return 40, "reverting", detail
    if peak_dev >= REVERSION_PARTIAL["peak_dev"] and cur_dev <= REVERSION_PARTIAL["cur_dev"]:
        return 60, "partial", detail
    return 85, "stable", detail


def trend_risk_score(rec):
    """第六维（0-100，越高越安全）：均线结构 35% + 中期暴跌 35% + 中枢回归 30%。

    三重确认（均线全空头 + chg_60<=-25% + 中枢深度回归）写入明细 triple_confirm，
    由 score_record 触发 trend_decline 动作护栏。返回 (维度分, 明细 dict)。
    """
    ma_s, ma_tag, ma_detail = _ma_trend_score(rec)
    crash_s, crash_tag = _crash_score(rec)
    rev_s, rev_tag, rev_detail = _reversion_score(rec)
    score = round(ma_s * TR_W_MA + crash_s * TR_W_CRASH + rev_s * TR_W_REVERSION, 1)
    chg60 = ((rec.get("technical") or {}).get("momentum") or {}).get("chg_60")
    triple = (
        ma_tag == "full_bear"
        and chg60 is not None and chg60 <= TREND_TRIPLE_CHG60
        and rev_tag == "deep_reversion"
    )
    detail = {
        "ma": ma_s, "ma_tag": ma_tag,
        "crash": crash_s, "crash_tag": crash_tag,
        "reversion": rev_s, "reversion_tag": rev_tag,
        "triple_confirm": triple,
    }
    detail.update(rev_detail)
    detail.update(ma_detail)
    return score, detail


# --------------------------------------------------------------------------
# V10 第七维：回撤风险（近 10 个自然年年度最大回撤画像）
# --------------------------------------------------------------------------

def _rc_band(v, bands, floor):
    """风险分档：v 为负值指标（MDD%），越接近 0 越安全→高分；落到最后一档之外取 floor。"""
    for threshold, score in bands:
        if v >= threshold:
            return score
    return floor


def risk_control_score(rec):
    """第七维（0-100，越高越安全）：年度 MDD 中位数 70% + 最差年度 MDD 30%，附两层封顶。

    输入 rec.yearly_drawdown（键 "1".."10"，前复权收盘口径，恒 ≤0），与年振幅同 df：
    - 中位数子分抗单一年份极端值，最差年子分衡量尾部风险；阈值按全市场分位标定
      （全市场年度 MDD 中位数 -38.4%、最差年中位数 -56.3%）；
    - 深跌年（MDD<=-30%）占比 >=0.8 封顶 55、>=0.6 封顶 62，识别「年年深跌」的长期高风险票；
    - 次新 n=1/n=2 样本太短，安全分分别封顶 65/72，不伪造长期安全性；
    - 无任何有效年度回撤 → (None, {"note": "no_history"})，由 score_record 按中性 55 兜底。
    """
    yd = rec.get("yearly_drawdown") or {}
    vals = [yd[str(k)] for k in range(1, LONG_WINDOW_YEARS + 1)
            if isinstance(yd.get(str(k)), (int, float))]
    if not vals:
        return None, {"note": "no_history", "years": 0}
    n = len(vals)
    med = statistics.median(vals)
    worst = min(vals)
    deep_ratio = sum(1 for x in vals if x <= -30) / n
    s_med = _rc_band(med, RC_MED_BANDS, RC_MED_FLOOR)
    s_worst = _rc_band(worst, RC_WORST_BANDS, RC_WORST_FLOOR)
    score = round(RC_W_MED * s_med + RC_W_WORST * s_worst, 1)
    cap = None
    if deep_ratio >= RC_DEEP_HIGH_RATIO:
        score = min(score, RC_DEEP_HIGH_CAP)
        cap = "deep80"
    elif deep_ratio >= RC_DEEP_MID_RATIO:
        score = min(score, RC_DEEP_MID_CAP)
        cap = "deep60"
    if n == 1:
        score = min(score, RC_N1_CAP)
        cap = cap or "n1"
    elif n == 2:
        score = min(score, RC_N2_CAP)
        cap = cap or "n2"
    return score, {
        "years": n,
        "med_mdd": round(med, 2),
        "worst_mdd": round(worst, 2),
        "deep_ratio": round(deep_ratio, 2),
        "med_score": s_med,
        "worst_score": s_worst,
        "cap": cap,
    }


def score_record(rec, data_trade_date=None):
    """计算单只股票评分。data_trade_date 为全市场数据日，用于停牌陈旧报价护栏。"""
    centers = rec.get("centers") or {}
    c1 = centers.get("1") or {}
    dev1 = c1.get("deviation_pct")
    amp_1y = rec.get("amplitude_1y_pct")
    amount = rec.get("amount_yi")

    amp_med, amp_years = median_amplitude_long(rec)
    # V6：价格位置/流动性/基本面接入十年信号融合，缺失输入在融合函数内回退旧口径
    p_score, p_tag, p_detail = price_position_score_v6(rec)
    v_score, v_tag = volatility_score(amp_med)
    # V9：有效振幅年<3 的次新股，波动样本短且含新股炒作水分，统一 ×0.85
    vol_discounted = False
    if v_score is not None and amp_years < NEW_STOCK_MAX_YEARS:
        v_score = round(v_score * VOL_NEW_STOCK_FACTOR, 1)
        vol_discounted = True
    l_score, l_tag, l_detail = liquidity_score_v6(rec)
    f_score, f_detail = fundamental_score_v6(rec)
    lt_score, lt_detail = long_term_score(rec)
    tr_score, tr_detail = trend_risk_score(rec)
    # V10 第七维：回撤风险（缺年度回撤时按中性 55 兜底，不伪造）
    rc_score, rc_detail = risk_control_score(rec)
    rc_eff = rc_score if rc_score is not None else RC_NEUTRAL

    # 三项核心缺任一则总分不可计（主表默认不展示），但仍给出中性总分以便 include_incomplete
    if None in (p_score, v_score, l_score):
        total = round(
            (p_score or 40) * WEIGHTS["price_pos"]
            + (v_score or 40) * WEIGHTS["volatility"]
            + (l_score or 40) * WEIGHTS["liquidity"]
            + f_score * WEIGHTS["fundamental"]
            + lt_score * WEIGHTS["long_term"]
            + tr_score * WEIGHTS["trend_risk"]
            + rc_eff * WEIGHTS["risk_control"],
            1,
        )
    else:
        total = round(
            p_score * WEIGHTS["price_pos"]
            + v_score * WEIGHTS["volatility"]
            + l_score * WEIGHTS["liquidity"]
            + f_score * WEIGHTS["fundamental"]
            + lt_score * WEIGHTS["long_term"]
            + tr_score * WEIGHTS["trend_risk"]
            + rc_eff * WEIGHTS["risk_control"],
            1,
        )

    if total >= 85:
        grade = "A"
    elif total >= 70:
        grade = "B"
    elif total >= 55:
        grade = "C"
    else:
        grade = "D"

    action = GRADE_ACTION[grade]

    # ---- 硬性护栏（就低不就高），沿用 1 年振幅口径，隔离实验变量 ----
    if dev1 is not None and dev1 > 20:
        action = _cap(action, ACTION_RANK["回避"])
    if dev1 is not None and dev1 > 0 and ((amp_1y is not None and amp_1y < 25) or (amount is not None and amount < 0.5)):
        action = _cap(action, ACTION_RANK["观察"])
    # 做 T 门槛
    if not (dev1 is not None and dev1 <= 10 and amp_1y is not None and amp_1y >= 35 and amount is not None and amount >= 1):
        action = _cap(action, ACTION_RANK["波段"])

    # ---- V2 风险护栏：ST/退市、停牌陈旧报价一律封顶「观察」----
    risk_flags = []
    if _is_risk_name(rec.get("name")):
        action = _cap(action, ACTION_RANK["观察"])
        risk_flags.append("risk_name")
    if data_trade_date and rec.get("trade_date") and rec.get("trade_date") != data_trade_date:
        action = _cap(action, ACTION_RANK["观察"])
        risk_flags.append("stale_quote")

    # ---- V3 护栏：5 年价格分位 + TTM 亏损双条件，只压动作、不改分数 ----
    if _ttm_net_loss(rec):
        pct5 = rec.get("price_pct_5y")
        if pct5 is not None and pct5 > HIGH_PCT_5Y_THRESHOLD:
            action = _cap(action, ACTION_RANK["观察"])
            risk_flags.append("high_pct_loss")
        elif pct5 is None:
            action = _cap(action, ACTION_RANK["观察"])
            risk_flags.append("loss_no_hist")

    # ---- V4 护栏：趋势性下跌三重确认（均线全空头 + 中期暴跌 + 中枢深度回归）----
    if tr_detail.get("triple_confirm"):
        action = _cap(action, ACTION_RANK["观察"])
        risk_flags.append("trend_decline")

    # ---- V7 护栏：连续两年年报 ROE 为负且 TTM 仍亏损，只压动作、不改分数 ----
    # 轻度封顶波段（保留高波动交易价值），重度（ROE 均值<=-20% 或 TTM 亏>=10亿）封顶观察
    cl_info = consecutive_loss_info(rec)
    if cl_info:
        if cl_info["severe"]:
            action = _cap(action, ACTION_RANK["观察"])
            risk_flags.append("consecutive_loss_severe")
        else:
            action = _cap(action, ACTION_RANK["波段"])
            risk_flags.append("consecutive_loss")

    # ---- V9 护栏：次新股（有效年<3）上市以来深跌，只压动作、不改分数 ----
    # 回撤>=50% 封顶观察（new_stock_deep_drop），30%~50% 封顶波段（new_stock_drop）
    ns_info = new_stock_drop_info(rec)
    if ns_info:
        if ns_info["severe"]:
            action = _cap(action, ACTION_RANK["观察"])
            risk_flags.append("new_stock_deep_drop")
        else:
            action = _cap(action, ACTION_RANK["波段"])
            risk_flags.append("new_stock_drop")

    return {
        "price_pos": p_score if p_score is not None else None,
        "volatility": v_score if v_score is not None else None,
        "liquidity": l_score if l_score is not None else None,
        "fundamental": f_score,
        "long_term": lt_score,
        "trend_risk": tr_score,
        "risk_control": rc_score,
        "total": total,
        "grade": grade,
        "action": action,
        "tags": {
            "price_pos": p_tag,
            "volatility": v_tag,
            "liquidity": l_tag,
        },
        "long_term_detail": lt_detail,
        "trend_risk_detail": tr_detail,
        "risk_control_detail": rc_detail,
        "vol_amp_years": amp_years,
        "vol_new_stock_discounted": vol_discounted,
        "risk_flags": risk_flags,
        "price_pos_v6_detail": p_detail,
        "liquidity_v6_detail": l_detail,
        "fundamental_v6_detail": f_detail,
        "consecutive_loss_detail": cl_info,
        "new_stock_drop_detail": ns_info,
    }
