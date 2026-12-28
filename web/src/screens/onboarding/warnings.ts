import { gstinMessage } from "../../format/gstin";

// The words for the warning codes POST /b and POST /filing-profile/frequency return. They
// name no amount or date: those belong in refdata, and the window rows aren't loaded yet.
// Rule 61A of the CGST Rules settles the filing-frequency points (#899), so none of them sends the seller to a CA.
const WORDS: Record<string, string> = {
  pan_shape: gstinMessage("pan_shape"),
  gstin_not_z: gstinMessage("gstin_not_z"),
  address_state_mismatch:
    "Your address is in a different state from your GSTIN. A GSTIN belongs to one state, so please check both.",
  window_unknown:
    "We can't show the dates for changing your filing frequency yet. Rule 61A sets them; the GST portal shows whether your choice applies this quarter.",
  outside_window:
    "Your filing frequency choice may fall outside the period when rule 61A lets it change. Check on the GST portal that it was accepted.",
  last_return_unfiled:
    "A return that was due may not be filed yet. Rule 61A lets you choose quarterly filing only once the last return due is filed.",
  frequency_carried: "Your filing frequency was kept for the new GSTIN. Check it in Filing frequency.",
  carried_from_gstin_change: "Kept from your previous GSTIN.",
  platforms_not_saved: "We couldn't save where you sell. Add it in Settings → Business details.",
  previous_band_not_saved: "We couldn't save last year's turnover. Add it in Settings → Business details.",
  aato_above_threshold:
    "Your declared turnover is above the limit for quarterly filing (QRMP) set by rule 61A and Notification 84/2020-CT. Above it, you file monthly.",
};

export function warningText(code: string): string {
  return WORDS[code] ?? "Please check your business details.";
}
