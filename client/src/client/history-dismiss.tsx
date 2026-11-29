import { useEffect, useRef } from 'react';

export function HistoryDismiss({setOpen}: {setOpen: (open: boolean) => void}) {
  const marker = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const root = marker.current?.closest('.cp-root');
    if (!root) return;
    const doc = root.ownerDocument;
    const hostDialog = root.closest('dialog, [role="dialog"]');
    const trigger = doc.activeElement instanceof HTMLElement && doc.activeElement.matches('[data-history-toggle]')
      ? doc.activeElement : null;
    function outside(event: MouseEvent) {
      const target = event.target;
      if (!(target instanceof Element)) return;
      const dialog = target.closest('dialog, [role="dialog"]');
      if ((dialog && dialog !== hostDialog) || target.closest('[role="menu"]')) return;
      if (root?.contains(target) && target.closest('.cp-conversations, [data-history-toggle]')) return;
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return;
      if (Array.from(doc.querySelectorAll('dialog[open], [role="dialog"], [role="menu"]'))
        .some(el => el !== hostDialog && !el.closest('details:not([open])') && el.getClientRects().length)) return;
      if (event.target instanceof Element && event.target.closest('details[open]')) return;
      event.preventDefault();
      setOpen(false);
      trigger?.focus();
    }
    doc.addEventListener('click', outside, true);
    doc.addEventListener('keydown', escape, true);
    return () => {
      doc.removeEventListener('click', outside, true);
      doc.removeEventListener('keydown', escape, true);
    };
  }, [setOpen]);
  return <span hidden ref={marker}/>;
}
