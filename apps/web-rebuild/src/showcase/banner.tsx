"use client";

import { useEffect, useState } from "react";

import { loadShowcaseManifest, loadShowcaseSnapshot } from "./loader.ts";
import { getShowcaseState, resetShowcaseState } from "./state.ts";
import type { ShowcaseManifest } from "./types.ts";

export function ShowcaseBanner({ marketing = false }: { marketing?: boolean }) {
  const [manifest, setManifest] = useState<ShowcaseManifest | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    void loadShowcaseManifest().then(setManifest).catch(() => setManifest(null));
  }, []);

  async function resetDemo() {
    const snapshot = await loadShowcaseSnapshot();
    resetShowcaseState(snapshot);
    window.location.reload();
  }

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
      <span className="showcase-banner-pill">Recorded demo</span>
      <span className="showcase-banner-text">
        Summit Lane synthetic data{captured ? ` · ${captured}` : ""}. No live API or paid inference.
      </span>
      <button type="button" className="showcase-banner-link" onClick={() => setOpen((v) => !v)}>
        {open ? "Hide details" : "Details"}
      </button>
      {!marketing ? (
        <button type="button" className="showcase-banner-reset" onClick={() => void resetDemo()}>
          Reset demonstration
        </button>
      ) : null}
      {open ? (
        <p className="showcase-banner-detail">
          Fixtures replay deterministic HTTP responses from <code>showcase/fixtures/snapshot.json</code>.
          Simulated approvals and workflow actions update in-browser state only and are logged in the
          activity panel on workspace pages.
        </p>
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
      <p className="showcase-log-title">Recent simulated actions</p>
      <ul>
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}