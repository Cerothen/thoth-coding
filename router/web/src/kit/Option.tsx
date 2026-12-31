// src/kit/Option.tsx
import { useLocation } from '@tanstack/react-router';
import { createContext, useContext, useEffect, useRef, type ReactNode } from 'react';

/** The option an editor was opened for. On a page it is the #hash of the address instead. */
export const WantedOption = createContext<string | null>(null);

/** Marks the place of an option of the tree. When somebody looks for it, it comes into view, has the focus and is lit up for a moment. */
export function Option({ id, children }: { id: string; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const at = useLocation(), inEditor = useContext(WantedOption);
  const wanted = (inEditor ?? at.hash) === id;
  useEffect(() => {
    const el = box.current;
    if (!wanted || !el) return;
    // After the window has opened and taken the focus itself.
    const start = setTimeout(() => {
      el.scrollIntoView({ block: 'center' });
      el.querySelector<HTMLElement>('input, textarea, select, button:not(.ui-info)')?.focus({ preventScroll: true });
      el.dataset.found = '';
    }, 300);
    const end = setTimeout(() => delete el.dataset.found, 2800);
    return () => { clearTimeout(start); clearTimeout(end); delete el.dataset.found; };
  }, [wanted, at]);
  return <div ref={box} data-option={id}>{children}</div>;
}
