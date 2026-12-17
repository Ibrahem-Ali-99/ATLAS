/** What each recorded diagnostic is allowed to claim. Absence of data is never shown as health. */

export type Signal = { label: string; tone: "green" | "red" | "amber" | "neutral"; detail: string };

type Worker = { kind: string; status: string; generation?: string; heartbeat_at?: string; last_error_code: string | null };

export function workerSignal(workers: Worker[], visible: boolean, recorded: boolean): Signal {
  if (recorded) return { label: "Recorded", tone: "neutral", detail: "Worker heartbeats are not live in the demonstration." };
  if (!visible) return { label: "Not shown", tone: "neutral", detail: "Worker status is visible to administrators." };
  const current = workers.filter((worker) => worker.generation !== "previous");
  if (!current.length) return { label: "No heartbeat", tone: "amber", detail: "No worker has reported. Scheduled and queued work will not run." };
  const failed = current.find((worker) => worker.status === "error");
  if (failed) return { label: "Error", tone: "red", detail: `${failed.kind}: ${failed.last_error_code ?? "no error code stored"}.` };
  const stopped = current.filter((worker) => worker.status === "stopped");
  const last = current[0].heartbeat_at ? new Date(current[0].heartbeat_at).toLocaleString() : "unknown";
  if (stopped.length === current.length) return { label: "Not reporting", tone: "amber", detail: `No recent heartbeat. Last seen ${last}.` };
  return { label: "Heartbeat current", tone: "green", detail: `Last heartbeat ${last}.` };
}

export function connectionLabel(health: string, verifiedAt?: string | null): Signal {
  if (health === "connected") {
    return { label: "Verified", tone: "green", detail: verifiedAt ? `Last successful check ${new Date(verifiedAt).toLocaleString()}.` : "A check succeeded." };
  }
  if (health === "authentication_required") return { label: "Sign-in required", tone: "red", detail: "The provider rejected the stored credentials." };
  if (health === "unavailable") return { label: "Unreachable", tone: "red", detail: "The last check could not reach the provider." };
  if (health === "failed") return { label: "Check failed", tone: "red", detail: "The last check or use of this provider failed." };
  return { label: "Configured, not verified", tone: "neutral", detail: "Settings are stored. No successful check is recorded." };
}
