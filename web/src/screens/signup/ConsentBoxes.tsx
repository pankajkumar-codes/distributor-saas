import { Link } from "react-router-dom";

import { TIPS_SIGNUP, type SignupChoices } from "../../consent";
import { OPERATOR } from "../legal/legalContent";

// A new tab, so what is typed on the form stays. The Android app has no tabs to open.
const newTab = typeof window !== "undefined" && "Capacitor" in window ? {} : { target: "_blank", rel: "noopener" };

/**
 * The two boxes above the sign-up button (#833), alike in size and colour. Tips and offers is optional and starts
 * unticked: agreeing to promotional email has to be the person's own act. The terms box is required, on its own.
 */
export function ConsentBoxes({ value, onChange, error }: { value: SignupChoices; onChange: (v: SignupChoices) => void; error?: string }) {
  return (
    <div className="consent">
      <label>
        <input type="checkbox" checked={value.tips} onChange={(e) => onChange({ ...value, tips: e.target.checked })} />
        <span>{TIPS_SIGNUP}</span>
      </label>
      <label>
        <input
          type="checkbox"
          required
          checked={value.terms !== ""}
          onChange={(e) => onChange({ ...value, terms: e.target.checked ? OPERATOR.version : "" })}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "terms-error" : undefined}
        />
        <span>
          I agree to the <Link to="/terms" {...newTab}>Terms of use</Link> and <Link to="/privacy" {...newTab}>Privacy policy</Link>.
        </span>
      </label>
      {error && (
        <p id="terms-error" className="error">
          {error}
        </p>
      )}
    </div>
  );
}
