// A small in-memory cache. Entries can expire.
export function createCache({ ttlMs, now = Date.now } = {}) {
  const entries = new Map();
  const alive = (key) => {
    const entry = entries.get(key);
    if (entry === undefined) return undefined;
    if (entry.expires !== undefined && now() >= entry.expires) {
      entries.delete(key);
      return undefined;
    }
    return entry;
  };
  return {
    get(key) {
      return alive(key)?.value;
    },
    set(key, value, options = {}) {
      const life = options.ttlMs ?? ttlMs;
      entries.set(key, { value, expires: life === undefined ? undefined : now() + life });
    },
    has(key) {
      return alive(key) !== undefined;
    },
    get size() {
      for (const key of [...entries.keys()]) alive(key);
      return entries.size;
    },
  };
}
