import { Link, useParams } from "react-router-dom";

import { useFeatures } from "../../auth/useFeatures";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { AuthPage } from "../../kit/AuthPage";
import { Loading } from "../../kit/Loading";
import { TopBar } from "../../kit/TopBar";
import { supportContact } from "../../support";
import { FILING_STEPS, HELP_INTRO, visibleGroups, type HelpLink } from "./helpContent";
import "./help.css";

/** "Contact support", from the one value the landing page uses too (support.ts). */
export function SupportLine() {
  const c = supportContact();
  if (c.kind === "email") {
    return (
      <p>
        Email us at <a href={`mailto:${c.address}`}>{c.address}</a>. Tell us your business name and what you were trying to do. Never send your
        passwords or your GST portal login.
      </p>
    );
  }
  if (c.kind === "link") {
    return (
      <p>
        <a href={c.href} rel="noopener">
          Contact support
        </a>
        . Never send your passwords or your GST portal login.
      </p>
    );
  }
  if (c.kind === "text") return <p>{c.text}</p>;
  return <p className="help-unset">The support address is not set yet. It will be shown here before Kartaa opens to customers.</p>;
}

function Body({ base, canAsk = false }: { base: string | null; canAsk?: boolean }) {
  const features = useFeatures();
  const groups = visibleGroups(features);
  const go = (l?: HelpLink) =>
    l && base ? (
      <Link className="help-go" to={`${base}${l.to}`}>
        Open {l.label}
      </Link>
    ) : null;
  return (
    <div className="help">
      <h1>Help</h1>
      <p className="ph-sub">{HELP_INTRO}</p>
      <nav className="help-toc" aria-label="On this page">
        <a href="#filing-day">How filing day works</a>
        <a href="#questions">Common questions</a>
        <a href="#contact">Contact support</a>
        {canAsk && base && <Link to={`${base}/help/requests/new`}>Get help with a problem</Link>}
      </nav>

      <section className="panel" aria-labelledby="filing-day">
        <div className="panel-h">
          <h2 id="filing-day">How filing day works</h2>
        </div>
        <ol className="help-steps pad">
          {FILING_STEPS.map((s) => (
            <li key={s.title}>
              <b>{s.title}</b>
              <p>{s.text}</p>
              {go(s.link)}
            </li>
          ))}
        </ol>
      </section>

      <section className="panel" aria-labelledby="questions">
        <div className="panel-h">
          <h2 id="questions">Common questions</h2>
        </div>
        <div className="pad">
          {groups.map((g) => (
            <div key={g.title} className="help-group">
              <h3>{g.title}</h3>
              {g.answers.map((a) => (
                <details key={a.id} id={`q-${a.id}`} className="help-q">
                  <summary>{a.q}</summary>
                  {a.a.map((p, i) => (
                    <p key={i}>{p}</p>
                  ))}
                  {go(a.link)}
                </details>
              ))}
            </div>
          ))}
        </div>
      </section>

      <section className="panel" aria-labelledby="contact">
        <div className="panel-h">
          <h2 id="contact">Contact support</h2>
        </div>
        <div className="pad">
          {canAsk && base && (
            // #812: raise a request inside Kartaa and follow its status and our reply here.
            <div className="help-ask">
              <Link className="btn btn-primary" to={`${base}/help/requests/new`}>
                Get help with a problem
              </Link>
              <Link to={`${base}/help/requests`}>Your support requests</Link>
            </div>
          )}
          <SupportLine />
        </div>
      </section>
    </div>
  );
}

/**
 * Help (#615): how filing day works, common questions and the support contact. Inside a business it sits in the
 * app shell (/b/{id}/help) and its answers link to the screens they name; signed out (/help) it is the same text in
 * the signed-out frame, without links into a business. Nothing on it is fetched but the business list the shell
 * already reads.
 */
export function HelpPage() {
  const { businessId } = useParams();
  if (!businessId) {
    return (
      <AuthPage wide side="rail">
        <Body base={null} />
        <p className="help-back">
          <Link to="/" reloadDocument>Back to Kartaa</Link>
        </p>
      </AuthPage>
    );
  }
  return <BusinessHelp businessId={businessId} />;
}

function BusinessHelp({ businessId }: { businessId: string }) {
  const businesses = useMyBusinesses();
  const mine = businesses.data?.find((b) => b.business_id === businessId);
  return (
    <>
      <TopBar title={mine?.display_name} gstin={mine?.gstin} />
      {businesses.isPending ? (
        <main className="page" aria-busy="true">
          <Loading />
        </main>
      ) : (
        // The switches arrive with the business list, so the answers are chosen once it has loaded (or failed: all off).
        <main className="page">
          <Body base={mine ? `/b/${businessId}` : null} canAsk={Boolean(mine && mine.role !== "support")} />
        </main>
      )}
    </>
  );
}
