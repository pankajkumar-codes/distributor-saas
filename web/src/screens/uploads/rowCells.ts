import { formatDate } from "../../format/dates";
import { formatRupees } from "../../format/money";

/** The facts of a read row under the server's fixed names (`RowOut.shown`, #523), in the order a person reads them. */
export const CELLS: [string, string][] = [
  ["invoice_number", "Invoice"],
  ["invoice_date", "Invoice date"],
  ["order_id", "Order"],
  ["buyer_gstin", "Buyer GSTIN (Bill To)"],
  ["ship_to_state", "Ship To state"],
  ["hsn", "HSN"],
  ["quantity", "Quantity"],
  ["taxable_value", "Taxable value"],
  ["invoice_amount", "Invoice amount"],
];
const MONEY = new Set(["taxable_value", "invoice_amount"]);
export const shownCell = (key: string, v: string) => (MONEY.has(key) ? formatRupees(v) : key === "invoice_date" && /^\d{4}-\d{2}-\d{2}/.test(v) ? formatDate(v.slice(0, 10)) : v);
