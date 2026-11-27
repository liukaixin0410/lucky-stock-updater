"""数据抓取：代码/板块工具、腾讯批量实时行情、BaoStock 历史日线。

BaoStock 会话为全局单例且非线程安全：本模块的 bs_* 函数只允许在单一
worker 线程（或单线程脚本）内串行调用。
"""

import math
import re
import threading

import pandas as pd
import requests

from . import storage

TENCENT_URL = "https://qt.gtimg.cn/q="

# AkShare 内部不支持超时，陈旧 keep-alive 可能无限 recv；对每次调用强制限时
AK_DAILY_TIMEOUT = 20.0
AK_STMT_TIMEOUT = 15.0
AK_IND_TIMEOUT = 20.0


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------

def with_timeout(func, timeout, retries=0):
    """在守护线程内执行 func 并 join(timeout)，防止 AkShare 无超时调用永久阻塞。

    成功返回 func 结果；超时或全部重试用尽时抛出最后一次异常（含 TimeoutError）。
    超时的线程无法强杀，作为守护线程留在后台，待 socket 自行报错后退出。
    """
    box = {}

    def run():
        try:
            box["result"] = func()
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    last_exc = None
    for _ in range(retries + 1):
        box.clear()
        th = threading.Thread(target=run, daemon=True)
        th.start()
        th.join(timeout)
        if th.is_alive():
            last_exc = TimeoutError("调用超过 %.0f 秒" % timeout)
        elif "result" in box:
            return box["result"]
        else:
            last_exc = box.get("error")
    if last_exc:
        raise last_exc
    raise TimeoutError("调用超过 %.0f 秒" % timeout)


def to_float(v):
    """安全转 float；空串/None/非数 → None。"""
    if v is None:
        return None
    s = str(v).strip()
    if s == "" or s in ("-", "--"):
        return None
    try:
        f = float(s)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def _exchange_prefix(symbol):
    """根据 6 位代码判定交易所前缀（sh/sz/bj）。"""
    s = str(symbol)
    if s.startswith(("600", "601", "603", "605", "688", "689")):
        return "sh"
    if s.startswith(("000", "001", "002", "003", "300", "301")):
        return "sz"
    if s.startswith(("4", "8", "920")):
        return "bj"
    # 兜底用首位
    if s.startswith("6"):
        return "sh"
    if s.startswith(("0", "3")):
        return "sz"
    return "sh"


def normalize_code(value):
    """统一为 BaoStock 形态，接受 '600000' / 'sh600000' / 'sh.600000'。"""
    raw = str(value).strip().lower()
    if "." in raw:
        prefix, symbol = raw.split(".", 1)
        return prefix + "." + symbol
    if raw[:2] in ("sh", "sz", "bj") and len(raw) >= 8:
        prefix, symbol = raw[:2], raw[2:]
        return prefix + "." + symbol
    symbol = raw
    return _exchange_prefix(symbol) + "." + symbol


def bs_to_symbol(code):
    return str(code).split(".", 1)[1] if "." in str(code) else str(code)


def bs_to_tencent(code):
    prefix, symbol = str(code).split(".", 1)
    return prefix + symbol


def board_of_symbol(symbol):
    s = str(symbol)
    if s.startswith(("688", "689")):
        return "科创板"
    if s.startswith(("300", "301")):
        return "创业板"
    if s.startswith(("600", "601", "603", "605")):
        return "主板"
    if s.startswith(("000", "001", "002", "003")):
        return "主板"
    if s.startswith(("4", "8", "920")):
        return "北交所"
    return "未知"


def board_of_code(code):
    return board_of_symbol(bs_to_symbol(code))


# --------------------------------------------------------------------------
# 腾讯批量实时行情
# --------------------------------------------------------------------------

def _parse_quote_payload(payload):
    """解析单个 v_xx="..." 字符串 → quote dict。"""
    body = payload.split('="', 1)[1].rstrip('";\n')
    f = body.split("~")
    if len(f) < 46:
        return None

    def g(i):
        return f[i] if i < len(f) else ""

    raw_time = g(30)
    quote_time = None
    trade_date = None
    if len(raw_time) >= 8:
        quote_time = "%s-%s-%s %s:%s:%s" % (
            raw_time[0:4], raw_time[4:6], raw_time[6:8],
            raw_time[8:10], raw_time[10:12], raw_time[12:14],
        )
        trade_date = "%s-%s-%s" % (raw_time[0:4], raw_time[4:6], raw_time[6:8])

    price = to_float(g(3))
    amount_wan = to_float(g(37))
    if amount_wan is None:
        amount_wan = to_float(g(57))

    float_shares = to_float(g(72))   # 72 = 流通股本
    total_shares = to_float(g(73))   # 73 = 总股本

    symbol = g(2)
    quote = {
        "symbol": symbol or None,
        "name": g(1) or None,
        "price": price,
        "prev_close": to_float(g(4)),
        "open": to_float(g(5)),
        "change": to_float(g(31)),
        "change_pct": to_float(g(32)),
        "high": to_float(g(33)),
        "low": to_float(g(34)),
        "amount_yi": round(amount_wan / 10000.0, 2) if amount_wan is not None else None,
        "turnover_pct": to_float(g(38)),
        "pe": to_float(g(39)),
        "pb": to_float(g(46)),
        "float_mcap_yi": to_float(g(44)),
        "mcap_yi": to_float(g(45)),
        "total_shares_yi": round(total_shares / 1e8, 2) if total_shares is not None else None,
        "float_shares_yi": round(float_shares / 1e8, 2) if float_shares is not None else None,
        "quote_time": quote_time,
        "trade_date": trade_date,
    }
    return quote


