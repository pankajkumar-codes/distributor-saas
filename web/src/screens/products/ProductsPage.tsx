import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useLocation, useParams, useSearchParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { canEditCatalog, canViewProducts } from "../../auth/roles";
import { formatRate, formatRupees } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { EmptyState } from "../../kit/EmptyState";
import { ErrorDetail } from "../../kit/ErrorDetail";
import { Button } from "../../kit/Button";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { PageHead, SearchBox } from "../../kit/PageHead";
import { Pager } from "../../kit/Pager";
import { TopBar } from "../../kit/TopBar";
import { ListScroll, SortSelect, SortTh } from "../../kit/SortableTable";
import { useUrlPage, useUrlSearch, useUrlSort } from "../../kit/lists";
import { Loading } from "../../kit/Loading";
import { useStockOn } from "../stock/useStock";

type Page = components["schemas"]["ProductPageOut"];
type Status = "active" | "archived";
type Filter = "no_hsn" | "rate_unconfirmed" | "price_needed";

/** The view chips (mocks v16): All active products, the two to-fix filters, and the archived ones. */
const VIEWS: { key: string; label: string; status: Status; filter: Filter | null }[] = [
  { key: "all", label: "All", status: "active", filter: null },
  { key: "no_hsn", label: "HSN missing", status: "active", filter: "no_hsn" },
  { key: "rate_unconfirmed", label: "Rate not confirmed", status: "active", filter: "rate_unconfirmed" },
  { key: "price_needed", label: "Price needed", status: "active", filter: "price_needed" },
  { key: "archived", label: "Archived", status: "archived", filter: null },
];

// The columns' order, agreed with Pankaj's list work (#796, #800): Product, HSN, GST, MRP, Rate, and In stock while the
// business tracks stock.
const SORTS = [
  { key: "name", label: "Product" },
  { key: "hsn", label: "HSN" },
  { key: "gst_rate", label: "GST" },
  { key: "mrp", label: "MRP" },
  { key: "sale_rate", label: "Rate" },
  { key: "in_stock", label: "In stock" },
] as const;
const SORT_KEYS = SORTS.map((s) => s.key);
const PLAIN_SORTS = SORTS.filter((s) => s.key !== "in_stock");

/**
 * M8 list (LLD-3 §10) in the v16 Ledger look: search, view chips, sortable columns and pages
 * whose rows scroll inside the panel, so the page never does. View, search, sort and page live in the URL, so a Home link or a reload
 * lands on the same rows. Rates and money are shown from the server's strings.
 */
