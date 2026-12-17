import { useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, ArrowLeft, Check, Clock3, PanelRight, Send, ShieldCheck, Sparkles } from "lucide-react";
import { ApiError } from "@/data/client";
import { draftWithAssistant, requestReplyApproval, sendWebchatMessage, type ThreadDetail } from "@/data/inboxData";
import { CHANNEL_LABEL, composerPlan, deliveryView, groupByDay, initialsOf, REPLY_LIMIT, STATUS_LABEL, validateReply, type ThreadMessage } from "@/data/inboxModel";
import { failureMessage, relativeTime } from "@/data/resources";
import { Avatar, Badge, Button, type Tone } from "./components";

const statusTone = (status: string): Tone => (status === "resolved" ? "green" : status === "pending" ? "amber" : "neutral");
const LONG_MESSAGE = 900;
const newId = () => (typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `m-${Math.random().toString(36).slice(2)}-${performance.now()}`);

function clock(value: string) {
  return new Date(value).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}
const fullTime = (value: string) => new Date(value).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });

function MessageItem({ message, mode, customer, onUseDraft }: { message: ThreadMessage; mode: string; customer: string; onUseDraft: (body: string) => void }) {
  const [expanded, setExpanded] = useState(false);
  const long = message.body.length > LONG_MESSAGE;
  const delivery = deliveryView(message, mode);
  const outbound = message.direction === "outbound";
  const author = outbound ? (message.sender === "draft" ? "Draft reply" : message.sender) : customer || message.sender;
  return (
    <article className={`msg ${outbound ? "out" : "in"}${message.deliveryStatus === "draft" ? " is-draft" : ""}`}>
      <div className="msg-meta"><strong>{author}</strong><time dateTime={message.createdAt} title={fullTime(message.createdAt)}>{clock(message.createdAt)}</time></div>
      <p className={`msg-body${long && !expanded ? " is-clamped" : ""}`}>{message.body}</p>
      {long ? <button type="button" className="text-button" onClick={() => setExpanded((value) => !value)}>{expanded ? "Show less" : "Show full message"}</button> : null}
      {delivery ? (
        <div className={`msg-state ${delivery.tone}`}>
          {delivery.tone === "danger" ? <AlertCircle size={12} aria-hidden="true" /> : delivery.tone === "warning" ? null : <Check size={12} aria-hidden="true" />}
          <span>{delivery.label}</span>{delivery.detail ? <small>· {delivery.detail}</small> : null}
          {message.deliveryStatus === "draft" ? <button type="button" className="text-button" onClick={() => onUseDraft(message.body)}>Use as reply</button> : null}
        </div>
      ) : null}
    </article>
  );
}

