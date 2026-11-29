import { useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useMatch, useNavigate } from "react-router-dom";
import { auth } from "../api/api";
import { isDemo } from "../api/transport";
import { useAuth, useMe } from "../auth";
import { useTheme, type ThemePref } from "../theme";
import { IconEvals, IconMark, IconMonitor, IconMoon, IconProjects, IconSettings, IconSignOut, IconSun } from "./icons";
import { ErrorBox } from "./ui";

const NAV: { to: string; label: string; icon: ReactNode }[] = [
  { to: "/projects", label: "Projects", icon: <IconProjects /> },
  { to: "/evals", label: "Evals", icon: <IconEvals /> },
  { to: "/settings", label: "Settings", icon: <IconSettings /> },
];

const THEMES: { value: ThemePref; label: string; icon: ReactNode }[] = [
  { value: "light", label: "Light theme", icon: <IconSun /> },
  { value: "system", label: "System theme", icon: <IconMonitor /> },
  { value: "dark", label: "Dark theme", icon: <IconMoon /> },
];

export function ThemeToggle() {
  const { pref, setPref } = useTheme();
  return (
    <div className="theme-toggle" role="group" aria-label="Theme">
      {THEMES.map((t) => (
        <button key={t.value} type="button" aria-label={t.label} title={t.label} aria-pressed={pref === t.value} onClick={() => setPref(t.value)}>
          {t.icon}
        </button>
      ))}
    </div>
  );
}

/**
 * The signed-in frame: a compact top bar (brand, Projects, Evals, Settings, tenant, theme, sign out) over the page.
 * A top bar rather than an icon rail: the run workspace already has two columns (conversation, canvas) and spends its
 * width on them, labels stay readable, and the bar folds to icons on a phone. `NavLink`/`Link` resolve against the
 * router basename, so the shell works under a path prefix.
 */
export function Shell() {
  const me = useMe();
  const { logout, refreshMe } = useAuth();
  const nav = useNavigate();
  const [switchErr, setSwitchErr] = useState<unknown>();
  // the run workspace fills the content area; the other pages scroll in a centred column
  const full = useMatch("/runs/:runId") !== null;

  async function switchTo(tenantId: string) {
    setSwitchErr(undefined);
    try {
      await auth.switchTenant(tenantId);
      await refreshMe();
      nav("/projects");
    } catch (x) {
      setSwitchErr(x);
    }
  }

  return (
    <div className="shell">
      {isDemo && <div className="demo-banner">Demo mode: sample data, nothing leaves the browser</div>}
      <header className="topbar">
        <Link className="brand" to="/projects">
          <IconMark />
          hwflow
        </Link>
        <nav className="nav" aria-label="Main">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} title={n.label}>
              {n.icon}
              <span>{n.label}</span>
            </NavLink>
          ))}
        </nav>
        <span className="spacer" />
        <div className="topbar-end">
          {me.tenants.length > 1 ? (
            <select
              aria-label="Tenant"
              value={me.tenant_id}
              onChange={(e) => e.target.value !== me.tenant_id && void switchTo(e.target.value)}
            >
              {me.tenants.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          ) : (
            <span className="tenant-name">{me.tenants.find((t) => t.id === me.tenant_id)?.name}</span>
          )}
          <span className="who" title={me.email}>
            {me.display_name || me.email}
            <span className="role">{me.role}</span>
          </span>
          <ThemeToggle />
          <button
            className="ghost icon-btn"
            type="button"
            aria-label="Sign out"
            title="Sign out"
            onClick={async () => {
              await logout();
              nav("/login");
            }}
          >
            <IconSignOut />
          </button>
        </div>
      </header>
      <main className={`content ${full ? "full" : "page"}`}>
        {full ? (
          <>
            <ErrorBox error={switchErr} />
            <Outlet />
          </>
        ) : (
          <div className="page-inner">
            <ErrorBox error={switchErr} />
            <Outlet />
          </div>
        )}
      </main>
    </div>
  );
}
