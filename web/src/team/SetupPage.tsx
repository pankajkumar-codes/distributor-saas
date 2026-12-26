import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api, call } from "../api/client";
import { errorText, type ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { startSession } from "../auth/session";
import { AuthPage } from "../kit/AuthPage";
import { Banner } from "../kit/Banner";
import { Button } from "../kit/Button";
import { Field } from "../kit/Field";
import { OtpInput } from "../kit/OtpInput";
import { PasswordRules } from "../kit/PasswordRules";

type Sent = components["schemas"]["CodeSent"];

/**
 * /setup: the first visit of someone the owner added (D-187). They choose a password, prove the mailbox is theirs with a
 * code, and go on to turn on two-step sign-in. An email that wasn't added gets the same answer and no code. Everything is
 * kept in memory only: a reload starts again.
 */
export function SetupPage() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [missing, setMissing] = useState<{ email?: string; password?: string; code?: string }>({});
  const [sent, setSent] = useState<Sent | null>(null);

  const send = useMutation<Sent, ApiError>({
    mutationFn: () => call(() => api.POST("/api/v1/auth/signup", { body: { email: email.trim(), password } }), { refresh: false }),
    onSuccess: (terms) => {
      setSent(terms);
      setCode("");
    },
  });
  const verify = useMutation<components["schemas"]["SignedUpOut"], ApiError>({
    mutationFn: () => call(() => api.POST("/api/v1/auth/signup/verify", { body: { email: email.trim(), code, password } }), { refresh: false }),
    onSuccess: (done) => {
      startSession(done.access_token, done.expires_in);
      navigate("/", { replace: true });
    },
    onError: () => setCode(""),
  });

  if (!sent) {
    const submit = (e: FormEvent) => {
      e.preventDefault();
      const empty = { email: email.trim() ? undefined : "Enter your work email.", password: password ? undefined : "Choose a password." };
      setMissing(empty);
      if (!empty.email && !empty.password) send.mutate();
    };
    const error = send.error;
    return (
      <AuthPage>
        <h1>Set up your account</h1>
        <form onSubmit={submit} noValidate className="card stack">
          {error && !error.field && <Banner tone="error">{errorText(error)}</Banner>}
          <p>Use the email the owner added. We'll send a code to it.</p>
          <Field
            label="Work email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={missing.email ?? (error?.field === "email" ? errorText(error) : undefined)}
          />
          <Field
            label="Choose a password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            describedBy="setup-password-rules"
            error={missing.password ?? (error?.field === "password" ? error.fix ?? errorText(error) : undefined)}
          />
          <PasswordRules password={password} id="setup-password-rules" />
          <Button type="submit" busy={send.isPending} className="btn-block">
            Send code
          </Button>
        </form>
        <p className="note centred">
          Already set up? <Link to="/signin">Sign in</Link>
        </p>
      </AuthPage>
    );
  }

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const short = code.length < 6 ? "Enter all 6 digits." : undefined;
    setMissing({ code: short });
    if (!short) {
      send.reset();
      verify.mutate();
    }
  };
  const error = verify.error ?? send.error;
  const codeError = missing.code ?? (error?.code === "code_not_accepted" ? errorText(error) : undefined);
  return (
    <AuthPage>
      <h1>Check your email</h1>
      <form onSubmit={submit} noValidate className="card stack">
        {error && error.code !== "code_not_accepted" && <Banner tone="error">{errorText(error)}</Banner>}
        <p>
          If <strong>{email.trim()}</strong> has been added, we sent it a code. It works for {sent.code_ttl_minutes} minutes and {sent.code_max_tries} tries.
        </p>
        <OtpInput value={code} onChange={setCode} error={codeError} errorId="setup-code-error" />
        {codeError && (
          <p id="setup-code-error" className="error">
            {codeError}
          </p>
        )}
        <Button type="submit" busy={verify.isPending} className="btn-block">
          Continue
        </Button>
        <Button
          type="button"
          variant="link"
          busy={send.isPending}
          onClick={() => {
            verify.reset();
            send.mutate();
          }}
        >
          Send a new code
        </Button>
        <Button
          type="button"
          variant="link"
          onClick={() => {
            verify.reset();
            setSent(null);
          }}
        >
          Change the email
        </Button>
      </form>
      <p className="note centred">No email? Ask the owner to check the address they added.</p>
    </AuthPage>
  );
}
