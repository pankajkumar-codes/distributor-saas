export function NavIcon({ d }: { d: string }) {
  // Paths are fixed strings from nav.ts (mocks v16), never user data.
  return <svg viewBox="0 0 24 24" aria-hidden="true" dangerouslySetInnerHTML={{ __html: d }} />;
}
