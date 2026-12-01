"use client";

import { useEffect, useState } from "react";

import { Register } from "@/presentation/register";

export default function RegisterPage() {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  useEffect(() => {
    const stored = localStorage.getItem("atlas-theme");
    if (stored === "dark" || stored === "light") setTheme(stored);
  }, []);
  return <Register theme={theme} onThemeChange={() => setTheme((current) => current === "light" ? "dark" : "light")} />;
}
