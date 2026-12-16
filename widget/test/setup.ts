/**
 * Newer Node versions ship an experimental global `localStorage` that shadows jsdom's and is
 * unusable without a file. Tests get a plain in-memory Storage instead, whatever the Node version.
 */
function memoryStorage(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: (key) => data.get(key) ?? null,
    key: (index) => Array.from(data.keys())[index] ?? null,
    removeItem: (key) => void data.delete(key),
    setItem: (key, value) => void data.set(key, String(value)),
  };
}

Object.defineProperty(window, "localStorage", { value: memoryStorage(), configurable: true });
