"use client";

import { AlertTriangle, ArrowUpRight, Bot, ChevronDown, Info, MessageSquare, RefreshCw, X } from "lucide-react";
import {
  CATEGORY_LABEL,
  ENTITY_LABEL,
  SEVERITY_LABEL,
  STATE_LABEL,
  STATE_MEANING,
  describeEvent,
  detectorLabel,
  entityActions,
  evidenceNotes,
  fieldLabel,
  formatField,
  readable,
  relativeAge,
  severityTone,
  stateTone,
  thresholdText,
  visibleFields,
  type EntityAction,
} from "@/data/intelligenceModel";
import type { InsightEntity, IntelligenceDetail } from "@/data/resources";
import { Badge, Button } from "@/presentation/components";

function whenLabel(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" }) : "";
}

/** Some static or older payloads lack the server-checked entity list. Fall back without claiming availability. */
function entitiesOf(detail: IntelligenceDetail): InsightEntity[] {
  if (detail.entities?.length) return detail.entities;
  return detail.affected_entities.map((entity) => ({ ...entity, available: false, current_status: null }));
}

function actionIcon(action: EntityAction) {
  if (action.kind === "assistant") return <Bot size={13} />;
  if (action.kind === "inbox") return <MessageSquare size={13} />;
  return <ArrowUpRight size={13} />;
}

