import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";

export interface CompactSelectOption<T extends string | number> {
  value: T;
  label: string;
  dotColor?: string;
}

interface CompactSelectProps<T extends string | number> {
  value: T;
  options: Array<CompactSelectOption<T>>;
  onChange: (val: T) => void;
  prefix?: string;
  minMenuWidth?: number;
}

export function CompactSelect<T extends string | number>({
  value,
  options,
  onChange,
  prefix,
  minMenuWidth = 112,
}: CompactSelectProps<T>) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onOutside = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onOutside);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onOutside);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const activeOpt = options.find((o) => o.value === value) ?? options[0];

  return (
    <div ref={ref} className="relative inline-flex items-center">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex h-8 items-center gap-1.5 rounded-[6px] border px-2.5 text-xs transition-colors ${
          open
            ? "border-[#111111] bg-white text-[#111111]"
            : "border-[#dfdfdf] bg-white text-[#111111] hover:border-[#b5b5b5]"
        }`}
      >
        {prefix && <span className="leading-none text-[#8c8c8c]">{prefix}</span>}
        {activeOpt?.dotColor && (
          <span
            className="h-1.5 w-1.5 shrink-0 rounded-full"
            style={{ backgroundColor: activeOpt.dotColor }}
          />
        )}
        <span className="leading-none font-medium text-[#111111]">{activeOpt?.label}</span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-[#8c8c8c] transition-transform ${
            open ? "rotate-180 text-[#111111]" : ""
          }`}
        />
      </button>

      {open && (
        <div
          style={{ minWidth: `${minMenuWidth}px` }}
          className="absolute left-0 top-[calc(100%+6px)] z-50 overflow-hidden rounded-[8px] border border-[#e5e5e5] bg-white p-1 shadow-[0_10px_28px_rgba(0,0,0,0.12)]"
        >
          {options.map((opt) => {
            const selected = opt.value === value;
            return (
              <button
                key={String(opt.value)}
                type="button"
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                }}
                className={`flex w-full items-center justify-between gap-2 rounded-[5px] px-2 py-1.5 text-left text-xs transition-colors ${
                  selected
                    ? "bg-[#f4f4f5] font-medium text-[#111111]"
                    : "text-[#525252] hover:bg-[#fafafa] hover:text-[#111111]"
                }`}
              >
                <span className="inline-flex items-center gap-1.5">
                  {opt.dotColor && (
                    <span
                      className="h-1.5 w-1.5 shrink-0 rounded-full"
                      style={{ backgroundColor: opt.dotColor }}
                    />
                  )}
                  <span className="leading-none">{opt.label}</span>
                </span>
                {selected && <Check className="h-3.5 w-3.5 shrink-0 text-[#111111]" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
