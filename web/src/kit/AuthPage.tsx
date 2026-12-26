import type { ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";

import { KartaaMark } from "./KartaaMark";
import { KartaaWordmark } from "./KartaaWordmark";
import { TEAM_SITE } from "../site";

/** The five sign-up steps, as the side panel and the rail name them. */
const STEPS = [
  ["Create your account", "Email and a password."],
  ["Confirm your email", "A 6-digit code we email you."],
  ["Add your business", "Your GSTIN and address."],
  ["Say what you need", "GST returns, invoices, or both."],
  ["Your turnover", "It decides which GST rules apply."],
] as const;

function Tick() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </svg>
  );
}

/** Three facts about Kartaa at the foot of the side panel. The icons are decoration. */
function TrustLines() {
  return (
    <ul className="auth-trust">
      <li>
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
          <path d="M12 21s7-5.2 7-11a7 7 0 10-14 0c0 5.8 7 11 7 11z" />
          <circle cx="12" cy="10" r="2.5" />
        </svg>
        Your data is stored in India.
      </li>
      <li>
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
          <rect x="5" y="10" width="14" height="10" rx="2" />
          <path d="M8 10V7a4 4 0 018 0v3" />
        </svg>
        Kartaa never asks for your GST portal password.
      </li>
      <li>
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
          <circle cx="11" cy="11" r="6.5" />
          <path d="M16 16l4.5 4.5" />
        </svg>
        Kartaa prepares. You review and file.
      </li>
    </ul>
  );
}

function Done() {
  return (
    <svg viewBox="0 0 24 24" focusable="false">
      <circle cx="12" cy="12" r="11" />
      <path d="M7 12.5l3.2 3.2L17 9" />
    </svg>
  );
}

/**
 * A small drawing of the path through Kartaa (#761), the same as the front page's (landing/index.template.html): two equal
 * starting points, invoices made in Kartaa and sales from elsewhere, come out as the same GSTR-1;
 * the same sales go on to GSTR-3B with the tax credit from your purchase bills; GSTR-2B is a
 * check on those bills, beside that line and not part of it; once a year the filed months add up to GSTR-9. Only switched-on features are drawn. Decoration, so hidden from screen readers.
 */
function FlowScene() {
  return (
    <div className="auth-flow" aria-hidden="true">
      <svg width="420" height="262" viewBox="0 0 420 262" focusable="false">
        <path d="M128,26 C148,26 140,61 158,61" />
        <path d="M128,96 C148,96 140,61 158,61" />
        <path d="M206,61 L292,61" />
        <path className="buy" d="M128,189 C226,189 206,150 292,150" />
        <path className="buy" d="M128,233 L146,233" />
        <path d="M356,83 L356,128" />
        <path d="M356,172 L356,218" />
      </svg>
      <span className="auth-dot d1" />
      <span className="auth-dot d2" />
      <span className="auth-dot d3" />
      <span className="auth-dot d4" />
      <span className="auth-dot d5" />
      <span className="auth-dot d6" />
      <span className="auth-dot d7" />
      <span className="auth-src auth-from s1">
        <b>Invoices</b>
        <small>made in Kartaa</small>
      </span>
      <span className="auth-src auth-from s2">
        <b>Sales</b>
        <small>from elsewhere</small>
      </span>
      <span className="auth-src s4">Purchase bills</span>
      <span className="auth-src s5">GSTR-2B</span>
      <span className="auth-hub">
        <KartaaMark size={30} />
      </span>
      <span className="auth-match">Checks your bills</span>
      <span className="auth-out o1">
        <Done />
        <span>
          <b>GSTR-1</b>
          <small>Sales return</small>
        </span>
      </span>
      <span className="auth-out o2">
        <Done />
        <span>
          <b>GSTR-3B</b>
          <small>Summary return</small>
        </span>
      </span>
      <span className="auth-out o3">
        <Done />
        <span>
          <b>GSTR-9</b>
          <small>Once a year</small>
        </span>
      </span>
    </div>
  );
}

/**
 * The narrow strip beside sign-up steps 3 to 5 and the signed-out Help page (Look C, #685): the mark, and with
 * `step` the step dots. The wide panel would not leave those screens room to fit one laptop screen.
 */
