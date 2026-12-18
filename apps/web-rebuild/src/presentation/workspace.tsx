"use client";

import { useEffect, useRef, useState } from "react";
import {
  Activity,
  History,
  AlertCircle,
  BadgeCheck,
  Bell,
  Blocks,
  BookOpen,
  Bot,
  ChartNoAxesCombined,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleGauge,
  Command,
  CreditCard,
  Inbox,
  LayoutDashboard,
  Lightbulb,
  LoaderCircle,
  Megaphone,
  Menu,
  Monitor,
  Moon,
  Search,
  Settings,
  Shield,
  Sun,
  Users,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";

import { searchRecords, type SearchHit } from "@/data/resources";
import { ApiError } from "@/data/client";
import { initials, loadNavCounts, type NavCounts } from "@/data/overview";
import { getSession, logout, type Session } from "@/data/session";
import { Avatar, Button, Modal } from "@/presentation/components";
import { SignIn } from "@/presentation/sign-in";
import { bindWorkspace } from "@/presentation/appConfig";
import { AgentRunsWorkspace } from "@/presentation/agentRuns";
import { ExecutionsWorkspace } from "@/presentation/executions";
import type { ExecutionEntry } from "@/data/executions";
import { confirmLeaveStudio } from "@/presentation/studioGuard";
import { AnalyticsWorkspace } from "@/presentation/analytics";
import { ApprovalsWorkspace } from "@/presentation/approvals";
import { AssistantWorkspace } from "@/presentation/assistant";
import { buildLaunch, type AssistantLaunch, type ContextAttachment, type LaunchOrigin } from "@/data/assistantContext";
import { BillingWorkspace } from "@/presentation/billing";
import { CampaignsWorkspace } from "@/presentation/campaigns";
import { CRMWorkspace, crmTargets, type CRMSection, type CrmEntry, type CrmTarget, type CrmViewState } from "@/presentation/crm";
import { InboxWorkspace } from "@/presentation/inbox";
import { IntegrationsWorkspace } from "@/presentation/integrations";
import { IntelligenceWorkspace, type IntelligenceEntry } from "@/presentation/intelligence";
import { Overview } from "@/presentation/overview";
import { KnowledgeWorkspace } from "@/presentation/knowledge";
import { MonitoringWorkspace } from "@/presentation/monitoring";
import { PlatformWorkspace } from "@/presentation/platform";
import { SettingsWorkspace } from "@/presentation/settings";
import { SelfServiceOnboarding } from "@/presentation/self-service-onboarding";
import { WorkflowsWorkspace } from "@/presentation/workflows";
import {
  applyTheme,
  DEFAULT_THEME_PREFERENCE,
  readStoredPreference,
  resolveTheme,
  type ResolvedTheme,
  type ThemePreference,
} from "@/lib/theme";
import { parseWorkspaceSearch, workspaceSearch, type WorkspaceView } from "@/data/workspaceRoute";
import {
  preferFlagshipWorkspace,
  publicAssetPath,
  showcaseEnabled,
} from "@/showcase/config.ts";
import { loadShowcaseSnapshot } from "@/showcase/loader.ts";
import { resetShowcaseState } from "@/showcase/state.ts";
import { ShowcaseActivityLog, ShowcaseBanner } from "@/showcase/banner.tsx";

type NavItem = { label: string; icon: LucideIcon; count?: "inbox" | "approvals" | "runs" };

const navigationGroups: { label: string; items: NavItem[] }[] = [
  {
    label: "Operate",
    items: [
      { label: "Overview", icon: LayoutDashboard },
      { label: "CRM", icon: Users },
      { label: "Inbox", icon: Inbox, count: "inbox" },
      { label: "Approvals", icon: BadgeCheck, count: "approvals" },
    ],
  },
  {
    label: "Intelligence",
    items: [
      { label: "Intelligence", icon: Lightbulb },
      { label: "Assistant", icon: Bot },
      { label: "Knowledge", icon: BookOpen },
      { label: "Analytics", icon: ChartNoAxesCombined },
    ],
  },
  {
    label: "Automation",
    items: [
      { label: "Workflows", icon: Workflow },
      { label: "Executions", icon: History },
      { label: "Agent Runs", icon: Activity, count: "runs" },
      { label: "Campaigns", icon: Megaphone },
    ],
  },
  {
    label: "Administration",
    items: [
      { label: "Monitoring", icon: CircleGauge },
      { label: "Integrations", icon: Blocks },
      { label: "Billing", icon: CreditCard },
      { label: "Settings", icon: Settings },
    ],
  },
];
const navigation = navigationGroups.flatMap((group) => group.items);

function navDisplayLabel(label: string): string {
  if (showcaseEnabled() && label === "Workflows") return "Automation Studio";
  return label;
}

const ORG_KEY = "atlas.rebuild.organization";
const RECORDING_SLUG = "atlas-demo";
const PREFER_FLAGSHIP_KEY = "atlas.rebuild.preferFlagship";

function preferRecordingWorkspace(): boolean {
  if (typeof window === "undefined") return false;
  if (localStorage.getItem(PREFER_FLAGSHIP_KEY) === "1") return true;
  return preferFlagshipWorkspace();
}

function flagshipMembership(
  memberships: Session["memberships"],
): Session["memberships"][number] | undefined {
  return memberships.find((item) => item.organization_slug === RECORDING_SLUG);
}

function defaultMembership(
  memberships: Session["memberships"],
  saved: string | null,
): Session["memberships"][number] | undefined {
  if (showcaseEnabled()) {
    const flagship = flagshipMembership(memberships);
    if (flagship) return flagship;
  }
  if (preferRecordingWorkspace()) {
    const flagship = flagshipMembership(memberships);
    if (flagship) return flagship;
  }
  if (saved) {
    const remembered = memberships.find((item) => item.organization_id === saved);
    if (remembered) return remembered;
  }
  return memberships[0];
}

export function Workspace() {
  const [session, setSession] = useState<Session | null>(null);
  const [ready, setReady] = useState(false);
  const [themePreference, setThemePreference] = useState<ThemePreference>(() =>
    typeof window === "undefined" ? DEFAULT_THEME_PREFERENCE : readStoredPreference(),
  );
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>(() =>
    typeof window === "undefined" ? "light" : resolveTheme(readStoredPreference()),
  );
  const [organizationId, setOrganizationId] = useState<string | null>(null);

  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const onSystemThemeChange = () => {
      if (readStoredPreference() === "system") {
        setResolvedTheme(resolveTheme("system"));
        applyTheme("system");
      }
    };
    media.addEventListener("change", onSystemThemeChange);
    if (showcaseEnabled()) {
      void loadShowcaseSnapshot().then((snapshot) => resetShowcaseState(snapshot));
    }
    getSession()
      .then((next) => {
        setSession(next);
        const saved = localStorage.getItem(ORG_KEY);
        const membership = defaultMembership(next.memberships, saved);
        if (membership) {
          localStorage.setItem(ORG_KEY, membership.organization_id);
        }
        setOrganizationId(membership?.organization_id ?? null);
      })
      .catch((error: unknown) => {
        if (!(error instanceof ApiError) || error.status !== 401) setReady(true);
      })
      .finally(() => setReady(true));
    return () => media.removeEventListener("change", onSystemThemeChange);
  }, []);

  useEffect(() => {
    applyTheme(themePreference);
    setResolvedTheme(resolveTheme(themePreference));
  }, [themePreference]);

  const cycleTheme = () => {
    setThemePreference((current) => (current === "system" ? "light" : current === "light" ? "dark" : "system"));
  };

  if (!ready) {
    return <main className="module-loading" role="status"><LoaderCircle size={20} /><span>Loading account…</span></main>;
  }
  if (!session) {
    return (
      <SignIn
        theme={resolvedTheme}
        onThemeChange={cycleTheme}
        onComplete={(next) => {
          setSession(next);
          const membership = defaultMembership(next.memberships, localStorage.getItem(ORG_KEY));
          if (membership) {
            localStorage.setItem(ORG_KEY, membership.organization_id);
          }
          setOrganizationId(membership?.organization_id ?? null);
        }}
      />
    );
  }
  if (!organizationId) {
    return (
      <SelfServiceOnboarding
        session={session}
        theme={resolvedTheme}
        onThemeChange={cycleTheme}
        onComplete={(next) => {
          setSession(next);
          const membership = defaultMembership(next.memberships, localStorage.getItem(ORG_KEY));
          if (membership) {
            localStorage.setItem(ORG_KEY, membership.organization_id);
          }
          setOrganizationId(membership?.organization_id ?? null);
        }}
      />
    );
  }
  const membership = session.memberships.find((item) => item.organization_id === organizationId) ?? session.memberships[0];
  if (!membership) {
    return <SignIn theme={resolvedTheme} onThemeChange={cycleTheme} onComplete={setSession} />;
  }
  return (
    <Shell
      session={session}
      organizationId={membership.organization_id}
      organizationName={membership.organization_name}
      theme={resolvedTheme}
      themePreference={themePreference}
      onThemeChange={cycleTheme}
      onThemePreferenceChange={setThemePreference}
      onOrganization={(id) => {
        localStorage.setItem(ORG_KEY, id);
        setOrganizationId(id);
      }}
      onSignOut={() => {
        setSession(null);
        setOrganizationId(null);
      }}
    />
  );
}

