"""指标计算：自然年度中枢 / 中枢偏离 / 1 年振幅 / 技术指标。"""

import statistics

import numpy as np
import pandas as pd


# --------------------------------------------------------------------------
# 自然年度中枢
# --------------------------------------------------------------------------

def _center_entry(year, high, low, price):
    center = (high + low) / 2.0
    if price is not None and center:
        deviation = (price / center - 1.0) * 100.0
    else:
        deviation = None
    return {
        "year": int(year),
        "high": round(float(high), 2),
        "low": round(float(low), 2),
        "center": round(float(center), 2),
        "deviation_pct": round(float(deviation), 2) if deviation is not None else None,
        "listed": True,
        "status": "ok",
    }


def _empty_entry(year):
    return {
        "year": int(year),
        "high": None,
        "low": None,
        "center": None,
        "deviation_pct": None,
        "listed": False,
        "status": "not_listed",
    }


def build_centers(df, price, current_year, n_years=10):
    """按自然年聚合 high/low，返回键 '1'..'n_years' 的 centers。"""
    centers = {}
    if df is None or len(df) == 0:
        for n in range(1, n_years + 1):
            centers[str(n)] = _empty_entry(current_year - n + 1)
        return centers

    work = df.copy()
    work["year"] = work["date"].str.slice(0, 4).astype(int)
    grouped = work.groupby("year")
    year_high = grouped["high"].max()
    year_low = grouped["low"].min()

    for n in range(1, n_years + 1):
        year = int(current_year) - n + 1
        if year in year_high.index and not np.isnan(year_high.loc[year]) and not np.isnan(year_low.loc[year]):
            centers[str(n)] = _center_entry(year, year_high.loc[year], year_low.loc[year], price)
        else:
            centers[str(n)] = _empty_entry(year)
    return centers


def compute_amplitude(df, current_year):
    """1 年振幅：当前自然年内 (最高-最低)/最低*100。"""
    if df is None or len(df) == 0:
        return None
    work = df.copy()
    work["year"] = work["date"].str.slice(0, 4).astype(int)
    sub = work[work["year"] == int(current_year)]
    if len(sub) == 0:
        return None
    high = float(sub["high"].max())
    low = float(sub["low"].min())
    if not low:
        return None
    return round((high - low) / low * 100.0, 2)


def compute_yearly_amplitudes(df, current_year, n_years=10):
    """第 1..第 n 年的「自然年振幅」(%)，键 '1'..'10'。

    口径（用户明确）：
      第1年 = current_year 当年（如 2026，今年以来截至最新交易日）；
      第2年 = current_year-1（2025）；…… 第10年 = current_year-9（2017）。
    公式：(该自然年内最高价-最低价)/最低价*100。该年无交易数据时为 None。
    """
    out = dict((str(n), None) for n in range(1, n_years + 1))
    if df is None or len(df) == 0:
        return out
    work = df.copy()
    work["year"] = work["date"].astype(str).str.slice(0, 4).astype(int)
    work["high"] = pd.to_numeric(work["high"], errors="coerce")
    work["low"] = pd.to_numeric(work["low"], errors="coerce")
    year_high = work.groupby("year")["high"].max()
    year_low = work.groupby("year")["low"].min()
    for n in range(1, n_years + 1):
        year = int(current_year) - n + 1
        if year in year_high.index:
            out[str(n)] = _amp_from_hl(year_high.loc[year], year_low.loc[year])
    return out


def compute_yearly_drawdowns(df, current_year, n_years=10):
    """第 1..第 n 年的「自然年最大回撤」(%)，键 '1'..'10'，值恒 <=0（负数或 0）。

    口径（固化，勿在迭代中漂移）：
      - 数据源：前复权日线，与年振幅同 df/同复权口径，但取样点为收盘价 close（非 high/low）；
      - 窗口：自然年。第1年=current_year 当年（截至最新交易日），第2年=current_year-1，……；
      - 公式：年内每个交易日收盘相对「截至当日的年内最高收盘」的回撤
        dd_t = close_t / max(close_1 … close_t) - 1，年最大回撤 = min(dd_t) × 100；
      - 符号：恒 <=0，0 表示年内收盘从未跌破前期最高收盘（无回撤）；
        与 drawdown_since_ipo 的负号惯例一致，前端按负值绿色渲染；
      - 该自然年无任何有效收盘时为 None（宁缺毋滥，不伪造）。
    """
    out = dict((str(n), None) for n in range(1, n_years + 1))
    if df is None or len(df) == 0 or "close" not in df.columns:
        return out
    work = df.copy()
    work["year"] = work["date"].astype(str).str.slice(0, 4).astype(int)
    work["close"] = pd.to_numeric(work["close"], errors="coerce")
    for n in range(1, n_years + 1):
        year = int(current_year) - n + 1
        sub = work.loc[work["year"] == year, "close"].dropna()
        sub = sub[sub > 0]
        if len(sub) == 0:
            continue
        dd = sub / sub.cummax() - 1.0
        out[str(n)] = round(float(dd.min()) * 100.0, 2)
    return out


