import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CalendarDays,
  CheckCircle2,
  ChevronRight,
  Code2,
  CreditCard,
  Eye,
  EyeOff,
  Globe2,
  Mail,
  MessageCircle,
  PlugZap,
  RefreshCw,
  Search,
  Send,
  Unplug,
  Workflow,
  X,
} from "lucide-react";
import {
  connectGoogleCalendar,
  disconnectGoogleCalendar,
  failureMessage,
  issueWebhookKey,
  listIntegrationRows,
  loadBilling,
  loadCalendarConnection,
  loadProviderStatus,
  revokeIntegrationCredentials,
  revokeWebhookKey,
  saveIntegrationRow,
  setIntegrationEnabled,
  verifyIntegrationRow,
  webhookKeyStatus,
  type BillingSnapshot,
  type CalendarConnection,
  type IntegrationRow,
  type ProviderStatusSnapshot,
  type WebhookKeyStatus,
} from "@/data/resources";
import { Badge, Button, type Tone } from "./components";

type ConnectionStatus =
  | "Not configured"
  | "Configured but unverified"
  | "Connected"
  | "Degraded"
  | "Disconnected"
  | "Disabled"
  | "Sandbox";

type CatalogId = "email" | "chat" | "embedding" | "whatsapp" | "n8n" | "calendar" | "billing";

type IntegrationCard = {
  id: CatalogId;
  name: string;
  summary: string;
  requirements: string;
  status: ConnectionStatus;
  detail: string;
  verifiedAt: string | null;
  icon?: typeof Mail;
  tone: Tone;
  row?: IntegrationRow;
  managedByDeployment?: boolean;
};

const CATALOG: Array<{ id: CatalogId; name: string; summary: string; requirements: string }> = [
  {
    id: "email",
    name: "Email",
    summary: "Workspace SMTP for sandbox delivery and approved outbound mail.",
    requirements: "SMTP host, port, sender address, and username/password when the relay requires authentication.",
  },
  {
    id: "chat",
    name: "Language model",
    summary: "Assistant and agent inference. Historical chat activity is not proof of current connectivity.",
    requirements: "Provider, base URL, model, and API key unless a deployment default is already configured.",
  },
  {
    id: "embedding",
    name: "Embeddings",
    summary: "Document indexing and retrieval vectors. A past index run is not proof that the provider is available now.",
    requirements: "Provider, base URL, model, and vector dimensions. Ollama typically needs no API key.",
  },
  {
    id: "whatsapp",
    name: "WhatsApp",
    summary: "Meta Cloud API channel for inbound messages and approval-gated replies.",
    requirements: "Phone number ID, business account ID, and a Meta access token. External sends require owner authorization.",
  },
  {
    id: "n8n",
    name: "n8n",
    summary: "Signed callback authentication for workflow automation hooks.",
    requirements: "Issue a workspace callback key and configure the matching secret in the isolated n8n workflow.",
  },
  {
    id: "calendar",
    name: "Google Calendar",
    summary: "External calendar OAuth for availability checks. Internal bookings work without Google.",
    requirements: "Deployment Google OAuth credentials, then an admin OAuth grant for this workspace.",
  },
  {
    id: "billing",
    name: "Stripe billing",
    summary: "Subscription checkout and entitlement updates. Live charges stay disabled in this environment.",
    requirements: "Sandbox mode uses internal transitions. Stripe test mode needs a configured test key elsewhere.",
  },
];

const STATUS_TONE: Record<ConnectionStatus, Tone> = {
  Connected: "green",
  Sandbox: "purple",
  "Configured but unverified": "amber",
  Degraded: "amber",
  Disabled: "neutral",
  Disconnected: "red",
  "Not configured": "neutral",
};

const textValue = (config: Record<string, unknown> | undefined, key: string) =>
  typeof config?.[key] === "string" ? String(config[key]) : "";

