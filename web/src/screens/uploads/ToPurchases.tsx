import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import type { Upload } from "./sections";

type Purpose = "resale" | "business_use";
const WORDS: Record<Purpose, string> = { resale: "Goods to sell", business_use: "Setup and business use" };

/**
 * A bill uploaded on the sales screen (#905), such as a marketplace's fee invoice: its GST is credit to claim, so it can
 * be added to Purchases in one press, as goods to sell or as setup and business use (#946). Pressing again gives the same
 * purchase file.
 */
export function ToPurchases({ businessId, upload, canUpload }: { businessId: string; upload: Pick<Upload, "id" | "file_name" | "status" | "reject_reason" | "repeat_of">; canUpload: boolean }) {
  const [purpose, setPurpose] = useState<Purpose>("business_use");
  const move = useMutation<{ file_id: string }, ApiError, void>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/uploads/{upload_id}/to-purchases", {
          params: { path: { business_id: businessId, upload_id: upload.id } },
          body: { purpose },
        }),
      ),
  });
  if (upload.status !== "rejected" || upload.reject_reason !== "bill_to_you" || upload.repeat_of || !canUpload) return null;
  const purchases = `/b/${businessId}/purchases?section=${purpose}`;
  return (
    <div className="pad-x row-actions">
      {move.isSuccess ? (
        <span>
          Added to Purchases. <Link to={purchases}>Check it in {WORDS[purpose]}</Link>
        </span>
      ) : (
        <>
          <select aria-label={`What ${upload.file_name} was bought for`} value={purpose} disabled={move.isPending} onChange={(e) => setPurpose(e.target.value as Purpose)}>
            <option value="business_use">{WORDS.business_use}</option>
            <option value="resale">{WORDS.resale}</option>
          </select>{" "}
          <Button type="button" variant="secondary" className="btn-sm" busy={move.isPending} onClick={() => move.mutate()}>
            Add to Purchases
          </Button>
        </>
      )}
      {move.error && <Banner tone="error">{errorText(move.error)}</Banner>}
    </div>
  );
}
