import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { uploadsKey } from "./useUpload";

type Outcome = { added: number; waiting: string[]; failed: string[] };

/**
 * One press for every file that is ready, on any card (#853, #937): Pankaj's month had 13 invoice PDFs, each with its own
 * Add to my returns. Each file is still checked and added on its own, by the same server calls as its own button: a
 * file the server says is not ready (a held row to decide, a blocker) is left and named, never forced in.
 */
export function AddAllReady({ businessId, runs }: { businessId: string; runs: { id: string; file: string; name: string }[] }) {
  const queryClient = useQueryClient();
  const keys = useRef(new Map<string, string>()); // one idempotency key per run, kept across a retry
  const [busy, setBusy] = useState(false);
  const [at, setAt] = useState(0); // how far a long list has got (#949)
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const count = new Set(runs.map((r) => r.file)).size; // one file can hold two reports, such as Meesho's sales and returns
  if (runs.length === 0 && !busy && outcome === null) return null;

  const addAll = async () => {
    setBusy(true);
    const done = new Set<string>();
    const out: Outcome = { added: 0, waiting: [], failed: [] };
    for (const [i, { id, file, name }] of runs.entries()) {
      setAt(i + 1);
      const path = { business_id: businessId, run_id: id };
      try {
        const run = await call(() => api.GET("/api/v1/b/{business_id}/runs/{run_id}", { params: { path } }));
        if (run.status !== "staged") continue; // already in the returns, or replaced
        const check = await call(() => api.GET("/api/v1/b/{business_id}/runs/{run_id}/confirm-check", { params: { path } }));
        if (!check.can_confirm || check.changed > 0 || check.included === 0) {
          out.waiting.push(name); // its own card line says what it needs
          continue;
        }
        if (!keys.current.has(id)) keys.current.set(id, crypto.randomUUID());
        await call(() =>
          api.POST("/api/v1/b/{business_id}/runs/{run_id}/confirm", {
            params: { path, header: { "Idempotency-Key": keys.current.get(id)! } },
            body: { changed: [] },
          }),
        );
        out.added = done.add(file).size;
      } catch (e) {
        out.failed.push(`${name}: ${errorText(e as ApiError)}`);
      }
    }
    setBusy(false);
    setOutcome(out);
    void queryClient.invalidateQueries({ queryKey: uploadsKey(businessId) });
    void queryClient.invalidateQueries({ queryKey: ["b", businessId] });
  };

  return (
    <div className="pad-x add-all">
      {(runs.length > 0 || busy) && (
        <Button type="button" variant="primary" className="btn-sm" busy={busy} onClick={() => void addAll()}>
          {busy ? (count > 1 ? `Adding ${at} of ${runs.length}…` : "Adding…") : `Add ${count === 1 ? "it" : `all ${count}`} to my returns`}
        </Button>
      )}
      {outcome && (
        <Banner tone={outcome.failed.length ? "error" : undefined}>
          {outcome.added === 0 ? "No file was ready to add." : `${outcome.added} ${outcome.added === 1 ? "file was" : "files were"} added to your returns.`}
          {outcome.waiting.length > 0 && ` Still needing you: ${outcome.waiting.join(", ")}.`}
          {outcome.failed.map((f) => (
            <span key={f}> {f}</span>
          ))}
        </Banner>
      )}
    </div>
  );
}
