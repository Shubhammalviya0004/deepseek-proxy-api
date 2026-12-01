import { Fragment, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { apiRequest, copyText } from "../services/api";
import { Activity, ArrowDownToLine, ArrowUpFromLine, Ban, BellRing, Boxes, CircleHelp, Cloud, Database, DatabaseZap, Server, CheckCircle2, ChevronLeft, ChevronRight, CircleX, ClipboardCheck, Clock3, Download, Eye, EyeOff, History, Inbox, KeyRound, Search, UserCheck, UserRoundX, Users, UserX } from "lucide-react";
import "./admin.css";

const pages = [
  ["dashboard", "Overview"], ["approvals", "Pending approvals"],
  ["users", "Users"], ["api-keys", "API keys"],
  ["requests", "Requests"], ["tokens", "Token analytics"], ["costs", "Cost management"], ["quotas", "Limits & quotas"], ["models", "Models"], ["alerts", "Alerts"], ["audit-logs", "Audit logs"], ["system-health", "System health"], ["administrators", "Admin management"],
];

function formatUsersDate(value, precise = false) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const formatted = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", ...(precise ? { second: "2-digit" } : {}), hour12: true }).format(date);
  const fraction = precise ? value.match(/\d{2}:\d{2}:\d{2}(\.\d+)/)?.[1] || "" : "";
  return `${formatted.replace(/(\d{2})(\s*[ap]m)/i, `$1${fraction}$2`).replace(/am|pm/i, (part) => part.toUpperCase())} IST`;
}

