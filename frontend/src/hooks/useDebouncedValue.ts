import { useEffect, useState } from 'react';

/**
 * Debounce a value (including small filter objects) so server-side search
 * inputs do not fire one request per keystroke.
 */
export function useDebouncedValue<T>(value: T, delay = 300): T {
  const [debounced, setDebounced] = useState(value);
  const serialized = JSON.stringify(value);

  useEffect(() => {
    const handle = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(handle);
    // `serialized` captures value changes for primitives and filter objects.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [serialized, delay]);

  return debounced;
}