export function StepRail({ step }: { step?: number }) {
  return (
    <aside className="auth-rail" aria-label="Kartaa">
      <Link to="/" reloadDocument aria-label="Kartaa home">
        <KartaaMark size={34} />
      </Link>
      {step !== undefined && (
        <ol aria-label="Sign-up steps">
          {STEPS.map(([title], i) => (
            <li key={title} className={i + 1 < step ? "done" : i + 1 === step ? "now" : undefined} aria-current={i + 1 === step ? "step" : undefined}>
              {i + 1 < step ? <Tick /> : <span aria-hidden="true">{i + 1}</span>}
              <span className="visually-hidden">
                Step {i + 1}: {title}
                {i + 1 < step ? " (done)" : ""}
              </span>
            </li>
          ))}
        </ol>
      )}
    </aside>
  );
}

/**
 * The frame of every signed-out page (Look C, #685): a grid-paper side panel and the page's own content beside
 * it, with the India-only line, a Help link (#615) and the Privacy and Terms links (#718) under it. The side panel says "welcome" with a small flow
 * drawing (sign-in, reset, invitations), lists the sign-up steps (`side="steps"` with `step`), or shrinks to
 * a rail (`side="rail"`). On a phone the brand and the welcome line sit above
 * the form, and the drawing and the facts under it (#803); the sign-up panel keeps only its brand row there. Links to "/" load the page afresh
 * (`reloadDocument`): the front page is a separate static site, and inside the app "/" only leads back to sign-in. `wide` is the 720px column.
 */
export function AuthPage({
  children,
  wide = false,
  busy,
  side = "welcome",
  step,
}: {
  children: ReactNode;
  wide?: boolean;
  busy?: boolean;
  side?: "welcome" | "steps" | "rail";
  step?: number;
}) {
  const onHelp = useLocation().pathname === "/help";
  if (TEAM_SITE) {
    // The internal area says nothing about itself to someone who isn't signed in (D-187).
    return (
      <main className="page page-auth" aria-busy={busy || undefined}>
        <div className="auth-card">{children}</div>
      </main>
    );
  }
  return (
    <div className={side === "rail" ? "auth auth-with-rail" : "auth"}>
      {side === "rail" ? (
        <StepRail step={step} />
      ) : (
        <aside className={side === "welcome" ? "auth-side auth-welcome" : "auth-side"} aria-label="About Kartaa">
          <Link to="/" reloadDocument className="brand" aria-label="Kartaa home">
            <KartaaMark size={30} />
            <KartaaWordmark height={22} />
          </Link>
          <div className="auth-pitch">
            {side === "steps" ? (
              <>
                <p className="auth-headline">Pick what you need. Change it any time.</p>
                <ol className="auth-steps">
                  {STEPS.map(([title, sub], i) => (
                    <li key={title} className={i + 1 < (step ?? 1) ? "done" : i + 1 === (step ?? 1) ? "now" : undefined} aria-current={i + 1 === (step ?? 1) ? "step" : undefined}>
                      <span className="n">{i + 1 < (step ?? 1) ? <Tick /> : i + 1}</span>
                      <span>
                        <b>{title}</b>
                        <span>{sub}</span>
                      </span>
                    </li>
                  ))}
                </ol>
                <p className="auth-free">Free during our launch. No card needed.</p>
              </>
            ) : (
              <>
                <p className="auth-headline">Welcome back to Kartaa.</p>
                <FlowScene />
              </>
            )}
          </div>
          <TrustLines />
        </aside>
      )}
      <main className={wide ? "page page-auth page-auth-wide" : "page page-auth"} aria-busy={busy || undefined}>
        <div className="auth-card">{children}</div>
        <p className="auth-foot">
          Your data stays in India.
          {!onHelp && (
            <>
              {" · "}
              <Link to="/help">Help</Link>
            </>
          )}
          {" · "}
          <Link to="/privacy">Privacy</Link>
          {" · "}
          <Link to="/terms">Terms</Link>
        </p>
      </main>
    </div>
  );
}
