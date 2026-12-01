import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import {
  Braces,
  Check,
  Eye,
  EyeOff,
  LockKeyhole,
  ShieldCheck,
  Waves,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { apiRequest } from "../services/api";
import { Brand } from "../components/Layout";

export default function AuthPage({ register = false }) {
  const { session, login, notice, setNotice } = useAuth();
  const navigate = useNavigate();
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (session) return <Navigate to="/dashboard" replace />;
  async function submit(event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    if (register && values.password !== values.confirm) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      if (register) {
        await apiRequest("/api/v1/auth/register", {
          method: "POST",
          body: {
            username: values.username,
            email: values.email,
            password: values.password,
          },
        });
        setNotice("Your registration is successful. Please wait for administrator approval.");
        navigate("/login");
      } else {
        await login(values.email, values.password);
        navigate("/dashboard");
      }
    } catch (e) {
      setError(
        e.message || "Unable to connect. Check that the backend is running.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="auth-shell">
      <aside className="auth-art">
        <Brand />
        <div className="auth-story">
          <span className="eyebrow">BUILD WITH CONFIDENCE</span>
          <h1>
            Powerful AI.
            <br />
            Your own
            <br />
            <span>secure gateway.</span>
          </h1>
          <p>
            One workspace to explore DeepSeek, manage your API access, and build
            what comes next.
          </p>
          <div className="auth-features">
            <span>
              <ShieldCheck size={18} /> Server-protected credentials
            </span>
            <span>
              <Waves size={18} /> Real-time streaming
            </span>
            <span>
              <Braces size={18} /> A simple developer API
            </span>
          </div>
        </div>
        <span className="auth-bottom">
          A direct connection to your next idea.
        </span>
        <div className="orb orb-one" />
        <div className="orb orb-two" />
      </aside>
      <main className="auth-main">
        <div className="auth-form-wrap">
          <span className="auth-icon">
            <LockKeyhole size={25} />
          </span>
          <h2>{register ? "Create your workspace" : "Welcome back"}</h2>
          <p>
            {register
              ? "Start building with secure DeepSeek access."
              : "Log in to your developer console."}
          </p>
          {notice && (
            <div className="notice" role="status">
              <Check size={17} />
              {notice}
            </div>
          )}
          {error && (
            <div className="error-box" role="alert">
              {error}
            </div>
          )}
          <form onSubmit={submit}>
            {register && (
              <label>
                Username
                <input
                  aria-label="Username"
                  aria-describedby="username-help"
                  name="username"
                  autoComplete="username"
                  required
                  minLength={3}
                  maxLength={32}
                  pattern="[A-Za-z0-9_]{3,32}"
                  placeholder="your_username"
                />
                <small id="username-help">
                  3–32 letters, numbers or underscores.
                </small>
              </label>
            )}
            <label>
              Email address
              <input
                name="email"
                type="email"
                autoComplete="email"
                maxLength={254}
                required
                placeholder="you@example.com"
              />
            </label>
            <label>
              Password
              <div className="password-field">
                <input
                  name="password"
                  type={show ? "text" : "password"}
                  autoComplete={register ? "new-password" : "current-password"}
                  minLength={8}
                  maxLength={128}
                  required
                  placeholder={
                    register ? "At least 8 characters" : "Enter your password"
                  }
                />
                <button
                  type="button"
                  aria-label={show ? "Hide password" : "Show password"}
                  onClick={() => setShow(!show)}
                >
                  {show ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </label>
            {register && (
              <label>
                Confirm password
                <input
                  name="confirm"
                  type={show ? "text" : "password"}
                  autoComplete="new-password"
                  minLength={8}
                  maxLength={128}
                  required
                  placeholder="Enter your password again"
                />
              </label>
            )}
            <button
              type="submit"
              className="button primary full"
              disabled={busy}
            >
              {busy ? "Please wait…" : register ? "Create account" : "Log in"}
            </button>
          </form>
          <p className="auth-switch">
            {register ? "Already have an account?" : "New to the console?"}{" "}
            <Link to={register ? "/login" : "/register"}>
              {register ? "Log in" : "Create an account"}
            </Link>
          </p>
          <p className="auth-privacy">
            <ShieldCheck size={14} /> Your key stays in memory. Refreshing signs
            you out.
          </p>
        </div>
      </main>
    </div>
  );
}
