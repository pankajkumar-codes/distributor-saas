import { usePlan } from "./plan";

const rupees = (n: number) => `₹${n.toLocaleString("en-IN")}`;

/**
 * The plan next to the file (R1-M9). While the server says `free_for_now` nothing is charged and no price is decided, so
 * the line says only that (#818). Once the flag is off it shows the plan's prices.
 * If the plan can't be read the panel shows nothing; the server still decides whether the file may be made.
 */
export function PlanNotice({ businessId }: { businessId: string }) {
  const plan = usePlan(businessId).data;
  if (!plan) return null;
  return (
    <div aria-label="Your plan" role="group">
      <p className="hint">
        {plan.free_for_now ? (
          "Free during our launch. No card needed. We'll email you 30 days before any price starts."
        ) : (
          <>
            <b>{plan.name} plan:</b> {rupees(plan.monthly_rupees)} a month, or {rupees(plan.quarterly_rupees)} a quarter, {plan.gst_note}.
          </>
        )}
      </p>
    </div>
  );
}
