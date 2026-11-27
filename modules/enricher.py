"""后台补齐：单 worker 线程，三阶段（centers/technical/fundamental），断点续跑。

核心构建函数既可由 worker 线程调用，也可由单线程脚本直接调用。
BaoStock 登录由调用入口负责（worker 线程或脚本），保证全程同一线程。
"""

import queue
import threading

from . import calculator, fetcher, scorer, storage


# --------------------------------------------------------------------------
# 记录骨架
# --------------------------------------------------------------------------

def blank_record(code):
    symbol = fetcher.bs_to_symbol(code)
    return {
        "code": code,
        "symbol": symbol,
        "name": None,
        "board": fetcher.board_of_symbol(symbol),
        "industry": None,
        "trade_date": None,
        "quote_time": None,
        "price": None,
        "prev_close": None,
        "change_pct": None,
        "high": None,
        "low": None,
        "amount_yi": None,
        "turnover_pct": None,
        "mcap_yi": None,
        "float_mcap_yi": None,
        "pe": None,
        "pb": None,
        "total_shares_yi": None,
        "float_shares_yi": None,
        "revenue_ttm_yi": None,
        "net_profit_ttm_yi": None,
        "amplitude_1y_pct": None,
        "turnover_avg": None,
        "amplitude_windows": None,
        "yearly_amplitude": None,
        "yearly_drawdown": None,
        "ytd_dd_state": None,
        "centers_mode": "calendar_year_by_offset",
        "centers": {},
        "technical": None,
        "fundamental_detail": None,
        "score": {},
        "sources": {},
        "updated_at": {},
    }


def apply_quote(rec, quote):
    if not quote:
        return rec
    mapping = (
        ("name", "name"), ("trade_date", "trade_date"), ("quote_time", "quote_time"),
        ("price", "price"), ("prev_close", "prev_close"), ("change_pct", "change_pct"),
        ("high", "high"), ("low", "low"), ("amount_yi", "amount_yi"),
        ("turnover_pct", "turnover_pct"), ("mcap_yi", "mcap_yi"),
        ("float_mcap_yi", "float_mcap_yi"), ("pe", "pe"), ("pb", "pb"),
        ("total_shares_yi", "total_shares_yi"), ("float_shares_yi", "float_shares_yi"),
    )
    for rk, qk in mapping:
        v = quote.get(qk)
        if v is not None:
            rec[rk] = v
    if not rec.get("name"):
        rec["name"] = quote.get("name")
    rec.setdefault("sources", {})["quote"] = "tencent"
    rec.setdefault("updated_at", {})["quote"] = storage.now_iso()
    return rec


# --------------------------------------------------------------------------
# 状态工具
# --------------------------------------------------------------------------

def _module_state(state="pending", reason=None):
    return {
        "state": state,
        "last_success": storage.now_iso() if state == "done" else None,
        "last_failure": storage.now_iso() if state == "failed" else None,
        "fail_reason": reason,
        "retries": 0,
        "consecutive_failures": 0,
    }


def set_module(status_doc, code, module, state, reason=None):
    stocks = status_doc.setdefault("stocks", {})
    entry = stocks.setdefault(code, {})
    prev = entry.get(module) or {}
    cur = {
        "state": state,
        "last_success": prev.get("last_success"),
        "last_failure": prev.get("last_failure"),
        "fail_reason": prev.get("fail_reason"),
        "retries": prev.get("retries", 0),
        "consecutive_failures": prev.get("consecutive_failures", 0),
    }
    now = storage.now_iso()
    if state == "done":
        cur["last_success"] = now
        cur["consecutive_failures"] = 0
        cur["fail_reason"] = None
    elif state == "failed":
        cur["last_failure"] = now
        cur["fail_reason"] = reason
        cur["retries"] = prev.get("retries", 0) + 1
        cur["consecutive_failures"] = prev.get("consecutive_failures", 0) + 1
    entry[module] = cur
    return cur


# --------------------------------------------------------------------------
# 代码池解析
# --------------------------------------------------------------------------

