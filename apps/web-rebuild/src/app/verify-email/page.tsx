"use client";

import { useEffect, useState } from "react";

import { VerifyEmail } from "@/presentation/verify-email";

export default function VerifyEmailPage() {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  useEffect(() => {
    const stored = localStorage.getItem("atlas-theme");
    if (stored === "dark" || stored === "light") setTheme(stored);
  }, []);
  return <VerifyEmail theme={theme} onThemeChange={() => setTheme((current) => current === "light" ? "dark" : "light")} />;
}
