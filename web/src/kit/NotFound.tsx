import { Link } from "react-router-dom";

import { TEAM_SITE } from "../site";

// One page for "doesn't exist" and "not yours" alike, so it reveals nothing (LLD-1 §11.2).
export function NotFound() {
  return (
    <main className="page">
      <h1>We couldn't find that page</h1>
      <p>The link may be wrong, or it belongs to a business you don't have access to.</p>
      {TEAM_SITE ? <Link to="/">Go to the first page</Link> : <Link to="/businesses">Go to your businesses</Link>}
    </main>
  );
}
