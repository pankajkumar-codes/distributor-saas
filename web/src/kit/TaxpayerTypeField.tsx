import { Banner } from "./Banner";
import { SelectField } from "./SelectField";

export type TaxpayerType = "regular" | "composition" | "casual" | "non_resident" | "other";

// A select, not radios: the sign-up step and Business setup each fit one screen.
const OPTIONS: { value: TaxpayerType; label: string }[] = [
  { value: "regular", label: "Regular (you charge GST and file GSTR-1 and GSTR-3B)" },
  { value: "composition", label: "Composition (bill of supply, CMP-08 and GSTR-4)" },
  { value: "casual", label: "Casual taxable person" },
  { value: "non_resident", label: "Non-resident taxable person" },
  { value: "other", label: "Something else (SEZ unit, ISD, TDS or TCS)" },
];
const isType = (v: string): v is TaxpayerType => OPTIONS.some((o) => o.value === v);

/** #869: the words shown wherever a business that isn't a regular taxpayer would start invoicing or a return. */
export const NOT_SUPPORTED =
  "Kartaa supports regular GST taxpayers only for now. Invoices and GST returns stay off for this business; your saved data stays as it is.";

/**
 * The GST registration type (#869), as on the GST registration certificate. Kartaa prepares invoices and returns for a
 * regular taxpayer only; the server refuses the rest, and this says so before the person saves.
 */
export function TaxpayerTypeField({
  value,
  onChange,
  error,
  hint,
  required,
}: {
  value: TaxpayerType | "";
  onChange: (v: TaxpayerType) => void;
  error?: string;
  hint?: string;
  required?: boolean;
}) {
  const unsupported = Boolean(value) && value !== "regular";
  return (
    <>
      <SelectField
        label="GST registration type"
        name="taxpayer_type"
        options={OPTIONS}
        value={value}
        onChange={(e) => isType(e.target.value) && onChange(e.target.value)}
        hint={hint ?? (unsupported ? undefined : "As on your GST registration certificate.")} // the warning replaces it, to keep the screen short
        error={error}
        required={required}
      />
      {unsupported && (
        <Banner tone="warn">{NOT_SUPPORTED}</Banner>
      )}
    </>
  );
}
