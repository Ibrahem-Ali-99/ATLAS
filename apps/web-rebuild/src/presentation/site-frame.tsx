import type { ReactNode } from "react";
import Image from "next/image";

import "./site.css";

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
        <a className="site-brand" href="/site">
          <span>A</span>ATLAS
        </a>
        <nav className="site-nav" aria-label="Primary">
          {links.map((link) => (
            <a key={link.href} href={link.href}>{link.label}</a>
          ))}
          <a className="site-signin" href="/login">Sign in</a>
        </nav>
      </header>
      {children}
      <footer className="site-footer">
        <p>ATLAS is an independently developed product. Showcase workspaces are fictional. Live customer messaging and paid billing stay disabled on this site.</p>
        <nav aria-label="Footer">
          <a href="/demo">Demo</a>
          <a href="/case-study">Case study</a>
          <a href="/login">Sign in</a>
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
        <header>
          <span>ATLAS</span>
          <span>{label}</span>
        </header>
        <Image src={src} alt={alt} width={1440} height={900} priority={priority} />
      </div>
      <figcaption className="site-caption">{caption}</figcaption>
    </figure>
  );
}
