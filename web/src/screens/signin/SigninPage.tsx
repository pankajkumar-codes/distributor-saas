import { useMutation } from "@tanstack/react-query";
import { useEffect, useState, useSyncExternalStore, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";

import { api, call } from "../../api/client";
import type { components } from "../../api/schema";
import { errorText, type ApiError } from "../../api/errors";
import { safeNext } from "../../auth/AuthProvider";
import { landingPath } from "../../auth/landing";
import { onSignOutNotice, signOutNotice, startSession } from "../../auth/session";
import { sendVisit } from "../../auth/visit";
import { AuthPage } from "../../kit/AuthPage";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Field } from "../../kit/Field";
import { TEAM_SITE } from "../../site";
import { SessionActiveStep } from "./SessionActiveStep";
import { TotpStep } from "./TotpStep";

export type SignedIn = components["schemas"]["SignedInOut"];
type SessionActive = components["schemas"]["SessionActiveOut"];
export type SigninReply = SignedIn | SessionActive | components["schemas"]["TotpStepOut"];

/**
 * /signin, then the authenticator-app step on the same URL. The TOTP challenge and the
 * email stay in component memory only: a reload starts sign-in again rather than keep the
 * provider's session string anywhere the browser persists (LLD-1 L1-7).
 */
export function SigninPage() {
  const navigate = useNavigate();
  useEffect(() => sendVisit("/signin"), []); // one count per page load, for the team's visit numbers (D-196)
  const [params] = useSearchParams();
  const passwordReset = Boolean((useLocation().state as { passwordReset?: unknown } | null)?.passwordReset);
  const notice = useSyncExternalStore(onSignOutNotice, signOutNotice);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [challenge, setChallenge] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const [pending, setPending] = useState<string | null>(null); // the token of a sign-in waiting for the one-session answer
  const [kept, setKept] = useState(false);
  const [missing, setMissing] = useState<{ email?: string; password?: string }>({});

  const done = (reply: SignedIn) => {
    startSession(reply.access_token, reply.expires_in);
    navigate(safeNext(params.get("next")) ?? landingPath(reply.memberships), { replace: true });
  };

  // The answer to a sign-in or its code: the next step, or the session.
  const handle = (reply: SigninReply) => {
    if (!("step" in reply)) done(reply);
    else if (reply.step === "totp") setChallenge(reply.challenge);
    else {
      setChallenge(null);
      setPending(reply.access_token);
    }
  };

  const signin = useMutation<SigninReply, ApiError>({
    mutationFn: () =>
      call(() => api.POST("/api/v1/auth/signin", { body: { email: email.trim(), password } }), {
        refresh: false,
      }),
    onMutate: () => {
      setExpired(false);
      setKept(false);
    },
    onSuccess: (reply) => {
      setPassword(""); // not needed past this point
      handle(reply);
    },
  });

  if (pending) {
    return (
      <SessionActiveStep
        token={pending}
        onContinue={(reply) => {
          setPending(null);
          done(reply);
        }}
        onKeepOther={() => {
          setPending(null);
          setKept(true);
        }}
        onExpired={() => {
          setPending(null);
          setExpired(true);
        }}
      />
    );
  }

  if (challenge) {
    return (
      <TotpStep
        email={email.trim()}
        challenge={challenge}
        onChallenge={setChallenge}
        onDone={handle}
        onExpired={() => {
          setChallenge(null);
          setExpired(true);
        }}
      />
    );
  }

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const empty = {
      email: email.trim() ? undefined : "Enter your email.",
      password: password ? undefined : "Enter your password.",
    };
    setMissing(empty);
    if (!empty.email && !empty.password) signin.mutate();
  };

  const error = signin.error;
  return (
    <AuthPage>
      <h1>Sign in</h1>
      <form onSubmit={submit} noValidate className="card stack">
        {notice === "timed_out" && <Banner>Your session timed out. Please sign in again.</Banner>}
        {notice === "not_ended" && (
          <Banner>
            We could not end your session on our server. If this computer is shared, close the browser. We will try once more in the background.
          </Banner>
        )}
        {notice === "still_not_ended" && <Banner>We still could not end your session on our server. If this computer is shared, close the browser.</Banner>}
        {notice === "ended_later" && <Banner>We have now cleared your sign-in on this computer.</Banner>}
        {notice === "login_deleted" && <Banner>Your login is deleted. We've emailed you to confirm it.</Banner>}
        {passwordReset && !error && <Banner>Your password is changed, and you're signed out everywhere. Sign in with the new password.</Banner>}
        {expired && <Banner tone="error">That took too long. Sign in again.</Banner>}
        {kept && <Banner>You are still signed in on the other browser. This sign-in was cancelled.</Banner>}
        {error && !error.field && <Banner tone="error">{errorText(error)}</Banner>}
        <Field
          label="Email"
          type="email"
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={missing.email ?? (error?.field === "email" ? errorText(error) : undefined)}
        />
        <Field
          label="Password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={missing.password}
        />
        <p className="note forgot">
          <Link to="/reset" state={{ email: email.trim() }}>
            Forgot your password?
          </Link>
        </p>
        <Button type="submit" busy={signin.isPending} className="btn-block">
          Sign in
        </Button>
      </form>
      <p className="note centred">
        {TEAM_SITE ? (
          <>
            First time here? <Link to="/setup">Set up your account</Link>
          </>
        ) : (
          <>
            New here? <Link to="/signup">Create an account</Link>
          </>
        )}
      </p>
    </AuthPage>
  );
}