def compute_ytd_dd_state(df, current_year):
    """当年（自然年）最高收盘价状态，供 apply_daily_quote 日内增量更新最大回撤。

    返回 {"year": 当年, "peak_close": 年内截至最新交易日的最高收盘（前复权）}；
    当年无有效收盘时返回 None（宁缺毋滥）。
    """
    if df is None or len(df) == 0 or "close" not in df.columns:
        return None
    years = df["date"].astype(str).str.slice(0, 4).astype(int)
    close = pd.to_numeric(df["close"], errors="coerce")
    sub = close[years == int(current_year)].dropna()
    sub = sub[sub > 0]
    if len(sub) == 0:
        return None
    return {"year": int(current_year), "peak_close": round(float(sub.max()), 4)}


# --------------------------------------------------------------------------
# 换手率均值 & 多周期振幅（首页新增指标）
# --------------------------------------------------------------------------

# 振幅可选周期：近 N 个交易日；自然年口径 ytd(今年以来)/y3(近3年)/y5(近5年)
AMP_TRAIL_WINDOWS = (5, 10, 20, 60, 120, 250)
AMP_WINDOW_KEYS = tuple("d%d" % w for w in AMP_TRAIL_WINDOWS) + ("ytd", "y3", "y5")
TURNOVER_WINDOWS = (1, 3, 5, 20)


def _amp_from_hl(high, low):
    """振幅公式：(最高-最低)/最低*100；输入非法返回 None。"""
    try:
        high = float(high)
        low = float(low)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(high) or not np.isfinite(low) or low <= 0:
        return None
    return round((high - low) / low * 100.0, 2)


def compute_turnover_avg(df):
    """近 1/3/5/20 个交易日的平均换手率(%)，取日线 turn 列尾部均值。"""
    empty = {"1": None, "3": None, "5": None, "20": None}
    if df is None or len(df) == 0 or "turn" not in df.columns:
        return empty
    s = pd.to_numeric(df["turn"], errors="coerce").dropna()
    if len(s) == 0:
        return empty
    out = {}
    for n in TURNOVER_WINDOWS:
        tail = s.iloc[-n:]
        out[str(n)] = round(float(tail.mean()), 2) if len(tail) else None
    return out


def compute_amp_windows(df, current_year):
    """计算各周期振幅（百分数）。

    d5/d10/d20/d60/d120/d250：最近 N 个交易日窗口；
    ytd：今年以来（自然年，等价于 amplitude_1y_pct）；
    y3/y5：含当年在内的近 3 / 5 个自然年区间。
    数据不足以覆盖整段交易日窗口时该项为 None；自然年口径按实际有数据区间计算。
    """
    out = dict((k, None) for k in AMP_WINDOW_KEYS)
    if df is None or len(df) == 0:
        return out
    work = df.copy()
    work["date"] = work["date"].astype(str)
    high = pd.to_numeric(work["high"], errors="coerce")
    low = pd.to_numeric(work["low"], errors="coerce")
    n = len(work)

    for w in AMP_TRAIL_WINDOWS:
        if n >= w:
            out["d%d" % w] = _amp_from_hl(high.iloc[-w:].max(), low.iloc[-w:].min())

    years = work["date"].str.slice(0, 4).astype(int)

    def calendar_amp(since_year):
        sel = (years >= int(since_year)) & high.notna() & low.notna()
        if not sel.any():
            return None
        return _amp_from_hl(high[sel].max(), low[sel].min())

    out["ytd"] = compute_amplitude(df, current_year)
    out["y3"] = calendar_amp(int(current_year) - 2)
    out["y5"] = calendar_amp(int(current_year) - 4)
    return out


