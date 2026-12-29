/**
 * Runs at most `most` of the given calls at a time; the rest wait their turn. A business with a hundred invoices has a
 * check per file (#949), and sent together they would use up the API's shared limit for everyone.
 */
export function fewAtOnce(most: number) {
  let running = 0;
  const waiting: (() => void)[] = [];
  return async <T>(work: () => Promise<T>): Promise<T> => {
    if (running >= most) await new Promise<void>((go) => waiting.push(go));
    else running++;
    try {
      return await work();
    } finally {
      const next = waiting.shift();
      if (next) next(); // hands its place over
      else running--;
    }
  };
}

/** Shared by every read that is made once per file. */
export const perFile = fewAtOnce(6);