function Shell({
  session,
  organizationId,
  organizationName,
  theme,
  themePreference,
  onThemeChange,
  onThemePreferenceChange,
  onOrganization,
  onSignOut,
}: {
  session: Session;
  organizationId: string;
  organizationName: string;
  theme: ResolvedTheme;
  themePreference: ThemePreference;
  onThemeChange: () => void;
  onThemePreferenceChange: (preference: ThemePreference) => void;
  onOrganization: (id: string) => void;
  onSignOut: () => void;
}) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const bootRoute = parseWorkspaceSearch(typeof window === "undefined" ? "" : window.location.search);
  const [activeNav, setActiveNav] = useState<string>(bootRoute.view);
  const navRef = useRef<string>(bootRoute.view);
  const crmSectionRef = useRef(bootRoute.crmSection);
  navRef.current = activeNav;
  const [settingsSection, setSettingsSection] = useState<"general" | "profile">("general");
  const [profileOpen, setProfileOpen] = useState(false);
  const [orgOpen, setOrgOpen] = useState(false);
  const [counts, setCounts] = useState<NavCounts>({});
  const [crmEntry, setCrmEntry] = useState<CrmEntry>({ section: bootRoute.crmSection, target: null, nonce: 0 });
  crmSectionRef.current = crmEntry.section;
  const crmViews = useRef<Partial<Record<CRMSection, CrmViewState>>>({});
  const seenOrganization = useRef(organizationId);
  const [inboxFocus, setInboxFocus] = useState("");
  const [executionFocus, setExecutionFocus] = useState("");
  const [executionEntry, setExecutionEntry] = useState<{ nonce: number; entry: ExecutionEntry | null }>({ nonce: 0, entry: null });
  const [inboxConversation, setInboxConversation] = useState<{ id: string; nonce: number }>({ id: "", nonce: 0 });
  const [assistantConversation, setAssistantConversation] = useState<{ id: string; nonce: number }>({ id: "", nonce: 0 });
  const [searchOpen, setSearchOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [assistantPrompt, setAssistantPrompt] = useState("");
  const [assistantLaunch, setAssistantLaunch] = useState<AssistantLaunch | null>(null);
  const [knowledgeFocus, setKnowledgeFocus] = useState<{ documentId: string; chunkId: string | null; nonce: number } | null>(null);
  const launchSeq = useRef(0);
  const [intelligenceEntry, setIntelligenceEntry] = useState<IntelligenceEntry>({ nonce: 0, insightId: null, detector: null });
  const membership = session.memberships.find((item) => item.organization_id === organizationId);
  bindWorkspace({ organizationId, organizationName, userName: session.user.full_name, email: session.user.email, slug: membership?.organization_slug });
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3200);
    return () => window.clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    let cancelled = false;
    loadNavCounts(organizationId).then((next) => {
      if (!cancelled) setCounts(next);
    });
    return () => {
      cancelled = true;
    };
  }, [organizationId]);

  useEffect(() => {
    document.body.classList.toggle("mobile-nav-open", sidebarOpen);
    return () => document.body.classList.remove("mobile-nav-open");
  }, [sidebarOpen]);

  useEffect(() => {
    const route = parseWorkspaceSearch(window.location.search);
    writeRoute(route.view, route.crmSection, "replace");
    const onPop = () => {
      if (!confirmLeaveStudio()) {
        writeRoute(navRef.current, crmSectionRef.current, "push");
        return;
      }
      applyRoute(window.location.search, true);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
    // Route helpers close over the latest refs; this listener is installed once per workspace mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function workspacePath() {
    const path = window.location.pathname.replace(/\/$/, "") || "/";
    if (path.endsWith("/workspace")) return path;
    return showcaseEnabled() ? publicAssetPath("/workspace") : "/workspace";
  }

  function writeRoute(view: string, crmSection: CRMSection, mode: "push" | "replace") {
    const next = `${workspacePath()}${workspaceSearch({ view: view as WorkspaceView, crmSection })}`;
    const current = `${window.location.pathname}${window.location.search}`;
    if (next === current) return;
    window.history[mode === "push" ? "pushState" : "replaceState"]({ view, crmSection }, "", next);
  }

  function applyRoute(search: string, resetScroll: boolean) {
    const route = parseWorkspaceSearch(search);
    setActiveNav(route.view);
    if (route.view === "CRM") {
      setCrmEntry((entry) => (entry.section === route.crmSection && !entry.target ? entry : { section: route.crmSection, target: null, nonce: entry.nonce + 1 }));
    }
    if (resetScroll) document.querySelector(".workspace-viewport")?.scrollTo({ top: 0 });
  }

  function navigate(label: string, keepCrmTarget = false) {
    if (!confirmLeaveStudio()) return;
    if (label !== "Executions") {
      setExecutionFocus("");
      setExecutionEntry((current) => (current.entry ? { nonce: current.nonce, entry: null } : current));
    }
    // A plain navigation to CRM must not replay the last deep link (it would reopen that record).
    if (label === "CRM" && !keepCrmTarget) setCrmEntry((entry) => (entry.target ? { section: entry.section, target: null, nonce: entry.nonce } : entry));
    if (label !== "Assistant") setAssistantPrompt("");
    if (label !== "Knowledge") setKnowledgeFocus(null);
    setActiveNav(label);
    setSidebarOpen(false);
    setProfileOpen(false);
    setOrgOpen(false);
    setSearchOpen(false);
    writeRoute(label, crmEntry.section, "push");
    document.querySelector(".workspace-viewport")?.scrollTo({ top: 0 });
    void loadNavCounts(organizationId).then(setCounts);
  }

  /** Typed entry into the CRM: a section plus optional filters, search or record. */
  function openCrmTarget(target: CrmTarget) {
    if (!confirmLeaveStudio()) return;
    setExecutionFocus("");
    setCrmEntry((entry) => ({ section: target.section, target, nonce: entry.nonce + 1 }));
    setActiveNav("CRM");
    writeRoute("CRM", target.section, "push");
    document.querySelector(".workspace-viewport")?.scrollTo({ top: 0 });
    setSidebarOpen(false);
    setAssistantPrompt("");
    setKnowledgeFocus(null);
    void loadNavCounts(organizationId).then(setCounts);
  }

  function openExecutions(entry: ExecutionEntry) {
    setExecutionEntry((current) => ({ nonce: current.nonce + 1, entry }));
    navigate("Executions");
  }

  /** Opens the Assistant with a typed record attached. The server validates it when a question is sent. */
  function askAssistant(ref: ContextAttachment, origin: LaunchOrigin) {
    launchSeq.current += 1;
    setAssistantLaunch(buildLaunch(launchSeq.current, ref, origin));
    navigate("Assistant");
  }

  function returnFromAssistant(origin: LaunchOrigin) {
    if (origin.workspace === "Intelligence") {
      setIntelligenceEntry((entry) => ({ nonce: entry.nonce + 1, insightId: origin.recordId ?? null, detector: null }));
      navigate("Intelligence");
    } else if (origin.workspace === "CRM" && origin.section && origin.recordId) openCrmTarget(crmTargets.record(origin.section as CRMSection, origin.recordId));
    else navigate(origin.workspace);
  }

  const RECORD_SECTION: Record<string, CRMSection> = { company: "Companies", contact: "Contacts", lead: "Leads", opportunity: "Opportunities", inquiry: "Customer inquiries", task: "Tasks" };
  function openCitedRecord(recordType: string, id: string) {
    const section = RECORD_SECTION[recordType];
    if (section) openCrmTarget(crmTargets.record(section, id));
    else navigate("Inbox");
  }

  function openCitedDocument(documentId: string, chunkId?: string | null) {
    navigate("Knowledge");
    setKnowledgeFocus({ documentId, chunkId: chunkId ?? null, nonce: Date.now() });
  }

  function openCrm(section: CRMSection, query: string) {
    openCrmTarget(query.trim() ? crmTargets.search(section, query.trim()) : { section });
  }

  // A different workspace never inherits another workspace's remembered CRM views.
  useEffect(() => {
    crmViews.current = {};
    setAssistantLaunch(null);
    setAssistantPrompt("");
    setKnowledgeFocus(null);
    setIntelligenceEntry((entry) => ({ nonce: entry.nonce + 1, insightId: null, detector: null }));
    if (seenOrganization.current === organizationId) return;
    seenOrganization.current = organizationId;
    setCrmEntry((entry) => ({ section: "Companies", target: null, nonce: entry.nonce + 1 }));
    setActiveNav("Overview");
    writeRoute("Overview", "Companies", "replace");
  }, [organizationId]);

  // The narrow-screen navigation is a drawer: it takes focus, keeps it, and gives it back.
  const sidebarRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const drawer = sidebarRef.current;
    if (!sidebarOpen || !drawer) return;
    const opener = document.activeElement as HTMLElement | null;
    drawer.querySelector<HTMLElement>(".sidebar-close")?.focus();
    const trap = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const items = [...drawer.querySelectorAll<HTMLElement>("button:not(:disabled), a[href]")].filter((item) => item.offsetParent !== null);
      if (!items.length) return;
      const edge = event.shiftKey ? items[0] : items[items.length - 1];
      if (document.activeElement === edge || !drawer.contains(document.activeElement)) {
        event.preventDefault();
        (event.shiftKey ? items[items.length - 1] : items[0]).focus();
      }
    };
    window.addEventListener("keydown", trap);
    return () => {
      window.removeEventListener("keydown", trap);
      opener?.focus();
    };
  }, [sidebarOpen]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setProfileOpen(false);
        setOrgOpen(false);
        setSidebarOpen(false);
        return;
      }
      if (event.key.toLowerCase() !== "k" || !(event.metaKey || event.ctrlKey) || event.altKey) return;
      event.preventDefault();
      setSearchOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!profileOpen && !orgOpen) return;
    const close = (event: MouseEvent) => {
      if (event.target instanceof Element && event.target.closest(".org-wrap, .profile-wrap")) return;
      setProfileOpen(false);
      setOrgOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [profileOpen, orgOpen]);

  async function signOut() {
    await logout().catch(() => undefined);
    onSignOut();
  }

  return (
    <div className="app-shell">
      {sidebarOpen && <button className="mobile-backdrop" aria-label="Close navigation" onClick={() => setSidebarOpen(false)} />}
      <aside ref={sidebarRef} className={`sidebar ${collapsed ? "sidebar-collapsed" : ""} ${sidebarOpen ? "sidebar-mobile-open" : ""}`}>
        <div className="brand-row">
          <div className="brand-mark" aria-hidden="true">A</div>
          {!collapsed && <span className="brand-name">ATLAS</span>}
          <Button variant="ghost" size="icon" className="sidebar-close" aria-label="Close navigation" onClick={() => setSidebarOpen(false)}><X size={18} /></Button>
        </div>
        <div className="org-wrap">
          <button className="org-switcher" onClick={() => setOrgOpen(!orgOpen)} aria-expanded={orgOpen} aria-haspopup="menu">
            <span className="org-logo" aria-hidden="true" data-initials={initials(organizationName)} />
            {!collapsed && (
              <>
                <span className="org-copy"><strong>{organizationName}</strong><small>{membership?.role ?? "Workspace"}</small></span>
                <ChevronDown size={15} />
              </>
            )}
            <span className="sr-only">{collapsed ? `${organizationName}. ` : ""}Switch workspace</span>
          </button>
          {orgOpen && !collapsed && (
            <div className="menu org-menu">
              <p className="menu-label">Workspaces</p>
              {session.memberships.map((membership) => (
                <button key={membership.organization_id} onClick={() => { if (!confirmLeaveStudio()) return; setExecutionFocus(""); setExecutionEntry((current) => ({ nonce: current.nonce, entry: null })); onOrganization(membership.organization_id); setOrgOpen(false); }}>
                  <span className="org-logo">{initials(membership.organization_name)}</span>
                  <span>{membership.organization_name}<small>{membership.organization_id === organizationId ? "Current organization" : membership.role}</small></span>
                  {membership.organization_id === organizationId ? <Check size={15} /> : null}
                </button>
              ))}
            </div>
          )}
        </div>
        <nav className="sidebar-nav" aria-label="Primary navigation">
          {navigationGroups.map((group, groupIndex) => {
            const groupItems: NavItem[] =
              group.label === "Administration" && session.platform_operator
                ? [...group.items.slice(0, -1), { label: "Platform", icon: Shield }, group.items[group.items.length - 1]]
                : group.items;
            const headingId = `nav-group-${group.label.toLowerCase()}`;
            return (
              <div key={group.label} className="nav-group" role="group" aria-labelledby={headingId}>
                {collapsed ? (groupIndex > 0 ? <div className="nav-rule" aria-hidden="true" /> : null) : <p className="nav-section" id={headingId}>{group.label}</p>}
                {collapsed ? <span className="sr-only" id={headingId}>{group.label}</span> : null}
                {groupItems.map(({ label, icon: Icon, count }) => (
                  <button
                    key={label}
                    className={`nav-item ${activeNav === label ? "nav-item-active" : ""}`}
                    aria-current={activeNav === label ? "page" : undefined}
                    aria-label={collapsed ? navDisplayLabel(label) : undefined}
                    title={collapsed ? navDisplayLabel(label) : undefined}
                    onClick={() => navigate(label)}
                  >
                    <Icon size={16} strokeWidth={1.8} aria-hidden="true" />
                    {!collapsed && <span>{navDisplayLabel(label)}</span>}
                    {!collapsed && count && counts[count] !== undefined && <span className="nav-count">{counts[count]}</span>}
                    {collapsed && count && counts[count] ? <span className="nav-dot" aria-hidden="true" /> : null}
                  </button>
                ))}
              </div>
            );
          })}
        </nav>
        <div className="sidebar-footer">
          <button className="collapse-button" aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)}>
            <ChevronRight size={16} className={collapsed ? "" : "rotate-180"} />
            {!collapsed && <span>Collapse sidebar</span>}
          </button>
        </div>
      </aside>
      <div className="main-column">
        {showcaseEnabled() ? (
          <div className="showcase-workspace-chrome" role="region" aria-label="Showcase notice">
            <ShowcaseBanner />
            <ShowcaseActivityLog />
          </div>
        ) : null}
        {membership?.organization_lifecycle_status === "suspended" ? (
          <div className="review-callout" role="status"><AlertCircle size={17} /><span><strong>This workspace is suspended</strong><p>Existing records remain visible. New work is blocked until an operator restores the workspace.</p></span></div>
        ) : null}
        <header className="topbar">
          <div className="topbar-left">
            <Button className="mobile-menu" variant="ghost" size="icon" aria-label="Open navigation" onClick={() => { setCollapsed(false); setSidebarOpen(true); }}>
              <Menu size={19} />
            </Button>
            <div className="breadcrumbs" aria-label="Breadcrumb">
              <span>{organizationName}</span>
              <ChevronRight size={13} />
              <strong>{navDisplayLabel(activeNav)}</strong>
              {activeNav === "CRM" ? <><ChevronRight size={13} /><strong>{crmEntry.section === "Customer inquiries" ? "Inquiries" : crmEntry.section === "Customer interactions" ? "Interactions" : crmEntry.section}</strong></> : null}
            </div>
          </div>
          <div className="topbar-actions">
            <button className="command-search" aria-label="Search workspace" aria-keyshortcuts="Control+K" onClick={() => setSearchOpen(true)}>
              <Search size={15} />
              <span>Search workspace</span>
              <kbd aria-hidden="true" data-key="K"><Command size={11} /> </kbd>
            </button>
            <Button
              variant="ghost"
              size="icon"
              aria-label={`Theme: ${themePreference}. Activate to change appearance.`}
              onClick={onThemeChange}
            >
              {themePreference === "system" ? <Monitor size={17} /> : theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
            </Button>
            <Button variant="ghost" size="icon" aria-label="Open approvals" className="notification-button" onClick={() => navigate("Approvals")}>
              <Bell size={17} />
              {counts.approvals ? <span /> : null}
            </Button>
            <div className="profile-wrap">
              <button className="profile-button" aria-label="Open profile menu" aria-haspopup="menu" aria-expanded={profileOpen} onClick={() => setProfileOpen(!profileOpen)}>
                <Avatar initials={initials(session.user.full_name)} tone="blue" size="sm" />
                <ChevronDown size={13} />
              </button>
              {profileOpen && (
                <div className="menu profile-menu">
                  <div className="profile-summary"><Avatar initials={initials(session.user.full_name)} tone="blue" /><span><strong>{session.user.full_name}</strong><small>{session.user.email}</small></span></div>
                  <div className="menu-separator" />
                  <button onClick={() => { setSettingsSection("profile"); navigate("Settings"); }}><Users size={16} /><span>Profile & preferences</span></button>
                  <button onClick={() => { setSettingsSection("general"); navigate("Settings"); }}><Settings size={16} /><span>Workspace settings</span></button>
                  <div className="menu-separator" />
                  <button onClick={() => void signOut()}><span>Sign out</span></button>
                </div>
              )}
            </div>
          </div>
        </header>
        <div className="workspace-viewport">
        {activeNav === "Overview" ? (
          <Overview
            key={organizationId}
            organizationId={organizationId}
            organizationName={organizationName}
            isAdmin={membership?.role === "admin"}
            onApproved={() => void loadNavCounts(organizationId).then(setCounts)}
            onOpenSetup={(section, crm) => { if (crm) openCrm(crm, ""); else navigate(section); }}
            onOpenCrm={openCrmTarget}
            onOpenRunProblems={() => openExecutions({ needsAction: true })}
            onOpenIntelligence={(target) => { setIntelligenceEntry((entry) => ({ nonce: entry.nonce + 1, insightId: target?.insightId ?? null, detector: target?.detector ?? null })); navigate("Intelligence"); }}
            onNavigate={navigate}
          />
        ) : null}
        {activeNav === "Intelligence" ? (
          <IntelligenceWorkspace
            key={organizationId}
            isAdmin={membership?.role === "admin"}
            entry={intelligenceEntry}
            onEntryConsumed={() => setIntelligenceEntry((entry) => (entry.insightId || entry.detector ? { ...entry, insightId: null, detector: null } : entry))}
            onToast={setToast}
            onAskAssistant={askAssistant}
            onOpenCrm={openCrmTarget}
            onOpenInbox={(query) => { setInboxFocus(query); navigate("Inbox"); }}
            onNavigate={navigate}
            onOpenExecution={(runId) => { setExecutionFocus(runId); navigate("Executions"); }}
          />
        ) : null}
        {activeNav === "CRM" ? <CRMWorkspace key={organizationId} organizationId={organizationId} entry={crmEntry} views={crmViews.current} onViewChange={(section, state) => { crmViews.current[section] = state; }} onSectionChange={(section) => { setCrmEntry((entry) => ({ section, target: null, nonce: entry.nonce + 1 })); writeRoute("CRM", section, "push"); }} onToast={setToast} onOpenInbox={() => navigate("Inbox")} onAskAssistant={(type, id, label, section) => askAssistant({ type, id, label }, { workspace: "CRM", description: label, section, recordId: id })} /> : null}
        {activeNav === "Inbox" ? <InboxWorkspace key={organizationId} organizationId={organizationId} onToast={setToast} onOpenCrm={openCrmTarget} onCountsChange={() => void loadNavCounts(organizationId).then(setCounts)} focusQuery={inboxFocus} focusConversation={inboxConversation} onAskAssistant={(ref) => askAssistant(ref, { workspace: "Inbox", description: ref.label })} /> : null}
        {activeNav === "Assistant" ? (
          <AssistantWorkspace
            key={organizationId}
            organizationSlug={membership?.organization_slug}
            onToast={setToast}
            initialPrompt={assistantPrompt}
            launch={assistantLaunch}
            openConversation={assistantConversation}
            onLaunchConsumed={() => setAssistantLaunch(null)}
            onOpenRecord={openCitedRecord}
            onOpenDocument={openCitedDocument}
            onOpenApprovals={() => navigate("Approvals")}
            onReturn={returnFromAssistant}
          />
        ) : null}
        {activeNav === "Knowledge" ? <KnowledgeWorkspace key={organizationId} organizationId={organizationId} onToast={setToast} focus={knowledgeFocus} /> : null}
        {activeNav === "Approvals" ? (
          <ApprovalsWorkspace
            key={organizationId}
            onToast={setToast}
            onCountsChange={() => void loadNavCounts(organizationId).then(setCounts)}
            onOpenCrm={openCrmTarget}
            onOpenConversation={(id) => { setInboxConversation((entry) => ({ id, nonce: entry.nonce + 1 })); navigate("Inbox"); }}
            onOpenAssistantConversation={(id) => { setAssistantConversation((entry) => ({ id, nonce: entry.nonce + 1 })); navigate("Assistant"); }}
            onNavigate={navigate}
          />
        ) : null}
        {activeNav === "Workflows" ? <WorkflowsWorkspace key={organizationId} onToast={setToast} onOpenApprovals={() => navigate("Approvals")} onOpenCrm={openCrmTarget} /> : null}
        {activeNav === "Executions" ? <ExecutionsWorkspace key={`${organizationId}-${executionFocus}-${executionEntry.nonce}`} entry={executionEntry.entry ?? undefined} focusRunId={executionFocus || undefined} onToast={setToast} onOpenApprovals={() => navigate("Approvals")} onOpenCrm={openCrmTarget} /> : null}
        {activeNav === "Agent Runs" ? <AgentRunsWorkspace key={organizationId} onOpenExecutions={() => navigate("Executions")} onToast={setToast} onOpenApprovals={() => navigate("Approvals")} onOpenInbox={(query) => { setInboxFocus(query); navigate("Inbox"); }} /> : null}
        {activeNav === "Analytics" ? <AnalyticsWorkspace key={organizationId} onToast={setToast} onOpenCrm={openCrmTarget} onOpenExecutions={openExecutions} onOpenApprovals={() => navigate("Approvals")} /> : null}
        {activeNav === "Campaigns" ? <CampaignsWorkspace key={organizationId} onToast={setToast} /> : null}
        {activeNav === "Monitoring" ? <MonitoringWorkspace key={organizationId} onToast={setToast} onOpenExecutions={openExecutions} onOpenExecution={(runId) => { setExecutionFocus(runId); navigate("Executions"); }} onNavigate={navigate} /> : null}
        {activeNav === "Integrations" ? <IntegrationsWorkspace key={organizationId} onToast={setToast} onOpenBilling={() => navigate("Billing")} /> : null}
        {activeNav === "Billing" ? <BillingWorkspace key={organizationId} onToast={setToast} /> : null}
        {activeNav === "Platform" ? <PlatformWorkspace key={organizationId} onToast={setToast} /> : null}
        {activeNav === "Settings" ? (
          <SettingsWorkspace
            key={organizationId}
            initialSection={settingsSection}
            themePreference={themePreference}
            onThemePreferenceChange={onThemePreferenceChange}
            onToast={setToast}
            onSessionExpired={() => void signOut()}
            onOpenBilling={() => navigate("Billing")}
          />
        ) : null}
        </div>
        {toast ? <div className="toast" role="status"><CheckCircle2 size={16} />{toast}</div> : null}
        <WorkspaceSearch open={searchOpen} onClose={() => setSearchOpen(false)} onNavigate={navigate} onRecord={openCrm} />
      </div>
    </div>
  );
}

