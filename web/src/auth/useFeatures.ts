import { useQuery } from "@tanstack/react-query";

import type { components } from "../api/schema";

export type Features = components["schemas"]["Features"];

export const FEATURES_KEY = ["me", "features"] as const;
export const FEATURES_OFF: Features = {
  client_workspace: false,
  live_invoices: false,
  payments: false,
  gstr2b: false,
  signature: false,
  bill_reader: false,
  amazon_returns: false,
  due_reminders: false,
  data_export: false,
  account_closure: false,
  annual_return: false,
  annual_files: false,
};

/**
 * Server switches that show or hide a screen: the `features` of GET /me/businesses, which useMyBusinesses
 * stores here each time it reads that route, so this never asks the server itself. While a switch is off the
 * server also refuses its routes, so hiding is never the control. Anything but a clear yes counts as off,
 * including a field an older server does not send.
 */
export function useFeatures(): Features {
  const q = useQuery<Partial<Features>>({ queryKey: FEATURES_KEY, queryFn: () => FEATURES_OFF, enabled: false, staleTime: Infinity });
  const got = q.data ?? {};
  return Object.fromEntries(Object.entries(FEATURES_OFF).map(([k]) => [k, got[k as keyof Features] === true])) as Features;
}