def fetch_tencent_quotes(bs_codes, timeout=30, batch_size=80):
    """批量获取实时行情，返回 {bs_code: quote}。失败分组跳过，不抛给主流程。"""
    codes = [normalize_code(c) for c in bs_codes]
    result = {}
    for i in range(0, len(codes), max(1, batch_size)):
        group = codes[i:i + batch_size]
        q = ",".join(bs_to_tencent(c) for c in group)
        try:
            resp = requests.get(TENCENT_URL + q, timeout=timeout)
            text = resp.content.decode("gbk", "ignore")
        except Exception as exc:
            storage.log("腾讯行情分组失败(%d只): %s" % (len(group), exc))
            continue
        for seg in text.split(";"):
            seg = seg.strip()
            if not seg.startswith("v_") or '="' not in seg:
                continue
            tag = seg.split("=", 1)[0].replace("v_", "")
            quote = _parse_quote_payload(seg)
            if quote is None:
                continue
            symbol = quote.get("symbol") or tag[2:]
            bs_code = _exchange_prefix(symbol) + "." + symbol
            result[bs_code] = quote
    return result


# --------------------------------------------------------------------------
# BaoStock 登录与历史日线
# --------------------------------------------------------------------------

def bs_login():
    import baostock as bs
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError("baostock 登录失败: %s" % lg.error_msg)
    return lg


def bs_logout():
    import baostock as bs
    try:
        bs.logout()
    except Exception:
        pass


def fetch_industry_map_baostock():
    """全市场行业分类（一次调用返回全部），返回 {bs_code: 行业名}；失败返回 {}。

    使用 BaoStock 会话，仅允许在单一 worker 线程内调用。行业为证监会行业分类，
    形如 "C15酒、饮料和精制茶制造业"。
    """
    import baostock as bs

    out = {}
    try:
        rs = bs.query_stock_industry()
        if rs.error_code != "0":
            bs_login()
            rs = bs.query_stock_industry()
        while rs.next():
            row = rs.get_row_data()
            if len(row) >= 4 and row[1] and row[3]:
                out[normalize_code(row[1])] = row[3].strip()
    except Exception as exc:  # noqa: BLE001
        storage.log("BaoStock 行业分类失败: %s" % exc)
    return out


_EM_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}


def _em_get_json(host, path, params, retries=2, timeout=10):
    """东财 push2 GET JSON，带主机轮换与重试；全失败抛最后一次异常。"""
    hosts = [host] if host else []
    hosts += ["push2.eastmoney.com", "90.push2.eastmoney.com", "17.push2.eastmoney.com"]
    last_exc = None
    seen = set()
    for hst in hosts:
        if hst in seen:
            continue
        seen.add(hst)
        for _ in range(retries + 1):
            try:
                resp = requests.get(
                    "https://%s%s" % (hst, path), params=params,
                    headers=_EM_HEADERS, timeout=timeout)
                return resp.json()
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
    if last_exc:
        raise last_exc
    return {}


def _fetch_industry_eastmoney_one(code6, retries=1, timeout=8):
    """东财个股接口 → 行业名（f127 对 920 段覆盖优于列表接口的 f100）；失败 None。"""
    try:
        js = _em_get_json(
            None, "/api/qt/stock/get",
            {"secid": "0." + code6, "fields": "f57,f127,f100"},
            retries=retries, timeout=timeout)
        data = js.get("data") or {}
        ind = str(data.get("f127") or data.get("f100") or "").strip()
        if ind and ind != "-":
            return ind
    except Exception:  # noqa: BLE001
        return None
    return None


def _fetch_industry_sina_one(code6):
    """新浪 F10「所属行业」页 → 申万行业名（如「其它通用机械」）；失败 None。"""
    url = ("https://vip.stock.finance.sina.com.cn/corp/go.php/"
           "vCI_CorpOtherInfo/stockid/%s/menu_num/2.phtml" % code6)
    try:
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        resp.encoding = "gbk"
        html = resp.text or ""
        # 新浪该页为不规范 HTML（<th> 以 </td> 闭合），标签名需兼容 th/td
        m = re.search(r"同行业个股</t[hd]>\s*</tr>\s*<tr[^>]*>\s*<td[^>]*>\s*([^<\s][^<]*?)\s*</td>",
                      html, re.S)
        if m:
            ind = m.group(1).strip()
            if ind and ind != "-":
                return ind
    except Exception:  # noqa: BLE001
        return None
    return None


