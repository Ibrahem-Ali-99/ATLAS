import type { Metadata } from "next";

import { themeBootstrapScript } from "@/lib/theme";
import { publicAssetPath } from "@/showcase/config.ts";
import "../presentation/index.css";

export const metadata: Metadata = {
  title: "ATLAS",
  description: "ATLAS workspace",
  // Metadata URLs are not prefixed with the base path, unlike next/link.
  icons: { icon: publicAssetPath("/favicon.png") },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeBootstrapScript }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
