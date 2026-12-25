import { useEffect, useRef, useState } from "react";
import type { SetURLSearchParams } from "react-router-dom";

import { useDebounced } from "./useDebounced";

/** Rows from "Load more" pages, each once: an insert between two page loads shifts the offsets. */
export function uniqueById<T extends { id: string }>(rows: T[]): T[] {
  const seen = new Set<string>();
  return rows.filter((r) => (seen.has(r.id) ? false : (seen.add(r.id), true)));
}

/**
 * A list's search box kept in ?q: typing writes the URL once it pauses, and a URL change the
 * user didn't type (Back, a link) puts its q back in the box.
 */
export function useUrlSearch(params: URLSearchParams, setParams: SetURLSearchParams) {
  const fromUrl = params.get("q") ?? "";
  const [search, setSearch] = useState(fromUrl);
  const q = useDebounced(search.trim());
  const written = useRef(q);

  // Only when the typed search settles on something new: setParams changes identity with
  // every URL change, and re-running on that would write the old q over a Back.
  useEffect(() => {
    if (written.current === q) return;
    written.current = q;
    setParams(
      (prev) => {
        if ((prev.get("q") ?? "") === q) return prev;
        const next = new URLSearchParams(prev);
        if (q) next.set("q", q);
        else next.delete("q");
        next.delete("page"); // a new search starts on its first page
        return next;
      },
      { replace: true },
    );
  }, [q, setParams]);

  useEffect(() => {
    written.current = fromUrl;
    setSearch((typed) => (typed.trim() === fromUrl ? typed : fromUrl));
  }, [fromUrl]);

  return { search, setSearch, q };
}

/** Rows a page of a list can have, and how many it has until the user chooses (#795). */
export const PER_PAGE_CHOICES = [10, 25, 50, 100];
export const PER_PAGE = 25;

/** Changes some of the URL's parameters and leaves the others; `undefined` takes one out. */
function withParams(prev: URLSearchParams, changes: Record<string, string | undefined>) {
  const next = new URLSearchParams(prev);
  for (const [k, v] of Object.entries(changes)) {
    if (v === undefined) next.delete(k);
    else next.set(k, v);
  }
  return next;
}

/**
 * A list's page and its rows per page, kept in ?page (1-based in the URL, 0-based here) and ?per. Page 1 and the usual
 * size leave the URL clean. A new size starts on page 1: the old page number would point at other rows.
 */
export function useUrlPage(params: URLSearchParams, setParams: SetURLSearchParams) {
  const raw = Number(params.get("page"));
  const page = Number.isInteger(raw) && raw > 1 ? raw - 1 : 0;
  const asked = Number(params.get("per"));
  const per = PER_PAGE_CHOICES.includes(asked) ? asked : PER_PAGE;
  const setPage = (to: number) => setParams((prev) => withParams(prev, { page: to > 0 ? String(to + 1) : undefined }));
  const setPer = (to: number) => setParams((prev) => withParams(prev, { per: to === PER_PAGE ? undefined : String(to), page: undefined }));
  return { page, setPage, per, setPer };
}

/**
 * A list's sort, kept in ?sort as a column key, with "-" in front for descending. The server sorts the whole list, so a
 * new sort starts on page 1 (#796). `usual` names the order the list has without ?sort when a column shows it, so that
 * heading carries its arrow from the start. `sort` is what to send; `shown` is what the headings show.
 */
export function useUrlSort<K extends string>(params: URLSearchParams, setParams: SetURLSearchParams, columns: readonly K[], usual?: K | `-${K}`) {
  const raw = params.get("sort") ?? "";
  const sort = (columns as readonly string[]).includes(raw.replace(/^-/, "")) ? (raw as K | `-${K}`) : undefined;
  const setSort = (to: K | `-${K}` | undefined) => setParams((prev) => withParams(prev, { sort: to === usual ? undefined : to, page: undefined }));
  return { sort, shown: sort ?? usual, setSort };
}
