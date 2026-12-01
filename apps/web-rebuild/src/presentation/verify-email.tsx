"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { AlertCircle, Check, LoaderCircle, Mail, Moon, Sun } from "lucide-react";

import { ApiError } from "@/data/client";
import { verifyEmail } from "@/data/session";
import { Button } from "@/presentation/components";

export function VerifyEmail({
  theme,
  onThemeChange,
}: {
  theme: "light" | "dark";
  onThemeChange: () => void;
}) {
  const [status, setStatus] = useState<"loading" | "success" | "error">("loading");
  const [message, setMessage] = useState("");
  const verificationStarted = useRef(false);
  useEffect(() => {
    if (verificationStarted.current) return;
    verificationStarted.current = true;
    const token = new URLSearchParams(window.location.hash.slice(1)).get("token") || new URLSearchParams(window.location.search).get("token") || "";
    if (!token) {
      setStatus("error");
      setMessage("This verification link is missing its token.");
      return;
    }
    verifyEmail(token).then((result) => { setStatus("success"); setMessage(result.detail); }).catch((reason: unknown) => {
      setStatus("error");
      setMessage(reason instanceof ApiError ? reason.message : "This verification link is invalid or expired.");
    });
  }, []);
  return (
    <main className="auth-page">
      <header className="auth-header">
        <div className="auth-brand"><span>A</span><strong>ATLAS</strong></div>
        <Button size="icon" variant="ghost" aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`} onClick={onThemeChange}>{theme === "light" ? <Moon size={17} /> : <Sun size={17} />}</Button>
      </header>
      <section className="auth-card" aria-live="polite">
        <div className="auth-icon">{status === "success" ? <Check size={20} /> : <Mail size={20} />}</div>
        <h1>{status === "loading" ? "Verifying your email" : status === "success" ? "Email verified" : "Verification unavailable"}</h1>
        {status === "loading" && <p><LoaderCircle className="spinning" size={16} /> Checking the one-time verification link.</p>}
        {status === "success" && <div className="auth-notice"><Check size={15} /><span><strong>You can sign in now</strong><small>{message}</small></span></div>}
        {status === "error" && <div className="auth-error" role="alert"><AlertCircle size={15} />{message}</div>}
        {status !== "loading" && <Link href="/login"><Button variant="primary">Continue to sign in</Button></Link>}
      </section>
      <footer className="auth-footer">ATLAS</footer>
    </main>
  );
}
