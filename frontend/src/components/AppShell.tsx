import React, { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  Coffee,
  FileSpreadsheet,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  Search,
  Shield,
  Upload,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { PdfUploadDropzone } from "@/components/PdfUploadDropzone";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useAuth } from "@/context/AuthContext";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";

interface AppShellProps {
  children: React.ReactNode;
  activeTab?: string;
  onSelectTab?: (tab: string) => void;
  queueCount?: number;
  rejectedCount?: number;
  searchQuery?: string;
  onSearchChange?: (q: string) => void;
  onOpenUpload?: () => void;
}

export function AppShell({
  children,
  activeTab = "overview",
  onSelectTab,
  queueCount = 0,
  rejectedCount = 0,
  searchQuery = "",
  onSearchChange,
  onOpenUpload,
}: AppShellProps) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [creatingManual, setCreatingManual] = useState(false);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const handleManualCreateFromModal = async () => {
    setCreatingManual(true);
    try {
      const po = await api.createManualPO();
      setUploadModalOpen(false);
      toast.info("Created blank manual DRAFT purchase order.");
      navigate(`/pos/${po.id}/review`);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Failed to create draft PO.");
    } finally {
      setCreatingManual(false);
    }
  };

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const handleLogout = async () => {
    await logout();
    toast.success("Signed out cleanly.");
    navigate("/login");
  };

  const handleNavClick = (tab: string) => {
    setMobileOpen(false);
    if (tab === "admin") {
      navigate("/admin");
      return;
    }
    if (location.pathname !== "/dashboard") {
      navigate(`/dashboard?tab=${tab}`);
      return;
    }
    onSelectTab?.(tab);
  };

  const navItems = [
    {
      id: "overview",
      label: "Overview",
      icon: LayoutDashboard,
      show: Boolean(user?.is_creator || user?.is_approver || !user?.is_admin),
    },
    {
      id: "mine",
      label: "My Purchase Orders",
      icon: FileSpreadsheet,
      badge: rejectedCount > 0 ? `${rejectedCount} fix` : undefined,
      badgeVariant: "rejected" as const,
      show: Boolean(user?.is_creator),
    },
    {
      id: "queue",
      label: "Finance Queue",
      icon: CheckSquare,
      badge: queueCount > 0 ? String(queueCount) : undefined,
      badgeVariant: "submitted" as const,
      show: Boolean(user?.is_approver),
    },
    {
      id: "decided",
      label: "My Decisions",
      icon: History,
      show: Boolean(user?.is_approver),
    },
    {
      id: "admin",
      label: "Admin Console",
      icon: Shield,
      show: Boolean(user?.is_admin),
    },
  ].filter((i) => i.show);

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between p-3">
      <div className="space-y-4">
        <div
          className={cn(
            "flex py-1",
            collapsed ? "flex-col items-center gap-2" : "items-center justify-between px-1.5"
          )}
        >
          <Link to="/dashboard" className="flex items-center gap-2.5 overflow-hidden">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--primary)] text-[var(--primary-fg)] shadow-xs">
              <Coffee className="h-4.5 w-4.5" />
            </div>
            {!collapsed && (
              <div className="min-w-0">
                <div className="truncate font-display text-sm font-bold tracking-tight">
                  PEP Procurement
                </div>
                <div className="truncate text-[11px] text-[var(--text-muted)]">
                  mCaffeine · HYPHEN
                </div>
              </div>
            )}
          </Link>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="hidden lg:inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-[var(--text-muted)] hover:bg-[var(--surface)] hover:text-[var(--text)] cursor-pointer"
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="lg:hidden inline-flex h-7 w-7 items-center justify-center rounded-md text-[var(--text-muted)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {user?.is_creator && (
          <Button
            type="button"
            onClick={() => {
              setMobileOpen(false);
              if (onOpenUpload) {
                onOpenUpload();
              } else {
                setUploadModalOpen(true);
              }
            }}
            className={cn("w-full", collapsed && "px-0")}
            title="Upload PO PDF"
          >
            <Upload className="h-4 w-4 shrink-0" />
            {!collapsed && <span>Upload PO PDF</span>}
          </Button>
        )}

        <div className="space-y-1">
          {!collapsed && (
            <div className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              Workspace
            </div>
          )}
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive =
              item.id === "admin"
                ? location.pathname === "/admin"
                : location.pathname === "/dashboard" && activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleNavClick(item.id)}
                title={item.label}
                className={cn(
                  "flex w-full items-center rounded-lg py-2 text-sm font-medium transition-all cursor-pointer",
                  collapsed ? "justify-center px-0" : "justify-between px-2.5",
                  isActive
                    ? "bg-[var(--surface)] text-[var(--text)] shadow-xs border border-[var(--border)]"
                    : "text-[var(--text-muted)] hover:bg-[var(--surface)]/60 hover:text-[var(--text)]"
                )}
              >
                <span className="flex items-center gap-2.5 truncate">
                  <Icon className="h-4 w-4 shrink-0" />
                  {!collapsed && <span className="truncate">{item.label}</span>}
                </span>
                {!collapsed && item.badge && (
                  <Badge variant={item.badgeVariant}>{item.badge}</Badge>
                )}
              </button>
            );
          })}
        </div>
      </div>

      <div className="space-y-3 pt-4 border-t border-[var(--border)]">
        {!collapsed && <ThemeToggle />}

        {user && (
          <div className={cn("rounded-xl border border-[var(--border)] bg-[var(--surface)] p-2.5", collapsed && "p-1.5")}>
            <div className={cn("flex items-center", collapsed ? "justify-center" : "gap-2.5")}>
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[var(--accent-soft)] text-xs font-bold uppercase text-[var(--primary)] dark:text-[var(--accent)]">
                {user.username.slice(0, 2)}
              </div>
              {!collapsed && (
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs font-semibold">{user.username}</div>
                  <div className="truncate text-[11px] text-[var(--text-muted)]">
                    {user.roles.join(" + ")}
                  </div>
                </div>
              )}
              {!collapsed && (
                <button
                  type="button"
                  onClick={handleLogout}
                  title="Sign out"
                  className="rounded-md p-1.5 text-[var(--text-muted)] hover:bg-[var(--surface-muted)] hover:text-rose-600 cursor-pointer"
                >
                  <LogOut className="h-4 w-4" />
                </button>
              )}
            </div>
            {collapsed && (
              <button
                type="button"
                onClick={handleLogout}
                title="Sign out"
                className="mt-2 flex w-full justify-center rounded-md p-1 text-[var(--text-muted)] hover:text-rose-600 cursor-pointer"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div className="min-h-screen flex bg-[var(--bg)] text-[var(--text)]">
      {/* Desktop Sidebar */}
      <aside
        className={cn(
          "hidden lg:block shrink-0 border-r border-[var(--border)] bg-[var(--sidebar)] transition-all duration-200",
          collapsed ? "w-[72px]" : "w-64"
        )}
      >
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-black/50 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 w-68 bg-[var(--sidebar)] border-r border-[var(--border)] h-full">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--bg)]/85 backdrop-blur-md px-4 lg:px-7">
          <div className="flex items-center gap-3 flex-1 max-w-md">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden rounded-lg border border-[var(--border)] p-1.5 text-[var(--text-muted)] hover:text-[var(--text)]"
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>

            {onSearchChange ? (
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]" />
                <input
                  ref={searchInputRef}
                  type="text"
                  value={searchQuery}
                  onChange={(e) => onSearchChange(e.target.value)}
                  placeholder="Search PO number or vendor..."
                  className="h-8.5 w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] pl-8 pr-12 text-xs text-[var(--text)] placeholder:text-[var(--text-muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
                />
                <kbd className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 hidden sm:inline-block rounded border border-[var(--border)] bg-[var(--surface-muted)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--text-muted)]">
                  Ctrl K
                </kbd>
              </div>
            ) : (
              <div className="text-sm font-medium text-[var(--text-muted)]">
                PEP Procurement Hub
              </div>
            )}
          </div>

          <div className="flex items-center gap-2.5">
            <div className="lg:hidden">
              <ThemeToggle compact />
            </div>
            <div className="hidden lg:block">
              <ThemeToggle compact />
            </div>
          </div>
        </header>

        <main className="flex-1 px-4 py-6 lg:px-7">{children}</main>
      </div>

      <Dialog open={uploadModalOpen} onOpenChange={setUploadModalOpen}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Upload Purchase Order PDF</DialogTitle>
            <DialogDescription>
              Select or drop a PO PDF (max 5 MB). Digital text layers are extracted automatically into an editable draft.
            </DialogDescription>
          </DialogHeader>
          <PdfUploadDropzone
            onUploaded={(po) => {
              setUploadModalOpen(false);
              navigate(`/pos/${po.id}/review`);
            }}
            onManualCreate={handleManualCreateFromModal}
            creatingManual={creatingManual}
          />
        </DialogContent>
      </Dialog>
    </div>
  );
}