def fetch_industry_map_bj():
    """北交所 920 段行业分类，返回 {bs_code: 行业名}；失败返回 {}。

    BaoStock 的 query_stock_industry 不覆盖 920 号段，依次用：
      1) 东财列表接口 f100（东财行业，每次 1 个请求）；
      2) 持久补丁缓存（历史已逐只取得的东财/新浪行业，不再重复抓取）；
      3) 仅对缓存中也没有的「新面孔」：先新浪 F10 申万分类，再东财个股 f127 兜底。
    日常只有新上市的个位数股票需要逐只请求，避免拖慢每日刷新。
    纯 HTTP（内部小并发），可在 worker 线程调用，不占 BaoStock 会话。
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    patch_doc = storage.load_json(storage.BJ_INDUSTRY_PATH, default=None) or {}
    patch = dict(patch_doc.get("map") or {})

    direct = {}
    missing = []
    try:
        for pn in range(1, 4):  # 北交所约 300+ 只，每页 500
            js = _em_get_json(
                None, "/api/qt/clist/get",
                {"pn": pn, "pz": 500, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                 "fs": "m:0+t:81+s:2048", "fields": "f12,f100"}, retries=2)
            diff = ((js.get("data") or {}).get("diff")) or []
            if not diff:
                break
            for item in diff:
                code = str(item.get("f12") or "").strip()
                ind = str(item.get("f100") or "").strip()
                if not code.startswith("92"):
                    continue
                if ind and ind != "-":
                    direct["bj." + code] = ind
                else:
                    missing.append(code)
            if len(diff) < 500:
                break
    except Exception as exc:  # noqa: BLE001
        storage.log("东财北交所行业列表失败: %s" % exc)

    out = dict(direct)
    unknown = []
    for code in missing:
        key = "bj." + code
        if key in patch:
            out[key] = patch[key]
        else:
            unknown.append(code)

    new_sina = new_em = 0
    if unknown:
        # 新浪先（轻量、覆盖率高）；新浪没有的再试东财个股（限流重，重试收紧）
        todo_em = []
        with ThreadPoolExecutor(max_workers=5) as ex:
            futs = dict((ex.submit(_fetch_industry_sina_one, c), c) for c in unknown)
            for fut in as_completed(futs):
                code = futs[fut]
                try:
                    ind = fut.result()
                except Exception:  # noqa: BLE001
                    ind = None
                if ind:
                    out["bj." + code] = ind
                    patch["bj." + code] = ind
                    new_sina += 1
                else:
                    todo_em.append(code)
        if todo_em:
            with ThreadPoolExecutor(max_workers=3) as ex:
                futs = dict(
                    (ex.submit(_fetch_industry_eastmoney_one, c, 0, 6), c)
                    for c in todo_em)
                for fut in as_completed(futs):
                    code = futs[fut]
                    try:
                        ind = fut.result()
                    except Exception:  # noqa: BLE001
                        ind = None
                    if ind:
                        out["bj." + code] = ind
                        patch["bj." + code] = ind
                        new_em += 1

    # 列表接口整体失败（missing 为空）时，仍用缓存兜底，避免北交所行业当天全空
    for key, ind in patch.items():
        out.setdefault(key, ind)

    if unknown or not patch_doc:
        try:
            storage.save_json_atomic(storage.BJ_INDUSTRY_PATH, {
                "updated_at": storage.now_iso(),
                "map": patch,
            })
        except Exception as exc:  # noqa: BLE001
            storage.log("北交所行业补丁缓存保存失败: %s" % exc)

    storage.log("北交所行业：东财列表 %d、缓存 %d、新抓(新浪%d/东财%d)、仍缺 %d"
                % (len(direct), len(missing) - len(unknown),
                   new_sina, new_em, len(unknown) - new_sina - new_em))
    return out


def _fetch_daily_sina(code, start_date, end_date):
    """AkShare(Sina) 日线回退，目前用于 BaoStock 不支持的北交所代码。

    返回与 BaoStock 路径同结构同单位（date 为 ISO 字符串，amount 为元）的 DataFrame。
    """
    try:
        import akshare as ak

        symbol = bs_to_tencent(normalize_code(code))
        df = with_timeout(
            lambda: ak.stock_zh_a_daily(
                symbol=symbol,
                start_date=str(start_date).replace("-", ""),
                end_date=str(end_date).replace("-", ""),
                adjust="qfq",
            ),
            timeout=AK_DAILY_TIMEOUT,
        )
        if df is None or len(df) == 0:
            return None
        out = df[["date", "open", "high", "low", "close", "volume", "amount"]].copy()
        out["date"] = out["date"].apply(
            lambda d: d.isoformat() if hasattr(d, "isoformat") else str(d)
        )
        for col in ("open", "high", "low", "close", "volume", "amount"):
            out[col] = pd.to_numeric(out[col], errors="coerce")
        # 新浪 turnover 为“成交量/流通股本”的小数（0.0031=0.31%），×100 统一为百分数
        if "turnover" in df.columns:
            out["turn"] = pd.to_numeric(df["turnover"], errors="coerce") * 100.0
        else:
            out["turn"] = None
        return out.sort_values("date").reset_index(drop=True)
    except Exception as exc:  # noqa: BLE001
        storage.log("Sina 日线失败 %s: %s" % (code, exc))
        return None


def _daily_date_to_iso(series):
    return series.apply(lambda d: d.isoformat() if hasattr(d, "isoformat") else str(d))


def _fetch_daily_tx(code, start_date, end_date):
    """AkShare(腾讯 web.ifzq.gtimg.cn) 日线回退，结构同 Sina 路径。"""
    try:
        import akshare as ak

        symbol = bs_to_tencent(normalize_code(code))
        df = with_timeout(
            lambda: ak.stock_zh_a_hist_tx(
                symbol=symbol,
                start_date=str(start_date).replace("-", ""),
                end_date=str(end_date).replace("-", ""),
                adjust="qfq",
            ),
            timeout=AK_DAILY_TIMEOUT,
        )
        if df is None or len(df) == 0:
            return None
        out = df[["date", "open", "high", "low", "close", "volume", "amount"]].copy()
        out["date"] = _daily_date_to_iso(out["date"])
        for col in ("open", "high", "low", "close", "volume", "amount"):
            out[col] = pd.to_numeric(out[col], errors="coerce")
        # 腾讯日线接口不提供换手率，置空，交由东财源补齐
        out["turn"] = None
        return out.sort_values("date").reset_index(drop=True)
    except Exception as exc:  # noqa: BLE001
        storage.log("腾讯日线失败 %s: %s" % (code, exc))
        return None


def _fetch_daily_em(code, start_date, end_date):
    """AkShare(东财 push2his) 日线：带换手率(%)，结构对齐其他源，amount 单位元。

    东财成交量单位为“手”，但中枢/技术指标只用 amount 与 high/low，不使用 volume，
    故仅映射 turn（已是百分数），其余按原列取值。
    """
    try:
        import akshare as ak

        symbol = bs_to_symbol(normalize_code(code))
        df = with_timeout(
            lambda: ak.stock_zh_a_hist(
                symbol=symbol, period="daily",
                start_date=str(start_date).replace("-", ""),
                end_date=str(end_date).replace("-", ""),
                adjust="qfq",
            ),
            timeout=AK_DAILY_TIMEOUT,
        )
        if df is None or len(df) == 0:
            return None
        colmap = {
            "日期": "date", "开盘": "open", "最高": "high", "最低": "low", "收盘": "close",
            "成交量": "volume", "成交额": "amount", "换手率": "turn",
        }
        cols = [c for c in colmap if c in df.columns]
        out = df[cols].rename(columns=colmap)
        out["date"] = _daily_date_to_iso(out["date"])
        for col in ("open", "high", "low", "close", "volume", "amount", "turn"):
            if col in out.columns:
                out[col] = pd.to_numeric(out[col], errors="coerce")
            else:
                out[col] = None
        return out.sort_values("date").reset_index(drop=True)
    except Exception as exc:  # noqa: BLE001
        storage.log("东财日线失败 %s: %s" % (code, exc))
        return None


def fetch_daily(code, start_date, end_date, retries=2, return_source=False):
    """拉取前复权日线，返回排序后的 DataFrame；全部源失败返回 None。

    口径：前复权（qfq，以最新交易日为锚——最近K线即实际成交价，历史价格按送转/
    分红向下调整），保证跨年中枢、偏离、振幅、技术指标与当前价同口径可比。
    字段: date,open,high,low,close,volume,amount,turn；数值列统一 float，amount 单位元，
    turn 为换手率百分数（缺失源为 NaN/None）。
    源优先级：Sina → Tencent → EastMoney → BaoStock；各源 qfq 因子有 ≤1% 口径差，
    每次全量重算时单只股票的完整序列取自同一源，来源记入记录 sources。
    return_source=True 时返回 (df, source)。
    """
    bs_code = normalize_code(code)

    for source, fn in (("sina", _fetch_daily_sina), ("tencent", _fetch_daily_tx),
                       ("eastmoney", _fetch_daily_em)):
        df = fn(bs_code, start_date, end_date)
        if df is not None and len(df) > 0:
            return (df, source) if return_source else df

    return _fetch_daily_baostock(bs_code, start_date, end_date, retries, return_source)


def _fetch_daily_baostock(bs_code, start_date, end_date, retries=2, return_source=False):
    import baostock as bs

    fields = "date,open,high,low,close,volume,amount,turn"
    last_err = None
    for attempt in range(retries + 1):
        try:
            rs = bs.query_history_k_data_plus(
                bs_code, fields,
                start_date=start_date, end_date=end_date,
                frequency="d", adjustflag="2",
            )
            if rs.error_code != "0":
                last_err = rs.error_msg
                # 会话可能失效，尝试重新登录一次
                bs_login()
                continue
            rows = []
            while rs.next():
                rows.append(rs.get_row_data())
            if not rows:
                last_err = "empty"
                break
            df = pd.DataFrame(rows, columns=fields.split(","))
            for col in ("open", "high", "low", "close", "volume", "amount", "turn"):
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df = df.sort_values("date").reset_index(drop=True)
            return (df, "baostock") if return_source else df
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
            try:
                bs_login()
            except Exception:
                pass
    storage.log("BaoStock 日线失败 %s: %s" % (bs_code, last_err))
    return None


# --------------------------------------------------------------------------
# BaoStock 财务（fundamental）
# --------------------------------------------------------------------------

def latest_period(trade_date):
    """根据交易日推断最新已披露报告期 (year, quarter)。"""
    y = int(trade_date[0:4])
    m = int(trade_date[5:7])
    d = int(trade_date[8:10])
    md = (m, d)
    if md >= (10, 31):
        return y, 3
    if md >= (8, 31):
        return y, 2
    if md >= (4, 30):
        return y, 1
    return y - 1, 3


def _step_quarter(y, q, back):
    """返回从 (y,q) 向前 back 个季度的列表（新→旧）。"""
    out = []
    cy, cq = y, q
    for _ in range(back):
        out.append((cy, cq))
        cq -= 1
        if cq == 0:
            cq = 4
            cy -= 1
    return out


def _bs_quarter_row(query_fn, code, year, quarter):
    """执行某个 query_*_data，返回首行 dict；无数据 None。"""
    try:
        rs = query_fn(code, year=year, quarter=quarter)
        if rs.error_code != "0":
            return None
        if rs.next():
            return dict(zip(rs.fields, rs.get_row_data()))
    except Exception:
        return None
    return None


def _pct(v, scale=100.0):
    f = to_float(v)
    return round(f * scale, 2) if f is not None else None


# --------------------------------------------------------------------------
# Sina 财务（fundamental）
# --------------------------------------------------------------------------

def _ymd_parts(value):
    """兼容 2025-09-30 / 20250930 / datetime → (year, month, day)；失败 None。"""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    s = str(value)[:10].replace("-", "")
    if len(s) < 8:
        return None
    try:
        return int(s[0:4]), int(s[4:6]), int(s[6:8])
    except (TypeError, ValueError):
        return None


def _sina_stmt_map(df, trade_date):
    """Sina 报表 DataFrame → {(year, quarter): row}，仅保留 trade_date 前已公告的行。"""
    out = {}
    if df is None:
        return out
    td = str(trade_date).replace("-", "")
    for _, row in df.iterrows():
        ymd = _ymd_parts(row.get("报告日"))
        if not ymd:
            continue
        y, mo, _d = ymd
        pub_parts = _ymd_parts(row.get("公告日期"))
        if pub_parts:
            pub = "%04d%02d%02d" % pub_parts
            if pub > td:
                continue
        out[(y, (mo + 2) // 3)] = row
    return out


def _sina_row_val(row, *keys):
    if row is None:
        return None
    for k in keys:
        if k in row.index:
            f = to_float(row.get(k))
            if f is not None:
                return f
    return None


def _fetch_fundamentals_sina(code, trade_date):
    """Sina 三大报表 + 分析指标 → fundamental_detail；失败 None。

    报表数值单位为元，字段为年内累计(YTD)；TTM = 上年度全年 + 本期累计 − 去年同期累计。
    """
    import akshare as ak

    bs_code = normalize_code(code)
    stock = bs_to_tencent(bs_code)   # sh600000
    symbol6 = bs_to_symbol(bs_code)  # 600000
    if not trade_date:
        trade_date = storage.today()
    ly, lq = latest_period(trade_date)

    def bounded(call, timeout):
        try:
            return with_timeout(call, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            storage.log("Sina 财务子调用失败 %s: %s" % (bs_code, exc))
            return None

    # 各子调用独立限时：任一卡住不再拖垮整个 worker；利润表为必需项
    income_df = bounded(
        lambda: ak.stock_financial_report_sina(stock=stock, symbol="利润表"), AK_STMT_TIMEOUT)
    balance_df = bounded(
        lambda: ak.stock_financial_report_sina(stock=stock, symbol="资产负债表"), AK_STMT_TIMEOUT)
    cashflow_df = bounded(
        lambda: ak.stock_financial_report_sina(stock=stock, symbol="现金流量表"), AK_STMT_TIMEOUT)
    indicator_df = bounded(
        lambda: ak.stock_financial_analysis_indicator(
            symbol=symbol6, start_year=str(ly - 2)),
        AK_IND_TIMEOUT)

    inc_map = _sina_stmt_map(income_df, trade_date)
    if not inc_map:
        return None
    bal_map = _sina_stmt_map(balance_df, trade_date)
    cf_map = _sina_stmt_map(cashflow_df, trade_date)

    # 最新「实际已披露」报告期：inc_map 已按公告日 <= trade_date 过滤，
    # 直接取其中最新一期，即可吃到早于强制披露截止日的季报
    # （如 10/24 已公告的 Q3，在 10/26 数据日仍可采用；纯日历法只认到 Q2 会漏）。
    # 以「日历推断最新期 +1 个季度」为硬上界，仅用于拦截缺公告日的异常超前行。
    cap = (ly, lq + 1) if lq < 4 else (ly + 1, 1)
    keys_ok = [k for k in inc_map if k <= cap]
    if not keys_ok:
        return None
    py, pq = max(keys_ok)

    # 指标行映射
    ind_map = {}
    if indicator_df is not None:
        for _, row in indicator_df.iterrows():
            parts = _ymd_parts(row.get("日期"))
            if not parts:
                continue
            iy, imo, _dd = parts
            ind_map[(iy, (imo + 2) // 3)] = row

    ind = ind_map.get((py, pq))

    def iv(key):
        if ind is None or key not in ind.index:
            return None
        return to_float(ind.get(key))

    # ---- TTM（利润表）----
    rev_keys = ("营业收入", "营业总收入")

    def ttm(m, *ks):
        cur = _sina_row_val(m.get((py, pq)), *ks)
        ann = _sina_row_val(m.get((py - 1, 4)), *ks)
        same = _sina_row_val(m.get((py - 1, pq)), *ks)
        if cur is None or ann is None or same is None:
            return None
        return ann + cur - same

    rev_ttm = ttm(inc_map, *rev_keys)
    np_ttm = ttm(inc_map, "净利润")

    rev_c = _sina_row_val(inc_map.get((py, pq)), *rev_keys)
    rev_p = _sina_row_val(inc_map.get((py - 1, pq)), *rev_keys)
    rev_yoy = round((rev_c / rev_p - 1.0) * 100.0, 2) if (rev_c is not None and rev_p) else None
    # 最新报告期的「本年累计(YTD)」净利润：新浪利润表为年初至报告期累计口径，
    # 供详情十年表当年行使用（与累计 ROE 同口径），区别于跨 4 个季度的 TTM
    np_c = _sina_row_val(inc_map.get((py, pq)), "净利润")

    # ---- 资产负债表（最新可用，允许晚于利润表一期内）----
    bal_keys = [k for k in bal_map if k <= (py, pq)]
    bal = bal_map[max(bal_keys)] if bal_keys else None

    total_shares = _sina_row_val(bal, "实收资本(或股本)", "股本")
    total_shares_yi = round(total_shares / 1e8, 2) if total_shares is not None else None
    assets = _sina_row_val(bal, "资产总计")
    equity = _sina_row_val(
        bal,
        "所有者权益(或股东权益)合计",
        "归属于母公司股东权益合计",
        "归属于母公司股东的权益",
        "股东权益",
    )
    # 银行等仅披露归母权益 + 少数股东权益
    if not equity:
        parent = _sina_row_val(bal, "归属于母公司股东的权益", "归属于母公司股东权益合计")
        minority = _sina_row_val(bal, "少数股东权益")
        if parent is not None and minority is not None:
            equity = parent + minority
    equity_multiplier = round(assets / equity, 2) if (assets and equity) else None

    eps_ttm = round(np_ttm / total_shares, 4) if (np_ttm is not None and total_shares) else None

    # ---- 扣非净利润同比（指标表为累计 YTD）----
    ded_key = "扣除非经常性损益后的净利润(元)"
    ded_cur = iv(ded_key)
    ded_prev_row = ind_map.get((py - 1, pq))
    ded_prev = to_float(ded_prev_row.get(ded_key)) if ded_prev_row is not None else None
    ded_yoy = round((ded_cur / ded_prev - 1.0) * 100.0, 2) if (ded_cur is not None and ded_prev) else None

    cash_pct = iv("现金比率(%)")
    cash_ratio = round(cash_pct / 100.0, 2) if cash_pct is not None else None

    # 毛利率：优先指标表，缺失时由利润表 (收入−营业成本)/收入 计算（YTD 口径）
    gross_margin = iv("销售毛利率(%)")
    if gross_margin is None:
        rev_now = _sina_row_val(inc_map.get((py, pq)), *rev_keys)
        cost_now = _sina_row_val(inc_map.get((py, pq)), "营业成本")
        if rev_now and cost_now is not None:
            gross_margin = round((rev_now - cost_now) / rev_now * 100.0, 2)

    # CFO 比率在 Sina 为小数（0.2175=21.75%），×100 对齐 BaoStock 的百分比口径
    cfo_rev = iv("经营现金净流量对销售收入比率(%)")
    cfo_np = iv("经营现金净流量与净利润的比率(%)")
    cfo_rev = round(cfo_rev * 100.0, 2) if cfo_rev is not None else None
    cfo_np = round(cfo_np * 100.0, 2) if cfo_np is not None else None

    report_period = "%04d-Q%d" % (py, pq)

    fundamental = {
        "report_period": report_period,
        "scale": {
            "mcap_yi": None,  # 由实时行情填充
            "revenue_ttm_yi": round(rev_ttm / 1e8, 2) if rev_ttm is not None else None,
            "net_profit_ttm_yi": round(np_ttm / 1e8, 2) if np_ttm is not None else None,
            # 本年累计（年初至最新报告期，非全年）：详情十年表当年行与累计 ROE 同口径展示
            "revenue_ytd_yi": round(rev_c / 1e8, 2) if rev_c is not None else None,
            "net_profit_ytd_yi": round(np_c / 1e8, 2) if np_c is not None else None,
            "total_shares_yi": total_shares_yi,
            "float_shares_yi": None,  # 由调用方用实时行情补齐
        },
        "profitability": {
            "roe": iv("净资产收益率(%)"),
            "gross_margin": gross_margin,
            "net_margin": iv("销售净利率(%)"),
            "eps_ttm": eps_ttm,
        },
        "growth": {
            "rev_yoy": rev_yoy,
            "profit_yoy": iv("净利润增长率(%)"),
            "net_profit_yoy": iv("净利润增长率(%)"),
            "deducted_np_yoy": ded_yoy,
            "total_assets_yoy": iv("总资产增长率(%)"),
            "equity_yoy": iv("净资产增长率(%)"),
        },
        "solvency": {
            "current_ratio": iv("流动比率"),
            "quick_ratio": iv("速动比率"),
            "cash_ratio": cash_ratio,
            "debt_to_assets": iv("资产负债率(%)"),
            "equity_multiplier": equity_multiplier,
            "tangible_assets_ratio": None,
        },
        "operation": {
            "ar_turnover": iv("应收账款周转率(次)"),
            "ar_days": iv("应收账款周转天数(天)"),
            "inventory_turnover": iv("存货周转率(次)"),
            "inventory_days": iv("存货周转天数(天)"),
            "total_assets_turnover": iv("总资产周转率(次)"),
        },
        "cashflow": {
            "cfo_to_revenue": cfo_rev,
            "cfo_to_net_profit": cfo_np,
            "cfo_to_total_revenue": cfo_rev,
        },
        "_source": "sina",
    }
    return fundamental


_QUARTER_END = {"Q1": "0331", "Q2": "0630", "Q3": "0930", "Q4": "1231"}


def fetch_latest_roe_eastmoney(code, period=None, trade_date=None):
    """东财财务摘要 → 指定（或最新已披露）报告期的加权 ROE(%)；失败/缺失返回 None。

    纯 HTTP（AkShare 东财接口），可在任意线程调用，作为新浪指标 ROE 缺失时的备用源。
    period 形如 "2026-Q2"，与基本面报告期对齐；不给则取不晚于 trade_date 的最新一期。
    """
    import akshare as ak

    symbol6 = bs_to_symbol(normalize_code(code))
    try:
        df = with_timeout(
            lambda: ak.stock_financial_abstract(symbol=symbol6),
            timeout=AK_IND_TIMEOUT,
        )
    except Exception as exc:  # noqa: BLE001
        storage.log("东财 ROE 备用抓取失败 %s: %s" % (symbol6, exc))
        return None
    if df is None or len(df) == 0 or len(df.columns) < 3:
        return None

    want_col = None
    if period:
        p = str(period)
        if len(p) == 7 and p[5:] in _QUARTER_END:
            want_col = p[:4] + _QUARTER_END[p[5:]]
    td = str(trade_date or storage.today()).replace("-", "")
    period_cols = [str(c) for c in df.columns[2:]]
    if want_col and want_col in period_cols:
        col = want_col
    else:
        col = next((c for c in period_cols if c.isdigit() and c <= td), None)
    if col is None:
        return None

    rows = df[df["指标"].astype(str) == "净资产收益率(ROE)"]
    if rows.empty:
        rows = df[df["指标"].astype(str).str.contains("净资产收益率", na=False)]
    if rows.empty:
        return None
    val = to_float(rows.iloc[0].get(col))
    return round(val, 2) if val is not None else None


def fetch_fundamentals(code, trade_date, retries=2):
    """抓取基本面：Sina 优先，BaoStock 回退。返回 fundamental_detail（含 _source）；失败 None。

    最新报告期 ROE 在主源缺失时（新浪对部分公司该行留空），用东财财务摘要补点。
    """
    bs_code = normalize_code(code)
    fund = _fetch_fundamentals_sina(bs_code, trade_date)
    if not fund:
        fund = _fetch_fundamentals_baostock(bs_code, trade_date, retries=retries)
    if fund and (fund.get("profitability") or {}).get("roe") is None:
        roe = fetch_latest_roe_eastmoney(
            bs_code, period=fund.get("report_period"), trade_date=trade_date)
        if roe is not None:
            fund.setdefault("profitability", {})["roe"] = roe
            fund["_roe_source"] = "eastmoney"
    return fund


def fetch_roe_history(code, trade_date=None, years=10):
    """Sina 分析指标 → 近 years 个自然年的年报(12-31)加权 ROE(%)，按年升序。

    仅走 AkShare/Sina 的 HTTP，可在 API 请求线程内安全调用（不触碰 BaoStock）。
    返回 [{"year":2025,"roe":12.3,"date":"2025-12-31"}, ...]；失败 None。
    """
    import akshare as ak

    symbol6 = bs_to_symbol(normalize_code(code))
    if not trade_date:
        trade_date = storage.today()
    td = str(trade_date).replace("-", "")
    cur_year = int(td[:4])

    try:
        df = with_timeout(
            lambda: ak.stock_financial_analysis_indicator(
                symbol=symbol6, start_year=str(cur_year - years - 1)),
            timeout=AK_IND_TIMEOUT,
        )
    except Exception as exc:  # noqa: BLE001
        storage.log("ROE 历史抓取失败 %s: %s" % (symbol6, exc))
        return None
    if df is None:
        return None

    roe_keys = ("净资产收益率(%)", "净资产收益率-加权(%)", "加权净资产收益率(%)")
    by_year = {}
    for _, row in df.iterrows():
        parts = _ymd_parts(row.get("日期"))
        if not parts or parts[1] != 12:  # 仅年报（全年累计口径）
            continue
        date_s = "%04d%02d%02d" % parts
        if date_s > td:  # 仅保留已披露（不晚于数据日）
            continue
        val = None
        for k in roe_keys:
            if k in row.index:
                val = to_float(row.get(k))
                if val is not None:
                    break
        if val is None:
            continue
        # 同年若有多行（修订），保留报告日最新的一条
        if parts[0] not in by_year or date_s > by_year[parts[0]]["date"]:
            by_year[parts[0]] = {
                "year": parts[0],
                "roe": round(val, 2),
                "date": "%04d-%02d-%02d" % parts,
            }
    rows = [by_year[y] for y in sorted(by_year)][-years:]
    return rows or None


def fetch_income_history(code, trade_date=None, years=10):
    """Sina 利润表 → 近 years 个自然年年报的营业收入/净利润（亿元），按年升序。

    纯 HTTP（AkShare/Sina），可在 API 请求线程内安全调用（不触碰 BaoStock）。
    口径与 fundamental_detail.scale 的 *_ttm_yi 同源：营收取「营业收入」，
    缺失时退「营业总收入」；净利润取「净利润」（含少数股东损益，与首页净利润TTM一致）。
    仅取 12-31 年报（全年累计），且公告日不晚于 trade_date；同年多行由
    _sina_stmt_map 保留最新一条。返回 [{"year","revenue_yi","net_profit_yi","date"}]；
    任一年两值均缺失则跳过；整体失败返回 None。
    """
    import akshare as ak

    bs_code = normalize_code(code)
    stock = bs_to_tencent(bs_code)
    if not trade_date:
        trade_date = storage.today()

    try:
        df = with_timeout(
            lambda: ak.stock_financial_report_sina(stock=stock, symbol="利润表"),
            timeout=AK_STMT_TIMEOUT,
        )
    except Exception as exc:  # noqa: BLE001
        storage.log("年报营收/利润历史抓取失败 %s: %s" % (bs_code, exc))
        return None
    if df is None:
        return None

    inc_map = _sina_stmt_map(df, trade_date)
    if not inc_map:
        return None

    rows = []
    for (y, q), row in inc_map.items():
        if q != 4:  # 仅年报（全年累计口径）
            continue
        rev = _sina_row_val(row, "营业收入", "营业总收入")
        npf = _sina_row_val(row, "净利润")
        if rev is None and npf is None:
            continue
        rows.append({
            "year": y,
            "revenue_yi": round(rev / 1e8, 2) if rev is not None else None,
            "net_profit_yi": round(npf / 1e8, 2) if npf is not None else None,
            "date": "%04d-12-31" % y,
        })
    rows.sort(key=lambda x: x["year"])
    return rows[-years:] if rows else None


def _fetch_fundamentals_baostock(code, trade_date, retries=2):
    """抓取基本面，返回 fundamental_detail（含内部 _source）；失败 None。"""
    import baostock as bs

    bs_code = normalize_code(code)
    if not trade_date:
        trade_date = storage.today()
    ly, lq = latest_period(trade_date)
    # 允许早于强制披露截止日的季报：在日历推断最新期之前再探一个季度
    fy, fq = (ly, lq + 1) if lq < 4 else (ly + 1, 1)
    quarters = [(fy, fq)] + _step_quarter(ly, lq, 5)

    # profit：最近 5 个季度 + 提前一期（TTM + 营收同比）
    profit_rows = []
    for (yy, qq) in quarters:
        row = _bs_quarter_row(bs.query_profit_data, bs_code, yy, qq)
        if row and row.get("pubDate") and row.get("pubDate") <= trade_date:
            profit_rows.append(row)

    if not profit_rows:
        # 尝试重新登录后再探一次
        try:
            bs_login()
        except Exception:
            pass
        row = _bs_quarter_row(bs.query_profit_data, bs_code, ly, lq)
        if row:
            profit_rows = [row]
        else:
            return None

    # BaoStock 利润字段为"年内累计(YTD)"，按 (year, quarter) 建立索引
    def _yq(row):
        sd = row.get("statDate") or ""
        y = int(sd[0:4])
        m = int(sd[5:7])
        return y, (m + 2) // 3

    prof_map = {}
    for row in profit_rows:
        try:
            prof_map[_yq(row)] = row
        except Exception:
            continue

    # 取实际已披露的最新一期（可能比日历推断期提前一季），后续 ly/lq 统一指向它
    cand = [k for k in prof_map if k <= (fy, fq)]
    if cand:
        ly, lq = max(cand)

    def ytd(key, y, q):
        row = prof_map.get((y, q))
        return to_float(row.get(key)) if row else None

    def ttm(key):
        cur = ytd(key, ly, lq)          # 截至最新报告期的年内累计
        ann = ytd(key, ly - 1, 4)       # 上一自然年全年
        same = ytd(key, ly - 1, lq)     # 去年同期累计
        if cur is None or ann is None or same is None:
            return None
        return ann + cur - same

    rev_ttm_yuan = ttm("MBRevenue")
    np_ttm_yuan = ttm("netProfit")
    # 最新报告期本年累计(YTD)：BaoStock 利润字段即年初至报告期累计
    rev_ytd_yuan = ytd("MBRevenue", ly, lq)
    np_ytd_yuan = ytd("netProfit", ly, lq)

    # 营收同比：最新累计 vs 去年同期累计
    rev_yoy = None
    _s = ytd("MBRevenue", ly - 1, lq)
    if rev_ytd_yuan is not None and _s:
        rev_yoy = round((rev_ytd_yuan / _s - 1.0) * 100.0, 2)

    latest_profit = prof_map.get((ly, lq)) or profit_rows[0]

    balance = _bs_quarter_row(bs.query_balance_data, bs_code, ly, lq) or {}
    growth = _bs_quarter_row(bs.query_growth_data, bs_code, ly, lq) or {}
    operation = _bs_quarter_row(bs.query_operation_data, bs_code, ly, lq) or {}
    cashflow = _bs_quarter_row(bs.query_cash_flow_data, bs_code, ly, lq) or {}

    stat_date = latest_profit.get("statDate") or ("%04d-%02d" % (ly, lq * 3))
    month = int(stat_date[5:7])
    report_period = "%s-Q%d" % (stat_date[0:4], (month + 2) // 3)

    total_shares = to_float(latest_profit.get("totalShare"))
    liqa_shares = to_float(latest_profit.get("liqaShare"))

    fundamental = {
        "report_period": report_period,
        "scale": {
            "mcap_yi": None,  # 由实时行情填充，详情页读 rec.mcap_yi
            "revenue_ttm_yi": round(rev_ttm_yuan / 1e8, 2) if rev_ttm_yuan is not None else None,
            "net_profit_ttm_yi": round(np_ttm_yuan / 1e8, 2) if np_ttm_yuan is not None else None,
            # 本年累计（年初至最新报告期，非全年）：详情十年表当年行与累计 ROE 同口径
            "revenue_ytd_yi": round(rev_ytd_yuan / 1e8, 2) if rev_ytd_yuan is not None else None,
            "net_profit_ytd_yi": round(np_ytd_yuan / 1e8, 2) if np_ytd_yuan is not None else None,
            "total_shares_yi": round(total_shares / 1e8, 2) if total_shares is not None else None,
            "float_shares_yi": round(liqa_shares / 1e8, 2) if liqa_shares is not None else None,
        },
        "profitability": {
            "roe": _pct(latest_profit.get("roeAvg")),
            "gross_margin": _pct(latest_profit.get("gpMargin")),
            "net_margin": _pct(latest_profit.get("npMargin")),
            "eps_ttm": to_float(latest_profit.get("epsTTM")),
        },
        "growth": {
            "rev_yoy": rev_yoy,
            "profit_yoy": _pct(growth.get("YOYNI")),
            "net_profit_yoy": _pct(growth.get("YOYNI")),
            "deducted_np_yoy": _pct(growth.get("YOYPNI")),
            "total_assets_yoy": _pct(growth.get("YOYAsset")),
            "equity_yoy": _pct(growth.get("YOYEquity")),
        },
        "solvency": {
            "current_ratio": to_float(balance.get("currentRatio")),
            "quick_ratio": to_float(balance.get("quickRatio")),
            "cash_ratio": to_float(balance.get("cashRatio")),
            "debt_to_assets": _pct(balance.get("liabilityToAsset")),
            "equity_multiplier": to_float(balance.get("assetToEquity")),
            "tangible_assets_ratio": None,
        },
        "operation": {
            "ar_turnover": to_float(operation.get("NRTurnRatio")),
            "ar_days": to_float(operation.get("NRTurnDays")),
            "inventory_turnover": to_float(operation.get("NFTurnRatio")),
            "inventory_days": to_float(operation.get("NFTurnDays")),
            "total_assets_turnover": to_float(operation.get("assetTurnRatio")),
        },
        "cashflow": {
            "cfo_to_revenue": _pct(cashflow.get("CFOOR")),
            "cfo_to_net_profit": _pct(cashflow.get("CNI")),
            "cfo_to_total_revenue": _pct(cashflow.get("CFOOR")),
        },
        "_source": "baostock",
    }
    return fundamental
