import { Link } from "react-router-dom";

import { AuthPage } from "../../kit/AuthPage";
import { OPERATOR, PRIVACY, TERMS, type Block, type LegalDoc } from "./legalContent";
import "./legal.css";

function BlockView({ block }: { block: Block }) {
  if (typeof block === "string") return <p>{block}</p>;
  if ("list" in block) {
    return (
      <ul>
        {block.list.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    );
  }
  return (
    <dl>
      {block.pairs.map(([what, data]) => (
        <div key={what}>
          <dt>{what}</dt>
          <dd>Uses: {data}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * The public legal pages (#718): /privacy and /terms, open to anyone, in the signed-out frame like /help. Static
 * text from legalContent.ts; nothing is fetched. Sign-up, the signed-out footer, the app's sidebar and the landing
 * page's footer link here.
 */
export function LegalPage({ which }: { which: "privacy" | "terms" }) {
  const doc: LegalDoc = which === "privacy" ? PRIVACY : TERMS;
  const other = which === "privacy" ? { to: "/terms", label: TERMS.title } : { to: "/privacy", label: PRIVACY.title };
  return (
    <AuthPage wide side="rail">
      <article className="legal">
        <h1>{doc.title}</h1>
        <p className="ph-sub">
          Last updated: {OPERATOR.updated}. See also our <Link to={other.to}>{other.label}</Link>.
        </p>
        {doc.intro.map((b, i) => (
          <BlockView key={i} block={b} />
        ))}
        {doc.sections.map((s) => (
          <section key={s.id} aria-labelledby={`${which}-${s.id}`}>
            <h2 id={`${which}-${s.id}`}>{s.title}</h2>
            {s.blocks.map((b, i) => (
              <BlockView key={i} block={b} />
            ))}
          </section>
        ))}
      </article>
      <p className="help-back">
        <Link to="/" reloadDocument>Back to Kartaa</Link>
      </p>
    </AuthPage>
  );
}
