import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Building2,
  BriefcaseBusiness,
  Check,
  CreditCard,
  Laptop,
  LockKeyhole,
  Mail,
  Monitor,
  Moon,
  Palette,
  Plus,
  Search,
  ShieldCheck,
  Sun,
  Trash2,
  UserRound,
  Users,
} from "lucide-react";
import type { ThemePreference } from "@/lib/theme";
import {
  applyIndustryPack,
  changeMemberRole,
  changePassword,
  failureMessage,
  inviteMember,
  leaveOrganization,
  listIndustryCatalog,
  loadInvitations,
  loadOnboarding,
  loadTeam,
  loadWorkspaceAdministration,
  loadWorkspaceIndustry,
  previewIndustryPack,
  removeTeamMember,
  renameOrganization,
  resendInvitation,
  revokeInvitation,
  saveOnboarding,
  type IndustryPack,
  type WorkspaceIndustry,
} from "@/data/resources";
import { appConfig } from "./appConfig";
import { Avatar, Badge, Button, Modal } from "./components";

export type SettingsSection =
  | "general"
  | "business"
  | "team"
  | "subscription"
  | "profile"
  | "appearance"
  | "security"
  | "activity";

type Member = {
  id: string;
  name: string;
  email: string;
  initials: string;
  role: "Admin" | "Staff";
  status: "Active" | "Pending";
  self?: boolean;
  pending?: boolean;
};

const TIMEZONES = [
  "UTC",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "America/Toronto",
  "America/Sao_Paulo",
  "Europe/London",
  "Europe/Paris",
  "Europe/Berlin",
  "Europe/Madrid",
  "Africa/Cairo",
  "Asia/Dubai",
  "Asia/Kolkata",
  "Asia/Singapore",
  "Asia/Tokyo",
  "Australia/Sydney",
];

const LOCALES = [
  { value: "en-US", label: "English (United States)" },
  { value: "en-GB", label: "English (United Kingdom)" },
  { value: "en-CA", label: "English (Canada)" },
  { value: "fr-FR", label: "French (France)" },
  { value: "de-DE", label: "German (Germany)" },
  { value: "es-ES", label: "Spanish (Spain)" },
  { value: "pt-BR", label: "Portuguese (Brazil)" },
  { value: "ar-EG", label: "Arabic (Egypt)" },
];

const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "AED", "SAR", "EGP", "BRL", "JPY"];

const NAV_GROUPS: { label: string; items: { id: SettingsSection; label: string; icon: typeof Building2 }[] }[] = [
  {
    label: "Workspace",
    items: [
      { id: "general", label: "General", icon: Building2 },
      { id: "business", label: "Business configuration", icon: BriefcaseBusiness },
      { id: "team", label: "Team and permissions", icon: Users },
      { id: "subscription", label: "Subscription", icon: CreditCard },
    ],
  },
  {
    label: "Personal",
    items: [
      { id: "profile", label: "Profile", icon: UserRound },
      { id: "appearance", label: "Appearance", icon: Palette },
      { id: "security", label: "Security and sessions", icon: LockKeyhole },
    ],
  },
  {
    label: "Administration",
    items: [{ id: "activity", label: "Activity log", icon: ShieldCheck }],
  },
];

function mapInitialSection(section?: string): SettingsSection {
  if (!section) return "general";
  if (section === "Organization" || section === "general") return "general";
  if (section === "Account" || section === "profile") return "profile";
  if (section === "Members" || section === "team") return "team";
  if (section === "Sessions" || section === "security") return "security";
  if (section === "Activity" || section === "activity") return "activity";
  if (section === "business" || section === "subscription" || section === "appearance") return section;
  return "general";
}

