import React, { useCallback, useEffect, useRef, useState } from 'react';

/**
 * Small typed data-fetching hook.
 *
 * Screens each used to carry their own `loading`/`error` state and sometimes
 * swallowed failures. This centralises the lifecycle: a request is tracked by
 * a token so a stale response cannot overwrite newer data, the previous
 * request is abandoned when dependencies change, and the error is converted
 * into a user-facing message.
 */

export interface AsyncDataOptions<T> {
  /** Skip fetching until the screen is ready (e.g. a project is selected). */
  enabled?: boolean;
  initialData?: T | null;
  /** Map a thrown value to the message shown by `ErrorState`. */
  errorMessage?: (error: unknown) => string;
}

export interface AsyncDataResult<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
  setData: React.Dispatch<React.SetStateAction<T | null>>;
}

const defaultErrorMessage = (error: unknown): string => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response
    ?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (error instanceof Error && error.message) return error.message;
  return 'The data could not be loaded. Please try again.';
};

export function useAsyncData<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  deps: React.DependencyList,
  options: AsyncDataOptions<T> = {}
): AsyncDataResult<T> {
  const {
    enabled = true,
    initialData = null,
    errorMessage = defaultErrorMessage,
  } = options;

  const [data, setData] = useState<T | null>(initialData);
  const [loading, setLoading] = useState<boolean>(enabled);
  const [error, setError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  // Keep the latest loader without making it a dependency, so inline arrow
  // functions do not re-trigger the effect on every render.
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const errorMessageRef = useRef(errorMessage);
  errorMessageRef.current = errorMessage;

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    let active = true;

    setLoading(true);
    setError(null);

    Promise.resolve()
      .then(() => loaderRef.current(controller.signal))
      .then((result) => {
        if (active && !controller.signal.aborted) setData(result);
      })
      .catch((err: unknown) => {
        if (!active || controller.signal.aborted) return;
        const name = (err as { name?: string })?.name;
        if (name === 'CanceledError' || name === 'AbortError') return;
        setError(errorMessageRef.current(err));
      })
      .finally(() => {
        if (active && !controller.signal.aborted) setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
    // The caller owns the dependency list; spreading it keeps that contract.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, reloadToken, ...deps]);

  const reload = useCallback(() => setReloadToken((token) => token + 1), []);

  return { data, loading, error, reload, setData };
}
