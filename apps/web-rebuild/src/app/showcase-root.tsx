"use client";

import { useEffect } from "react";

import { publicAssetPath } from "@/showcase/config.ts";

/** GitHub Pages landing: send visitors to the marketing site, not an empty workspace shell. */
export function ShowcaseRootRedirect() {
  useEffect(() => {
    window.location.replace(publicAssetPath("/site"));
  }, []);
  return (
    <main className="module-loading" role="status">
      <span>Opening ATLAS showcase…</span>
    </main>
  );
}