"use client";

import { useEffect, useState } from "react";

import { loadShowcaseSnapshot } from "./loader.ts";
type VisitorExample = {
  id: string;
  title: string;
  prompt: string;
  module: string;
  kind: "recorded" | "unsupported" | "navigation";
  response?: string;
};

export function useShowcaseCatalog() {
  const [catalog, setCatalog] = useState<VisitorExample[]>([]);
  const [tools, setTools] = useState<string[]>([]);
  useEffect(() => {
    void loadShowcaseSnapshot()
      .then((snapshot) => {
        const block = snapshot.scenarios.catalog as
          | { visitor_examples?: VisitorExample[]; business_tools?: string[] }
          | undefined;
        setCatalog(block?.visitor_examples ?? []);
        setTools(block?.business_tools ?? []);
      })
      .catch(() => {
        setCatalog([]);
        setTools([]);
      });
  }, []);
  return { catalog, tools };
}

export function ShowcaseScenarioGuide({
  onLaunchWorkspace,
}: {
  onLaunchWorkspace?: () => void;
}) {
  const { catalog, tools } = useShowcaseCatalog();
  if (!catalog.length) return null;
  return (
    <section className="showcase-scenarios" aria-labelledby="showcase-scenarios-title">
      <p className="site-kicker">Guided tour</p>
      <h2 id="showcase-scenarios-title">Start with a capability walkthrough</h2>
      <p className="site-copy">
        These prompts open the strongest Summit Lane views—assistant answers with citations, agent execution,
        automation studio, and CRM intelligence. Use <strong>About this demo</strong> in the banner for hosted-site
        limitations.
      </p>
      <ul className="showcase-scenario-list">
        {catalog.map((item) => (
          <li key={item.id}>
            <strong>{item.title}</strong>
            <span>{item.prompt}</span>
            <small>{item.kind === "navigation" ? `Workspace · ${item.module}` : `Assistant · example`}</small>
          </li>
        ))}
      </ul>
      {tools.length ? (
        <p className="site-copy">
          The assistant exposes <strong>{tools.length}</strong> typed business tools—entity lookup, knowledge
          retrieval, comparisons, follow-ups, and governed proposals.
        </p>
      ) : null}
      {onLaunchWorkspace ? (
        <button type="button" className="site-button" onClick={onLaunchWorkspace}>
          Open interactive showcase
        </button>
      ) : null}
    </section>
  );
}