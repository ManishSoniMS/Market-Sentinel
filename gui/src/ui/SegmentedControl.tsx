import clsx from "clsx";
import { motion, useReducedMotion } from "framer-motion";
import { useId, useRef } from "react";
import { motionFor } from "../lib/motion";

interface Props<T extends string> {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
}

export function SegmentedControl<T extends string>({ label, value, options, onChange }: Props<T>) {
  const id = useId();
  const reduced = useReducedMotion();
  const box = useRef<HTMLDivElement>(null);
  const move = (step: number) => {
    const i = options.findIndex((o) => o.value === value);
    const next = (i + step + options.length) % options.length;
    onChange(options[next].value);
    box.current?.querySelectorAll("button")[next]?.focus();
  };
  return (
    <div
      ref={box}
      role="tablist"
      aria-label={label}
      className="bg-fill rounded-control inline-flex p-0.5"
      onKeyDown={(e) => {
        if (e.key === "ArrowRight" || e.key === "ArrowDown") move(1);
        else if (e.key === "ArrowLeft" || e.key === "ArrowUp") move(-1);
        else return;
        e.preventDefault();
      }}
    >
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="tab"
          aria-selected={o.value === value}
          tabIndex={o.value === value ? 0 : -1}
          onClick={() => onChange(o.value)}
          className={clsx("text-callout relative h-6 rounded-[6px] px-3", o.value === value ? "font-medium" : "text-label-2")}
        >
          {o.value === value && (
            <motion.span
              layoutId={id}
              data-motion={reduced ? "static" : "spring"}
              transition={motionFor(reduced)}
              className="bg-elevated border-separator absolute inset-0 rounded-[6px] border"
            />
          )}
          <span className="relative">{o.label}</span>
        </button>
      ))}
    </div>
  );
}
