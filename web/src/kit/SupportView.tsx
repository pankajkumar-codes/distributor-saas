import { useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useParams } from "react-router-dom";

import type { Membership } from "../auth/landing";
import { isSupport } from "../auth/roles";

/**
 * The grant this business is open under, when it is our support team looking at it (D-195), else undefined. Read from the
 * list the page has already loaded, as the top bar does, so asking costs nothing. The server refuses every write and every
 * file either way: this only keeps what can't be used off the screen.
 */
export function useSupportView(): Membership | undefined {
  const { businessId } = useParams();
  const mine = useQueryClient().getQueryData<Membership[]>(["me", "businesses"])?.find((b) => b.business_id === businessId);
  return mine && isSupport(mine) ? mine : undefined;
}

/** What only the business's own people can use: buttons that change something or hand out a file. */
export function MembersOnly({ children, instead = null }: { children: ReactNode; instead?: ReactNode }) {
  return <>{useSupportView() ? instead : children}</>;
}
