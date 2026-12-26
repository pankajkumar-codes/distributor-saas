import { Link } from "react-router-dom";

import { sectionNames } from "../auth/supportSections";
import { useSupportView } from "./SupportView";
import { TopBar } from "./TopBar";

/**
 * A signed-in member opened a page their role does not include. This says so, instead of the
 * "couldn't find that page" shown for a wrong link or a business that is not theirs (that one
 * stays vague on purpose, LLD-1 §11.2: it must not reveal which businesses exist).
 */
export function NoAccess({ businessId }: { businessId: string }) {
  const support = useSupportView();
  if (support) {
    return (
      <>
        <TopBar />
        <main className="page">
          <h1>The customer didn't share this part</h1>
          <p>{support.support_sections?.length ? `They shared ${sectionNames(support.support_sections)}.` : "They haven't chosen what to share yet."} If you need this page to help them, ask them to add it in Settings, Support access.</p>
          <Link to={`/b/${businessId}/home`}>See what they shared</Link>
        </main>
      </>
    );
  }
  return (
    <>
      <TopBar />
      <main className="page">
        <h1>You don't have access to this page</h1>
        <p>Your role in this business doesn't include it. Ask an owner or admin if you need it.</p>
        <Link to={`/b/${businessId}/home`}>Back to Home</Link>
      </main>
    </>
  );
}
