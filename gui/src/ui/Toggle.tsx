import clsx from "clsx";

export function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="text-callout inline-flex items-center gap-2">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        onClick={() => onChange(!checked)}
        className={clsx("relative h-5 w-8 rounded-full", checked ? "bg-accent-fill" : "bg-fill border-separator border")}
      >
        <span className={clsx("bg-content absolute top-0.5 left-0.5 size-4 rounded-full shadow transition-transform", checked && "translate-x-3")} />
      </button>
      {label}
    </label>
  );
}
