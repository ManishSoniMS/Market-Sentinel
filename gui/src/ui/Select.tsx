import { CaretUpDown } from "@phosphor-icons/react";
import { useId } from "react";
import { control, Field } from "./Field";

interface Props {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
  /** Keep the label for screen readers only (toolbar filters). */
  bare?: boolean;
}

export function Select({ label, value, options, onChange, bare }: Props) {
  const id = useId();
  const select = (
    <span className="relative inline-block">
      <select id={id} aria-label={bare ? label : undefined} value={value} onChange={(e) => onChange(e.target.value)} className={`${control} appearance-none pr-7`}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
      <CaretUpDown size={12} aria-hidden className="text-label-2 pointer-events-none absolute top-1/2 right-2 -translate-y-1/2" />
    </span>
  );
  return bare ? select : <Field id={id} label={label}>{select}</Field>;
}
