import { NavLink } from "react-router-dom";

import { groupOf, listsOf, uploadsPath, type SECTIONS, type Upload } from "./sections";

/** The pages of Upload your reports (#949), each with how many of its files need the seller. */
export function UploadNav({ businessId, shown, uploads }: { businessId: string; shown: typeof SECTIONS; uploads: Upload[] }) {
  return (
    <nav className="ltabs upload-nav" aria-label="Upload pages">
      <NavLink to={uploadsPath(businessId)} end>
        Overview
      </NavLink>
      {shown.map((s) => {
        const n = uploads.filter((u) => listsOf(s.id).includes(u.section) && groupOf(u, uploads) === "todo").length;
        return (
          <NavLink key={s.id} to={uploadsPath(businessId, s.id)}>
            {s.short}{" "}
            {n > 0 && (
              <span className="chip chip-warn">
                {n}
                <span className="visually-hidden"> {n === 1 ? "needs" : "need"} you</span>
              </span>
            )}
          </NavLink>
        );
      })}
    </nav>
  );
}
