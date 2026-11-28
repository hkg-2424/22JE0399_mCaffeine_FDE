import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold tracking-wide transition-colors",
  {
    variants: {
      variant: {
        default: "bg-[var(--surface-muted)] text-[var(--text)] border border-[var(--border)]",
        draft: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
        submitted: "bg-[var(--warning-bg)] text-[var(--warning)]",
        approved: "bg-[var(--success-bg)] text-[var(--success)]",
        rejected: "bg-[var(--danger-bg)] text-[var(--danger)]",
        accent: "bg-[var(--accent-soft)] text-[var(--primary)] dark:text-[var(--accent)]",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