def resolve_codes(cfg, trade_date=None):
    u = cfg.get("universe", {})
    mode = u.get("mode", "seed")
    if mode == "seed":
        return [fetcher.normalize_code(c) for c in u.get("seed_codes", [])]
    if mode == "index":
        codes = _index_codes(u.get("index", "000300"))
        if codes:
            return codes
        storage.log("指数成分获取失败，回退 seed")
        return [fetcher.normalize_code(c) for c in u.get("seed_codes", [])]
    if mode == "full":
        return _full_a_codes(trade_date)
    return [fetcher.normalize_code(c) for c in u.get("seed_codes", [])]


def _index_codes(index_symbol):
    try:
        import akshare as ak
        df = ak.index_stock_cons(symbol=index_symbol)
        col = "品种代码" if "品种代码" in df.columns else df.columns[0]
        codes = []
        for v in df[col].tolist():
            codes.append(fetcher.normalize_code(str(v)))
        storage.log("指数 %s 成分 %d 只" % (index_symbol, len(codes)))
        return codes
    except Exception as exc:  # noqa: BLE001
        storage.log("AkShare 指数成分失败: %s" % exc)
        return []


def _full_a_codes(trade_date):
    # AkShare 全 A 名单优先（BaoStock query_all_stock 单次仅返回约 4000 行，会截断）
    try:
        import akshare as ak
        df = ak.stock_info_a_code_name()
        codes = []
        for v in df["code"].tolist():
            symbol = str(v)
            if fetcher.board_of_symbol(symbol) != "未知":
                codes.append(fetcher.normalize_code(symbol))
        storage.log("全 A 入池 %d 只（AkShare）" % len(codes))
        if len(codes) >= 5000:
            return codes
        storage.log("AkShare 名单不足 5000，回退其他来源")
    except Exception as exc:  # noqa: BLE001
        storage.log("AkShare 全 A 名单失败: %s，回退 BaoStock" % exc)

    try:
        import baostock as bs
        rs = bs.query_all_stock(day=trade_date)
        codes = []
        while rs.next():
            row = rs.get_row_data()
            code = row[0]
            symbol = fetcher.bs_to_symbol(code)
            if fetcher.board_of_symbol(symbol) != "未知":
                codes.append(fetcher.normalize_code(code))
        storage.log("全 A 入池 %d 只（BaoStock）" % len(codes))
        if len(codes) >= 5000:
            return codes
    except Exception as exc:  # noqa: BLE001
        storage.log("全 A 列表失败: %s" % exc)
    cached = (storage.load_data_doc_safe() or {}).get("stocks") or []
    cached_codes = sorted({row["code"] for row in cached if row.get("code")})
    if len(cached_codes) >= 5000:
        storage.log("上游名单不可用/不完整，使用已验证全 A 缓存名单 %d 只；新上市股票待名单恢复后补入"
                    % len(cached_codes))
        return cached_codes
    return []


def ordered_codes(codes, pool_doc):
    """关注池优先，其余保持原顺序并去重。"""
    watch = set(pool_doc.get("codes", []))
    head = [c for c in codes if c in watch]
    tail = [c for c in codes if c not in watch]
    seen = set()
    out = []
    for c in head + tail:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


# --------------------------------------------------------------------------
# 行业映射（全市场，当日缓存）
# --------------------------------------------------------------------------

def ensure_industry_map():
    """返回 {bs_code: 行业}；当日缓存直接复用，否则向 BaoStock 重新取全量。

    在 worker 线程内调用（BaoStock 单会话）。失败时回退旧缓存，再不行返回 {}。
    """
    cached = storage.load_json(storage.INDUSTRY_PATH, default=None)
    today = storage.today()
    if cached and str(cached.get("updated_at", ""))[:10] == today and cached.get("map"):
        return cached.get("map") or {}
    try:
        fresh = fetcher.fetch_industry_map_baostock()
    except Exception as exc:  # noqa: BLE001
        storage.log("行业映射获取异常: %s" % exc)
        fresh = {}
    # BaoStock 不含 920 号段北交所新股，用东财行业补缺（不覆盖已有证监会分类）
    em_patch = {}
    try:
        em_patch = fetcher.fetch_industry_map_bj()
    except Exception as exc:  # noqa: BLE001
        storage.log("东财行业补丁获取异常: %s" % exc)
    if em_patch:
        for code, ind in em_patch.items():
            fresh.setdefault(code, ind)
    if fresh:
        storage.save_json_atomic(storage.INDUSTRY_PATH, {
            "updated_at": storage.now_iso(),
            "source": "baostock+eastmoney" if em_patch else "baostock",
            "map": fresh,
        })
        storage.log("行业映射已更新 %d 只（东财补 %d）" % (len(fresh), len(em_patch)))
        return fresh
    return (cached or {}).get("map") or {}


