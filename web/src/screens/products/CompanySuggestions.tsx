import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ErrorDetail } from "../../kit/ErrorDetail";

type Suggestion = components["schemas"]["CompanySuggestionOut"];

/**
 * #989: products with no company whose own name holds a company the business already uses ("Molecule hair oil" and
 * Molecule). Kartaa only suggests: nothing is set until the user presses the button, and they can untick any. A name
 * holding two companies is never suggested (the server leaves it out).
 */
export function CompanySuggestions({ businessId }: { businessId: string }) {
  const queryClient = useQueryClient();
  const found = useQuery<Suggestion[], ApiError>({
    queryKey: ["b", businessId, "company-suggestions"],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/company-suggestions", { params: { path: { business_id: businessId } } })),
  });
  const [open, setOpen] = useState(false);
  const [skipped, setSkipped] = useState<Set<string>>(new Set());
  const [done, setDone] = useState<string | null>(null);
  const items = found.data ?? [];
  const chosen = items.filter((s) => !skipped.has(s.product_id));
  const save = useMutation<number, ApiError, Suggestion[]>({
    mutationFn: async (picked) => {
      let changed = 0;
      for (const company of [...new Set(picked.map((s) => s.company))]) {
        const ids = picked.filter((s) => s.company === company).map((s) => s.product_id);
        const out = await call(() =>
          api.POST("/api/v1/b/{business_id}/products/set-company", {
            params: { path: { business_id: businessId }, header: { "Idempotency-Key": crypto.randomUUID() } },
            body: { product_ids: ids, company },
          }),
        );
        changed += out.changed;
      }
      return changed;
    },
    onSuccess: (changed) => {
      setDone(`Company set on ${changed === 1 ? "1 product" : `${changed} products`}.`);
      setOpen(false);
      setSkipped(new Set());
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "products"] });
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "product-companies"] });
      void queryClient.invalidateQueries({ queryKey: ["b", businessId, "company-suggestions"] });
    },
  });
  if (done && items.length === 0) return <Banner>{done}</Banner>;
  if (items.length === 0) return null;
  const first = items[0];
  return (
    <Banner>
      {items.length === 1 ? "1 product has" : `${items.length} products have`} a company&apos;s name in its own name, such as {first.name} ({first.company}).{" "}
      {!open && (
        <Button type="button" variant="link" onClick={() => setOpen(true)}>
          Review and set
        </Button>
      )}
      {open && (
        <div className="suggestions">
          <ul>
            {items.map((s) => (
              <li key={s.product_id}>
                <label>
                  <input
                    type="checkbox"
                    checked={!skipped.has(s.product_id)}
                    onChange={(e) =>
                      setSkipped((was) => {
                        const next = new Set(was);
                        if (e.target.checked) next.delete(s.product_id);
                        else next.add(s.product_id);
                        return next;
                      })
                    }
                  />{" "}
                  {s.name} <span className="mute">({s.code})</span>: <b>{s.company}</b>
                </label>
              </li>
            ))}
          </ul>
          <div className="row-actions">
            <Button type="button" variant="secondary" className="btn-sm" disabled={chosen.length === 0} busy={save.isPending} onClick={() => save.mutate(chosen)}>
              Set company on {chosen.length === 1 ? "1 product" : `${chosen.length} products`}
            </Button>
            <Button type="button" variant="link" className="btn-sm" onClick={() => setOpen(false)}>
              Not now
            </Button>
          </div>
        </div>
      )}
      {save.error && (
        <>
          {" "}
          {errorText(save.error)}
          <ErrorDetail error={save.error} />
        </>
      )}
    </Banner>
  );
}
