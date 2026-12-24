import { TextField, type TextFieldProps } from "./TextField";

export function NumberField(props: TextFieldProps) {
  return <TextField inputMode="decimal" className="tnum font-mono" {...props} />;
}