# --------------------------------------------------------------------------
# 主构建
# --------------------------------------------------------------------------

def run_build(cfg, codes=None, phases=("centers",), mode="batch", limit=None, status_doc=None):
    """执行一次构建。调用前须已完成 BaoStock 登录（同一线程）。

    phases: 任意子集，顺序 centers/technical/metrics/fundamental。
    metrics 阶段计算多周期换手率均值与振幅，并落地近 5 年 high/low 序列。
    """
    src_cfg = cfg.get("sources", {})
    enrich_cfg = cfg.get("enrich", {})
    timeout = src_cfg.get("request_timeout", 30)
    quote_batch = src_cfg.get("quote_batch_size", 80)

    if status_doc is None:
        status_doc = storage.load_status_safe(default=storage.new_status_doc())

    # 已有数据（保留上一轮 + 断点续跑基础）
    prev_doc = storage.load_data_doc_safe() or {}
    prev_map = {r["code"]: r for r in prev_doc.get("stocks", [])}

    if codes is None:
        codes = resolve_codes(cfg)
    pool_doc = storage.load_json(storage.POOL_PATH, default=storage.new_pool_doc())
    codes = ordered_codes(codes, pool_doc)
    # 批次模式：本轮任一阶段未完成的股票优先，保证每次"补齐一批"都向前推进，
    # 而不是反复处理列表最前面的同几只
    if limit and mode == "batch" and phases:
        pending = [c for c in codes
                   if any(not _module_done(status_doc, c, m) for m in phases)]
        pending_set = set(pending)
        codes = pending + [c for c in codes if c not in pending_set]
    if limit:
        codes = codes[:limit]

    # 数据集标签：批次/恢复任务沿用上一轮的 universe（full 等），不被 mode 覆盖
    universe_label = prev_doc.get("universe") or mode
    task = status_doc["task"]
    task.update({
        "running": True, "paused": False, "stop_requested": False, "mode": mode,
        "started_at": storage.now_iso(), "last_error": None,
        "processed": 0, "succeeded": 0, "failed": 0, "skipped": 0,
    })
    if phases:
        task["phase"] = phases[0]

    # 1) 批量实时行情
    storage.log("获取实时行情 %d 只" % len(codes))
    quotes = fetcher.fetch_tencent_quotes(codes, timeout=timeout, batch_size=quote_batch)

    # 行情年份
    years = [q.get("trade_date")[:4] for q in quotes.values() if q.get("trade_date")]
    current_year = int(max(years)) if years else int(storage.today()[:4])

    # 行情衍生指标（年中枢/技术面/多周期振幅）随每个交易日变化，不能标记 done 后就永久
    # 跳过——否则年内高低、均线、RSI 等会停在历史上唯一一次全量计算日。刷新行情时若数据
    # 交易日相对上次衍生重算已推进，则本轮强制全量重算一次；当天重复刷新只走当日行情增量。
    latest_td = ""
    for q in quotes.values():
        td = q.get("trade_date")
        if td and td > latest_td:
            latest_td = td
    force_deriv = bool(
        mode == "refresh" and latest_td
        and latest_td != (status_doc.get("deriv_trade_date") or ""))

    # 全量记录底座：先继承上一轮全部股票，再叠加本轮目标，
    # 批次/恢复任务只处理部分股票时，持久化也绝不能丢掉其余股票
    rec_by_code = dict(prev_map)
    for c in codes:
        rec_by_code.setdefault(c, blank_record(c))

    # 本轮各模块是否仍有待抓股票，决定日线回溯长度（尽量少拉数据）
    # force_deriv 时三个行情衍生模块一律重算
    centers_need = "centers" in phases and (force_deriv or any(
        not _module_done(status_doc, c, "centers") for c in codes))
    # metrics 待办：模块未完成，或旧记录缺少逐年振幅/逐年最大回撤（后加的衍生字段）
    metrics_need = "metrics" in phases and (force_deriv or any(
        not _module_done(status_doc, c, "metrics")
        or not (rec_by_code.get(c) or {}).get("yearly_amplitude")
        or not (rec_by_code.get(c) or {}).get("yearly_drawdown")
        for c in codes))
    tech_need = "technical" in phases and (force_deriv or any(
        not _module_done(status_doc, c, "technical") for c in codes))
    if centers_need or metrics_need:
        hist_year = current_year - 9      # 10 年自然年中枢 / 10 年逐年振幅
    elif tech_need:
        hist_year = current_year - 2      # 技术指标最多 250 日线
    else:
        hist_year = current_year - 1
    start_date = "%04d-01-01" % hist_year

    # 行业映射：全市场一次取，当日缓存；无论哪个阶段都把行业写到每条记录
    industry_map = ensure_industry_map()
    if industry_map:
        for c in codes:
            ind = industry_map.get(c)
            if ind:
                rec_by_code[c]["industry"] = ind

    batch_size = int(enrich_cfg.get("batch_size", 200))
    max_fail = int(enrich_cfg.get("max_consecutive_failures", 3))
    batch_interval = int(enrich_cfg.get("batch_interval_sec", 5))

    interrupted = False
    for idx, code in enumerate(codes):
        # 与外部写入（pause/shutdown）同步控制位
        if _sync_controls(status_doc):
            interrupted = True
            break

        rec = rec_by_code[code]
        quote = quotes.get(code)
        apply_quote(rec, quote)
        # 已完成的股票日常不再拉日线，这里用当日行情滚动更新当年中枢/偏离/年内振幅，
        # 保证刷新行情后年内高低随最新交易日推进（含跨年滚动）
        calculator.apply_daily_quote(rec, quote, current_year)

        # 断点续跑：已完成的模块不再重复抓取；metrics 在缺逐年振幅时也需补算。
        # force_deriv（数据日推进后的刷新）时，行情衍生模块对所有股票强制重算。
        centers_pending = ("centers" in phases and (
            force_deriv or not _module_done(status_doc, code, "centers")))
        tech_pending = ("technical" in phases and (
            force_deriv or not _module_done(status_doc, code, "technical")))
        metrics_pending = ("metrics" in phases and (
            force_deriv or not _module_done(status_doc, code, "metrics")
            or not rec.get("yearly_amplitude")
            or not rec.get("yearly_drawdown")))
        fund_pending = ("fundamental" in phases and not _module_done(status_doc, code, "fundamental"))

        # 日线一次（供 centers + technical + metrics），相关模块均已完成则跳过
        df = None
        history_source = "sina"
        if centers_pending or tech_pending or metrics_pending:
            got = fetcher.fetch_daily(code, start_date, rec.get("trade_date"),
                                      retries=src_cfg.get("retries", 2),
                                      return_source=True)
            if got:
                df, history_source = got

        ok_any = False

        if "centers" in phases:
            if not centers_pending:
                pass  # 已完成，续跑跳过
            elif df is not None:
                centers = calculator.build_centers(df, rec.get("price"), current_year)
                rec["centers"] = centers
                rec["amplitude_1y_pct"] = calculator.compute_amplitude(df, current_year)
                rec.setdefault("sources", {})["history"] = history_source
                rec.setdefault("updated_at", {})["centers"] = storage.now_iso()
                if calculator.centers_complete(centers):
                    set_module(status_doc, code, "centers", "done")
                    ok_any = True
                else:
                    set_module(status_doc, code, "centers", "failed", reason="incomplete")
            else:
                mod = (status_doc.get("stocks", {}).get(code, {}).get("centers") or {})
                if mod.get("consecutive_failures", 0) + 1 >= max_fail:
                    set_module(status_doc, code, "centers", "skipped", reason="max_failures")
                    task["skipped"] += 1
                else:
                    set_module(status_doc, code, "centers", "failed", reason="fetch_failed")

        if "technical" in phases:
            if not tech_pending:
                pass  # 已完成，续跑跳过
            elif df is not None:
                technical = calculator.compute_technicals(df, rec.get("amount_yi"), rec.get("price"))
                if technical:
                    rec["technical"] = technical
                    rec.setdefault("updated_at", {})["technical"] = storage.now_iso()
                    set_module(status_doc, code, "technical", "done")
                    ok_any = True
                elif _failures(status_doc, code, "technical") + 1 >= max_fail:
                    set_module(status_doc, code, "technical", "skipped", reason="max_failures")
                    task["skipped"] += 1
                else:
                    set_module(status_doc, code, "technical", "failed", reason="insufficient")
            elif _failures(status_doc, code, "technical") + 1 >= max_fail:
                set_module(status_doc, code, "technical", "skipped", reason="max_failures")
                task["skipped"] += 1
            else:
                set_module(status_doc, code, "technical", "failed", reason="no_history")

        if "metrics" in phases:
            if not metrics_pending:
                pass  # 已完成，续跑跳过
            elif df is not None:
                turnover_avg = calculator.compute_turnover_avg(df)
                amp_windows = calculator.compute_amp_windows(df, current_year)
                yearly_amplitude = calculator.compute_yearly_amplitudes(df, current_year, 10)
                yearly_drawdown = calculator.compute_yearly_drawdowns(df, current_year, 10)
                rec["turnover_avg"] = turnover_avg
                rec["amplitude_windows"] = amp_windows
                rec["yearly_amplitude"] = yearly_amplitude
                rec["yearly_drawdown"] = yearly_drawdown
                # 当年最高收盘状态：供 apply_daily_quote 盘中增量更新年最大回撤
                rec["ytd_dd_state"] = calculator.compute_ytd_dd_state(df, current_year)
                # 落地近 5 年 high/low 序列，供首页“自定义区间振幅”离线计算
                tail = calculator.price_hist_tail(df, current_year)
                if tail:
                    try:
                        storage.save_json_atomic(storage.price_hist_path(code), {
                            "code": code,
                            "updated_at": storage.now_iso(),
                            "trade_date": rec.get("trade_date"),
                            "current_year": current_year,
                            "dates": tail["dates"],
                            "high": tail["high"],
                            "low": tail["low"],
                        })
                    except Exception as exc:  # noqa: BLE001
                        storage.log("价格序列落地失败 %s: %s" % (code, exc))
                    # V3：近 5 年价格分位，数据生成端统一口径；不足 3 个自然年给 None
                    rec["price_pct_5y"], _ = calculator.price_percentile_5y(
                        tail["dates"], tail["high"], tail["low"], rec.get("price"))
                else:
                    rec["price_pct_5y"] = None
                # 近10年月末收盘价月线（首页「10年股价」列）：复用本批日线同车落地，零新增抓取；
                # 次新股按实际上市月数，整月停牌自然缺省，失败只记日志不影响主流程
                monthly = calculator.monthly_close_points(df)
                if monthly:
                    try:
                        storage.save_json_atomic(storage.monthly_hist_path(code), {
                            "code": code,
                            "updated_at": storage.now_iso(),
                            "trade_date": rec.get("trade_date"),
                            "source": history_source,
                            "adjust": "qfq",
                            "points": monthly,
                        })
                    except Exception as exc:  # noqa: BLE001
                        storage.log("月线缓存落地失败 %s: %s" % (code, exc))
                rec.setdefault("sources", {})["metrics"] = history_source
                rec.setdefault("updated_at", {})["metrics"] = storage.now_iso()
                if amp_windows.get("ytd") is not None or amp_windows.get("d5") is not None:
                    set_module(status_doc, code, "metrics", "done")
                    ok_any = True
                elif _failures(status_doc, code, "metrics") + 1 >= max_fail:
                    set_module(status_doc, code, "metrics", "skipped", reason="max_failures")
                    task["skipped"] += 1
                else:
                    set_module(status_doc, code, "metrics", "failed", reason="insufficient")
            elif _failures(status_doc, code, "metrics") + 1 >= max_fail:
                set_module(status_doc, code, "metrics", "skipped", reason="max_failures")
                task["skipped"] += 1
            else:
                set_module(status_doc, code, "metrics", "failed", reason="no_history")

        if "fundamental" in phases:
            if not fund_pending:
                # 模块已完成但最新报告期 ROE 仍空（如 *ST 中报无加权 ROE）：
                # 不全量重抓，仅用东财单接口轻量重试；新报告期披露后即可自动补上
                fd_done = rec.get("fundamental_detail") or {}
                prof = fd_done.get("profitability") or {}
                if prof.get("roe") is None:
                    roe = fetcher.fetch_latest_roe_eastmoney(
                        code, period=fd_done.get("report_period"),
                        trade_date=rec.get("trade_date"))
                    if roe is not None:
                        fd_done.setdefault("profitability", {})["roe"] = roe
                        fd_done["_roe_source"] = "eastmoney"
                        ok_any = True
            else:
                fund = fetcher.fetch_fundamentals(code, rec.get("trade_date"),
                                                  retries=src_cfg.get("retries", 2))
                if fund:
                    # 新浪财务缺流通股本时，用实时行情补齐
                    scale = fund.setdefault("scale", {})
                    if scale.get("float_shares_yi") is None:
                        scale["float_shares_yi"] = rec.get("float_shares_yi")
                    if scale.get("total_shares_yi") is None:
                        scale["total_shares_yi"] = rec.get("total_shares_yi")
                    rec["fundamental_detail"] = fund
                    rec["revenue_ttm_yi"] = (fund.get("scale") or {}).get("revenue_ttm_yi")
                    rec["net_profit_ttm_yi"] = (fund.get("scale") or {}).get("net_profit_ttm_yi")
                    rec.setdefault("sources", {})["fundamental"] = fund.get("_source", "baostock")
                    rec.setdefault("updated_at", {})["fundamental"] = storage.now_iso()
                    set_module(status_doc, code, "fundamental", "done")
                    ok_any = True
                elif _failures(status_doc, code, "fundamental") + 1 >= max_fail:
                    set_module(status_doc, code, "fundamental", "skipped", reason="max_failures")
                    task["skipped"] += 1
                else:
                    set_module(status_doc, code, "fundamental", "failed", reason="fetch_failed")

        # V3：老记录或本批跳过 metrics 时，从已落地的 5 年序列懒补算分位，
        # 保证护栏输入不缺失；无序列文件则显式 None（由兜底护栏按保守口径处理）
        if "price_pct_5y" not in rec:
            hist = storage.load_json(storage.price_hist_path(code), default=None)
            if hist and hist.get("dates"):
                rec["price_pct_5y"], _ = calculator.price_percentile_5y(
                    hist["dates"], hist.get("high") or [], hist.get("low") or [],
                    rec.get("price"))
            else:
                rec["price_pct_5y"] = None

        # V6：10 年年度中枢分位 + ROE 十年质量。派生指标在评分前始终重算，
        # 不跟随模块 done 状态，避免跨交易日后 centers/roe_history 已更新而评分输入陈旧；
        # 有效年数不足或无历史文件一律 None，由 scorer 回退旧口径，不伪造
        rec["price_pct_10y"], _ = calculator.price_percentile_10y(
            rec.get("centers"), rec.get("price"))
        roe_hist = storage.load_json(storage.roe_history_path(code), default=None)
        rec["roe_quality"] = calculator.roe_quality_summary((roe_hist or {}).get("rows"))

        # V9：次新股（有效自然年<3）十年分位不可得，改用「上市以来」真实日线序列
        # 算分位与高点回撤；评分前始终重算，无序列文件显式 None，不伪造
        hist = storage.load_json(storage.price_hist_path(code), default=None)
        if hist and hist.get("dates"):
            rec["price_pct_ipo"], _ = calculator.price_percentile_since_ipo(
                hist["dates"], hist.get("high") or [], hist.get("low") or [],
                rec.get("price"))
            rec["drawdown_since_ipo"] = calculator.drawdown_since_ipo(
                hist.get("high") or [], rec.get("price"))
        else:
            rec["price_pct_ipo"] = None
            rec["drawdown_since_ipo"] = None

        # 评分（始终计算，便于排序）；传入数据日供停牌陈旧报价护栏判断
        rec["score"] = scorer.score_record(rec, data_trade_date=latest_td or None)

        task["processed"] += 1
        if ok_any:
            task["succeeded"] += 1

        # 断点：记录 last_code；每批持久化
        task["last_code"] = code
        if (idx + 1) % batch_size == 0 or (idx + 1) == len(codes):
            _persist(list(rec_by_code.values()), current_year, universe_label, status_doc)
            storage.log("进度 %d/%d 成功%d 失败%d 跳过%d" % (
                idx + 1, len(codes), task["succeeded"], task["failed"], task["skipped"]))
            if (idx + 1) < len(codes) and batch_interval:
                if _interruptible_sleep(batch_interval, status_doc):
                    storage.log("任务暂停/停止，已保存进度")
                    interrupted = True
                    break

    task["running"] = False
    task["finished_at"] = storage.now_iso()
    if interrupted and task.get("paused"):
        storage.log("任务已暂停，等待恢复")
    elif force_deriv and not interrupted:
        # 全量衍生重算完整跑完（未被暂停/停止），记录数据日；当天再刷新则跳过强制重算
        status_doc["deriv_trade_date"] = latest_td
        storage.log("行情衍生指标已全量更新至 %s" % latest_td)
    _persist(list(rec_by_code.values()), current_year, universe_label, status_doc)
    return status_doc


