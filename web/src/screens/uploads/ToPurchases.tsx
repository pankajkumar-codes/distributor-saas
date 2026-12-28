import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import type { Upload } from "./sections";

/**
 * A bill uploaded on the sales screen (#905), such as a marketplace's fee invoice: its GST is credit to claim, so it can
 * be added to Purchases (Setup and business use) in one press. Pressing again gives the same purchase file.
 */
export function ToPurchases({ businessId, upload, canUpload }: { businessId: string; upload: Upload; canUpload: boolean }) {
  const move = useMutation<{ file_id: string }, ApiError, void>({
    mutationFn: () =>
      call(() =>
        api.POST("/api/v1/b/{business_id}/uploads/{upload_id}/to-purchases", {
          params: { path: { business_id: businessId, upload_id: upload.id } },
        }),
      ),
  });
  if (upload.status !== "rejected" || upload.reject_reason !== "bill_to_you" || !canUpload) return null;
  const purchases = `/b/${businessId}/purchases?section=business_use`;
  return (
    <div className="pad-x row-actions">
      {move.isSuccess ? (
        <span>
          Added to Purchases. <Link to={purchases}>Check it in Setup and business use</Link>
        </span>
      ) : (
        <Button type="button" variant="secondary" className="btn-sm" busy={move.isPending} onClick={() => move.mutate()}>
          Add to Purchases
        </Button>
      )}
      {move.error && <Banner tone="error">{errorText(move.error)}</Banner>}
    </div>
  );
}
