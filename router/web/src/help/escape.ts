// src/help/escape.ts
import { useEffect, useRef } from 'react';

// Every open window listens for Escape. This listener is there before any of them, so that one press
// closes only what lies on top: the help over an editor, or the text of an (i).
const open: (() => void)[] = [];
window.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape' || e.isComposing || !open.length) return;
  e.stopImmediatePropagation();
  e.preventDefault();
  open.at(-1)!();
}, true);

/** Closes something with Escape, and nothing under it. */
export function useEscape(active: boolean, close: () => void) {
  const now = useRef(close);
  useEffect(() => { now.current = close; });
  useEffect(() => {
    if (!active) return;
    const f = () => now.current();
    open.push(f);
    return () => void open.splice(open.indexOf(f), 1);
  }, [active]);
}
