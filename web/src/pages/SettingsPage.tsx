import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { tenant, type CredentialType } from "../api/api";
import { isAdmin, useMe } from "../auth";
import { IconKey, IconMail, IconUsers } from "../components/icons";
import { Badge, ConfirmDialog, ErrorBox, Segmented, SkeletonRows, fmtAgo, fmtTime, useLoad } from "../components/ui";

const SECTIONS = [
  { id: "key", label: "API key", icon: <IconKey /> },
  { id: "members", label: "Members", icon: <IconUsers /> },
  { id: "invites", label: "Invites", icon: <IconMail /> },
];

/** Side sub-navigation over anchored sections; the current section follows the scroll. */
function SubNav() {
  const [active, setActive] = useState("key");
  useEffect(() => {
    const seen = new Map<string, boolean>();
    const io = new IntersectionObserver(
      (entries) => {
        for (const en of entries) seen.set(en.target.id, en.isIntersecting);
        const first = SECTIONS.find((x) => seen.get(x.id));
        if (first) setActive(first.id);
      },
      { rootMargin: "-10% 0px -60% 0px" },
    );
    for (const x of SECTIONS) {
      const el = document.getElementById(x.id);
      if (el) io.observe(el);
    }
    return () => io.disconnect();
  }, []);
  return (
    <nav className="subnav" aria-label="Settings sections">
      {SECTIONS.map((x) => (
        <a
          key={x.id}
          href={`#${x.id}`}
          aria-current={active === x.id ? "true" : undefined}
          onClick={(e) => {
            e.preventDefault();
            setActive(x.id);
            document.getElementById(x.id)?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
          }}
        >
          {x.icon}
          {x.label}
        </a>
      ))}
    </nav>
  );
}

export function SettingsPage() {
  const me = useMe();
  const admin = isAdmin(me.role);
  return (
    <>
      <header className="page-head">
        <span className="caption">{me.tenants.find((t) => t.id === me.tenant_id)?.name ?? "Organisation"}</span>
        <h1 className="display">Settings</h1>
      </header>
      {admin ? (
        <div className="settings">
          <SubNav />
          <div className="settings-body">
            <ApiKey />
            <Members />
            <Invites owner={me.role === "owner"} />
          </div>
        </div>
      ) : (
        <div className="note">Only owners and admins manage the Claude key and the members of this tenant.</div>
      )}
    </>
  );
}

function ApiKey() {
  const status = useLoad(async () => {
    try {
      return await tenant.keyStatus();
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null; // no key stored
      throw e;
    }
  }, "key");
  const [key, setKey] = useState("");
  const [kind, setKind] = useState<CredentialType>("api_key");
  const [err, setErr] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(undefined);
    try {
      await tenant.putKey(key, kind);
      await status.reload();
    } catch (x) {
      setErr(x);
    }
    setKey(""); // the key is never kept in the page after the request
    setBusy(false);
  }
  const [asking, setAsking] = useState(false);
  async function remove() {
    try {
      await tenant.deleteKey();
      await status.reload();
    } catch (x) {
      setErr(x);
    }
    setAsking(false);
  }
  const s = status.data;
  return (
    <section className="card sect" id="key" aria-labelledby="key-h">
      <h2 id="key-h">Claude API key (BYOK)</h2>
      <p className="muted lede-sm">
        Agent runs use your own Anthropic API key. It is validated, encrypted at rest and never shown again.
      </p>
      <ErrorBox error={status.error} />
      {s ? (
        <div className="keybox">
          <span className="keybox-label label">{s.credential_type === "subscription_token" ? "Subscription token" : "API key"}</span>
          <code className="keybox-value">
            <span className="sr-only">Stored key ending in </span>
            <span aria-hidden="true">{"\u2022".repeat(16)}</span>
            {s.last4}
          </code>
          <Badge value={s.status} />
          <span className="keybox-when muted" title={fmtTime(s.rotated_at ?? s.created_at)}>
            updated {fmtAgo(s.rotated_at ?? s.created_at)}
          </span>
        </div>
      ) : status.loading ? (
        <SkeletonRows rows={1} />
      ) : (
        <div className="note">No key stored. Design runs cannot start the agent without one.</div>
      )}
      <form onSubmit={save}>
        <span className="field-label">Credential type</span>
        <Segmented
          label="Credential type"
          value={kind}
          onChange={setKind}
          options={[
            { value: "api_key", label: "Anthropic API key" },
            { value: "subscription_token", label: "Subscription token", hint: "operator tenants only" },
          ]}
        />
        {kind === "subscription_token" && (
          <p className="muted">
            A token from <code>claude setup-token</code>. Only the operator&apos;s own tenants may use one (Anthropic does not allow offering a Claude subscription to other users); any other tenant gets an error.
          </p>
        )}
        <label htmlFor="apikey">{s ? "Replace with" : kind === "api_key" ? "Anthropic API key" : "Subscription token"}</label>
        <input id="apikey" type="password" autoComplete="off" spellCheck={false} placeholder={kind === "api_key" ? "sk-ant-api…" : "sk-ant-oat…"} value={key} onChange={(e) => setKey(e.target.value)} />
        <ErrorBox error={err} />
        <div className="row sect-actions">
          <button className="primary" disabled={busy || !key}>
            Save key
          </button>
          {s && (
            <button type="button" className="danger" onClick={() => setAsking(true)}>
              Delete key
            </button>
          )}
        </div>
      </form>
      {asking && (
        <ConfirmDialog title="Delete the stored key?" confirm="Delete key" danger onConfirm={() => void remove()} onClose={() => setAsking(false)}>
          <p>Runs that need it will wait until a new key is stored.</p>
        </ConfirmDialog>
      )}
    </section>
  );
}

