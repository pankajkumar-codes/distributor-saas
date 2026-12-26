import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { passwordOk } from "../../auth/passwordRules";
import { usePasswordPolicy } from "../../auth/usePasswordPolicy";
import type { SignupChoices } from "../../consent";
import { AuthPage } from "../../kit/AuthPage";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { DemoNote } from "../../kit/DemoNote";
import { Field } from "../../kit/Field";
import { PasswordRules } from "../../kit/PasswordRules";
import { StepProgress } from "../../kit/StepProgress";
import { ConsentBoxes } from "./ConsentBoxes";

/** Enough to turn the button on. The server decides if the address is valid. */
const EMAIL_SHAPE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

type Props = {
  initialEmail: string;
  initialPassword: string;
  choices: SignupChoices;
  onChoices: (choices: SignupChoices) => void;
  onSent: (email: string, password: string) => void;
};

const inWords = (list: string[]) => (list.length > 1 ? `${list.slice(0, -1).join(", ")} and ${list.at(-1)}` : list[0]);

export function EmailStep({ initialEmail, initialPassword, choices, onChoices, onSent }: Props) {
  const [email, setEmail] = useState(initialEmail);
  const [password, setPassword] = useState(initialPassword);
  const policy = usePasswordPolicy().data;
  const send = useMutation<unknown, ApiError, string>({
    mutationFn: (to) => call(() => api.POST("/api/v1/auth/signup", { body: { email: to, password } }), { refresh: false }),
    onSuccess: (_, to) => onSent(to, password),
  });

  const missing = [
    !EMAIL_SHAPE.test(email.trim()) && "a valid email",
    !(password && passwordOk(password, policy)) && "a strong password",
    !choices.terms && "“I\u00a0agree”",
  ].filter((m) => m !== false);

  // A browser can fill the two boxes without telling React. Read what they hold on every change to the form, so a
  // filled box counts as filled, and ticking a box doesn't put back an older value.
  const readBoxes = (e: FormEvent<HTMLFormElement>) => {
    const boxes = e.currentTarget.elements;
    setEmail((boxes.namedItem("email") as HTMLInputElement).value);
    setPassword((boxes.namedItem("password") as HTMLInputElement).value);
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (missing.length === 0) send.mutate(email.trim());
  };

  const error = send.error;
  const emailError = error?.field === "email" ? errorText(error) : undefined;
  const passwordError = error?.field === "password" ? errorText(error) : undefined;

  return (
    <AuthPage side="steps" step={1}>
      <StepProgress step={1} title="Create your account" />
      <form onSubmit={submit} onChange={readBoxes} noValidate>
        <div className="card stack">
        <DemoNote />
        {error && !error.field && <Banner tone="error">{errorText(error)}</Banner>}
        <Field
          label="Email"
          name="email"
          type="email"
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={emailError}
        />
        <Field
          label="Password"
          name="password"
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          describedBy="signup-password-rules"
          hint="You sign in with your email and this password. Very common passwords aren't accepted."
          error={passwordError}
        />
        <PasswordRules password={password} id="signup-password-rules" />
        <p className="note">
          We email you a 6-digit code to confirm the address. If this email already has an account, you see this same
          message.
        </p>
        <ConsentBoxes value={choices} onChange={onChoices} />
        </div>
        <div className="actions actions-end">
          <p className="still-needed" role="status">
            {missing.length > 0 && `Still needed: ${inWords(missing)}.`}
          </p>
          <Button type="submit" busy={send.isPending} disabled={missing.length > 0} className="btn-block-phone">
            Email me a code
          </Button>
        </div>
      </form>
    </AuthPage>
  );
}
