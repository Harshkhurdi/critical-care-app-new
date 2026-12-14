import { useEffect, useRef } from "react";

export function usePolling(
  callback: () => void | Promise<void>,
  intervalMs: number,
  enabled = true,
) {
  const saved = useRef(callback);
  saved.current = callback;

  useEffect(() => {
    if (!enabled || intervalMs <= 0) return;

    const runIfVisible = () => {
      if (document.visibilityState === "visible") {
        void saved.current();
      }
    };

    const timer = window.setInterval(runIfVisible, intervalMs);
    document.addEventListener("visibilitychange", runIfVisible);

    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", runIfVisible);
    };
  }, [intervalMs, enabled]);
}
