"""存储层：路径常量、日志、JSON 原子读写、备份、损坏恢复、内存缓存。

对上层屏蔽文件细节，后续可替换为 SQLite 而不改调用方。
"""

import json
import os
import shutil
import threading
from datetime import datetime

# ---- 路径常量 ----
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
ROE_DIR = os.path.join(DATA_DIR, "roe_history")
INCOME_DIR = os.path.join(DATA_DIR, "income_history")
PRICE_HIST_DIR = os.path.join(DATA_DIR, "price_hist")
# 近10年月末收盘价月线（首页「10年股价」线图），按股票分散缓存
MONTHLY_DIR = os.path.join(DATA_DIR, "monthly_hist")
CACHE_DIR = os.path.join(ROOT, "cache")
LOG_DIR = os.path.join(ROOT, "logs")

CONFIG_PATH = os.path.join(ROOT, "config.json")
DATA_PATH = os.path.join(DATA_DIR, "data.json")
STATUS_PATH = os.path.join(DATA_DIR, "status.json")
POOL_PATH = os.path.join(DATA_DIR, "stock_pool.json")
# 用户手工维护的个股交易计划价（买入目标价/一次补仓价/二次补仓价/止盈目标价）
PLAN_PATH = os.path.join(DATA_DIR, "user_plan.json")
# 到价提醒：当日已触发去重状态（按交易日滚动重置）
ALERT_STATE_PATH = os.path.join(DATA_DIR, "alert_state.json")
# 到价提醒：事件历史（供前端铃铛/通知中心展示，定长截断）
ALERT_LOG_PATH = os.path.join(DATA_DIR, "alert_events.json")
INDUSTRY_PATH = os.path.join(DATA_DIR, "industry_map.json")
# 北交所 920 段行业补丁（东财/新浪逐只取得，持久缓存以避免每日刷新逐只重抓）
BJ_INDUSTRY_PATH = os.path.join(DATA_DIR, "industry_bj_patch.json")

for _d in (DATA_DIR, BACKUP_DIR, ROE_DIR, INCOME_DIR, PRICE_HIST_DIR,
           MONTHLY_DIR, CACHE_DIR, LOG_DIR):
    os.makedirs(_d, exist_ok=True)

# ---- 全局锁（进程内串行化读写）----
_lock = threading.RLock()

# ---- 简单内存缓存：path -> (mtime, obj) ----
_cache = {}


def now_iso():
    # 类型: () -> str
    return datetime.now().isoformat(timespec="seconds")


def today():
    # 类型: () -> str
    return datetime.now().strftime("%Y-%m-%d")


