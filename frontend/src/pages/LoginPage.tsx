import React, { useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  Coffee,
  Eye,
  EyeOff,
  Lock,
  ShieldCheck,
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

export function LoginPage() {
  const { user, loading, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from || "/dashboard";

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
    <div className="min-h-screen flex flex-col bg-[var(--bg)] text-[var(--text)]">
      <div className="flex items-center justify-between px-6 py-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--primary)] text-[var(--primary-fg)]">
            <Coffee className="h-4.5 w-4.5" />
          </div>
          <div>
            <div className="font-display text-sm font-bold">PEP Procurement Hub</div>
            <div className="text-[11px] text-[var(--text-muted)]">
              PEP Brands · mCaffeine &amp; HYPHEN
            </div>
          </div>
        </div>
        <ThemeToggle compact />
      </div>

      <div className="flex-1 flex items-center justify-center px-4 py-8">
        <div className="w-full max-w-md space-y-5 animate-enter">
          <Card className="shadow-[var(--shadow-md)]">
            <CardHeader className="pb-3">
              <div className="inline-flex w-fit items-center gap-1.5 rounded-full bg-[var(--accent-soft)] px-2.5 py-1 text-[11px] font-semibold text-[var(--primary)] dark:text-[var(--accent)] mb-2">
                <ShieldCheck className="h-3.5 w-3.5" />
                Server-Enforced Approval Workflow
              </div>
              <CardTitle className="text-2xl font-display font-bold">
                Sign in to your workspace
              </CardTitle>
              <p className="text-sm text-[var(--text-muted)]">
                Upload digital POs, verify line-item math, and manage Finance approvals.
              </p>
            </CardHeader>
            <CardContent>
              {error && (
                <div className="mb-4 flex items-start gap-2 rounded-lg border border-rose-500/30 bg-[var(--danger-bg)] p-3 text-sm text-[var(--danger)]">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{error}</span>
                </div>
              )}

              <form onSubmit={handleSubmit} className="space-y-4">
                <div>
                  <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">
                    Username or Email
                  </label>
                  <Input
                    type="text"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="e.g. creator1 or approver1"
                    autoComplete="username"
                    required
                    autoFocus
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-[var(--text-muted)] mb-1.5">
                    Password
                  </label>
                  <div className="relative">
                    <Input
                      type={showPassword ? "text" : "password"}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter your password"
                      autoComplete="current-password"
                      className="pr-10"
                      required
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((s) => !s)}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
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

                <Button type="submit" className="w-full h-10" disabled={submitting}>
                  <Lock className="h-4 w-4" />
                  {submitting ? "Signing in..." : "Sign In"}
                </Button>
              </form>

              <div className="mt-4 pt-4 border-t border-[var(--border)] flex items-center justify-between gap-2 text-xs">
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

          <Card className="bg-[var(--surface-muted)]/60">
            <CardContent className="p-4 text-xs text-[var(--text-muted)] space-y-1.5">
              <div className="flex items-center gap-1.5 font-semibold text-[var(--text)]">
                <UserCheck className="h-3.5 w-3.5 text-[var(--accent)]" />
                Role-Based Access Control Model
              </div>
              <div>
                <span className="font-mono-num font-semibold text-[var(--text)]">creator1</span>,{" "}
                <span className="font-mono-num font-semibold text-[var(--text)]">creator2</span> — Creator (own POs only)
              </div>
              <div>
                <span className="font-mono-num font-semibold text-[var(--text)]">approver1</span> — Finance Approver (approve / reject submitted POs)
              </div>
              <div>
                <span className="font-mono-num font-semibold text-[var(--text)]">lead1</span> — Dual Role (Creator + Approver; self-approval blocked)
              </div>
              <div>
                <span className="font-mono-num font-semibold text-[var(--text)]">admin1</span> — Administrator (employee onboarding &amp; role governance)
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
