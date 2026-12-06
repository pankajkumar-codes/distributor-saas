import { useQuery } from "@tanstack/react-query";

export type Features = { client_workspace: boolean };

export const FEATURES_KEY = ["me", "features"] as const;
export const FEATURES_OFF: Features = { client_workspace: false };

/**
 * Server switches that show or hide a screen: the `features` of GET /me/businesses, which useMyBusinesses
 * stores here each time it reads that route, so this never asks the server itself. While a switch is off the
 * server also refuses its routes, so hiding is never the control. Anything but a clear yes counts as off.
 */
export function useFeatures(): Features {
  const q = useQuery<Features>({ queryKey: FEATURES_KEY, queryFn: () => FEATURES_OFF, enabled: false, staleTime: Infinity });
  return q.data ?? FEATURES_OFF;
}
