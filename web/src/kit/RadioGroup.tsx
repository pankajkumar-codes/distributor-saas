import { useId } from "react";

type Option<T extends string> = { value: T; label: string; sub?: string };
type Props<T extends string> = {
  legend: string;
  name: string;
  options: Option<T>[];
  value: T | "";
  onChange: (value: T) => void;
  hint?: string;
  error?: string;
  required?: boolean; // shows * after the legend (#837)
};

/** Radios in a fieldset: the legend is the question, and the hint and error are read with it. */
export function RadioGroup<T extends string>({ legend, name, options, value, onChange, hint, error, required }: Props<T>) {
  const id = useId();
  const described = [hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ");
  return (
    <fieldset className="field radios" aria-describedby={described || undefined}>
      <legend className={required ? "required" : undefined}>{legend}</legend>
      {options.map((o) => (
        <div key={o.value} className="opt">
          <label className="radio">
          <input
            type="radio"
            aria-describedby={o.sub ? `${id}-${o.value}-sub` : undefined}
            name={name}
            value={o.value}
            checked={value === o.value}
            aria-invalid={error ? true : undefined}
            required={required}
            onChange={() => onChange(o.value)}
          />
          {o.label}
          </label>
          {o.sub && (
            <span id={`${id}-${o.value}-sub`} className="hint sub">
              {o.sub}
            </span>
          )}
        </div>
      ))}
      {hint && (
        <p id={`${id}-hint`} className="hint">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="error">
          {error}
        </p>
      )}
    </fieldset>
  );
}
