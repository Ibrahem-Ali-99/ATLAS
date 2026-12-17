import { useEffect, useState } from "react";
import { Sparkles, Zap } from "lucide-react";
import { ApiError } from "@/data/client";
import { createLeadPrediction, failureMessage, getLeadPrediction, listCrmFieldDefinitions, loadCrmFieldValues, saveCrmFieldValues, type CrmFieldDefinition, type LeadPredictionResult } from "@/data/resources";
import type { CrmSection } from "@/data/crmQuery";
import { Badge, Button } from "./components";

export function LeadPrediction({ leadId }: { leadId: string }) {
  const [prediction, setPrediction] = useState<LeadPredictionResult | null>(null);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let cancelled = false;
    setPrediction(null);
    setMissing(false);
    setError("");
    getLeadPrediction(leadId)
      .then((next) => { if (!cancelled) setPrediction(next); })
      .catch((cause: unknown) => {
        if (cancelled) return;
        if (cause instanceof ApiError && cause.status === 404) setMissing(true);
        else setError(failureMessage(cause));
      });
    return () => { cancelled = true; };
  }, [leadId]);
  function generate() {
    setBusy(true);
    setError("");
    createLeadPrediction(leadId)
      .then((next) => { setPrediction(next); setMissing(false); })
      .catch((cause: unknown) => setError(failureMessage(cause)))
      .finally(() => setBusy(false));
  }
  const percent = prediction ? Math.round(Math.min(1, Math.max(0, prediction.probability)) * 100) : 0;
  return (
    <section className="drawer-section prediction-section">
      <div className="drawer-section-title"><h3>Lead prediction</h3>{prediction && <Badge tone={percent >= 75 ? "green" : "amber"}>{percent}/100</Badge>}</div>
      {prediction ? (
        <>
          <div className="score-gauge"><span style={{ width: `${percent}%` }} /></div>
          <div className="prediction-grid"><div><span>Label</span><strong>{prediction.label}</strong></div><div><span>Confidence</span><strong>{prediction.confidence == null ? "Not stored" : prediction.confidence.toFixed(2)}</strong></div><div><span>Model</span><strong>{prediction.model_version}</strong></div></div>
          <div className="prediction-note"><Sparkles size={15} /><p><strong>{prediction.explanation}</strong><small>{prediction.notice}</small></p></div>
          <Button size="sm" disabled={busy} onClick={generate}>{busy ? "Generating" : "Generate prediction"}</Button>
        </>
      ) : (
        <div className="prediction-unavailable"><Zap size={18} /><strong>{error ? "Prediction failed" : "Prediction unavailable"}</strong><p>{error || (missing ? "No prediction is stored for this lead yet." : "Loading the stored prediction.")}</p><Button size="sm" disabled={busy || (!missing && !error)} onClick={generate}>{busy ? "Generating" : "Generate prediction"}</Button></div>
      )}
    </section>
  );
}

function industryEntity(section: CrmSection): "lead" | "opportunity" | "company" | null {
  if (section === "Leads") return "lead";
  if (section === "Opportunities") return "opportunity";
  if (section === "Companies") return "company";
  return null;
}

export function IndustryFields({ section, recordId, onToast }: { section: CrmSection; recordId: string; onToast: (message: string) => void }) {
  const entity = industryEntity(section);
  const [definitions, setDefinitions] = useState<CrmFieldDefinition[]>([]);
  const [values, setValues] = useState<Record<string, unknown>>({});
  useEffect(() => {
    if (!entity) return;
    listCrmFieldDefinitions(entity).then((payload) => setDefinitions(payload.items)).catch(() => setDefinitions([]));
    loadCrmFieldValues(entity, recordId).then((payload) => setValues(payload.values)).catch(() => setValues({}));
  }, [entity, recordId]);
  if (!entity || !definitions.length) return null;
  return (
    <section className="drawer-section">
      <div className="drawer-section-title"><h3>Industry fields</h3></div>
      {definitions.map((field) => {
        const current = values[field.key];
        const text = current == null ? "" : String(current);
        return (
          <label className="field" key={field.key}>
            <span>{field.label}</span>
            {field.field_type === "select" ? (
              <select value={text} onChange={(event) => setValues((existing) => ({ ...existing, [field.key]: event.target.value }))}>
                <option value="">Not set</option>
                {field.options.map((option) => <option key={option} value={option}>{option}</option>)}
              </select>
            ) : field.field_type === "boolean" ? (
              <input type="checkbox" checked={Boolean(current)} onChange={(event) => setValues((existing) => ({ ...existing, [field.key]: event.target.checked }))} />
            ) : (
              <input type={field.field_type === "number" ? "number" : field.field_type === "date" ? "date" : "text"} value={text} onChange={(event) => setValues((existing) => ({ ...existing, [field.key]: field.field_type === "number" ? Number(event.target.value) : event.target.value }))} />
            )}
          </label>
        );
      })}
      <Button size="sm" onClick={() => { if (!entity) return; void saveCrmFieldValues(entity, recordId, values).then(() => onToast("Industry fields saved")).catch((error: unknown) => onToast(failureMessage(error))); }}>Save industry fields</Button>
    </section>
  );
}
