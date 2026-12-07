import type { ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";

import { KartaaMark } from "./KartaaMark";
import { KartaaWordmark } from "./KartaaWordmark";

/**
 * The frame of every signed-out page (mocks v16): the brand row, one white card on a light grey
 * page, and the India-only line and a Help link (#615) under it. `wide` is the 720px column used by sign-up.
 */
export function AuthPage({ children, wide = false, busy }: { children: ReactNode; wide?: boolean; busy?: boolean }) {
  const onHelp = useLocation().pathname === "/help";
  return (
    <main className={wide ? "page page-auth page-auth-wide" : "page page-auth"} aria-busy={busy || undefined}>
      <div className="brand">
        <KartaaMark size={28} />
        <KartaaWordmark height={20} />
      </div>
      <div className="auth-card">{children}</div>
      <p className="auth-foot">
        Your data stays in India.
        {!onHelp && (
          <>
            {" · "}
            <Link to="/help">Help</Link>
          </>
        )}
      </p>
    </main>
  );
}
