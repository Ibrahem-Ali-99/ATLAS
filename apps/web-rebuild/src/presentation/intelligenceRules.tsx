"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Lock, RefreshCw } from "lucide-react";
import { ApiError } from "@/data/client";
import { SEVERITIES, SEVERITY_LABEL, thresholdText } from "@/data/intelligenceModel";
import {
  failureMessage,
  loadInsightConfig,
  loadInsightDetectors,
  saveInsightConfig,
  type DetectorCoverage,
  type InsightConfig,
  type InsightConfigField,
  type InsightDetectorInfo,
} from "@/data/resources";
import { Badge, Button } from "@/presentation/components";

type Draft = Record<string, string>;

function validate(field: InsightConfigField, raw: string): string {
  if (field.choices.length) return field.choices.includes(raw) ? "" : "Choose one of the listed values.";
  if (raw.trim() === "") return "Enter a value.";
  const value = Number(raw);
  if (!Number.isFinite(value)) return "Enter a number.";
  const integer = typeof field.default === "number" && Number.isInteger(field.default);
  if (integer && !Number.isInteger(value)) return "Enter a whole number.";
  if (field.minimum !== null && value < field.minimum) return `Must be at least ${field.minimum}.`;
  if (field.maximum !== null && value > field.maximum) return `Must be at most ${field.maximum}.`;
  return "";
}