function Members() {
  const members = useLoad(tenant.members, "members");
  return (
    <section className="card sect flush" id="members" aria-labelledby="members-h">
      <div className="section-head padded">
        <h2 id="members-h">Members</h2>
        {members.data ? <span className="label count">{String(members.data.length).padStart(2, "0")}</span> : null}
      </div>
      <ErrorBox error={members.error} />
      {members.loading && !members.data ? (
        <div className="padded">
          <SkeletonRows rows={3} />
        </div>
      ) : (
        <div className="table-wrap">
          <table className="tbl">
            <thead>
              <tr>
                <th>E-mail</th>
                <th>Name</th>
                <th>Role</th>
                <th className="num">Since</th>
              </tr>
            </thead>
            <tbody>
              {members.data?.map((m) => (
                <tr key={m.user_id}>
                  <td>{m.email}</td>
                  <td>{m.display_name}</td>
                  <td>
                    <Badge value={m.role} plain />
                  </td>
                  <td className="muted num" title={fmtTime(m.created_at)}>
                    {fmtAgo(m.created_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Invites({ owner }: { owner: boolean }) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("member");
  const [err, setErr] = useState<unknown>();
  const [sent, setSent] = useState("");
  async function invite(e: FormEvent) {
    e.preventDefault();
    setErr(undefined);
    setSent("");
    try {
      await tenant.invite(email, role);
      setSent(`If ${email} can be invited, an e-mail is on its way.`);
      setEmail("");
    } catch (x) {
      setErr(x);
    }
  }
  return (
    <section className="card sect" id="invites" aria-labelledby="invites-h">
      <h2 id="invites-h">Invite</h2>
      <p className="muted lede-sm">The invitation e-mail has a link that joins this tenant. Only owners can invite admins.</p>
      <form onSubmit={invite}>
        <div className="invite-grid">
          <div>
            <label htmlFor="inv-email">E-mail</label>
            <input id="inv-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div>
            <label htmlFor="inv-role">Role</label>
            <select id="inv-role" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="member">member</option>
              {owner && <option value="admin">admin</option>}
            </select>
          </div>
        </div>
        <ErrorBox error={err} />
        {sent && (
          <p className="hint ok-text" role="status">
            {sent}
          </p>
        )}
        <div className="row sect-actions">
          <button className="primary" disabled={!email}>
            Send invitation
          </button>
        </div>
      </form>
    </section>
  );
}