def price_hist_tail(df, current_year, years=5):
    """裁剪近 5 年日线 high/low 为紧凑结构，供自定义区间振幅离线计算。

    返回 {"dates":[...], "high":[...], "low":[...]}，多保留 1 年余量；无数据返回 None。
    """
    if df is None or len(df) == 0:
        return None
    cutoff = "%04d-01-01" % (int(current_year) - years)
    work = df[["date", "high", "low"]].copy()
    work["date"] = work["date"].astype(str)
    work = work[work["date"] >= cutoff]
    if len(work) == 0:
        return None
    hh = pd.to_numeric(work["high"], errors="coerce")
    ll = pd.to_numeric(work["low"], errors="coerce")
    dates, highs, lows = [], [], []
    for d, h, lo in zip(work["date"].tolist(), hh.tolist(), ll.tolist()):
        if h is None or lo is None or not np.isfinite(h) or not np.isfinite(lo):
            continue
        dates.append(d)
        highs.append(round(float(h), 2))
        lows.append(round(float(lo), 2))
    if not dates:
        return None
    return {"dates": dates, "high": highs, "low": lows}


def monthly_close_points(df, years=10):
    """日线 DataFrame → 近 years 年「月末收盘价」月线点，供首页 10 年股价线图。

    口径：前复权日线（与 fetch_daily 同口径），每个自然月取该月最后一个有效
    交易日的收盘价；收盘价须为正数，源站对零成交/新三板历史返回的 0 元一律剔除
    （宁缺毋滥，不画假点），整月无有效收盘则该月缺省（不补点、不插值，前端按槽位断开）。
    窗口保留最后 years*12 个月份点（右锚最新交易月），次新股按实际上市月数返回。
    返回 [{"month": "2016-12", "date": "2016-12-30", "close": 6.62}, ...]（升序）；
    无任何有效收盘数据返回 None。
    """
    if df is None or len(df) == 0 or "close" not in df.columns:
        return None
    work = df[["date", "close"]].copy()
    work["date"] = work["date"].astype(str)
    work["close"] = pd.to_numeric(work["close"], errors="coerce")
    work = work.dropna(subset=["close"])
    # 剔除 0/负价：零成交日或源站脏数据，不能作为月末收盘点（曾见于北交所新三板时期）
    work = work[work["close"] > 0]
    if len(work) == 0:
        return None
    work["month"] = work["date"].str.slice(0, 7)
    # 日线已按日期升序：groupby 末行即当月最后一个交易日
    last_rows = work.groupby("month", as_index=False).last()
    points = [
        {
            "month": str(r.month),
            "date": str(r.date),
            "close": round(float(r.close), 2),
        }
        for r in last_rows.itertuples(index=False)
    ]
    points.sort(key=lambda p: p["month"])
    limit = int(years) * 12
    return points[-limit:] if limit > 0 else points


def price_percentile_5y(dates, highs, lows, price, min_years=3):
    """现价在近 5 年价格带中的历史分位（%）。

    日基准价取 (high+low)/2（与 price_hist_tail 落地序列同口径），
    窗口 cutoff = 末年-5，分位 = 基准价 ≤ 现价的交易日占比。
    窗口内有效自然年不足 min_years 个时返回 (None, 有效年数)，不伪造分位。
    供 V3 护栏 high_pct_loss / loss_no_hist 使用，由数据生成端统一算好写入 rec。
    """
    if price is None or not dates:
        return None, 0
    try:
        cur_price = float(price)
    except (TypeError, ValueError):
        return None, 0
    current_year = int(str(dates[-1])[:4])
    cutoff = "%04d-01-01" % (current_year - 5)
    mids, years = [], set()
    for dt, h, lo in zip(dates, highs, lows):
        if dt < cutoff or h is None or lo is None:
            continue
        try:
            hv, lv = float(h), float(lo)
        except (TypeError, ValueError):
            continue
        if not np.isfinite(hv) or not np.isfinite(lv):
            continue
        years.add(str(dt)[:4])
        mids.append((hv + lv) / 2.0)
    if not mids or len(years) < min_years:
        return None, len(years)
    below = sum(1 for m in mids if m <= cur_price)
    return round(100.0 * below / len(mids), 1), len(years)


