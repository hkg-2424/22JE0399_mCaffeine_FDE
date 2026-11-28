import React, { useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  Coffee,
  Eye,
  EyeOff,
  UserPlus,
} from "lucide-react";
import { toast } from "sonner";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";

export function RequestAccessPage() {
  const [fullName, setFullName] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [reason, setReason] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submittedRecord, setSubmittedRecord] = useState<{
    id: number;
    full_name: string;
    username: string;
    status: string;
    message: string;
  } | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password !== confirmPassword) {
      setError("Password and confirm password do not match.");
      return;
    }
    setSubmitting(true);
    try {
      const res = await api.submitAccessRequest({
        full_name: fullName.trim(),
        username: username.trim().toLowerCase(),
        password,
        confirm_password: confirmPassword,
        reason: reason.trim(),
      });
      setSubmittedRecord(res);
      setPassword("");
      setConfirmPassword("");
      toast.success("Access request submitted for Administrator approval.");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to submit access request right now. Please try again."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col bg-[var(--bg)] text-[var(--text)]">
      <div className="flex items-center justify-between px-6 py-4">
        <Link to="/login" className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--primary)] text-[var(--primary-fg)]">
            <Coffee className="h-4.5 w-4.5" />
          </div>
          <div>
            <div className="font-display text-sm font-bold">PEP Procurement Hub</div>
            <div className="text-[11px] text-[var(--text-muted)]">
              PEP Brands · Employee Onboarding
            </div>
          </div>
        </Link>
        <ThemeToggle compact />
      </div>

      <div className="flex-1 flex items-center justify-center px-4 py-8">
        <div className="w-full max-w-md space-y-5 animate-enter">
          <Link
            to="/login"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--text-muted)] hover:text-[var(--text)]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to Sign In
          </Link>

          {submittedRecord ? (
            <Card className="shadow-[var(--shadow-md)]">
              <CardHeader>
                <div className="inline-flex w-fit items-center gap-1.5 rounded-full bg-amber-500/15 px-2.5 py-1 text-[11px] font-semibold text-amber-600 dark:text-amber-400 mb-2">
                  <Clock className="h-3.5 w-3.5" />
                  Pending Administrator Approval
                </div>
                <CardTitle className="text-xl font-display font-bold">
                  Access Request Received
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4 text-sm">
                <div className="rounded-xl border border-emerald-500/30 bg-[var(--success-bg)] p-3.5 text-[var(--success)] flex items-start gap-2.5">
                  <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{submittedRecord.message}</span>
                </div>

                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)] p-3.5 space-y-1.5 text-xs">
                  <div>
                    <span className="text-[var(--text-muted)]">Applicant:</span>{" "}
                    <strong>{submittedRecord.full_name}</strong>
                  </div>
                  <div>
                    <span className="text-[var(--text-muted)]">Requested Username:</span>{" "}
                    <strong className="font-mono-num">{submittedRecord.username}</strong>
                  </div>
                  <div>
                    <span className="text-[var(--text-muted)]">Status:</span>{" "}
                    <strong>{submittedRecord.status}</strong>
                  </div>
                </div>

                <p className="text-xs text-[var(--text-muted)]">
                  You will only be able to sign in after an Administrator reviews your request and
                  assigns your workspace role.
                </p>

                <Button asChild className="w-full">
                  <Link to="/login">Return to Sign In</Link>
                </Button>
              </CardContent>
            </Card>
          ) : (
            <Card className="shadow-[var(--shadow-md)]">
              <CardHeader className="pb-3">
                <div className="inline-flex w-fit items-center gap-1.5 rounded-full bg-[var(--accent-soft)] px-2.5 py-1 text-[11px] font-semibold text-[var(--primary)] dark:text-[var(--accent)] mb-2">
                  <UserPlus className="h-3.5 w-3.5" />
                  Administrator-Approved Onboarding
                </div>
                <CardTitle className="text-2xl font-display font-bold">
                  Request Workspace Access
                </CardTitle>
                <p className="text-sm text-[var(--text-muted)]">
                  Submit your details for an Administrator to review and assign your permissions.
                </p>
              </CardHeader>

              <CardContent>
                {error && (
                  <div className="mb-4 flex items-start gap-2 rounded-lg border border-rose-500/30 bg-[var(--danger-bg)] p-3 text-sm text-[var(--danger)]">
                    <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                    <span>{error}</span>
                  </div>
                )}

                <form onSubmit={handleSubmit} className="space-y-3.5">
                  <div>
                    <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                      Full Name *
                    </label>
                    <Input
                      type="text"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="e.g. Riya Sharma"
                      required
                      autoFocus
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                      Desired Username *
                    </label>
                    <Input
                      type="text"
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      placeholder="e.g. riya.sharma (lowercase, 3–32 chars)"
                      required
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                      Password *
                    </label>
                    <div className="relative">
                      <Input
                        type={showPassword ? "text" : "password"}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="Min 8 chars, upper/lower/digit/symbol"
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

                  <div>
                    <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                      Confirm Password *
                    </label>
                    <Input
                      type={showPassword ? "text" : "password"}
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      placeholder="Re-enter password"
                      required
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                      Reason for Access (optional)
                    </label>
                    <textarea
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      placeholder="Team / department context for the Administrator"
                      rows={2}
                      maxLength={500}
                      className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
                    />
                  </div>

                  <Button type="submit" className="w-full h-10" disabled={submitting}>
                    <UserPlus className="h-4 w-4" />
                    {submitting ? "Submitting Request..." : "Submit Access Request"}
                  </Button>
                </form>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
