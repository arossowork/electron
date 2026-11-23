import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError } from "../api/client";
import { auth } from "../api/api";
import { isDemo } from "../api/transport";
import { useAuth } from "../auth";
import { IconMark } from "../components/icons";
import { ThemeToggle } from "../components/Shell";
import { ErrorBox } from "../components/ui";

/**
 * The shared frame of the auth pages: a centred card on a dot grid that fades out toward the edges, a serif headline
 * (the italic part is the emphasized word) and an engineering-figure caption. `inline` is the variant inside the
 * signed-in shell (accept invitation), without the full-page background and the theme toggle.
 */
function Frame({ title, emphasis, lede, fig, inline, children }: { title: string; emphasis?: string; lede?: string; fig: string; inline?: boolean; children: ReactNode }) {
  return (
    <main className={`auth${inline ? " inline" : ""}`}>
      {inline ? null : (
        <div className="auth-corner">
          <ThemeToggle />
        </div>
      )}
      <div className="auth-card">
        {inline ? null : (
          <div className="auth-brand">
            <IconMark />
            hwflow
          </div>
        )}
        <h1 className="display">
          {title}
          {emphasis ? <> <em>{emphasis}</em></> : null}
        </h1>
        {lede ? <p className="auth-lede">{lede}</p> : null}
        {children}
      </div>
      <p className="auth-fig caption">{fig}</p>
    </main>
  );
}

export function LoginPage() {
  const { state, refreshMe } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [err, setErr] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [q] = useSearchParams();
  // demo mode bypasses auth, so the sign-in page would always bounce; `?preview` keeps it mounted (dead code in a production build)
  if (state.status === "authed" && !(isDemo && q.has("preview"))) return <Navigate to="/projects" replace />;
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(undefined);
    try {
      await auth.login(email, pw);
      await refreshMe();
      nav("/projects");
    } catch (x) {
      setErr(x);
      setBusy(false);
    }
  }
  return (
    <Frame title="Sign" emphasis="in" lede="Back to your boards." fig="FIG. A1 · Authentication">
      <form onSubmit={submit}>
        <label htmlFor="email">E-mail</label>
        <input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <label htmlFor="password">Password</label>
        <input id="password" type="password" autoComplete="current-password" required value={pw} onChange={(e) => setPw(e.target.value)} />
        <ErrorBox error={err} />
        <div className="row auth-actions">
          <button className="primary" disabled={busy}>
            Sign in
          </button>
          <Link to="/signup">Create an account</Link>
        </div>
      </form>
    </Frame>
  );
}

export function SignupPage() {
  const { refreshMe } = useAuth();
  const nav = useNavigate();
  const [f, setF] = useState({ email: "", password: "", tenant_name: "", display_name: "" });
  const [err, setErr] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(undefined);
    try {
      await auth.signup(f);
      // With HWPLATFORM_DEV_AUTO_VERIFY the account exists already and login works; otherwise it answers 401.
      try {
        await auth.login(f.email, f.password);
        await refreshMe();
        nav("/projects");
        return;
      } catch (x) {
        if (!(x instanceof ApiError) || x.status !== 401) throw x;
      }
      setSent(true);
    } catch (x) {
      setErr(x);
    }
    setBusy(false);
  }
  if (sent)
    return (
      <Frame title="Check your" emphasis="e-mail" fig="FIG. A3 · Verification">
        <p>
          We sent a verification link to <strong>{f.email}</strong>. Open it, or paste the token below.
        </p>
        <VerifyForm />
      </Frame>
    );
  return (
    <Frame title="Create an" emphasis="account" lede="One organisation, as many boards as you like." fig="FIG. A2 · Registration">
      <form onSubmit={submit}>
        <label htmlFor="s-email">E-mail</label>
        <input id="s-email" type="email" autoComplete="username" required value={f.email} onChange={set("email")} />
        <label htmlFor="s-pw">Password (at least 12 characters)</label>
        <input id="s-pw" type="password" autoComplete="new-password" required minLength={12} value={f.password} onChange={set("password")} />
        <label htmlFor="s-name">Your name</label>
        <input id="s-name" autoComplete="name" value={f.display_name} onChange={set("display_name")} />
        <label htmlFor="s-tenant">Organisation</label>
        <input id="s-tenant" required value={f.tenant_name} onChange={set("tenant_name")} />
        <ErrorBox error={err} />
        <div className="row auth-actions">
          <button className="primary" disabled={busy}>
            Sign up
          </button>
          <Link to="/login">I have an account</Link>
        </div>
      </form>
    </Frame>
  );
}

function VerifyForm({ initial = "" }: { initial?: string }) {
  const { refreshMe } = useAuth();
  const nav = useNavigate();
  const [token, setToken] = useState(initial);
  const [err, setErr] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const auto = useRef(false);
  async function run() {
    setBusy(true);
    setErr(undefined);
    try {
      await auth.verify(token.trim());
      await refreshMe();
      nav("/projects");
    } catch (x) {
      setErr(x);
      setBusy(false);
    }
  }
  useEffect(() => {
    if (initial && !auto.current) {
      auto.current = true;
      void run();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void run();
      }}
    >
      <label htmlFor="token">Verification token</label>
      <input id="token" value={token} onChange={(e) => setToken(e.target.value)} required />
      <ErrorBox error={err} />
      <div className="row auth-actions">
        <button className="primary" disabled={busy || !token}>
          Verify
        </button>
        <Link to="/login">Sign in</Link>
      </div>
    </form>
  );
}

export function VerifyPage() {
  const [q] = useSearchParams();
  return (
    <Frame title="Verify your" emphasis="e-mail" fig="FIG. A3 · Verification">
      <VerifyForm initial={q.get("token") ?? ""} />
    </Frame>
  );
}

/** Reached from the invitation e-mail; the route is protected, so the invited user signs in first. */
export function AcceptInvitePage() {
  const [q] = useSearchParams();
  const { refreshMe } = useAuth();
  const nav = useNavigate();
  const [token, setToken] = useState(q.get("token") ?? "");
  const [err, setErr] = useState<unknown>();
  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      await auth.acceptInvite(token.trim());
      await refreshMe();
      nav("/settings");
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <Frame title="Accept the" emphasis="invitation" lede="Join the organisation that invited you." fig="FIG. A4 · Invitation" inline>
      <form onSubmit={submit}>
        <label htmlFor="inv">Invitation token</label>
        <input id="inv" value={token} onChange={(e) => setToken(e.target.value)} required />
        <ErrorBox error={err} />
        <div className="row auth-actions">
          <button className="primary">Join</button>
        </div>
      </form>
    </Frame>
  );
}