def price_percentile_10y(centers, price, min_years=3):
    """现价在近 10 个年度中枢序列中的历史分位（%）。

    本地日线最早仅到 2021 年（不足 10 年），故 V6 改用 centers 年中枢序列
    （center=年内 (high+low)/2，与日线基准价同口径）：分位 = 年中枢 ≤ 现价的
    有效年份占比，年频口径。仅统计 status=ok 且 center 为数值的年条目，
    有效自然年不足 min_years 个时返回 (None, 有效年数)，不伪造分位。
    供 scorer 价格位置维十年融合使用，由数据生成端统一算好写入 rec。
    """
    if price is None or not centers:
        return None, 0
    try:
        cur_price = float(price)
    except (TypeError, ValueError):
        return None, 0
    vals = []
    for k in range(1, 11):
        entry = centers.get(str(k))
        if entry and entry.get("status") == "ok" and isinstance(entry.get("center"), (int, float)):
            vals.append(float(entry["center"]))
    if len(vals) < min_years:
        return None, len(vals)
    below = sum(1 for c in vals if c <= cur_price)
    return round(100.0 * below / len(vals), 1), len(vals)


def price_percentile_since_ipo(dates, highs, lows, price):
    """V9：现价在「上市以来」全部日线价格带中的历史分位（%）。

    与 price_percentile_5y 同口径（日基准价 (high+low)/2，分位=基准价≤现价占比），
    但不设年限 cutoff、不设最小年数门槛——上市首日即序列起点，专供上市不足 3 年、
    十年中枢分位不可得的次新股使用。次新股本地缓存覆盖全部上市历史（tail 窗口 5 年
    大于其上市时长）；无有效序列返回 (None, 0)，不伪造。
    """
    if price is None or not dates:
        return None, 0
    try:
        cur_price = float(price)
    except (TypeError, ValueError):
        return None, 0
    mids = []
    for dt, h, lo in zip(dates, highs, lows):
        if h is None or lo is None:
            continue
        try:
            hv, lv = float(h), float(lo)
        except (TypeError, ValueError):
            continue
        if not np.isfinite(hv) or not np.isfinite(lv):
            continue
        mids.append((hv + lv) / 2.0)
    if not mids:
        return None, 0
    below = sum(1 for m in mids if m <= cur_price)
    return round(100.0 * below / len(mids), 1), len(mids)


def drawdown_since_ipo(highs, price):
    """V9：现价相对上市以来最高价的回撤（%，负值）。

    取全部日线 high 的最大值为上市以来高点；无有效高点或现价缺失返回 None。
    供次新股回撤护栏使用，由数据生成端统一算好写入 rec。
    """
    if price is None or not highs:
        return None
    try:
        cur_price = float(price)
        valid = [float(h) for h in highs
                 if h is not None and np.isfinite(float(h))]
    except (TypeError, ValueError):
        return None
    if not valid:
        return None
    hi = max(valid)
    if hi <= 0:
        return None
    return round((cur_price / hi - 1.0) * 100.0, 1)


def roe_quality_summary(rows):
    """ROE 十年质量摘要（数据源 data/roe_history 的 rows）。

    用中位数而非均值（亏损股存在 ROE=-2786% 的净资产趋零爆炸值），并统计亏损年数；
    稳定性 CV 在裁剪到 [-100,100] 后计算。无任何有效 ROE 时返回 None，不伪造。
    返回 {years, median, loss_years, cv, latest, latest_year}，供 scorer 基本面维融合。
    """
    pairs = [(x.get("year"), x.get("roe")) for x in (rows or [])
             if isinstance(x.get("roe"), (int, float))]
    if not pairs:
        return None
    vals = [roe for _, roe in pairs]
    med = statistics.median(vals)
    loss_years = sum(1 for v in vals if v < 0)
    clipped = [max(-100.0, min(100.0, v)) for v in vals]
    mean_clipped = statistics.mean(clipped)
    cv = round(statistics.pstdev(clipped) / abs(mean_clipped), 2) if mean_clipped else None
    return {
        "years": len(vals),
        "median": round(med, 2),
        "loss_years": loss_years,
        "cv": cv,
        "latest": vals[-1],
        "latest_year": pairs[-1][0],
        # 最后两个年报（年升序），供 scorer 连续亏损护栏判断年份连续性与双负
        "last_two": [{"year": y, "roe": roe} for y, roe in pairs[-2:]],
    }


def amplitude_from_arrays(dates, highs, lows, start_date, end_date):
    """对已落地的 high/low 序列按 [start,end]（含端点）计算振幅；区间无数据返回 None。"""
    hi = None
    lo = None
    for d, h, l in zip(dates or [], highs or [], lows or []):
        if d < start_date or d > end_date:
            continue
        if hi is None or h > hi:
            hi = h
        if lo is None or l < lo:
            lo = l
    return _amp_from_hl(hi, lo)


