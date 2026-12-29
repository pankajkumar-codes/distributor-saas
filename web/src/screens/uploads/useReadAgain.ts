import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { api, call } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { Upload } from "./sections";
import { uploadsKey } from "./useUpload";

/**
 * Files an earlier version of Kartaa read are read again on their own (#935), so the seller never uploads one twice
 * because of an update. The server says which (`read_again`) and reads each once; this asks once for each set it names,
 * and stops when the server has nothing left. Returns how many files were sent, for the line that says so.
 */
export function useReadAgain(businessId: string, uploads: Upload[], enabled: boolean): number {
  const queryClient = useQueryClient();
  const asked = useRef("");
  const [sent, setSent] = useState(0);
  const { mutate } = useMutation<{ files: number }, ApiError>({
    mutationFn: () => call(() => api.POST("/api/v1/b/{business_id}/uploads/read-again", { params: { path: { business_id: businessId } } })),
    onSuccess: ({ files }) => {
      setSent((n) => n + files);
      void queryClient.invalidateQueries({ queryKey: uploadsKey(businessId) });
    },
  });
  const due = uploads.filter((u) => u.read_again).map((u) => u.id).sort().join();
  useEffect(() => {
    if (!enabled || !due || asked.current === due) return;
    asked.current = due;
    mutate();
  }, [enabled, due, mutate]);
  return sent;
}
