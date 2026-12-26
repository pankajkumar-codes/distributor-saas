import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Loading } from "../../kit/Loading";

type NumberingOut = components["schemas"]["NumberingOut"];
type SeriesOut = components["schemas"]["SeriesOut"];
type Kind = SeriesOut["kind"];
type Edit = { prefix: string; first: string };

/** "INV" in November 2026 -> "INV/26-11/000001": the number a new series starts with, as the server shows it. */
export function previewNumber(prefix: string, first: number, width: number, scope: string, on: Date): string {
  const digits = String(first).padStart(width, "0");
  if (scope !== "gstin_kind_month") return `${prefix}${digits}`;
  const yy = String(on.getFullYear() % 100).padStart(2, "0");
  const mm = String(on.getMonth() + 1).padStart(2, "0");
  return `${prefix}/${yy}-${mm}/${digits}`;
}

/** What is wrong with a prefix before it is sent, or undefined. The server checks it again. */
export function prefixProblem(prefix: string, maxPrefix: number): string | undefined {
  if (!prefix) return "Enter a prefix, like INV.";
  if (!/^[A-Z0-9]+$/.test(prefix)) return "Use letters and digits only.";
  if (prefix.length > maxPrefix) return `Use at most ${maxPrefix} letters: GST allows 16 characters in a number.`;
  return undefined;
}

const fromSaved = (n: NumberingOut): Record<Kind, Edit> =>
  Object.fromEntries(n.series.map((s) => [s.kind, { prefix: s.prefix, first: String(s.first_number) }])) as Record<Kind, Edit>;

/**
 * Invoice numbering (#461): the prefix of each numbered document type and the invoice series' first number, with the
 * number a new series would start with (D-114: INV/YY-MM/NNNNNN, restarting each month). Anyone who can open Settings can
 * see it; the server decides who can save. Once the platform offers live numbers, the owner turns them on here (#477):
 * one step, confirmed, and not undone.
 */