export function InsightInspector({
  detail,
  loading,
  error,
  working,
  showClose,
  onRetry,
  onTransition,
  onPrepare,
  onAct,
  onClose,
}: {
  detail: IntelligenceDetail | null;
  loading: boolean;
  error: string;
  working: string;
  showClose: boolean;
  onRetry?: () => void;
  onTransition: (action: "acknowledge" | "dismiss") => void;
  onPrepare: () => void;
  onAct: (label: string, action: EntityAction) => void;
  onClose: () => void;
}) {
  if (!detail) {
    return (
      <div className="ic-detail">
        {showClose ? (
          <div className="ic-detail-bar">
            <Button variant="ghost" size="icon" aria-label="Close finding details" onClick={onClose}>
              <X size={17} />
            </Button>
          </div>
        ) : null}
        {loading ? (
          <div className="module-loading" role="status">
            <RefreshCw size={18} className="ic-spin" /> Loading finding…
          </div>
        ) : null}
        {error ? (
          <div className="state-banner error" role="alert">
            <AlertTriangle size={16} /> {error}
            {onRetry ? (
              <Button size="sm" variant="secondary" onClick={onRetry}>
                Retry
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>
    );
  }

  const state = detail.lifecycle_state;
  const entities = entitiesOf(detail);
  const notes = evidenceNotes(detail.metrics, detail.evidence);
  const basis = detail.severity_basis;
  const rule = detail.rule;
  const busy = working !== "";
  const canReview = state === "active" || state === "acknowledged";
  const entityList = entities.filter((entity) => entity.type !== "owner");
  const owner = entities.find((entity) => entity.type === "owner");

  return (
    <div className="ic-detail" aria-busy={loading}>
      <div className="ic-detail-head">
        <div className="ic-row-top">
          <Badge tone={severityTone(detail.severity)}>{SEVERITY_LABEL[detail.severity]}</Badge>
          <Badge tone={stateTone(state)}>{STATE_LABEL[state]}</Badge>
          <span className="ic-row-kind">{detectorLabel(detail.detector_id)}</span>
          {showClose ? (
            <Button className="ic-detail-close" variant="ghost" size="icon" aria-label="Close finding details" onClick={onClose}>
              <X size={17} />
            </Button>
          ) : null}
        </div>
        <h2>{detail.title}</h2>
        <p className="ic-detail-sub">
          {CATEGORY_LABEL[detail.category]} · detected {whenLabel(detail.first_detected_at)} · last confirmed {relativeAge(detail.last_observed_at)}
          {detail.recurrence_count ? ` · recurred ${detail.recurrence_count} time${detail.recurrence_count === 1 ? "" : "s"}` : ""}
        </p>
      </div>

      {error ? (
        <div className="state-banner error" role="alert">
          <AlertTriangle size={16} /> {error}
        </div>
      ) : null}

      <section className="ic-block" aria-label="Lifecycle state">
        <p className="ic-state-line">
          <strong>{STATE_LABEL[state]}.</strong> {STATE_MEANING[state]}
          {state === "resolved" && detail.resolution_reason ? ` ${detail.resolution_reason}` : ""}
        </p>
        <div className="ic-actions">
          <Button size="sm" variant="secondary" disabled={busy || state !== "active"} onClick={() => onTransition("acknowledge")}>
            Acknowledge
          </Button>
          <Button size="sm" variant="secondary" disabled={busy || !canReview} onClick={() => onTransition("dismiss")}>
            Dismiss
          </Button>
          {detail.proposal_type && canReview ? (
            <Button size="sm" variant="secondary" disabled={busy} onClick={onPrepare}>
              Prepare follow-up draft
            </Button>
          ) : null}
        </div>
        <p className="ic-fineprint">Acknowledging or dismissing records a decision about this finding. Only detection marks a condition resolved. A draft is only a proposal: preparing one submits and creates nothing.</p>
      </section>

      <section className="ic-block">
        <h3>What was detected</h3>
        <p>{detail.description}</p>
        {rule ? (
          <>
            <h3>Why it matters</h3>
            <p>{rule.why_it_matters}</p>
          </>
        ) : null}
      </section>

      {basis ? (
        <section className="ic-block ic-severity" aria-label="Severity rationale">
          <h3>
            Why {SEVERITY_LABEL[detail.severity].toLowerCase()} severity
          </h3>
          <p>{basis.summary}</p>
          {basis.adjustments.length ? (
            <ul>
              {basis.adjustments.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          ) : null}
          <dl className="ic-facts">
            {Object.entries(basis.inputs).map(([key, value]) => (
              <div key={key}>
                <dt>{fieldLabel(key)}</dt>
                <dd>{formatField(key, value)}</dd>
              </div>
            ))}
          </dl>
          <p className="ic-fineprint">
            <strong>Escalates:</strong> {basis.escalates_when}
            <br />
            <strong>Eases:</strong> {basis.deescalates_when}
          </p>
        </section>
      ) : null}

      {rule ? (
        <section className="ic-block" aria-label="Rule and thresholds">
          <h3>Rule that fired</h3>
          <p>{rule.condition}</p>
          {rule.thresholds.length ? (
            <dl className="ic-facts">
              {rule.thresholds.map((item) => (
                <div key={item.key}>
                  <dt>{item.label}</dt>
                  <dd>
                    {thresholdText(item.value, item.unit)}
                    {item.value !== item.default ? <small> · default {thresholdText(item.default, item.unit)}</small> : null}
                  </dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="ic-fineprint">This rule has no configurable threshold.</p>
          )}
          <details className="ic-more">
            <summary>
              <ChevronDown size={13} /> Eligibility, exclusions and time
            </summary>
            <dl className="ic-facts stacked">
              <div>
                <dt>Eligible</dt>
                <dd>{rule.eligible}</dd>
              </div>
              <div>
                <dt>Excluded</dt>
                <dd>{rule.excluded}</dd>
              </div>
              <div>
                <dt>Time measured</dt>
                <dd>{rule.time_semantics}</dd>
              </div>
              <div>
                <dt>Resolves when</dt>
                <dd>{rule.resolution}</dd>
              </div>
              {rule.limitation ? (
                <div>
                  <dt>Limitation</dt>
                  <dd>{rule.limitation}</dd>
                </div>
              ) : null}
            </dl>
          </details>
        </section>
      ) : null}

      <section className="ic-block" aria-label="Affected records">
        <h3>
          Affected records <small>{detail.affected_record_count ?? entityList.length}</small>
        </h3>
        <ul className="ic-records">
          {entityList.map((entity) => {
            const actions = entityActions(entity);
            return (
              <li key={`${entity.type}-${entity.id ?? entity.label}`}>
                <div>
                  <strong>{entity.label || ENTITY_LABEL[entity.type]}</strong>
                  <small>
                    {ENTITY_LABEL[entity.type] ?? readable(entity.type)}
                    {entity.current_status && entity.current_status !== "missing" ? ` · ${readable(entity.current_status)}` : ""}
                    {!entity.available && entity.id ? " · no longer available" : ""}
                  </small>
                </div>
                <div className="ic-record-actions">
                  {actions.map((action) => (
                    <Button
                      key={`${action.kind}-${action.label}`}
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      aria-label={`${action.label}: ${entity.label}`}
                      onClick={() => onAct(entity.label, action)}
                    >
                      {actionIcon(action)} {action.label}
                    </Button>
                  ))}
                </div>
              </li>
            );
          })}
        </ul>
        {owner ? (
          <p className="ic-fineprint">
            Owner: {owner.label}
          </p>
        ) : null}
        <p className="ic-fineprint">
          Investigating opens the Assistant with that one record attached and the question drafted. It is never sent for you.
        </p>
      </section>

      <section className="ic-block" aria-label="Evidence">
        <h3>Evidence</h3>
        {notes.map((note) => (
          <p key={note.text} className={`ic-note ${note.tone}`}>
            <Info size={13} /> {note.text}
          </p>
        ))}
        <div className="ic-evidence">
          {detail.evidence.map((record, index) => (
            <article key={`${record.record_type}-${record.record_id}-${index}`}>
              <header>{readable(record.record_type)}</header>
              <dl className="ic-facts">
                {visibleFields(record.fields).map(([key, value]) => (
                  <div key={key}>
                    <dt>{fieldLabel(key)}</dt>
                    <dd>{formatField(key, value)}</dd>
                  </div>
                ))}
              </dl>
              {Array.isArray(record.fields.failed_steps) && record.fields.failed_steps.length ? (
                <ul className="ic-steps">
                  {(record.fields.failed_steps as { name?: string; error?: string }[]).map((step, stepIndex) => (
                    <li key={stepIndex}>
                      <strong>{step.name ?? "Step"}</strong> {step.error ? `· ${step.error}` : ""}
                    </li>
                  ))}
                </ul>
              ) : null}
            </article>
          ))}
        </div>
      </section>

      <section className="ic-block" aria-label="History">
        <h3>History</h3>
        <ol className="ic-history">
          {detail.lifecycle_events.map((event) => (
            <li key={event.id}>
              <span>{describeEvent(event.event_type, event.detail)}</span>
              <time dateTime={event.created_at}>{whenLabel(event.created_at)}</time>
            </li>
          ))}
        </ol>
      </section>

      <details className="ic-block ic-more">
        <summary>
          <ChevronDown size={13} /> Technical details
        </summary>
        <dl className="ic-facts stacked">
          <div>
            <dt>Finding ID</dt>
            <dd className="mono">{detail.id}</dd>
          </div>
          <div>
            <dt>Rule and version</dt>
            <dd>
              {detail.detector_id} · {detail.detector_version}
            </dd>
          </div>
          <div>
            <dt>Deduplication key</dt>
            <dd className="mono">{detail.deduplication_key}</dd>
          </div>
          {detail.currency ? (
            <div>
              <dt>Currency</dt>
              <dd>{detail.currency} (amounts are never compared across currencies)</dd>
            </div>
          ) : null}
        </dl>
      </details>
    </div>
  );
}
