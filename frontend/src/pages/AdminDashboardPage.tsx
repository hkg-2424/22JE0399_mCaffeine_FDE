import { useCallback, useEffect, useMemo, useState } from "react";
import { Navigate } from "react-router-dom";
import {
  CheckCircle2,
  Clock,
  Eye,
  History,
  Lock,
  Shield,
  ShieldAlert,
  UserCheck,
  UserCog,
  UserX,
  Users,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";
import { AppShell } from "@/components/AppShell";
import { StatusBadge } from "@/components/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/context/AuthContext";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { AccessRequestRecord, AdminOverviewResponse, User } from "@/types/po";

type AdminSection = "requests" | "employees" | "audit" | "pos";
type RequestFilter = "ALL" | "PENDING" | "APPROVED" | "REJECTED";
type EmployeeFilter = "ALL" | "ACTIVE" | "DEACTIVATED";

export function AdminDashboardPage() {
  const { user, refreshUser } = useAuth();
  const [section, setSection] = useState<AdminSection>("requests");
  const [reqFilter, setReqFilter] = useState<RequestFilter>("PENDING");
  const [empFilter, setEmpFilter] = useState<EmployeeFilter>("ALL");
  const [searchQuery, setSearchQuery] = useState("");

  const [data, setData] = useState<AdminOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);

  // Review Request Dialog State
  const [reviewReq, setReviewReq] = useState<AccessRequestRecord | null>(null);
  const [reviewMode, setReviewMode] = useState<"approve" | "reject" | null>(null);
  const [assignedRole, setAssignedRole] = useState<"creator" | "approver" | "lead">("creator");
  const [reviewRemark, setReviewRemark] = useState("");
  const [submittingReview, setSubmittingReview] = useState(false);

  // Employee Role Edit Dialog State
  const [editEmp, setEditEmp] = useState<User | null>(null);
  const [roleCreator, setRoleCreator] = useState(false);
  const [roleApprover, setRoleApprover] = useState(false);
  const [roleAdmin, setRoleAdmin] = useState(false);
  const [roleRemark, setRoleRemark] = useState("");
  const [savingRoles, setSavingRoles] = useState(false);

  // Employee Status Toggle Dialog State
  const [statusEmp, setStatusEmp] = useState<User | null>(null);
  const [statusRemark, setStatusRemark] = useState("");
  const [togglingStatus, setTogglingStatus] = useState(false);

  const loadOverview = useCallback(async () => {
    try {
      const res = await api.adminOverview(searchQuery);
      setData(res);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to load admin workspace.");
    } finally {
      setLoading(false);
    }
  }, [searchQuery]);

  useEffect(() => {
    const t = setTimeout(() => {
      void loadOverview();
    }, 180);
    return () => clearTimeout(t);
  }, [loadOverview]);

  if (user && !user.is_admin) {
    return <Navigate to="/dashboard" replace />;
  }

  const filteredRequests = useMemo(() => {
    const list = data?.access_requests ?? [];
    if (reqFilter === "ALL") return list;
    return list.filter((r) => r.status === reqFilter);
  }, [data?.access_requests, reqFilter]);

  const filteredEmployees = useMemo(() => {
    const list = data?.employees ?? [];
    if (empFilter === "ACTIVE") return list.filter((u) => u.is_active);
    if (empFilter === "DEACTIVATED") return list.filter((u) => !u.is_active);
    return list;
  }, [data?.employees, empFilter]);

  const openApproveReject = (req: AccessRequestRecord, mode: "approve" | "reject") => {
    setReviewReq(req);
    setReviewMode(mode);
    setAssignedRole("creator");
    setReviewRemark("");
  };

  const submitReview = async () => {
    if (!reviewReq || !reviewMode) return;
    if (reviewMode === "reject" && !reviewRemark.trim()) {
      toast.error("Please enter a rejection reason.");
      return;
    }
    setSubmittingReview(true);
    try {
      if (reviewMode === "approve") {
        const res = await api.adminApproveRequest(reviewReq.id, assignedRole, reviewRemark.trim());
        toast.success(`Approved ${res.employee.username} (${res.employee.roles.join(" + ")}).`);
      } else {
        await api.adminRejectRequest(reviewReq.id, reviewRemark.trim());
        toast.info(`Rejected access request for ${reviewReq.username}.`);
      }
      setReviewReq(null);
      setReviewMode(null);
      await loadOverview();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setSubmittingReview(false);
    }
  };

  const openEditRoles = (emp: User) => {
    setEditEmp(emp);
    setRoleCreator(emp.is_creator);
    setRoleApprover(emp.is_approver);
    setRoleAdmin(emp.is_admin);
    setRoleRemark("");
  };

  const saveRoles = async () => {
    if (!editEmp) return;
    setSavingRoles(true);
    try {
      const res = await api.adminUpdateRoles(editEmp.id, {
        is_creator: roleCreator,
        is_approver: roleApprover,
        is_admin: roleAdmin,
        remark: roleRemark.trim(),
      });
      toast.success(`Updated roles for ${res.employee.username}.`);
      setEditEmp(null);
      await loadOverview();
      await refreshUser();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to update roles.");
    } finally {
      setSavingRoles(false);
    }
  };

  const toggleEmployeeStatus = async () => {
    if (!statusEmp) return;
    setTogglingStatus(true);
    try {
      const nextActive = !statusEmp.is_active;
      const res = await api.adminSetUserStatus(statusEmp.id, nextActive, statusRemark.trim());
      toast.success(
        `${res.employee.username} is now ${res.employee.is_active ? "Active" : "Deactivated"}.`
      );
      setStatusEmp(null);
      setStatusRemark("");
      await loadOverview();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to update account status.");
    } finally {
      setTogglingStatus(false);
    }
  };

  const counts = data?.counts ?? {
    pending_requests: 0,
    approved_requests: 0,
    rejected_requests: 0,
    active_employees: 0,
    deactivated_employees: 0,
  };

  return (
    <AppShell searchQuery={searchQuery} onSearchChange={setSearchQuery}>
      <div className="mx-auto max-w-7xl space-y-6 animate-enter">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-1.5 rounded-full bg-[var(--accent-soft)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--primary)] dark:text-[var(--accent)] mb-1.5">
              <Shield className="h-3 w-3" />
              Enterprise Administration (Separate from Financial Approval)
            </div>
            <h1 className="text-2xl font-display font-bold tracking-tight">
              Administrator Control Console
            </h1>
            <p className="text-sm text-[var(--text-muted)]">
              Review onboarding requests, assign Creator/Approver roles, manage employee access,
              and audit administrative events.
            </p>
          </div>
        </div>

        {/* Live KPI Cards */}
        {loading && !data ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3.5">
            {[1, 2, 3, 4, 5].map((i) => (
              <Skeleton key={i} className="h-24 w-full" />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3.5">
            <Card className={cn(counts.pending_requests > 0 && "border-amber-500/40")}>
              <CardContent className="p-4">
                <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
                  <span>Pending Requests</span>
                  <Clock className="h-4 w-4 text-amber-500" />
                </div>
                <div className="mt-1.5 text-2xl font-display font-bold font-mono-num">
                  {counts.pending_requests}
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
                  <span>Approved Requests</span>
                  <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                </div>
                <div className="mt-1.5 text-2xl font-display font-bold font-mono-num">
                  {counts.approved_requests}
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
                  <span>Rejected Requests</span>
                  <XCircle className="h-4 w-4 text-rose-500" />
                </div>
                <div className="mt-1.5 text-2xl font-display font-bold font-mono-num">
                  {counts.rejected_requests}
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
                  <span>Active Employees</span>
                  <UserCheck className="h-4 w-4 text-[var(--accent)]" />
                </div>
                <div className="mt-1.5 text-2xl font-display font-bold font-mono-num">
                  {counts.active_employees}
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
                  <span>Deactivated</span>
                  <UserX className="h-4 w-4 text-[var(--text-muted)]" />
                </div>
                <div className="mt-1.5 text-2xl font-display font-bold font-mono-num">
                  {counts.deactivated_employees}
                </div>
              </CardContent>
            </Card>
          </div>
        )}

        {/* Navigation Tabs */}
        <div className="flex flex-wrap items-center gap-2 border-b border-[var(--border)] pb-3">
          {[
            {
              key: "requests" as AdminSection,
              label: `Access Requests (${data?.access_requests.length ?? 0})`,
              icon: UserCheck,
            },
            {
              key: "employees" as AdminSection,
              label: `Employees (${data?.employees.length ?? 0})`,
              icon: Users,
            },
            {
              key: "audit" as AdminSection,
              label: `Admin Audit Timeline (${data?.audit_history.length ?? 0})`,
              icon: History,
            },
            {
              key: "pos" as AdminSection,
              label: `PO Overview Read-Only (${data?.po_overview.length ?? 0})`,
              icon: Eye,
            },
          ].map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              type="button"
              onClick={() => setSection(key)}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition-all cursor-pointer border",
                section === key
                  ? "bg-[var(--primary)] text-[var(--primary-fg)] border-[var(--primary)]"
                  : "bg-[var(--surface)] text-[var(--text-muted)] border-[var(--border)] hover:text-[var(--text)]"
              )}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        {/* Section 1: Access Requests */}
        {section === "requests" && (
          <section className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              {(["PENDING", "APPROVED", "REJECTED", "ALL"] as RequestFilter[]).map((st) => (
                <button
                  key={st}
                  type="button"
                  onClick={() => setReqFilter(st)}
                  className={cn(
                    "rounded-full px-3 py-1 text-xs font-medium border cursor-pointer",
                    reqFilter === st
                      ? "bg-[var(--primary)] text-[var(--primary-fg)] border-[var(--primary)]"
                      : "bg-[var(--surface)] text-[var(--text-muted)] border-[var(--border)]"
                  )}
                >
                  {st}
                </button>
              ))}
            </div>

            <Card className="overflow-hidden">
              {filteredRequests.length === 0 ? (
                <div className="p-8 text-center text-sm text-[var(--text-muted)]">
                  No access requests match the selected filter.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)]/60 text-left text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                      <tr>
                        <th className="px-4 py-3">Applicant</th>
                        <th className="px-4 py-3">Requested Username</th>
                        <th className="px-4 py-3">Reason</th>
                        <th className="px-4 py-3">Requested At</th>
                        <th className="px-4 py-3">Status</th>
                        <th className="px-4 py-3 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border)]">
                      {filteredRequests.map((req) => (
                        <tr key={req.id} className="hover:bg-[var(--surface-muted)]/40">
                          <td className="px-4 py-3 font-medium">{req.full_name}</td>
                          <td className="px-4 py-3 font-mono-num font-semibold">{req.username}</td>
                          <td className="px-4 py-3 text-xs text-[var(--text-muted)] max-w-[260px]">
                            {req.reason || "—"}
                            {req.review_remark && (
                              <div className="mt-0.5 text-[11px] text-[var(--text)]">
                                Note: {req.review_remark}
                              </div>
                            )}
                          </td>
                          <td className="px-4 py-3 text-xs whitespace-nowrap">
                            {req.created_at_ist}
                          </td>
                          <td className="px-4 py-3">
                            <Badge
                              variant={
                                req.status === "APPROVED"
                                  ? "approved"
                                  : req.status === "REJECTED"
                                    ? "rejected"
                                    : "submitted"
                              }
                            >
                              {req.status}
                            </Badge>
                            {req.assigned_role && (
                              <div className="text-[11px] text-[var(--text-muted)] mt-0.5">
                                {req.assigned_role}
                              </div>
                            )}
                          </td>
                          <td className="px-4 py-3 text-right whitespace-nowrap">
                            {req.status === "PENDING" ? (
                              <div className="inline-flex items-center gap-1.5">
                                <Button
                                  size="sm"
                                  variant="success"
                                  onClick={() => openApproveReject(req, "approve")}
                                >
                                  Review &amp; Approve
                                </Button>
                                <Button
                                  size="sm"
                                  variant="destructive"
                                  onClick={() => openApproveReject(req, "reject")}
                                >
                                  Reject
                                </Button>
                              </div>
                            ) : (
                              <span className="text-xs text-[var(--text-muted)]">
                                {req.reviewed_by_username
                                  ? `By ${req.reviewed_by_username}`
                                  : "Processed"}
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </section>
        )}

        {/* Section 2: Employee Management */}
        {section === "employees" && (
          <section className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              {(["ALL", "ACTIVE", "DEACTIVATED"] as EmployeeFilter[]).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setEmpFilter(f)}
                  className={cn(
                    "rounded-full px-3 py-1 text-xs font-medium border cursor-pointer",
                    empFilter === f
                      ? "bg-[var(--primary)] text-[var(--primary-fg)] border-[var(--primary)]"
                      : "bg-[var(--surface)] text-[var(--text-muted)] border-[var(--border)]"
                  )}
                >
                  {f}
                </button>
              ))}
            </div>

            <Card className="overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)]/60 text-left text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                    <tr>
                      <th className="px-4 py-3">Username</th>
                      <th className="px-4 py-3">Full Name</th>
                      <th className="px-4 py-3">Roles</th>
                      <th className="px-4 py-3">Account Status</th>
                      <th className="px-4 py-3 text-right">Management</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border)]">
                    {filteredEmployees.map((emp) => (
                      <tr key={emp.id} className="hover:bg-[var(--surface-muted)]/40">
                        <td className="px-4 py-3">
                          <div className="font-mono-num font-semibold flex items-center gap-1.5">
                            {emp.username}
                            {emp.protected && (
                              <Badge variant="accent" title="Protected mandatory test account">
                                <Lock className="h-3 w-3 mr-1" />
                                Protected
                              </Badge>
                            )}
                          </div>
                          <div className="text-[11px] text-[var(--text-muted)]">
                            {emp.email || "Onboarded employee"}
                          </div>
                        </td>
                        <td className="px-4 py-3">{emp.full_name || "—"}</td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap gap-1">
                            {emp.roles.map((r) => (
                              <Badge key={r}>{r}</Badge>
                            ))}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <Badge variant={emp.is_active ? "approved" : "rejected"}>
                            {emp.is_active ? "Active" : "Deactivated"}
                          </Badge>
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={Boolean(emp.protected)}
                              onClick={() => openEditRoles(emp)}
                            >
                              <UserCog className="h-3.5 w-3.5" />
                              Roles
                            </Button>
                            <Button
                              size="sm"
                              variant={emp.is_active ? "destructive" : "success"}
                              disabled={Boolean(emp.protected) || emp.id === user?.id}
                              onClick={() => {
                                setStatusEmp(emp);
                                setStatusRemark("");
                              }}
                            >
                              {emp.is_active ? "Deactivate" : "Activate"}
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </section>
        )}

        {/* Section 3: Administrative Audit Timeline */}
        {section === "audit" && (
          <Card>
            <CardContent className="p-5 space-y-3">
              <div className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                Append-Only Administrative &amp; Draft-Archival Activity
              </div>
              {!data || data.audit_history.length === 0 ? (
                <p className="text-sm text-[var(--text-muted)]">
                  No administrative audit events recorded yet.
                </p>
              ) : (
                <div className="space-y-2.5">
                  {data.audit_history.map((a) => (
                    <div
                      key={a.id}
                      className="rounded-lg border border-[var(--border)] bg-[var(--surface-muted)]/50 p-3 flex flex-wrap items-start justify-between gap-2 text-xs"
                    >
                      <div className="space-y-0.5">
                        <div className="flex items-center gap-2 font-semibold">
                          <Badge variant="accent">{a.action}</Badge>
                          <span>by {a.actor_username || `User #${a.actor_id}`}</span>
                        </div>
                        {a.details && <div className="text-[var(--text)]">{a.details}</div>}
                        {a.remark && (
                          <div className="text-[var(--text-muted)]">Remark: {a.remark}</div>
                        )}
                      </div>
                      <div className="font-mono-num text-[var(--text-muted)]">
                        {a.server_timestamp_ist}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        )}

        {/* Section 4: System-wide Read-Only PO Metadata */}
        {section === "pos" && (
          <section className="space-y-3">
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)] p-3 text-xs text-[var(--text-muted)] flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-[var(--accent)] shrink-0" />
              <span>
                Read-only oversight summary. Administrators cannot approve, reject, modify, or
                delete purchase orders unless holding explicit financial workflow permissions.
              </span>
            </div>
            <Card className="overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)]/60 text-left text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                    <tr>
                      <th className="px-4 py-3">PO Number</th>
                      <th className="px-4 py-3">Vendor</th>
                      <th className="px-4 py-3">Creator</th>
                      <th className="px-4 py-3 text-right">Amount</th>
                      <th className="px-4 py-3">Status</th>
                      <th className="px-4 py-3">State</th>
                      <th className="px-4 py-3">Updated</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border)]">
                    {(data?.po_overview ?? []).map((p) => (
                      <tr key={p.id}>
                        <td className="px-4 py-3 font-mono-num font-semibold">
                          {p.po_number || `Draft #${p.id}`}
                        </td>
                        <td className="px-4 py-3">{p.vendor_name || "—"}</td>
                        <td className="px-4 py-3 text-xs">{p.creator_username || "—"}</td>
                        <td className="px-4 py-3 text-right font-mono-num">
                          {p.document_total_formatted}
                        </td>
                        <td className="px-4 py-3">
                          <StatusBadge status={p.status} />
                        </td>
                        <td className="px-4 py-3 text-xs">
                          {p.is_deleted ? (
                            <Badge variant="rejected">Deleted Draft</Badge>
                          ) : (
                            <Badge variant="approved">Active</Badge>
                          )}
                        </td>
                        <td className="px-4 py-3 text-xs whitespace-nowrap">{p.updated_at_ist}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </section>
        )}
      </div>

      {/* Review Request Approve / Reject Dialog */}
      <Dialog
        open={Boolean(reviewReq && reviewMode)}
        onOpenChange={(open) => {
          if (!open) {
            setReviewReq(null);
            setReviewMode(null);
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {reviewMode === "approve"
                ? "Approve Access Request & Assign Role"
                : "Reject Access Request"}
            </DialogTitle>
            <DialogDescription>
              Applicant: <strong>{reviewReq?.full_name}</strong> · Requested Username:{" "}
              <strong className="font-mono-num">{reviewReq?.username}</strong>
            </DialogDescription>
          </DialogHeader>

          {reviewReq && (
            <div className="space-y-3 text-xs">
              <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] p-3 space-y-1">
                <div>
                  <span className="text-[var(--text-muted)]">Submitted:</span>{" "}
                  <strong>{reviewReq.created_at_ist}</strong>
                </div>
                <div>
                  <span className="text-[var(--text-muted)]">Reason:</span>{" "}
                  <span>{reviewReq.reason || "No reason provided"}</span>
                </div>
                <div>
                  <span className="text-[var(--text-muted)]">Current Status:</span>{" "}
                  <strong>{reviewReq.status}</strong>
                </div>
              </div>

              {reviewMode === "approve" && (
                <div className="space-y-1.5">
                  <label className="block text-xs font-semibold">Assign Workspace Role *</label>
                  <select
                    value={assignedRole}
                    onChange={(e) =>
                      setAssignedRole(e.target.value as "creator" | "approver" | "lead")
                    }
                    className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-sm"
                  >
                    <option value="creator">Creator (Upload, edit, submit own POs)</option>
                    <option value="approver">Approver (Approve / reject submitted POs)</option>
                    <option value="lead">
                      Creator + Approver (Lead — self-approval always blocked)
                    </option>
                  </select>
                </div>
              )}

              <div className="space-y-1.5">
                <label className="block text-xs font-semibold">
                  {reviewMode === "reject" ? "Rejection Reason *" : "Approval Remark (optional)"}
                </label>
                <Input
                  value={reviewRemark}
                  onChange={(e) => setReviewRemark(e.target.value)}
                  placeholder={
                    reviewMode === "reject"
                      ? "Explain why this request is rejected"
                      : "Optional onboarding note"
                  }
                />
              </div>
            </div>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                setReviewReq(null);
                setReviewMode(null);
              }}
              disabled={submittingReview}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant={reviewMode === "approve" ? "success" : "destructive"}
              onClick={submitReview}
              disabled={submittingReview}
            >
              {submittingReview
                ? "Processing..."
                : reviewMode === "approve"
                  ? "Approve & Create Account"
                  : "Confirm Rejection"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Edit Employee Roles Dialog */}
      <Dialog open={Boolean(editEmp)} onOpenChange={(open) => !open && setEditEmp(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Modify Employee Roles: {editEmp?.username}</DialogTitle>
            <DialogDescription>
              Update workflow permissions. Self-approval blocks remain strictly enforced by the
              backend regardless of role combinations.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-3 text-sm">
            <label className="flex items-center gap-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={roleCreator}
                onChange={(e) => setRoleCreator(e.target.checked)}
              />
              <span>Creator (Upload &amp; manage own POs)</span>
            </label>
            <label className="flex items-center gap-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={roleApprover}
                onChange={(e) => setRoleApprover(e.target.checked)}
              />
              <span>Approver (Approve / reject submitted POs)</span>
            </label>
            <label className="flex items-center gap-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={roleAdmin}
                onChange={(e) => setRoleAdmin(e.target.checked)}
              />
              <span>Administrator (Manage onboarding &amp; employees)</span>
            </label>
            <div>
              <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
                Audit Remark (optional)
              </label>
              <Input
                value={roleRemark}
                onChange={(e) => setRoleRemark(e.target.value)}
                placeholder="Reason for role update"
              />
            </div>
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setEditEmp(null)}
              disabled={savingRoles}
            >
              Cancel
            </Button>
            <Button type="button" onClick={saveRoles} disabled={savingRoles}>
              {savingRoles ? "Saving..." : "Save Role Changes"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Activate / Deactivate Employee Dialog */}
      <Dialog open={Boolean(statusEmp)} onOpenChange={(open) => !open && setStatusEmp(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {statusEmp?.is_active ? "Deactivate Employee Account" : "Reactivate Employee Account"}
            </DialogTitle>
            <DialogDescription>
              {statusEmp?.is_active
                ? `Deactivating '${statusEmp?.username}' immediately invalidates any active session and blocks sign-in until reactivated.`
                : `Reactivating '${statusEmp?.username}' restores login access with their assigned roles.`}
            </DialogDescription>
          </DialogHeader>

          <div>
            <label className="block text-xs font-medium text-[var(--text-muted)] mb-1">
              Audit Remark (optional)
            </label>
            <Input
              value={statusRemark}
              onChange={(e) => setStatusRemark(e.target.value)}
              placeholder="Reason for status change"
            />
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setStatusEmp(null)}
              disabled={togglingStatus}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant={statusEmp?.is_active ? "destructive" : "success"}
              onClick={toggleEmployeeStatus}
              disabled={togglingStatus}
            >
              {togglingStatus
                ? "Updating..."
                : statusEmp?.is_active
                  ? "Confirm Deactivation"
                  : "Confirm Activation"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </AppShell>
  );
}
