"""把本地运行态数据构建为可静态托管的站点快照。

输入（本地抓取管线产出）：
  data/data.json            全市场记录
  data/status.json          各模块完成状态（本脚本只用它做覆盖统计）
  data/roe_history/*.json   近 10 年年报 ROE
  data/monthly_hist/*.json  近 10 年月末收盘价

输出（--out，默认 dist）：
  index.html / detail.html / static/...   前端资源（静态路径已改为相对路径）
  config.js                               window.STOCK_APP（静态模式开关）
  snapshot/meta.json                      数据日/生成时间/覆盖统计
  snapshot/core.json                      表格全量记录（前端过滤/排序/分页）
  snapshot/detail/NN.json                 详情页附加字段分片（懒加载）
  snapshot/industries.json                行业下拉

校验不通过时退出码非 0，且不写出 core/meta（由工作流阻止部署），避免把残缺数据发上线。
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules import calculator, storage  # noqa: E402

DETAIL_BUCKETS = 32


def _load(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _num(v, digits=2):
    if v is None:
        return None
    try:
        return round(float(v), digits)
    except (TypeError, ValueError):
        return None


def _compact_monthly(points, anchor_month, rec, trade_date):
    """月线点 → 120 个「距数据月」槽位（0=数据月，119=10年前）的紧凑串。

    缺失月份留空、绝不补点；整月停牌在图上自然断开。
    末槽若属于当前交易月且报价日=数据日，用当日价覆盖（与 /api/data 同口径）。
    """
    if not points:
        return None, False
    try:
        ay, am = int(anchor_month[:4]), int(anchor_month[5:7])
    except (TypeError, ValueError):
        return None, False
    slots = [None] * 120
    anchor_idx = ay * 12 + (am - 1)
    for p in points:
        month = str(p.get("month") or "")
        if len(month) != 7:
            continue
        try:
            idx = anchor_idx - (int(month[:4]) * 12 + int(month[5:7]) - 1)
        except ValueError:
            continue
        if 0 <= idx < 120:
            close = _num(p.get("close"))
            if close is not None and close > 0:
                slots[119 - idx] = close
    live = False
    price = _num(rec.get("price"))
    if (price and price > 0 and rec.get("trade_date") == trade_date
            and points and points[-1].get("month") == anchor_month):
        slots[119] = price
        live = True
    if not any(v is not None for v in slots):
        return None, False
    text = ",".join("" if v is None else ("%g" % v) for v in slots)
    return text, live


def _center_rows(centers, with_status=False):
    """年度中枢：只保留前端需要的字段（年、中枢、最高、最低、偏离、状态）。"""
    out = {}
    for key, entry in (centers or {}).items():
        if not isinstance(entry, dict):
            continue
        row = {
            "year": entry.get("year"),
            "center": _num(entry.get("center")),
            "high": _num(entry.get("high")),
            "low": _num(entry.get("low")),
            "deviation_pct": _num(entry.get("deviation_pct")),
        }
        if with_status:
            row["status"] = entry.get("status")
            row["listed"] = entry.get("listed")
        out[str(key)] = row
    return out


def _score_brief(score):
    score = score or {}
    keys = ("total", "grade", "action", "price_pos", "volatility", "liquidity",
            "fundamental", "long_term", "trend_risk", "risk_control")
    return {k: _num(score.get(k)) if k not in ("grade", "action") else score.get(k)
            for k in keys}


def _trim_roe(rows, keep=12):
    out = []
    for row in rows or []:
        if row.get("roe") is None:
            continue
        out.append({"year": row.get("year"), "roe": _num(row.get("roe"))})
    return out[-keep:]


def build(out_dir, data_dir, detail_page="detail"):
    doc = _load(os.path.join(data_dir, "data.json"))
    if not doc or not doc.get("stocks"):
        raise SystemExit("构建失败：data/data.json 缺失或为空")
    trade_date = str(doc.get("trade_date") or "")
    try:
        anchor_month = trade_date[:7]
        datetime.strptime(trade_date, "%Y-%m-%d")
    except ValueError:
        raise SystemExit("构建失败：数据日非法 %r" % trade_date)

    stocks = sorted(doc["stocks"], key=lambda r: str(r.get("code") or ""))
    anchor_year = int(trade_date[:4])
    core_rows, spark_rows = [], {}
    detail_buckets = [[] for _ in range(DETAIL_BUCKETS)]
    coverage = {"price": 0, "centers": 0, "technical": 0, "fundamental": 0,
                "monthly": 0, "roe": 0}
    industries = {}

    for idx, rec in enumerate(stocks):
        code = str(rec.get("code") or "")
        centers = rec.get("centers") or {}
        centers_done = calculator.centers_complete(centers)
        roe_doc = _load(storage.roe_history_path(code), {}) or {}
        roe_hist = _trim_roe(roe_doc.get("rows"))
        monthly_doc = _load(storage.monthly_hist_path(code), {}) or {}
        monthly, monthly_live = _compact_monthly(
            monthly_doc.get("points"), anchor_month, rec, trade_date)
        roe_now = ((rec.get("fundamental_detail") or {}).get("profitability") or {}).get("roe")
        bucket = idx * DETAIL_BUCKETS // max(1, len(stocks))

        row = {
            "code": code,
            "symbol": rec.get("symbol"),
            "name": rec.get("name"),
            "board": rec.get("board"),
            "industry": rec.get("industry"),
            "price": _num(rec.get("price")),
            "prev_close": _num(rec.get("prev_close")),
            "change_pct": _num(rec.get("change_pct")),
            "trade_date": rec.get("trade_date"),
            "mcap_yi": _num(rec.get("mcap_yi")),
            "float_mcap_yi": _num(rec.get("float_mcap_yi")),
            "revenue_ttm_yi": _num(rec.get("revenue_ttm_yi")),
            "net_profit_ttm_yi": _num(rec.get("net_profit_ttm_yi")),
            "amount_yi": _num(rec.get("amount_yi")),
            "pe": _num(rec.get("pe")),
            "pb": _num(rec.get("pb")),
            "turnover_avg": {str(k): _num(v) for k, v in (rec.get("turnover_avg") or {}).items()},
            "amplitude_windows": {str(k): _num(v) for k, v in (rec.get("amplitude_windows") or {}).items()},
            "yearly_amplitude": {str(k): _num(v) for k, v in (rec.get("yearly_amplitude") or {}).items()},
            "yearly_drawdown": {str(k): _num(v) for k, v in (rec.get("yearly_drawdown") or {}).items()},
            "centers": _center_rows(centers),
            "dev1": _num((centers.get("1") or {}).get("deviation_pct")),
            "score": _score_brief(rec.get("score")),
            "plan_sys": calculator.plan_prices(centers),
            "roe": _num(roe_now),
            "flags": {
                "centers_done": bool(centers_done),
                "tech_done": bool(rec.get("technical")),
                "fund_done": bool(rec.get("fundamental_detail")),
            },
            "db": bucket,
        }
        core_rows.append(row)

        # 走势图数据拆到 sparks.json：首屏只加载筛选/表格字段，图形随后台请求补齐
        if roe_hist or monthly:
            spark_rows[code] = {
                "roe_hist": roe_hist,
                "price_monthly": monthly,
                "pm_live": monthly_live,
            }

        detail = {
            "centers": _center_rows(centers, with_status=True),
            "technical": rec.get("technical"),
            "fundamental_detail": rec.get("fundamental_detail"),
            "score": rec.get("score"),
            "sources": rec.get("sources"),
            "updated_at": rec.get("updated_at"),
            "quote_time": rec.get("quote_time"),
            "float_shares_yi": _num(rec.get("float_shares_yi")),
            "total_shares_yi": _num(rec.get("total_shares_yi")),
            "price_pct_5y": _num(rec.get("price_pct_5y")),
            "price_pct_10y": _num(rec.get("price_pct_10y")),
            "price_pct_ipo": _num(rec.get("price_pct_ipo")),
            "drawdown_since_ipo": _num(rec.get("drawdown_since_ipo")),
            "roe_quality": rec.get("roe_quality"),
            "centers_mode": rec.get("centers_mode"),
        }
        income_doc = _load(storage.income_history_path(code), {}) or {}
        if income_doc.get("rows"):
            detail["income_hist"] = income_doc["rows"]
        detail_buckets[bucket].append((code, detail))

        if row["price"] is not None:
            coverage["price"] += 1
        if centers_done:
            coverage["centers"] += 1
        if row["flags"]["tech_done"]:
            coverage["technical"] += 1
        if row["flags"]["fund_done"]:
            coverage["fundamental"] += 1
        if monthly:
            coverage["monthly"] += 1
        if roe_hist:
            coverage["roe"] += 1
        if row["industry"]:
            industries[row["industry"]] = industries.get(row["industry"], 0) + 1

    total = len(core_rows)
    # ---- 发布门禁：残缺数据不上线 ----
    problems = []
    if total < 5000:
        problems.append("股票数过少：%d（<5000）" % total)
    if coverage["price"] < total * 0.9:
        problems.append("行情覆盖不足：%d/%d" % (coverage["price"], total))
    if coverage["centers"] < total * 0.9:
        problems.append("十年中枢覆盖不足：%d/%d" % (coverage["centers"], total))
    if coverage["monthly"] < total * 0.9:
        problems.append("月线覆盖不足：%d/%d" % (coverage["monthly"], total))
    age_days = (datetime.now().date() - datetime.strptime(trade_date, "%Y-%m-%d").date()).days
    if age_days > 30:
        problems.append("数据日过旧：%s（%d 天前）" % (trade_date, age_days))
    if problems:
        print("BUILD_FAILED:")
        for p in problems:
            print("  - " + p)
        raise SystemExit(1)

    meta = {
        "trade_date": trade_date,
        "anchor_month": anchor_month,
        "anchor_year": anchor_year,
        "generated_at": doc.get("generated_at"),
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "count": total,
        "universe": doc.get("universe"),
        "coverage": coverage,
        "detail_buckets": DETAIL_BUCKETS,
        "data_age_days": age_days,
        "mode": "static",
        "run_id": os.environ.get("GITHUB_RUN_ID"),
    }
    industries_doc = {
        "trade_date": trade_date,
        "items": [{"name": k, "count": v}
                  for k, v in sorted(industries.items(), key=lambda x: (-x[1], x[0]))],
    }

    snapshot_dir = os.path.join(out_dir, "snapshot")
    detail_dir = os.path.join(snapshot_dir, "detail")
    os.makedirs(detail_dir, exist_ok=True)
    _dump(os.path.join(snapshot_dir, "meta.json"), meta)
    _dump(os.path.join(snapshot_dir, "core.json"), {
        "trade_date": trade_date,
        "anchor_month": anchor_month,
        "anchor_year": anchor_year,
        "generated_at": doc.get("generated_at"),
        "count": total,
        "rows": core_rows,
    })
    _dump(os.path.join(snapshot_dir, "sparks.json"), {
        "anchor_month": anchor_month,
        "rows": spark_rows,
    })
    _dump(os.path.join(snapshot_dir, "industries.json"), industries_doc)
    for i, bucket_rows in enumerate(detail_buckets):
        _dump(os.path.join(detail_dir, "%02d.json" % i), dict(bucket_rows))

    # 个人数据密文信封（收藏/手工计划价）：仓库内只有密文，前端口令解密。
    # 放在版本化目录内，内容变化会自然进入快照指纹并触发 immutable 缓存更新。
    personal_src = os.path.join(storage.ROOT, "private", "personal.enc.json")
    if os.path.exists(personal_src):
        shutil.copy2(personal_src, os.path.join(snapshot_dir, "personal.enc.json"))
        meta["has_personal"] = True
    else:
        meta["has_personal"] = False

    _version_snapshot(out_dir, meta)
    _copy_site(out_dir, detail_page)
    _report(out_dir, meta)


def _version_snapshot(out_dir, meta):
    snapshot_dir = os.path.join(out_dir, "snapshot")
    # 数据文件按内容标识版本；meta 是唯一入口，旧缓存不会混入另一批数据。
    digest = hashlib.sha256()
    for base, dirs, files in os.walk(snapshot_dir):
        dirs.sort()
        for name in sorted(files):
            if name == "meta.json":
                continue
            path = os.path.join(base, name)
            digest.update(os.path.relpath(path, snapshot_dir).encode("utf-8"))
            with open(path, "rb") as fh:
                digest.update(fh.read())
    revision = digest.hexdigest()[:24]
    version_dir = os.path.join(out_dir, "snapshot-version")
    os.replace(snapshot_dir, version_dir)
    os.makedirs(os.path.join(snapshot_dir, "v"), exist_ok=True)
    os.replace(version_dir, os.path.join(snapshot_dir, "v", revision))
    meta["revision"] = revision
    meta["assets_base"] = "v/%s/" % revision
    _dump(os.path.join(snapshot_dir, "meta.json"), meta)

def _dump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.replace(tmp, path)


def _copy_site(out_dir, detail_page="detail"):
    root = storage.ROOT
    for name in ("index.html", "detail.html"):
        with open(os.path.join(root, "templates", name), "r", encoding="utf-8") as fh:
            html = fh.read()
        # 静态托管统一相对路径，兼容 Pages 根目录与 GitHub Pages 子路径
        html = html.replace('href="/static/', 'href="static/').replace('src="/static/', 'src="static/')
        html = html.replace('id="backBtn" href="/"', 'id="backBtn" href="./"')
        if 'src="config.js"' not in html:
            html = html.replace('<script src="static/js/main.js"></script>',
                                '<script src="config.js"></script>\n  <script src="static/js/main.js"></script>')
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as fh:
            fh.write(html)
    for sub in ("css", "js"):
        src_dir = os.path.join(root, "static", sub)
        dst_dir = os.path.join(out_dir, "static", sub)
        os.makedirs(dst_dir, exist_ok=True)
        for name in os.listdir(src_dir):
            if name.endswith((".css", ".js")):
                shutil.copy2(os.path.join(src_dir, name), os.path.join(dst_dir, name))
    config = (
        "window.STOCK_APP = {\n"
        '  mode: "static",\n'
        '  snapshot: "snapshot/",\n'
        '  detailPage: "%s",\n'
        '  updateMode: "%s",\n'
        '  updateBase: %s\n'
        "};\n" % (detail_page,
                  "gateway" if os.environ.get("UPDATE_BASE") or detail_page != "detail.html" else "unavailable",
                  json.dumps(os.environ.get("UPDATE_BASE", "")))
    )
    with open(os.path.join(out_dir, "config.js"), "w", encoding="utf-8") as fh:
        fh.write(config)
    # HTML 引用绑定内容指纹，避免部署后继续执行浏览器缓存中的旧脚本/配置。
    for page in ("index.html", "detail.html"):
        path = os.path.join(out_dir, page)
        with open(path, encoding="utf-8") as fh:
            html = fh.read()
        for asset in ("config.js", "static/js/main.js", "static/css/style.css"):
            with open(os.path.join(out_dir, asset), "rb") as fh:
                fingerprint = hashlib.sha256(fh.read()).hexdigest()[:16]
            html = html.replace('"%s"' % asset, '"%s?v=%s"' % (asset, fingerprint))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(html)
    # Cloudflare Pages 缓存策略：HTML 每次校验；快照按版本号访问，允许浏览器缓存降低重复流量
    headers = (
        "/snapshot/meta.json\n  Cache-Control: no-cache\n\n"
        "/snapshot/v/*\n  Cache-Control: public, max-age=31536000, immutable\n\n"
        "/snapshot/core.json\n  Cache-Control: public, max-age=600\n\n"
        "/snapshot/sparks.json\n  Cache-Control: public, max-age=600\n\n"
        "/snapshot/industries.json\n  Cache-Control: public, max-age=600\n\n"
        "/snapshot/detail/*\n  Cache-Control: public, max-age=86400\n\n"
        "/static/*\n  Cache-Control: public, max-age=600\n\n"
        "/index.html\n  Cache-Control: no-cache\n\n"
        "/detail\n  Cache-Control: no-cache\n"
    )
    with open(os.path.join(out_dir, "_headers"), "w", encoding="utf-8") as fh:
        fh.write(headers)
    with open(os.path.join(out_dir, ".nojekyll"), "w", encoding="utf-8") as fh:
        fh.write("")
    worker = os.path.join(root, "deploy", "_worker.js")
    if os.path.exists(worker):
        shutil.copy2(worker, os.path.join(out_dir, "_worker.js"))


def _dir_size(path):
    total = 0
    for base, _dirs, files in os.walk(path):
        for name in files:
            total += os.path.getsize(os.path.join(base, name))
    return total


def _report(out_dir, meta):
    print("BUILD_OK trade_date=%s count=%d" % (meta["trade_date"], meta["count"]))
    print("coverage=%s" % json.dumps(meta["coverage"], ensure_ascii=False))
    for rel in ("snapshot/core.json", "snapshot/sparks.json", "snapshot/meta.json"):
        path = os.path.join(out_dir, rel if rel.endswith("meta.json") else
                            rel.replace("snapshot/", "snapshot/" + meta["assets_base"]))
        print("%s %.1f MB" % (rel, os.path.getsize(path) / 1048576.0))
    print("snapshot/detail/ %.1f MB" % (_dir_size(os.path.join(out_dir, "snapshot", meta["assets_base"], "detail")) / 1048576.0))
    print("dist total %.1f MB" % (_dir_size(out_dir) / 1048576.0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dist")
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--clean", action="store_true", help="构建前清空输出目录")
    ap.add_argument("--detail-page", default="detail",
                    help="详情页链接：Cloudflare 用 detail，GitHub Pages 用 detail.html")
    args = ap.parse_args()
    if args.clean and os.path.isdir(args.out):
        shutil.rmtree(args.out)
    os.makedirs(args.out, exist_ok=True)
    build(args.out, args.data_dir, detail_page=args.detail_page)


if __name__ == "__main__":
    main()
