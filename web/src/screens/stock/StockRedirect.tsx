import { Navigate, useParams, useSearchParams } from "react-router-dom";

/**
 * #800: the Stock page is part of Products now. An old link or bookmark to /b/:id/stock opens Products, and the old
 * "needs a price" view opens the matching Products view.
 */
export function StockRedirect() {
  const { businessId = "" } = useParams();
  const [params] = useSearchParams();
  const view = params.get("only") === "price_needed" ? "?view=price_needed" : "";
  return <Navigate to={`/b/${businessId}/products${view}`} replace />;
}
