import { useCallback, useEffect, useRef } from 'react';
import { ApiError } from '../api/client';

// Orders a page's own requests. Call begin() just before starting a request;
// the function it returns says whether that request is still the latest one
// (no newer request has started and the page is still shown). A slow answer
// to an older request is then dropped instead of replacing newer results.
export function useLatestRequest(): () => () => boolean {
  const latest = useRef(0);

  useEffect(() => {
    const counter = latest;
    // Leaving the page makes every request still on its way out of date.
    return () => { counter.current += 1; };
  }, []);

  return useCallback(() => {
    latest.current += 1;
    const id = latest.current;
    return () => latest.current === id;
  }, []);
}

// The message to show when loading `what` failed, or null when the request
// was refused as signed out (the sign-in page takes over then).
export function loadFailureMessage(err: unknown, what: string): string | null {
  if (err instanceof ApiError) {
    if (err.status === 401) return null;
    return `Could not load ${what}. ${err.message}`;
  }
  return `Could not load ${what}. Check the connection to BIND and try again.`;
}