def centers_complete(centers):
    """中枢完成：所有应上市年份 center 非空，且第 1 年必须有值。"""
    if not centers:
        return False
    c1 = centers.get("1")
    if not c1 or c1.get("center") is None:
        return False
    for n in range(1, 11):
        c = centers.get(str(n))
        if c is None:
            return False
        if c.get("status") == "failed":
            return False
        if c.get("listed") and c.get("center") is None:
            return False
    return True


# --------------------------------------------------------------------------
# 交易计划价：近十年最低年最高价 H 反推（次新股按实际有效年份同逻辑）
# --------------------------------------------------------------------------

# (字段, 除数)：买入 H/1.2、一次补仓 H/1.44、二次补仓 H/1.73、止盈 H/1.1
PLAN_PRICE_DIVISORS = (
    ("buy_target", 1.2),
    ("add1", 1.44),
    ("add2", 1.73),
    ("sell_target", 1.1),
)


def _valid_annual_highs(centers):
    """centers 中 status=ok 且 high 有值的年最高价（次新股按上市以来实际年份）。"""
    out = []
    for entry in (centers or {}).values():
        high = entry.get("high")
        if entry.get("status") == "ok" and high is not None:
            out.append(float(high))
    return out


def min_annual_high(centers):
    """近十年（实际有效年份）中最低的年最高价 H；无任何有效年份时返回 None。"""
    highs = _valid_annual_highs(centers)
    return min(highs) if highs else None


def plan_prices(centers):
    """按 H/系数 测算买入/补仓/止盈四个计划价。

    次新股同逻辑：有几个有效年 high 就用几个，H 取其中最小值；
    一个有效年 high 都没有时四个价全部为 None（宁缺毋滥）。
    返回 {min_high, valid_years, buy_target, add1, add2, sell_target}。
    """
    highs = _valid_annual_highs(centers)
    result = {
        "min_high": None,
        "valid_years": len(highs),
        "buy_target": None,
        "add1": None,
        "add2": None,
        "sell_target": None,
    }
    if not highs:
        return result
    h = min(highs)
    result["min_high"] = round(h, 2)
    for field, divisor in PLAN_PRICE_DIVISORS:
        result[field] = round(h / divisor, 2)
    return result


def _to_num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if np.isfinite(x) else None


def roll_centers_year(centers, current_year, n_years=10):
    """把 centers 序列按自然年对齐到 current_year（跨年时整体平移）。

    依据每个 entry 自带的 year 重新落位，正确处理一次跨多年；窗口外的老年份丢弃，
    缺口年份补 not_listed 空条目。返回是否发生了平移。
    """
    if not centers:
        return False
    y1 = (centers.get("1") or {}).get("year")
    if y1 is None or int(current_year) <= int(y1):
        return False
    old = list(centers.values())
    new = {}
    for n in range(1, n_years + 1):
        year = int(current_year) - n + 1
        src = next((e for e in old if e.get("year") == year), None)
        new[str(n)] = dict(src) if src else _empty_entry(year)
    centers.clear()
    centers.update(new)
    return True


def roll_yearly_amplitude(ya, old_year, current_year, n_years=10):
    """跨年时把逐年振幅（键为年序）整体向更老年偏移，新当年置 None。"""
    if not ya or old_year is None or int(current_year) <= int(old_year):
        return False
    diff = int(current_year) - int(old_year)
    new = dict((str(n), None) for n in range(1, n_years + 1))
    for n in range(1, n_years + 1):
        src = n - diff
        if src >= 1:
            new[str(n)] = ya.get(str(src))
    ya.clear()
    ya.update(new)
    return True


def roll_yearly_drawdown(yd, old_year, current_year, n_years=10):
    """跨年时把逐年最大回撤（键为年序）整体向更老年偏移，新当年置 None。"""
    if not yd or old_year is None or int(current_year) <= int(old_year):
        return False
    diff = int(current_year) - int(old_year)
    new = dict((str(n), None) for n in range(1, n_years + 1))
    for n in range(1, n_years + 1):
        src = n - diff
        if src >= 1:
            new[str(n)] = yd.get(str(src))
    yd.clear()
    yd.update(new)
    return True


