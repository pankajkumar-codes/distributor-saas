import type { Ready } from "./signatureImage";

/**
 * The picked signature or logo on white, as it will print (D-173). With its background removed, the picture as it was
 * sits beside it and the person picks one; otherwise there is only the one picture.
 */
export function PictureChoice({ ready, keep, onKeep, what }: {
  ready: Ready;
  /** Whether the original is the one picked. */
  keep: boolean;
  onKeep: (keep: boolean) => void;
  what: "signature" | "logo";
}) {
  if (!ready.original) {
    return (
      <>
        <div className="sig-box">
          <img src={ready.image} alt={`The ${what} you chose`} />
        </div>
        {ready.notCleaned && (
          <p className="hint">
            We didn't remove a background, because this {what} isn't on a plain white or light one. It will print as you see it here.
          </p>
        )}
      </>
    );
  }
  const options = [
    { value: false, src: ready.image, label: "Background removed", alt: `Your ${what} with the background removed` },
    { value: true, src: ready.original, label: "Original", alt: `Your ${what} as you uploaded it` },
  ];
  return (
    <>
      <div className="pic-choice" role="radiogroup" aria-label={`Which ${what} to save`}>
        {options.map((o) => (
          <label key={o.label} className={`pic-option${keep === o.value ? " on" : ""}`}>
            <img src={o.src} alt={o.alt} />
            <span>
              <input type="radio" name={`${what}-picture`} checked={keep === o.value} onChange={() => onKeep(o.value)} /> {o.label}
            </span>
          </label>
        ))}
      </div>
      <p className="hint">Shown on white, as it prints. If part of your {what} is missing, choose Original or try a clearer photo.</p>
    </>
  );
}
