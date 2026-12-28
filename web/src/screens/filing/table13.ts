import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { returnKey } from "./returns";

export type Table13 = components["schemas"]["Table13Out"];
export type DocRow = components["schemas"]["DocRowOut"];
export type DocRowIn = components["schemas"]["DocRowIn"];

const path = (businessId: string, instanceId: string) => ({ business_id: businessId, instance_id: instanceId });

/** The kinds of document a person may add by hand (the server's list; the labels come back with each row). */
export const NATURES: { value: number; label: string }[] = [
  { value: 1, label: "Invoices for outward supply" },
  { value: 2, label: "Invoices for inward supply from an unregistered person" },
  { value: 3, label: "Revised invoice" },
  { value: 4, label: "Debit note" },
  { value: 5, label: "Credit note" },
  { value: 6, label: "Receipt voucher" },
  { value: 7, label: "Payment voucher" },
  { value: 8, label: "Refund voucher" },
  { value: 9, label: "Delivery challan for job work" },
  { value: 10, label: "Delivery challan for supply on approval" },
  { value: 11, label: "Delivery challan in case of liquid gas" },
  { value: 12, label: "Delivery challan in other cases" },
];

/** GET …/table13: the series found in the return's documents, with earlier edits laid over them. */
export function useTable13(businessId: string, instanceId: string, enabled: boolean) {
  return useQuery<Table13, ApiError>({
    queryKey: [...returnKey(businessId, instanceId), "table13"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/returns/{instance_id}/table13", { params: { path: path(businessId, instanceId) } })),
    enabled,
    retry: false,
  });
}

/** PUT …/table13: confirm the rows as the next version. The return is read again so its gate (check C-08) updates. */
export function useConfirmTable13(businessId: string, instanceId: string) {
  const queryClient = useQueryClient();
  return useMutation<Table13, ApiError, DocRowIn[]>({
    mutationFn: (rows) => call(() => api.PUT("/api/v1/b/{business_id}/returns/{instance_id}/table13", { params: { path: path(businessId, instanceId) }, body: { rows } })),
    onSuccess: () => Promise.all([queryClient.invalidateQueries({ queryKey: returnKey(businessId, instanceId) }), queryClient.invalidateQueries({ queryKey: ["b", businessId, "returns"] })]),
  });
}

export type Draft = { key: number; nature: number; from_no: string; to_no: string; total: string; cancelled: string; counted: boolean; manual: boolean; source: DocRow["source"]; label: string; missing: number; ca: boolean };

export const toDraft = (r: DocRow, key: number): Draft => ({
  key, nature: r.nature, from_no: r.from_no, to_no: r.to_no, total: String(r.total_issued), cancelled: String(r.cancelled), counted: r.counted, manual: r.manual, source: r.source, label: r.nature_label, missing: r.missing, ca: r.needs_ca_check,
});

const COUNT = /^\d{1,8}$/;
const NUMBER = /^[A-Za-z0-9/-]{1,16}$/;

/** A number's text before its final run of digits, and that run: `INV/26-27/0001` is ["INV/26-27/", "0001"] (the server's split). */
export function splitNumber(n: string): [string, string] {
  const m = /(\d+)$/.exec(n);
  return m ? [n.slice(0, m.index), m[1]] : [n, ""];
}

type Span = { series: string; lo: number; hi: number };

/** The numbers a row's range holds, or null when from and to can't make a range (the problem says why). */
function span(d: Draft): Span | null {
  const [p1, d1] = splitNumber(d.from_no.trim());
  const [p2, d2] = splitNumber(d.to_no.trim());
  if (!d1 || !d2) return d.from_no.trim() === d.to_no.trim() ? { series: `${d.from_no.trim()}#0`, lo: 0, hi: 0 } : null;
  if (p1 !== p2 || d1.length !== d2.length) return null;
  return { series: `${p1}#${d1.length}`, lo: Number(d1), hi: Number(d2) };
}

/** What the server would refuse, said before the button is pressed (the server still has the last word, #904). */
export function problem(d: Draft): string | null {
  const from = d.from_no.trim();
  const to = d.to_no.trim();
  if (!NUMBER.test(from) || !NUMBER.test(to)) return "The from and to numbers must be 1 to 16 letters, digits, - or /.";
  if (!COUNT.test(d.total) || !COUNT.test(d.cancelled)) return "Total and cancelled must be whole numbers.";
  if (Number(d.cancelled) > Number(d.total)) return "Cancelled cannot be more than the total.";
  const s = span(d);
  if (s === null) return `${from} and ${to} aren't one series: they must start the same way and end in the same number of digits.`;
  if (s.hi < s.lo) return `The to number ${to} is before the from number ${from}.`;
  const room = s.hi - s.lo + 1;
  if (Number(d.total) > room) return `From ${from} to ${to} holds ${room === 1 ? "1 number" : `${room} numbers`}, but Total issued says ${d.total}.`;
  return null;
}

/** Problems between rows: two counted rows that share a number (refused by the server too). By row index, on the later row. */
export function overlaps(rows: Draft[]): (string | null)[] {
  const out: (string | null)[] = rows.map(() => null);
  const seen: { i: number; s: Span }[] = [];
  rows.forEach((r, i) => {
    if (!r.counted || problem(r) !== null) return;
    const s = span(r)!;
    const hit = seen.find((x) => x.s.series === s.series && x.s.lo <= s.hi && s.lo <= x.s.hi);
    if (hit) out[i] = `This row and row ${hit.i + 1} share numbers. One number can be counted only once.`;
    seen.push({ i, s });
  });
  return out;
}

/** Warnings, never blocks: numbers between two counted rows of one series and kind that no row holds (#904). A gap can be
 *  right (a number used for a non-GST bill, or never used), so it is only pointed out. By row index, on the later row. */
export function gaps(rows: Draft[]): (string | null)[] {
  const out: (string | null)[] = rows.map(() => null);
  const groups = new Map<string, { i: number; s: Span }[]>();
  rows.forEach((r, i) => {
    if (!r.counted || problem(r) !== null) return;
    const s = span(r)!;
    if (s.series.endsWith("#0")) return;
    const k = `${r.nature}|${s.series}`;
    groups.set(k, [...(groups.get(k) ?? []), { i, s }]);
  });
  rows.forEach((r, i) => {
    // A range typed by hand that holds more numbers than its total: some numbers inside were not issued, or the total is short.
    if (!r.manual || !r.counted || problem(r) !== null) return;
    const s = span(r)!;
    const room = s.hi - s.lo + 1;
    if (Number(r.total) < room) out[i] = `From ${r.from_no.trim()} to ${r.to_no.trim()} holds ${room} numbers, but Total issued says ${r.total}. That's fine if the others were never issued; otherwise raise the total.`;
  });
  for (const list of groups.values()) {
    list.sort((a, b) => a.s.lo - b.s.lo);
    for (let n = 1; n < list.length; n++) {
      const a = list[n - 1], b = list[n];
      const missing = b.s.lo - a.s.hi - 1;
      if (missing <= 0) continue;
      const width = splitNumber(rows[b.i].from_no.trim())[1].length;
      const prefix = splitNumber(rows[b.i].from_no.trim())[0];
      const name = (v: number) => `${prefix}${String(v).padStart(width, "0")}`;
      const which = missing === 1 ? name(a.s.hi + 1) : `${name(a.s.hi + 1)} to ${name(b.s.lo - 1)}`;
      out[b.i] = `No row holds ${which}. That's fine if ${missing === 1 ? "it was" : "they were"} never issued or not a GST invoice; otherwise add ${missing === 1 ? "it" : "them"}.`;
    }
  }
  return out;
}

export const toBody = (d: Draft): DocRowIn => ({ nature: d.nature, from_no: d.from_no.trim(), to_no: d.to_no.trim(), total_issued: Number(d.total), cancelled: Number(d.cancelled), counted: d.counted, manual: d.manual });
