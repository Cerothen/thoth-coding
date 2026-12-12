"""Thoth Hub: one landing page listing every service, its health, how to log
in, where its config lives and the commands to manage it. It never shows a
secret, only the path where one is kept."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import Settings


def _load(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def credential_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"ok": 0, "expiring": 0, "failing": 0, "disabled": 0}
    for row in rows:
        state = row.get("state", "failing")
        counts[state] = counts.get(state, 0) + 1
    return counts


def hub_data(settings: Settings, health: dict[str, Any], state: Any) -> dict[str, Any]:
    services = _load(settings.hub_dir / "services.json", [])
    for svc in services:
        svc["health"] = health["services"].get(svc["name"])
    credentials = _load(settings.hub_dir / "credentials.json", {"providers": [], "checked_at": None})
    install_state = _load(settings.state_file, {})
    aliases = [
        {"name": a.name, "description": a.description, "escalate_to": a.escalate_to,
         "targets": [f"{t.backend}/{t.provider}/{t.model}" for t in a.targets]}
        for a in state.table.aliases.values()
    ]
    return {
        "services": services,
        "credentials": credentials,
        "credential_counts": credential_counts(credentials.get("providers", [])),
        "aliases": aliases,
        "health": health,
        "usage": state.ledger.summary(24),
        "versions": {name: c.get("version") for name, c in (install_state.get("components") or {}).items()},
        "setup": _load(settings.hub_dir / "setup.json", {}),
        "updates": _load(settings.hub_dir / "updates.json", {}),
        "notify": _load(settings.hub_dir / "notify.json", {}),
    }


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Thoth Hub</title>
<style>
  :root { --bg:#0f1115; --panel:#171a21; --line:#272b35; --text:#e6e8ee; --muted:#9aa1b1;
          --ok:#3fb67a; --warn:#e0a83a; --bad:#e2564f; --off:#6b7280; --accent:#7aa2f7; }
  @media (prefers-color-scheme: light) {
    :root { --bg:#f6f7f9; --panel:#fff; --line:#e3e6eb; --text:#1b1f27; --muted:#5d6675; }
  }
  * { box-sizing: border-box; }
  body { margin:0; font:14px/1.5 system-ui, -apple-system, Segoe UI, sans-serif; background:var(--bg); color:var(--text); }
  header { padding:20px 28px; border-bottom:1px solid var(--line); display:flex; gap:16px; align-items:baseline; flex-wrap:wrap; }
  header h1 { margin:0; font-size:20px; }
  header .sub { color:var(--muted); }
  main { padding:20px 28px 60px; max-width:1400px; }
  h2 { font-size:15px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); margin:28px 0 10px; }
  .strip { display:flex; gap:10px; flex-wrap:wrap; }
  .pill { padding:6px 12px; border-radius:999px; background:var(--panel); border:1px solid var(--line); font-weight:600; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(330px, 1fr)); gap:14px; }
  .card { background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:14px 16px; }
  .card h3 { margin:0 0 2px; font-size:15px; display:flex; align-items:center; gap:8px; }
  .muted { color:var(--muted); }
  .dot { width:9px; height:9px; border-radius:50%; display:inline-block; background:var(--off); flex:none; }
  .dot.ok { background:var(--ok); } .dot.expiring { background:var(--warn); }
  .dot.failing, .dot.down { background:var(--bad); } .dot.disabled { background:var(--off); }
  dl { display:grid; grid-template-columns:max-content 1fr; gap:3px 10px; margin:10px 0 0; }
  dt { color:var(--muted); } dd { margin:0; overflow-wrap:anywhere; }
  code { font:12.5px ui-monospace, SFMono-Regular, Menlo, monospace; background:rgba(127,127,127,.12); padding:1px 5px; border-radius:4px; }
  a { color:var(--accent); }
  table { width:100%; border-collapse:collapse; background:var(--panel); border:1px solid var(--line); border-radius:10px; overflow:hidden; }
  th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
  th { color:var(--muted); font-weight:600; font-size:12.5px; }
  tr:last-child td { border-bottom:0; }
  .err { color:var(--bad); }
</style>
</head>
<body>
<header>
  <h1>Thoth Hub</h1>
  <span class="sub" id="summary">loading…</span>
</header>
<main>
  <h2>Credentials</h2>
  <div class="strip" id="cred-counts"></div>
  <p class="muted" id="cred-checked"></p>
  <table><thead><tr><th>Provider</th><th>Type</th><th>Tier</th><th>Expires / age</th><th>Last OK test</th><th>Last error</th><th>Fix</th></tr></thead>
  <tbody id="creds"></tbody></table>

  <h2>Services</h2>
  <div class="grid" id="services"></div>

  <h2>Models and routing</h2>
  <p class="muted" id="gpu"></p>
  <table><thead><tr><th>Alias</th><th>Target chain (first answer wins)</th><th>Purpose</th></tr></thead>
  <tbody id="aliases"></tbody></table>

  <h2>Usage, last 24 h</h2>
  <table><thead><tr><th>Alias</th><th>Provider</th><th>Requests</th><th>Tokens in / out</th><th>Errors</th><th>Avg latency</th><th>Escalations</th></tr></thead>
  <tbody id="usage"></tbody></table>

  <h2>Connect a client</h2>
  <div class="grid" id="setup"></div>

  <h2>Updates and alerts</h2>
  <div class="grid" id="ops"></div>
</main>
<script>
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const code = s => s ? `<code>${esc(s)}</code>` : "";
const host = location.hostname;

function render(d) {
  const c = d.credential_counts;
  document.getElementById("summary").textContent =
    `${d.health.status === "ok" ? "all services healthy" : "some services need attention"} · ${host}`;
  document.getElementById("cred-counts").innerHTML =
    [["ok","OK"],["expiring","expiring"],["failing","failing"],["disabled","disabled"]]
      .map(([k,l]) => `<span class="pill"><span class="dot ${k}"></span> ${c[k] || 0} ${l}</span>`).join("");
  document.getElementById("cred-checked").textContent =
    d.credentials.checked_at ? `Last checked ${new Date(d.credentials.checked_at).toLocaleString()}` : "Not checked yet: run thoth provider test --all";
  document.getElementById("creds").innerHTML = (d.credentials.providers || []).map(p => `<tr>
      <td><span class="dot ${esc(p.state)}"></span> ${esc(p.name)}</td>
      <td>${esc(p.type)} <span class="muted">(${esc(p.auth)})</span></td>
      <td>${esc(p.tier)}</td>
      <td>${esc(p.expires_at || p.cookie_age || "n/a")}</td>
      <td>${esc(p.last_ok || "never")}</td>
      <td class="err">${esc(p.last_error || "")}</td>
      <td>${code(p.reauth_cmd)}</td></tr>`).join("") ||
    `<tr><td colspan="7" class="muted">No providers yet. Base install runs on Ollama alone; add one with ${code("thoth provider add <type>")} (see ${code("thoth provider catalog")}).</td></tr>`;

  document.getElementById("services").innerHTML = d.services.map(s => {
    const h = s.health, state = !s.probe ? "disabled" : h && h.ok ? "ok" : "down";
    const url = s.port && s.public ? `http://${host}:${s.port}${s.path || "/"}` : null;
    return `<div class="card">
      <h3><span class="dot ${state}"></span>${esc(s.title)}</h3>
      <div class="muted">${esc(s.purpose)}</div>
      <dl>
        ${url ? `<dt>Open</dt><dd><a href="${esc(url)}">${esc(url)}</a></dd>` : `<dt>Address</dt><dd>${code(s.bind + ":" + s.port)} (local only)</dd>`}
        <dt>Version</dt><dd>${esc(d.versions[s.component] || "n/a")}</dd>
        <dt>Login</dt><dd>${esc(s.login)}</dd>
        ${s.credential_path ? `<dt>Secret at</dt><dd>${code(s.credential_path)}</dd>` : ""}
        <dt>Config</dt><dd>${code(s.config)}</dd>
        <dt>Restart</dt><dd>${code("systemctl restart " + s.unit)}</dd>
        <dt>Logs</dt><dd>${code("journalctl -u " + s.unit + " -f")}</dd>
        ${s.docs ? `<dt>Docs</dt><dd><a href="${esc(s.docs)}">${esc(s.docs)}</a></dd>` : ""}
      </dl></div>`;
  }).join("");

  const g = d.health.gpu, loaded = d.health.ollama_loaded || [];
  document.getElementById("gpu").innerHTML =
    (g ? `GPU ${esc(g.name)}: ${g.memory_used_mb} / ${g.memory_total_mb} MiB, ${g.utilization_pct}% busy. ` : "GPU stats unavailable. ") +
    (loaded.length ? "Loaded: " + loaded.map(m => `${esc(m.name)} (${m.gpu_pct}% on GPU)`).join(", ") : "No Ollama model loaded.");
  document.getElementById("aliases").innerHTML = d.aliases.map(a => `<tr>
      <td>${code(a.name)}</td>
      <td>${a.targets.length ? a.targets.map(esc).join(" → ") : '<span class="err">no targets: add a provider that offers it</span>'}
          ${a.escalate_to ? `<div class="muted">escalates to ${esc(a.escalate_to)} after 2 identical tool failures</div>` : ""}</td>
      <td class="muted">${esc(a.description)}</td></tr>`).join("");

  document.getElementById("usage").innerHTML = d.usage.rows.map(r => `<tr>
      <td>${esc(r.alias)}</td><td>${esc(r.provider)}</td><td>${r.requests}</td>
      <td>${r.input_tokens} / ${r.output_tokens}</td><td>${r.errors}</td><td>${r.avg_latency_ms} ms</td><td>${r.escalations}</td></tr>`).join("") ||
    `<tr><td colspan="7" class="muted">No requests yet.</td></tr>`;

  const st = d.setup || {};
  document.getElementById("setup").innerHTML = `
    <div class="card"><h3>Anthropic clients (Claude Code, CloudCLI)</h3><dl>
      <dt>Base URL</dt><dd>${code("http://" + host + ":4000")}</dd>
      <dt>Env</dt><dd>${code("ANTHROPIC_BASE_URL")} ${code("ANTHROPIC_AUTH_TOKEN")}</dd>
      <dt>Model</dt><dd>${code("thoth-coordinator")}</dd>
      <dt>Key</dt><dd>${code(st.keys_file || "/etc/thoth/router-keys")}</dd></dl></div>
    <div class="card"><h3>OpenAI clients (Open WebUI, scripts)</h3><dl>
      <dt>Base URL</dt><dd>${code("http://" + host + ":4000/v1")}</dd>
      <dt>Models</dt><dd>${code("GET /v1/models")}</dd>
      <dt>New key</dt><dd>${code("thoth key add <client>")}</dd></dl></div>
    <div class="card"><h3>Reverse proxy ports</h3><dl>
      ${(st.ports || []).map(p => `<dt>${esc(p.name)}</dt><dd>${code(p.port)}</dd>`).join("")}</dl></div>`;

  const u = d.updates || {}, n = d.notify || {};
  document.getElementById("ops").innerHTML = `
    <div class="card"><h3>Updates</h3><dl>
      <dt>Last run</dt><dd>${esc(u.last_run || "never")} ${esc(u.last_outcome || "")}</dd>
      <dt>Check</dt><dd>${code("thoth update --check")}</dd>
      <dt>Preview</dt><dd>${code("thoth update --dry-run")}</dd>
      <dt>Roll back</dt><dd>${code("thoth rollback <service>")}</dd></dl></div>
    <div class="card"><h3>Expiry alerts</h3><dl>
      <dt>Webhook</dt><dd>${esc(n.configured ? n.format + " webhook set" : "not set")}</dd>
      <dt>Last delivery</dt><dd>${esc(n.last_delivery || "none")} ${n.last_error ? `<span class="err">${esc(n.last_error)}</span>` : ""}</dd>
      <dt>Set up</dt><dd>${code("thoth notify set --url <webhook>")}</dd></dl></div>`;
}

async function refresh() {
  try {
    const r = await fetch("hub.json", {cache: "no-store"});
    render(await r.json());
  } catch (e) {
    document.getElementById("summary").textContent = "router unreachable: " + e;
  }
}
refresh();
setInterval(refresh, 15000);
</script>
</body>
</html>
"""
