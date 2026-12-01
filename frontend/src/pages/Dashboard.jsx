import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  Check,
  CheckCircle2,
  Clock3,
  Copy,
  Eye,
  EyeOff,
  KeyRound,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { API_BASE, copyText } from "../services/api";
import CodeBlock from "../components/CodeBlock";

export default function Dashboard() {
  const { session, request, regenerate, renewalEligibility, renew } = useAuth();
  const [profile, setProfile] = useState(null);
  const [error, setError] = useState("");
  const [visible, setVisible] = useState(false);
  const [copied, setCopied] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [example, setExample] = useState("curl");
  const [stream, setStream] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [eligible, setEligible] = useState(false);
  const [renewing, setRenewing] = useState(false);
  const [password, setPassword] = useState("");
  const [renewalMessage, setRenewalMessage] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    if (Date.parse(session.expires_at) <= Date.now()) {
      setProfile(null);
      return () => controller.abort();
    }
    request("/api/v1/users/me", { signal: controller.signal })
      .then((r) => r.json())
      .then(setProfile)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => controller.abort();
  }, [request, refresh]);
  useEffect(() => {
    let cancelled = false;
    let timer;
    setEligible(false);
    const check = () => {
      const remaining = Date.parse(session.expires_at) - Date.now();
      if (remaining > 0) {
        timer = setTimeout(check, Math.min(remaining + 50, 2147483647));
      } else {
        renewalEligibility().then(() => { if (!cancelled) setEligible(true); }).catch(() => {});
      }
    };
    check();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [session.auth_key, session.expires_at]);
  async function reuse(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setRenewalMessage("");
    try {
      const result = await renew(password);
      setProfile((current) => current ? { ...current, key_expires_at: result.expires_at } : current);
      setEligible(false);
      setRenewing(false);
      setPassword("");
      setRenewalMessage(result.message);
      setRefresh((n) => n + 1);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  async function rotate() {
    setBusy(true);
    setError("");
    try {
      await regenerate();
      setConfirm(false);
      setCopied(false);
      setVisible(false);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  async function copy() {
    try {
      await copyText(session.auth_key);
      setCopied(true);
    } catch (e) {
      setError(e.message);
    }
  }
  const expiry = new Date(profile?.key_expires_at || session.expires_at);
  const days = expiry
    ? Math.max(0, Math.ceil((expiry - Date.now()) / 86400000))
    : null;
  const endpoint = `${API_BASE}/api/v1/chat/completions`;
  const code =
    example === "curl"
      ? `curl ${stream ? "-N " : ""}-X POST "${endpoint}" \\\n  -H "Authorization: Bearer ${session.auth_key}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"prompt":"Explain FastAPI","stream":${stream}}'`
      : stream
        ? `import httpx\n\nwith httpx.stream(\n    "POST", "${endpoint}",\n    headers={"Authorization": "Bearer ${session.auth_key}"},\n    json={"prompt": "Explain FastAPI", "stream": True},\n    timeout=120,\n) as response:\n    response.raise_for_status()\n    for line in response.iter_lines():\n        print(line, flush=True)`
        : `import httpx\n\nresponse = httpx.post(\n    "${endpoint}",\n    headers={"Authorization": "Bearer ${session.auth_key}"},\n    json={"prompt": "Explain FastAPI", "stream": False},\n    timeout=120,\n)\nresponse.raise_for_status()\nprint(response.json())`;
  return (
    <div className="page dashboard">
      <div className="page-heading">
        <div>
          <div className="eyebrow muted">WORKSPACE OVERVIEW</div>
          <h1>
            Hello, {session.user.username}
            <span className="heading-dot">.</span>
          </h1>
          <p>Your access, activity, and next great idea. All in one place.</p>
        </div>
        <Link className="button primary" to="/chat">
          <MessageSquare size={17} /> Open playground
        </Link>
        <Link className="button secondary" to="/api-documentation">API documentation</Link>
      </div>
      {error && (
        <div className="error-box" role="alert">
          {error}{" "}
          <button
            className="text-button"
            onClick={() => setRefresh((n) => n + 1)}
          >
            Retry
          </button>
        </div>
      )}
      <div className="stats-grid">
        {[
          [
            "Total requests",
            profile?.total_requests,
            Activity,
            "blue",
            "Across all your API keys",
          ],
          [
            "Successful",
            profile?.successful_requests,
            CheckCircle2,
            "green",
            "Completed responses",
          ],
          [
            "Failed / interrupted",
            profile?.failed_requests,
            XCircle,
            "rose",
            "Includes rate limit rejections",
          ],
        ].map(([label, value, Icon, color, note]) => (
          <section className="stat-card" key={label}>
            <div className="stat-top">
              <span>{label}</span>
              <span className={`stat-icon ${color}`}>
                <Icon size={18} />
              </span>
            </div>
            <strong>{value ?? "—"}</strong>
            <small>{note}</small>
          </section>
        ))}
      </div>
      {profile?.pending_requests > 0 && (
        <p className="subtle" role="status">
          {profile.pending_requests} request(s) still in progress.{" "}
          <button
            className="text-button"
            onClick={() => setRefresh((n) => n + 1)}
          >
            Refresh usage
          </button>
        </p>
      )}
      <section className="panel key-panel">
        <div className="panel-heading">
          <div className="panel-title">
            <span className="panel-icon">
              <KeyRound size={20} />
            </span>
            <div>
              <h2>Your API key</h2>
              <p>Your key stays the same across logins.</p>
            </div>
          </div>
          <span className="badge">
            <ShieldCheck size={13} /> {eligible ? "Expired" : "Authenticated"}
          </span>
        </div>
        <div className="key-label">PROXY AUTHENTICATION KEY</div>
        <div className="key-field">
          <code aria-label="Proxy API key">
            {visible
              ? session.auth_key
              : `${profile?.key_prefix || "proxy_"}${"•".repeat(32)}`}
          </code>
          <button
            className="icon-button"
            onClick={() => setVisible(!visible)}
            aria-label={visible ? "Hide API key" : "Show API key"}
          >
            {visible ? <EyeOff size={18} /> : <Eye size={18} />}
          </button>
          <button className="button secondary copy-key" onClick={copy}>
            {copied ? <Check size={16} /> : <Copy size={16} />}{" "}
            {copied ? "Copied" : "Copy key"}
          </button>
        </div>
        <div className="key-bottom">
          <div>
            <span>
              <Clock3 size={15} /> Expires{" "}
              {expiry
                ? expiry.toLocaleDateString(undefined, {
                    month: "short",
                    day: "numeric",
                    year: "numeric",
                  })
                : "…"}
            </span>
            <span className="subtle">
              {days !== null ? `${days} days remaining` : "Loading expiry…"}
            </span>
          </div>
          <button className="button secondary" onClick={() => setConfirm(true)}>
            <RefreshCw size={15} /> Regenerate key
          </button>
          {eligible && !renewing && (
            <button className="button secondary" onClick={() => setRenewing(true)}>Reuse API Key</button>
          )}
        </div>
        {eligible && renewing && (
          <form onSubmit={reuse}>
            <label>Confirm your password <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>{" "}
            <button className="button secondary" type="submit" disabled={busy}>Confirm reuse</button>{" "}
            <button className="button secondary" type="button" onClick={() => { setRenewing(false); setPassword(""); }}>Cancel</button>
          </form>
        )}
        {renewalMessage && <p role="status">{renewalMessage}</p>}
        <div className="key-note">
          <ShieldCheck size={16} />
          <span>
            This is your personal proxy key. Keep it private. The company’s
            DeepSeek credential never reaches your browser.
          </span>
        </div>
      </section>
      <div className="dashboard-lower">
        <section className="panel integration-panel">
          <div className="panel-heading">
            <div>
              <h2>Make your first request</h2>
              <p>Bring DeepSeek into your own application.</p>
            </div>
            <span className="method">POST</span>
          </div>
          <div className="endpoint-label">/api/v1/chat/completions</div>
          <div className="example-controls">
            <div className="tabs" aria-label="Example language">
              {["curl", "python"].map((lang) => (
                <button
                  key={lang}
                  onClick={() => setExample(lang)}
                  className={example === lang ? "selected" : ""}
                >
                  {lang === "curl" ? "cURL" : "Python"}
                </button>
              ))}
            </div>
            <label className="check-label">
              <input
                type="checkbox"
                checked={stream}
                onChange={(e) => setStream(e.target.checked)}
              />{" "}
              Streaming
            </label>
          </div>
          <CodeBlock
            key={`${example}-${stream}-${session.auth_key}`}
            code={code}
            language={example === "curl" ? "bash" : "python"}
            label={example === "curl" ? "Terminal" : "Python"}
          />
          <p className="example-note">
            Examples contain your current key. Treat copied code as a
            credential.
          </p>
        </section>
        <aside className="getting-started">
          <div className="quick-icon">
            <MessageSquare size={23} />
          </div>
          <h2>
            A little curiosity.
            <br />A lot of possibility.
          </h2>
          <p>
            Try a prompt, explore a new idea, or work through a problem in the
            playground.
          </p>
          <Link to="/chat" className="button secondary">
            Start a conversation
          </Link>
          <div className="guide-link">
            <strong>Building an integration?</strong>
            <a href={`${API_BASE}/docs`} target="_blank" rel="noreferrer">
              Explore the API reference
            </a>
          </div>
        </aside>
      </div>
      <div className="profile-line">
        <span>{profile?.email || session.user.email}</span>
        <button
          className="text-button"
          onClick={() => setRefresh((n) => n + 1)}
        >
          <RefreshCw size={14} /> Refresh usage
        </button>
        <span>Activity is counted across key rotations.</span>
      </div>
      {confirm && (
        <div className="modal-backdrop">
          <section
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="rotation-title"
          >
            <KeyRound size={26} />
            <h2 id="rotation-title">Regenerate your API key?</h2>
            <p>
              Your current key will stop working immediately. Update any
              applications that use it. Requests already authenticated may
              finish.
            </p>
            <div className="modal-actions">
              <button
                className="button secondary"
                onClick={() => setConfirm(false)}
                disabled={busy}
              >
                Cancel
              </button>
              <button
                className="button primary"
                onClick={rotate}
                disabled={busy}
              >
                {busy ? "Regenerating…" : "Confirm regeneration"}
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
