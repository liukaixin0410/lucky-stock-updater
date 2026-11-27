// 独立 Worker 或 Pages Advanced Mode。凭据仅在服务端保存。
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/api/")) {
      return env.ASSETS ? env.ASSETS.fetch(request) : reply({detail: "更新网关"}, 200);
    }
    const origin = request.headers.get("Origin");
    const allowed = env.ALLOWED_ORIGIN || "https://liukaixin0410.github.io";
    if (origin && origin !== allowed && origin !== url.origin) {
      return reply({detail: "来源未授权"}, 403);
    }
    const cors = {
      "Access-Control-Allow-Origin": origin || allowed,
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "X-Update-Key",
      "Vary": "Origin"
    };
    if (request.method === "OPTIONS") return new Response(null, {status: 204, headers: cors});
    let response;
    try {
      response = await handle(request, env, url);
    } catch (err) {
      response = reply({detail: "更新服务暂时不可用，请重试"}, 502);
    }
    for (const [key, value] of Object.entries(cors)) response.headers.set(key, value);
    return response;
  }
};

function reply(body, status = 200) {
  return new Response(JSON.stringify(body), {status, headers: {
    "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"
  }});
}

async function github(env, path, options = {}) {
  const response = await fetch("https://api.github.com/repos/" + env.GH_REPO + path, {
    ...options,
    headers: {
      "Authorization": "Bearer " + env.GH_TOKEN,
      "Accept": "application/vnd.github+json",
      "Content-Type": "application/json",
      "User-Agent": "lucky-stock-updater",
      "X-GitHub-Api-Version": "2022-11-28"
    }
  });
  if (!response.ok) throw new Error("GitHub HTTP " + response.status);
  return response.status === 204 ? null : response.json();
}

async function handle(request, env, url) {
  if (!["/api/update", "/api/update-status"].includes(url.pathname)) return reply({detail: "无此接口"}, 404);
  if (!env.GH_TOKEN || !env.GH_REPO || !env.UPDATE_KEY) {
    return reply({configured: false, detail: "更新网关尚未配置服务端凭据"}, 501);
  }
  if (request.headers.get("X-Update-Key") !== env.UPDATE_KEY) return reply({detail: "更新口令错误"}, 401);
  const workflow = env.GH_WORKFLOW || "refresh.yml";
  const base = "/actions/workflows/" + encodeURIComponent(workflow);
  if (url.pathname === "/api/update") {
    if (request.method !== "POST") return reply({detail: "需要 POST"}, 405);
    const data = await github(env, base + "/runs?branch=main&per_page=100");
    const active = (data.workflow_runs || []).find(run => run.status !== "completed");
    if (active) return reply({
      accepted: false, detail: "已有任务正在更新", run_id: active.id,
      status: active.status, html_url: active.html_url
    }, 409);
    const requestId = crypto.randomUUID();
    await github(env, base + "/dispatches", {
      method: "POST",
      body: JSON.stringify({ref: "main", inputs: {mode: "quotes", request_id: requestId}})
    });
    return reply({accepted: true, request_id: requestId});
  }
  if (request.method !== "GET") return reply({detail: "需要 GET"}, 405);
  const runId = url.searchParams.get("run_id");
  const requestId = url.searchParams.get("request_id");
  if (runId && !/^\d+$/.test(runId)) return reply({detail: "任务编号非法"}, 400);
  if (!runId && !/^[a-f0-9-]{36}$/.test(requestId || "")) return reply({detail: "缺少任务编号"}, 400);
  let run;
  if (runId) {
    run = await github(env, "/actions/runs/" + runId);
    if (run.path !== ".github/workflows/" + workflow) return reply({detail: "任务不属于更新工作流"}, 400);
  } else {
    const data = await github(env, base + "/runs?event=workflow_dispatch&branch=main&per_page=100");
    run = (data.workflow_runs || []).find(item => item.display_title === "update-" + requestId);
  }
  if (!run) return reply({configured: true, status: "queued", conclusion: null, steps: []});
  const jobs = await github(env, "/actions/runs/" + run.id + "/jobs");
  const steps = (jobs.jobs || []).flatMap(job => (job.steps || []).map(step => ({
    name: step.name, status: step.status, conclusion: step.conclusion
  })));
  let published = false;
  if (run.status === "completed" && run.conclusion === "success") {
    const response = await fetch((env.SITE_URL || "https://liukaixin0410.github.io/lucky-stock-site/") +
      "snapshot/meta.json?t=" + Date.now(), {cache: "no-store"});
    if (response.ok) {
      const meta = await response.json();
      published = !!meta.run_id && BigInt(meta.run_id) >= BigInt(run.id);
    }
  }
  return reply({
    configured: true, run_id: run.id, status: run.status, conclusion: run.conclusion,
    published, html_url: run.html_url, created_at: run.created_at, updated_at: run.updated_at,
    current_step: (steps.find(step => step.status === "in_progress") || {}).name || "", steps
  });
}
