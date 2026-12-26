import { useMutation } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { api, call } from "../../api/client";
import type { components } from "../../api/schema";
import { errorText, type ApiError } from "../../api/errors";
import { cameFrom } from "../../auth/cameFrom";
import { startSession } from "../../auth/session";
import { withStart } from "../../auth/startIntent";
import type { SignupChoices } from "../../consent";
import { AuthPage } from "../../kit/AuthPage";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { DemoNote } from "../../kit/DemoNote";
import { Field } from "../../kit/Field";
import { OtpInput } from "../../kit/OtpInput";
import { StepProgress } from "../../kit/StepProgress";

type Verified = components["schemas"]["SignedUpOut"];

const CODE_TTL_MS = 10 * 60 * 1000; // auth.code_ttl_minutes; the server decides, this is the countdown

type Props = {
  email: string;
  sentAt: number;
  password: string;
  choices: SignupChoices;
  onResent: (sentAt: number) => void;
  onBack: () => void;
  onPasswordChange: (password: string) => void;
};

export function useNow() {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

export function countdown(ms: number) {
  const s = Math.ceil(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function CodeStep({ email, sentAt, password, choices, onResent, onBack, onPasswordChange }: Props) {
  const navigate = useNavigate();
  const location = useLocation();
  const now = useNow();
  const [code, setCode] = useState("");
  const [incomplete, setIncomplete] = useState<string>();
  // After a reload the password is gone [RM41-12]: ask for it again rather than start over.
  const [reloaded] = useState(password === "");

  const verify = useMutation<Verified, ApiError>({
    mutationFn: () =>
      call(
        () =>
          api.POST("/api/v1/auth/signup/verify", {
            body: {
              email,
              code,
              password,
              terms_version: choices.terms,
              tips: choices.tips,
              came_from: cameFrom(location.search, document.referrer, window.location.hostname),
            },
          }),
        { refresh: false },
      ),
    onSuccess: (done) => {
      startSession(done.access_token, done.expires_in);
      navigate(withStart("/onboarding/business", location.search), { replace: true }); // drops the entry holding the email
    },
  });
  const resend = useMutation<unknown, ApiError>({
    mutationFn: () => call(() => api.POST("/api/v1/auth/signup", { body: { email, password } }), { refresh: false }),
    onSuccess: () => {
      setCode("");
      onResent(Date.now());
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const missing = !password ? "Enter your password." : code.length < 6 ? "Enter all 6 digits." : undefined;
    setIncomplete(missing);
    if (!missing) {
      resend.reset(); // each action clears the other's old error, so a stale one can't mask it
      verify.mutate();
    }
  };

  const error = verify.error ?? resend.error;
  const passwordError = error?.field === "password" ? errorText(error) : !password ? incomplete : undefined;
  const codeError = error?.code === "code_not_accepted" ? errorText(error) : password ? incomplete : undefined;
  // A code check that got no answer may still have succeeded on the server, so the usual "try again" would press a
  // spent code: say what to do instead.
  const bannerError =
    verify.error?.status === 0 && error === verify.error
      ? "We didn't hear back in time. If you are not taken to the next step, send a new code and try again."
      : error && (!error.field || error.code === "terms_required") && error.code !== "code_not_accepted"
        ? errorText(error)
        : undefined;
  const left = Math.min(CODE_TTL_MS, sentAt + CODE_TTL_MS - now);

  return (
    <AuthPage side="steps" step={2}>
      <StepProgress step={2} title="Check your email" />
      <form onSubmit={submit} noValidate>
        <div className="card stack">
        <DemoNote />
        {bannerError && <Banner tone="error">{bannerError}</Banner>}
        {resend.isSuccess && !error && <Banner>We sent a new code. Earlier codes no longer work.</Banner>}
        <p>
          Enter the code we sent to <strong>{email}</strong>.
        </p>
        {(reloaded || error?.field === "password") && (
          <Field
            label="Password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => onPasswordChange(e.target.value)}
            hint={reloaded ? "Enter your password again. We don't keep it when the page reloads." : undefined}
            error={passwordError}
          />
        )}
        <OtpInput value={code} onChange={setCode} error={codeError} errorId="code-error" />
        {codeError && (
          <p id="code-error" className="error">
            {codeError}
          </p>
        )}
        <p className="note">
          {left > 0 ? `Code expires in ${countdown(left)}.` : "This code has expired. Send a new code."}
        </p>
        <Button type="button" variant="link" busy={resend.isPending} onClick={() => {
            verify.reset();
            if (!password) {
              setIncomplete("Enter your password again first. We check it before we send a new code.");
              return;
            }
            resend.mutate();
          }}>
          Send a new code
        </Button>
        <p className="note">The code works for 10 minutes. After 5 wrong tries it stops working and you can ask for a new one.</p>
        </div>
        <div className="actions">
          <Button type="button" variant="secondary" onClick={onBack}>
            Back
          </Button>
          <Button type="submit" busy={verify.isPending} className="btn-block-phone">
            Create account
          </Button>
        </div>
      </form>
    </AuthPage>
  );
}
