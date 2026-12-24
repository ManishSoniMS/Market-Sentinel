import clsx from "clsx";
import { useId, type InputHTMLAttributes, type ReactNode } from "react";
import { control, Field } from "./Field";

export interface TextFieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "onChange"> {
  label: string;
  helper?: ReactNode;
  error?: string;
  value: string;
  onChange: (value: string) => void;
}

export function TextField({ label, helper, error, onChange, className, ...rest }: TextFieldProps) {
  const id = useId();
  return (
    <Field id={id} label={label} helper={helper} error={error}>
      <input
        id={id}
        autoComplete="off"
        spellCheck={false}
        {...rest}
        aria-invalid={!!error}
        aria-describedby={error ? `${id}-error` : helper ? `${id}-help` : undefined}
        onChange={(e) => onChange(e.target.value)}
        className={clsx(control, error && "border-loss", className)}
      />
    </Field>
  );
}