export function NumberingSection({ businessId, canEdit, isOwner = false }: { businessId: string; canEdit: boolean; isOwner?: boolean }) {
  const queryClient = useQueryClient();
  const key = ["b", businessId, "numbering"];
  const saved = useQuery<NumberingOut, ApiError>({
    queryKey: key,
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/numbering", { params: { path: { business_id: businessId } } })),
  });
  const [edited, setEdited] = useState<Record<Kind, Edit> | null>(null);
  const n = saved.data;
  const shown = edited ?? (n ? fromSaved(n) : null);
  const save = useMutation<NumberingOut, ApiError, Record<Kind, Edit>>({
    mutationFn: (e) =>
      call(() =>
        api.PUT("/api/v1/b/{business_id}/numbering", {
          params: { path: { business_id: businessId } },
          body: Object.fromEntries(
            Object.entries(e).map(([k, v]) => [k, { prefix: v.prefix, first_number: Number(v.first) || 1 }]),
          ) as components["schemas"]["NumberingIn"],
        }),
      ),
    onSuccess: (out) => {
      queryClient.setQueryData(key, out);
      setEdited(null);
    },
  });

  const today = new Date();
  const [confirming, setConfirming] = useState(false);
  const goLive = useMutation<NumberingOut, ApiError, void>({
    mutationFn: () => call(() => api.POST("/api/v1/b/{business_id}/numbering/live", { params: { path: { business_id: businessId } } })),
    onSuccess: (out) => {
      queryClient.setQueryData(key, out);
      setConfirming(false);
    },
  });

  const problems: Partial<Record<Kind, string>> = {};
  if (n && shown) {
    for (const s of n.series) {
      const p = prefixProblem(shown[s.kind].prefix, n.max_prefix_length);
      if (p) problems[s.kind] = p;
      else if (n.series.some((o) => o.kind !== s.kind && shown[o.kind].prefix === shown[s.kind].prefix)) problems[s.kind] = "Each document type needs its own prefix.";
    }
  }
  const firstProblem = shown && !/^[1-9][0-9]{0,5}$/.test(shown.invoice.first) ? "Enter a number from 1 to 999999." : undefined;
  const dirty = Boolean(n && shown && JSON.stringify(shown) !== JSON.stringify(fromSaved(n)));
  const ok = Object.keys(problems).length === 0 && !firstProblem;
  const change = (kind: Kind, part: keyof Edit, value: string) => {
    if (!shown) return;
    if (save.isSuccess || save.isError) save.reset();
    setEdited({ ...shown, [kind]: { ...shown[kind], [part]: part === "prefix" ? value.toUpperCase().trim() : value.trim() } });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (shown && dirty && ok) save.mutate(shown);
  };
  const invoicePrefix = n?.series.find((x) => x.kind === "invoice")?.prefix ?? "INV";
  return (
    // Mocks v16/v18 R.numbering in Look C (#737): the series as one table, then live numbering and the rules side by side.
    <form className="numbering" onSubmit={submit} noValidate>
      <section className="panel" aria-labelledby="numbering">
        <div className="panel-h">
          <h2 id="numbering">Your series</h2>
          {n && <span className="hint">Letters and digits, up to {n.max_prefix_length}</span>}
        </div>
        {saved.isPending && <Loading rows={3} />}
        {saved.isError && (
          <div className="pad">
            <Banner tone="error">We couldn't load this. {errorText(saved.error)}</Banner>
          </div>
        )}
        {n && shown && (
          <table className="rowcards ltable numbering-tbl">
            <thead>
              <tr>
                <th scope="col">Document</th>
                <th scope="col">Prefix</th>
                <th scope="col">First invoice number this financial year</th>
                <th scope="col">Next number looks like</th>
              </tr>
            </thead>
            <tbody>
              {n.series.map((s) => {
                const e = shown[s.kind];
                const first = s.kind === "invoice" ? Number(e.first) || 1 : s.first_number;
                const scoped = n.scope === "gstin_kind_month";
                // Staff review of #463: only the year's first live month uses the first number; every later month starts at 1.
                const note = problems[s.kind]
                  ? undefined
                  : (scoped
                      ? first > 1
                        ? `Each month starts at ${previewNumber(e.prefix, 1, s.width, n.scope, today)}; your first live month this year starts at ${previewNumber(e.prefix, first, s.width, n.scope, today)}`
                        : undefined
                      : `Next new series starts at ${previewNumber(e.prefix, first, s.width, n.scope, today)}`);
                const prefixError = `numbering-${s.kind}-error`;
                return (
                  <tr key={s.kind}>
                    <th scope="row" data-label="Document">
                      {s.label}
                      {!s.issued_in_app && (
                        <span className="sub">Debit notes aren't made in Kartaa yet: issue them in your own series and add it to Table 13.</span>
                      )}
                    </th>
                    <td data-label="Prefix">
                      <input
                        className="prefix-in"
                        aria-label={`${s.label} prefix`}
                        value={e.prefix}
                        maxLength={n.max_prefix_length + 2}
                        autoCapitalize="characters"
                        disabled={!canEdit}
                        aria-invalid={problems[s.kind] ? true : undefined}
                        aria-describedby={problems[s.kind] ? prefixError : undefined}
                        onChange={(ev) => change(s.kind, "prefix", ev.target.value)}
                      />
                      {problems[s.kind] && (
                        <p id={prefixError} className="error">
                          {problems[s.kind]}
                        </p>
                      )}
                    </td>
                    <td data-label="First invoice number this financial year">
                      {s.kind === "invoice" ? (
                        <div className="first-in">
                          <input
                            aria-label="First invoice number this financial year"
                            inputMode="numeric"
                            maxLength={6}
                            value={e.first}
                            disabled={!canEdit}
                            aria-invalid={firstProblem ? true : undefined}
                            aria-describedby="numbering-first-note"
                            onChange={(ev) => change(s.kind, "first", ev.target.value)}
                          />
                          <span id="numbering-first-note" className={firstProblem ? "error" : "hint"}>
                            {firstProblem ?? "Only if you already issued invoices this year in other software and are continuing that count."}
                          </span>
                        </div>
                      ) : (
                        <span className="hint">Starts at {s.first_number}</span>
                      )}
                    </td>
                    <td data-label="Next number looks like">
                      <span className="num">{previewNumber(e.prefix, scoped ? 1 : first, s.width, n.scope, today)}</span>
                      {note && <span className="sub">{note}</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>

      {n && shown && (
        <div className="cols2">
          <section className="panel" aria-labelledby="numbering-live">
            <div className="panel-h">
              <h2 id="numbering-live">Live numbering</h2>
              <span className={n.live ? "chip chip-ok" : "chip chip-warn"}>{n.live ? "On" : "Off: practice numbers"}</span>
            </div>
            <div className="pad">
              <p className="hint">
                {n.live
                  ? "Live numbering is on."
                  : n.live_available
                    ? "Live numbering is off: every invoice is a practice one until you turn it on."
                    : "Live numbering is off: every invoice is a practice one for now."}{" "}
                Each number is the prefix, the month of the document's date and a 6-digit count that starts again each month.
              </p>
              {!n.live && n.live_available && (
                <div className="golive">
                  {!isOwner ? (
                    <p className="hint">Only an owner of this business can turn on live numbering.</p>
                  ) : !confirming ? (
                    <Button type="button" variant="primary" onClick={() => setConfirming(true)}>
                      Turn on live numbering
                    </Button>
                  ) : (
                    <Banner tone="warn">
                      <strong>Turn on live numbering?</strong> From now on your invoices, credit notes and debit notes get real
                      numbers ({previewNumber(invoicePrefix, 1, 6, n.scope, today)} and on), are legal documents for your customers
                      and go into your GST returns. This can't be turned off again.
                      <div className="actions">
                        <Button type="button" variant="primary" busy={goLive.isPending} onClick={() => goLive.mutate()}>
                          Yes, turn on live numbering
                        </Button>
                        <Button type="button" variant="secondary" onClick={() => setConfirming(false)}>
                          Cancel
                        </Button>
                      </div>
                    </Banner>
                  )}
                  {goLive.isError && <Banner tone="error">{errorText(goLive.error)}</Banner>}
                </div>
              )}
            </div>
          </section>
          <section className="panel" aria-labelledby="numbering-rules">
            <div className="panel-h">
              <h2 id="numbering-rules">Rules</h2>
            </div>
            <div className="pad">
              <p className="hint">
                Every number fits GST's 16 characters. Two kinds can't share a prefix. A series already started keeps its prefix; a
                change applies from the next new series.
              </p>
            </div>
          </section>
        </div>
      )}

      {save.isError && <Banner tone="error">{errorText(save.error)}</Banner>}
      {save.isSuccess && <Banner>Saved.</Banner>}
      {n && shown && canEdit && (
        <div className="actions">
          <Button type="submit" busy={save.isPending} disabled={!dirty || !ok}>
            Save numbering
          </Button>
        </div>
      )}
    </form>
  );
}
