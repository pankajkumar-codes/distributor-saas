import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { useFeatures } from "../../auth/useFeatures";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDateTimeIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { SettingsEyebrow } from "./SettingsEyebrow";

type ExportStatus = components["schemas"]["DataExportOut"];

/** Only the owner may download everything (permission business.export, issue #699). */
export const DATA_EXPORTERS = new Set(["owner"]);
const POLL_MS = 3000;

const FAILED_WORDS: Record<string, string> = {
  not_allowed: "Only the owner can download all the data.",
  not_enabled: "Downloading all your data is switched off right now.",
  too_large: "Your data is too large for one file. Write to support@kartaa.co.in and we will send it to you in parts.",
};

function size(bytes: number | null | undefined): string {
  if (!bytes) return "";
  if (bytes < 1024 * 1024) return ` (${Math.max(1, Math.round(bytes / 1024))} KB)`;
  return ` (${(bytes / (1024 * 1024)).toFixed(1)} MB)`;
}

/**
 * Settings › Your data (issue #699). The owner makes one ZIP of everything the business holds in Kartaa: invoices
 * and notes with their PDFs, customers, products, stock, payments, uploads and purchase bills, GST returns and their
 * files, the team and the audit log. The server makes it in the background; the page polls and then offers a
 * one-minute link, asking the server for a fresh one on each click. Shown only while the server's switch is on.
 */
export function DataPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const features = useFeatures();
  const allowed = Boolean(business && DATA_EXPORTERS.has(business.role) && features.data_export);
  const client = useQueryClient();
  const key = ["b", businessId, "data-export"];

  const latest = useQuery<ExportStatus, ApiError>({
    queryKey: key,
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/data-exports/latest", {
          params: { path: { business_id: businessId } },
        }),
      ),
    enabled: allowed,
    refetchInterval: (q) => (q.state.data?.status === "preparing" ? POLL_MS : false),
  });
  const start = useMutation<{ job_id: string }, ApiError>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/data-exports", {
          params: { path: { business_id: businessId }, header: { "idempotency-key": crypto.randomUUID() } },
        }),
      ),
    onSettled: () => client.invalidateQueries({ queryKey: key }),
  });
  // Each click asks for a fresh one-minute link, then follows it (a plain navigation, never fetch).
  const download = useMutation<ExportStatus, ApiError>({
    mutationFn: () => call(() => api.GET("/api/v1/b/{business_id}/data-exports/latest", { params: { path: { business_id: businessId } } })),
    onSuccess: (s) => {
      client.setQueryData(key, s);
      if (s.status === "ready" && s.url) window.location.assign(s.url);
    },
  });

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (!business || !allowed) return <NotFound />;

  const s = latest.data;
  const preparing = start.isPending || s?.status === "preparing";
  const error = start.error ?? latest.error ?? download.error;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page">
        <SettingsEyebrow businessId={businessId} />
        <h1>Your data</h1>
        <p className="lead">Download everything your business has in Kartaa as one ZIP file you can open in Excel.</p>

        <section className="panel pad" aria-labelledby="data-all">
          <h2 id="data-all">Download all your data</h2>
          <p>
            The file has your invoices, credit and debit notes and their PDFs, customers, products and stock, payments,
            uploaded reports and purchase bills, GST returns and the files Kartaa made for them, your team and the audit
            log.
          </p>
          <p className="hint">
            GST law asks you to keep your accounts and records for 72 months. Kartaa is a tool, not your record keeper,
            so keep this file somewhere safe.
          </p>

          {s?.status === "ready" && (
            <Banner>
              Your file is ready{size(s.size_bytes)}. It was made on {formatDateTimeIst(s.finished_at ?? "")} and is
              kept until {formatDateTimeIst(s.expires_at ?? "")}.{" "}
              <Button type="button" busy={download.isPending} onClick={() => download.mutate()}>
                Download ZIP
              </Button>
            </Banner>
          )}
          {s?.status === "ready" && Boolean(s.pdfs_waiting) && (
            <Banner>
              {s.pdfs_waiting} invoice or note PDFs were still being made. Their details are in the file already. Prepare
              the file again in a few minutes to get those PDFs too.
            </Banner>
          )}
          {s?.status === "expired" && <Banner>Your last file was deleted after 7 days. Prepare a new one.</Banner>}
          {s?.status === "failed" && (
            <Banner tone="error">{FAILED_WORDS[s.error_code ?? ""] ?? "We couldn't prepare the file. Try again."}</Banner>
          )}
          {error && <Banner tone="error">{errorText(error)}</Banner>}

          <p>
            <Button type="button" busy={preparing} onClick={() => start.mutate()}>
              {s?.status === "ready" ? "Prepare a new file" : "Prepare my data"}
            </Button>
            {preparing && <span role="status"> Preparing your file. This can take a few minutes; you can leave this page.</span>}
          </p>
          <p className="hint">Each file is kept for 7 days. This download is recorded in your audit log.</p>
        </section>

        {features.account_closure && (
          <section className="panel pad" aria-labelledby="data-close">
            <h2 id="data-close">{business.closing ? "This business is closing" : "Close this business"}</h2>
            <p>
              {business.closing
                ? "It is read only. Its data is erased at the end of the closing period unless you undo it."
                : "Leaving Kartaa? Download your data first, then close the business. You can undo it for 30 days."}
            </p>
            <Link className="btn btn-secondary" to={`/b/${businessId}/settings/close`}>
              {business.closing ? "Undo or see the date" : "Close this business"}
            </Link>
          </section>
        )}
      </main>
    </>
  );
}