def apply_daily_quote(rec, quote, current_year, n_years=10):
    """用当日实时行情增量更新「当年」中枢与年内振幅，避免已完成的股票
    centers/metrics 长期不刷新、年内高低停在历史全量计算日的问题。

    - 跨年：centers、逐年振幅与逐年最大回撤按自然年滚动；
    - 当年：用当日 high/low 与已存年内极值取 max/min，重算中枢、偏离与 ytd 振幅；
      最大回撤按收盘口径用当前价（盘中即最新成交价）与 ytd_dd_state 中年内最高收盘增量更新。
    仅更新当年；历史年份与需 N 日窗口的 d5..d250 仍由日线全量阶段计算。
    返回 True 表示记录被修改。
    """
    if not quote or not rec:
        return False
    centers = rec.get("centers")
    if not centers:
        return False
    qh = _to_num(quote.get("high"))
    ql = _to_num(quote.get("low"))
    if qh is None or ql is None:
        return False
    current_year = int(current_year)

    old_year = (centers.get("1") or {}).get("year")
    rolled = False
    if old_year is not None and current_year > int(old_year):
        rolled = roll_centers_year(centers, current_year, n_years)
        ya = rec.get("yearly_amplitude")
        if isinstance(ya, dict):
            roll_yearly_amplitude(ya, old_year, current_year, n_years)
        yd = rec.get("yearly_drawdown")
        if isinstance(yd, dict):
            roll_yearly_drawdown(yd, old_year, current_year, n_years)

    entry = centers.get("1") or _empty_entry(current_year)
    if entry.get("center") is None:
        # 未做过全量中枢的新股交给 centers 阶段用日线构建；
        # 仅当是跨年滚动出来的空当年（老股票）时才用当日行情初始化。
        if not rolled:
            return False
        high, low = qh, ql
    else:
        high = max(_to_num(entry.get("high")) or qh, qh)
        low = min(_to_num(entry.get("low")) or ql, ql)

    price = _to_num(rec.get("price"))
    centers["1"] = _center_entry(current_year, high, low, price)

    amp = _amp_from_hl(high, low)
    wins = rec.get("amplitude_windows")
    if isinstance(wins, dict):
        wins["ytd"] = amp
    rec["amplitude_1y_pct"] = amp
    ya = rec.get("yearly_amplitude")
    if isinstance(ya, dict):
        ya["1"] = amp

    # 年最大回撤（收盘口径）日内增量：ytd_dd_state 存当年截至上一交易日的最高收盘。
    # 仅在 metrics 全量阶段已建过 yearly_drawdown 的记录上增量；缺状态且非跨年时不伪造，
    # 留给下一次日线全量重算（force_deriv / 回填）补齐。
    yd = rec.get("yearly_drawdown")
    if isinstance(yd, dict) and price is not None and price > 0:
        dd_state = rec.get("ytd_dd_state")
        need_init = (
            rolled
            or not isinstance(dd_state, dict)
            or int(dd_state.get("year") or 0) != current_year
        )
        if need_init:
            if rolled:
                # 跨年首个行情：以当前价作为新年最高收盘起点，当日回撤 0
                rec["ytd_dd_state"] = {"year": current_year,
                                       "peak_close": round(float(price), 4)}
                yd["1"] = 0.0
        else:
            peak = max(float(dd_state.get("peak_close") or 0.0), float(price))
            dd_state["peak_close"] = round(peak, 4)
            dd_state["year"] = current_year
            dd = round((float(price) / peak - 1.0) * 100.0, 2)
            prev = yd.get("1")
            yd["1"] = dd if prev is None else min(float(prev), dd)
    return True


# --------------------------------------------------------------------------
# 技术指标
# --------------------------------------------------------------------------

def _last(series, ndigits=None):
    v = series.iloc[-1]
    if v is None or np.isnan(v):
        return None
    return round(float(v), ndigits) if ndigits is not None else float(v)


