import { formatDateTimeIst } from "../../format/dates";
import { Button } from "../../kit/Button";

/**
 * The top of a solved support request (issue #844): a full-width banner that says Solved, with Reopen right beside the
 * word, on the customer's page and the team's. While it shows, the page greys out its message box.
 */
export function SolvedBanner({ closedAt, note, onReopen, busy }: { closedAt: string | null; note: string; onReopen: () => void; busy: boolean }) {
  return (
    <section className="sr-solved" aria-label="This request is solved">
      <div className="sr-solved-row">
        <span className="sr-solved-mark" aria-hidden="true">
          ✓
        </span>
        <b className="sr-solved-word">Solved</b>
        <Button type="button" variant="secondary" busy={busy} onClick={onReopen}>
          Reopen
        </Button>
      </div>
      <p className="sr-solved-note">
        {closedAt ? `Marked as solved on ${formatDateTimeIst(closedAt)}. ` : ""}
        {note}
      </p>
    </section>
  );
}
