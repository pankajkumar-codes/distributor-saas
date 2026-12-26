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

type Props = {
  initialEmail: string;
  initialPassword: string;
  choices: SignupChoices;
  onChoices: (choices: SignupChoices) => void;
  onSent: (email: string, password: string) => void;
};

export function EmailStep({ initialEmail, initialPassword, choices, onChoices, onSent }: Props) {
  const [email, setEmail] = useState(initialEmail);
  const [password, setPassword] = useState(initialPassword);
  const [missing, setMissing] = useState<{ email?: string; password?: string; terms?: string }>({});
  const policy = usePasswordPolicy().data;
  const send = useMutation<unknown, ApiError, string>({
    mutationFn: (to) => call(() => api.POST("/api/v1/auth/signup", { body: { email: to, password } }), { refresh: false }),
    onSuccess: (_, to) => onSent(to, password),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const empty = {
      email: email.trim() ? undefined : "Enter your work email.",
      password: password ? undefined : "Choose a password.",
      terms: choices.terms ? undefined : "Tick this box to agree before you go on.",
    };
    setMissing(empty);
    if (!empty.email && !empty.password && !empty.terms) send.mutate(email.trim());
  };

  const error = send.error;
  const emailError = missing.email ?? (error?.field === "email" ? errorText(error) : undefined);
  const passwordError = missing.password ?? (error?.field === "password" ? errorText(error) : undefined);

  return (
    <AuthPage side="steps" step={1}>
      <StepProgress step={1} title="Create your account" />
      <form onSubmit={submit} noValidate>
        <div className="card stack">
        <DemoNote />
        {error && !error.field && <Banner tone="error">{errorText(error)}</Banner>}
        <Field
          label="Work email"
          type="email"
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={emailError}
        />
        <Field
          label="Password"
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
        <ConsentBoxes value={choices} onChange={onChoices} error={choices.terms ? undefined : missing.terms} />
        </div>
        <div className="actions actions-end">
          <Button type="submit" busy={send.isPending} disabled={!passwordOk(password, policy)} className="btn-block-phone">
            Email me a code
          </Button>
        </div>
      </form>
    </AuthPage>
  );
}