export function ThreadView({
  thread,
  loading,
  error,
  onRetry,
  customerName,
  onBack,
  onShowContext,
  onUseDraft,
}: {
  thread: ThreadDetail | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  customerName: string;
  onBack: () => void;
  onShowContext: () => void;
  onUseDraft: (body: string) => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const groups = useMemo(() => (thread ? groupByDay(thread.messages) : []), [thread]);
  const lastId = thread?.messages[thread.messages.length - 1]?.id;
  // Land on the newest message whenever a conversation opens or a new message arrives.
  useEffect(() => {
    const node = scroller.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [thread?.id, lastId, thread?.pending_replies.length]);

  const name = thread?.customer.name ?? customerName;
  return (
    <>
      <header className="thread-head">
        <Button className="thread-back" size="icon" variant="ghost" aria-label="Back to conversations" onClick={onBack}><ArrowLeft size={17} /></Button>
        <Avatar initials={initialsOf(name)} tone="blue" />
        <div className="thread-title">
          <h2>{thread?.subject ?? "Loading conversation…"}</h2>
          <p>{[name, thread?.customer.company_name, thread ? CHANNEL_LABEL[thread.channel] : null].filter(Boolean).join(" · ")}</p>
        </div>
        {thread ? <Badge tone={statusTone(thread.status)}>{STATUS_LABEL[thread.status]}</Badge> : null}
        {thread?.archived_at ? <Badge tone="neutral">Archived</Badge> : null}
        <Button className="context-toggle" size="icon" variant="ghost" aria-label="Show customer context" onClick={onShowContext}><PanelRight size={17} /></Button>
      </header>
      <div className="thread-scroll" ref={scroller} tabIndex={0} aria-label="Messages" role="log" aria-busy={loading}>
        {error ? (
          <div className="inbox-state" role="alert"><AlertCircle size={22} /><strong>This conversation could not be loaded</strong><p>{error}</p><Button size="sm" onClick={onRetry}>Try again</Button></div>
        ) : !thread ? (
          <div className="inbox-skeleton" role="status" aria-label="Loading messages"><i /><i /><i /></div>
        ) : (
          <>
            {thread.whatsapp_service_window && !thread.whatsapp_service_window.open ? <div className="inbox-banner" role="note"><Clock3 size={14} aria-hidden="true" /> The 24-hour WhatsApp service window is closed, so free-form replies are unavailable.</div> : null}
            {groups.length === 0 && thread.pending_replies.length === 0 ? <div className="inbox-state"><strong>No messages yet</strong><p>This conversation has no stored messages.</p></div> : null}
            {groups.map((group) => (
              <div key={group.key}>
                <div className="day-sep"><span>{group.label}</span></div>
                {group.messages.map((message) => <MessageItem key={message.id} message={message} mode={thread.delivery_mode} customer={thread.customer.name ?? ""} onUseDraft={onUseDraft} />)}
              </div>
            ))}
            {thread.pending_replies.map((reply) => (
              <article className="msg out is-pending" key={reply.approval_id}>
                <div className="msg-meta"><strong>{reply.requested_by ?? "Staff"}</strong><time dateTime={reply.requested_at} title={fullTime(reply.requested_at)}>{relativeTime(reply.requested_at)}</time></div>
                <p className="msg-body">{reply.body}</p>
                <div className="msg-state warning"><ShieldCheck size={12} aria-hidden="true" /><span>Awaiting administrator approval</span><small>· not sent to {reply.recipient}</small></div>
              </article>
            ))}
          </>
        )}
      </div>
    </>
  );
}

export function Composer({
  thread,
  initial,
  externalText,
  onTextChange,
  onSent,
  onLinkContact,
  onRecordIntake,
  onToast,
}: {
  thread: ThreadDetail;
  initial: string;
  externalText: { value: string; nonce: number } | null;
  onTextChange: (value: string) => void;
  onSent: (message: string) => void;
  onLinkContact: () => void;
  onRecordIntake: () => void;
  onToast: (message: string) => void;
}) {
  const [text, setText] = useState(initial);
  const [submitting, setSubmitting] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [error, setError] = useState("");
  const inFlight = useRef(false);
  const [clientId, setClientId] = useState(newId);
  const appliedNonce = useRef(externalText?.nonce ?? 0);

  useEffect(() => {
    if (externalText && externalText.nonce !== appliedNonce.current) {
      appliedNonce.current = externalText.nonce;
      setText(externalText.value);
      onTextChange(externalText.value);
    }
  }, [externalText, onTextChange]);

  const plan = composerPlan({
    channel: thread.channel,
    archived: Boolean(thread.archived_at),
    contactId: thread.contact_id,
    leadId: thread.lead_id,
    inquiryId: thread.customer.inquiry_id,
    replyRecipient: thread.reply_recipient,
    replyUnavailable: thread.reply_unavailable,
    deliveryMode: thread.delivery_mode,
  });
  const invalid = validateReply(text);
  const canSend = plan.kind !== "blocked" && !invalid && !submitting;
  const recipient = thread.channel === "webchat" ? "the website visitor" : thread.reply_recipient;

  const change = (value: string) => { setText(value); setError(""); onTextChange(value); };

  async function submit() {
    if (inFlight.current || !canSend) return;
    inFlight.current = true;
    setSubmitting(true);
    setError("");
    const body = text.trim();
    try {
      if (plan.kind === "direct") {
        await sendWebchatMessage(thread.id, body, clientId);
        setClientId(newId());
        onSent("Reply delivered in website chat.");
      } else {
        const result = await requestReplyApproval(thread.id, { recipient: thread.reply_recipient as string, subject: thread.subject, body });
        onSent(result.duplicate ? "This exact reply is already awaiting approval. Nothing new was created." : "Approval requested. An administrator must approve it before anything is sent.");
      }
      setText("");
      onTextChange("");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : failureMessage(caught));
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  async function draft() {
    setDrafting(true);
    setError("");
    try {
      const result = await draftWithAssistant(thread.id);
      change(result.body);
      onToast("Draft inserted. Review it before requesting approval.");
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : failureMessage(caught));
    } finally {
      setDrafting(false);
    }
  }

  const blockerAction = (code: string) => (code === "contact" ? <button type="button" className="crm-inline-link" onClick={onLinkContact}>Link contact</button> : code === "lead" || code === "inquiry" ? (thread.contact_id ? <button type="button" className="crm-inline-link" onClick={onRecordIntake}>{code === "lead" ? "Record as lead" : "Record inquiry"}</button> : null) : null);

  return (
    <form className="composer2" onSubmit={(event) => { event.preventDefault(); void submit(); }} aria-label="Reply">
      <div className="composer-to"><span>To</span><strong>{recipient ?? "No verified recipient"}</strong><small>via {CHANNEL_LABEL[thread.channel]}</small></div>
      <textarea
        value={text}
        onChange={(event) => change(event.target.value)}
        onKeyDown={(event) => { if ((event.ctrlKey || event.metaKey) && event.key === "Enter") { event.preventDefault(); void submit(); } }}
        placeholder={thread.archived_at ? "Restore this conversation to reply" : "Write a reply"}
        aria-label="Reply message"
        aria-invalid={error ? true : undefined}
        disabled={Boolean(thread.archived_at) || submitting}
        rows={3}
      />
      {plan.blockers.length ? (
        <ul className="composer-blockers" aria-label="Before you can send">
          {plan.blockers.map((blocker) => <li key={blocker.code}>{blocker.text} {blockerAction(blocker.code)}</li>)}
        </ul>
      ) : <p className="composer-explain"><ShieldCheck size={13} aria-hidden="true" /> {plan.explain}</p>}
      {error ? <div className="auth-error" role="alert"><AlertCircle size={15} />{error}</div> : null}
      <div className="composer-bar">
        <Button type="button" size="sm" variant="ghost" disabled={drafting || submitting || Boolean(text.trim()) || Boolean(thread.archived_at)} title={text.trim() ? "Clear the message to generate a new draft" : "Fills the composer from this conversation. Nothing is sent."} onClick={() => void draft()}><Sparkles size={14} /> {drafting ? "Drafting…" : "Draft with assistant"}</Button>
        <span className={text.length > REPLY_LIMIT ? "composer-count over" : "composer-count"}>{text.length.toLocaleString("en-US")} / {REPLY_LIMIT.toLocaleString("en-US")}</span>
        <Button type="submit" variant="primary" disabled={!canSend}><Send size={14} /> {submitting ? (plan.kind === "direct" ? "Sending…" : "Requesting…") : plan.action}</Button>
      </div>
    </form>
  );
}
