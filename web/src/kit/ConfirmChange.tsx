import { Button } from "./Button";
import { Dialog } from "./Dialog";

/** What one setting's pop-up says. Each part is a heading with its points, so a later part (a price, say) is one more entry. */
export type ChangeText = {
  title: string;
  parts: { heading: string; points: string[] }[];
  warning?: string;
  confirm: string;
  back?: string;
};

/**
 * Asked before any on/off setting changes (#811, D-185): what the person gets or loses, what stays, and a way back.
 * Go back, ×, Escape and a click outside all change nothing. Go back comes first, so it holds the focus when it opens.
 */
export function ConfirmChange({ text, busy, onConfirm, onBack }: { text: ChangeText; busy: boolean; onConfirm: () => void; onBack: () => void }) {
  const back = () => {
    if (!busy) onBack(); // once it is sent, wait for the answer
  };
  return (
    <Dialog
      title={text.title}
      onClose={back}
      footer={
        <>
          <Button type="button" variant="secondary" disabled={busy} onClick={back}>
            {text.back ?? "Go back"}
          </Button>
          <Button type="button" busy={busy} onClick={onConfirm}>
            {text.confirm}
          </Button>
        </>
      }
    >
      {text.parts.map((p) => (
        <section key={p.heading} className="change-part">
          <h3>{p.heading}</h3>
          <ul>
            {p.points.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </section>
      ))}
      {text.warning && <p className="change-warn">{text.warning}</p>}
    </Dialog>
  );
}