def log(msg):
    """统一日志：写文件 + 标准输出，强制 flush，避免长任务误判卡死。"""
    line = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        with open(os.path.join(LOG_DIR, "app.log"), "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
    except Exception:
        pass


def load_config():
    # 类型: () -> dict
    with _lock:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    # 云端只读部署开关：环境变量 STOCK_READ_ONLY=1 强制只读，不污染本地 config.json
    if os.environ.get("STOCK_READ_ONLY", "").lower() in ("1", "true", "yes"):
        cfg["read_only"] = True
    return cfg


def _read_raw(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_json(path, default=None, use_cache=True):
    """读取 JSON（带 mtime 缓存）。文件缺失返回 default。"""
    with _lock:
        if not os.path.exists(path):
            return default
        mtime = os.path.getmtime(path)
        if use_cache:
            hit = _cache.get(path)
            if hit and hit[0] == mtime:
                return hit[1]
        try:
            obj = _read_raw(path)
        except (json.JSONDecodeError, ValueError):
            raise
        _cache[path] = (mtime, obj)
        return obj


def save_json_atomic(path, obj):
    """原子写：先写 .tmp 再 os.replace，保证目标始终是完整 JSON。"""
    with _lock:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        _cache.pop(path, None)
        return path


def latest_backup(name):
    """返回某文件最近备份目录（按日期倒序）。"""
    if not os.path.isdir(BACKUP_DIR):
        return None
    dates = sorted(
        [d for d in os.listdir(BACKUP_DIR) if os.path.isdir(os.path.join(BACKUP_DIR, d))],
        reverse=True,
    )
    for d in dates:
        cand = os.path.join(BACKUP_DIR, d, name)
        if os.path.exists(cand):
            return cand
    return None


def backup_current():
    """每日备份 data.json / status.json，当天只做一次。"""
    target_dir = os.path.join(BACKUP_DIR, today())
    did = False
    for src in (DATA_PATH, STATUS_PATH):
        if os.path.exists(src):
            os.makedirs(target_dir, exist_ok=True)
            dst = os.path.join(target_dir, os.path.basename(src))
            if not os.path.exists(dst):
                shutil.copy2(src, dst)
                did = True
    if did:
        log("已备份到 %s" % target_dir)
    return target_dir


def load_data_doc_safe(use_cache=True):
    """读取主数据；损坏时从最近备份恢复；无备份返回 None。"""
    with _lock:
        for path in (DATA_PATH,):
            try:
                return load_json(path, default=None, use_cache=use_cache)
            except (json.JSONDecodeError, ValueError) as exc:
                log("data.json 解析失败(%s)，尝试备份恢复" % exc)
                bak = latest_backup("data.json")
                if bak:
                    obj = _read_raw(bak)
                    save_json_atomic(path, obj)
                    log("已从备份恢复: %s" % bak)
                    return obj
                return None
    return None


def load_status_safe(default=None):
    with _lock:
        try:
            return load_json(STATUS_PATH, default=default)
        except (json.JSONDecodeError, ValueError) as exc:
            log("status.json 解析失败(%s)，尝试备份恢复" % exc)
            bak = latest_backup("status.json")
            if bak:
                obj = _read_raw(bak)
                save_json_atomic(STATUS_PATH, obj)
                return obj
            return default


def new_status_doc():
    return {
        "updated_at": now_iso(),
        "task": {
            "running": False,
            "paused": False,
            "phase": "centers",
            "mode": None,
            "last_code": None,
            "started_at": None,
            "finished_at": None,
            "processed": 0,
            "succeeded": 0,
            "failed": 0,
            "skipped": 0,
            "last_error": None,
        },
        "stocks": {},
    }


def new_pool_doc():
    return {"updated_at": now_iso(), "codes": [], "items": {}}


def new_plan_doc():
    """用户交易计划价：{items: {code: {buy_target, add1, add2, sell_target, updated_at}}}。"""
    return {"updated_at": now_iso(), "items": {}}


def new_alert_state_doc():
    """到价提醒当日去重状态：fired[code][field] = {target, at}，交易日变更整体重置。"""
    return {"trade_date": today(), "last_slot": None, "fired": {}}


def new_alert_log_doc():
    """到价提醒事件历史：最新在前，定长截断，read 控制铃铛未读角标。"""
    return {"updated_at": now_iso(), "events": []}


def roe_history_path(code):
    """单只股票 ROE 历史缓存文件路径（code 形如 sh.600000）。"""
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(code))
    return os.path.join(ROE_DIR, safe + ".json")


def income_history_path(code):
    """单只股票逐年营收/净利润（年报）缓存文件路径（code 形如 sh.600000）。"""
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(code))
    return os.path.join(INCOME_DIR, safe + ".json")


def price_hist_path(code):
    """单只股票近 5 年日 high/low 序列文件路径（用于自定义区间振幅）。"""
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(code))
    return os.path.join(PRICE_HIST_DIR, safe + ".json")


def monthly_hist_path(code):
    """单只股票近 10 年月末收盘价月线缓存文件路径（code 形如 sh.600000）。"""
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(code))
    return os.path.join(MONTHLY_DIR, safe + ".json")
