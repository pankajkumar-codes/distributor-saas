import { forwardRef, useRef, useState, type ChangeEvent, type InputHTMLAttributes } from "react";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & { button?: string };

/**
 * A file chooser in the Look C style (#737): a dashed drop area with a "Choose a file" button and the chosen name.
 * The real file input lies over the whole area, invisible, so a click, a keyboard press or a dropped file all reach
 * the browser's own control, and its <label> still names it for screen readers and tests.
 */
export const FilePicker = forwardRef<HTMLInputElement, Props>(function FilePicker({ button, className, onChange, multiple, disabled, ...rest }, ref) {
  const [chosen, setChosen] = useState("");
  const own = useRef<HTMLInputElement | null>(null);
  const setRef = (el: HTMLInputElement | null) => {
    own.current = el;
    if (typeof ref === "function") ref(el);
    else if (ref) ref.current = el;
  };
  // A card that clears the input by code after sending (input.value = "", which empties its files) re-renders, and the
  // old name goes with it.
  const shown = chosen && own.current?.files?.length ? chosen : "";
  const change = (e: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    setChosen(files.length === 0 ? "" : files.length === 1 ? files[0].name : `${files.length} files`);
    onChange?.(e);
  };
  return (
    <div className={`filepick${disabled ? " is-disabled" : ""}${className ? ` ${className}` : ""}`}>
      <input ref={setRef} type="file" multiple={multiple} disabled={disabled} onChange={change} {...rest} />
      <span className="btn btn-secondary btn-sm" aria-hidden="true">
        {button ?? (multiple ? "Choose files" : "Choose a file")}
      </span>
      <span className="filepick-name" aria-hidden="true">
        {shown || (multiple ? "or drop them here" : "or drop it here")}
      </span>
    </div>
  );
});
