import { useId, type InputHTMLAttributes } from "react";

import { TEXT_MAX } from "./limits";

type Props = InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string; describedBy?: string };

/** The longest text a box takes when the screen sets no maxLength of its own (#738). */
export function defaultMaxLength(type: string | undefined): number {
  return type === "password" ? TEXT_MAX.password : type === "email" ? TEXT_MAX.email : TEXT_MAX.default;
}

/** A labelled input with its hint and inline error, both read out with the field. Every one has a maxLength. */
export function Field({ label, hint, error, describedBy, ...input }: Props) {
  const id = useId();
  const described = [hint && `${id}-hint`, error && `${id}-error`, describedBy].filter(Boolean).join(" ");
  return (
    <div className="field">
      <label htmlFor={id} className={input.required ? "required" : undefined}>
        {label}
      </label>
      <input
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={described || undefined}
        {...input}
        maxLength={input.maxLength ?? defaultMaxLength(input.type)}
      />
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
    </div>
  );
}
