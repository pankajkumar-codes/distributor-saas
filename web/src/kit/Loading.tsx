/**
 * A page's first read (production-ready item 8, #757): grey placeholder rows where the content will be, so the page
 * keeps its shape instead of showing one line of text and then jumping. Screen readers still hear "Loading…".
 * A failed read is tried again twice on its own (see App), which takes a few seconds, so after the first failure it
 * says so instead of looking stuck; the error message and Try again follow if the retries fail too.
 */
export function Loading({ query, rows = 4 }: { query?: { failureCount: number }; rows?: number }) {
  if (query && query.failureCount > 0) {
    return (
      <p className="loading" aria-busy="true" role="status">
        Having trouble loading. Trying again…
      </p>
    );
  }
  return (
    <div className="loading" aria-busy="true" role="status">
      <span className="visually-hidden">Loading…</span>
      <div className="skeleton" aria-hidden="true">
        {Array.from({ length: rows }, (_, i) => (
          <span key={i} className="skeleton-row" />
        ))}
      </div>
    </div>
  );
}
