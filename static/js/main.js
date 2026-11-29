/* A股做T候选股筛选系统 — 前端逻辑（首页 + 详情页） */
(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };

  var NA = '<span class="na">补齐中</span>';

  function num(v, digits) {
    if (v === null || v === undefined) return null;
    var n = Number(v);
    if (isNaN(n)) return null;
    if (digits !== undefined) return n.toFixed(digits);
    return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }

  function numCell(v, digits) {
    var s = num(v, digits);
    return s === null ? NA : s;
  }

  function pctCell(v, digits) {
    if (v === null || v === undefined) return NA;
    var cls = Number(v) >= 0 ? "up" : "down";
    return '<span class="' + cls + '">' + num(v, digits === undefined ? 2 : digits) + "%</span>";
  }

  // 把已按横轴槽位 xi(0=第10年 … 9=今年) 排好序的点切成连续段：
  // 相邻点 xi 不连续 = 中间有缺失年份，线段在缺口处断开、填充带也不跨越，
  // 绝不用一条斜线把缺失年份"连"出来（宁缺毋滥）。
  function sparkSegments(pts) {
    var segs = [], cur = [];
    pts.forEach(function (p) {
      if (cur.length && p.xi !== cur[cur.length - 1].xi + 1) {
        segs.push(cur);
        cur = [];
      }
      cur.push(p);
    });
    if (cur.length) segs.push(cur);
    return segs;
  }

  // 近10年价格中枢趋势缩略图（内联 SVG，零依赖）。
  // 数据全部来自 r.centers 真实年度中枢，不做任何模拟；横轴按年份固定定位（左=第10年，右=今年），
  // 缺失年份留空；末年中枢≥首年用红色（上行趋势），否则绿色；悬停 title 查看每年明细。
  function trendSvg(r) {
    var entries = (r && r.centers) || {};
    var pts = [];
    for (var off = 10; off >= 1; off--) {
      var e = entries[off] || {};
      var cv = Number(e.center);
      if (e.status === "not_listed" || e.center === null || e.center === undefined || isNaN(cv)) continue;
      pts.push({ xi: 10 - off, year: e.year, v: cv });  // xi: 0=最左(第10年) … 9=最右(第1年)
    }
    if (pts.length < 2) return '<span class="muted">—</span>';
    var W = 72, H = 26, P = 4;
    var vmin = Infinity, vmax = -Infinity;
    pts.forEach(function (p) { if (p.v < vmin) vmin = p.v; if (p.v > vmax) vmax = p.v; });
    var span = vmax - vmin || 1;
    pts.forEach(function (p) {
      p.x = P + p.xi / 9 * (W - 2 * P);
      p.y = H - P - (p.v - vmin) / span * (H - 2 * P);
    });
    var rising = pts[pts.length - 1].v >= pts[0].v;
    var col = rising ? "var(--up)" : "var(--down)";
    var baseY = (H - P).toFixed(1);
    // 缺年断开：每段各自画线与面积，孤立年份只画点
    var area = "", lines = "", ends = [];
    sparkSegments(pts).forEach(function (sg) {
      ends.push(sg[0]);
      ends.push(sg[sg.length - 1]);
      if (sg.length < 2) return;
      area += "M" + sg[0].x.toFixed(1) + "," + baseY;
      var ln = "";
      sg.forEach(function (p) {
        var c = p.x.toFixed(1) + "," + p.y.toFixed(1);
        area += " L" + c;
        ln += (ln ? " " : "") + c;
      });
      area += " L" + sg[sg.length - 1].x.toFixed(1) + "," + baseY + " Z";
      lines += '<polyline points="' + ln + '" style="fill:none;stroke:' + col +
        '" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round"></polyline>';
    });
    var tip = pts.map(function (p) { return p.year + "年 中枢 " + num(p.v, 2); }).join("\n");
    var dots = ends.map(function (p) {
      return '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="1.7" style="fill:' + col + '"></circle>';
    }).join("");
    return '<svg class="spark" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H +
      '" role="img" aria-label="近10年中枢趋势"><title>' + tip + "</title>" +
      '<path d="' + area + '" style="fill:' + col + '" fill-opacity="0.12" stroke="none"></path>' +
      lines + dots + "</svg>";
  }

  // 近10年「年最高 / 年最低」区间趋势缩略图：上沿=每年最高价（红）、下沿=每年最低价（绿），
  // 中间为中性区间带。数据全部来自 r.centers 真实 high/low，不做模拟；
  // 横轴按年份固定（左=第10年，右=今年），缺年留空；悬停 title 查看每年高低。
  function rangeSvg(r) {
    var entries = (r && r.centers) || {};
    var pts = [];
    for (var off = 10; off >= 1; off--) {
      var e = entries[off] || {};
      var hi = Number(e.high), lo = Number(e.low);
      if (e.status === "not_listed" || e.high === null || e.high === undefined || isNaN(hi) ||
          e.low === null || e.low === undefined || isNaN(lo)) continue;
      pts.push({ xi: 10 - off, year: e.year, hi: hi, lo: lo });
    }
    if (pts.length < 2) return '<span class="muted">—</span>';
    var W = 72, H = 26, P = 4;
    var vmin = Infinity, vmax = -Infinity;
    pts.forEach(function (p) { if (p.lo < vmin) vmin = p.lo; if (p.hi > vmax) vmax = p.hi; });
    var span = vmax - vmin || 1;
    pts.forEach(function (p) {
      p.x = P + p.xi / 9 * (W - 2 * P);
      p.yh = H - P - (p.hi - vmin) / span * (H - 2 * P);
      p.yl = H - P - (p.lo - vmin) / span * (H - 2 * P);
    });
    var hiCol = "var(--up)";    // 年最高：红
    var loCol = "var(--down)";  // 年最低：绿
    var bandCol = "var(--accent)";  // 区间带：中性蓝，不暗示涨跌
    // 区间带与高/低线均按连续年份分段，缺年断开、不跨缺口
    var band = "", hiLine = "", loLine = "", hiEnds = [];
    sparkSegments(pts).forEach(function (sg) {
      hiEnds.push(sg[0]);
      hiEnds.push(sg[sg.length - 1]);
      band += "M" + sg[0].x.toFixed(1) + "," + sg[0].yh.toFixed(1);
      var hi = "", lo = "";
      sg.forEach(function (p) {
        band += " L" + p.x.toFixed(1) + "," + p.yh.toFixed(1);
        hi += (hi ? " " : "") + p.x.toFixed(1) + "," + p.yh.toFixed(1);
      });
      for (var kk = sg.length - 1; kk >= 0; kk--) {
        var q = sg[kk];
        band += " L" + q.x.toFixed(1) + "," + q.yl.toFixed(1);
        lo = q.x.toFixed(1) + "," + q.yl.toFixed(1) + (lo ? " " : "") + lo;
      }
      band += " Z";
      if (sg.length >= 2) {
        hiLine += '<polyline points="' + hi + '" style="fill:none;stroke:' + hiCol +
          '" stroke-width="1.3" stroke-linejoin="round" stroke-linecap="round"></polyline>';
        loLine += '<polyline points="' + lo + '" style="fill:none;stroke:' + loCol +
          '" stroke-width="1.3" stroke-linejoin="round" stroke-linecap="round"></polyline>';
      }
    });
    var tip = pts.map(function (p) {
      return p.year + "年 高" + num(p.hi, 2) + " 低" + num(p.lo, 2);
    }).join("\n");
    var hiDots = hiEnds.map(function (p) {
      return '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.yh.toFixed(1) + '" r="1.5" style="fill:' + hiCol + '"></circle>';
    }).join("");
    return '<svg class="spark" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H +
      '" role="img" aria-label="近10年高低区间趋势"><title>' + tip + "</title>" +
      '<path d="' + band + '" style="fill:' + bandCol + '" fill-opacity="0.10" stroke="none"></path>' +
      hiLine + loLine + hiDots + "</svg>";
  }

  // 近10年每年「年报加权 ROE(%)」趋势缩略图：数据 r.roe_hist=[{year,roe}]，
  // 按自然年对齐到固定横轴（左=第10年，右=今年）。每年画一个圆点：ROE<0 蓝点、ROE≥0 黄点，
  // 点间用中性灰细线串联看趋势，跨 0 画零线；不足 2 点显示 —。
  function roeSvg(r) {
    var rows = (r && r.roe_hist) || [];
    var base = state.year || 0;
    var pts = [];
    rows.forEach(function (d) {
      var yy = Number(d.year), v = Number(d.roe);
      if (!yy || d.roe === null || d.roe === undefined || isNaN(v)) return;
      var off = base - yy + 1;  // 1=今年
      if (off < 1 || off > 10) return;
      pts.push({ xi: 10 - off, year: yy, v: v });
    });
    if (pts.length < 2) return '<span class="muted">—</span>';
    var W = 72, H = 26, P = 4;
    var vmin = Infinity, vmax = -Infinity;
    pts.forEach(function (p) { if (p.v < vmin) vmin = p.v; if (p.v > vmax) vmax = p.v; });
    var span = vmax - vmin || 1;
    var crossZero = vmin < 0 && vmax > 0;
    var yOf = function (v) { return H - P - (v - vmin) / span * (H - 2 * P); };
    pts.forEach(function (p) { p.x = P + p.xi / 9 * (W - 2 * P); p.y = yOf(p.v); });
    var negCol = "var(--accent)";  // 亏损：蓝点
    var posCol = "#f5c542";         // 盈利：黄点
    // 缺年断开：只在连续年份的点之间连线，不跨缺口；孤立年份保留点、不拉线
    var lineSegs = sparkSegments(pts).filter(function (sg) { return sg.length >= 2; }).map(function (sg) {
      var ln = sg.map(function (p) { return p.x.toFixed(1) + "," + p.y.toFixed(1); }).join(" ");
      return '<polyline points="' + ln + '" style="fill:none;stroke:#5f728f" ' +
        'stroke-width="1" stroke-linejoin="round" stroke-linecap="round"></polyline>';
    }).join("");
    var zero = "";
    if (crossZero) {
      var y0 = yOf(0);
      zero = '<line x1="' + P + '" y1="' + y0.toFixed(1) + '" x2="' + (W - P) + '" y2="' + y0.toFixed(1) +
        '" style="stroke:var(--line);stroke-width:0.7;stroke-dasharray:2,2"></line>';
    }
    var dots = pts.map(function (p) {
      return '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="2" style="fill:' +
        (p.v < 0 ? negCol : posCol) + '"></circle>';
    }).join("");
    var tip = pts.map(function (p) {
      return p.year + "年 ROE " + num(p.v, 2) + "%（" + (p.v < 0 ? "亏损" : "盈利") + "）";
    }).join("\n");
    return '<svg class="spark" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H +
      '" role="img" aria-label="近10年年报ROE趋势"><title>' + tip + "</title>" + zero +
      lineSegs + dots + "</svg>";
  }

  // 近10年「月末收盘价」走势缩略图：数据 r.price_monthly=[{month,date,close,live?}]，
  // 以数据日所在月为最右槽（共 120 个月份槽，左=10年前），次新股只占右侧若干槽、左侧留空；
  // 整月停牌造成的月份缺口按槽位断开、绝不斜线连缺口。蓝线+淡面积，悬停 title 看区间与近12个月明细。
  function priceSvg(r) {
    var rows = (r && r.price_monthly) || [];
    if (!rows.length) return NA;  // 回填未覆盖：显「补齐中」，不造数
    var anchor = state.tradeMonth || rows[rows.length - 1].month;  // "YYYY-MM"
    var anchorIdx = (+anchor.slice(0, 4)) * 12 + (+anchor.slice(5, 7));
    var SLOTS = 120;
    var pts = [];
    rows.forEach(function (d) {
      var m = String(d.month || "");
      var v = Number(d.close);
      if (m.length !== 7 || d.close === null || d.close === undefined || isNaN(v)) return;
      var idx = anchorIdx - ((+m.slice(0, 4)) * 12 + (+m.slice(5, 7)));  // 0=数据月
      if (idx < 0 || idx > SLOTS - 1) return;
      pts.push({ xi: SLOTS - 1 - idx, month: m, date: d.date, v: v, live: !!d.live });
    });
    if (!pts.length) return NA;
    pts.sort(function (a, b) { return a.xi - b.xi; });
    var W = 72, H = 26, P = 4;
    var vmin = Infinity, vmax = -Infinity;
    pts.forEach(function (p) { if (p.v < vmin) vmin = p.v; if (p.v > vmax) vmax = p.v; });
    var span = vmax - vmin || 1;
    pts.forEach(function (p) {
      p.x = P + p.xi / (SLOTS - 1) * (W - 2 * P);
      p.y = H - P - (p.v - vmin) / span * (H - 2 * P);
    });
    var col = "var(--accent)";
    var baseY = (H - P).toFixed(1);
    // 缺口断开：每段各自画线与面积，孤立月份只画点
    var area = "", lines = "", ends = [];
    sparkSegments(pts).forEach(function (sg) {
      ends.push(sg[0]);
      ends.push(sg[sg.length - 1]);
      if (sg.length < 2) return;
      area += "M" + sg[0].x.toFixed(1) + "," + baseY;
      var ln = "";
      sg.forEach(function (p) {
        var c = p.x.toFixed(1) + "," + p.y.toFixed(1);
        area += " L" + c;
        ln += (ln ? " " : "") + c;
      });
      area += " L" + sg[sg.length - 1].x.toFixed(1) + "," + baseY + " Z";
      lines += '<polyline points="' + ln + '" style="fill:none;stroke:' + col +
        '" stroke-width="1.3" stroke-linejoin="round" stroke-linecap="round"></polyline>';
    });
    var hiP = pts.reduce(function (a, b) { return b.v > a.v ? b : a; });
    var loP = pts.reduce(function (a, b) { return b.v < a.v ? b : a; });
    var lastP = pts[pts.length - 1];
    var tip = "月末收盘价（前复权）共 " + pts.length + " 个月\n" +
      "最高 " + hiP.month + " " + num(hiP.v, 2) + "\n" +
      "最低 " + loP.month + " " + num(loP.v, 2) + "\n" +
      "最新 " + lastP.month + " " + num(lastP.v, 2) + (lastP.live ? "（当日现价）" : "") +
      "\n— 近12个月 —\n" +
      pts.slice(-12).map(function (p) { return p.month + " " + num(p.v, 2); }).join("\n");
    var dots = ends.map(function (p) {
      return '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="1.6" style="fill:' + col + '"></circle>';
    }).join("");
    return '<svg class="spark" width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + " " + H +
      '" role="img" aria-label="近10年月末收盘价走势"><title>' + tip + "</title>" +
      '<path d="' + area + '" style="fill:' + col + '" fill-opacity="0.12" stroke="none"></path>' +
      lines + dots + "</svg>";
  }

  function api(method, url, body) {
    if (STATIC) return staticApi(method, url, body);
    var opt = { method: method, headers: { "Content-Type": "application/json" } };
    if (body !== undefined) opt.body = JSON.stringify(body);
    return fetch(url, opt).then(function (r) {
      if (!r.ok) {
        return r.json().catch(function () { return { detail: r.statusText }; }).then(function (e) {
          throw new Error(e.detail || ("HTTP " + r.status));
        });
      }
      return r.json();
    });
  }

  // ======================================================================
  // 首页
  // ======================================================================

  var state = { page: 1, page_size: 100, sort_by: "score", sort_order: "desc", year: null, tradeMonth: null, readOnly: false };
  var watch = {};
  var plan = {};   // 用户手工计划价 {code: {buy_target, add1, add2}}，来自 /api/plan

  // ======================================================================
  // 静态托管模式（Cloudflare Pages 等）：数据来自 snapshot/*.json
  // 本地 FastAPI 模式完全不进入这些分支，行为与原版一致。
  // ======================================================================
  var STATIC = !!(window.STOCK_APP && window.STOCK_APP.mode === "static");
  var SNAP_BASE = (window.STOCK_APP && window.STOCK_APP.snapshot) || "snapshot/";
  var DETAIL_PAGE = (window.STOCK_APP && window.STOCK_APP.detailPage) || "/detail";
  var LS_WATCH = "ls_watch_v1";
  var LS_PLAN = "ls_plan_v1";
  var LS_UPDATE_KEY = "ls_update_key_v1";
  var APP_CFG = window.STOCK_APP || {};

  var staticReady = null, staticCore = null, staticRows = [], staticByCode = {};
  var staticMeta = null, staticSparks = null, staticIndustries = null;
  var staticAssetsBase = SNAP_BASE;
  var staticRendered = false;
  var staticUpdateTimer = null;

  // 个人数据加密信封（收藏 + 手工计划价）：公开站点只存密文，口令在浏览器内解密
  var LS_PERSONAL_CACHE = "ls_personal_unlocked_v1"; // 「记住本设备」7 天
  var SS_PERSONAL_CACHE = "ls_personal_session_v1";  // 当前标签会话，关浏览器即失效
  var PERSONAL_TTL_DAYS = 7;
  var personalHash = "";

  function lsGet(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function lsSet(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) { /* 隐私模式忽略 */ }
  }
  function lsJson(key, fallback) {
    var raw = lsGet(key);
    if (!raw) return fallback;
    try { return JSON.parse(raw) || fallback; } catch (e) { return fallback; }
  }

  function expandMonthly(text, anchorMonth, live) {
    // 120 槽紧凑串 → [{month, close, live}]，缺失槽跳过（图上断开），绝不补点
    if (!text || !anchorMonth) return null;
    var slots = String(text).split(",");
    var n = slots.length;
    var ay = Number(anchorMonth.slice(0, 4)), am = Number(anchorMonth.slice(5, 7));
    if (!ay || !am) return null;
    var base = ay * 12 + (am - 1);
    var pts = [];
    for (var i = 0; i < n; i++) {
      if (slots[i] === "") continue;
      var t = base - ((n - 1) - i);
      var m = t % 12 + 1;
      pts.push({
        month: Math.floor(t / 12) + "-" + (m < 10 ? "0" : "") + m,
        close: Number(slots[i]),
        live: !!(live && i === n - 1)
      });
    }
    return pts;
  }

  function loadStaticSparks() {
    if (staticSparks) return Promise.resolve(staticSparks);
    var ver = encodeURIComponent((staticMeta && (staticMeta.built_at || staticMeta.trade_date)) || "");
    return fetch(staticAssetsBase + "sparks.json?v=" + ver).then(function (resp) {
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      return resp.json();
    }).then(function (doc) {
      var anchor = doc.anchor_month || (staticCore && staticCore.anchor_month);
      var rows = doc.rows || {};
      Object.keys(rows).forEach(function (code) {
        var row = staticByCode[code];
        if (!row) return;
        row.roe_hist = rows[code].roe_hist || [];
        row.price_monthly = expandMonthly(rows[code].price_monthly, anchor, !!rows[code].pm_live);
        row.pm_live = !!rows[code].pm_live;
      });
      staticSparks = doc;
      // 首屏已渲染则补画走势图；图形失败只影响这两列（显补齐中），不影响主表
      if (staticRendered && document.body.dataset.page !== "detail") loadData();
      return doc;
    }).catch(function (err) {
      console.error("走势图快照加载失败", err);
      var pill = $("taskPill");
      if (pill) { pill.textContent = "走势图加载失败：" + err.message; pill.className = "pill"; }
      return null;
    });
  }

  function ensureStatic() {
    if (staticReady) return staticReady;
    staticReady = fetch(SNAP_BASE + "meta.json?t=" + Date.now(), { cache: "no-store" }).then(function (resp) {
      if (!resp.ok) throw new Error("快照元数据加载失败 HTTP " + resp.status);
      return resp.json();
    }).then(function (meta) {
      staticMeta = meta;
      staticAssetsBase = SNAP_BASE + (meta.assets_base || "");
      var ver = encodeURIComponent(meta.built_at || meta.trade_date || "");
      return fetch(staticAssetsBase + "core.json?v=" + ver).then(function (resp) {
        if (!resp.ok) throw new Error("快照数据加载失败 HTTP " + resp.status);
        return resp.json();
      });
    }).then(function (core) {
      staticCore = core;
      staticRows = core.rows || [];
      staticByCode = {};
      staticRows.forEach(function (row) { staticByCode[row.code] = row; });
      loadStaticSparks();   // 后台补齐，不阻塞首屏
      return core;
    }).catch(function (err) {
      staticReady = null;
      throw err;
    });
    return staticReady;
  }

  function sNum(q, key) {
    var raw = q.get(key);
    if (raw === null || raw === "") return null;
    var v = Number(raw);
    return isNaN(v) ? null : v;
  }
  function inRange(v, lo, hi) {
    if (v === null || v === undefined) return false;
    if (lo !== null && v < lo) return false;
    if (hi !== null && v > hi) return false;
    return true;
  }
  function staticAmp(row, windowKey) {
    var wins = row.amplitude_windows || {};
    return wins[windowKey];
  }
  function staticTurnover(row, windowKey) {
    return (row.turnover_avg || {})[String(windowKey)];
  }
  function staticYearlyAmp(row, offset) {
    return (row.yearly_amplitude || {})[String(offset)];
  }
  function staticCenterDrifts(row, years) {
    var centers = row.centers || {};
    var vals = [];
    for (var off = 1; off <= years; off++) {
      var entry = centers[String(off)] || {};
      if (entry.status === "not_listed" || entry.center === null || entry.center === undefined) return null;
      vals.push(Number(entry.center));
    }
    var drifts = [];
    for (var i = vals.length - 1; i > 0; i--) {
      var newer = vals[i - 1], older = vals[i];
      if (!(older > 0)) return null;
      drifts.push((newer - older) / older * 100);
    }
    return drifts;
  }
  function staticAdd2Gap(row) {
    var price = row.price;
    if (price === null || price === undefined) return null;
    var manual = (plan[row.code] || {}).add2;
    var add2 = (manual === null || manual === undefined)
      ? (row.plan_sys || {}).add2 : Number(manual);
    if (add2 === null || add2 === undefined || add2 <= 0) return null;
    return Math.round((Number(price) - add2) / add2 * 10000) / 100;
  }
  function staticSort(rows, opts) {
    var keyfn;
    if (opts.sort_by === "amplitude") {
      keyfn = function (r) { return staticAmp(r, opts.amp_window); };
    } else if (opts.sort_by === "add2_gap") {
      keyfn = staticAdd2Gap;
    } else {
      var map = {
        score: function (r) { return (r.score || {}).total; },
        price: function (r) { return r.price; },
        mcap_yi: function (r) { return r.mcap_yi; },
        amount_yi: function (r) { return r.amount_yi; },
        pe: function (r) { return r.pe; },
        deviation: function (r) { return r.dev1; },
        turn1: function (r) { return staticTurnover(r, 1); },
        turn3: function (r) { return staticTurnover(r, 3); },
        turn5: function (r) { return staticTurnover(r, 5); },
        turn20: function (r) { return staticTurnover(r, 20); }
      };
      keyfn = map[opts.sort_by] || map.score;
    }
    var reverse = opts.sort_order !== "asc";
    var decorated = rows.map(function (row, idx) {
      var v = keyfn(row);
      var isNull = (v === null || v === undefined);
      return { row: row, idx: idx, isNull: isNull ? 1 : 0, key: isNull ? 0 : (reverse ? -v : v) };
    });
    decorated.sort(function (a, b) {
      if (a.isNull !== b.isNull) return a.isNull - b.isNull;
      if (a.key !== b.key) return a.key - b.key;
      return a.idx - b.idx;
    });
    return decorated.map(function (x) { return x.row; });
  }

  function staticQuery(q) {
    var opts = {
      keyword: (q.get("keyword") || "").trim().toLowerCase(),
      price_min: sNum(q, "price_min"), price_max: sNum(q, "price_max"),
      amp_min: sNum(q, "amp_min"), amp_max: sNum(q, "amp_max"),
      ya_min: sNum(q, "ya_min"), ya_max: sNum(q, "ya_max"),
      to_min: sNum(q, "to_min"), to_max: sNum(q, "to_max"),
      amount_min: sNum(q, "amount_min"), amount_max: sNum(q, "amount_max"),
      dev1_min: sNum(q, "dev1_min"), dev1_max: sNum(q, "dev1_max"),
      mcap_min: sNum(q, "mcap_min"), mcap_max: sNum(q, "mcap_max"),
      pe_min: sNum(q, "pe_min"), pe_max: sNum(q, "pe_max"),
      roe_min: sNum(q, "roe_min"), roe_max: sNum(q, "roe_max"),
      cd_min: sNum(q, "cd_min"), cd_max: sNum(q, "cd_max"),
      board: q.get("board") || "", industry: q.get("industry") || "",
      grade: q.get("grade") || "", action: q.get("action") || "",
      center_status: q.get("center_status") || "",
      tech_status: q.get("tech_status") || "",
      fund_status: q.get("fund_status") || "",
      ya_start: Number(q.get("ya_start") || 1),
      ya_end: Number(q.get("ya_end") || 1),
      turn_window: Number(q.get("turn_window") || 5),
      cd_years: Number(q.get("cd_years") || 5),
      amp_window: q.get("amp_window") || "ytd",
      watch_only: q.get("watch_only") === "true",
      include_incomplete: q.get("include_incomplete") === "true",
      page: Math.max(1, Number(q.get("page") || 1)),
      page_size: Number(q.get("page_size") || 100),
      sort_by: q.get("sort_by") || "score",
      sort_order: q.get("sort_order") || "desc"
    };
    // 托管版没有 5 年日线序列，自定义区间振幅不可用：回退今年以来并给出提示
    if (opts.amp_window === "custom") opts.amp_window = "ytd";

    var out = staticRows.filter(function (row) {
      if (opts.watch_only && !watch[row.code]) return false;
      if (opts.keyword) {
        var name = String(row.name || "").toLowerCase();
        var code = String(row.code || "").toLowerCase().replace(/\./g, "");
        var symbol = String(row.symbol || "").toLowerCase();
        if (name.indexOf(opts.keyword) < 0 && code.indexOf(opts.keyword) < 0 &&
            symbol.indexOf(opts.keyword) < 0) return false;
      }
      if (!opts.include_incomplete && !opts.watch_only) {
        if (!row.flags || !row.flags.centers_done) {
          var c1 = (row.centers || {})["1"] || {};
          if (c1.center === null || c1.center === undefined) return false;
        }
      }
      if (opts.price_min !== null || opts.price_max !== null) {
        if (!inRange(row.price, opts.price_min, opts.price_max)) return false;
      }
      if (opts.amp_min !== null || opts.amp_max !== null) {
        if (!inRange(staticAmp(row, opts.amp_window), opts.amp_min, opts.amp_max)) return false;
      }
      if (opts.ya_min !== null || opts.ya_max !== null) {
        for (var off = opts.ya_start; off <= opts.ya_end; off++) {
          if (!inRange(staticYearlyAmp(row, off), opts.ya_min, opts.ya_max)) return false;
        }
      }
      if (opts.to_min !== null || opts.to_max !== null) {
        if (!inRange(staticTurnover(row, opts.turn_window), opts.to_min, opts.to_max)) return false;
      }
      if (opts.amount_min !== null || opts.amount_max !== null) {
        if (!inRange(row.amount_yi, opts.amount_min, opts.amount_max)) return false;
      }
      if (opts.dev1_min !== null || opts.dev1_max !== null) {
        if (!inRange(row.dev1, opts.dev1_min, opts.dev1_max)) return false;
      }
      if (opts.mcap_min !== null || opts.mcap_max !== null) {
        if (!inRange(row.mcap_yi, opts.mcap_min, opts.mcap_max)) return false;
      }
      if (opts.pe_min !== null || opts.pe_max !== null) {
        if (!inRange(row.pe, opts.pe_min, opts.pe_max)) return false;
      }
      if (opts.roe_min !== null || opts.roe_max !== null) {
        if (!inRange(row.roe, opts.roe_min, opts.roe_max)) return false;
      }
      if (opts.cd_min !== null || opts.cd_max !== null) {
        var drifts = staticCenterDrifts(row, opts.cd_years);
        if (!drifts) return false;
        for (var i = 0; i < drifts.length; i++) {
          if (!inRange(drifts[i], opts.cd_min, opts.cd_max)) return false;
        }
      }
      if (opts.board && row.board !== opts.board) return false;
      if (opts.industry && row.industry !== opts.industry) return false;
      if (opts.grade && (row.score || {}).grade !== opts.grade) return false;
      if (opts.action && (row.score || {}).action !== opts.action) return false;
      if (opts.center_status === "done" && !(row.flags || {}).centers_done) return false;
      if (opts.center_status === "pending" && (row.flags || {}).centers_done) return false;
      if (opts.tech_status === "done" && !(row.flags || {}).tech_done) return false;
      if (opts.tech_status === "pending" && (row.flags || {}).tech_done) return false;
      if (opts.fund_status === "done" && !(row.flags || {}).fund_done) return false;
      if (opts.fund_status === "pending" && (row.flags || {}).fund_done) return false;
      return true;
    });

    out = staticSort(out, opts);
    var total = out.length, pageSize = opts.page_size;
    var items = out.slice((opts.page - 1) * pageSize, opts.page * pageSize).map(function (row) {
      var view = {};
      for (var k in row) view[k] = row[k];
      view._amp_view = staticAmp(row, opts.amp_window);
      view.add2_gap = staticAdd2Gap(row);
      return view;
    });
    staticRendered = true;
    return {
      page: opts.page,
      page_size: pageSize,
      total: total,
      total_pages: total ? Math.ceil(total / pageSize) : 0,
      trade_date: staticCore.trade_date,
      generated_at: staticCore.generated_at,
      read_only: true,
      mode: "static",
      items: items
    };
  }

  function staticStatusDoc() {
    var c = (staticMeta && staticMeta.coverage) || {};
    var count = (staticMeta && staticMeta.count) || 0;
    return {
      task: { running: false, paused: false, phase: null, processed: 0 },
      counts: {
        total: count,
        centers_done: c.centers || 0,
        tech_done: c.technical || 0,
        metrics_done: c.centers || 0,
        fund_done: c.fundamental || 0
      },
      trade_date: staticMeta && staticMeta.trade_date,
      generated_at: staticMeta && staticMeta.generated_at,
      built_at: staticMeta && staticMeta.built_at,
      read_only: false,
      static: true
    };
  }

  function staticDetail(code) {
    return apiEnsureStatic().then(function () {
      var row = staticByCode[code];
      if (!row) throw new Error("未找到该股票: " + code);
      var bucket = String(row.db || 0);
      if (bucket.length < 2) bucket = "0" + bucket;
      var ver = encodeURIComponent((staticMeta && (staticMeta.built_at || staticMeta.trade_date)) || "");
      return fetch(staticAssetsBase + "detail/" + bucket + ".json?v=" + ver).then(function (resp) {
        if (!resp.ok) throw new Error("详情数据加载失败 HTTP " + resp.status);
        return resp.json();
      }).then(function (doc) {
        var extra = doc[code] || {};
        var merged = {};
        for (var k in row) merged[k] = row[k];
        for (var j in extra) merged[j] = extra[j];
        return merged;
      });
    });
  }

  function apiEnsureStatic() { return ensureStatic(); }

  function staticApi(method, url, body) {
    var u = new URL(url, window.location.href);
    var path = u.pathname.replace(/^.*\/api\//, "/api/");
    var q = u.searchParams;
    return ensureStatic().then(function () {
      if (path === "/api/data") return staticQuery(q);
      if (path === "/api/status" || path === "/api/enrich-status") return staticStatusDoc();
      if (path === "/api/industries") {
        if (staticIndustries) return staticIndustries;
        var ver = encodeURIComponent((staticMeta && staticMeta.built_at) || "");
        return fetch(staticAssetsBase + "industries.json?v=" + ver).then(function (r) {
          if (!r.ok) throw new Error("HTTP " + r.status);
          return r.json();
        }).then(function (doc) { staticIndustries = doc; return doc; });
      }
      if (path === "/api/watchlist") {
        if (method === "GET") return { codes: Object.keys(watch) };
        var code = (body && body.code) || q.get("code");
        if (method === "DELETE") delete watch[code];
        else if (code) watch[code] = true;
        lsSet(LS_WATCH, JSON.stringify(Object.keys(watch)));
        return { codes: Object.keys(watch) };
      }
      if (path === "/api/plan") {
        if (method === "GET") return { items: plan };
        var pc = body && body.code, pf = body && body.field;
        var pv = body ? body.value : null;
        if (pc && pf) {
          if (pv === null || pv === undefined || pv === "") {
            if (plan[pc]) {
              delete plan[pc][pf];
              if (!Object.keys(plan[pc]).length) delete plan[pc];
            }
          } else {
            plan[pc] = plan[pc] || {};
            plan[pc][pf] = Number(pv);
          }
          lsSet(LS_PLAN, JSON.stringify(plan));
        }
        return { items: plan };
      }
      if (path === "/api/alerts") {
        return {
          events: [],
          status: {
            enabled: false, check_times: [], channels: { web: false },
            last_check: null, last_error: null, fired_today: 0, unread: 0,
            monitored: { total: 0, watch: 0, manual_only: 0 },
            note: "托管版为快照数据，不含实时到价提醒；收藏与计划价可编辑并本地保存"
          }
        };
      }
      if (path === "/api/alerts/read") return { updated: 0, note: "托管版无服务端提醒" };
      if (path === "/api/alerts/test") return { note: "托管版无服务端提醒通道" };
      if (path === "/api/alerts/check-now") return { note: "托管版无服务端提醒" };
      if (path === "/api/detail") return staticDetail(q.get("code"));
      if (path === "/api/roe-history") {
        var rc = q.get("code");
        if (!staticSparks) {
          return loadStaticSparks().then(function () { return staticRoeDoc(rc); });
        }
        return staticRoeDoc(rc);
      }
      if (path === "/api/income-history") {
        var ic = q.get("code");
        return staticDetail(ic).then(function (rec) {
          return {
            rows: rec.income_hist || [],
            note: (rec.income_hist && rec.income_hist.length) ? "" :
              "托管快照未含该股年报营收缓存，可回本地版查看"
          };
        });
      }
      if (path === "/api/refresh") return staticTriggerUpdate();
      if (path === "/api/enrich-batch" || path === "/api/enrich-all" ||
          path === "/api/enrich-pause" || path === "/api/enrich-resume") {
        throw new Error("托管版不执行本地补齐，请点「更新数据」触发云端流水线");
      }
      throw new Error("托管版不支持该操作：" + path);
    });
  }

  function staticRoeDoc(code) {
    var row = staticByCode[code] || {};
    var rows = row.roe_hist || [];
    return {
      rows: rows,
      note: rows.length ? "" : "托管快照未含该股年报 ROE 缓存，可回本地版查看"
    };
  }

  function staticTriggerUpdate() {
    if (APP_CFG.updateMode === "unavailable") {
      alert("此站点尚未配置更新网关。当前展示的是已发布快照，刷新页面不会抓取新行情。");
      return Promise.resolve({ accepted: false });
    }
    // 安全约束：GitHub PAT 只保存在 Cloudflare Pages 环境变量中，由 /api/update 网关代持，
    // 绝不下发到浏览器。托管版未配置网关时如实报错，不伪造成功。
    return gatewayTriggerUpdate();
  }

  function gatewayTriggerUpdate() {
    var key = lsGet(LS_UPDATE_KEY) || "";
    if (!key) {
      key = window.prompt("请输入更新口令（部署时配置的 UPDATE_KEY）；留空取消") || "";
      if (!key) return Promise.reject(new Error("未输入更新口令，已取消"));
      lsSet(LS_UPDATE_KEY, key);
    }
    var pill = $("taskPill");
    if (pill) { pill.textContent = "请求更新…"; pill.className = "pill live"; }
    return fetch((APP_CFG.updateBase || "") + "/api/update", { method: "POST", headers: { "X-Update-Key": key } })
      .then(function (resp) {
        return resp.json().catch(function () { return {}; }).then(function (doc) {
          if (resp.status === 401) lsSet(LS_UPDATE_KEY, "");
          if (!resp.ok && !(resp.status === 409 && doc.run_id)) throw new Error(doc.detail || ("HTTP " + resp.status));
          return doc;
        });
      })
      .then(function (doc) {
        pollStaticUpdate(key, doc);
        return doc;
      })
      .catch(function (err) {
        if (pill) { pill.textContent = "更新不可用"; pill.className = "pill"; }
        alert("更新失败：" + err.message);
        throw err;
      });
  }

  function pollStaticUpdate(key, ticket) {
    if (staticUpdateTimer) clearTimeout(staticUpdateTimer);
    var pill = $("taskPill");
    var started = Date.now();
    function tick() {
      var query = ticket.run_id ? "run_id=" + encodeURIComponent(ticket.run_id) :
                  "request_id=" + encodeURIComponent(ticket.request_id);
      fetch((APP_CFG.updateBase || "") + "/api/update-status?" + query, { headers: { "X-Update-Key": key } })
        .then(function (resp) {
          return resp.json().catch(function () { return {}; }).then(function (doc) {
            if (!resp.ok) throw new Error(doc.detail || ("HTTP " + resp.status));
            return doc;
          });
        })
        .then(function (doc) {
          if (!doc.configured) {
            if (pill) { pill.textContent = "未配置更新网关"; pill.className = "pill"; }
            return;
          }
          if (doc.run_id) ticket.run_id = doc.run_id;
          if (doc.status === "completed" && doc.conclusion === "success" && doc.published) {
            if (pill) { pill.textContent = "更新完成"; pill.className = "pill live"; }
            staticReady = null;
            staticRendered = false;
            staticSparks = null;
            ensureStatic().then(function () { loadData(); refreshStatus(); })
              .catch(function (e) { alert("新快照加载失败：" + e.message); });
            return;
          }
          if (doc.status === "completed" && doc.conclusion !== "success") {
            if (pill) { pill.textContent = "更新失败"; pill.className = "pill"; }
            var detail = (doc.steps || []).filter(function (s) { return s.conclusion === "failure"; })
              .map(function (s) { return s.name; }).join("、");
            alert("云端更新失败" + (detail ? "（" + detail + "）" : "") +
                  (doc.html_url ? "\n运行日志：" + doc.html_url : ""));
            return;
          }
          if (pill) {
            pill.textContent = doc.status === "completed" ? "快照发布中…" :
                               (doc.status === "queued" ? "排队中…" : (doc.current_step || "更新中…"));
            pill.className = "pill live";
          }
          if (Date.now() - started < 6 * 60 * 60 * 1000) {
            staticUpdateTimer = setTimeout(tick, 5000);
          }
        })
        .catch(function (err) {
          if (pill) { pill.textContent = "状态查询失败"; pill.className = "pill"; }
          if (Date.now() - started < 6 * 60 * 60 * 1000) staticUpdateTimer = setTimeout(tick, 8000);
        });
    }
    tick();
  }

  function exportStaticCsv(params) {
    var q = new URLSearchParams(params.join("&"));
    q.set("page", "1");
    q.set("page_size", "1000000");
    ensureStatic().then(function () {
      var data = staticQuery(q);
      var year = (staticCore && staticCore.anchor_year) || 0;
      var ampLabels = {
        d5: "近5日振幅(%)", d10: "近10日振幅(%)", d20: "近20日振幅(%)",
        d60: "近60日振幅(%)", d120: "近120日振幅(%)", d250: "近250日振幅(%)",
        ytd: "今年以来振幅(%)", y3: "近3年振幅(%)", y5: "近5年振幅(%)"
      };
      var ampKey = q.get("amp_window") || "ytd";
      if (ampKey === "custom") ampKey = "ytd";
      var header = ["数据日期", "代码", "名称", "等级", "评分", "建议动作", "市值类型", "行业",
        "当前价", "总市值(亿)", "营收TTM(亿)", "净利润TTM(亿)", "成交额(亿)", "PE", "ROE(%)",
        "换手率1日(%)", "换手率3日(%)", "换手率5日(%)", "换手率20日(%)",
        "位置评分", "波动评分", "流动评分", "基本面评分", "长趋评分", "风跌评分", "风控评分"];
      for (var i = 1; i <= 10; i++) header.push(i + "年中枢");
      for (var i = 1; i <= 10; i++) header.push(i + "年偏离(%)");
      for (var i = 1; i <= 10; i++) {
        header.push((year ? (year - i + 1) + "年振幅(%)" : "第" + i + "年振幅(%)"));
      }
      header.push(ampLabels[ampKey] || "今年以来振幅(%)");
      header.push("近十年最低年最高价H", "有效年数",
        "买入目标价", "一次补仓价", "二次补仓价", "止盈目标价");

      function cell(v, digits) {
        if (v === null || v === undefined || v === "") return "";
        var n = Number(v);
        if (isNaN(n)) return String(v);
        return digits === undefined ? String(n) : n.toFixed(digits);
      }
      function quote(s) {
        s = String(s === null || s === undefined ? "" : s);
        return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
      }
      var lines = [header.map(quote).join(",")];
      var planFields = ["buy_target", "add1", "add2", "sell_target"];
      data.items.forEach(function (r) {
        var sc = r.score || {}, ta = r.turnover_avg || {}, cen = r.centers || {}, pp = r.plan_sys || {};
        var manual = plan[r.code] || {};
        var cols = [
          staticCore.trade_date || "", r.symbol || "", r.name || "", sc.grade || "",
          cell(sc.total, 1), sc.action || "", r.board || "", r.industry || "",
          cell(r.price, 2), cell(r.mcap_yi, 2), cell(r.revenue_ttm_yi, 2),
          cell(r.net_profit_ttm_yi, 2), cell(r.amount_yi, 2), cell(r.pe, 2), cell(r.roe, 2),
          cell(ta["1"], 2), cell(ta["3"], 2), cell(ta["5"], 2), cell(ta["20"], 2),
          cell(sc.price_pos, 1), cell(sc.volatility, 1), cell(sc.liquidity, 1),
          cell(sc.fundamental, 1), cell(sc.long_term, 1), cell(sc.trend_risk, 1),
          cell(sc.risk_control, 1)
        ];
        for (var j = 1; j <= 10; j++) {
          var e = cen[String(j)] || {};
          cols.push(e.status === "not_listed" ? "" : cell(e.center, 2));
        }
        for (var k = 1; k <= 10; k++) {
          var e2 = cen[String(k)] || {};
          cols.push(e2.status === "not_listed" ? "" : cell(e2.deviation_pct, 2));
        }
        for (var m = 1; m <= 10; m++) {
          cols.push(cell((r.yearly_amplitude || {})[String(m)], 2));
        }
        cols.push(cell(r._amp_view, 2));
        cols.push(cell(pp.min_high, 2), pp.valid_years === undefined ? "" : pp.valid_years);
        planFields.forEach(function (field) {
          var mv = manual[field];
          cols.push(cell(mv === null || mv === undefined ? pp[field] : mv, 2));
        });
        lines.push(cols.map(quote).join(","));
      });
      var stamp = (staticCore.trade_date || "").replace(/-/g, "");
      var blob = new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
      var a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "A股做T筛选_" + stamp + ".csv";
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    }).catch(function (e) {
      alert("导出失败：" + e.message);
    });
  }

  // ======================================================================
  // 个人数据加密信封：PBKDF2-SHA256(60 万次) 派生 AES-256-GCM 密钥，
  // 与 scripts/sync_personal_site.py 的 Python 端完全同构。
  // 口令只参与本机派生，从不写入网络请求、仓库或页面数据。
  // ======================================================================

  function b64ToBytes(b64) {
    var bin = atob(b64), out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function sha256Hex(text) {
    return crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)).then(function (buf) {
      return Array.prototype.map.call(new Uint8Array(buf), function (b) {
        return ("0" + b.toString(16)).slice(-2);
      }).join("");
    });
  }

  function personalDecrypt(env, passphrase) {
    return crypto.subtle.importKey(
      "raw", new TextEncoder().encode(passphrase), "PBKDF2", false, ["deriveKey"]
    ).then(function (keyMaterial) {
      return crypto.subtle.deriveKey(
        { name: "PBKDF2", salt: b64ToBytes(env.salt), iterations: env.iterations, hash: "SHA-256" },
        keyMaterial, { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
    }).then(function (key) {
      return crypto.subtle.decrypt(
        { name: "AES-GCM", iv: b64ToBytes(env.iv) }, key, b64ToBytes(env.ct));
    }).then(function (plain) {
      return JSON.parse(new TextDecoder().decode(plain));
    });
  }

  function personalCacheGet(hash) {
    try {
      var session = sessionStorage.getItem(SS_PERSONAL_CACHE);
      if (session) {
        var sDoc = JSON.parse(session);
        if (sDoc.env_hash === hash) return sDoc.payload;
      }
    } catch (e) { /* 隐私模式忽略 */ }
    try {
      var raw = lsGet(LS_PERSONAL_CACHE);
      if (raw) {
        var rec = JSON.parse(raw);
        if (rec.env_hash === hash && rec.expires_at > Date.now()) {
          try {
            sessionStorage.setItem(SS_PERSONAL_CACHE,
              JSON.stringify({ env_hash: hash, payload: rec.payload }));
          } catch (e2) { /* 忽略 */ }
          return rec.payload;
        }
        lsSet(LS_PERSONAL_CACHE, "");
        window.localStorage.removeItem(LS_PERSONAL_CACHE);
      }
    } catch (e) { /* 缓存损坏按未解锁处理 */ }
    return null;
  }

  function personalCacheSet(hash, payload, remember) {
    try {
      sessionStorage.setItem(SS_PERSONAL_CACHE, JSON.stringify({ env_hash: hash, payload: payload }));
    } catch (e) { /* 忽略 */ }
    if (remember) {
      lsSet(LS_PERSONAL_CACHE, JSON.stringify({
        env_hash: hash,
        expires_at: Date.now() + PERSONAL_TTL_DAYS * 86400000,
        payload: payload
      }));
    }
  }

  function applyPersonalPayload(payload) {
    var codes = payload.watch || [];
    var planItems = payload.plan || {};
    watch = {};
    codes.forEach(function (c) { watch[c] = true; });
    plan = planItems;
    lsSet(LS_WATCH, JSON.stringify(codes));
    lsSet(LS_PLAN, JSON.stringify(planItems));
    document.body.classList.add("personal-unlocked");
    var badge = document.getElementById("personalBadge");
    if (badge) badge.remove();
  }

  function showPersonalOverlay(env) {
    return new Promise(function (resolve) {
      var mask = document.createElement("div");
      mask.className = "personal-mask";
      mask.innerHTML =
        '<div class="pm-card" role="dialog" aria-modal="true" aria-label="私密数据解锁">' +
        '<svg class="pm-lock" viewBox="0 0 24 24" width="34" height="34" aria-hidden="true">' +
        '<path fill="currentColor" d="M12 2a5 5 0 0 0-5 5v3H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-1V7a5 5 0 0 0-5-5zm-3 8V7a3 3 0 0 1 6 0v3H9z"/>' +
        "</svg>" +
        "<h2>私密数据解锁</h2>" +
        '<p class="pm-desc">收藏与手工计划价已端到端加密存放在本站。输入备份口令后仅在本机解密，口令不会上传，也不写入任何线上文件。</p>' +
        '<input type="password" class="pm-pass" placeholder="请输入备份口令" autocomplete="current-password" spellcheck="false">' +
        '<label class="pm-remember-label"><input type="checkbox" class="pm-remember"> 在本设备保持解锁 7 天</label>' +
        '<div class="pm-err" role="alert"></div>' +
        '<div class="pm-actions">' +
        '<button class="btn pm-skip" type="button">暂不解锁</button>' +
        '<button class="btn primary pm-submit" type="button">解锁</button>' +
        "</div>" +
        '<p class="pm-foot">暂不解锁可正常浏览全部行情，仅收藏筛选与手工计划价不可用</p>' +
        "</div>";
      document.body.appendChild(mask);
      var input = mask.querySelector(".pm-pass");
      var err = mask.querySelector(".pm-err");
      var remember = mask.querySelector(".pm-remember");
      input.focus();

      function finish(result) { mask.remove(); resolve(result); }
      function submit() {
        // 去首尾空白：密码管理器复制常带换行/空格；中间字符原样保留
        var pwd = input.value.trim();
        if (!pwd) { err.textContent = "请输入口令"; return; }
        err.textContent = "解密中…";
        personalDecrypt(env, pwd).then(function (payload) {
          personalCacheSet(personalHash, payload, remember.checked);
          applyPersonalPayload(payload);
          finish(payload);
        }).catch(function () {
          err.textContent = "口令错误：请检查是否有多余空格，或中文输入法产生了全角字符";
          input.select();
        });
      }
      mask.querySelector(".pm-submit").addEventListener("click", submit);
      mask.querySelector(".pm-skip").addEventListener("click", function () { finish(null); });
      input.addEventListener("keydown", function (e) { if (e.key === "Enter") submit(); });
    });
  }

  function showPersonalBadge() {
    if (document.getElementById("personalBadge")) return;
    var b = document.createElement("button");
    b.id = "personalBadge";
    b.className = "personal-badge";
    b.type = "button";
    b.textContent = "私密数据未解锁，点击解锁";
    b.addEventListener("click", personalGate);
    document.body.appendChild(b);
  }

  function personalGate() {
    if (!STATIC) return Promise.resolve(false);
    return ensureStatic().then(function () {
      if (!staticMeta || !staticMeta.has_personal) return false;
      var ver = encodeURIComponent(staticMeta.built_at || staticMeta.trade_date || "");
      return fetch(staticAssetsBase + "personal.enc.json?v=" + ver, { cache: "no-store" })
        .then(function (resp) {
          if (!resp.ok) throw new Error("HTTP " + resp.status);
          return resp.json();
        })
        .then(function (env) {
          return sha256Hex(env.ct + "|" + (env.synced_at || "")).then(function (hash) {
            personalHash = hash;
            var cached = personalCacheGet(hash);
            if (cached) { applyPersonalPayload(cached); return true; }
            return showPersonalOverlay(env).then(function (payload) {
              if (payload) return true;
              showPersonalBadge();
              return false;
            });
          });
        });
    }).catch(function (err) {
      console.warn("个人数据信封不可用：", err);
      return false;
    });
  }

  function applyStaticMode() {
    if (!STATIC) return;
    // 收藏与计划价：本地浏览器持久化（托管版无服务端用户库）
    if (!Object.keys(watch).length) {
      lsJson(LS_WATCH, []).forEach(function (code) { watch[code] = true; });
    }
    if (!Object.keys(plan).length) plan = lsJson(LS_PLAN, {});
    document.body.classList.add("static-mode");
    ["enrichBatchBtn", "enrichAllBtn", "pauseBtn", "resumeBtn", "alertTestBtn"]
      .forEach(function (id) { var el = $(id); if (el) el.classList.add("hide"); });
    var rb = $("refreshBtn");
    if (rb) {
      rb.textContent = "更新数据";
      rb.title = "触发云端数据流水线（GitHub Actions），进度与失败原因实时显示";
      if (APP_CFG.updateMode === "unavailable") {
        rb.textContent = "更新未配置";
        rb.title = "此站点尚未配置云端更新网关";
      }
    }
    var ampSel = $("amp_window");
    if (ampSel && ampSel.querySelector('option[value="custom"]')) {
      var custom = ampSel.querySelector('option[value="custom"]');
      custom.disabled = true;
      custom.textContent = "自定义区间（托管版不支持）";
      if (ampSel.value === "custom") ampSel.value = "ytd";
    }
  }


  // 列定义
  var AMP_HEADER = {
    ytd: "今年振幅", d5: "振幅5日", d10: "振幅10日", d20: "振幅20日",
    d60: "振幅60日", d120: "振幅120日", d250: "振幅250日",
    y3: "振幅近3年", y5: "振幅近5年", custom: "自定义振幅"
  };

  // 冻结列（表格最左侧连续区块）的固定宽度，键即列 k；sticky 偏移据此累计
  var FREEZE = { star: 34, grade: 54, score: 56, symbol: 72, name: 112, price: 78, add2_gap: 96, trend: 92, range: 92, roe_spark: 92 };

  var COLS = [
    { k: "star", label: "" },
    { k: "grade", label: "等级" },
    { k: "score", label: "评分", sort: "score" },
    { k: "symbol", label: "代码" },
    { k: "name", label: "名称", left: true },
    { k: "price", label: "当前价", sort: "price" },
    { k: "add2_gap", label: "二次补仓GAP", sort: "add2_gap",
      title: "（当前价-二次补仓价）/二次补仓价×100%；手工价优先，无手工值用系统测算价；点击表头切换升/降序，空值垫底" },
    { k: "trend", label: "10年中枢" },
    { k: "range", label: "10年高低" },
    { k: "roe_spark", label: "10年ROE" },
    { k: "price_spark", label: "10年股价",
      title: "近10年月末收盘价走势（前复权）：每月最后交易日收盘，整月停牌断开不连线；次新股按实际上市月数右对齐，最右点为当日现价；回填期间显「补齐中」" },
    { k: "board", label: "市值类型" },
    { k: "industry", label: "行业", left: true },
    { k: "mcap", label: "市值", sort: "mcap_yi" },
    { k: "rev", label: "营收TTM" },
    { k: "np", label: "净利润TTM" },
    { k: "amount", label: "成交额", sort: "amount_yi" },
    { k: "pe", label: "PE", sort: "pe" },
    { k: "roe", label: "ROE" },
    { k: "t1", label: "换手1日", sort: "turn1" },
    { k: "t3", label: "换手3日", sort: "turn3" },
    { k: "t5", label: "换手5日", sort: "turn5" },
    { k: "t20", label: "换手20日", sort: "turn20" }
  ];
  // 七维评分（0–100，分越高越适合做T；风跌/风控维分高=越安全）。年年振幅/中枢/偏离已在个股详情页展示，首页不再铺 30 列
  var DIM_COLS = [
    { k: "dim_pos", label: "位置", title: "价格位置（权重14.4%）：0.6×当年偏离分 + 0.4×十年中枢分位" },
    { k: "dim_vol", label: "波动", title: "波动性（权重19.8%）：近10个自然年振幅中位数" },
    { k: "dim_liq", label: "流动", title: "流动性（权重19.8%）：0.3×成交额分 + 0.7×近20日均换手分" },
    { k: "dim_fund", label: "基本面", title: "基本面（权重12.6%）：0.6×当期分 + 0.4×ROE十年质量分" },
    { k: "dim_lt", label: "长趋", title: "长期趋势（权重12.6%）：十年加权偏离 × 中枢趋势门控" },
    { k: "dim_tr", label: "风跌", title: "趋势下跌风险（权重10.8%）：均线结构+中期暴跌+中枢回归，分越高越安全" },
    { k: "dim_risk", label: "风控", title: "回撤风险（权重10%）：0.7×近10年年度最大回撤中位数分 + 0.3×最差年度回撤分，深跌年占比/次新样本封顶，分越高越安全" }
  ];
  DIM_COLS.forEach(function (c) { COLS.push(c); });
  // 列键 → score 对象里的七维分字段
  var DIM_FIELD = {
    dim_pos: "price_pos", dim_vol: "volatility", dim_liq: "liquidity",
    dim_fund: "fundamental", dim_lt: "long_term", dim_tr: "trend_risk",
    dim_risk: "risk_control"
  };
  COLS.push({ k: "amp", label: "今年振幅", sort: "amplitude" });
  COLS.push({ k: "dd_ytd", label: "今年最大回撤",
    title: "自然年以来（截至最新交易日）收盘价相对截至当日最高收盘的最大回撤，前复权收盘口径，恒为负值（0=无回撤）；与详情页「年最大回撤」第1行同口径，缺数据显 —" });
  // 交易计划价：灰字=系统测算（近十年最低年最高价反推），手工填写后覆盖；失焦/回车自动保存
  COLS.push({ k: "plan_buy", label: "买入目标价", planField: "buy_target",
    title: "系统测算 H/1.2（灰字）；手工填写后覆盖，留空恢复系统价" });
  COLS.push({ k: "plan_add1", label: "一次补仓价", planField: "add1",
    title: "系统测算 H/1.44（灰字）；手工填写后覆盖，留空恢复系统价" });
  COLS.push({ k: "plan_add2", label: "二次补仓价", planField: "add2",
    title: "系统测算 H/1.73（灰字）；手工填写后覆盖，留空恢复系统价" });
  COLS.push({ k: "plan_sell", label: "止盈目标价", planField: "sell_target",
    title: "系统测算 H/1.1（灰字）；手工填写后覆盖，留空恢复系统价；手工止盈价触发到价提醒" });
  COLS.push({ k: "action", label: "建议动作" });

  // 计算每个冻结列的 left 偏移（前置冻结列宽度之和）与冻结区最右一列
  var FREEZE_LEFT = {}, FREEZE_LAST = null;
  (function () {
    var acc = 0;
    for (var i = 0; i < COLS.length; i++) {
      var w = FREEZE[COLS[i].k];
      if (w == null) { if (i > 0) FREEZE_LAST = COLS[i - 1].k; break; }
      FREEZE_LEFT[COLS[i].k] = acc;
      acc += w;
    }
  })();

  function fzAttrs(col) {
    if (!(col.k in FREEZE_LEFT)) return { cls: "", style: "" };
    var w = FREEZE[col.k], l = FREEZE_LEFT[col.k];
    var cls = "fz" + (col.k === FREEZE_LAST ? " fz-last" : "");
    var style = "left:" + l + "px;width:" + w + "px;min-width:" + w + "px";
    return { cls: cls, style: style };
  }

  function cell(r, col) {
    var k = col.k;
    if (k === "star") {
      var on = !!watch[r.code];
      return '<span class="star ' + (on ? "on" : "") + '" data-star="' + r.code + '">' + (on ? "★" : "☆") + "</span>";
    }
    if (k === "grade") {
      var g = (r.score || {}).grade;
      return g ? '<span class="grade ' + g + '">' + g + "</span>" : '<span class="na">未评级</span>';
    }
    if (k === "score") return numCell((r.score || {}).total, 1);
    if (k === "symbol") return r.symbol;
    if (k === "name") return r.name ? r.name : NA;
    if (k === "board") return r.board || "未知";
    if (k === "industry") return r.industry ? r.industry : NA;
    if (k === "price") return numCell(r.price, 2);
    if (k === "trend") return trendSvg(r);
    if (k === "range") return rangeSvg(r);
    if (k === "roe_spark") return roeSvg(r);
    if (k === "price_spark") return priceSvg(r);
    if (k === "mcap") return numCell(r.mcap_yi);
    if (k === "rev") return dashNull(numCell(r.revenue_ttm_yi));
    if (k === "np") return dashNull(numCell(r.net_profit_ttm_yi));
    if (k === "amount") return numCell(r.amount_yi);
    if (k === "pe") return numCell(r.pe);
    if (k === "roe") {
      var roe = STATIC ? r.roe : ((r.fundamental_detail || {}).profitability || {}).roe;
      // 基本面模块已完成仍为空 = 最新报告期未披露/两源均无值，显 — 而非无限期「补齐中」
      return roe === null || roe === undefined
        ? '<span class="muted">—</span>' : pctCell(roe, 2);
    }
    if (k.charAt(0) === "t" && k.slice(1) in { "1": 1, "3": 1, "5": 1, "20": 1 }) {
      var tv = (r.turnover_avg || {})[k.slice(1)];
      return tv === null || tv === undefined ? NA : num(tv, 2) + "%";
    }
    if (k === "amp") {
      var av = Object.prototype.hasOwnProperty.call(r, "_amp_view") ? r._amp_view : null;
      return av === null || av === undefined ? NA : num(av) + "%";
    }
    if (k === "dd_ytd") {
      // 当年最大回撤 = yearly_drawdown["1"]（收盘口径，负值）；回填完成前与振幅同显「补齐中」
      var dv = (r.yearly_drawdown || {})["1"];
      return dv === null || dv === undefined ? NA : pctCell(dv, 2);
    }
    if (DIM_FIELD[k]) {
      // 七维评分：缺失显 —（宁缺毋滥），数值保留 1 位小数并按分档热力着色
      var dval = (r.score || {})[DIM_FIELD[k]];
      if (dval === null || dval === undefined) return '<span class="muted">—</span>';
      var band = dval >= 85 ? "h5" : dval >= 70 ? "h4" : dval >= 55 ? "h3" : dval >= 40 ? "h2" : "h1";
      return '<span class="dim ' + band + '">' + num(dval, 1) + "</span>";
    }
    if (k === "add2_gap") {
      // 服务端同口径计算（手工 add2 优先、系统价兜底）；缺失显 —，正负按涨跌配色
      var gv = r.add2_gap;
      return gv === null || gv === undefined
        ? '<span class="muted">—</span>' : pctCell(gv, 2);
    }
    if (col.planField) {
      var mv = (plan[r.code] || {})[col.planField];       // 手工测算价（优先）
      var sv = (r.plan_sys || {})[col.planField];          // 系统测算价（兜底）
      if (state.readOnly) {
        // 只读部署：计划价只展示不可编辑；手工值正常色，系统值灰字斜体
        if (mv != null) return '<span class="plan-ro">' + mv + "</span>";
        if (sv != null) return '<span class="plan-ro plan-sys-txt">' + sv + "</span>";
        return '<span class="muted">—</span>';
      }
      if (mv != null) {
        return '<input class="plan-input" inputmode="decimal" data-plan="' + r.code +
          '" data-field="' + col.planField + '" value="' + mv +
          '" placeholder="—" title="手工测算价（已覆盖系统价）；留空恢复系统测算价">';
      }
      // 无手工值：系统测算价以灰色 placeholder 展示，不写入 user_plan.json
      return '<input class="plan-input plan-sys" inputmode="decimal" data-plan="' + r.code +
        '" data-field="' + col.planField + '" value="" placeholder="' +
        (sv == null ? "—" : sv) +
        '" title="系统测算价（灰字，近十年最低年最高价反推）；手工填写后覆盖，留空恢复系统价">';
    }
    if (k === "action") {
      var a = (r.score || {}).action;
      return a ? '<span class="act ' + a + '">' + a + "</span>" : NA;
    }
    return "";
  }

  function buildHead() {
    var ampSel = $("amp_window");
    var ampLabel = ampSel ? (AMP_HEADER[ampSel.value] || "振幅") : "今年振幅";
    var html = "<tr>";
    COLS.forEach(function (col) {
      var label;
      if (col.k === "amp") {
        label = ampLabel;
      } else {
        label = col.label;
      }
      var fz = fzAttrs(col);
      var cls = (col.left ? "l " : "") + (col.sort ? "sortable " : "") + fz.cls;
      var arrow = "";
      if (col.sort && state.sort_by === col.sort) {
        arrow = '<span class="arrow">' + (state.sort_order === "desc" ? "▼" : "▲") + "</span>";
      }
      html += '<th class="' + cls.trim() + '"' + (col.sort ? ' data-sort="' + col.sort + '"' : "") +
        (col.title ? ' title="' + col.title + '"' : "") +
        (fz.style ? ' style="' + fz.style + '"' : "") + ">" + label + arrow + "</th>";
    });
    html += "</tr>";
    $("thead").innerHTML = html;
  }

  function filterParams() {
    var ids = ["price_min", "price_max", "amp_min", "amp_max", "ya_min", "ya_max",
      "to_min", "to_max",
      "amount_min", "amount_max", "dev1_min", "dev1_max", "mcap_min", "mcap_max",
      "pe_min", "pe_max", "roe_min", "roe_max", "cd_min", "cd_max"];
    var p = [];
    ids.forEach(function (id) {
      var el = $(id);
      if (el && el.value !== "") p.push(id + "=" + encodeURIComponent(el.value));
    });
    [["board"], ["industry"], ["grade"], ["action"], ["turn_window"], ["amp_window"],
      ["ya_start"], ["ya_end"], ["cd_years"],
      ["center_status"], ["tech_status"], ["fund_status"]].forEach(function (pair) {
      var el = $(pair[0]);
      if (el && el.value !== "") p.push(pair[0] + "=" + encodeURIComponent(el.value));
    });
    // 自定义振幅区间：仅在选中且两个日期都填了时带上
    var ampSel = $("amp_window");
    if (ampSel && ampSel.value === "custom") {
      var st = $("amp_start"), en = $("amp_end");
      if (st.value && en.value) {
        p.push("amp_start=" + encodeURIComponent(st.value), "amp_end=" + encodeURIComponent(en.value));
      }
    }
    var kw = $("keyword");
    if (kw && kw.value.trim() !== "") p.push("keyword=" + encodeURIComponent(kw.value.trim()));
    if ($("watch_only").checked) p.push("watch_only=true");
    if ($("include_incomplete").checked) p.push("include_incomplete=true");
    return p;
  }

  // ---- 筛选组合：把当前一组条件存为命名方案（localStorage 持久化）----
  var PRESET_KEY = "stock_filter_presets_v1";
  // 值型控件（number/text/date/select），不含分页与排序
  var PF_IDS = ["price_min", "price_max", "amp_min", "amp_max",
    "ya_start", "ya_end", "ya_min", "ya_max", "to_min", "to_max",
    "amount_min", "amount_max", "dev1_min", "dev1_max", "mcap_min", "mcap_max",
    "pe_min", "pe_max", "roe_min", "roe_max", "cd_years", "cd_min", "cd_max",
    "board", "industry",
    "grade", "action",
    "turn_window", "amp_window", "amp_start", "amp_end",
    "center_status", "tech_status", "fund_status", "keyword"];
  var PF_CHK = ["watch_only", "include_incomplete"];

  function loadPresets() {
    try { return JSON.parse(localStorage.getItem(PRESET_KEY)) || {}; }
    catch (e) { return {}; }
  }
  function savePresets(obj) {
    try { localStorage.setItem(PRESET_KEY, JSON.stringify(obj)); return true; }
    catch (e) { return false; }
  }
  function presetSnapshot() {
    var s = { v: 1 };
    PF_IDS.forEach(function (id) { var el = $(id); s[id] = el ? el.value : ""; });
    PF_CHK.forEach(function (id) { var el = $(id); s[id] = el ? el.checked : false; });
    return s;
  }
  function applyPresetSnapshot(s) {
    PF_IDS.forEach(function (id) {
      var el = $(id);
      if (el) el.value = (s && s[id] != null) ? s[id] : "";
    });
    PF_CHK.forEach(function (id) {
      var el = $(id);
      if (el) el.checked = !!(s && s[id]);
    });
    // 年度振幅区间：空值归位第1年；上一版保存的组合只有 ya_window（单年），迁移为起止同值
    var ys = $("ya_start"), ye = $("ya_end");
    if (s && s.ya_window != null && s.ya_start == null && s.ya_end == null) {
      if (ys) ys.value = s.ya_window;
      if (ye) ye.value = s.ya_window;
    }
    if (ys && !ys.value) ys.value = "1";
    if (ye && !ye.value) ye.value = "1";
    syncAmpCustom();   // 自定义周期时展开日期框
    buildHead();       // 振幅表头随周期更新
    state.page = 1;
    loadData();
  }
  function renderPresetOptions(selectName) {
    var sel = $("preset_sel"), presets = loadPresets();
    var names = Object.keys(presets).sort();
    var html = '<option value="">筛选组合（' + names.length + '）</option>';
    names.forEach(function (nm) {
      html += '<option value="' + nm.replace(/"/g, "&quot;") + '">' + nm + "</option>";
    });
    sel.innerHTML = html;
    if (selectName && presets[selectName]) sel.value = selectName;
  }
  function flashBtn(btn, text) {
    var old = btn.textContent;
    btn.textContent = text;
    btn.disabled = true;
    setTimeout(function () { btn.textContent = old; btn.disabled = false; }, 1200);
  }

  function loadData() {
    var p = filterParams();
    p.push("page=" + state.page, "page_size=" + state.page_size);
    p.push("sort_by=" + state.sort_by, "sort_order=" + state.sort_order);
    $("tbody").innerHTML = '<tr><td colspan="' + COLS.length + '" class="na">加载中…</td></tr>';

    api("GET", "/api/data?" + p.join("&")).then(function (data) {
      // 先定数据日基准年再渲染：10年ROE 列按自然年对齐，首屏就需要 state.year
      if (data.trade_date) {
        $("tradeDate").textContent = data.trade_date;
        state.year = parseInt(String(data.trade_date).slice(0, 4), 10) || null;
        state.tradeMonth = String(data.trade_date).slice(0, 7);  // 月线图右锚槽位
        setDateBounds(data.trade_date);
      }
      renderRows(data.items);
      $("pageNow").textContent = data.page;
      $("pageTotal").textContent = data.total_pages || 1;
      $("totalRows").textContent = data.total;
      var exportBtn = $("exportBtn");
      if (exportBtn) {
        exportBtn.disabled = data.total === 0;
        exportBtn.textContent = data.total ? ("导出 CSV（" + data.total + "）") : "导出 CSV";
      }
      if (data.trade_date) renderYaOptions();  // 年度振幅年份下拉（state.year 已在渲染前更新）
      if (data.generated_at) $("genTime").textContent = "更新于 " + data.generated_at.replace("T", " ");
      buildHead();
      loadIndustries();  // 后台补齐行业后，下拉自动补全（内容未变则不重建）
    }).catch(function (e) {
      $("tbody").innerHTML = '<tr><td colspan="' + COLS.length + '" class="na">加载失败，请重试（' + e.message + "）</td></tr>";
    });
  }

  function renderRows(items) {
    if (!items.length) {
      $("tbody").innerHTML = '<tr><td colspan="' + COLS.length + '" class="na">暂无数据</td></tr>';
      return;
    }
    var html = "";
    items.forEach(function (r) {
      html += '<tr data-code="' + r.code + '">';
      COLS.forEach(function (col) {
        var fz = fzAttrs(col);
        var cls = (col.left ? "l " : "") + fz.cls;
        html += "<td" + (cls.trim() ? ' class="' + cls.trim() + '"' : "") +
          (fz.style ? ' style="' + fz.style + '"' : "") + ">" + cell(r, col) + "</td>";
      });
      html += "</tr>";
    });
    $("tbody").innerHTML = html;
  }

  // 只读部署：隐藏所有写操作入口，body 类配合 CSS 禁用星星/计划价交互
  function applyReadOnly() {
    if (!state.readOnly) return;
    document.body.classList.add("read-only");
    ["refreshBtn", "enrichBatchBtn", "enrichAllBtn", "pauseBtn", "resumeBtn", "alertTestBtn"]
      .forEach(function (id) { var el = $(id); if (el) el.classList.add("hide"); });
  }

  function refreshStatus() {
    api("GET", "/api/status").then(function (s) {
      state.readOnly = !!s.read_only;
      applyReadOnly();
      var c = s.counts || {};
      $("cTotal").textContent = c.total;
      $("cCenter").textContent = c.centers_done;
      $("cTech").textContent = c.tech_done;
      $("cMetrics").textContent = c.metrics_done;
      $("cFund").textContent = c.fund_done;
      var t = s.task || {};
      var pill = $("taskPill");
      if (t.running) {
        pill.textContent = (t.phase || "") + " " + (t.processed || 0) + " 处理中";
        pill.className = "pill live";
      } else {
        pill.textContent = t.paused ? "已暂停" : "空闲";
        pill.className = "pill";
      }
      if (s.trade_date) $("tradeDate").textContent = s.trade_date;
      loadIndustries();
    }).catch(function () {});
  }

  // 自定义振幅日期：限制在 [交易日-5年, 交易日]
  function isoDate(d) {
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" +
      String(d.getDate()).padStart(2, "0");
  }
  function setDateBounds(tradeDate) {
    var en = $("amp_end"), st = $("amp_start");
    if (!en || !st || !tradeDate) return;
    var td = new Date(tradeDate + "T00:00:00");
    if (isNaN(td.getTime())) return;
    var min = new Date(td);
    min.setFullYear(min.getFullYear() - 5);
    en.max = tradeDate; st.max = tradeDate;
    en.min = isoDate(min); st.min = isoDate(min);
  }
  function ensureCustomDates() {
    // 首次切到自定义：默认近 1 年，保证立即可查
    var st = $("amp_start"), en = $("amp_end");
    if (en.value && st.value) return;
    var max = en.max || "";
    if (!max) return;
    var end = new Date(max + "T00:00:00");
    var start = new Date(end);
    start.setFullYear(start.getFullYear() - 1);
    en.value = max;
    st.value = isoDate(start);
  }
  function syncAmpCustom() {
    var custom = $("amp_window").value === "custom";
    $("amp_start").classList.toggle("hide", !custom);
    $("amp_end").classList.toggle("hide", !custom);
    if (custom) ensureCustomDates();
  }

  // 年度振幅筛选：起始/结束年份下拉（第1年=今年），数据日确定后按真实年份重建（保留当前选择）
  var _yaYearSig = null;
  function renderYaOptions() {
    var sels = [$("ya_start"), $("ya_end")].filter(Boolean);
    if (!sels.length) return;
    if (_yaYearSig === state.year && sels.every(function (s) { return s.options.length; })) return;
    sels.forEach(function (sel) {
      var cur = sel.value || "1";
      var html = "";
      for (var i = 1; i <= 10; i++) {
        var label = state.year ? (state.year - i + 1) + "年(第" + i + "年)" : "第" + i + "年";
        html += '<option value="' + i + '">' + label + "</option>";
      }
      sel.innerHTML = html;
      sel.value = cur;
    });
    _yaYearSig = state.year;
  }

  var _industrySig = "";
  function loadIndustries() {
    return api("GET", "/api/industries").then(function (d) {
      var sel = $("industry");
      var items = d.items || [];
      var sig = items.length + ":" + (items[0] ? items[0].name : "");
      if (sig === _industrySig) return;  // 列表未变化，保留当前选择不重建
      var cur = sel.value;
      var html = '<option value="">全部</option>';
      items.forEach(function (it) {
        html += '<option value="' + it.name.replace(/"/g, "&quot;") + '">' +
          it.name + "（" + it.count + "）</option>";
      });
      sel.innerHTML = html;
      sel.value = cur;
      _industrySig = sig;
    }).catch(function () {});
  }

  function loadWatch() {
    return api("GET", "/api/watchlist").then(function (doc) {
      watch = {};
      (doc.codes || []).forEach(function (c) { watch[c] = true; });
    });
  }

  function loadPlan() {
    return api("GET", "/api/plan").then(function (doc) {
      plan = doc.items || {};
    }).catch(function () { plan = {}; });
  }

  // 手工计划价：失焦/回车触发 change → 校验 → 保存；留空 = 清除
  function savePlan(code, field, input) {
    if (state.readOnly) return;
    var raw = input.value.trim();
    var v = null;
    if (raw !== "") {
      if (!/^\d+(\.\d{1,3})?$/.test(raw) || parseFloat(raw) <= 0) {
        input.classList.add("err");
        input.focus();
        alert("请输入大于 0 的数字（最多 3 位小数），或清空后保存以删除该价位");
        return;
      }
      v = parseFloat(raw);
    }
    input.classList.remove("err");
    input.disabled = true;
    api("POST", "/api/plan", { code: code, field: field, value: v }).then(function (doc) {
      plan = doc.items || {};
      var nv = (plan[code] || {})[field];
      input.value = nv == null ? "" : String(nv);   // 与服务端取整后的值对齐
      // 清空手工值后恢复灰字系统测算价；有手工值时按普通输入框展示
      input.classList.toggle("plan-sys", nv == null);
      input.classList.add("saved");
      setTimeout(function () { input.classList.remove("saved"); }, 900);
      // 二次补仓价变更会影响 GAP 列及 add2_gap 排序顺序，整页重拉保持口径一致
      if (field === "add2") loadData();
    }).catch(function (e) {
      input.classList.add("err");
      alert("保存失败: " + e.message);
    }).then(function () { input.disabled = false; });
  }

  function toggleWatch(code) {
    if (state.readOnly) return;
    var method = watch[code] ? "DELETE" : "POST";
    var url = "/api/watchlist" + (method === "DELETE" ? "?code=" + encodeURIComponent(code) : "");
    var body = method === "POST" ? { code: code } : undefined;
    api(method, url, body).then(function () {
      return loadWatch();
    }).then(function () {
      renderRowsFromLast();
    }).catch(function (e) { alert("操作失败: " + e.message); });
  }

  var lastItems = [];
  function renderRowsFromLast() {
    // 重新读取当前页以刷新星标
    loadData();
  }

  // ======================================================================
  // 到价提醒（铃铛角标 / Toast / 通知中心 / 浏览器通知）
  // ======================================================================
  var ALERT_META = {
    buy_target: ["买入目标价", "buy"], add1: ["一次补仓价", "buy"],
    add2: ["二次补仓价", "buy"], sell_target: ["止盈目标价", "sell"]
  };
  var alertEvents = [];
  var alertStatus = {};
  var alertSeen = {};        // 已弹过 Toast 的事件 id，避免轮询重复弹
  var alertFirstLoad = true;

  function alertHMS(iso) { return iso ? String(iso).slice(11, 19) : ""; }
  function alertDay(iso) { return iso ? String(iso).slice(0, 10) : ""; }

  function alertTitle(ev) {
    if (ev.test) return "到价提醒 · 通道测试";
    return ev.direction === "buy" ? "到价提醒 · 买入机会" : "到价提醒 · 止盈信号";
  }
  function alertBody(ev) {
    if (ev.test) return "这是一条测试通知，收到说明该通道配置正常。";
    var sign = ev.direction === "buy" ? "≤" : "≥";
    var dev = ev.deviation_pct == null ? "" :
      "（偏离 " + (ev.deviation_pct > 0 ? "+" : "") + ev.deviation_pct + "%" +
      (ev.price_source === "system" ? " · 系统测算价" : "") + "）";
    return ev.name + "（" + ev.code.split(".")[1] + "）现价 " + ev.price +
      " " + sign + " " + ev.field_label + " " + ev.target + dev;
  }

  function showAlertToast(ev) {
    var wrap = $("toastWrap");
    if (!wrap) return;
    var t = document.createElement("div");
    t.className = "toast " + ev.direction;
    t.innerHTML =
      '<div class="bar"></div><div class="inner">' +
      '<div class="ico">' + (ev.direction === "buy" ? "▼" : "▲") + "</div>" +
      '<div class="body"><div class="top">' +
        '<span class="tag">' + (ev.test ? "测试通知" : (ev.field_label + " 触发")) + "</span>" +
        '<span class="time">' + alertHMS(ev.at) + "</span></div>" +
      '<div class="name">' + ev.name + " <code>" + ev.code + "</code></div>" +
      '<div class="kv"><div><div class="k">当前价</div><div class="v cur">' + ev.price + "</div>" +
      '<div><div class="k">' + (ev.direction === "buy" ? "目标价" : "止盈价") + "</div>" +
      '<div class="v">' + ev.target + "</div></div></div>" +
      '<div class="src"><span class="dot"></span>' +
        (ev.test ? "通道测试 · 不代表真实触价"
          : ((ev.price_source === "system" ? "系统测算价" : "手工计划价") +
             " · " + ev.source + " 行情 · 数据日 " + ev.trade_date)) +
        "</div></div><div class='close'>×</div></div>";
    t.querySelector(".close").addEventListener("click", function () { t.remove(); });
    wrap.appendChild(t);
    setTimeout(function () { if (t.parentNode) t.remove(); }, 8000);
  }

  function maybeBrowserNotify(ev) {
    // 后端 macOS 通道已会弹系统通知时，浏览器不再重复弹；仅在 macOS 通道关闭时兜底
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    if (alertStatus.channels && alertStatus.channels.macos) return;
    try { new Notification(alertTitle(ev), { body: alertBody(ev) }); } catch (e) {}
  }

  function renderAlertBadge() {
    var badge = $("alertBadge");
    if (!badge) return;
    var unread = alertEvents.filter(function (e) { return !e.read; }).length;
    badge.textContent = unread > 99 ? "99+" : String(unread);
    badge.classList.toggle("hide", unread === 0);
  }

  function renderAlertPanel() {
    var box = $("alertList");
    if (!box) return;
    if (!alertEvents.length) {
      box.innerHTML = '<div class="alert-empty">暂无到价提醒<br>收藏池股票按系统测算价自动监控，手工设置价优先</div>';
      return;
    }
    box.innerHTML = alertEvents.slice(0, 30).map(function (ev) {
      var dir = ev.direction || "buy";
      return '<div class="alert-item ' + dir + (ev.read ? " read" : "") + '">' +
        '<span class="unread"></span><div>' +
        '<div class="t1">' + (ev.test ? '<span class="test-tag">测试</span> ' : "") +
          (ev.price_source === "system" ? '<span class="sys-tag">系统</span> ' : "") +
          ev.name + " <code>" + ev.code + "</code> · " + ev.field_label + "</div>" +
        '<div class="t2">现价 <b>' + ev.price + "</b> " + (dir === "buy" ? "≤" : "≥") +
          " 目标 " + ev.target + " · " + alertDay(ev.at) + " " + alertHMS(ev.at) + "</div>" +
        '<div class="t3">' + (ev.test ? "手动测试"
          : ((ev.price_source === "system" ? "系统测算价" : "手工计划价") +
             " · " + ev.source + " 行情 · " + ev.trade_date)) + "</div>" +
        "</div></div>";
    }).join("");
  }

  function loadAlerts() {
    return api("GET", "/api/alerts").then(function (doc) {
      alertEvents = doc.events || [];
      alertStatus = doc.status || {};
      var fresh = [];
      alertEvents.forEach(function (ev) {
        if (!alertSeen[ev.id]) {
          alertSeen[ev.id] = true;
          if (!alertFirstLoad) fresh.push(ev);   // 首屏只同步状态，不把历史事件当新提醒弹
        }
      });
      alertFirstLoad = false;
      fresh.forEach(function (ev) { showAlertToast(ev); maybeBrowserNotify(ev); });
      renderAlertBadge();
      renderAlertPanel();
    }).catch(function () {});
  }

  function bindAlerts() {
    var bell = $("alertBell"), panel = $("alertPanel");
    if (!bell) return;
    bell.addEventListener("click", function (ev) {
      ev.stopPropagation();
      var willOpen = panel.classList.contains("hide");
      if (willOpen && "Notification" in window && Notification.permission === "default") {
        Notification.requestPermission();
      }
      panel.classList.toggle("hide", !willOpen);
      if (willOpen) renderAlertPanel();
    });
    document.addEventListener("click", function (ev) {
      if (!panel.classList.contains("hide") && !ev.target.closest(".alert-wrap")) {
        panel.classList.add("hide");
      }
    });
    $("alertReadAll").addEventListener("click", function () {
      if (state.readOnly) return;
      api("POST", "/api/alerts/read", {}).then(loadAlerts).catch(function () {});
    });
    $("alertTestBtn").addEventListener("click", function () {
      if ("Notification" in window && Notification.permission === "default") {
        Notification.requestPermission();
      }
      api("POST", "/api/alerts/test").then(function (r) {
        var d = r.delivery || {};
        var parts = [];
        parts.push("网页 " + (d.web ? "已送达" : "失败"));
        parts.push("Mac 通知 " + (d.macos ? "已送达" : "失败/未启用"));
        parts.push("Bark " + (d.bark ? "已推送" : (r.bark_configured ? "失败" : "未配置 Key")));
        alert("测试结果：\n" + parts.join("\n"));
        loadAlerts();
      }).catch(function (e) { alert("测试失败: " + e.message); });
    });
    loadAlerts();
    setInterval(loadAlerts, 15000);
  }

  function bindIndex() {
    buildHead();
    syncAmpCustom();
    renderYaOptions();  // 首次先用“第N年”占位，数据日返回后重建为真实年份

    var debounce;
    document.querySelectorAll(".filters input, .filters select").forEach(function (el) {
      // 分页与筛选组合控件单独处理，不触发普通查询
      if (el.id === "page_size" || el.id === "preset_sel" || el.id === "preset_name") return;
      var ev = (el.type === "number" || el.type === "text") ? "input" : "change";
      el.addEventListener(ev, function () {
        if (el.id && el.id.indexOf("Btn") > -1) return;
        clearTimeout(debounce);
        debounce = setTimeout(function () { state.page = 1; loadData(); }, 300);
      });
    });

    // 振幅周期切换：自定义时显示日期框并填默认区间
    $("amp_window").addEventListener("change", function () {
      syncAmpCustom();
      buildHead();
    });

    // 筛选组合
    renderPresetOptions();
    $("preset_sel").addEventListener("change", function () {
      var nm = this.value;
      $("preset_name").value = nm;
      if (!nm) return;
      var snap = loadPresets()[nm];
      if (snap) applyPresetSnapshot(snap);
    });
    $("preset_save").addEventListener("click", function () {
      var nm = ($("preset_name").value || "").trim() || $("preset_sel").value;
      if (!nm) {
        $("preset_name").focus();
        flashBtn(this, "请填名称");
        return;
      }
      var presets = loadPresets();
      var overwrite = !!presets[nm];
      presets[nm] = presetSnapshot();
      if (!savePresets(presets)) { flashBtn(this, "保存失败"); return; }
      renderPresetOptions(nm);
      flashBtn(this, overwrite ? "已覆盖" : "已保存");
    });
    $("preset_del").addEventListener("click", function () {
      var nm = $("preset_sel").value;
      if (!nm) { flashBtn(this, "先选组合"); return; }
      if (!window.confirm('确定删除筛选组合「' + nm + "」？")) return;
      var presets = loadPresets();
      delete presets[nm];
      savePresets(presets);
      $("preset_name").value = "";
      renderPresetOptions();
      flashBtn(this, "已删除");
    });

    $("page_size").addEventListener("change", function () {
      state.page_size = Number(this.value);
      state.page = 1;
      loadData();
    });

    $("resetBtn").addEventListener("click", function () {
      document.querySelectorAll(".filters input[type=number], .filters input[type=text]").forEach(function (i) { i.value = ""; });
      document.querySelectorAll(".filters select").forEach(function (s) { s.value = ""; });
      $("amp_window").value = "ytd";
      $("turn_window").value = "5";
      $("ya_start").value = "1";
      $("ya_end").value = "1";
      $("cd_years").value = "5";
      $("industry").value = "";
      $("amp_start").value = "";
      $("amp_end").value = "";
      syncAmpCustom();
      $("watch_only").checked = false;
      $("include_incomplete").checked = false;
      $("page_size").value = "100";
      state.page_size = 100;
      state.page = 1;
      renderPresetOptions();  // 仅取消组合选中，不删除已保存的方案
      buildHead();
      loadData();
    });

    $("exportBtn").addEventListener("click", function () {
      // 复用当前筛选条件与排序，导出全部匹配结果（不受分页限制）
      var p = filterParams();
      p.push("sort_by=" + encodeURIComponent(state.sort_by));
      p.push("sort_order=" + encodeURIComponent(state.sort_order));
      if (STATIC) { exportStaticCsv(p); return; }
      window.location.href = "/api/export.csv?" + p.join("&");
    });

    $("prevBtn").addEventListener("click", function () {
      if (state.page > 1) { state.page--; loadData(); }
    });
    $("nextBtn").addEventListener("click", function () {
      if (state.page < Number($("pageTotal").textContent)) { state.page++; loadData(); }
    });
    $("jumpPage").addEventListener("change", function () {
      var v = parseInt(this.value, 10);
      if (v >= 1) { state.page = v; loadData(); }
    });

    $("refreshBtn").addEventListener("click", function () {
      api("POST", "/api/refresh").then(refreshStatus);
    });
    $("enrichBatchBtn").addEventListener("click", function () {
      api("POST", "/api/enrich-batch").then(refreshStatus);
    });
    $("enrichAllBtn").addEventListener("click", function () {
      api("POST", "/api/enrich-all").then(refreshStatus);
    });
    $("pauseBtn").addEventListener("click", function () {
      api("POST", "/api/enrich-pause").then(refreshStatus);
    });
    $("resumeBtn").addEventListener("click", function () {
      api("POST", "/api/enrich-resume").then(refreshStatus);
    });

    $("thead").addEventListener("click", function (e) {
      var th = e.target.closest("th");
      if (!th || !th.dataset.sort) return;
      var s = th.dataset.sort;
      if (state.sort_by === s) {
        state.sort_order = state.sort_order === "desc" ? "asc" : "desc";
      } else {
        state.sort_by = s; state.sort_order = "desc";
      }
      state.page = 1;
      loadData();
    });

    $("tbody").addEventListener("click", function (e) {
      // 点计划价输入框：只编辑，不跳转详情
      if (e.target.closest(".plan-input")) return;
      var star = e.target.closest("[data-star]");
      if (star) { e.stopPropagation(); toggleWatch(star.dataset.star); return; }
      var tr = e.target.closest("tr[data-code]");
      if (tr) window.location.href = DETAIL_PAGE + "?code=" + encodeURIComponent(tr.dataset.code);
    });

    $("tbody").addEventListener("change", function (e) {
      var inp = e.target.closest(".plan-input");
      if (inp) savePlan(inp.dataset.plan, inp.dataset.field, inp);
    });

    Promise.all([loadWatch(), loadPlan()]).then(loadData);
    refreshStatus();
    setInterval(refreshStatus, 5000);
    bindAlerts();
  }

  // ======================================================================
  // 详情页
  // ======================================================================

  var detailWatch = false;
  var curCode = null;
  var detailRec = null;   // /api/detail 原始记录，异步财务数据到达后用于重渲染十年表
  var roeMap = null;      // {自然年: 年报ROE%}，null=尚未加载
  var incomeMap = null;   // {自然年: {revenue_yi, net_profit_yi}}，null=尚未加载

  function card(k, v) {
    return '<div class="card"><div class="k">' + k + '</div><div class="v">' + v + "</div></div>";
  }

  function groupPanel(title, rows) {
    var h = '<div class="panel" style="grid-column:1/-1;"><div class="k" style="padding:8px 14px;color:#cfd8e3;font-weight:600;">' + title + "</div>";
    h += '<table class="kvtable">';
    rows.forEach(function (r) { h += "<tr><td class=\"k\">" + r.k + "</td><td>" + r.v + "</td></tr>"; });
    h += "</table></div>";
    return h;
  }

  function renderOverview(r) {
    var el = $("overview");
    var html = card("当前价", numCell(r.price, 2));
    html += card("涨跌幅", r.change_pct == null ? NA : pctCell(r.change_pct));
    html += card("昨收", numCell(r.prev_close, 2));
    html += card("总市值(亿)", numCell(r.mcap_yi));
    html += card("流通市值(亿)", numCell(r.float_mcap_yi));
    html += card("成交额(亿)", numCell(r.amount_yi));
    html += card("换手率", r.turnover_pct == null ? NA : num(r.turnover_pct) + "%");
    html += card("PE", numCell(r.pe));
    html += card("PB", numCell(r.pb));
    html += card("市值类型", r.board || "未知");
    html += card("行业", r.industry || NA);
    html += card("交易日", r.trade_date || NA);
    el.innerHTML = html;
  }

  function roeCell(year) {
    // 年报 ROE：盈红亏绿；未披露/未加载/缺失显中性 —（抓取异常在表下注释说明）
    if (!roeMap || !(year in roeMap) || roeMap[year] === null || roeMap[year] === undefined) {
      return '<span class="muted">—</span>';
    }
    var v = Number(roeMap[year]);
    if (isNaN(v)) return '<span class="muted">—</span>';
    var cls = v >= 0 ? "up" : "down";
    return '<span class="' + cls + '">' + num(v, 2) + "%</span>";
  }

  function incomeCell(year, field) {
    // 年报营收/利润（亿元）：营收中性色，利润盈红亏绿；未披露/未加载显中性 —
    var item = incomeMap && incomeMap[year];
    var v = item ? item[field] : null;
    if (v === null || v === undefined) return '<span class="muted">—</span>';
    var n = Number(v);
    if (isNaN(n)) return '<span class="muted">—</span>';
    if (field === "net_profit_yi") {
      return '<span class="' + (n >= 0 ? "up" : "down") + '">' + num(n, 2) + "</span>";
    }
    return num(n, 2);
  }

  // ---- 当年补充行（年报尚未披露时）----
  // 只用 detail 记录里真实存在的最新报告期数据，并显式标注非年报口径：
  // ROE / 营收 / 净利润三项统一为本年累计（年初至最新报告期，如前三季累计），
  // 严格落在该自然年、与累计 ROE 同口径；Q4（年报已披露）不补、任一值缺失该格显 —，绝不冒充年报。
  function partialFund(r, year) {
    var fd = r && r.fundamental_detail;
    if (!fd || !fd.report_period) return null;
    var m = String(fd.report_period).match(/^(\d{4})-Q([1-4])$/);
    if (!m || Number(m[1]) !== Number(year) || m[2] === "4") return null;
    // 当年行三项统一为「本年累计（年初至报告期）」口径，与累计 ROE 一致，严格落在该自然年
    var labels = { 1: "一季累计", 2: "上半年累计", 3: "前三季累计" };
    return { fd: fd, label: labels[m[2]], period: fd.report_period };
  }

  function ptag(text, title) {
    return '<span class="ptag" title="' + title + '">' + text + "</span>";
  }

  function partialRoeCell(pi) {
    var v = (pi.fd.profitability || {}).roe;
    var n = Number(v);
    if (v === null || v === undefined || isNaN(n)) return '<span class="muted">—</span>';
    return '<span class="' + (n >= 0 ? "up" : "down") + '">' + num(n, 2) + "%</span>" +
      ptag("累计", pi.period + " 本年累计 ROE（年初至报告期），非年报加权口径");
  }

  function partialIncomeCell(pi, field) {
    var v = (pi.fd.scale || {})[field];
    var n = Number(v);
    if (v === null || v === undefined || isNaN(n)) return '<span class="muted">—</span>';
    var tip = pi.period + " 本年累计（年初至报告期，非全年数；全年需待年报披露后回填）";
    var body = field === "net_profit_ytd_yi"
      ? '<span class="' + (n >= 0 ? "up" : "down") + '">' + num(n, 2) + "</span>"
      : num(n, 2);
    return body + ptag("累计", tip);
  }

  function renderYears(r) {
    var html = "";
    var ya = r.yearly_amplitude || {};
    var yd = r.yearly_drawdown || {};
    for (var i = 1; i <= 10; i++) {
      var c = r.centers[i] || {};
      var stateText = { ok: "正常", not_listed: "未上市", failed: "失败" }[c.status] || c.status;
      // 未上市年份不存在行情数据（非待补齐），行情列统一显 —，与首页 c/d/a 列同口径；
      // ROE/营收/净利润仍正常显示（上市前招股书/年报已披露历史财报）
      var notListed = c.status === "not_listed";
      var dash = '<span class="muted">—</span>';
      var amp = notListed ? dash : (function () {
        var a = numCell(ya[i], 2);
        return a !== NA ? a + "%" : a;
      })();
      // 年最大回撤：收盘口径负值（pctCell 负绿、0 红=无回撤），缺值与年振幅同显「补齐中」
      var dd = notListed ? dash : pctCell(yd[i], 2);

      // 第 1 行=今年：年报未披露时补「最新报告期本年累计 ROE/营收/净利」，整行打标视觉区分
      var rowCls = "", yearCell = c.year, roeHtml, revHtml, npHtml;
      var pi = (i === 1 && c.status !== "not_listed") ? partialFund(r, c.year) : null;
      if (pi) {
        rowCls = ' class="partial-year"';
        yearCell = c.year + '<span class="cal-tag" title="当年年报尚未披露：ROE/营收/净利润均为' +
          pi.label + "（年初至 " + pi.period + "），非年报全年数，不与历史年报行直接比较\">" +
          pi.label + "</span>";
        roeHtml = partialRoeCell(pi);
        revHtml = partialIncomeCell(pi, "revenue_ytd_yi");
        npHtml = partialIncomeCell(pi, "net_profit_ytd_yi");
      } else {
        roeHtml = roeCell(c.year);
        revHtml = incomeCell(c.year, "revenue_yi");
        npHtml = incomeCell(c.year, "net_profit_yi");
      }

      html += "<tr" + rowCls + "><td>" + i + "年</td><td>" + yearCell + "</td><td>" + (notListed ? dash : numCell(c.high, 2)) +
        "</td><td>" + (notListed ? dash : numCell(c.low, 2)) + "</td><td>" + amp + "</td><td>" + dd + "</td><td>" + (notListed ? dash : numCell(c.center, 2)) +
        "</td><td>" + numCell(r.price, 2) + "</td><td>" + (notListed ? dash : pctCell(c.deviation_pct)) +
        "</td><td>" + roeHtml + "</td><td>" + revHtml +
        "</td><td>" + npHtml +
        '<td class="muted">' + stateText + "</td></tr>";
    }
    $("yearsBody").innerHTML = html;
  }

  function dashNull(html) {
    // 技术指标空值多为「上市时间不够、窗口不足」，属确定无数据，显 — 而非补齐中
    return html === NA ? '<span class="muted">—</span>' : html;
  }

  function renderTech(r) {
    var t = r.technical;
    if (!t) {
      var isNew = (((r.centers || {})[2] || {}).status === "not_listed");
      var state = isNew
        ? '<span class="muted">新股数据积累中（满 5 个交易日后自动生成）</span>'
        : '<span class="na">补齐中</span>';
      $("techGrid").innerHTML = groupPanel("技术指标", [{ k: "状态", v: state }]);
      return;
    }
    var maRows = [];
    ["ma5", "ma10", "ma20", "ma60", "ma120", "ma250"].forEach(function (key) {
      maRows.push({ k: key.toUpperCase(), v: dashNull(numCell(t.ma[key], 2)) });
    });
    ["ma5", "ma10", "ma20", "ma60", "ma120", "ma250"].forEach(function (key) {
      maRows.push({ k: "价格/" + key.toUpperCase(), v: dashNull(pctCell(t.ma.dev[key])) });
    });
    var mo = t.momentum;
    var moRows = [
      { k: "RSI14", v: dashNull(numCell(mo.rsi14)) },
      { k: "MACD DIF", v: dashNull(numCell(mo.dif, 3)) },
      { k: "MACD DEA", v: dashNull(numCell(mo.dea, 3)) },
      { k: "MACD 柱", v: dashNull(numCell(mo.macd_hist, 3)) },
      { k: "20日涨跌幅", v: dashNull(pctCell(mo.chg_20)) },
      { k: "60日涨跌幅", v: dashNull(pctCell(mo.chg_60)) },
      { k: "120日涨跌幅", v: dashNull(pctCell(mo.chg_120)) }
    ];
    var vo = t.volatility;
    var voRows = [
      { k: "20日年化波动率", v: dashNull(pctCell(vo.vol_20_ann)) },
      { k: "60日年化波动率", v: dashNull(pctCell(vo.vol_60_ann)) },
      { k: "ATR14", v: dashNull(numCell(vo.atr14, 2)) },
      { k: "20日高点", v: dashNull(numCell(vo.high_20, 2)) },
      { k: "20日低点", v: dashNull(numCell(vo.low_20, 2)) },
      { k: "60日高点", v: dashNull(numCell(vo.high_60, 2)) },
      { k: "60日低点", v: dashNull(numCell(vo.low_60, 2)) }
    ];
    var vu = t.volume;
    var vuRows = [
      { k: "5日均成交额(亿)", v: dashNull(numCell(vu.avg_amt_5)) },
      { k: "20日均成交额(亿)", v: dashNull(numCell(vu.avg_amt_20)) },
      { k: "60日均成交额(亿)", v: dashNull(numCell(vu.avg_amt_60)) },
      { k: "成交额/20日均", v: dashNull(numCell(vu.amt_vs_20)) },
      { k: "成交额/60日均", v: dashNull(numCell(vu.amt_vs_60)) }
    ];
    $("techGrid").innerHTML =
      groupPanel("均线", maRows) + groupPanel("动量", moRows) +
      groupPanel("波动", voRows) + groupPanel("量能", vuRows);
  }

  function renderFund(r) {
    var f = r.fundamental_detail;
    if (!f) { $("fundGrid").innerHTML = groupPanel("详细基本面", [{ k: "状态", v: '<span class="na">补齐中</span>' }]); return; }
    var sc = f.scale || {};
    var dNum = function (v, d) { return dashNull(numCell(v, d)); };
    var dPct = function (v, d) { return dashNull(pctCell(v, d)); };
    var scaleRows = [
      { k: "市值(亿)", v: dNum(r.mcap_yi) },
      { k: "营收TTM(亿)", v: dNum(sc.revenue_ttm_yi) },
      { k: "净利润TTM(亿)", v: dNum(sc.net_profit_ttm_yi) },
      { k: "总股本(亿股)", v: dNum(sc.total_shares_yi) },
      { k: "流通股本(亿股)", v: dNum(sc.float_shares_yi) }
    ];
    var pr = f.profitability || {};
    var profRows = [
      { k: "ROE(%)", v: dPct(pr.roe) },
      { k: "毛利率(%)", v: dPct(pr.gross_margin) },
      { k: "净利率(%)", v: dPct(pr.net_margin) },
      { k: "EPS TTM(元)", v: dNum(pr.eps_ttm, 4) }
    ];
    var gr = f.growth || {};
    var growthRows = [
      { k: "营收增速(%)", v: dPct(gr.rev_yoy) },
      { k: "净利润增速(%)", v: dPct(gr.profit_yoy) },
      { k: "净利润同比(%)", v: dPct(gr.net_profit_yoy) },
      { k: "扣非净利润同比(%)", v: dPct(gr.deducted_np_yoy) },
      { k: "总资产同比(%)", v: dPct(gr.total_assets_yoy) },
      { k: "净资产同比(%)", v: dPct(gr.equity_yoy) }
    ];
    var so = f.solvency || {};
    var solvRows = [
      { k: "流动比率(倍)", v: dNum(so.current_ratio, 2) },
      { k: "速动比率(倍)", v: dNum(so.quick_ratio, 2) },
      { k: "现金比率(倍)", v: dNum(so.cash_ratio, 2) },
      { k: "资产负债率(%)", v: dPct(so.debt_to_assets) },
      { k: "资产权益倍数(倍)", v: dNum(so.equity_multiplier, 2) },
      { k: "有形资产占比(%)", v: dPct(so.tangible_assets_ratio) }
    ];
    var op = f.operation || {};
    var operRows = [
      { k: "应收账款周转率(次)", v: dNum(op.ar_turnover, 2) },
      { k: "应收账款周转天数(天)", v: dNum(op.ar_days, 1) },
      { k: "存货周转率(次)", v: dNum(op.inventory_turnover, 2) },
      { k: "存货周转天数(天)", v: dNum(op.inventory_days, 1) },
      { k: "总资产周转率(次)", v: dNum(op.total_assets_turnover, 2) }
    ];
    var cf = f.cashflow || {};
    var cfRows = [
      { k: "经营现金流/营收(%)", v: dPct(cf.cfo_to_revenue) },
      { k: "经营现金流/净利润(%)", v: dPct(cf.cfo_to_net_profit) },
      { k: "经营现金流/营业总收入(%)", v: dPct(cf.cfo_to_total_revenue) }
    ];
    $("fundGrid").innerHTML =
      groupPanel("规模 · 报告期 " + f.report_period, scaleRows) +
      groupPanel("盈利能力", profRows) + groupPanel("成长性", growthRows) +
      groupPanel("资产质量与偿债", solvRows) + groupPanel("营运效率", operRows) +
      groupPanel("现金流", cfRows);
  }

  function renderRef(r) {
    var c1 = (r.centers || {})["1"] || {};
    var center = c1.center;
    var t = r.technical || {};
    var vo = t.volatility || {};
    var rows = [
      { k: "1年中枢价", v: numCell(center, 2) },
      { k: "中枢区间(中枢±10%)", v: center ? num(center * 0.9, 2) + " ~ " + num(center * 1.1, 2) : NA },
      { k: "支撑位", v: "1年低点 " + num(c1.low, 2) + " / 20日低点 " + num(vo.low_20, 2) },
      { k: "压力位", v: "1年高点 " + num(c1.high, 2) + " / 20日高点 " + num(vo.high_20, 2) },
      { k: "做T区间", v: '<span class="muted">中枢下方 → 中枢附近（需振幅≥35%、成交额≥1亿）</span>' },
      { k: "波段区间", v: '<span class="muted">中枢下方 → 中枢上方（基本面未明显恶化）</span>' },
      { k: "风险提示", v: '<span class="na">规则输出，不构成投资建议</span>' }
    ];
    var html = "";
    rows.forEach(function (x) { html += "<tr><td class=\"k\">" + x.k + "</td><td>" + x.v + "</td></tr>"; });
    $("refTable").innerHTML = html;
  }

  function setNote(elId, text, isError) {
    var el = $(elId);
    if (!el) return;
    if (!text) { el.textContent = ""; el.style.display = "none"; return; }
    el.textContent = text;
    el.style.display = "";
    el.className = "caliber-note" + (isError ? " na" : "");
  }

  function staleStamp(d) {
    return String(d.updated_at || "").replace("T", " ").slice(0, 19);
  }

  function loadRoeHistory(code, force) {
    // 年报 ROE 合并进十年表：抓回后按自然年建映射并重渲染；状态在表下注释透明展示
    roeMap = null;
    if (detailRec) renderYears(detailRec);
    setNote("roeNote", force ? "年报 ROE 刷新中…" : "");
    var url = "/api/roe-history?code=" + encodeURIComponent(code) + (force ? "&force=true" : "");
    api("GET", url).then(function (d) {
      var map = {};
      (d.rows || []).forEach(function (x) {
        if (x.year !== null && x.year !== undefined) map[Number(x.year)] = x.roe;
      });
      roeMap = map;
      if (detailRec) renderYears(detailRec);
      setNote("roeNote", d.fetch_failed
        ? "年报 ROE 最新抓取失败，上表为缓存数据（" + staleStamp(d) + "）"
        : (d.note || ""), !!d.fetch_failed);
    }).catch(function (e) {
      if (detailRec) renderYears(detailRec);
      setNote("roeNote", "年报 ROE 加载失败：" + e.message + "（其余列不受影响）", true);
    });
  }

  function loadIncomeHistory(code, force) {
    // 年报营收/净利润合并进十年表：与 ROE 同样的按自然年对齐 + 缓存降级策略
    incomeMap = null;
    if (detailRec) renderYears(detailRec);
    setNote("incomeNote", force ? "年报营收/净利润刷新中…" : "");
    var url = "/api/income-history?code=" + encodeURIComponent(code) + (force ? "&force=true" : "");
    api("GET", url).then(function (d) {
      var map = {};
      (d.rows || []).forEach(function (x) {
        if (x.year !== null && x.year !== undefined) {
          map[Number(x.year)] = {
            revenue_yi: x.revenue_yi,
            net_profit_yi: x.net_profit_yi
          };
        }
      });
      incomeMap = map;
      if (detailRec) renderYears(detailRec);
      setNote("incomeNote", d.fetch_failed
        ? "年报营收/净利润最新抓取失败，上表为缓存数据（" + staleStamp(d) + "）"
        : (d.note || ""), !!d.fetch_failed);
    }).catch(function (e) {
      if (detailRec) renderYears(detailRec);
      setNote("incomeNote", "年报营收/净利润加载失败：" + e.message + "（其余列不受影响）", true);
    });
  }

  function loadDetail() {
    api("GET", "/api/detail?code=" + encodeURIComponent(curCode)).then(function (r) {
      detailRec = r;
      $("dName").textContent = r.name || "--";
      $("dCode").textContent = r.code + " · " + r.symbol;
      document.title = (r.name || r.code) + " - 详情";
      renderOverview(r);
      renderYears(r);
      renderTech(r);
      renderFund(r);
      renderRef(r);
    }).catch(function (e) {
      $("overview").innerHTML = '<span class="na">加载失败：' + e.message + "</span>";
    });
  }

  function syncWatchStar() {
    api("GET", "/api/watchlist").then(function (doc) {
      detailWatch = (doc.codes || []).indexOf(curCode) > -1;
      $("watchStar").textContent = detailWatch ? "★" : "☆";
      $("watchStar").className = "star" + (detailWatch ? " on" : "");
      $("watchText").textContent = detailWatch ? "已关注" : "加入关注";
    });
  }

  function bindDetail() {
    curCode = new URLSearchParams(window.location.search).get("code");
    if (!curCode) { $("overview").innerHTML = '<span class="na">缺少 code 参数</span>'; return; }
    // 返回上一级（浏览器历史，保留列表筛选状态）；无历史时走 href="/" 兜底
    $("backBtn").addEventListener("click", function (ev) {
      if (history.length > 1 && document.referrer) {
        ev.preventDefault();
        history.back();
      }
    });
    $("reloadBtn").addEventListener("click", function () {
      loadDetail();
      loadRoeHistory(curCode, true);
      loadIncomeHistory(curCode, true);
    });
    $("watchStar").addEventListener("click", function () {
      var method = detailWatch ? "DELETE" : "POST";
      var url = "/api/watchlist" + (method === "DELETE" ? "?code=" + encodeURIComponent(curCode) : "");
      var body = method === "POST" ? { code: curCode } : undefined;
      api(method, url, body).then(syncWatchStar).catch(function (e) { alert("操作失败: " + e.message); });
    });
    loadDetail();
    loadRoeHistory(curCode);
    loadIncomeHistory(curCode);
    syncWatchStar();
    api("GET", "/api/enrich-status").then(function (s) {
      var t = s.task || {};
      $("taskPill").textContent = t.running ? (t.phase + " 处理中") : (t.paused ? "已暂停" : "空闲");
      if (s.read_only) {
        // 详情页只读部署：隐藏收藏按钮与手动刷新，正文数据照常展示
        document.body.classList.add("read-only");
        var ws = $("watchStar"), wt = $("watchText"), rb = $("reloadBtn");
        if (ws) ws.classList.add("hide");
        if (wt) wt.classList.add("hide");
        if (rb) rb.classList.add("hide");
      }
    }).catch(function () {});
  }

  // ======================================================================
  // 启动
  // ======================================================================

  applyStaticMode();
  function bootApp() {
    if (document.body.dataset.page === "detail") {
      bindDetail();
    } else {
      bindIndex();
    }
  }
  // 静态托管：先过个人数据解锁门（无信封/跳过/出错都不阻断行情浏览）
  if (STATIC) {
    personalGate().then(bootApp, bootApp);
  } else {
    bootApp();
  }
})();
