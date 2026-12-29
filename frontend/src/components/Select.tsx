import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";

export interface SelectOption {
  value: string;
  label: string;
  hint?: string;
}

interface SelectProps {
  value: string;
  onChange: (value: string) => void;
  options: SelectOption[];
  placeholder?: string;
  prefix?: React.ReactNode;
  ariaLabel?: string;
  mono?: boolean;
  align?: "left" | "right";
  className?: string;
  size?: "sm" | "md";
}

export const Select: React.FC<SelectProps> = ({
  value,
  onChange,
  options,
  placeholder,
  prefix,
  ariaLabel,
  mono = false,
  align = "left",
  className = "",
  size = "sm",
}) => {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const handlePointer = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handlePointer);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handlePointer);
      document.removeEventListener("keydown", handleKey);
    };
  }, [open]);

  const current = options.find((opt) => opt.value === value);
  const padClass = size === "md" ? "h-9 px-3 text-[13px]" : "h-8 px-2.5 text-[13px]";

  return (
    <div ref={rootRef} className={`relative inline-block ${className}`}>
      <button
        type="button"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
        className={`flex w-full items-center justify-between gap-2 rounded-[6px] border bg-white text-[#111111] transition-colors ${padClass} ${
          open ? "border-[#111111]" : "border-[#dfdfdf] hover:border-[#c7c7c7]"
        }`}
      >
        <span className="flex min-w-0 items-center gap-1.5 truncate">
          {prefix && <span className="shrink-0 text-[#6b7280]">{prefix}</span>}
          <span
            className={`truncate ${mono ? "font-mono text-[12px]" : ""} ${
              current ? "text-[#111111]" : "text-[#6b7280]"
            }`}
          >
            {current?.label ?? placeholder ?? ""}
          </span>
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-[#6b7280] transition-transform ${
            open ? "rotate-180 text-[#111111]" : ""
          }`}
        />
      </button>

      {open && (
        <div
          role="listbox"
          className={`absolute z-50 mt-1.5 max-h-64 min-w-[180px] w-full overflow-y-auto rounded-[8px] border border-[#dfdfdf] bg-white p-1 shadow-level-2 ${
            align === "right" ? "right-0" : "left-0"
          }`}
        >
          {options.map((opt) => {
            const selected = opt.value === value;
            return (
              <button
                key={opt.value}
                type="button"
                role="option"
                aria-selected={selected}
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                }}
                className={`flex w-full items-center justify-between gap-2 rounded-[5px] px-2.5 py-1.5 text-left text-[13px] transition-colors ${
                  selected
                    ? "bg-[#f5f5f5] font-medium text-[#111111]"
                    : "text-[#262626] hover:bg-[#fafafa]"
                }`}
              >
                <span className={`truncate ${mono ? "font-mono text-[12px]" : ""}`}>
                  {opt.label}
                </span>
                <span className="flex shrink-0 items-center gap-1.5">
                  {opt.hint && <span className="text-xs text-[#6b7280]">{opt.hint}</span>}
                  {selected && <Check className="h-3.5 w-3.5 text-[#15803d]" />}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};
