"""GitHub Actions 数据更新入口：复用本地抓取/评分链路，产出可托管的静态快照。

模式：
  auto    收盘后（北京时间 >= 15:00）做全量衍生重算，其余时段只刷行情
  full    强制全量（10 年日线 + 中枢/技术/振幅/基本面补齐；首次或数据修复用）
  quotes  只刷实时行情并重算派生与评分（快，盘中用）

数据真实性：任何校验不通过都以非 0 退出，工作流因此不会部署新快照。
"""

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules import enricher, fetcher, storage  # noqa: E402

CST = timezone(timedelta(hours=8))


def _fail(msg):
    print("REFRESH_FAILED: " + msg)
    sys.exit(1)


def _validate(started_at=None):
    doc = storage.load_data_doc_safe() or {}
    stocks = doc.get("stocks") or []
    if len(stocks) < 5000:
        _fail("股票数过少：%d" % len(stocks))
    priced = sum(1 for r in stocks if r.get("price") is not None)
    if priced < len(stocks) * 0.9:
        _fail("行情覆盖不足：%d/%d" % (priced, len(stocks)))
    trade_date = str(doc.get("trade_date") or "")
    try:
        td = datetime.strptime(trade_date, "%Y-%m-%d").date()
    except ValueError:
        _fail("数据日非法：%r" % trade_date)
    age = (datetime.now(CST).date() - td).days
    if age > 10:
        _fail("行情数据过旧：%s（%d 天前）" % (trade_date, age))
    if started_at:
        refreshed = sum(
            1 for r in stocks
            if (r.get("updated_at") or {}).get("quote", "") >= started_at
            and r.get("trade_date") == trade_date and r.get("price") is not None
        )
        if refreshed < len(stocks) * 0.9:
            _fail("本轮真实行情覆盖不足：%d/%d（保留旧数据，停止发布）"
                  % (refreshed, len(stocks)))
    print("VALIDATE_OK count=%d priced=%d trade_date=%s"
          % (len(stocks), priced, trade_date))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("auto", "full", "quotes"), default="auto")
    args = ap.parse_args()

    cfg = storage.load_config()
    now = datetime.now(CST)
    mode = args.mode
    if mode == "auto":
        mode = "full" if now.hour >= 15 else "quotes"
    has_data = os.path.exists(storage.DATA_PATH)
    if not has_data:
        mode = "full"
    print("REFRESH_START mode=%s now=%s has_data=%s" % (mode, now.isoformat(timespec="seconds"), has_data))
    started_at = storage.now_iso()

    status_doc = storage.load_status_safe(default=storage.new_status_doc())
    # 防止上一轮（中断的）状态把本轮直接卡成 paused
    status_doc.setdefault("task", {})["paused"] = False
    status_doc["task"]["stop_requested"] = False

    try:
        fetcher.bs_login()
    except Exception as exc:  # noqa: BLE001
        # BaoStock 仅用于行业兜底；HTTP 行情/财务源仍可继续
        storage.log("BaoStock 登录失败（继续使用 HTTP 源）：%s" % exc)

    try:
        if mode == "full":
            enricher.run_build(
                cfg, codes=None,
                phases=("centers", "technical", "metrics", "fundamental"),
                mode="refresh", status_doc=status_doc)
        else:
            # phases 为空 + batch 模式：不触发日线回溯，只应用实时行情并重算派生/评分
            enricher.run_build(
                cfg, codes=None, phases=(), mode="batch", status_doc=status_doc)
    finally:
        fetcher.bs_logout()

    _validate(started_at)


if __name__ == "__main__":
    main()
