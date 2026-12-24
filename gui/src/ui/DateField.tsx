import { TextField, type TextFieldProps } from "./TextField";

export function DateField(props: TextFieldProps) {
  return <TextField type="date" {...props} />;
}
