import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { keepCameFrom } from "../../auth/cameFrom";
import { withStart } from "../../auth/startIntent";
import { sendVisit } from "../../auth/visit";
import { NO_CHOICES, type SignupChoices } from "../../consent";
import { CodeStep } from "./CodeStep";
import { EmailStep } from "./EmailStep";

// Step 2 is the same /signup URL with the email in history.state, never in a query string,
// so it stays out of browser history and access logs (RM-4.1 row 13). history.state
// survives a reload; the password does not, because it lives only in this component.
// The two boxes ride along, so the account is made with the answers given on step 1 (#833).
type CodeState = { email: string; sentAt: number; choices: SignupChoices };

function codeState(state: unknown): CodeState | null {
  const s = state as Partial<CodeState> | null;
  if (!s || typeof s.email !== "string" || typeof s.sentAt !== "number" || !s.choices?.terms) return null;
  return { email: s.email, sentAt: s.sentAt, choices: s.choices };
}

export function SignupPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [choices, setChoices] = useState(NO_CHOICES);
  const step2 = codeState(location.state);
  useEffect(() => sendVisit("/signup"), []); // one count per page load, for the team's visit numbers (D-196)
  // #624: keeps ?start=marketplace through both steps, and the campaign tags for the sign-up's "came from"
  const here = keepCameFrom(withStart("/signup", location.search), location.search);

  if (!step2) {
    return (
      <EmailStep
        initialEmail={email}
        initialPassword={password}
        choices={choices}
        onChoices={setChoices}
        onSent={(sentTo, chosen) => {
          setEmail(sentTo);
          setPassword(chosen);
          navigate(here, { state: { email: sentTo, sentAt: Date.now(), choices } satisfies CodeState });
        }}
      />
    );
  }
  return (
    <CodeStep
      email={step2.email}
      sentAt={step2.sentAt}
      password={password}
      choices={step2.choices}
      onResent={(sentAt) => navigate(here, { replace: true, state: { ...step2, sentAt } satisfies CodeState })}
      onBack={() => {
        setEmail(step2.email);
        setChoices(step2.choices);
        navigate(here, { replace: true, state: null });
      }}
      onPasswordChange={setPassword}
    />
  );
}
