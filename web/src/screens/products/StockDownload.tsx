import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { errorText } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { ErrorDetail } from "../../kit/ErrorDetail";
import { useStockExcel, useStockPdf, type StockFileFilters } from "./useStockFile";

// The job's reason when a PDF couldn't be made; anything else is the PDF maker's own trouble.
const PDF_FAILED: Record<string, string> = {
  stock_off: "Stock was turned off, so there is nothing to list. Turn it on in Settings, then download again.",
  stock_file_too_big: "The list has more than 1,000 products, too many for one file. Pick a company or search to narrow it, then download again.",
};

/**
 * "Download stock" on the Products page (#989): the list as it is narrowed on the screen (search, Active or Archived,
 * company, sort), as Excel or PDF, with the business's name, address, GSTIN and logo on top. Quantities only, never a
 * price. While stock is off the button still shows, and the pop-up asks to turn it on first (Pankaj, 2027-01-01).
 */
export function StockDownload({ businessId, stockOn, canTurnOn, filters, company, ticked = [] }: {
  businessId: string;
  stockOn: boolean;
  canTurnOn: boolean;
  filters: StockFileFilters;
  company: string | null;
  ticked?: string[]; // #989: when products are ticked, the file lists only those
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button type="button" variant="secondary" onClick={() => setOpen(true)}>
        Download stock
      </Button>
      {open && (stockOn ? <Choose businessId={businessId} filters={ticked.length > 0 ? { ...filters, product_ids: ticked } : filters} company={company} onClose={() => setOpen(false)} /> : <TurnOn businessId={businessId} canTurnOn={canTurnOn} onClose={() => setOpen(false)} />)}
    </>
  );
}

function TurnOn({ businessId, canTurnOn, onClose }: { businessId: string; canTurnOn: boolean; onClose: () => void }) {
  return (
    <Dialog
      title="Turn on Stock first"
      sub="Kartaa isn't keeping stock for this business yet, so there are no quantities to download."
      onClose={onClose}
      footer={
        <>
          {canTurnOn && (
            <Link className="btn btn-primary" to={`/b/${businessId}/settings/stock`}>
              Turn on Stock
            </Link>
          )}
          <Button type="button" variant={canTurnOn ? "secondary" : "primary"} onClick={onClose}>
            {canTurnOn ? "Not now" : "Close"}
          </Button>
        </>
      }
    >
      <ol className="steps">
        <li>{canTurnOn ? "Turn on Stock in Settings." : "Ask the business owner or an admin to turn on Stock in Settings."}</li>
        <li>
          Enter the quantity you hold now of your current products, as each product&apos;s <b>Opening stock</b>. Once Stock is on,
          the In stock figure beside each product in this list opens the box to enter it.{" "}
          <Link to={`/b/${businessId}/products`} onClick={onClose}>
            Update the quantities of your current products
          </Link>
        </li>
        <li>From then on, purchase bills you confirm as goods to sell add stock, and your Kartaa invoices take it off. Then download.</li>
      </ol>
    </Dialog>
  );
}

function Choose({ businessId, filters, company, onClose }: { businessId: string; filters: StockFileFilters; company: string | null; onClose: () => void }) {
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const excel = useStockExcel(businessId);
  const pdf = useStockPdf(businessId, () => alive.current);
  const busy = excel.isPending || pdf.isPending;
  const n = filters.product_ids?.length ?? 0;
  const what = n > 0 ? (n === 1 ? "the 1 product you ticked" : `the ${n} products you ticked`) : company === "-" ? "products with no company" : company ? `${company}'s products` : filters.q ? "the products that match your search" : "every product in the list";
  const outcome = pdf.data;
  return (
    <Dialog
      title="Download stock"
      sub={`The file lists ${what}${n === 0 && filters.status === "archived" ? " (archived)" : ""}, with code, company, HSN, unit, MRP and the quantity in stock. It shows no purchase or sale price.`}
      onClose={onClose}
      footer={
        <>
          <Button type="button" variant="primary" busy={excel.isPending} disabled={busy} onClick={() => { pdf.reset(); excel.mutate(filters); }}>
            Excel
          </Button>
          <Button type="button" variant="secondary" busy={pdf.isPending} disabled={busy} onClick={() => { excel.reset(); pdf.mutate(filters); }}>
            PDF
          </Button>
        </>
      }
    >
      {n > 0 && <p className="hint">To download the whole list instead, close this and untick them.</p>}
      <p className="hint">Your logo, business name, address and GSTIN are printed at the top. Sales on Amazon, Flipkart and Meesho and invoices made outside Kartaa are not counted.</p>
      {pdf.isPending && <p role="status">Making the PDF. It downloads by itself when it is ready.</p>}
      {excel.isSuccess && <p role="status">Your Excel file is downloading: {excel.data}</p>}
      {outcome && "url" in outcome && (
        <p role="status">
          Your PDF is downloading. If it didn't start, <a href={outcome.url}>download it here</a>.
        </p>
      )}
      {outcome && "late" in outcome && <Banner tone="warn">The PDF is taking longer than usual. Try again in a minute.</Banner>}
      {outcome && "failed" in outcome && <Banner tone="error">{PDF_FAILED[outcome.failed] ?? "We couldn't make the PDF. Try again, or download the Excel file."}</Banner>}
      {(excel.error || pdf.error) && (
        <Banner tone="error">
          {errorText((excel.error ?? pdf.error)!)}
          <ErrorDetail error={(excel.error ?? pdf.error)!} />
        </Banner>
      )}
    </Dialog>
  );
}
