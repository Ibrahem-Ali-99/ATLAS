"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { AlertCircle, Check, LoaderCircle, LockKeyhole, Mail, Moon, Sun } from "lucide-react";

import { ApiError } from "@/data/client";
import { registerAccount, resendVerification } from "@/data/session";
import { Button } from "@/presentation/components";

export function Register({
  theme,
  onThemeChange,
}: {
  theme: "light" | "dark";
  onThemeChange: () => void;
}) {
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [terms, setTerms] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [submitted, setSubmitted] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (fullName.trim().length < 2 || !email.includes("@") || password.length < 12 || password !== confirmation || !terms) {
      setError("Enter your name, a valid email, a 12-character password that matches, and accept the terms.");
      return;
    }
    setLoading(true);
    try {
      await registerAccount(fullName.trim(), email.trim(), password);
      setSubmitted(true);
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Registration could not be completed.");
    } finally {
      setLoading(false);
    }
  }

  async function resend() {
    setError("");
    setLoading(true);
    try {
      await resendVerification(email.trim());
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "The verification request failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-page">
      <header className="auth-header">
        <div className="auth-brand"><span>A</span><strong>ATLAS</strong></div>
        <Button size="icon" variant="ghost" aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`} onClick={onThemeChange}>
          {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
        </Button>
      </header>
      <section className="auth-card" aria-live="polite">
        {submitted ? (
          <>
            <div className="auth-icon"><Mail size={20} /></div>
            <h1>Check your inbox</h1>
            <p>We sent a verification link if registration is available for this deployment.</p>
            <div className="auth-notice"><Check size={15} /><span><strong>Verification required</strong><small>Verify your email before signing in or creating a workspace.</small></span></div>
            <Button variant="secondary" disabled={loading} onClick={() => void resend()}>{loading ? <LoaderCircle className="spinning" size={15} /> : null} Resend verification</Button>
            {error && <div className="auth-error" role="alert"><AlertCircle size={15} />{error}</div>}
            <Link className="text-button centered" href="/login">Return to sign in</Link>
          </>
        ) : (
          <>
            <div className="auth-icon"><LockKeyhole size={20} /></div>
            <h1>Create your ATLAS account</h1>
            <p>Start a private workspace for your business.</p>
            {error && <div className="auth-error" role="alert"><AlertCircle size={15} />{error}</div>}
            <form onSubmit={(event) => void submit(event)}>
              <label className="field"><span>Full name</span><input autoFocus value={fullName} onChange={(event) => setFullName(event.target.value)} autoComplete="name" /></label>
              <label className="field"><span>Email address</span><input type="email" value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="email" /></label>
              <label className="field"><span>Password</span><input type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="new-password" placeholder="At least 12 characters" /></label>
              <label className="field"><span>Confirm password</span><input type="password" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} autoComplete="new-password" /></label>
              <label className="checkbox-field"><input type="checkbox" checked={terms} onChange={(event) => setTerms(event.target.checked)} /><span>I acknowledge the ATLAS terms for this private qualification workspace.</span></label>
              <Button variant="primary" disabled={loading}>{loading ? <LoaderCircle className="spinning" size={15} /> : null} Create account</Button>
            </form>
            <p className="auth-switch">Already have an account? <Link href="/login">Sign in</Link></p>
          </>
        )}
      </section>
      <footer className="auth-footer">ATLAS · private workspace registration</footer>
    </main>
  );
}
