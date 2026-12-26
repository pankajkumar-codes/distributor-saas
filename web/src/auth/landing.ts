import { TEAM_SITE } from "../site";
import type { SupportSection } from "./supportSections";

export type Membership = {
  business_id: string;
  display_name: string;
  gstin: string | null;
  role: string;
  /** Issue #699: the owner asked to close it; read only until erased or undone. */
  closing?: boolean;
  /** Only on a support user's list: when the grant that lets them in ends (LLD-2 §6.2). */
  support_ends_at?: string;
  /** What the owner shared under it (D-195), why, and who gave it. */
  support_sections?: SupportSection[];
  support_reason?: string | null;
  support_given_by?: string | null;
};

/** LLD-1 §11.2: no business → onboarding; one → its Home; more → the picker. Company
 * accounts hold no memberships (AC2-14) and sign in only on their own site, whose "/" picks their page (D-187). */
export function landingPath(memberships: Membership[]): string {
  if (TEAM_SITE) return "/";
  if (memberships.length === 0) return "/onboarding/business";
  if (memberships.length === 1) return `/b/${memberships[0].business_id}/home`;
  return "/businesses";
}