function alertLabel(value) {
  return value == null || value === "" ? "\u2014" : String(value).replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function auditDate(value) {
  return formatUsersDate(value, true).replace(/(\d{2})\.\d+(\s*[AP]M IST)$/, "$1$2");
}

function auditState(value) {
  if (value == null) return "\u2014";
  const text = String(value);
  try {
    const parsed = JSON.parse(text);
    if (parsed === null || typeof parsed !== "object") return text;
  } catch { return text; }
  let result = "", depth = 0, quoted = false, escaped = false;
  for (const char of text) {
    if (quoted) { result += char; if (escaped) escaped = false; else if (char === "\\") escaped = true; else if (char === '"') quoted = false; continue; }
    if (char === '"') { quoted = true; result += char; }
    else if (char === "{" || char === "[") { depth++; result += char + "\n" + "  ".repeat(depth); }
    else if (char === "}" || char === "]") { depth--; result = result.trimEnd() + "\n" + "  ".repeat(depth) + char; }
    else if (char === ",") result += ",\n" + "  ".repeat(depth);
    else if (char === ":") result += ": ";
    else if (!/\s/.test(char)) result += char;
  }
  return result;
}

function pricingIstMinute(offsetMinutes = 0) {
  const minute = Math.ceil((Date.now() + offsetMinutes * 60000) / 60000) * 60000;
  return new Date(minute + 330 * 60000).toISOString().slice(0, 16);
}

function requestDuration(value) {
  if (value == null) return "—";
  return value >= 1000 ? `${(value / 1000).toFixed(3)} s` : `${value} ms`;
}

function requestBadge(value) {
  if (["completed", "complete"].includes(value)) return "success";
  if (["failed", "error"].includes(value)) return "error";
  if (["started", "pending", "processing", "interrupted", "cancelled", "rate_limited", "partial"].includes(value)) return "warning";
  return "neutral";
}

function httpBadge(row) {
  if (!row.status_code) return "neutral";
  if (row.status_code === 429) return "warning";
  if (row.status_code >= 400) return "error";
  if (row.status_code >= 200 && row.status_code < 300 && row.completion_status === "completed") return "success";
  return "warning";
}

export default function Admin() {
  const navigate = useNavigate();
  const location = useLocation();
  const page = location.pathname.split("/")[2] || "dashboard";
  const [token, setToken] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [data, setData] = useState(null);
  const [dataPage, setDataPage] = useState(null);
  const [pending, setPending] = useState(0);
  const [unresolved, setUnresolved] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [search, setSearch] = useState("");
  const [pageNumber, setPageNumber] = useState(1);
  const [history, setHistory] = useState(null);
  const [quotaUser, setQuotaUser] = useState(null);
  const [alertFilter, setAlertFilter] = useState("");
  const [alertDetail, setAlertDetail] = useState(null);
  const [auditDetail, setAuditDetail] = useState(null);
  const [setupInfo, setSetupInfo] = useState(null);
  const [createMessage, setCreateMessage] = useState("");
  const [pricingDateError, setPricingDateError] = useState("");
  const [managementAction, setManagementAction] = useState("grant");
  const [managementMessage, setManagementMessage] = useState("");
  const [showResetPasswords, setShowResetPasswords] = useState({});
  const [showAdminPasswords, setShowAdminPasswords] = useState({});
  const [reportStart, setReportStart] = useState("");
  const [reportEnd, setReportEnd] = useState("");
  const [requestDetail, setRequestDetail] = useState(null);
  const [copyMessage, setCopyMessage] = useState("");

  async function call(path, options = {}) {
    const response = await apiRequest(`/api/v1/admin${path}`, { ...options, key: token });
    return response.json();
  }
  useEffect(() => { setPageNumber(1); setData(null); setHistory(null); setSetupInfo(null); setCreateMessage(""); setManagementAction("grant"); setManagementMessage(""); setShowResetPasswords({}); setShowAdminPasswords({}); setAlertDetail(null); setAuditDetail(null); }, [page]);
  useEffect(() => {
    if (!token || page === "login") return;
    let cancelled = false;
    const endpoints = { dashboard: "/dashboard", approvals: "/users/pending", users: `/users?page=${pageNumber}&search=${encodeURIComponent(search)}`, "api-keys": `/api-keys?page=${pageNumber}`, requests: `/requests?page=${pageNumber}`, tokens: "/analytics/tokens", costs: "/pricing", quotas: "/limits", models: "/models", alerts: `/alerts?page=${pageNumber}&status=${encodeURIComponent(alertFilter)}`, "audit-logs": `/audit-logs?page=${pageNumber}`, "system-health": "/system/health", administrators: `/administrators?page=${pageNumber}` };
    if (!endpoints[page]) { setData(null); return; }
    setBusy(true); setError("");
    Promise.all([call(endpoints[page]), call("/users/pending"), page === "costs" ? call("/analytics/costs") : Promise.resolve(null), call("/alerts?page_size=1")]).then(([value, approvals, summary, alertSummary]) => {
      if (!cancelled) { if (page === "administrators" && (!value || !Array.isArray(value.items) || typeof value.total !== "number" || typeof value.page_size !== "number")) throw new Error("Invalid administrator list response."); setData(summary ? { ...value, summary } : value); setDataPage(page); setPending(approvals.length); setUnresolved(alertSummary.unresolved); }
    }).catch((e) => { if (!cancelled) setError(e.message); }).finally(() => { if (!cancelled) setBusy(false); });
    return () => { cancelled = true; };
  }, [token, page, refresh, pageNumber, search, alertFilter]);

  async function login(e) {
    e.preventDefault(); setError(""); setBusy(true);
    const form = new FormData(e.currentTarget);
    try {
      const response = await apiRequest("/api/v1/admin/auth/login", { method: "POST", body: { email: form.get("email"), password: form.get("password") } });
      const result = await response.json(); setToken(result.access_token); navigate(page === "administrators" ? "/admin/administrators" : "/admin/dashboard");
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  async function action(user, command) {
    if (!window.confirm(`${command} account ${user.username}?`)) return;
    let reason = null;
    if (["reject", "suspend"].includes(command)) {
      reason = window.prompt(`Reason for ${command}:`);
      if (!reason?.trim()) return;
    }
    try { await call(`/users/${user.id}/${command}`, { method: "POST", body: { reason } }); setRefresh((n) => n + 1); }
    catch (err) { setError(err.message); }
  }
  async function revoke(key) {
    if (!window.confirm(`Revoke key ${key.key_prefix}? Existing integrations will stop working.`)) return;
    try { await call(`/api-keys/${key.id}/revoke`, { method: "POST" }); setRefresh((n) => n + 1); }
    catch (err) { setError(err.message); }
  }
  async function alertAction(alert, action) {
    if (!window.confirm(`${action} alert ${alert.id}?`)) return;
    try { await call(`/alerts/${alert.id}/${action}`, { method: "POST" }); setRefresh((n) => n + 1); }
    catch (err) { setError(err.message); }
  }
  async function showHistory(user) {
    try { setHistory({ user, rows: await call(`/users/${user.id}/approval-history`) }); }
    catch (err) { setError(err.message); }
  }
  async function createPricing(event) {
    event.preventDefault(); setError("");
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const payload = Object.fromEntries(form);
    const effectiveAt = new Date(`${payload.effective_at}+05:30`);
    if (!payload.effective_at || Number.isNaN(effectiveAt.getTime()) || effectiveAt.getTime() < Date.now()) {
      setPricingDateError("Choose an effective date and time that is not in the past (IST).");
      return;
    }
    setPricingDateError("");
    if (!window.confirm("Save this pricing version? It cannot be edited afterward.")) return;
    payload.effective_at = effectiveAt.toISOString();
    payload.unit_tokens = Number(payload.unit_tokens);
    for (const name of ["cache_hit_price", "cache_miss_price"]) if (!payload[name]) payload[name] = null;
    try { await call("/pricing", { method: "POST", body: payload }); formElement.reset(); formElement.elements.effective_at.value = pricingIstMinute(5); setRefresh((n) => n + 1); }
    catch (err) { setError(err.message); }
  }
  async function saveModel(event, model) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const limit = form.get("max_output_tokens");
    if (!window.confirm(`Update policy for ${model}?`)) return;
    try { await call(`/models/${model}`, { method: "PATCH", body: { enabled: form.get("enabled") === "true", max_output_tokens: limit ? Number(limit) : null } }); setRefresh((n) => n + 1); }
    catch (err) { setError(err.message); }
  }
  async function saveUserModel(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (!window.confirm("Change this user's model permission?")) return;
    try { await call(`/users/${encodeURIComponent(form.get("user_id"))}/models/${encodeURIComponent(form.get("model"))}`, { method: "PATCH", body: { allowed: form.get("allowed") === "true" } }); setRefresh((n) => n + 1); }
    catch (err) { setError(err.message); }
  }
  async function downloadReport(report) {
    try {
      const params = new URLSearchParams();
      const offset = ["users", "keys", "requests", "tokens", "quotas", "audit"].includes(report) ? "+05:30" : "Z";
      if (reportStart) params.set("start", new Date(`${reportStart}T00:00:00${offset}`).toISOString());
      if (reportEnd) { const end = new Date(`${reportEnd}T00:00:00${offset}`); end.setUTCDate(end.getUTCDate() + 1); params.set("end", end.toISOString()); }
      const response = await apiRequest(`/api/v1/admin/reports/${report}.csv?${params}`, { key: token });
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a"); link.href = url; link.download = `${report}.csv`; link.click();
      URL.revokeObjectURL(url);
    } catch (err) { setError(err.message); }
  }
  async function loadQuotaUser(event) {
    event.preventDefault(); setError("");
    const id = new FormData(event.currentTarget).get("user_id");
    try { setQuotaUser({ id, ...(await call(`/users/${encodeURIComponent(id)}/limits`)) }); }
    catch (err) { setQuotaUser(null); setError(err.message); }
  }
  async function changeAdministrator(event) {
    event.preventDefault(); setError(""); setManagementMessage("");
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const action = form.get("action"), id = form.get("user_id");
    if (action === "reset" && form.get("new_password") !== form.get("confirm_password")) { setError("New passwords do not match."); return; }
    if (!window.confirm(`${action} administrator access for account ${id}?`)) return;
    const body = { current_password: form.get("current_password"), reason: form.get("reason"), ...(action === "reset" ? { new_password: form.get("new_password") } : {}) };
    try {
      const result = await call(`/administrators/${encodeURIComponent(id)}/${action}`, { method: "POST", body });
      setSetupInfo(result.setup_token ? result : null);
      setManagementMessage(action === "reset" ? "Administrator password reset successfully." : "Administrator access updated.");
      formElement.reset(); setManagementAction("grant"); setShowResetPasswords({}); setRefresh((n) => n + 1);
    } catch (err) { setError(err.message); }
  }
  async function createAdministrator(event) {
    event.preventDefault(); setError(""); setCreateMessage("");
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    if (form.get("new_password") !== form.get("confirm_password")) { setError("New administrator passwords do not match."); return; }
    if (!window.confirm("Create an active administrator?")) return;
    const { confirm_password, ...payload } = Object.fromEntries(form);
    try {
      await call("/administrators", { method: "POST", body: payload });
      setSetupInfo(null); setCreateMessage("Administrator created. They can sign in with the configured password.");
      formElement.reset(); setShowAdminPasswords({}); setRefresh((n) => n + 1);
    } catch (err) { setError(err.message); }
  }
  async function completeSetup(event) {
    event.preventDefault(); setError("");
    const form = new FormData(event.currentTarget);
    try {
      await apiRequest("/api/v1/admin/auth/setup", { method: "POST", body: Object.fromEntries(form) });
      event.target.reset(); navigate("/admin/login");
    } catch (err) { setError(err.message); }
  }
  async function saveLimits(event, id = null) {
    event.preventDefault();
    if (!window.confirm("Update request limits? Blank fields inherit defaults.")) return;
    const form = new FormData(event.currentTarget), values = {};
    for (const name of ["requests_per_minute", "concurrency", "daily_requests", "monthly_requests", "daily_tokens", "monthly_tokens", "max_input_bytes", "max_output_tokens"]) values[name] = form.get(name) ? Number(form.get(name)) : null;
    for (const name of ["daily_spend", "monthly_spend"]) values[name] = form.get(name) || null;
    try { await call(id ? `/users/${id}/limits` : "/limits", { method: "PATCH", body: values }); setRefresh((n) => n + 1); if (id) setQuotaUser({ id, ...(await call(`/users/${id}/limits`)) }); }
    catch (err) { setError(err.message); }
  }
  function limitFields(values, effective, user = false) {
    const groups = [
      ["Request Limits", [["requests_per_minute", "Requests per minute"], ["concurrency", "Concurrent requests"], ["daily_requests", "Daily admitted requests"], ["monthly_requests", "Monthly admitted requests"]]],
      ["Token & Input Limits", [["daily_tokens", "Daily tokens"], ["monthly_tokens", "Monthly tokens"], ["max_input_bytes", "Maximum input bytes"], ["max_output_tokens", "Maximum output tokens"]]],
      ["Spending Limits", [["daily_spend", "Daily estimated spending (USD)"], ["monthly_spend", "Monthly estimated spending (USD)"]]],
    ];
    return groups.map(([title, fields]) => <fieldset className="quotas-fieldset" key={title}><legend>{title}</legend><div className="quotas-grid">{fields.map(([name, label]) => <label key={name}>{label}<input type="number" min={name.endsWith("spend") ? "0.00000001" : "1"} step={name.endsWith("spend") ? "0.00000001" : "1"} name={name} defaultValue={values?.[name] ?? ""} placeholder={user ? "Inherit global default" : "Use system default"} /><small>{values?.[name] == null ? (user ? "Inherited" : "System default") : (user ? "Individual override" : "Global override")} - Effective: {effective?.[name] == null ? "Not configured" : String(effective[name])}</small></label>)}</div></fieldset>);
  }
  async function logout() {
    try { await call("/auth/logout", { method: "POST" }); } catch (err) { setError(err.message); return; }
    setToken(null); navigate("/admin/login");
  }
  if (page === "setup") return <main className="admin-login"><form className="admin-card" onSubmit={completeSetup}><h1>Set administrator password</h1><p>Use the one-time setup token supplied securely by an administrator.</p>{error && <p role="alert" className="admin-error">{error}</p>}<label>Setup token<input type="password" name="setup_token" required autoComplete="off" /></label><label>New password<input type="password" name="new_password" minLength="8" maxLength="128" required autoComplete="new-password" /></label><button>Set password</button><Link to="/admin/login">Administrator sign in</Link></form></main>;
  if (!token || page === "login") return <main className="admin-login"><form className="admin-card" onSubmit={login}>
    <span className="admin-eyebrow">DEEPSEEK PROXY</span><h1>Admin sign in</h1>
    <p>Sign in with your administrator account.</p>{error && <p role="alert" className="admin-error">{error}</p>}<Link to="/admin/setup">Set up administrator password</Link>
    <label>Email<input name="email" type="email" required autoComplete="username" /></label>
    <label>Password<input name="password" type="password" required autoComplete="current-password" /></label>
    <button disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button><Link to="/login">User sign in</Link>
  </form></main>;

  const rows = page === "models" ? null : Array.isArray(data) ? data : data?.items;
  return <div className="admin-shell"><aside className="admin-sidebar"><strong>Proxy Admin</strong><nav>
    {pages.map(([path, label]) => <Link key={path} className={page === path ? "selected" : ""} to={`/admin/${path}`}>{label}{path === "approvals" && <span className="admin-badge">{pending}</span>}{path === "alerts" && <span className="admin-badge">{unresolved}</span>}</Link>)}
  </nav><button className="admin-signout" onClick={logout}>Sign out</button></aside>
  <main className={`admin-main${page === "approvals" ? " admin-approvals" : page === "dashboard" ? " admin-overview" : page === "users" ? " admin-users" : page === "api-keys" ? " admin-keys" : page === "requests" ? " admin-requests" : page === "tokens" ? " admin-tokens" : page === "costs" ? " admin-costs" : page === "quotas" ? " admin-quotas" : page === "models" ? " admin-models" : page === "alerts" ? " admin-alerts" : page === "audit-logs" ? " admin-audit" : page === "system-health" ? " admin-health" : page === "administrators" ? " admin-management" : ""}`}><header><div><span className="admin-eyebrow">ADMINISTRATION</span><h1>{page === "api-keys" ? "API Keys" : page === "tokens" ? "Token Analytics" : page === "costs" ? "Cost Management" : page === "quotas" ? "Limits & Quotas" : page === "audit-logs" ? "Audit Logs" : page === "system-health" ? "System Health" : page === "administrators" ? "Admin Management" : pages.find(([p]) => p === page)?.[1] || "Page unavailable"}</h1>{page === "approvals" && <p className="approvals-subtitle">Review new registrations waiting for your approval.</p>}{page === "system-health" && <p className="health-subtitle">Review infrastructure status and DeepSeek integration health.</p>}</div><button onClick={() => setRefresh((n) => n + 1)}>Refresh</button></header>
    {error && <p role="alert" className="admin-error">{error}</p>}{busy && <p role="status">Loading…</p>}
    {page === "dashboard" && data?.users && <div className="overview-groups">{[
      { title: "User Management", stats: [
        ["Total Users", data.total_users, Users, "blue"],
        ["Pending Approvals", data.users.pending || 0, Clock3, "orange"],
        ["Approved Users", data.users.approved || 0, UserCheck, "green"],
        ["Rejected Users", data.users.rejected || 0, UserX, "red"],
        ["Suspended Users", data.users.suspended || 0, UserRoundX, "orange"],
      ] },
      { title: "API Activity", stats: [
        ["Active API Keys", data.active_keys, KeyRound, "blue"],
        ["Total Requests", data.total_requests, Activity, "blue"],
        ["Successful Requests", data.successful_requests, CheckCircle2, "green"],
        ["Failed Requests", data.failed_requests, CircleX, "red"],
      ] },
      { title: "System Alerts", stats: [
        ["Unresolved Alerts", data.unresolved_alerts, BellRing, "blue"],
      ] },
    ].map(({ title, stats }) => <section className="overview-group" key={title} aria-label={title}><h2>{title}</h2><div className="overview-grid">{stats.map(([label, value, Icon, color]) => <div className={`admin-card overview-kpi overview-${color}`} key={label}><div className="overview-kpi-top"><span>{label}</span><span className="overview-icon"><Icon size={19} aria-hidden="true" /></span></div><strong>{value ?? "—"}</strong></div>)}</div></section>)}</div>}
    {page === "system-health" && data && <div className="health-groups">{[
      { title: "Application Infrastructure", cards: [["Backend Service", data.backend, Server, false], ["Database", data.database, Database, false], ["Database Migration Version", data.migration_version, DatabaseZap, true]] },
      { title: "DeepSeek Integration", cards: [["DeepSeek Configuration", data.deepseek_configured === true ? "configured" : data.deepseek_configured === false ? "not configured" : "unknown", KeyRound, false], ["Upstream Availability", data.upstream_availability, Cloud, false]] },
    ].map(({ title, cards }) => <section className="health-group" key={title}><h2>{title}</h2><div className="health-grid">{cards.map(([label, value, Icon, migration]) => { const text = value == null || value === "" ? "unknown" : String(value); const normalized = text.toLowerCase(); const color = ["available", "connected", "configured"].includes(normalized) ? "green" : ["unavailable", "disconnected", "not configured"].includes(normalized) ? "red" : migration && normalized !== "unknown" ? "blue" : "neutral"; return <div className={`admin-card health-card health-${color}`} key={label}><div className="health-card-top"><h3>{label}</h3><span className="health-icon"><Icon size={20} aria-hidden="true" /></span></div><strong>{migration && !["unknown", "unavailable"].includes(normalized) ? text : alertLabel(text)}</strong></div>; })}</div></section>)}</div>}

    {page === "tokens" && data && Array.isArray(data.by_model) && <>
      <div className="tokens-groups">{[
        { title: "Usage Tracking", stats: [["Total Requests", "requests", Activity, "blue"], ["Complete Usage", "complete", CheckCircle2, "green"], ["Partial Usage", "partial", Clock3, "orange"], ["Unavailable Usage", "unavailable", CircleHelp, "slate"]] },
        { title: "Token Consumption", stats: [["Prompt Tokens", "prompt_tokens", ArrowUpFromLine, "blue"], ["Completion Tokens", "completion_tokens", ArrowDownToLine, "green"], ["Total Tokens", "total_tokens", Boxes, "blue"]] },
        { title: "Cache Usage", stats: [["Cache Hit Tokens", "cache_hit_tokens", Database, "green"], ["Cache Miss Tokens", "cache_miss_tokens", Database, "orange"]] },
      ].map(({ title, stats }) => <section className="tokens-group" key={title}><h2>{title}</h2><div className="tokens-grid">{stats.map(([label, field, Icon, color]) => <div className={`admin-card tokens-kpi tokens-${color}`} key={field}><div className="tokens-kpi-top"><span>{label}</span><span className="tokens-icon"><Icon size={19} aria-hidden="true" /></span></div><strong className={data[field] == null ? "tokens-unavailable" : ""}>{data[field] == null ? "Unavailable" : data[field].toLocaleString()}</strong></div>)}</div></section>)}</div>
      <section className="admin-card tokens-models"><h2>Usage by Upstream Model</h2>{data.by_model.length ? <div className="admin-table-wrap tokens-table"><table><thead><tr><th>Model Name</th><th>Requests</th><th>Total Tokens</th></tr></thead><tbody>{data.by_model.map((item, index) => <tr key={index}><td>{item.model || "Unknown"}</td><td>{item.requests == null ? "Unavailable" : item.requests.toLocaleString()}</td><td>{item.total_tokens == null ? "Unavailable" : item.total_tokens.toLocaleString()}</td></tr>)}</tbody></table></div> : <p className="tokens-empty">No records found.</p>}</section>
    </>}
    {page === "costs" && data?.summary && <section className="costs-summary"><h2>Estimated Costs</h2><p className="costs-note">{data.summary.note}</p><div className="costs-summary-grid">
      <div className="admin-card costs-kpi"><div className="costs-kpi-top"><span>Estimated costs</span><span className="costs-icon"><Activity size={19} aria-hidden="true" /></span></div><div className="costs-totals">{Object.entries(data.summary.estimated_totals).length ? Object.entries(data.summary.estimated_totals).map(([currency, amount]) => <strong key={currency}>{currency} {amount ?? "Unavailable"}</strong>) : <strong className="costs-unavailable">Unavailable</strong>}</div></div>
      <div className="admin-card costs-kpi"><div className="costs-kpi-top"><span>Complete usage without an estimate</span><span className="costs-icon costs-orange"><CircleHelp size={19} aria-hidden="true" /></span></div><strong>{data.summary.complete_usage_without_cost ?? "Unavailable"}</strong></div>
      <div className="admin-card costs-kpi"><div className="costs-kpi-top"><span>Incomplete or missing usage</span><span className="costs-icon costs-slate"><Clock3 size={19} aria-hidden="true" /></span></div><strong>{data.summary.incomplete_or_missing_usage ?? "Unavailable"}</strong></div>
    </div></section>}
    {page === "costs" && <form className="admin-card costs-form" onSubmit={createPricing}><h2>Add Future Pricing Version</h2><p className="costs-note">Enter verified provider prices. Historical request estimates are not recalculated.</p>
      <fieldset><legend>Model Configuration</legend><div className="costs-form-grid">
        <label>Model<select name="model"><option value="deepseek-flash">deepseek-flash</option><option value="deepseek-v4-pro">deepseek-v4-pro</option></select></label>
        <label>Effective At (IST)<input name="effective_at" aria-label="Effective At (IST)" aria-describedby={pricingDateError ? "pricing-date-error" : undefined} aria-invalid={pricingDateError ? "true" : undefined} type="datetime-local" defaultValue={pricingIstMinute(5)} min={pricingIstMinute()} onFocus={(e) => { e.currentTarget.min = pricingIstMinute(); }} onChange={(e) => { const value = e.currentTarget.value; setPricingDateError(value && new Date(`${value}+05:30`).getTime() < Date.now() ? "Choose an effective date and time that is not in the past (IST)." : ""); }} onInvalid={() => setPricingDateError("Choose an effective date and time that is not in the past (IST).")} required />{pricingDateError && <small id="pricing-date-error" className="costs-date-error" role="alert">{pricingDateError}</small>}</label>
        <label>Currency<input name="currency" defaultValue="USD" pattern="[A-Z]{3}" required /></label>
        <label>Price Unit (Tokens)<input name="unit_tokens" type="number" min="1" max="1000000000" defaultValue="1000000" required /></label>
      </div></fieldset>
      <fieldset><legend>Token Pricing</legend><div className="costs-form-grid">{[["input_price", "Input Price", false], ["output_price", "Output Price", false], ["cache_hit_price", "Cache Hit Price", true], ["cache_miss_price", "Cache Miss Price", true]].map(([name, label, optional]) => <label key={name}>{label}{optional && <span className="costs-optional"> (Optional)</span>}<input name={name} type="number" min="0" step="any" required={!optional} /></label>)}</div></fieldset>
      <button type="submit">Save Pricing Version</button>
    </form>}
    {page === "models" && Array.isArray(data) && <>
      <p className="models-intro">The default model is configured on the backend. Restrictions apply to new requests.</p>
      <div className="models-cards">{data.map((item) => <form key={`${item.model}-${refresh}`} className="admin-card models-card" onSubmit={(event) => saveModel(event, item.model)}>
        <div className="models-card-header"><div className="models-identity"><span className="models-icon"><Boxes size={21} aria-hidden="true" /></span><div><h2>{item.model}</h2>{item.is_configured_default && <span className="models-default">Default model</span>}</div></div><span className={`models-status ${item.enabled ? "models-enabled" : "models-disabled"}`}>{item.enabled ? "Enabled" : "Disabled"}</span></div>
        <div className="models-fields"><label>Model Status<select name="enabled" defaultValue={String(item.enabled)}><option value="true">Enabled</option><option value="false">Disabled</option></select></label><label>Maximum Output Tokens<input name="max_output_tokens" type="number" min="1" max="393216" defaultValue={item.max_output_tokens ?? ""} placeholder="Not configured" /></label></div>
        <p className="models-help">Status reflects the saved policy. Leave the token limit blank for no model-specific limit.</p><button>Save Model Policy</button>
      </form>)}</div>
      <form className="admin-card models-permission" onSubmit={saveUserModel}><h2>Per-user Model Permission</h2><p className="models-help">Set access for a user and model.</p><div className="models-fields"><label>User ID<input type="number" name="user_id" min="1" required /></label><label>Model<select name="model">{data.map((item) => <option key={item.model}>{item.model}</option>)}</select></label><label>Access<select name="allowed"><option value="true">Allow Access</option><option value="false">Deny Access</option></select></label></div><button>Save Permission</button></form>
    </>}
    {page === "administrators" && dataPage === page && Array.isArray(data?.items) && <>
      <section className="admin-card management-list"><div className="management-list-heading"><h2>Administrator Accounts</h2><p>Showing {data.items.length} of {data.total}.</p></div>{data.items.length ? <div className="admin-table-wrap management-table"><table><thead><tr><th>ID</th><th>Username</th><th>Email</th><th>Status</th><th>Created At (IST)</th></tr></thead><tbody>{data.items.map((item) => <tr key={item.id}><td>{item.id ?? "\u2014"}</td><td>{item.username ?? "\u2014"}</td><td>{item.email ?? "\u2014"}</td><td><span className={`management-badge ${item.is_active === true ? "management-active" : item.is_active === false ? "management-inactive" : ""}`}>{item.is_active === true ? "Active" : item.is_active === false ? "Inactive" : "Unknown"}</span></td><td>{formatUsersDate(item.created_at, true)}</td></tr>)}</tbody></table></div> : <p className="management-empty">No administrators found.</p>}<div className="management-pagination"><button type="button" disabled={pageNumber <= 1} onClick={() => setPageNumber((n) => n - 1)}><ChevronLeft size={16} aria-hidden="true" /> Previous</button><span>Page {pageNumber}</span><button type="button" disabled={pageNumber * data.page_size >= data.total} onClick={() => setPageNumber((n) => n + 1)}>Next <ChevronRight size={16} aria-hidden="true" /></button></div></section>
      <form className="admin-card management-form" onSubmit={createAdministrator}><h2>Create Administrator</h2><p>The new administrator can sign in immediately after creation.</p>{createMessage && <p className="management-success" role="status">{createMessage}</p>}<div className="management-grid"><label>Username<input name="username" required /></label><label>Email<input type="email" name="email" required /></label>{[["new_password", "New administrator password", "new-password"], ["confirm_password", "Confirm new administrator password", "new-password"], ["current_password", "Your administrator password", "current-password"]].map(([name, label, autocomplete]) => <label key={name}>{label}<span className="management-password"><input name={name} aria-label={label} aria-describedby={name === "new_password" ? "management-password-help" : undefined} type={showAdminPasswords[name] ? "text" : "password"} autoComplete={autocomplete} minLength={name === "current_password" ? 1 : 8} maxLength={128} required /><button type="button" aria-label={`${showAdminPasswords[name] ? "Hide" : "Show"} ${label.toLowerCase()}`} onClick={() => setShowAdminPasswords((state) => ({ ...state, [name]: !state[name] }))}>{showAdminPasswords[name] ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}</button></span>{name === "new_password" && <small id="management-password-help" className="management-password-help">Use 8 to 128 characters.</small>}</label>)}<label>Reason<input name="reason" required maxLength="1000" /></label></div><button>Create Administrator</button></form>
      <form className="admin-card management-form" onSubmit={changeAdministrator}><h2>Change Administrator Access</h2><p>Grant requires an active, approved user and revokes their proxy keys. Revocation returns the account to pending approval.</p>{managementMessage && <p className="management-success" role="status">{managementMessage}</p>}<div className="management-grid"><label>Account ID<input type="number" name="user_id" min="1" required /></label><label>Action<select name="action" value={managementAction} onChange={(e) => { setManagementAction(e.target.value); setManagementMessage(""); }}><option value="grant">Grant</option><option value="revoke">Revoke</option><option value="deactivate">Deactivate</option><option value="activate">Activate</option><option value="reset">Reset password</option></select></label>{managementAction === "reset" && [["new_password", "New Password"], ["confirm_password", "Confirm New Password"]].map(([name, label]) => <label key={name}>{label}<span className="management-password"><input name={name} aria-label={label} aria-describedby={name === "new_password" ? "reset-password-help" : undefined} type={showResetPasswords[name] ? "text" : "password"} autoComplete="new-password" minLength={8} maxLength={128} required /><button type="button" aria-label={`${showResetPasswords[name] ? "Hide" : "Show"} ${label.toLowerCase()}`} onClick={() => setShowResetPasswords((state) => ({ ...state, [name]: !state[name] }))}>{showResetPasswords[name] ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}</button></span>{name === "new_password" && <small id="reset-password-help" className="management-password-help">Use 8 to 128 characters.</small>}</label>)}<label>Reason<input name="reason" required maxLength="1000" /></label><label>Your administrator password<input type="password" name="current_password" autoComplete="current-password" required /></label></div><button>{managementAction === "reset" ? "Reset Password" : "Apply Change"}</button></form>
      {setupInfo?.setup_token && <section className="admin-card management-setup" role="status"><h2>One-time Setup Token</h2><p>Share this token securely with the administrator. It is shown only once.</p><code>{setupInfo.setup_token}</code><p>Expires: {formatUsersDate(setupInfo.expires_at, true)}</p></section>}
    </>}
    {page === "quotas" && data && <><p className="quotas-intro">UTC calendar resets. Token and USD spending reservations are estimates and do not guarantee provider billing. Existing process-local settings also apply.</p>
      <form className="admin-card quotas-form" key={`global-${refresh}`} onSubmit={(e) => saveLimits(e)}><h2>Global Defaults</h2><p className="quotas-help">Blank fields use system defaults. Global spending limits also apply to all users combined.</p>{limitFields(data.overrides, data.effective)}<button>Save Defaults</button></form>
      <form className="admin-card quotas-lookup" onSubmit={loadQuotaUser}><div><h2>Find User Limits</h2><p className="quotas-help">Load a user to review limits and usage.</p></div><div className="quotas-lookup-controls"><label>User ID<input type="number" min="1" name="user_id" placeholder="Enter user ID" required /></label><button>Load</button></div></form>
      {quotaUser && <form className="admin-card quotas-form" key={`user-${quotaUser.id}-${refresh}`} onSubmit={(e) => saveLimits(e, quotaUser.id)}><h2>User {quotaUser.id}</h2><p className="quotas-help">Blank fields inherit global defaults. Effective values include any applicable process-level ceilings.</p>{limitFields(quotaUser.overrides, quotaUser.limits, true)}<button>Save Overrides</button><section className="quotas-usage"><h3>Usage</h3><dl>{Object.entries(quotaUser.usage).map(([name, value]) => <div key={name}><dt>{name.replaceAll("_", " ")}</dt><dd>{value == null ? "Unavailable" : typeof value === "boolean" ? (value ? "Yes" : "No") : String(value)}</dd></div>)}</dl><p className="quotas-help">Daily reset: {quotaUser.daily_reset_at}; monthly reset: {quotaUser.monthly_reset_at} ({quotaUser.timezone}).</p></section></form>}
    </>}
    {page === "quotas" && <section className="admin-card quotas-export"><div><h2>Export Quota Report</h2><p className="quotas-help">Export current quota snapshots for up to 10,000 users. Unknown usage is flagged; registration dates filter users, not usage periods.</p></div><div className="quotas-export-controls"><label>Registered from (IST)<input type="date" value={reportStart} onChange={(e) => setReportStart(e.target.value)} /></label><label>Registered through (IST)<input type="date" value={reportEnd} onChange={(e) => setReportEnd(e.target.value)} /></label><button onClick={() => downloadReport("quotas")}><Download size={16} aria-hidden="true" /> Export quota CSV</button></div></section>}
    {page === "users" && <section className="admin-card users-tools"><label className="users-search">Search users<span className="users-search-input"><Search size={17} aria-hidden="true" /><input value={search} onChange={(e) => { setSearch(e.target.value); setPageNumber(1); }} placeholder="Search by username or email" /></span></label><div className="users-export"><div className="users-export-dates"><label>From (IST)<input type="date" value={reportStart} onChange={(e) => setReportStart(e.target.value)} /></label><label>Through (IST)<input type="date" value={reportEnd} onChange={(e) => setReportEnd(e.target.value)} /></label></div><div className="users-export-action"><button onClick={() => downloadReport("users")}><Download size={16} aria-hidden="true" /> Export CSV</button><small>Up to 10,000 rows</small></div></div></section>}
    {page === "alerts" && <section className="admin-card alerts-filter"><label>Alert Status<select value={alertFilter} onChange={(e) => { setAlertFilter(e.target.value); setPageNumber(1); setAlertDetail(null); }}><option value="">All</option><option value="open">Open</option><option value="acknowledged">Acknowledged</option><option value="resolved">Resolved</option></select></label></section>}
    {page === "alerts" && rows && <section className="admin-card alerts-list"><h2>Alerts</h2>{rows.length === 0 ? <div className="alerts-empty"><Inbox size={24} aria-hidden="true" /><p>No alerts found.</p></div> : <div className="admin-table-wrap alerts-table"><table><thead><tr>{["Alert ID", "Category", "Severity", "Status", "User ID", "Message", "Last Occurred At", "Occurrence Count", "Actions"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead><tbody>{rows.map((row) => <Fragment key={row.id}><tr><td>{row.id ?? "\u2014"}</td><td>{alertLabel(row.category)}</td><td><span className={`alerts-badge alerts-severity-${["info", "warning", "critical"].includes(row.severity) ? row.severity : "other"}`}>{alertLabel(row.severity)}</span></td><td><span className={`alerts-badge alerts-status-${["open", "acknowledged", "resolved"].includes(row.status) ? row.status : "other"}`}>{alertLabel(row.status)}</span></td><td>{row.user_id ?? "\u2014"}</td><td className="alerts-message">{row.message ?? "\u2014"}</td><td>{formatUsersDate(row.last_occurred_at, true)}</td><td>{row.occurrence_count ?? "\u2014"}</td><td><div className="alerts-actions"><button className="alerts-secondary" aria-expanded={alertDetail === row.id} onClick={() => setAlertDetail(alertDetail === row.id ? null : row.id)}>{alertDetail === row.id ? "Hide Details" : "View Details"}</button>{row.status === "open" && <button className="alerts-acknowledge" onClick={() => alertAction(row, "acknowledge")}>Acknowledge</button>}{row.status !== "resolved" && <button className="alerts-resolve" onClick={() => alertAction(row, "resolve")}>Resolve</button>}</div></td></tr>{alertDetail === row.id && <tr className="alerts-detail-row"><td colSpan={9}><section className="alerts-detail" aria-label={`Alert ${row.id} details`}><h3>Alert Details</h3><dl>{[["Alert ID", row.id], ["Category", alertLabel(row.category)], ["Severity", alertLabel(row.severity)], ["Status", alertLabel(row.status)], ["User ID", row.user_id], ["Message", row.message], ["Created At", formatUsersDate(row.created_at, true)], ["Last Occurred At", formatUsersDate(row.last_occurred_at, true)], ["Occurrence Count", row.occurrence_count], ["Acknowledged At", formatUsersDate(row.acknowledged_at, true)], ["Resolved At", formatUsersDate(row.resolved_at, true)], ["Admin ID", row.admin_id]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? "\u2014"}</dd></div>)}</dl></section></td></tr>}</Fragment>)}</tbody></table></div>}<div className="alerts-pagination"><button disabled={pageNumber <= 1} onClick={() => { setAlertDetail(null); setPageNumber((n) => n - 1); }}><ChevronLeft size={16} aria-hidden="true" /> Previous</button><span>Page {pageNumber}</span><button disabled={pageNumber * 25 >= data.total} onClick={() => { setAlertDetail(null); setPageNumber((n) => n + 1); }}>Next <ChevronRight size={16} aria-hidden="true" /></button></div></section>}

    {page === "audit-logs" && <section className="admin-card audit-export"><div><h2>Export Audit Logs</h2><p>Select a date range in IST.</p></div><div className="audit-export-controls"><label>From (IST)<input type="date" value={reportStart} onChange={(e) => setReportStart(e.target.value)} /></label><label>Through (IST)<input type="date" value={reportEnd} onChange={(e) => setReportEnd(e.target.value)} /></label><div className="audit-export-action"><button onClick={() => downloadReport("audit")}><Download size={16} aria-hidden="true" /> Export CSV</button><small>Up to 10,000 rows</small></div></div></section>}
    {page === "audit-logs" && rows && <section className="admin-card audit-list"><h2>Audit Logs</h2>{rows.length === 0 ? <div className="audit-empty"><Inbox size={24} aria-hidden="true" /><p>No records found.</p></div> : <div className="admin-table-wrap audit-table"><table><thead><tr>{["Log ID", "Admin ID", "Action", "Target ID", "Result", "Created At (IST)", "View Details"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead><tbody>{rows.map((row) => <Fragment key={row.id}><tr><td>{row.id ?? "\u2014"}</td><td>{row.admin_id ?? "\u2014"}</td><td><span className="audit-action"><History size={16} aria-hidden="true" />{alertLabel(row.action)}</span></td><td>{row.target_id ?? "\u2014"}</td><td><span className={`audit-badge audit-result-${row.result === "success" ? "success" : ["failed", "failure"].includes(row.result) ? "failed" : "other"}`}>{alertLabel(row.result)}</span></td><td>{auditDate(row.created_at)}</td><td><button className="audit-secondary" aria-expanded={auditDetail === row.id} onClick={() => setAuditDetail(auditDetail === row.id ? null : row.id)}>{auditDetail === row.id ? "Hide Details" : "View Details"}</button></td></tr>{auditDetail === row.id && <tr className="audit-detail-row"><td colSpan={7}><section className="audit-detail" aria-label={`Audit log ${row.id} details`}><h3>Audit Log Details</h3><dl>{[["Log ID", row.id], ["Admin ID", row.admin_id], ["Action", alertLabel(row.action)], ["Target ID", row.target_id], ["Reason", row.reason], ["Result", alertLabel(row.result)], ["Created At", auditDate(row.created_at)]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? "\u2014"}</dd></div>)}</dl><div className="audit-state-transition"><div><h4>Previous State</h4><pre>{auditState(row.previous_state)}</pre></div><span className="audit-arrow" aria-label="to">&#8594;</span><div><h4>Updated State</h4><pre>{auditState(row.updated_state)}</pre></div></div></section></td></tr>}</Fragment>)}</tbody></table></div>}<div className="audit-pagination"><button disabled={pageNumber <= 1} onClick={() => { setAuditDetail(null); setPageNumber((n) => n - 1); }}><ChevronLeft size={16} aria-hidden="true" /> Previous</button><span>Page {pageNumber}</span><button disabled={pageNumber * 25 >= data.total} onClick={() => { setAuditDetail(null); setPageNumber((n) => n + 1); }}>Next <ChevronRight size={16} aria-hidden="true" /></button></div></section>}
    {page === "costs" && <section className="admin-card costs-export"><div><h2>Export Costs</h2><p>Choose a UTC date range.</p></div><div className="costs-export-controls"><label>From (UTC)<input type="date" value={reportStart} onChange={(e) => setReportStart(e.target.value)} /></label><label>Through (UTC)<input type="date" value={reportEnd} onChange={(e) => setReportEnd(e.target.value)} /></label><div className="costs-export-action"><button onClick={() => downloadReport("costs")}><Download size={16} aria-hidden="true" /> Export CSV</button><small>Up to 10,000 rows</small></div></div></section>}
    {page === "tokens" && <section className="admin-card tokens-export"><div><h2>Export Token Usage</h2><p>Select a date range in IST.</p></div><div className="tokens-export-controls"><label>From (IST)<input type="date" value={reportStart} onChange={(e) => setReportStart(e.target.value)} /></label><label>Through (IST)<input type="date" value={reportEnd} onChange={(e) => setReportEnd(e.target.value)} /></label><div className="tokens-export-action"><button onClick={() => downloadReport("tokens")}><Download size={16} aria-hidden="true" /> Export CSV</button><small>Up to 10,000 rows</small></div></div></section>}
    {page === "requests" && <section className="admin-card requests-export"><div><h2>Export requests</h2><p>Select a date range in IST.</p></div><div className="requests-export-controls"><label>From (IST)<input type="date" value={reportStart} onChange={(e) => setReportStart(e.target.value)} /></label><label>Through (IST)<input type="date" value={reportEnd} onChange={(e) => setReportEnd(e.target.value)} /></label><div className="requests-export-action"><button onClick={() => downloadReport("requests")}><Download size={16} aria-hidden="true" /> Export CSV</button><small>Up to 10,000 rows</small></div></div></section>}
    {page === "api-keys" && <section className="admin-card keys-export"><div className="keys-export-heading"><h2>Export API keys</h2><p>Select a date range in IST.</p></div><div className="keys-export-controls"><label>From (IST)<input type="date" value={reportStart} onChange={(e) => setReportStart(e.target.value)} /></label><label>Through (IST)<input type="date" value={reportEnd} onChange={(e) => setReportEnd(e.target.value)} /></label><div className="keys-export-action"><button onClick={() => downloadReport("keys")}><Download size={16} aria-hidden="true" /> Export CSV</button><small>Up to 10,000 rows</small></div></div></section>}
    {page === "approvals" && <>
      <section className="admin-card approvals-summary" aria-label="Pending registrations summary"><span className="approvals-summary-icon"><ClipboardCheck size={20} aria-hidden="true" /></span><div><span>Pending registrations</span><strong>{rows ? pending : "—"}</strong><small>Awaiting your review</small></div></section>
      <section className="admin-card approvals-export"><div className="approvals-export-heading"><div><h2>Export reports</h2><p>Choose a UTC date range. Exports contain up to 10,000 rows.</p></div></div><div className="approvals-export-controls"><div className="approvals-dates"><label>From (UTC)<input type="date" value={reportStart} onChange={(e) => setReportStart(e.target.value)} /></label><label>Through (UTC)<input type="date" value={reportEnd} onChange={(e) => setReportEnd(e.target.value)} /></label></div><div className="approvals-export-buttons"><button onClick={() => downloadReport("approvals")}><Download size={16} aria-hidden="true" /> Approval History CSV</button><button onClick={() => downloadReport("pending")}><Download size={16} aria-hidden="true" /> Pending Users CSV</button></div></div></section>
      {rows && <section className="admin-card approvals-list"><div className="approvals-list-heading"><div><h2>Pending registrations</h2><p>Review each request before granting access.</p></div><span>{rows.length} pending</span></div>{rows.length === 0 ? <div className="approvals-empty"><span><Inbox size={24} aria-hidden="true" /></span><p>No pending approvals</p></div> : <div className="admin-table-wrap approvals-table"><table><thead><tr><th>Username</th><th>Email</th><th>Registration date</th><th>Status</th><th>Actions</th></tr></thead><tbody>{rows.map((row) => <tr key={row.id}><td>{row.username}</td><td>{row.email}</td><td>{row.created_at ? new Date(row.created_at).toLocaleString() : "—"}</td><td><span className="approvals-status">{row.approval_status}</span></td><td><div className="admin-actions"><button className="approvals-approve" onClick={() => action(row, "approve")}>Approve</button><button className="approvals-reject" onClick={() => action(row, "reject")}>Reject</button><button className="approvals-history" onClick={() => showHistory(row)}>History</button></div></td></tr>)}</tbody></table></div>}</section>}
    </>}
    {page === "users" && rows && <section className="admin-card users-table-card">{rows.length === 0 ? <p className="users-empty">No records found.</p> : <div className="admin-table-wrap users-table"><table><thead><tr>{["ID", "Username", "Email", "Approval Status", "Account Status", "Created At", "Actions"].map((name) => <th key={name}>{name}</th>)}</tr></thead><tbody>{rows.map((row) => <tr key={row.id}><td>{row.id}</td><td>{row.username}</td><td>{row.email}</td><td><span className={`users-badge users-status-${row.approval_status}`}>{row.approval_status}</span></td><td><span className={`users-badge ${row.is_active ? "users-status-approved" : "users-status-inactive"}`}>{row.is_active ? "Active" : "Inactive"}</span></td><td>{formatUsersDate(row.created_at)}</td><td><div className="admin-actions users-actions">{row.approval_status === "pending" && <><button onClick={() => action(row, "approve")}>Approve</button><button className="users-danger" onClick={() => action(row, "reject")}>Reject</button></>}{row.approval_status === "rejected" && <button onClick={() => action(row, "approve")}>Approve</button>}{row.approval_status === "approved" && <button className="users-danger" onClick={() => action(row, "suspend")}>Suspend</button>}{row.approval_status === "suspended" && <button className="users-reactivate" onClick={() => action(row, "reactivate")}>Reactivate</button>}<button className="users-history" onClick={() => showHistory(row)}><History size={15} aria-hidden="true" /> History</button></div></td></tr>)}</tbody></table></div>}<div className="users-pagination"><button disabled={pageNumber <= 1} onClick={() => setPageNumber((n) => n - 1)}><ChevronLeft size={16} aria-hidden="true" /> Previous</button><span>Page {pageNumber}</span><button disabled={pageNumber * 25 >= data.total} onClick={() => setPageNumber((n) => n + 1)}>Next <ChevronRight size={16} aria-hidden="true" /></button></div></section>}
    {page === "api-keys" && rows && <section className="admin-card keys-table-card">{rows.length === 0 ? <p className="keys-empty">No records found.</p> : <div className="admin-table-wrap keys-table"><table><thead><tr>{["Key ID", "User ID", "Username", "Key Prefix", "Created At", "Expires At", "Last Used At", "Revoked At", "Status", "Actions"].map((name) => <th key={name}>{name}</th>)}</tr></thead><tbody>{rows.map((row) => <tr key={row.id}><td>{row.id}</td><td>{row.user_id}</td><td>{row.username}</td><td><code>{row.key_prefix || "—"}</code></td><td>{formatUsersDate(row.created_at)}</td><td>{formatUsersDate(row.expires_at)}</td><td>{formatUsersDate(row.last_used_at)}</td><td>{formatUsersDate(row.revoked_at)}</td><td><span className={`keys-badge keys-status-${row.status}`}>{row.status}</span></td><td>{row.status === "active" && <button className="keys-revoke" onClick={() => revoke(row)}><Ban size={15} aria-hidden="true" /> Revoke</button>}</td></tr>)}</tbody></table></div>}<div className="keys-pagination"><button disabled={pageNumber <= 1} onClick={() => setPageNumber((n) => n - 1)}><ChevronLeft size={16} aria-hidden="true" /> Previous</button><span>Page {pageNumber}</span><button disabled={pageNumber * 25 >= data.total} onClick={() => setPageNumber((n) => n + 1)}>Next <ChevronRight size={16} aria-hidden="true" /></button></div></section>}
    {page === "requests" && rows && <section className="admin-card requests-table-card">{rows.length === 0 ? <p className="requests-empty">No records found.</p> : <div className="admin-table-wrap requests-table"><table><thead><tr>{["Request ID", "User ID", "Requested At", "Model", "HTTP Status", "Duration", "Request Mode", "Completion Status", "Total Tokens", "Estimated Cost", "Actions"].map((name) => <th key={name}>{name}</th>)}</tr></thead><tbody>{rows.map((row) => <Fragment key={row.request_id}><tr><td><code>{row.request_id?.length > 18 ? `${row.request_id.slice(0, 15)}…` : row.request_id ?? "—"}</code></td><td>{row.user_id ?? "—"}</td><td>{formatUsersDate(row.requested_at)}</td><td>{row.requested_model ?? "—"}</td><td><span className={`requests-badge requests-${httpBadge(row)}`}>{row.status_code || "—"}</span></td><td>{requestDuration(row.duration_ms)}</td><td>{row.is_streaming == null ? "—" : row.is_streaming ? "Streaming" : "Non-streaming"}</td><td><span className={`requests-badge requests-${requestBadge(row.completion_status)}`}>{row.completion_status ?? "—"}</span></td><td>{row.total_tokens ?? "—"}</td><td>{row.estimated_cost == null ? "—" : `${row.estimated_cost}${row.cost_currency ? ` ${row.cost_currency}` : ""}`}</td><td><button className="requests-details-toggle" aria-expanded={requestDetail === row.request_id} onClick={() => { setRequestDetail(requestDetail === row.request_id ? null : row.request_id); setCopyMessage(""); }}>{requestDetail === row.request_id ? "Hide Details" : "View Details"}</button></td></tr>{requestDetail === row.request_id && <tr className="requests-details-row"><td colSpan={11}><section className="requests-details" aria-label="Request details"><div className="requests-details-heading"><h2>Request details</h2><button onClick={async () => { try { await copyText(row.request_id); setCopyMessage("Request ID copied."); } catch (err) { setCopyMessage(err.message); } }}>Copy Request ID</button></div>{copyMessage && <p role="status">{copyMessage}</p>}<dl>{[
      ["Request ID", row.request_id], ["User ID", row.user_id], ["API key ID", row.api_key_id], ["Requested at", formatUsersDate(row.requested_at)], ["HTTP status", row.status_code || null], ["Duration", requestDuration(row.duration_ms)], ["Request mode", row.is_streaming == null ? null : row.is_streaming ? "Streaming" : "Non-streaming"], ["Completion status", row.completion_status], ["Requested model", row.requested_model], ["Upstream model", row.upstream_model], ["Prompt tokens", row.prompt_tokens], ["Completion tokens", row.completion_tokens], ["Total tokens", row.total_tokens], ["Cache hit tokens", row.cache_hit_tokens], ["Cache miss tokens", row.cache_miss_tokens], ["Reasoning tokens", row.reasoning_tokens], ["Usage status", row.usage_status], ["Estimated cost", row.estimated_cost], ["Cost currency", row.cost_currency],
    ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{label === "Usage status" && value != null ? <span className={`requests-badge requests-${requestBadge(value)}`}>{value}</span> : value ?? "—"}</dd></div>)}</dl></section></td></tr>}</Fragment>)}</tbody></table></div>}<div className="requests-pagination"><button disabled={pageNumber <= 1} onClick={() => { setRequestDetail(null); setPageNumber((n) => n - 1); }}><ChevronLeft size={16} aria-hidden="true" /> Previous</button><span>Page {pageNumber}</span><button disabled={pageNumber * 25 >= data.total} onClick={() => { setRequestDetail(null); setPageNumber((n) => n + 1); }}>Next <ChevronRight size={16} aria-hidden="true" /></button></div></section>}
    {page !== "approvals" && page !== "users" && page !== "api-keys" && page !== "requests" && page !== "alerts" && page !== "audit-logs" && page !== "administrators" && rows && <section className="admin-card admin-table-wrap">{rows.length === 0 ? <p>No records found.</p> : <table><thead><tr>{Object.keys(rows[0]).map((k) => <th key={k}>{k.replaceAll("_", " ")}</th>)}{["users", "approvals", "api-keys", "alerts"].includes(page) && <th>Actions</th>}</tr></thead><tbody>{rows.map((row, index) => <tr key={row.id || row.request_id || index}>{Object.entries(row).map(([key, value]) => <td key={key}>{value == null ? "—" : page === "costs" && ["effective_at", "created_at"].includes(key) ? formatUsersDate(value, true) : String(value)}</td>)}{["users", "approvals"].includes(page) && <td><div className="admin-actions">{row.approval_status === "pending" && <><button onClick={() => action(row, "approve")}>Approve</button><button onClick={() => action(row, "reject")}>Reject</button></>}{row.approval_status === "rejected" && <button onClick={() => action(row, "approve")}>Approve</button>}{row.approval_status === "approved" && <button onClick={() => action(row, "suspend")}>Suspend</button>}{row.approval_status === "suspended" && <button onClick={() => action(row, "reactivate")}>Reactivate</button>}<button onClick={() => showHistory(row)}>History</button></div></td>}{page === "api-keys" && <td>{row.status === "active" && <button onClick={() => revoke(row)}>Revoke</button>}</td>}{page === "alerts" && <td><div className="admin-actions">{row.status === "open" && <button onClick={() => alertAction(row, "acknowledge")}>Acknowledge</button>}{row.status !== "resolved" && <button onClick={() => alertAction(row, "resolve")}>Resolve</button>}</div></td>}</tr>)}</tbody></table>}
      {!Array.isArray(data) && <div className="admin-pagination"><button disabled={pageNumber <= 1} onClick={() => setPageNumber((n) => n - 1)}>Previous</button><span>Page {pageNumber}</span><button disabled={pageNumber * 25 >= data.total} onClick={() => setPageNumber((n) => n + 1)}>Next</button></div>}</section>}
    {history && <section className="admin-card"><h2>Approval history: {history.user.username}</h2><button onClick={() => setHistory(null)}>Close</button>{history.rows.length ? history.rows.map((r) => <p key={r.id}>{r.created_at}: {r.previous_status} → {r.new_status} {r.reason && `— ${r.reason}`}</p>) : <p>No recorded transitions.</p>}</section>}
    {!pages.some(([p]) => p === page) && <p>This page is not implemented.</p>}
  </main></div>;
}
