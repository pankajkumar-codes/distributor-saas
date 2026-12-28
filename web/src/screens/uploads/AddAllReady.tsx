import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import type { Upload } from "./sections";
import { uploadsKey } from "./useUpload";

type Outcome = { added: number; waiting: string[]; failed: string[] };

/**
 * One press for every file of the card that is ready (#853): Pankaj's month had 13 invoice PDFs, each with its own
 * Add to my returns. Each file is still checked and added on its own, by the same server calls as its own button: a
 * file the server says is not ready (a held row to decide, a blocker) is left and named, never forced in.
 */
export function AddAllReady({ businessId, uploads }: { businessId: string; uploads: Upload[] }) {
  const queryClient = useQueryClient();
  const keys = useRef(new Map<string, string>()); // one idempotency key per run, kept across a retry
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  // Only runs still waiting to be added (#893): once every file is in the returns, the button goes away.
  const runs = uploads.flatMap((u) => (u.status === "parsed" ? (u.staged_run_ids ?? []).map((id) => ({ id, name: u.file_name })) : []));
  if (runs.length < 2 && outcome === null) return null;

  const addAll = async () => {
    setBusy(true);
    const out: Outcome = { added: 0, waiting: [], failed: [] };
    for (const { id, name } of runs) {
      const path = { business_id: businessId, run_id: id };
      try {
        const run = await call(() => api.GET("/api/v1/b/{business_id}/runs/{run_id}", { params: { path } }));
        if (run.status !== "staged") continue; // already in the returns, or replaced
        const check = await call(() => api.GET("/api/v1/b/{business_id}/runs/{run_id}/confirm-check", { params: { path } }));
        if (!check.can_confirm || check.changed > 0) {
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
        out.added += 1;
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
      {(runs.length >= 2 || busy) && (
        <Button type="button" variant="primary" className="btn-sm" busy={busy} onClick={() => void addAll()}>
          {busy ? "Adding…" : "Add every ready file to my returns"}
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
