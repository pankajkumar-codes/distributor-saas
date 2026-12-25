import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { uploadTo } from "../../api/upload";
import { finished, useJob } from "../../api/useJob";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { canEditCatalog } from "../../auth/roles";
import { Banner } from "../../kit/Banner";
import { Loading } from "../../kit/Loading";
import { FILE_MAX, fileProblem } from "../../kit/limits";
import { Button } from "../../kit/Button";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { PageHead } from "../../kit/PageHead";
import { ImportRows, STATUS_LABEL, type RowStatus } from "./ImportRows";
import { NoAccess } from "../../kit/NoAccess";
import { FilePicker } from "../../kit/FilePicker";

type Run = components["schemas"]["ImportOut"];
const PAGE = 50;
const BUSY = new Set<Run["status"]>(["parsing", "applying"]);
const ENDED = new Set<Run["status"]>(["applied", "failed", "discarded"]);
const TABS: RowStatus[] = ["new", "changed", "unchanged", "invalid", "conflict"];

/**
 * M8 product import (LLD-3 §6.3, §7). Every row's outcome is the server's: the web never
 * checks a row itself. The run ID (and the job being waited on) live in the URL, so a reload
 * resumes at the same step. Start is idempotent per chosen file; confirm per run.
 */
export function ImportPage() {
  const { businessId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const runId = params.get("run");
  const jobId = params.get("job");
  const tab = TABS.find((t) => t === params.get("rows")) ?? null;
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const queryClient = useQueryClient();
  const path = { business_id: businessId };
  const [file, setFile] = useState<File | null>(null);
  const [pickProblem, setPickProblem] = useState<string>();
  const startKey = useRef(crypto.randomUUID()); // one per chosen file
  const [applyChanges, setApplyChanges] = useState(true);
  const [confirmError, setConfirmError] = useState<string | null>(null);

  const go = (next: Record<string, string | null>) =>
    setParams((prev) => {
      const out = new URLSearchParams(prev);
      for (const [k, v] of Object.entries(next)) {
        if (v) out.set(k, v);
        else out.delete(k);
      }
      return out;
    });

  const job = useJob(businessId, jobId);
  const run = useInfiniteQuery<Run, ApiError>({
    queryKey: ["b", businessId, "import", runId, tab],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/product-imports/{import_id}", {
          params: {
            path: { ...path, import_id: runId ?? "" },
            query: {
              rows: tab ?? undefined,
              limit: PAGE,
              offset: pageParam as number,
            },
          },
        }),
      ),
    getNextPageParam: (last, pages) => (last.has_more ? pages.length * PAGE : undefined),
    enabled: Boolean(business && runId),
  });
  // The job, not the run, says when the server is working: each job commits its run change in
  // one transaction, so the run never reads "parsing" or "applying" while it runs. When the job
  // ends, the run is read again.
  const waiting = Boolean(jobId) && !job.error && !finished(job.data);
  const jobStatus = job.data?.status;
  useEffect(() => {
    if (jobStatus === "done" || jobStatus === "failed")
      queryClient.invalidateQueries({
        queryKey: ["b", businessId, "import", runId],
      });
  }, [jobStatus, businessId, runId, queryClient]);

  const start = useMutation<void, ApiError>({
    mutationFn: async () => {
      const f = file!;
      const started = await call(() =>
        api.POST("/api/v1/b/{business_id}/product-imports", {
          params: { path, header: { "Idempotency-Key": startKey.current } },
          body: { file_name: f.name, size_bytes: f.size },
        }),
      );
      try {
        await uploadTo(started.upload, f);
      } catch (e) {
        // The run is left waiting for a file whose upload link may have expired: the next try
        // starts a new run rather than replaying this one.
        startKey.current = crypto.randomUUID();
        throw e;
      }
      const done = await call(() =>
        api.POST("/api/v1/b/{business_id}/product-imports/{import_id}/complete", { params: { path: { ...path, import_id: started.import_id } } }),
      );
      go({ run: started.import_id, job: done.job_id, rows: null });
    },
  });

  const confirm = useMutation<{ job_id: string }, ApiError, boolean>({
    mutationFn: (apply) =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/product-imports/{import_id}/confirm", {
          params: { path: { ...path, import_id: runId! } },
          body: { apply_changes: apply },
        }),
      ),
    onMutate: () => setConfirmError(null),
    onSuccess: (r) => {
      go({ job: r.job_id, rows: null });
      queryClient.invalidateQueries({
        queryKey: ["b", businessId, "import", runId],
      });
    },
    onError: async (e, apply) => {
      if (e.code !== "import_already_applied") return;
      // Success only if the server shows this very run applied with this choice; anything
      // else (another choice, another run) is the server's message, not a quiet success.
      const fresh = await run.refetch();
      const now = fresh.data?.pages[0];
      if (!(now?.status === "applied" && now.apply_changes === apply)) setConfirmError(e.message || errorText(e));
    },
  });

  const discard = useMutation<unknown, ApiError>({
    mutationFn: () => call(() => api.POST("/api/v1/b/{business_id}/product-imports/{import_id}/discard", { params: { path: { ...path, import_id: runId! } } })),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: ["b", businessId, "import", runId],
      }),
  });

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!canEditCatalog(business.role)) return <NoAccess businessId={businessId} />;
  if (run.error?.status === 404) return <NotFound />;

  const current = run.data?.pages[0];
  const rows = run.data?.pages.flatMap((p) => p.rows) ?? [];
  const counts = current?.counts ?? {};
  const n = (k: string) => counts[k] ?? 0;
  const willApply = n("new") + (applyChanges ? n("changed") : 0);
  const startOver = () => {
    startKey.current = crypto.randomUUID();
    setFile(null);
    start.reset();
    confirm.reset();
    setConfirmError(null);
    go({ run: null, job: null, rows: null });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (file) start.mutate();
  };
  const table = (
    <>
      <div className="scrollpanel" tabIndex={0} role="region" aria-label="Rows in the file">
        <ImportRows rows={rows} />
      </div>
      {run.hasNextPage && (
        <Button type="button" busy={run.isFetchingNextPage} onClick={() => run.fetchNextPage()}>
          Load more
        </Button>
      )}
    </>
  );

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <PageHead
          crumbs={[{ label: "Sell" }, { label: "Products", to: `/b/${businessId}/products` }, { label: "Import" }]}
          title="Import products from a file"
          sub={
            <>
              Columns: <code>code, name, hsn, unit, sale_rate, gst_rate, gst_rate_valid_from, barcode, tax_category, has_cess, mrp</code>
            </>
          }
        />
        {run.error && <Banner tone="error">{errorText(run.error)}</Banner>}
        {job.data?.status === "failed" && current && !ENDED.has(current.status) && (
          <Banner tone="error">
            The import stopped before it finished ({job.data.error_code ?? "error"}). Nothing was saved.{" "}
            <Button type="button" variant="link" onClick={startOver}>
              Start a new import
            </Button>
          </Banner>
        )}

        {(confirm.error && confirm.error.code !== "import_already_applied") || confirmError ? (
          <Banner tone="error">{confirmError ?? (confirm.error!.message || errorText(confirm.error!))}</Banner>
        ) : null}

        {!runId && (
          <form onSubmit={submit} noValidate className="panel pad">
            <p className="hint">
              Have a supplier's bill as a PDF or a photo?{" "}
              <Link to={`/b/${businessId}/purchases`}>Upload it as a purchase invoice</Link>. We read the lines, you check them, and confirming adds
              the products and their stock.
            </p>
            <p className="hint">
              Use a CSV file, or the first sheet of an Excel file, with the header row above. The mrp column is optional: leave it out and no product's MRP
              changes.
            </p>
            <p>
              {/* A plain link to a static file (#425): the header row holds no business data, so the browser downloads it
                  itself, with no sign-in, script or blob in the way. A test keeps it equal to the API's template. */}
              <a className="btn btn-link" href={`${import.meta.env.BASE_URL}products-template.csv`} download="products-template.csv">
                Download the template
              </a>
            </p>
            <div className="field">
              <label htmlFor="import-file">File</label>
              <FilePicker
                id="import-file"
                accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                aria-invalid={pickProblem ? true : undefined}
                aria-describedby={pickProblem ? "import-file-problem" : undefined}
                onChange={(e) => {
                  startKey.current = crypto.randomUUID();
                  start.reset();
                  const picked = e.target.files?.[0] ?? null;
                  // #738: the type, an empty file and the size, before anything is sent; the server checks all three again.
                  const wrong = picked ? fileProblem(picked, { maxBytes: FILE_MAX.productImport, endings: [".csv", ".xlsx"], typeWords: "a CSV or Excel (.xlsx) file" }) : undefined;
                  setPickProblem(wrong);
                  setFile(wrong ? null : picked);
                }}
              />
              {pickProblem && (
                <p id="import-file-problem" className="error">
                  {pickProblem}
                </p>
              )}
            </div>
            {start.error && (
              <Banner tone="error">
                {start.error.status === 0
                  ? "The file didn't reach us. Check your connection and try again."
                  : start.error.status === 403
                    ? "The upload was refused. Choose the file again."
                    : (start.error.fix ?? (start.error.message || errorText(start.error)))}
              </Banner>
            )}
            <div className="savebar">
              <Button type="submit" busy={start.isPending} disabled={!file}>
                Upload and check
              </Button>
              <p className="hint">Nothing is saved until you check the rows and confirm.</p>
            </div>
          </form>
        )}

        {current?.status === "awaiting_upload" && !waiting && jobStatus !== "failed" && (
          <Banner tone="error">
            The file didn't finish uploading.{" "}
            <Button type="button" variant="link" onClick={startOver}>
              Choose it again
            </Button>
          </Banner>
        )}
        {current && !ENDED.has(current.status) && (waiting || BUSY.has(current.status)) && (
          <p aria-busy="true" role="status">
            {job.data?.type === "catalog.import_apply" || current.status === "applying" ? "Importing…" : "Checking your file…"}
            {job.data?.progress?.out_of ? ` ${job.data.progress.done} of ${job.data.progress.out_of} rows.` : ""}
          </p>
        )}

        {current?.status === "preview" && !waiting && (
          <>
            <div className="cols2 cols-import">
              <section className="panel" aria-labelledby="import-file-h">
                <div className="panel-h">
                  <h2 id="import-file-h">{current.file_name}</h2>
                  <span className="chip chip-ok">Checked</span>
                </div>
                <div role="status">
                  <dl className="kvs">
                    <div>
                      <dt>New products</dt>
                      <dd className="num">{n("new")}</dd>
                    </div>
                    <div>
                      <dt>Changes to existing products</dt>
                      <dd className="num">{n("changed")}</dd>
                    </div>
                    <div>
                      <dt>Unchanged</dt>
                      <dd className="num">{n("unchanged")}</dd>
                    </div>
                    <div>
                      <dt>Rows with errors</dt>
                      <dd className="num">{n("invalid")}</dd>
                    </div>
                    <div>
                      <dt>Repeated code</dt>
                      <dd className="num">{n("conflict")}</dd>
                    </div>
                  </dl>
                </div>
              </section>
              <section className="panel" aria-labelledby="import-rows-h">
                <div className="panel-h">
                  <h2 id="import-rows-h">Rows</h2>
                  <div className="row" role="group" aria-label="Show rows">
                    <button type="button" className="fchip" aria-pressed={tab === null} onClick={() => go({ rows: null })}>
                      All
                    </button>
                    {TABS.map((t) => (
                      <button key={t} type="button" className="fchip" aria-pressed={tab === t} onClick={() => go({ rows: t })}>
                        {STATUS_LABEL[t]} ({n(t)})
                      </button>
                    ))}
                  </div>
                </div>
                {table}
              </section>
            </div>
            {n("changed") > 0 && (
              <label className="radio">
                <input type="checkbox" checked={applyChanges} onChange={(e) => setApplyChanges(e.target.checked)} />
                Also apply the {n("changed")} changes to existing products
              </label>
            )}
            {discard.error && <Banner tone="error">{discard.error.message || errorText(discard.error)}</Banner>}
            <div className="savebar">
              <Button type="button" busy={confirm.isPending} disabled={willApply === 0 || confirm.isSuccess} onClick={() => confirm.mutate(applyChanges)}>
                {willApply === 0 ? "Nothing to import" : `Import ${willApply} product${willApply === 1 ? "" : "s"}`}
              </Button>
              <Button type="button" variant="secondary" busy={discard.isPending} onClick={() => discard.mutate()}>
                Discard
              </Button>
              {(n("invalid") > 0 || n("conflict") > 0) && (
                <p className="hint">Rows with errors or a repeated code are never imported. Fix them in the file and upload it again.</p>
              )}
            </div>
          </>
        )}

        {current?.status === "applied" && (
          <>
            <Banner>
              Imported: {n("applied")} applied, {n("skipped")} skipped, {n("stale")} not applied because the product or the GST rate list changed after the
              preview. New GST rates are marked not confirmed until you confirm them with your CA.
            </Banner>
            {n("stale") > 0 && <p>To bring in the rows that weren't applied, upload the file again for a fresh preview.</p>}
            {table}
            <p>
              <Link to={`/b/${businessId}/products`}>Go to products</Link>{" "}
              <Button type="button" variant="link" onClick={startOver}>
                Import another file
              </Button>
            </p>
          </>
        )}

        {(current?.status === "discarded" || current?.status === "failed") && (
          <Banner tone={current.status === "failed" ? "error" : undefined}>
            {current.superseded_by ? (
              <>
                A newer upload of this file replaced this preview. <Link to={`?run=${current.superseded_by}`}>Open the newer preview</Link>.
              </>
            ) : (
              (current.error_message ?? "Nothing was saved.")
            )}{" "}
            <Button type="button" variant="link" onClick={startOver}>
              Start a new import
            </Button>
          </Banner>
        )}
      </main>
    </>
  );
}
