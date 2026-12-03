"use client";

import { useEffect, useMemo, useState, type FormEvent } from "react";
import { AlertCircle, ArrowLeft, ArrowRight, Check, LoaderCircle, Building2, Moon, Sun } from "lucide-react";

import { ApiError } from "@/data/client";
import { createOrganization, listIndustryCatalog, type IndustryPack, type NewOrganizationRequest } from "@/data/resources";
import { getSession, type Session } from "@/data/session";
import { Button } from "@/presentation/components";

const goals = [
  ["customers_sales", "Grow customers and sales"],
  ["customer_support", "Improve customer support"],
  ["repetitive_operations", "Automate repetitive operations"],
  ["business_knowledge", "Organize business knowledge"],
  ["operational_issues", "Identify operational issues"],
  ["business_performance", "Understand business performance"],
] as const;

const teamSizes = ["1-5", "6-20", "21-50", "51-200", "201+"] as const;

export function SelfServiceOnboarding({
  session,
  theme,
  onThemeChange,
  onComplete,
}: {
  session: Session;
  theme: "light" | "dark";
  onThemeChange: () => void;
  onComplete: (next: Session) => void;
}) {
  const [step, setStep] = useState(1);
  const [name, setName] = useState("");
  const [industry, setIndustry] = useState("");
  const [teamSize, setTeamSize] = useState<NewOrganizationRequest["team_size_range"]>("1-5");
  const [description, setDescription] = useState("");
  const [timezone, setTimezone] = useState(() => {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
    } catch {
      return "UTC";
    }
  });
  const [currency, setCurrency] = useState("USD");
  const [selectedGoals, setSelectedGoals] = useState<string[]>([]);
  const [packId, setPackId] = useState<"general-business" | "professional-services">("general-business");
  const [packs, setPacks] = useState<IndustryPack[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const selectedPack = packs.find((item) => item.id === packId);

  const canContinue = useMemo(() => {
    if (step === 1) return name.trim().length >= 2 && industry.trim().length >= 2;
    if (step === 2) return timezone.trim().length >= 2 && selectedGoals.length > 0;
    return true;
  }, [industry, name, selectedGoals.length, step, timezone]);

  useEffect(() => {
    listIndustryCatalog().then((payload) => setPacks(payload.items)).catch(() => setPacks([]));
  }, []);

  function toggleGoal(goal: string) {
    setSelectedGoals((current) => current.includes(goal) ? current.filter((item) => item !== goal) : [...current, goal]);
  }

  function nextStep(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (!canContinue) {
      setError(step === 1 ? "Enter your company name and industry to continue." : "Choose a timezone and at least one goal to continue.");
      return;
    }
    setStep((current) => Math.min(3, current + 1));
  }

  async function submit() {
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      await createOrganization({
        name: name.trim(),
        industry: industry.trim(),
        team_size_range: teamSize,
        timezone: timezone.trim(),
        locale: "en-US",
        default_currency: currency,
        business_description: description.trim() || undefined,
        goals: selectedGoals,
        industry_pack_id: packId,
      }, crypto.randomUUID());
      onComplete(await getSession());
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "The workspace could not be created. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <header className="auth-header">
        <div className="auth-brand"><span>A</span><strong>ATLAS</strong></div>
        <Button size="icon" variant="ghost" aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`} onClick={onThemeChange}>
          {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
        </Button>
      </header>
      <section className="auth-card onboarding-card" aria-live="polite">
        <div className="auth-icon"><Building2 size={20} /></div>
        <div className="onboarding-heading"><div><h1>Set up your workspace</h1><p>Welcome, {session.user.full_name.split(" ")[0]}. A few details will personalize your private ATLAS workspace.</p></div><span>Step {step} of 3</span></div>
        <div className="onboarding-progress" aria-label={`Onboarding step ${step} of 3`}><span style={{ width: `${(step / 3) * 100}%` }} /></div>
        {error && <div className="auth-error" role="alert"><AlertCircle size={15} />{error}</div>}
        {step === 1 && (
          <form onSubmit={nextStep}>
            <label className="field"><span>Company or workspace name</span><input autoFocus value={name} onChange={(event) => setName(event.target.value)} placeholder="Acme Operations" /></label>
            <label className="field"><span>Industry</span><input value={industry} onChange={(event) => setIndustry(event.target.value)} placeholder="Professional services" /></label>
            <label className="field"><span>Team size</span><select value={teamSize} onChange={(event) => setTeamSize(event.target.value as NewOrganizationRequest["team_size_range"])}>{teamSizes.map((size) => <option key={size} value={size}>{size} people</option>)}</select></label>
            <label className="field"><span>What does your business do? <small>Optional</small></span><textarea value={description} onChange={(event) => setDescription(event.target.value)} placeholder="A short description helps ATLAS tailor workspace context." /></label>
            <fieldset className="goal-field"><legend>Industry configuration</legend><div className="pack-grid">{(packs.length ? packs : [{ id: "general-business" as const, name: "General Business", description: "Default ATLAS workspace configuration." }, { id: "professional-services" as const, name: "Professional Services", description: "Inquiry through proposal and engagement configuration." }]).map((pack) => <label className={`pack-option ${packId === pack.id ? "active" : ""}`} key={pack.id}><input type="radio" name="industry-pack" value={pack.id} checked={packId === pack.id} onChange={() => setPackId(pack.id === "professional-services" ? "professional-services" : "general-business")} /><span><strong>{pack.name}</strong><small>{pack.description}</small></span></label>)}</div></fieldset>
            <Button variant="primary" disabled={!canContinue}>Continue <ArrowRight size={14} /></Button>
          </form>
        )}
        {step === 2 && (
          <form onSubmit={nextStep}>
            <label className="field"><span>Default timezone</span><input value={timezone} onChange={(event) => setTimezone(event.target.value)} placeholder="Africa/Cairo" /></label>
            <label className="field"><span>Default currency</span><select value={currency} onChange={(event) => setCurrency(event.target.value)}><option value="USD">USD · US dollar</option><option value="EUR">EUR · Euro</option><option value="GBP">GBP · Pound sterling</option><option value="EGP">EGP · Egyptian pound</option></select></label>
            <fieldset className="goal-field"><legend>What would you like to improve?</legend><div className="goal-grid">{goals.map(([value, label]) => <label className="checkbox-field" key={value}><input type="checkbox" checked={selectedGoals.includes(value)} onChange={() => toggleGoal(value)} /><span>{label}</span></label>)}</div></fieldset>
            <div className="onboarding-actions"><Button type="button" onClick={() => setStep(1)}><ArrowLeft size={14} /> Back</Button><Button variant="primary" disabled={!canContinue}>Review workspace <ArrowRight size={14} /></Button></div>
          </form>
        )}
        {step === 3 && (
          <div className="onboarding-review">
            <div className="onboarding-summary"><span>Workspace</span><strong>{name}</strong><small>{industry} · {teamSize} people · {timezone}</small></div>
            <div className="onboarding-summary"><span>Industry configuration</span><strong>{selectedPack?.name || packId}</strong><small>{selectedPack ? `${selectedPack.pipeline.length} pipeline stages · ${selectedPack.automation_templates.length} recommended templates · workflows stay inactive` : "General Business remains the default compatible experience."}</small></div>
            <div className="onboarding-summary"><span>Focus areas</span><strong>{selectedGoals.length} selected</strong><small>{selectedGoals.map((goal) => goals.find(([value]) => value === goal)?.[1]).join(" · ")}</small></div>
            <div className="auth-notice"><Check size={15} /><span><strong>Private workspace</strong><small>Your workspace starts on the free sandbox plan. External delivery and paid inference remain disabled.</small></span></div>
            <div className="onboarding-actions"><Button type="button" onClick={() => setStep(2)} disabled={busy}><ArrowLeft size={14} /> Back</Button><Button variant="primary" onClick={() => void submit()} disabled={busy}>{busy ? <LoaderCircle className="spinning" size={15} /> : <Check size={14} />} Create workspace</Button></div>
          </div>
        )}
      </section>
      <footer className="auth-footer">ATLAS · private workspace provisioning</footer>
    </main>
  );
}