def _module_done(status_doc, code, module):
    entry = (status_doc.get("stocks", {}).get(code, {}) or {}).get(module) or {}
    return entry.get("state") == "done"


def _failures(status_doc, code, module):
    entry = (status_doc.get("stocks", {}).get(code, {}) or {}).get(module) or {}
    return entry.get("consecutive_failures", 0)


def _sync_controls(status_doc):
    """从落盘状态同步 paused / stop_requested（pause 与 shutdown 从其他入口写入）。

    返回 True 表示应当中断当前构建。
    """
    disk = storage.load_status_safe(default=storage.new_status_doc())
    disk_task = disk.get("task", {})
    task = status_doc.setdefault("task", {})
    task["paused"] = bool(disk_task.get("paused"))
    task["stop_requested"] = bool(disk_task.get("stop_requested"))
    return task["paused"] or task["stop_requested"]


def _interruptible_sleep(seconds, status_doc):
    """睡眠期间若被暂停/停止则提前返回 True。"""
    for _ in range(seconds):
        if _sync_controls(status_doc):
            return True
        threading.Event().wait(1)
    return False


def _persist(records, current_year, universe, status_doc):
    records_sorted = sorted(records, key=lambda r: r.get("score", {}).get("total", 0), reverse=True)
    data_doc = {
        "generated_at": storage.now_iso(),
        "trade_date": (records[0].get("trade_date") if records else None),
        "universe": universe,
        "year": current_year,
        "count": len(records_sorted),
        "stocks": records_sorted,
    }
    status_doc["updated_at"] = storage.now_iso()
    storage.save_json_atomic(storage.DATA_PATH, data_doc)
    storage.save_json_atomic(storage.STATUS_PATH, status_doc)