def compute_technicals(df, current_amount_yi=None, price=None):
    """返回 technical 结构；数据不足的项为 None。"""
    if df is None or len(df) < 5:
        return None

    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    amount_yuan = df["amount"].astype(float)
    n = len(df)
    cur_price = price if price is not None else _last(close)

    # ---- 均线 ----
    ma_vals = {}
    ma_dev = {}
    for w in (5, 10, 20, 60, 120, 250):
        key = "ma%d" % w
        if n >= w:
            ma = round(float(close.rolling(w).mean().iloc[-1]), 2)
            ma_vals[key] = ma
            if cur_price is not None and ma:
                ma_dev[key] = round((cur_price / ma - 1.0) * 100.0, 2)
            else:
                ma_dev[key] = None
        else:
            ma_vals[key] = None
            ma_dev[key] = None

    # ---- RSI14（Wilder）----
    rsi14 = None
    if n >= 15:
        delta = close.diff()
        gain = delta.clip(lower=0.0)
        loss = -delta.clip(upper=0.0)
        avg_gain = gain.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean()
        avg_loss = loss.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean()
        ag = float(avg_gain.iloc[-1])
        al = float(avg_loss.iloc[-1])
        if al == 0:
            rsi14 = 100.0 if ag > 0 else 50.0
        else:
            rsi14 = 100.0 - 100.0 / (1.0 + ag / al)
        rsi14 = round(rsi14, 2)

    # ---- MACD ----
    dif_v = dea_v = hist_v = None
    if n >= 26:
        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        dif = ema12 - ema26
        dea = dif.ewm(span=9, adjust=False).mean()
        hist = 2.0 * (dif - dea)
        dif_v = round(float(dif.iloc[-1]), 3)
        dea_v = round(float(dea.iloc[-1]), 3)
        hist_v = round(float(hist.iloc[-1]), 3)

    # ---- 区间涨跌幅 ----
    def chg(w):
        if n > w:
            base = float(close.iloc[-1 - w])
            if base:
                return round((float(close.iloc[-1]) / base - 1.0) * 100.0, 2)
        return None

    # ---- 年化波动率 ----
    logret = np.log(close / close.shift(1))

    def vol(w):
        if n > w:
            v = float(logret.rolling(w).std(ddof=1).iloc[-1])
            if not np.isnan(v):
                return round(v * np.sqrt(252.0) * 100.0, 2)
        return None

    # ---- ATR14（Wilder）----
    atr14 = None
    if n >= 15:
        prev_close = close.shift(1)
        tr = pd.concat(
            [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
        ).max(axis=1)
        atr = tr.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14).mean()
        atr14 = round(float(atr.iloc[-1]), 2)

    # ---- 窗口高低点 ----
    def hi(w):
        return round(float(high.iloc[-w:].max()), 2) if n >= w else None

    def lo(w):
        return round(float(low.iloc[-w:].min()), 2) if n >= w else None

    # ---- 成交额（转为亿）----
    amount_yi = amount_yuan / 1e8

    def avg_amt(w):
        if n >= w:
            v = amount_yi.iloc[-w:].mean()
            if v is not None and not np.isnan(v):
                return round(float(v), 2)
        return None

    avg5, avg20, avg60 = avg_amt(5), avg_amt(20), avg_amt(60)
    amt_vs20 = round(current_amount_yi / avg20, 2) if (current_amount_yi and avg20) else None
    amt_vs60 = round(current_amount_yi / avg60, 2) if (current_amount_yi and avg60) else None

    technical = {
        "ma": {
            "ma5": ma_vals["ma5"], "ma10": ma_vals["ma10"], "ma20": ma_vals["ma20"],
            "ma60": ma_vals["ma60"], "ma120": ma_vals["ma120"], "ma250": ma_vals["ma250"],
            "dev": {
                "ma5": ma_dev["ma5"], "ma10": ma_dev["ma10"], "ma20": ma_dev["ma20"],
                "ma60": ma_dev["ma60"], "ma120": ma_dev["ma120"], "ma250": ma_dev["ma250"],
            },
        },
        "momentum": {
            "rsi14": rsi14, "dif": dif_v, "dea": dea_v, "macd_hist": hist_v,
            "chg_20": chg(20), "chg_60": chg(60), "chg_120": chg(120),
        },
        "volatility": {
            "vol_20_ann": vol(20), "vol_60_ann": vol(60), "atr14": atr14,
            "high_20": hi(20), "low_20": lo(20), "high_60": hi(60), "low_60": lo(60),
        },
        "volume": {
            "avg_amt_5": avg5, "avg_amt_20": avg20, "avg_amt_60": avg60,
            "amt_vs_20": amt_vs20, "amt_vs_60": amt_vs60,
        },
    }
    return technical


def technical_complete(technical):
    if not technical:
        return False
    return all(k in technical for k in ("ma", "momentum", "volatility", "volume"))
