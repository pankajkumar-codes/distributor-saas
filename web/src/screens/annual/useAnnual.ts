import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";

export type Years = components["schemas"]["AnnualYearsOut"];
export type Year = components["schemas"]["AnnualYearOut"];
export type YearDetail = components["schemas"]["AnnualYearDetailOut"];
export type Line = components["schemas"]["AnnualLineOut"];
export type Band = components["schemas"]["AnnualTurnoverIn"]["band"];

export const annualKey = (businessId: string) => ["b", businessId, "annual-returns"];
const path = (businessId: string, fy: string) => ({ business_id: businessId, fy });

/**
 * The financial years with their annual return status (#706). The server answers 404 while the switch
 * `filing.gstr9.enabled` is off: callers show the not-found page.
 */
export function useAnnualYears(businessId: string, enabled = true) {
  return useQuery<Years, ApiError>({
    queryKey: [...annualKey(businessId), "years"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/annual-returns", { params: { path: { business_id: businessId } } })),
    enabled: enabled && Boolean(businessId),
    retry: (count, e) => e.status !== 404 && count < 2,
  });
}

export function useAnnualYear(businessId: string, fy: string, enabled = true) {
  return useQuery<YearDetail, ApiError>({
    queryKey: [...annualKey(businessId), "year", fy],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/annual-returns/{fy}", { params: { path: path(businessId, fy) } })),
    enabled: enabled && Boolean(businessId && fy),
    retry: (count, e) => e.status !== 404 && count < 2,
  });
}

/** Every write answers with the year as it now is, so the screen shows it at once and the list is read again. */
function useYearWrite<T>(businessId: string, fy: string, send: (body: T) => Promise<YearDetail>) {
  const qc = useQueryClient();
  return useMutation<YearDetail, ApiError, T>({
    mutationFn: send,
    onSuccess: (year) => {
      qc.setQueryData([...annualKey(businessId), "year", fy], year);
      void qc.invalidateQueries({ queryKey: [...annualKey(businessId), "years"] });
    },
  });
}

export const useDeclareTurnover = (businessId: string, fy: string) =>
  useYearWrite<Band>(businessId, fy, (band) =>
    call(() => api.POST("/api/v1/b/{business_id}/annual-returns/{fy}/turnover", { params: { path: path(businessId, fy) }, body: { band } })),
  );

export const useMarkAnnualFiled = (businessId: string, fy: string) =>
  useYearWrite<{ filed_on: string; arn: string }>(businessId, fy, (body) =>
    call(() => api.POST("/api/v1/b/{business_id}/annual-returns/{fy}/filed", { params: { path: path(businessId, fy) }, body })),
  );

export const useMarkNotRequired = (businessId: string, fy: string) =>
  useYearWrite<void>(businessId, fy, () =>
    call(() => api.POST("/api/v1/b/{business_id}/annual-returns/{fy}/not-required", { params: { path: path(businessId, fy) } })),
  );

export const useReopenAnnual = (businessId: string, fy: string) =>
  useYearWrite<string>(businessId, fy, (reason) =>
    call(() => api.POST("/api/v1/b/{business_id}/annual-returns/{fy}/reopen", { params: { path: path(businessId, fy) }, body: { reason } })),
  );

/** Keep the year's uploaded files (true), or allow Kartaa to delete them after the annual return (false). */
export const useKeepAnnualFiles = (businessId: string, fy: string) =>
  useYearWrite<boolean>(businessId, fy, (keep) =>
    call(() => api.POST("/api/v1/b/{business_id}/annual-returns/{fy}/keep-files", { params: { path: path(businessId, fy) }, body: { keep } })),
  );

/** GET …/excel: a 60-second link to the worksheet as an Excel file, opened as a download. */
export function useAnnualExcel(businessId: string, fy: string) {
  return useMutation<components["schemas"]["AnnualExcelOut"], ApiError, void>({
    mutationFn: () => call(() => api.GET("/api/v1/b/{business_id}/annual-returns/{fy}/excel", { params: { path: path(businessId, fy) } })),
    onSuccess: (file) => window.location.assign(file.url),
  });
}
