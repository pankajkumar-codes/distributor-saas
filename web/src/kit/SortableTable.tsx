import { useEffect, useId, useRef, type ReactNode } from "react";

export type SortState<K extends string> = { shown: K | `-${K}` | undefined; setSort: (to: K | `-${K}` | undefined) => void };

/** A column heading that sorts the whole list by its column: ascending first, then the other way round (#796). */
export function SortTh<K extends string>({ column, state, right, children }: { column: K; state: SortState<K>; right?: boolean; children: ReactNode }) {
  const dir = state.shown === column ? "ascending" : state.shown === `-${column}` ? "descending" : undefined;
  return (
    <th scope="col" className={right ? "r" : undefined} aria-sort={dir}>
      <button type="button" className="sort-btn" onClick={() => state.setSort(dir === "ascending" ? `-${column}` : column)}>
        {children}
        <svg className={dir ? `sort-arrow ${dir}` : "sort-arrow"} viewBox="0 0 10 14" aria-hidden="true">
          <path className="up" d="M5 1 L9 6 H1 Z" />
          <path className="down" d="M5 13 L1 8 H9 Z" />
        </svg>
      </button>
    </th>
  );
}

/** The same sorts as one box, for a phone, where the headings are hidden or partly off the screen. */
export function SortSelect<K extends string>({ options, state }: { options: readonly { key: K; label: string }[]; state: SortState<K> }) {
  const id = useId();
  return (
    <div className="sort-select">
      <label htmlFor={id}>Sort by</label>
      <select id={id} value={state.shown ?? ""} onChange={(e) => state.setSort((e.target.value || undefined) as K | `-${K}` | undefined)}>
        {!state.shown && <option value="">Usual order</option>}
        {options.flatMap((o) => [
          <option key={o.key} value={o.key}>
            {o.label}, ascending
          </option>,
          <option key={`-${o.key}`} value={`-${o.key}`}>
            {o.label}, descending
          </option>,
        ])}
      </select>
    </div>
  );
}

/**
 * The box a list's rows scroll in, under headings that stay put, so the page itself fits the screen (#795). It goes back
 * to its top when `at` changes: another page, sort or search is a new set of rows.
 */
export function ListScroll({ at, children }: { at: string; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (box.current) box.current.scrollTop = 0;
  }, [at]);
  return (
    <div className="tablewrap listscroll" ref={box}>
      {children}
    </div>
  );
}