# --------------------------------------------------------------------------
# Worker 线程管理器
# --------------------------------------------------------------------------

class EnricherManager(object):
    def __init__(self, cfg):
        self.cfg = cfg
        self.q = queue.Queue()
        self._stop = threading.Event()
        self._last_job = None  # (job, payload)，供 resume 重新入队
        self.thread = threading.Thread(target=self._loop, name="enricher", daemon=True)

    def start(self):
        self.thread.start()

    def recover_if_crashed(self):
        """启动前检测上次异常退出：running=true 未落盘复位则纠正，避免永久 running。"""
        doc = storage.load_status_safe(default=storage.new_status_doc())
        task = doc["task"]
        if task.get("running"):
            task["running"] = False
            task["stop_requested"] = False
            prev_err = task.get("last_error")
            task["last_error"] = ("上次进程异常退出，任务已复位；" + prev_err) if prev_err else "上次进程异常退出，任务已复位"
            storage.save_json_atomic(storage.STATUS_PATH, doc)
            storage.log("检测到上次异常退出，running 已复位")

    # -- 提交 --
    def refresh(self):
        return self.q.put(("refresh", None))

    def enrich_batch(self, limit=None, phases=("centers", "technical", "metrics", "fundamental")):
        return self.q.put(("batch", {"limit": limit, "phases": list(phases)}))

    def enrich_all(self, phases=("centers", "technical", "metrics", "fundamental")):
        return self.q.put(("all", {"phases": list(phases)}))

    def pause(self):
        doc = storage.load_status_safe(default=storage.new_status_doc())
        doc["task"]["paused"] = True
        storage.save_json_atomic(storage.STATUS_PATH, doc)

    def resume(self):
        doc = storage.load_status_safe(default=storage.new_status_doc())
        doc["task"]["paused"] = False
        doc["task"]["stop_requested"] = False
        storage.save_json_atomic(storage.STATUS_PATH, doc)
        # 重新入队被暂停的任务，已完成模块会自动跳过
        if self._last_job and self._last_job[0] in ("refresh", "batch", "all"):
            self.q.put(self._last_job)

    def status(self):
        doc = storage.load_status_safe(default=storage.new_status_doc())
        task = doc.get("task", {})
        data = storage.load_data_doc_safe() or {}
        stocks = data.get("stocks", [])
        counts = {
            "total": len(stocks),
            "centers_done": sum(1 for r in stocks if calculator.centers_complete(r.get("centers"))),
            "tech_done": sum(1 for r in stocks if r.get("technical")),
            "metrics_done": sum(1 for r in stocks if r.get("amplitude_windows")),
            "fund_done": sum(1 for r in stocks if r.get("fundamental_detail")),
        }
        return {"task": task, "counts": counts,
                "trade_date": data.get("trade_date"), "generated_at": data.get("generated_at")}

    def shutdown(self):
        self._stop.set()
        doc = storage.load_status_safe(default=storage.new_status_doc())
        doc["task"]["stop_requested"] = True
        storage.save_json_atomic(storage.STATUS_PATH, doc)
        self.q.put(("stop", None))

    # -- 主循环 --
    def _loop(self):
        try:
            fetcher.bs_login()
            storage.log("enricher worker 已启动（BaoStock 已登录）")
        except Exception as exc:  # noqa: BLE001  黑名单等情况下改用新浪/腾讯，线程不能退出
            storage.log("enricher worker 已启动（BaoStock 不可用，仅用新浪/腾讯）: %s" % exc)
        try:
            while not self._stop.is_set():
                try:
                    job, payload = self.q.get(timeout=1)
                except queue.Empty:
                    continue
                if job == "stop":
                    break
                if job == "resume":
                    continue
                try:
                    self._dispatch(job, payload)
                except Exception as exc:  # noqa: BLE001
                    storage.log("任务异常: %s" % exc)
                    doc = storage.load_status_safe(default=storage.new_status_doc())
                    doc["task"]["running"] = False
                    doc["task"]["last_error"] = str(exc)
                    storage.save_json_atomic(storage.STATUS_PATH, doc)
        finally:
            fetcher.bs_logout()
            storage.log("enricher worker 已退出")

    def _dispatch(self, job, payload):
        payload = payload or {}
        self._last_job = (job, payload)
        phases = tuple(payload.get("phases") or ("centers",))
        if job == "refresh":
            codes = resolve_codes(self.cfg)
            # 数据日推进时全量重算三个行情衍生模块（force 由 run_build 内部判定）；
            # 当天重复刷新这些模块已 done，仅用当日行情增量更新，速度快
            run_build(self.cfg, codes=codes,
                      phases=("centers", "technical", "metrics"), mode="refresh")
        elif job == "batch":
            codes = resolve_codes(self.cfg)
            run_build(self.cfg, codes=codes, phases=phases, mode="batch",
                      limit=payload.get("limit") or self.cfg.get("enrich", {}).get("batch_size", 200))
        elif job == "all":
            codes = resolve_codes(self.cfg)
            run_build(self.cfg, codes=codes, phases=phases, mode="all")
