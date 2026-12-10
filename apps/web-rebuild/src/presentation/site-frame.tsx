import type { ReactNode } from "react";
import Image from "next/image";

import "./site.css";

import { publicAssetPath, showcaseEnabled } from "@/showcase/config.ts";
import { ShowcaseBanner } from "@/showcase/banner.tsx";

const links = [
  { href: "/site#product", label: "Product" },
  { href: "/site#industries", label: "Industries" },
  { href: "/demo", label: "Demo" },
  { href: "/case-study", label: "Case study" },
];

export function SiteFrame({ children }: { children: ReactNode }) {
  return (
    <div className="site">
      <header className="site-header">
        <a className="site-brand" href={publicAssetPath("/site")}>
          <span>A</span>ATLAS
        </a>
        <nav className="site-nav" aria-label="Primary">
          {links.map((link) => (
            <a key={link.href} href={publicAssetPath(link.href)}>{link.label}</a>
          ))}
          <a className="site-signin" href={publicAssetPath(showcaseEnabled() ? "/workspace" : "/login")}>
            {showcaseEnabled() ? "Demo workspace" : "Sign in"}
          </a>
        </nav>
      </header>
      <main id="main-content">
        {showcaseEnabled() ? (
          <div className="site-wrap">
            <ShowcaseBanner marketing />
          </div>
        ) : null}
        {children}
      </main>
      <footer className="site-footer">
        <p>ATLAS is an independently developed product. Demo workspaces use fictional business data. Customer messaging and billing are not enabled on this hosted site.</p>
        <nav aria-label="Footer">
          <a href={publicAssetPath("/demo")}>Demo</a>
          <a href={publicAssetPath("/case-study")}>Case study</a>
          <a href={publicAssetPath(showcaseEnabled() ? "/workspace" : "/login")}>
            {showcaseEnabled() ? "Demo workspace" : "Sign in"}
          </a>
        </nav>
      </footer>
    </div>
  );
}

export function ProductShot({
  src,
  alt,
  label,
  caption,
  priority = false,
}: {
  src: string;
  alt: string;
  label: string;
  caption: string;
  priority?: boolean;
}) {
  return (
    <figure className="site-shot">
      <div className="site-frame">
        <div className="site-frame-chrome" aria-hidden="true">
          <span>ATLAS</span>
          <span>{label}</span>
        </div>
        <Image
          src={src.startsWith("/") ? publicAssetPath(src) : src}
          alt={alt}
          width={1440}
          height={900}
          priority={priority}
        />
      </div>
      <figcaption className="site-caption">{caption}</figcaption>
    </figure>
  );
}
