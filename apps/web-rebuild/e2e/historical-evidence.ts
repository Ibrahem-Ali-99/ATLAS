import { mkdirSync } from "node:fs";
import path from "node:path";

import type { Page } from "@playwright/test";

const repoRoot = path.resolve(__dirname, "../../..");

/** Historical portfolio captures stay untouched unless an owner opts in. */
export async function captureApprovedEvidence(page: Page, repoRelativePath: string): Promise<void> {
  if (process.env.ATLAS_CAPTURE_HISTORICAL_EVIDENCE !== "1") return;
  const target = path.resolve(repoRoot, repoRelativePath);
  if (!target.startsWith(repoRoot)) return;
  mkdirSync(path.dirname(target), { recursive: true });
  await page.screenshot({ path: target, fullPage: true });
}