function WorkspaceSearch({ open, onClose, onNavigate, onRecord }: { open: boolean; onClose: () => void; onNavigate: (label: string) => void; onRecord: (section: CRMSection, query: string) => void }) {
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) { setQuery(""); setHits([]); setError(""); }
  }, [open]);
  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed.length < 2) { setHits([]); return; }
    const timer = window.setTimeout(() => {
      searchRecords(trimmed).then((next) => { setHits(next); setError(""); }).catch(() => setError("Record search failed."));
    }, 250);
    return () => window.clearTimeout(timer);
  }, [query]);
  const pages = navigation.filter((item) => item.label.toLowerCase().includes(query.trim().toLowerCase()));
  return <Modal open={open} title="Search workspace" description="Find a page or a company, contact, or lead." onClose={onClose}>
    <div className="dialog-body">
      <label className="field"><span>Search</span><input autoFocus value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Pages and records" aria-label="Search workspace records" /></label>
      <div className="command-results">
        {pages.map((item) => <button key={item.label} onClick={() => onNavigate(item.label)}><strong>{item.label}</strong><small>Page</small></button>)}
        {hits.map((hit) => <button key={`${hit.kind}-${hit.id}`} onClick={() => onRecord(hit.kind, hit.label)}><strong>{hit.label}</strong><small>{hit.kind}</small></button>)}
        {error ? <p className="detail-copy">{error}</p> : null}
        {query.trim().length >= 2 && !hits.length && !error ? <p className="detail-copy">No matching records.</p> : null}
      </div>
    </div>
  </Modal>;
}
