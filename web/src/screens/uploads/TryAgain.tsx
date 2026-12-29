import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import type { Upload } from "./sections";
import { uploadsKey } from "./useUpload";

/** A file that has waited minutes to be read can be sent to the reader again (#945). Kartaa also does this by itself. */
export function TryAgain({ businessId, upload, canUpload }: { businessId: string; upload: Upload; canUpload: boolean }) {
  const queryClient = useQueryClient();
  const again = useMutation<unknown, ApiError, void>({
    mutationFn: () => call(() => api.POST("/api/v1/b/{business_id}/uploads/{upload_id}/try-again", { params: { path: { business_id: businessId, upload_id: upload.id } } })),
    onSettled: () => queryClient.invalidateQueries({ queryKey: uploadsKey(businessId) }),
  });
  if (!upload.slow || !canUpload) return null;
  return (
    <div className="pad-x row-actions">
      {again.isSuccess ? (
        <span role="status">Sent again. Its answer shows here.</span>
      ) : (
        <Button type="button" variant="secondary" className="btn-sm" busy={again.isPending} onClick={() => again.mutate()}>
          Try again
        </Button>
      )}
      {again.error && <Banner tone="error">{errorText(again.error)}</Banner>}
    </div>
  );
}
