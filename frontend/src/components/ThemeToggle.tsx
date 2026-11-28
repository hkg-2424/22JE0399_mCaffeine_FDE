import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme, type ThemeMode } from "@/context/ThemeContext";
import { cn } from "@/lib/utils";

const MODES: Array<{ value: ThemeMode; label: string; icon: typeof Sun }> = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
];

export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const { theme, setTheme } = useTheme();

  return (
    <div
      className={cn(
        "inline-flex items-center rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] p-0.5",
        compact ? "gap-0.5" : "w-full justify-between"
      )}
      role="group"
      aria-label="Theme mode"
    >
      {MODES.map(({ value, label, icon: Icon }) => {
        const active = theme === value;
        return (
          <button
            key={value}
            type="button"
            onClick={() => setTheme(value)}
            title={`Theme: ${label}`}
            className={cn(
              "inline-flex items-center justify-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium transition-all cursor-pointer",
              !compact && "flex-1",
              active
                ? "bg-[var(--surface)] text-[var(--text)] shadow-xs"
                : "text-[var(--text-muted)] hover:text-[var(--text)]"
            )}
          >
            <Icon className="h-3.5 w-3.5" />
            {!compact && <span>{label}</span>}
          </button>
        );
      })}
    </div>
  );
}
