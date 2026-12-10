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
      <p className="site-kicker">Recorded scenarios</p>
      <h2 id="showcase-scenarios-title">Start with a guided capability tour</h2>
      <p className="site-copy">
        These examples replay deterministic Summit Lane responses from the fixture. They are not
        generated on GitHub Pages. Open the workspace to explore assistant, agent, studio, and CRM
        views.
      </p>
      <ul className="showcase-scenario-list">
        {catalog.map((item) => (
          <li key={item.id}>
            <strong>{item.title}</strong>
            <span>{item.prompt}</span>
            <small>{item.kind === "navigation" ? `Workspace · ${item.module}` : `Assistant · ${item.kind}`}</small>
          </li>
        ))}
      </ul>
      {tools.length ? (
        <p className="site-copy">
          <strong>{tools.length}</strong> typed assistant business tools are registered in{" "}
          <code>app/domains/assistant/tools.py</code>. The recorded threads above exercise entity
          lookup, knowledge retrieval, comparisons, and proposal paths.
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