function formatTimestamp(value: string | null | undefined) {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function rowStatus(row: IntegrationRow, ready?: boolean, sandbox = false): { status: ConnectionStatus; detail: string } {
  if (row.status === "disabled") {
    return { status: "Disabled", detail: row.verification_detail || "This integration is disabled for the workspace." };
  }
  if (row.status === "verification_failed") {
    return {
      status: ready === false ? "Degraded" : "Disconnected",
      detail: row.verification_detail || "The last connection test failed.",
    };
  }
  if (!row.verified_at) {
    return {
      status: "Configured but unverified",
      detail: row.verification_detail || `${row.provider} · configuration stored · connection not verified`,
    };
  }
  if (ready === false) {
    return {
      status: "Degraded",
      detail: row.verification_detail || "Previously verified, but the provider is not ready now.",
    };
  }
  if (sandbox) {
    return { status: "Sandbox", detail: row.verification_detail || "Verified against the sandbox provider path." };
  }
  if (row.last_inbound_at) {
    return { status: "Connected", detail: row.verification_detail || "Verified and receiving inbound traffic." };
  }
  return { status: "Connected", detail: row.verification_detail || `${row.provider} · last connection test succeeded` };
}

function buildCards(
  rows: IntegrationRow[],
  providers: ProviderStatusSnapshot | null,
  webhook: WebhookKeyStatus,
  calendar: CalendarConnection | null,
  billing: BillingSnapshot | null,
): IntegrationCard[] {
  return CATALOG.map((item) => {
    if (item.id === "n8n") {
      if (!webhook || webhook.revoked_at) {
        return {
          ...item,
          status: "Not configured",
          detail: "No active callback key is stored.",
          verifiedAt: null,
          tone: STATUS_TONE["Not configured"],
        };
      }
      const runtimeDown = webhook.n8n_configured === true && webhook.n8n_reachable === false;
      if (runtimeDown) {
        return {
          ...item,
          status: "Degraded",
          detail:
            webhook.n8n_runtime_detail ||
            "A callback key is stored, but the configured n8n process is not reachable right now. Last accepted callback is historical only.",
          verifiedAt: webhook.last_accepted_at,
          tone: STATUS_TONE.Degraded,
        };
      }
      if (webhook.last_accepted_at) {
        return {
          ...item,
          status: "Connected",
          detail: webhook.n8n_reachable
            ? "A signed callback was accepted and the configured n8n process is reachable."
            : "A signed callback was accepted with the current key.",
          verifiedAt: webhook.last_accepted_at,
          tone: STATUS_TONE.Connected,
        };
      }
      return {
        ...item,
        status: "Configured but unverified",
        detail: webhook.n8n_configured
          ? "A callback key is stored and n8n is configured. Waiting for an authenticated callback."
          : "A callback key is stored. Waiting for an authenticated callback.",
        verifiedAt: null,
        tone: STATUS_TONE["Configured but unverified"],
      };
    }

    if (item.id === "calendar") {
      if (!calendar?.available) {
        return {
          ...item,
          status: "Not configured",
          detail: "Google Calendar OAuth is not available in this deployment.",
          verifiedAt: null,
          tone: STATUS_TONE["Not configured"],
        };
      }
      if (!calendar.connected) {
        return {
          ...item,
          status: "Not configured",
          detail: "No Google Calendar grant is stored for this workspace.",
          verifiedAt: null,
          tone: STATUS_TONE["Not configured"],
        };
      }
      if (calendar.connection_error) {
        return {
          ...item,
          status: "Degraded",
          detail: calendar.connection_error,
          verifiedAt: null,
          tone: STATUS_TONE.Degraded,
        };
      }
      return {
        ...item,
        status: "Configured but unverified",
        detail: calendar.calendar_name
          ? `OAuth token stored for ${calendar.calendar_name}. A stored token is not treated as verified connectivity.`
          : "OAuth token stored. A stored token is not treated as verified connectivity.",
        verifiedAt: null,
        tone: STATUS_TONE["Configured but unverified"],
      };
    }

    if (item.id === "billing") {
      if (!billing) {
        return {
          ...item,
          status: "Not configured",
          detail: "Billing snapshot is unavailable.",
          verifiedAt: null,
          tone: STATUS_TONE["Not configured"],
        };
      }
      if (billing.mode === "sandbox") {
        return {
          ...item,
          status: "Sandbox",
          detail: `Sandbox billing active · plan ${billing.subscription.entitled_plan_code} · ${billing.subscription.status}`,
          verifiedAt: null,
          tone: STATUS_TONE.Sandbox,
        };
      }
      return {
        ...item,
        status: billing.subscription.status === "active" ? "Connected" : "Configured but unverified",
        detail: `Stripe mode · plan ${billing.subscription.entitled_plan_code} · ${billing.subscription.status}`,
        verifiedAt: billing.subscription.current_period_start,
        tone: STATUS_TONE[billing.subscription.status === "active" ? "Connected" : "Configured but unverified"],
      };
    }

    const row = rows.find((entry) => entry.integration_type === item.id);
    if (row) {
      const ready =
        item.id === "chat" ? providers?.llm_ready : item.id === "embedding" ? providers?.embedding_ready : undefined;
      const sandbox = item.id === "email";
      const mapped = rowStatus(row, ready, sandbox);
      return {
        ...item,
        row,
        status: mapped.status,
        detail: mapped.detail,
        verifiedAt: row.verified_at,
        tone: STATUS_TONE[mapped.status],
      };
    }

    if (item.id === "chat" || item.id === "embedding") {
      const ready = item.id === "chat" ? providers?.llm_ready : providers?.embedding_ready;
      const detail = item.id === "chat" ? providers?.llm_detail : providers?.embedding_detail;
      const provider = item.id === "chat" ? providers?.llm_provider : providers?.embedding_provider;
      const model = item.id === "chat" ? providers?.llm_model : providers?.embedding_model;
      if (ready) {
        return {
          ...item,
          status: "Configured but unverified",
          detail: `${detail || "Deployment default is ready"} · ${provider}/${model}. Run Test connection before treating it as Connected.`,
          verifiedAt: null,
          tone: STATUS_TONE["Configured but unverified"],
          managedByDeployment: true,
        };
      }
      return {
        ...item,
        status: "Not configured",
        detail: detail || "No workspace override and no ready deployment default.",
        verifiedAt: null,
        tone: STATUS_TONE["Not configured"],
        managedByDeployment: true,
      };
    }

    return {
      ...item,
      status: "Not configured",
      detail: "No workspace configuration is stored.",
      verifiedAt: null,
      tone: STATUS_TONE["Not configured"],
    };
  });
}

export function IntegrationsWorkspace({
  onToast,
  onOpenBilling,
}: {
  onToast: (message: string) => void;
  onOpenBilling?: () => void;
}) {
  const [items, setItems] = useState<IntegrationCard[]>(() =>
    CATALOG.map((item) => ({
      ...item,
      status: "Not configured",
      detail: "Loading…",
      verifiedAt: null,
      tone: "neutral",
      icon: item.id === "email" ? Mail : item.id === "chat" ? Globe2 : item.id === "embedding" ? Code2 : item.id === "whatsapp" ? MessageCircle : item.id === "n8n" ? Workflow : item.id === "calendar" ? CalendarDays : CreditCard,
    })),
  );
  const [webhook, setWebhook] = useState<WebhookKeyStatus>(null);
  const [issuedSecret, setIssuedSecret] = useState("");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<IntegrationCard | null>(null);
  const [provider, setProvider] = useState("");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("587");
  const [sender, setSender] = useState("");
  const [useTls, setUseTls] = useState(false);
  const [starttls, setStarttls] = useState(true);
  const [smtpUser, setSmtpUser] = useState("");
  const [smtpPassword, setSmtpPassword] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [dimensions, setDimensions] = useState("768");
  const [phone, setPhone] = useState("");
  const [account, setAccount] = useState("");
  const [secret, setSecret] = useState("");
  const [showSecret, setShowSecret] = useState(false);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [calendar, setCalendar] = useState<CalendarConnection | null>(null);

  const withIcons = (cards: IntegrationCard[]) =>
    cards.map((item) => ({
      ...item,
      icon:
        item.id === "email"
          ? Mail
          : item.id === "chat"
            ? Globe2
            : item.id === "embedding"
              ? Code2
              : item.id === "whatsapp"
                ? MessageCircle
                : item.id === "n8n"
                  ? Workflow
                  : item.id === "calendar"
                    ? CalendarDays
                    : CreditCard,
    }));

  const reload = useCallback(
    () =>
      Promise.all([
        listIntegrationRows(),
        loadProviderStatus().catch(() => null),
        webhookKeyStatus(),
        loadCalendarConnection().catch(() => null),
        loadBilling().catch(() => null),
      ]).then(([rows, providers, key, calendarState, billing]) => {
        setWebhook(key);
        setCalendar(calendarState);
        const next = withIcons(buildCards(rows, providers, key, calendarState, billing));
        setItems(next);
        setSelected((current) => (current ? next.find((item) => item.id === current.id) ?? null : null));
      }),
    [],
  );

  useEffect(() => {
    reload().catch((error: unknown) => onToast(failureMessage(error)));
  }, [onToast, reload]);

  const filtered = useMemo(
    () =>
      items.filter((item) =>
        `${item.name} ${item.summary} ${item.status} ${item.detail}`.toLowerCase().includes(search.toLowerCase()),
      ),
    [items, search],
  );

  const open = (item: IntegrationCard) => {
    const config = item.row?.config;
    setSelected(item);
    setProvider(
      item.row?.provider ||
        (item.id === "email"
          ? "smtp"
          : item.id === "whatsapp"
            ? "meta"
            : item.id === "embedding"
              ? "ollama"
              : "groq"),
    );
    setHost(textValue(config, "host"));
    setPort(typeof config?.port === "number" ? String(config.port) : "587");
    setSender(textValue(config, "from_address"));
    setUseTls(Boolean(config?.use_tls));
    setStarttls(config?.starttls === undefined ? true : Boolean(config.starttls));
    setBaseUrl(textValue(config, "base_url"));
    setModel(textValue(config, "model"));
    setDimensions(typeof config?.dimensions === "number" ? String(config.dimensions) : "768");
    setPhone(textValue(config, "phone_number_id"));
    setAccount(textValue(config, "business_account_id"));
    setSmtpUser("");
    setSmtpPassword("");
    setSecret("");
    setIssuedSecret("");
    setShowSecret(false);
  };

  const save = () => {
    if (!selected || selected.id === "n8n" || selected.id === "calendar" || selected.id === "billing") return;
    const usesDeploymentDefaults = Boolean(selected.row?.config?.uses_deployment_defaults) && !secret.trim();
    const config: Record<string, unknown> =
      selected.id === "email"
        ? { host, port: Number(port), from_address: sender, use_tls: useTls, starttls }
        : selected.id === "whatsapp"
          ? { phone_number_id: phone, business_account_id: account }
          : {
              base_url: baseUrl,
              model,
              ...(selected.id === "embedding" ? { dimensions: Number(dimensions) || 768 } : {}),
              ...(usesDeploymentDefaults ? { uses_deployment_defaults: true } : {}),
            };

    let credentials: string | undefined;
    let mergeEmail = false;
    if (selected.id === "email") {
      const credentialUpdate: Record<string, string> = {};
      if (smtpUser.trim() && smtpPassword) {
        credentialUpdate.username = smtpUser.trim();
        credentialUpdate.password = smtpPassword;
      }
      if (secret.trim()) credentialUpdate.resend_api_key = secret.trim();
      if (Object.keys(credentialUpdate).length) {
        credentials = JSON.stringify(credentialUpdate);
        mergeEmail = true;
      }
    } else if (selected.id === "whatsapp") {
      if (secret.trim()) credentials = JSON.stringify({ access_token: secret.trim() });
    } else if (secret.trim()) {
      credentials = secret.trim();
    } else if (
      (selected.id === "chat" || (selected.id === "embedding" && provider !== "ollama")) &&
      !selected.row?.has_credentials &&
      !usesDeploymentDefaults
    ) {
      onToast("Enter an API key, or keep using the verified deployment default.");
      return;
    }

    setSaving(true);
    void saveIntegrationRow(selected.id, {
      provider,
      config,
      credentials,
      expected_version: selected.row?.credential_version,
      merge_email_credentials: mergeEmail || undefined,
    })
      .then(() => {
        setSecret("");
        setSmtpPassword("");
        onToast(`${selected.name} configuration saved. Run a connection test before treating it as connected.`);
        return reload();
      })
      .catch((error: unknown) => onToast(failureMessage(error)))
      .finally(() => setSaving(false));
  };

  const test = () => {
    if (!selected || selected.id === "n8n" || selected.id === "calendar" || selected.id === "billing") return;
    setTesting(true);
    void verifyIntegrationRow(selected.id)
      .then((result) => {
        onToast(result.verified ? `${selected.name} verified` : result.detail || "Connection test failed");
        return reload();
      })
      .catch((error: unknown) => onToast(failureMessage(error)))
      .finally(() => setTesting(false));
  };

  const toggle = (enabled: boolean) => {
    if (!selected?.row) return;
    void setIntegrationEnabled(selected.id, enabled, selected.row.credential_version)
      .then(() => {
        onToast(enabled ? `${selected.name} enabled` : `${selected.name} disabled`);
        return reload();
      })
      .catch((error: unknown) => onToast(failureMessage(error)));
  };

  const revoke = () => {
    if (!selected?.row?.has_credentials) return;
    void revokeIntegrationCredentials(selected.id, selected.row.credential_version)
      .then(() => {
        onToast(`${selected.name} credentials revoked`);
        return reload();
      })
      .catch((error: unknown) => onToast(failureMessage(error)));
  };

  const issueKey = (rotate: boolean) => {
    void issueWebhookKey(rotate)
      .then((result) => {
        setIssuedSecret(result.secret);
        onToast(rotate ? "Callback key rotated" : "Callback key issued");
        return reload();
      })
      .catch((error: unknown) => onToast(failureMessage(error)));
  };

  return (
    <main className="module-main integrations-main">
      <div className="module-heading">
        <div>
          <div className="eyebrow">
            <span className="live-dot" /> Workspace connections
          </div>
          <h1>Integrations</h1>
          <p>
            Configure providers, verify live connectivity, and manage credentials. Connected means a successful
            verification — not merely stored settings or historical activity.
          </p>
        </div>
        <Badge tone="blue">
          <Unplug size={13} /> {items.filter((item) => item.status === "Connected").length} connected · {items.filter((item) => item.status === "Sandbox").length} sandbox
        </Badge>
      </div>

      <div className="integration-toolbar">
        <label className="module-search">
          <Search size={15} />
          <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search integrations" />
        </label>
        <div className="integration-legend">
          <span className="legend-key">Status key</span>
          <Badge tone="green">Connected</Badge>
          <Badge tone="purple">Sandbox</Badge>
          <Badge tone="amber">Configured but unverified</Badge>
          <Badge tone="amber">Degraded</Badge>
          <Badge tone="neutral">Disabled</Badge>
          <Badge tone="red">Disconnected</Badge>
          <Badge tone="neutral">Not configured</Badge>
        </div>
      </div>

      <section className="integration-grid" aria-label="Available integrations">
        {filtered.length ? (
          filtered.map((item) => {
            const Icon = item.icon ?? PlugZap;
            return (
              <button className="integration-card" key={item.id} onClick={() => open(item)}>
                <span className={`integration-icon badge-${item.tone}`}>
                  <Icon size={19} />
                </span>
                <span>
                  <strong>{item.name}</strong>
                  <small>{item.summary}</small>
                </span>
                <Badge tone={STATUS_TONE[item.status]}>{item.status}</Badge>
                <ChevronRight size={15} />
              </button>
            );
          })
        ) : (
          <div className="module-empty panel">
            <PlugZap size={24} />
            <strong>No integrations found</strong>
            <p>Try a different name or connection state.</p>
            <Button size="sm" onClick={() => setSearch("")}>
              Clear search
            </Button>
          </div>
        )}
      </section>

      {selected ? (
        <>
          <button className="drawer-backdrop" aria-label="Close integration settings" onClick={() => setSelected(null)} />
          <aside className="drawer integration-drawer" aria-label={`${selected.name} integration settings`}>
            <div className="drawer-header">
              <div>
                <h2>{selected.name}</h2>
                <p>{selected.summary}</p>
              </div>
              <Button size="icon" variant="ghost" aria-label="Close integration settings" onClick={() => setSelected(null)}>
                <X size={17} />
              </Button>
            </div>
            <div className="drawer-content">
              <div className="integration-status">
                <span className={`integration-icon badge-${selected.tone}`}>
                  {(() => {
                    const Icon = selected.icon ?? PlugZap;
                    return <Icon size={18} />;
                  })()}
                </span>
                <span>
                  <strong>Connection status</strong>
                  <small>{selected.detail}</small>
                  <small>
                    {selected.verifiedAt
                      ? `Last verified: ${formatTimestamp(selected.verifiedAt)}`
                      : "Last verified: never"}
                  </small>
                </span>
                <Badge tone={STATUS_TONE[selected.status]}>{selected.status}</Badge>
              </div>

              <section className="drawer-section">
                <h3>Requirements</h3>
                <p className="detail-copy">{selected.requirements}</p>
                {selected.managedByDeployment ? (
                  <p className="detail-copy">
                    A deployment default is currently available. Saving below creates a workspace override.
                  </p>
                ) : null}
              </section>

              {selected.id === "billing" ? (
                <section className="drawer-section form-stack">
                  <h3>Billing management</h3>
                  <p className="detail-copy">
                    Subscription changes, usage, and sandbox checkout live on the Billing page. This card only reports
                    the verified billing mode for the workspace.
                  </p>
                  <div className="campaign-actions">
                    <Button
                      onClick={() => {
                        setSelected(null);
                        onOpenBilling?.();
                      }}
                    >
                      Open Billing
                    </Button>
                  </div>
                </section>
              ) : null}

              {selected.id === "calendar" ? (
                <section className="drawer-section form-stack">
                  <h3>Google Calendar</h3>
                  <p className="detail-copy">
                    Connecting stores an OAuth refresh token. External calendar writes still require explicit owner
                    authorization. Internal appointment booking continues to work without Google.
                  </p>
                  <div className="campaign-actions">
                    {calendar?.available && !calendar.connected ? (
                      <Button
                        onClick={() => {
                          void connectGoogleCalendar()
                            .then((result) => {
                              window.location.assign(result.url);
                            })
                            .catch((error: unknown) => onToast(failureMessage(error)));
                        }}
                      >
                        Connect Google Calendar
                      </Button>
                    ) : null}
                    {calendar?.connected ? (
                      <Button
                        variant="danger"
                        onClick={() => {
                          void disconnectGoogleCalendar()
                            .then(() => {
                              onToast("Google Calendar disconnected");
                              return reload();
                            })
                            .catch((error: unknown) => onToast(failureMessage(error)));
                        }}
                      >
                        Disconnect
                      </Button>
                    ) : null}
                  </div>
                </section>
              ) : null}

              {selected.id === "n8n" ? (
                <section className="drawer-section form-stack">
                  <h3>Callback key</h3>
                  <p className="detail-copy">
                    {webhook && !webhook.revoked_at
                      ? "A callback key is stored. The secret is shown only when it is issued or rotated."
                      : "No active callback key is stored."}
                  </p>
                  {issuedSecret ? (
                    <label className="field">
                      <span>New callback secret</span>
                      <input readOnly value={issuedSecret} aria-label="Callback secret" />
                      <small>Copy this secret now. It cannot be retrieved again.</small>
                    </label>
                  ) : null}
                  <div className="campaign-actions">
                    <Button size="sm" onClick={() => issueKey(Boolean(webhook && !webhook.revoked_at))}>
                      {webhook && !webhook.revoked_at ? "Rotate key" : "Issue key"}
                    </Button>
                    {webhook && !webhook.revoked_at ? (
                      <Button
                        size="sm"
                        onClick={() => {
                          void revokeWebhookKey()
                            .then(() => {
                              setIssuedSecret("");
                              onToast("Callback key revoked");
                              return reload();
                            })
                            .catch((error: unknown) => onToast(failureMessage(error)));
                        }}
                      >
                        Revoke key
                      </Button>
                    ) : null}
                  </div>
                </section>
              ) : null}

              {selected.id !== "n8n" && selected.id !== "calendar" && selected.id !== "billing" ? (
                <section className="drawer-section form-stack">
                  <h3>Configuration</h3>
                  <label className="field">
                    <span>Provider</span>
                    <select value={provider} onChange={(event) => setProvider(event.target.value)}>
                      {selected.id === "email" ? <option value="smtp">SMTP</option> : null}
                      {selected.id === "whatsapp" ? <option value="meta">Meta</option> : null}
                      {selected.id === "embedding" ? (
                        <>
                          <option value="ollama">Ollama</option>
                          <option value="openai">OpenAI-compatible</option>
                        </>
                      ) : null}
                      {selected.id === "chat" ? (
                        <>
                          <option value="groq">Groq</option>
                          <option value="openai">OpenAI-compatible</option>
                        </>
                      ) : null}
                    </select>
                  </label>

                  {selected.id === "email" ? (
                    <>
                      <label className="field">
                        <span>SMTP host</span>
                        <input value={host} onChange={(event) => setHost(event.target.value)} placeholder="127.0.0.1" />
                      </label>
                      <label className="field">
                        <span>Port</span>
                        <input value={port} onChange={(event) => setPort(event.target.value)} inputMode="numeric" />
                      </label>
                      <label className="field">
                        <span>Sender address</span>
                        <input value={sender} onChange={(event) => setSender(event.target.value)} placeholder="noreply@example.com" />
                      </label>
                      <div className="field-row">
                        <label className="field">
                          <span>TLS (implicit SSL)</span>
                          <select value={useTls ? "yes" : "no"} onChange={(event) => setUseTls(event.target.value === "yes")}>
                            <option value="no">No</option>
                            <option value="yes">Yes</option>
                          </select>
                        </label>
                        <label className="field">
                          <span>STARTTLS</span>
                          <select value={starttls ? "yes" : "no"} onChange={(event) => setStarttls(event.target.value === "yes")}>
                            <option value="yes">Yes</option>
                            <option value="no">No</option>
                          </select>
                        </label>
                      </div>
                      <label className="field">
                        <span>SMTP username</span>
                        <input value={smtpUser} onChange={(event) => setSmtpUser(event.target.value)} autoComplete="off" />
                      </label>
                      <label className="field">
                        <span>SMTP password</span>
                        <input
                          type={showSecret ? "text" : "password"}
                          value={smtpPassword}
                          onChange={(event) => setSmtpPassword(event.target.value)}
                          autoComplete="new-password"
                          placeholder={selected.row?.has_credentials ? "Leave blank to keep the stored password" : ""}
                        />
                      </label>
                      <label className="field">
                        <span>Optional Resend API key</span>
                        <div className="secret-input">
                          <input
                            type={showSecret ? "text" : "password"}
                            value={secret}
                            onChange={(event) => setSecret(event.target.value)}
                            placeholder="Leave blank to keep the stored key"
                            autoComplete="off"
                          />
                          <button type="button" aria-label={showSecret ? "Hide credential" : "Show credential"} onClick={() => setShowSecret(!showSecret)}>
                            {showSecret ? <EyeOff size={15} /> : <Eye size={15} />}
                          </button>
                        </div>
                      </label>
                    </>
                  ) : null}

                  {selected.id === "whatsapp" ? (
                    <>
                      <label className="field">
                        <span>Phone number ID</span>
                        <input value={phone} onChange={(event) => setPhone(event.target.value)} />
                      </label>
                      <label className="field">
                        <span>Business account ID</span>
                        <input value={account} onChange={(event) => setAccount(event.target.value)} />
                      </label>
                      <label className="field">
                        <span>Access token</span>
                        <div className="secret-input">
                          <input
                            type={showSecret ? "text" : "password"}
                            value={secret}
                            onChange={(event) => setSecret(event.target.value)}
                            placeholder={selected.row?.has_credentials ? "Leave blank to keep the stored token" : "Required to store a new token"}
                            autoComplete="off"
                          />
                          <button type="button" aria-label={showSecret ? "Hide credential" : "Show credential"} onClick={() => setShowSecret(!showSecret)}>
                            {showSecret ? <EyeOff size={15} /> : <Eye size={15} />}
                          </button>
                        </div>
                        <small>Stored credentials are never shown again.</small>
                      </label>
                    </>
                  ) : null}

                  {selected.id === "chat" || selected.id === "embedding" ? (
                    <>
                      <label className="field">
                        <span>Base URL</span>
                        <input value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} placeholder="https://" />
                      </label>
                      <label className="field">
                        <span>Model</span>
                        <input value={model} onChange={(event) => setModel(event.target.value)} />
                      </label>
                      {selected.id === "embedding" ? (
                        <label className="field">
                          <span>Dimensions</span>
                          <input value={dimensions} onChange={(event) => setDimensions(event.target.value)} inputMode="numeric" />
                        </label>
                      ) : null}
                      {!(selected.id === "embedding" && provider === "ollama") ? (
                        <label className="field">
                          <span>API key</span>
                          <div className="secret-input">
                            <input
                              type={showSecret ? "text" : "password"}
                              value={secret}
                              onChange={(event) => setSecret(event.target.value)}
                              placeholder={selected.row?.has_credentials ? "Leave blank to keep the stored key" : "Optional when using a deployment default"}
                              autoComplete="off"
                            />
                            <button type="button" aria-label={showSecret ? "Hide credential" : "Show credential"} onClick={() => setShowSecret(!showSecret)}>
                              {showSecret ? <EyeOff size={15} /> : <Eye size={15} />}
                            </button>
                          </div>
                          <small>Stored credentials are never shown again.</small>
                        </label>
                      ) : (
                        <p className="detail-copy">Ollama embeddings typically do not need an API key.</p>
                      )}
                    </>
                  ) : null}
                </section>
              ) : null}

              {selected.id !== "n8n" && selected.id !== "calendar" && selected.id !== "billing" ? (
                <section className="drawer-section">
                  <h3>Connection test</h3>
                  <p className="detail-copy">
                    Verification calls the provider with the stored or deployment configuration. It does not send a
                    customer message or create a live charge.
                  </p>
                  <div className="campaign-actions">
                    <Button disabled={testing} onClick={test}>
                      {testing ? <RefreshCw className="spinning" size={14} /> : <Send size={14} />} Test connection
                    </Button>
                    {selected.row ? (
                      <Button onClick={() => toggle(selected.row?.status === "disabled")}>
                        {selected.row.status === "disabled" ? <CheckCircle2 size={14} /> : <Unplug size={14} />}
                        {selected.row.status === "disabled" ? "Enable" : "Disable"}
                      </Button>
                    ) : null}
                    {selected.row?.has_credentials ? (
                      <Button variant="danger" onClick={revoke}>
                        Revoke credentials
                      </Button>
                    ) : null}
                  </div>
                </section>
              ) : null}
            </div>
            <div className="drawer-footer">
              <Button onClick={() => setSelected(null)}>Close</Button>
              {selected.id !== "n8n" && selected.id !== "calendar" && selected.id !== "billing" ? (
                <Button variant="primary" disabled={saving} onClick={save}>
                  {saving ? <RefreshCw className="spinning" size={14} /> : null} Save configuration
                </Button>
              ) : null}
            </div>
          </aside>
        </>
      ) : null}
    </main>
  );
}
