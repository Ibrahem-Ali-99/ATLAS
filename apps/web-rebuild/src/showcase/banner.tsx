"use client";

import { useEffect, useState } from "react";

import { DEMO_WORKSPACE_DETAILS, DEMO_WORKSPACE_PILL, demoWorkspaceHeadline } from "./demo-info.ts";
import { loadShowcaseManifest, loadShowcaseSnapshot } from "./loader.ts";
import { getShowcaseState, READ_ONLY_CODE, resetShowcaseState } from "./state.ts";
import type { ShowcaseManifest } from "./types.ts";

export function ShowcaseBanner({ marketing = false }: { marketing?: boolean }) {
  const [manifest, setManifest] = useState<ShowcaseManifest | null>(null);
  const [open, setOpen] = useState(false);
  const [refusal, setRefusal] = useState("");

  useEffect(() => {
    let timer = 0;
    const show = (event: Event) => {
      setRefusal((event as CustomEvent<string>).detail);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setRefusal(""), 6000);
    };
    window.addEventListener(READ_ONLY_CODE, show);
    return () => {
      window.removeEventListener(READ_ONLY_CODE, show);
      window.clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    void loadShowcaseManifest().then(setManifest).catch(() => setManifest(null));
  }, []);

  async function resetDemo() {
    const snapshot = await loadShowcaseSnapshot();
    resetShowcaseState(snapshot);
    window.location.reload();
  }

  const organizationName = manifest?.organization_name ?? "Summit Lane Group";
  const captured = manifest?.captured_at
    ? new Date(manifest.captured_at).toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
      })
    : "";

  return (
    <h2
      className={`showcase-banner ${marketing ? "showcase-banner-marketing" : "showcase-banner-workspace"}`}
    >
      <span className="showcase-banner-pill">{DEMO_WORKSPACE_PILL}</span>
      <span className="showcase-banner-text">{demoWorkspaceHeadline(organizationName)}</span>
      <button type="button" className="showcase-banner-link" onClick={() => setOpen((v) => !v)}>
        {open ? "Hide details" : "About this demo"}
      </button>
      {!marketing ? (
        <button type="button" className="showcase-banner-reset" onClick={() => void resetDemo()}>
          Reset demonstration
        </button>
      ) : null}
      <span role="status" className="showcase-banner-notice">{refusal}</span>
      {open ? (
        <div className="showcase-banner-detail">
          <ul>
            {DEMO_WORKSPACE_DETAILS.map((line) => (
              <li key={line}>{line}</li>
            ))}
            {captured ? <li>Demonstration snapshot refreshed {captured}.</li> : null}
          </ul>
        </div>
      ) : null}
    </h2>
  );
}

export function ShowcaseActivityLog() {
  const [items, setItems] = useState<string[]>([]);
  useEffect(() => {
    void loadShowcaseSnapshot().then((snapshot) => {
      setItems(getShowcaseState(snapshot).simulated.map((row) => row.summary).slice(-5));
    });
  }, []);
  if (!items.length) return null;
  return (
    <div className="showcase-log" aria-live="polite">
      <p className="showcase-log-title">Recent demo actions</p>
      <ul>
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}