import { useEffect } from 'react';

/**
 * Guard unsaved edits against accidental browser unload and anchor navigation
 * (UX-002). BrowserRouter does not expose navigation blocking, so in-app
 * confirmation is applied to anchor clicks; callers can also set `dirty` on
 * forms/dialogs while they are open.
 */
export function useUnsavedChangesGuard(
  dirty: boolean,
  message = 'You have unsaved changes. Leave this page and discard them?'
): void {
  useEffect(() => {
    if (!dirty) return;
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = message;
      return message;
    };
    const handleClick = (event: MouseEvent) => {
      const target = event.target as Element | null;
      const anchor = target?.closest?.('a[href]') as HTMLAnchorElement | null;
      if (!anchor || !anchor.getAttribute('href')) return;
      if (anchor.target === '_blank' || anchor.hasAttribute('download')) return;
      const proceed = window.confirm(message);
      if (!proceed) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    document.addEventListener('click', handleClick, true);
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload);
      document.removeEventListener('click', handleClick, true);
    };
  }, [dirty, message]);
}