export function ProductsPage() {
  const { businessId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const added = (useLocation().state as { added?: string } | null)?.added;
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewProducts(business));
  // Old links still work: ?filter=no_hsn and ?status=archived pick the matching chip.
  const view =
    VIEWS.find((v) => v.key === params.get("view")) ??
    VIEWS.find((v) => v.filter && v.filter === params.get("filter")) ??
    (params.get("status") === "archived" ? VIEWS[3] : VIEWS[0]);
  const { search, setSearch, q } = useUrlSearch(params, setParams);
  const { page, setPage, per, setPer } = useUrlPage(params, setParams);
  const sorting = useUrlSort(params, setParams, SORT_KEYS);
  const stockOn = useStockOn(businessId, allowed);
  // While stock is off an old "In stock" sort in the URL is left out, so the list keeps its usual order.
  const sort = sorting.sort === "in_stock" || sorting.sort === "-in_stock" ? (stockOn ? sorting.sort : undefined) : sorting.sort;

  const pick = (key: string) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      for (const k of ["view", "filter", "status", "page"]) next.delete(k);
      if (key !== "all") next.set("view", key);
      return next;
    });

  const list = useQuery<Page, ApiError>({
    queryKey: ["b", businessId, "products", { status: view.status, filter: view.filter, q, page, per, sort }],
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/products", {
          params: {
            path: { business_id: businessId },
            query: { status: view.status, filter: view.filter, q: q || undefined, sort, limit: per, offset: page * per },
          },
        }),
      ),
    placeholderData: keepPreviousData,
    enabled: allowed,
  });

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (businesses.error) {
    return (
      <main className="page">
        <Banner tone="error">{errorText(businesses.error)}<ErrorDetail error={businesses.error} /></Banner>
      </main>
    );
  }
  if (business && !allowed) return <NoAccess businessId={businessId} />;
  if (!business) return <NotFound />;

  const items = list.data?.items ?? [];
  const narrowed = Boolean(q || view.key !== "all");
  const canEdit = canEditCatalog(business.role);
  // #737: the counts come with the list. They describe the active products (and the search), so the title count shows
  // on the plain list only, and the to-fix chips carry theirs while an active view is open.
  const counts = list.data?.counts;
  const chipCount = (key: string) => (counts && view.status === "active" && (key === "no_hsn" || key === "rate_unconfirmed" || key === "price_needed") ? counts[key] : undefined);
  // "Price needed" (the old Stock page's view, #800) shows only when a purchase bill left a product without a price.
  const views = VIEWS.filter((v) => v.key !== "price_needed" || view.key === v.key || Boolean(counts?.price_needed));

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide list-page">
        <PageHead crumbs={[{ label: "Sell" }, { label: "Products" }]} title="Products" count={view.key === "all" && !q ? counts?.all : undefined}>
          {canEdit && (
            <>
              <Link className="btn btn-secondary" to={`/b/${businessId}/products/import`}>
                Import from a file
              </Link>
              <Link className="btn btn-primary" to={`/b/${businessId}/products/new`}>
                New product
              </Link>
            </>
          )}
        </PageHead>
        <div className="toolbar">
          <SearchBox id="product-search" label="Search by name, code or barcode" value={search} onChange={setSearch} />
          <div className="row" role="group" aria-label="Show">
            {views.map((v) => (
              <button key={v.key} type="button" className="fchip" aria-pressed={view.key === v.key} onClick={() => pick(v.key)}>
                {v.label}
                {chipCount(v.key) !== undefined && <span className="n"> · {chipCount(v.key)}</span>}
              </button>
            ))}
          </div>
        </div>

        {added && <Banner>Added {added}.</Banner>}
        {list.error && (
          <Banner tone="error">
            {errorText(list.error)}<ErrorDetail error={list.error} />{" "}
            <Button type="button" variant="link" onClick={() => list.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {list.isPending && <Loading query={list} />}

        {list.isSuccess && (
          <section className="panel" aria-labelledby="products-h">
            <div className="panel-h">
              <h2 id="products-h">{view.key === "all" ? "All products" : view.label}</h2>
              {items.length > 0 && <SortSelect options={stockOn ? SORTS : PLAIN_SORTS} state={sorting} />}
            </div>
            {items.length === 0 && page === 0 && !narrowed ? (
              <EmptyState title="No products yet" action={canEdit ? { to: `/b/${businessId}/products/new`, label: "Add your first product" } : undefined}>
                Add the goods you sell once, with their HSN code and GST rate, and pick them on every invoice.
              </EmptyState>
            ) : items.length === 0 ? (
              <p className="empty">{page > 0 ? "No more products." : "No products match."}</p>
            ) : (
              <ListScroll at={`${view.key} ${q} ${page} ${per} ${sort}`}>
                <table className="rowcards ltable">
                  <thead>
                    <tr>
                      <SortTh column="name" state={sorting}>Product</SortTh>
                      <SortTh column="hsn" state={sorting}>HSN</SortTh>
                      <SortTh column="gst_rate" state={sorting} right>GST</SortTh>
                      <SortTh column="mrp" state={sorting} right>MRP</SortTh>
                      <SortTh column="sale_rate" state={sorting} right>Rate (excl. GST)</SortTh>
                      {stockOn && <SortTh column="in_stock" state={sorting} right>In stock</SortTh>}
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((p) => (
                      <tr key={p.id}>
                        <td data-label="Product">
                          <Link className="pname" to={`/b/${businessId}/products/${p.id}`}>
                            {p.name}
                          </Link>{" "}
                          {p.status === "archived" && <span className="chip">Archived</span>}
                          <span className="sub2 num">{p.code}</span>
                        </td>
                        <td data-label="HSN" className="num">{p.hsn ?? <span className="chip chip-warn">HSN missing</span>}</td>
                        <td data-label="GST" className="r num">
                          {p.rate_on ? formatRate(p.rate_on.rate) : p.tax_category === "taxable" ? "—" : CATEGORY[p.tax_category] ?? "—"}
                          {p.rate_on && !p.rate_on.confirmed && (
                            <>
                              {" "}
                              <span className="chip chip-warn">Not confirmed</span>
                            </>
                          )}
                        </td>
                        <td data-label="MRP" className="r num">{p.mrp ? formatRupees(p.mrp) : "—"}</td>
                        <td data-label="Rate (excl. GST)" className="r num">
                          {p.price_needed ? <span className="chip chip-warn">Price needed</span> : formatRupees(p.sale_rate)}
                        </td>
                        {stockOn && (
                          <td data-label="In stock" className="r num">
                            <Link className={inStockClass(p.in_stock)} to={`/b/${businessId}/products/${p.id}#stock`}>
                              {formatQty(p.in_stock)} {p.uqc}
                            </Link>
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </ListScroll>
            )}
            {(page > 0 || items.length > 0) && (
              <Pager page={page} size={per} onSize={setPer} shown={items.length} total={list.data.rows} hasMore={list.data.has_more} noun="products" onPage={setPage} />
            )}
          </section>
        )}
      </main>
    </>
  );
}

const CATEGORY: Record<string, string> = { exempt: "Exempt", nil_rated: "Nil rated", non_gst: "Non-GST" };

/** The server's 3-decimal quantity without trailing zeros ("12.500" shows as 12.5); a minus sign for below zero. */
function formatQty(q: string | null | undefined): string {
  if (!q) return "0";
  const n = q.replace(/\.?0+$/, "") || "0";
  return n.startsWith("-") ? `−${n.slice(1)}` : n;
}
// Display only: zero or below shows in red, as "no stock" does on an invoice.
const inStockClass = (q: string | null | undefined) => (!q || Number(q) <= 0 ? "bad-text" : undefined);
