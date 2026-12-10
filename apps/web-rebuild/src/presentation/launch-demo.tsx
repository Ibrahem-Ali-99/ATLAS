"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { ApiError, apiFetch, setCsrfToken } from "@/data/client";
import type { Session } from "@/data/session";
import { showcaseEnabled } from "@/showcase/config.ts";
import { loadShowcaseSnapshot } from "@/showcase/loader.ts";
import { resetShowcaseState } from "@/showcase/state.ts";

export function LaunchDemo({
  label = showcaseEnabled() ? "Open interactive showcase" : "Open the workspace",
}: {
  label?: string;
}) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function launch() {
    setPending(true);
    setError("");
    try {
      if (showcaseEnabled()) {
        const snapshot = await loadShowcaseSnapshot();
        resetShowcaseState(snapshot);
        setCsrfToken(snapshot.session.csrf_token);
        router.push("/workspace");
        return;
      }
      const started = await apiFetch<Session>("/api/v1/demo/sessions", { method: "POST" });
      setCsrfToken(started.csrf_token);
      router.push("/workspace");
    } catch (caught) {
      setPending(false);
      setError(caught instanceof ApiError ? caught.message : "The demo could not be started.");
    }
  }

  return (
    <div>
      <button type="button" className="site-button" disabled={pending} onClick={() => void launch()}>
        {pending ? "Starting…" : label}
      </button>
      {error ? <p className="site-alert" role="alert">{error}</p> : null}
    </div>
  );
}