export function DetectionRules({
  isAdmin,
  coverage,
  onToast,
  onSaved,
}: {
  isAdmin: boolean;
  coverage: DetectorCoverage | null;
  onToast: (message: string) => void;
  onSaved: () => void;
}) {
  const [config, setConfig] = useState<InsightConfig | null>(null);
  const [detectors, setDetectors] = useState<InsightDetectorInfo[]>([]);
  const [draft, setDraft] = useState<Draft>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [unavailable, setUnavailable] = useState("");
  const [saving, setSaving] = useState(false);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  async function load() {
    setLoading(true);
    setError("");
    try {
      const [loadedConfig, catalog] = await Promise.all([loadInsightConfig(), loadInsightDetectors()]);
      if (!alive.current) return;
      setConfig(loadedConfig);
      setDetectors(catalog);
      setDraft(Object.fromEntries(loadedConfig.fields.map((field) => [field.key, String(field.value)])));
    } catch (caught) {
      if (!alive.current) return;
      if (caught instanceof ApiError && caught.code === "not_recorded") setUnavailable(caught.message);
      else setError(failureMessage(caught));
    } finally {
      if (alive.current) setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  const problems = useMemo(() => {
    const result: Record<string, string> = {};
    for (const field of config?.fields ?? []) {
      const message = validate(field, draft[field.key] ?? "");
      if (message) result[field.key] = message;
    }
    return result;
  }, [config, draft]);

  const changed = (config?.fields ?? []).filter((field) => draft[field.key] !== String(field.value));
  const editable = Boolean(config?.editable) && isAdmin;

  async function save() {
    if (!config || Object.keys(problems).length || !changed.length) return;
    setSaving(true);
    try {
      const body: Record<string, number | string> = {};
      for (const field of changed) body[field.key] = field.choices.length ? draft[field.key] : Number(draft[field.key]);
      const saved = await saveInsightConfig(body);
      if (!alive.current) return;
      setConfig(saved);
      setDraft(Object.fromEntries(saved.fields.map((field) => [field.key, String(field.value)])));
      onToast("Detection settings saved. They apply from the next detection run.");
      onSaved();
    } catch (caught) {
      if (alive.current) setError(failureMessage(caught));
    } finally {
      if (alive.current) setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="module-loading" role="status">
        <RefreshCw size={18} className="ic-spin" /> Loading detection rules…
      </div>
    );
  }
  if (unavailable) {
    return (
      <div className="state-banner" role="status">
        <Lock size={16} aria-hidden="true" />
        <span>
          <strong>{unavailable}</strong>
          <small>Rule definitions and thresholds were not captured, so this read-only demonstration does not show them. A running workspace lists each rule here with its conditions.</small>
        </span>
      </div>
    );
  }
  if (error && !config) {
    return (
      <div className="state-banner error" role="alert">
        <AlertTriangle size={16} /> {error}
        <Button size="sm" variant="secondary" onClick={() => void load()}>
          Retry
        </Button>
      </div>
    );
  }
  if (!config) return null;

  return (
    <div className="ic-rules">
      <section className="panel ic-settings" aria-labelledby="ic-settings-title">
        <div className="panel-header">
          <div>
            <h2 id="ic-settings-title">Thresholds</h2>
            <p>{config.effect}</p>
          </div>
          {!editable ? (
            <Badge>
              <Lock size={11} /> Read only · requires {config.required_role}
            </Badge>
          ) : null}
        </div>
        {error ? (
          <div className="state-banner error" role="alert">
            <AlertTriangle size={16} /> {error}
          </div>
        ) : null}
        <form
          className="ic-fields"
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          {config.fields.map((field) => {
            const message = problems[field.key];
            const id = `ic-field-${field.key}`;
            return (
              <div className="ic-field" key={field.key}>
                <label htmlFor={id}>
                  <strong>{field.label}</strong>
                  <small>{field.description}</small>
                </label>
                <div className="ic-field-input">
                  {field.choices.length ? (
                    <select id={id} value={draft[field.key]} disabled={!editable} onChange={(event) => setDraft({ ...draft, [field.key]: event.target.value })}>
                      {SEVERITIES.slice()
                        .reverse()
                        .map((severity) => (
                          <option key={severity} value={severity}>
                            {SEVERITY_LABEL[severity]}
                          </option>
                        ))}
                    </select>
                  ) : (
                    <input
                      id={id}
                      type="number"
                      inputMode="decimal"
                      step={Number.isInteger(field.default) ? 1 : 0.05}
                      min={field.minimum ?? undefined}
                      max={field.maximum ?? undefined}
                      value={draft[field.key]}
                      disabled={!editable}
                      aria-invalid={message ? true : undefined}
                      aria-describedby={`${id}-hint`}
                      onChange={(event) => setDraft({ ...draft, [field.key]: event.target.value })}
                    />
                  )}
                  <span className="ic-unit">{field.unit.split(" ")[0]}</span>
                </div>
                <small id={`${id}-hint`} className={message ? "ic-error" : "ic-hint"}>
                  {message ||
                    `Default ${field.default}${field.minimum !== null ? ` · allowed ${field.minimum}–${field.maximum}` : ""} · used by ${field.detectors.length === 1 ? "1 rule" : `${field.detectors.length} rules`}`}
                </small>
              </div>
            );
          })}
          {editable ? (
            <div className="ic-form-actions">
              <Button type="submit" variant="primary" disabled={saving || !changed.length || Object.keys(problems).length > 0}>
                {saving ? "Saving…" : "Save settings"}
              </Button>
              <Button type="button" variant="ghost" disabled={saving || !changed.length} onClick={() => setDraft(Object.fromEntries(config.fields.map((field) => [field.key, String(field.value)])))}>
                Discard changes
              </Button>
            </div>
          ) : (
            <p className="ic-fineprint">Only workspace administrators can change thresholds. The server enforces this regardless of what the page shows.</p>
          )}
        </form>
      </section>

      <section className="panel" aria-labelledby="ic-rules-title">
        <div className="panel-header">
          <div>
            <h2 id="ic-rules-title">Rules and coverage</h2>
            <p>
              Each rule evaluates at most {(coverage?.record_limit ?? detectors[0]?.rule.record_limit ?? 1000).toLocaleString("en-US")} records per run, most severe first. The count of records that qualify is always read in full.
            </p>
          </div>
        </div>
        <ul className="ic-rule-list">
          {detectors.map((detector) => {
            const covered = coverage?.detectors.find((item) => item.detector_id === detector.id);
            const enabled = config.detectors.find((item) => item.id === detector.id)?.enabled ?? true;
            return (
              <li key={detector.id}>
                <div className="ic-rule-head">
                  <strong>{detector.label}</strong>
                  <Badge tone={enabled ? "neutral" : "amber"}>{enabled ? "Enabled" : "Disabled"}</Badge>
                  {covered ? (
                    <span className={covered.truncated ? "ic-coverage warn" : "ic-coverage"}>
                      {covered.qualifying.toLocaleString("en-US")} qualifying now
                      {covered.truncated ? ` · first ${covered.limit.toLocaleString("en-US")} evaluated` : ""}
                    </span>
                  ) : null}
                </div>
                <p>{detector.rule.condition}</p>
                <details className="ic-more">
                  <summary>Definition</summary>
                  <dl className="ic-facts stacked">
                    <div>
                      <dt>Eligible</dt>
                      <dd>{detector.rule.eligible}</dd>
                    </div>
                    <div>
                      <dt>Excluded</dt>
                      <dd>{detector.rule.excluded}</dd>
                    </div>
                    <div>
                      <dt>Time measured</dt>
                      <dd>{detector.rule.time_semantics}</dd>
                    </div>
                    <div>
                      <dt>Evidence</dt>
                      <dd>{detector.rule.evidence}</dd>
                    </div>
                    <div>
                      <dt>Resolves when</dt>
                      <dd>{detector.rule.resolution}</dd>
                    </div>
                    <div>
                      <dt>Identity</dt>
                      <dd>{detector.rule.identity}</dd>
                    </div>
                    {detector.rule.thresholds.map((item) => (
                      <div key={item.key}>
                        <dt>{item.label}</dt>
                        <dd>{thresholdText(config.settings[item.key] ?? item.value, item.unit)}</dd>
                      </div>
                    ))}
                    {detector.rule.limitation ? (
                      <div>
                        <dt>Limitation</dt>
                        <dd>{detector.rule.limitation}</dd>
                      </div>
                    ) : null}
                  </dl>
                </details>
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}