export function SettingsWorkspace({
  onToast,
  onSessionExpired,
  onOpenBilling,
  initialSection = "general",
  themePreference = "system",
  onThemePreferenceChange,
}: {
  onToast: (message: string) => void;
  onSessionExpired: () => void;
  onOpenBilling?: () => void;
  initialSection?: string;
  themePreference?: ThemePreference;
  onThemePreferenceChange?: (preference: ThemePreference) => void;
}) {
  const [section, setSection] = useState<SettingsSection>(() => mapInitialSection(initialSection));
  useEffect(() => {
    setSection(mapInitialSection(initialSection));
  }, [initialSection]);

  const [members, setMembers] = useState<Member[]>([]);
  const [organizationName, setOrganizationName] = useState(appConfig.organization.name);
  const [timezone, setTimezone] = useState("UTC");
  const [industry, setIndustry] = useState("");
  const [description, setDescription] = useState("");
  const [locale, setLocale] = useState("en-US");
  const [currency, setCurrency] = useState("USD");
  const [goals, setGoals] = useState<string[]>([]);
  const [onboardingCompleted, setOnboardingCompleted] = useState(true);
  const [savedSnapshot, setSavedSnapshot] = useState("");
  const [administration, setAdministration] = useState<Awaited<ReturnType<typeof loadWorkspaceAdministration>> | null>(null);
  const [industryState, setIndustryState] = useState<WorkspaceIndustry | null>(null);
  const [catalog, setCatalog] = useState<IndustryPack[]>([]);
  const [selectedPack, setSelectedPack] = useState("general-business");
  const [preview, setPreview] = useState<{ conflicts: { message: string }[]; idempotent: boolean } | null>(null);
  const [issuedToken, setIssuedToken] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [search, setSearch] = useState("");
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const [confirmAction, setConfirmAction] = useState<null | { type: "remove" | "sessions" | "leave"; member?: Member }>(null);
  const [saving, setSaving] = useState(false);

  const filtered = useMemo(
    () => members.filter((member) => `${member.name} ${member.email}`.toLowerCase().includes(search.toLowerCase())),
    [members, search],
  );

  const currentSnapshot = useMemo(
    () => JSON.stringify({ organizationName, timezone, industry, description, locale, currency }),
    [organizationName, timezone, industry, description, locale, currency],
  );
  const dirty = Boolean(savedSnapshot) && currentSnapshot !== savedSnapshot;

  const refresh = useCallback(
    () =>
      Promise.allSettled([loadTeam(), loadInvitations()]).then(([team, invitations]) => {
        const people: Member[] =
          team.status === "fulfilled"
            ? team.value.map((member) => ({
                id: member.membership_id,
                name: member.full_name,
                email: member.email,
                initials: member.full_name.slice(0, 2).toUpperCase(),
                role: member.role === "admin" ? "Admin" : "Staff",
                status: "Active",
                self: member.email === appConfig.user.email,
              }))
            : [];
        const pending: Member[] =
          invitations.status === "fulfilled"
            ? invitations.value
                .filter((item) => !item.accepted_at && !item.revoked_at)
                .map((item) => ({
                  id: item.id,
                  name: item.email,
                  email: item.email,
                  initials: item.email.slice(0, 2).toUpperCase(),
                  role: "Staff",
                  status: "Pending",
                  pending: true,
                }))
            : [];
        if (team.status === "rejected") onToast(failureMessage(team.reason));
        if (invitations.status === "rejected") onToast(failureMessage(invitations.reason));
        setMembers([...people, ...pending]);
      }),
    [onToast],
  );

  useEffect(() => {
    refresh().catch((error: unknown) => onToast(failureMessage(error)));
    loadOnboarding()
      .then((state) => {
        const next = {
          organizationName: state.organization.name,
          timezone: state.setup.timezone || "UTC",
          industry: state.setup.industry || "",
          description: state.setup.business_description || "",
          locale: state.setup.locale || "en-US",
          currency: state.setup.default_currency || "USD",
        };
        setOrganizationName(next.organizationName);
        setTimezone(next.timezone);
        setIndustry(next.industry);
        setDescription(next.description);
        setLocale(next.locale);
        setCurrency(next.currency);
        setGoals(state.setup.goals || []);
        setOnboardingCompleted(Boolean(state.setup.completed));
        setSavedSnapshot(JSON.stringify(next));
      })
      .catch(() => undefined);
    loadWorkspaceAdministration().then(setAdministration).catch(() => undefined);
    loadWorkspaceIndustry()
      .then((state) => {
        setIndustryState(state);
        if (state.state?.pack_id) setSelectedPack(state.state.pack_id);
      })
      .catch(() => undefined);
    listIndustryCatalog()
      .then((payload) => setCatalog(payload.items))
      .catch(() => undefined);
  }, [onToast, refresh]);

  const invite = () => {
    void inviteMember(inviteEmail)
      .then((created) => {
        setIssuedToken(created.token);
        setInviteEmail("");
        onToast("Invitation created");
        return refresh();
      })
      .catch((error: unknown) => onToast(failureMessage(error)));
  };

  const confirm = () => {
    if (confirmAction?.type === "remove" && confirmAction.member && !confirmAction.member.pending) {
      void removeTeamMember(confirmAction.member.id)
        .then(() => {
          onToast("Member removed");
          return refresh();
        })
        .catch((error: unknown) => onToast(failureMessage(error)));
    } else if (confirmAction?.type === "sessions") {
      setConfirmAction(null);
      onSessionExpired();
      return;
    } else if (confirmAction?.type === "leave") {
      void leaveOrganization()
        .then(() => {
          onToast("You left the organization");
          onSessionExpired();
        })
        .catch((error: unknown) => onToast(failureMessage(error)));
    } else onToast("Choose a confirmed action.");
    setConfirmAction(null);
  };

  const saveOrganization = () => {
    setSaving(true);
    void renameOrganization(organizationName)
      .then(() =>
        saveOnboarding({
          name: organizationName,
          timezone,
          industry,
          business_description: description,
          locale,
          default_currency: currency,
          ...(goals.length ? { goals } : {}),
          ...(onboardingCompleted ? {} : { completed: false }),
        }),
      )
      .then(() => {
        setSavedSnapshot(currentSnapshot);
        onToast("Workspace settings saved");
      })
      .catch((error: unknown) => onToast(failureMessage(error)))
      .finally(() => setSaving(false));
  };

  const industryLabel =
    catalog.find((pack) => pack.id === industryState?.state?.pack_id)?.name ||
    industryState?.state?.pack_id ||
    "Not applied";

  return (
    <main className="module-main settings-main">
      <div className="module-heading">
        <div>
          <div className="eyebrow">
            <span className="live-dot" /> Workspace administration
          </div>
          <h1>Settings</h1>
          <p>Workspace preferences, personal account controls, and administrative records.</p>
        </div>
        {dirty ? <Badge tone="amber">Unsaved changes</Badge> : <Badge tone="purple"><ShieldCheck size={13} /> Settings</Badge>}
      </div>

      <div className="settings-layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {NAV_GROUPS.map((group) => (
            <div className="settings-nav-group" key={group.label}>
              <span className="settings-nav-label">{group.label}</span>
              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <button key={item.id} className={section === item.id ? "active" : ""} onClick={() => setSection(item.id)}>
                    <Icon size={15} />
                    {item.label}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="settings-content">
          {section === "general" ? (
            <>
              <SettingsHeading title="General" copy="Workspace identity and regional defaults used across CRM, analytics, and communications." />
              <section className="settings-card">
                <div className="settings-card-body form-stack">
                  <label className="field">
                    <span>Organization name</span>
                    <input value={organizationName} onChange={(event) => setOrganizationName(event.target.value)} />
                  </label>
                  <label className="field">
                    <span>Industry label</span>
                    <input value={industry} onChange={(event) => setIndustry(event.target.value)} placeholder="Professional services" />
                    <small>Shown in workspace guidance. Industry packs are managed separately.</small>
                  </label>
                  <label className="field">
                    <span>Business description</span>
                    <textarea value={description} onChange={(event) => setDescription(event.target.value)} rows={3} />
                  </label>
                  <div className="field-row">
                    <label className="field">
                      <span>Time zone</span>
                      <select value={timezone} onChange={(event) => setTimezone(event.target.value)}>
                        {!TIMEZONES.includes(timezone) ? <option value={timezone}>{timezone}</option> : null}
                        {TIMEZONES.map((zone) => (
                          <option key={zone} value={zone}>
                            {zone.replaceAll("_", " ")}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="field">
                      <span>Locale</span>
                      <select value={locale} onChange={(event) => setLocale(event.target.value)} aria-label="Locale">
                        {!LOCALES.some((item) => item.value === locale) ? <option value={locale}>{locale}</option> : null}
                        {LOCALES.map((item) => (
                          <option key={item.value} value={item.value}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="field">
                      <span>Default currency</span>
                      <select value={currency} onChange={(event) => setCurrency(event.target.value)} aria-label="Default currency">
                        {!CURRENCIES.includes(currency) ? <option value={currency}>{currency}</option> : null}
                        {CURRENCIES.map((code) => (
                          <option key={code} value={code}>
                            {code}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                </div>
                <div className="settings-card-footer">
                  <Button variant="primary" disabled={saving || !dirty} onClick={saveOrganization}>
                    <Check size={14} /> {saving ? "Saving…" : "Save changes"}
                  </Button>
                </div>
              </section>
            </>
          ) : null}

          {section === "business" ? (
            <>
              <SettingsHeading
                title="Business configuration"
                copy="Apply an industry pack for CRM stages, checklist defaults, and operating guidance."
              />
              <section className="settings-card">
                <div className="settings-card-title">
                  <BriefcaseBusiness size={17} />
                  <div>
                    <strong>Industry pack</strong>
                    <p>
                      Current pack: <strong>{industryLabel}</strong>
                      {industryState?.state?.pack_version ? ` (${industryState.state.pack_version})` : ""}. Applying a pack
                      updates defaults without overwriting customized pipelines.
                    </p>
                  </div>
                </div>
                <div className="settings-card-body form-stack">
                  <label className="field">
                    <span>Available packs</span>
                    <select value={selectedPack} onChange={(event) => setSelectedPack(event.target.value)}>
                      {catalog.map((pack) => (
                        <option key={pack.id} value={pack.id}>
                          {pack.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {(industryState?.pack.onboarding_checklist ?? []).length ? (
                    <ul className="plain-list">
                      {(industryState?.pack.onboarding_checklist ?? []).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  ) : null}
                </div>
                <div className="settings-card-footer">
                  <Button
                    onClick={() => {
                      void previewIndustryPack(selectedPack)
                        .then((next) => {
                          setPreview(next);
                          onToast(next.conflicts.length ? "Conflicts detected" : "Preview ready");
                        })
                        .catch((error: unknown) => onToast(failureMessage(error)));
                    }}
                  >
                    Preview changes
                  </Button>
                  <Button
                    variant="primary"
                    onClick={() => {
                      void applyIndustryPack(selectedPack)
                        .then((next) => {
                          setIndustryState(next);
                          onToast("Industry configuration applied");
                        })
                        .catch((error: unknown) => onToast(failureMessage(error)));
                    }}
                  >
                    Apply pack
                  </Button>
                </div>
                {preview?.conflicts.length ? (
                  <p className="detail-copy">{preview.conflicts.map((item) => item.message).join(" ")}</p>
                ) : null}
              </section>
            </>
          ) : null}

          {section === "subscription" ? (
            <>
              <SettingsHeading title="Subscription" copy="Plan entitlement summary for this workspace. Checkout and portal actions live in Billing." />
              <section className="settings-card">
                <div className="settings-card-title">
                  <CreditCard size={17} />
                  <div>
                    <strong>Current entitlement</strong>
                    <p>
                      Plan: <strong>{administration?.subscription.entitled_plan_code || "Unavailable"}</strong>. Workspace
                      deletion is not available from Settings.
                    </p>
                  </div>
                </div>
                <ul className="plain-list">
                  {administration?.restrictions.length ? (
                    administration.restrictions.map((item) => <li key={item}>{item}</li>)
                  ) : (
                    <li>No entitlement restrictions are currently recorded.</li>
                  )}
                </ul>
                <div className="settings-card-footer">
                  <Button onClick={() => onOpenBilling?.()}>Open Billing</Button>
                </div>
              </section>
              <section className="settings-card danger-zone">
                <div>
                  <strong>Leave organization</strong>
                  <p>The last administrator must appoint another administrator before leaving.</p>
                </div>
                <Button variant="danger" onClick={() => setConfirmAction({ type: "leave" })}>
                  Leave organization
                </Button>
              </section>
            </>
          ) : null}

          {section === "profile" ? (
            <>
              <SettingsHeading title="Profile" copy="Signed-in identity for this browser session." />
              <section className="settings-card">
                <div className="settings-card-body">
                  <div className="profile-edit">
                    <Avatar initials={appConfig.user.initials} tone="blue" />
                    <div>
                      <strong>{appConfig.user.name}</strong>
                      <small>Signed-in account · email verification is required for workspace creation</small>
                    </div>
                  </div>
                  <div className="field-row">
                    <label className="field">
                      <span>Full name</span>
                      <input value={appConfig.user.name} disabled />
                    </label>
                    <label className="field">
                      <span>Email</span>
                      <input value={appConfig.user.email} disabled />
                    </label>
                  </div>
                </div>
              </section>
            </>
          ) : null}

          {section === "appearance" ? (
            <>
              <SettingsHeading title="Appearance" copy="Choose light, dark, or match the system preference for this browser." />
              <section className="settings-card">
                <div className="appearance-options theme-options">
                  <button type="button" className={themePreference === "system" ? "active" : ""} onClick={() => onThemePreferenceChange?.("system")}>
                    <Monitor size={17} /> System
                  </button>
                  <button type="button" className={themePreference === "light" ? "active" : ""} onClick={() => onThemePreferenceChange?.("light")}>
                    <Sun size={17} /> Light
                  </button>
                  <button type="button" className={themePreference === "dark" ? "active" : ""} onClick={() => onThemePreferenceChange?.("dark")}>
                    <Moon size={17} /> Dark
                  </button>
                </div>
              </section>
            </>
          ) : null}

          {section === "security" ? (
            <>
              <SettingsHeading title="Security and sessions" copy="Password changes sign other browsers out. Ending the session signs out this browser only." />
              <section className="settings-card">
                <div className="settings-card-title">
                  <LockKeyhole size={17} />
                  <div>
                    <strong>Password</strong>
                    <p>The current password is required.</p>
                  </div>
                </div>
                <div className="settings-card-body form-stack">
                  <label className="field">
                    <span>Current password</span>
                    <input type="password" autoComplete="current-password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} />
                  </label>
                  <label className="field">
                    <span>New password</span>
                    <input type="password" autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} />
                  </label>
                </div>
                <div className="settings-card-footer">
                  <Button
                    variant="primary"
                    disabled={currentPassword.length < 8 || newPassword.length < 8}
                    onClick={() => {
                      void changePassword(currentPassword, newPassword)
                        .then(() => {
                          setCurrentPassword("");
                          setNewPassword("");
                          onToast("Password updated");
                        })
                        .catch((error: unknown) => onToast(failureMessage(error)));
                    }}
                  >
                    Update password
                  </Button>
                </div>
              </section>
              <section className="settings-card">
                <div className="settings-card-title">
                  <Laptop size={17} />
                  <div>
                    <strong>Current session</strong>
                    <p>Ending the session signs this browser out of the workspace.</p>
                  </div>
                </div>
                <div className="session-row">
                  <span className="session-icon">
                    <Laptop size={17} />
                  </span>
                  <span>
                    <strong>Current browser</strong>
                    <small>{appConfig.user.email}</small>
                  </span>
                  <Badge tone="green">Current</Badge>
                </div>
                <div className="settings-card-footer">
                  <Button variant="danger" onClick={() => setConfirmAction({ type: "sessions" })}>
                    End session
                  </Button>
                </div>
              </section>
            </>
          ) : null}

          {section === "team" ? (
            <>
              <div className="settings-heading-row">
                <SettingsHeading title="Team and permissions" copy="Admins can invite members and adjust supported roles." />
                <Button variant="primary" onClick={() => setInviteOpen(true)}>
                  <Plus size={15} /> Invite member
                </Button>
              </div>
              <div className="member-tools">
                <label className="module-search">
                  <Search size={15} />
                  <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search members" />
                </label>
                <Badge>{members.filter((member) => member.status === "Pending").length} pending</Badge>
              </div>
              <section className="settings-card member-list">
                {filtered.length ? (
                  filtered.map((member) => (
                    <div className="member-row" key={member.email}>
                      <Avatar initials={member.initials} tone={member.status === "Pending" ? "amber" : "blue"} />
                      <span>
                        <strong>
                          {member.name}
                          {member.self ? " (you)" : ""}
                        </strong>
                        <small>{member.email}</small>
                      </span>
                      <Badge tone={member.status === "Pending" ? "amber" : "green"}>{member.status}</Badge>
                      <select
                        aria-label={`Role for ${member.name}`}
                        value={member.role}
                        disabled={member.self || member.pending}
                        onChange={(event) => {
                          const role = event.target.value === "Admin" ? "admin" : "staff";
                          void changeMemberRole(member.id, role)
                            .then(() => refresh())
                            .catch((error: unknown) => onToast(failureMessage(error)));
                        }}
                      >
                        <option>Admin</option>
                        <option>Staff</option>
                      </select>
                      {member.self ? (
                        <Button size="icon" variant="ghost" disabled aria-label="Current member cannot be removed">
                          <LockKeyhole size={15} />
                        </Button>
                      ) : member.status === "Pending" ? (
                        <>
                          <Button
                            size="sm"
                            onClick={() => {
                              void resendInvitation(member.id)
                                .then((created) => {
                                  setIssuedToken(created.token);
                                  setInviteOpen(true);
                                  onToast("Invitation token replaced");
                                })
                                .catch((error: unknown) => onToast(failureMessage(error)));
                            }}
                          >
                            Resend
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => {
                              void revokeInvitation(member.id)
                                .then(() => {
                                  onToast("Invitation cancelled");
                                  return refresh();
                                })
                                .catch((error: unknown) => onToast(failureMessage(error)));
                            }}
                          >
                            Cancel
                          </Button>
                        </>
                      ) : (
                        <Button size="icon" variant="ghost" aria-label={`Remove ${member.name}`} onClick={() => setConfirmAction({ type: "remove", member })}>
                          <Trash2 size={15} />
                        </Button>
                      )}
                    </div>
                  ))
                ) : (
                  <div className="module-empty compact">
                    <Users size={22} />
                    <strong>No members found</strong>
                    <p>Clear the search to see organization members.</p>
                  </div>
                )}
              </section>
            </>
          ) : null}

          {section === "activity" ? (
            <>
              <SettingsHeading title="Activity log" copy="Recent workspace audit events. Tokens and credentials are never shown." />
              <section className="settings-card">
                <ul className="entitlement-list">
                  {administration?.audit.length ? (
                    administration.audit.map((item) => (
                      <li key={item.id}>
                        {item.action}
                        <small> {item.created_at}</small>
                      </li>
                    ))
                  ) : (
                    <li>{administration ? "No administrative events are recorded yet." : "Activity is not available."}</li>
                  )}
                </ul>
              </section>
            </>
          ) : null}
        </div>
      </div>

      <Modal
        open={inviteOpen}
        title="Invite member"
        description="Create a staff invitation for this organization."
        onClose={() => {
          setInviteOpen(false);
          setIssuedToken("");
        }}
      >
        <div className="dialog-body">
          <label className="field">
            <span>Email address</span>
            <input autoFocus type="email" value={inviteEmail} onChange={(event) => setInviteEmail(event.target.value)} placeholder="name@organization.example" />
          </label>
          {issuedToken ? (
            <label className="field">
              <span>Acceptance token</span>
              <input readOnly value={issuedToken} aria-label="Invitation token" />
              <small>Shown once. Email delivery follows the workspace mail settings.</small>
            </label>
          ) : null}
          <div className="permission-state">
            <Mail size={16} />
            <span>
              <strong>Staff invitation</strong>
              <small>The API records a staff invitation.</small>
            </span>
          </div>
        </div>
        <div className="dialog-footer">
          <Button
            onClick={() => {
              setInviteOpen(false);
              setIssuedToken("");
            }}
          >
            Close
          </Button>
          <Button variant="primary" disabled={!inviteEmail.includes("@")} onClick={invite}>
            Create invitation
          </Button>
        </div>
      </Modal>

      <Modal
        open={!!confirmAction}
        title={confirmAction?.type === "remove" ? "Remove member?" : confirmAction?.type === "sessions" ? "End this session?" : "Leave organization?"}
        description="Review this operation before continuing."
        onClose={() => setConfirmAction(null)}
      >
        <div className="dialog-body">
          <div className="review-callout">
            <AlertCircle size={17} />
            <span>
              <strong>This action requires confirmation</strong>
              <p>
                {confirmAction?.type === "remove"
                  ? `${confirmAction.member?.name} will lose access to this organization.`
                  : confirmAction?.type === "sessions"
                    ? "This browser will be signed out."
                    : "You will lose access to this organization. The last administrator cannot leave."}
              </p>
            </span>
          </div>
        </div>
        <div className="dialog-footer">
          <Button onClick={() => setConfirmAction(null)}>Cancel</Button>
          <Button variant="danger" onClick={confirm}>
            {confirmAction?.type === "remove" ? "Remove member" : confirmAction?.type === "sessions" ? "End session" : "Leave organization"}
          </Button>
        </div>
      </Modal>
    </main>
  );
}

function SettingsHeading({ title, copy }: { title: string; copy: string }) {
  return (
    <div className="settings-heading">
      <h2>{title}</h2>
      <p>{copy}</p>
    </div>
  );
}
