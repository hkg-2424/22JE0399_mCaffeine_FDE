import React, { useRef, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  CheckCircle2,
  Coffee,
  Eye,
  EyeOff,
  FileSearch,
  History,
  Lock,
  ShieldCheck,
  User,
  UserCheck,
  UserPlus,
} from "lucide-react";
import { toast } from "sonner";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/context/AuthContext";
import { ApiError } from "@/lib/api";

const ROLE_ACCOUNTS = [
  { username: "creator1", badge: "Creator", detail: "Upload, edit & submit own POs" },
  { username: "creator2", badge: "Creator #2", detail: "Cross-creator isolation check" },
  { username: "approver1", badge: "Approver", detail: "Approve or reject submitted POs" },
  { username: "lead1", badge: "Creator + Approver", detail: "Self-approval blocked server-side" },
  { username: "admin1", badge: "Administrator", detail: "Onboarding & employee governance" },
] as const;

export function LoginPage() {
  const { user, loading, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from || "/dashboard";
  const passwordInputRef = useRef<HTMLInputElement | null>(null);

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!loading && user) {
    const landing =
      user.is_admin && !user.is_creator && !user.is_approver ? "/admin" : "/dashboard";
    return <Navigate to={landing} replace />;
  }

  const handleSelectUsername = (selectedUsername: string) => {
    setUsername(selectedUsername);
    setError(null);
    passwordInputRef.current?.focus();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const loggedIn = await login(username.trim(), password);
      toast.success(`Welcome back, ${loggedIn.username}.`);
      const target =
        from === "/dashboard" &&
          loggedIn.is_admin &&
          !loggedIn.is_creator &&
          !loggedIn.is_approver
          ? "/admin"
          : from;
      navigate(target, { replace: true });
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : "Unable to sign in right now. Please try again.";
      setError(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="relative min-h-screen flex flex-col overflow-hidden bg-[var(--bg)] text-[var(--text)]">
      {/* Subtle ambient background accent */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-32 left-1/2 h-96 w-[44rem] -translate-x-1/2 rounded-full bg-[var(--accent-soft)] blur-3xl opacity-60"
      />

      <header className="relative z-10 flex items-center justify-between px-6 py-4 max-w-6xl w-full mx-auto">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] shadow-[var(--shadow-sm)]">
            <Coffee className="h-5 w-5" />
          </div>
          <div>
            <div className="font-display text-sm font-bold tracking-tight">
              PEP Procurement Hub
            </div>
            <div className="text-[11px] text-[var(--text-muted)]">
              PEP Brands · mCaffeine &amp; HYPHEN
            </div>
          </div>
        </div>
        <ThemeToggle compact />
      </header>

      <main className="relative z-10 flex-1 flex items-center justify-center px-4 py-6 sm:py-10">
        <div className="w-full max-w-5xl grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-center animate-enter">
          {/* Sign-in card first on mobile, right column on desktop */}
          <div className="lg:col-span-6 lg:order-2">
            <Card className="border-[var(--border)] bg-[var(--surface)]/95 backdrop-blur-sm shadow-[var(--shadow-md)]">
              <CardHeader className="pb-4 space-y-2">
                <div className="inline-flex w-fit items-center gap-1.5 rounded-full bg-[var(--accent-soft)] px-3 py-1 text-[11px] font-semibold text-[var(--primary)] dark:text-[var(--accent)]">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Server-Enforced Approval Workflow
                </div>
                <CardTitle className="text-2xl font-display font-bold tracking-tight">
                  Sign in to your workspace
                </CardTitle>
                <p className="text-sm text-[var(--text-muted)]">
                  Enter your internal credentials or select a role below to pre-fill your username.
                </p>
              </CardHeader>

              <CardContent className="space-y-5">
                {error && (
                  <div className="flex items-start gap-2.5 rounded-lg border border-rose-500/30 bg-[var(--danger-bg)] p-3 text-sm text-[var(--danger)]">
                    <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                    <span>{error}</span>
                  </div>
                )}

                <form onSubmit={handleSubmit} className="space-y-4">
                  <div>
                    <label
                      htmlFor="login-username"
                      className="block text-xs font-medium text-[var(--text-muted)] mb-1.5"
                    >
                      Username or Email
                    </label>
                    <div className="relative">
                      <User className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[var(--text-muted)]" />
                      <Input
                        id="login-username"
                        type="text"
                        value={username}
                        onChange={(e) => setUsername(e.target.value)}
                        placeholder="e.g. creator1 or approver1"
                        autoComplete="username"
                        className="pl-9 h-10"
                        required
                        autoFocus
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="login-password"
                      className="block text-xs font-medium text-[var(--text-muted)] mb-1.5"
                    >
                      Password
                    </label>
                    <div className="relative">
                      <Lock className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[var(--text-muted)]" />
                      <Input
                        id="login-password"
                        ref={passwordInputRef}
                        type={showPassword ? "text" : "password"}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="Enter your password"
                        autoComplete="current-password"
                        className="pl-9 pr-10 h-10"
                        required
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword((s) => !s)}
                        className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
                        aria-label={showPassword ? "Hide password" : "Show password"}
                      >
                        {showPassword ? (
                          <EyeOff className="h-4 w-4" />
                        ) : (
                          <Eye className="h-4 w-4" />
                        )}
                      </button>
                    </div>
                  </div>

                  <Button type="submit" className="w-full h-10 font-semibold" disabled={submitting}>
                    <Lock className="h-4 w-4" />
                    {submitting ? "Signing in..." : "Sign In"}
                  </Button>
                </form>

                <div className="pt-4 border-t border-[var(--border)] flex items-center justify-between gap-2 text-xs">
                  <span className="text-[var(--text-muted)]">Need an employee account?</span>
                  <Link
                    to="/request-access"
                    className="inline-flex items-center gap-1.5 font-semibold text-[var(--primary)] dark:text-[var(--accent)] hover:underline"
                  >
                    <UserPlus className="h-3.5 w-3.5" />
                    Request Access
                  </Link>
                </div>
              </CardContent>
            </Card>
          </div>

          {/* Context & interactive role selector */}
          <div className="lg:col-span-6 lg:order-1 space-y-5">
            <div className="space-y-3">
              <h1 className="font-display text-2xl sm:text-3xl font-bold tracking-tight leading-tight">
                Controlled Purchase Orders from PDF Upload to Finance Sign-Off
              </h1>
              <p className="text-sm text-[var(--text-muted)] leading-relaxed">
                Replace inbox attachments and manual spreadsheets with automated PO extraction,
                paise-accurate math validation, and immutable approval governance.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)]/80 p-3 space-y-1">
                <FileSearch className="h-4 w-4 text-[var(--accent)]" />
                <div className="font-semibold text-[var(--text)]">Hybrid PDF Reading</div>
                <div className="text-[var(--text-muted)] leading-snug">
                  PyMuPDF text layer + consented OCR &amp; manual fallback.
                </div>
              </div>
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)]/80 p-3 space-y-1">
                <CheckCircle2 className="h-4 w-4 text-[var(--accent)]" />
                <div className="font-semibold text-[var(--text)]">Financial Guards</div>
                <div className="text-[var(--text-muted)] leading-snug">
                  Line math within ₹1.00 and DB-level duplicate PO blocking.
                </div>
              </div>
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)]/80 p-3 space-y-1">
                <History className="h-4 w-4 text-[var(--accent)]" />
                <div className="font-semibold text-[var(--text)]">Audit &amp; RBAC</div>
                <div className="text-[var(--text-muted)] leading-snug">
                  Append-only history with strict self-approval prevention.
                </div>
              </div>
            </div>

            <Card className="bg-[var(--surface-muted)]/60 border-[var(--border)]">
              <CardContent className="p-4 space-y-2.5">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--text)]">
                    <UserCheck className="h-3.5 w-3.5 text-[var(--accent)]" />
                    Role-Based Access Control Model
                  </span>
                  <span className="text-[11px] text-[var(--text-muted)]">Click to pre-fill</span>
                </div>

                <div className="space-y-1.5">
                  {ROLE_ACCOUNTS.map((acct) => {
                    const active = username.trim().toLowerCase() === acct.username;
                    return (
                      <button
                        key={acct.username}
                        type="button"
                        onClick={() => handleSelectUsername(acct.username)}
                        className={`w-full flex items-center justify-between gap-3 rounded-lg border px-3 py-2 text-left text-xs transition-colors cursor-pointer ${
                          active
                            ? "border-[var(--accent)] bg-[var(--accent-soft)]/70 text-[var(--text)]"
                            : "border-transparent bg-[var(--surface)]/70 text-[var(--text-muted)] hover:border-[var(--border)] hover:text-[var(--text)]"
                        }`}
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="font-mono-num font-semibold text-[var(--text)]">
                            {acct.username}
                          </span>
                          <span className="truncate">— {acct.detail}</span>
                        </div>
                        <span className="shrink-0 rounded-full bg-[var(--surface-muted)] px-2 py-0.5 text-[10px] font-medium text-[var(--text)] border border-[var(--border)]">
                          {acct.badge}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </CardContent>
            </Card>
          </div>
        </div>
      </main>
    </div>
  );
}
