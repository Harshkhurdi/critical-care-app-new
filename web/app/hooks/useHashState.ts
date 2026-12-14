import { useCallback, useEffect, useState } from "react";
import { defaultTenderSelection, readTenderSelection } from "../tender-visibility";
import type { NavViewKey, RouteState } from "../lib/types";

const validViews = new Set<NavViewKey>([
  "overview",
  "tenders",
  "pipeline",
  "rate-contracts",
  "scan-monitor",
  "review-queue",
  "institutions",
  "coverage",
  "assistance",
  "activity",
  "insights",
  "settings",
]);

export function parseHashRoute(hash: string): RouteState {
  const cleaned = hash.startsWith("#") ? hash.slice(1) : hash;
  const [requested, query = ""] = cleaned.split("?", 2);
  const view: NavViewKey = validViews.has(requested as NavViewKey)
    ? (requested as NavViewKey)
    : "overview";
  return {
    view,
    selection: view === "tenders" ? readTenderSelection(query) : defaultTenderSelection,
  };
}

export function useHashState(onViewChange?: () => void) {
  const [route, setRoute] = useState<RouteState>({
    view: "overview",
    selection: defaultTenderSelection,
  });

  useEffect(() => {
    setRoute(parseHashRoute(window.location.hash));
    const onHashChange = (event: HashChangeEvent) => {
      const hash = window.location.hash;
      if (hash === "#main-content") return;
      const next = parseHashRoute(hash);
      setRoute(next);
      const prevHash = (() => {
        try {
          return new URL(event.oldURL).hash;
        } catch {
          return "";
        }
      })();
      if (next.view !== parseHashRoute(prevHash).view) {
        onViewChange?.();
      }
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, [onViewChange]);

  const navigate = useCallback((hash: string) => {
    const normalized = hash.startsWith("#") ? hash : `#${hash}`;
    if (window.location.hash !== normalized) {
      window.location.hash = normalized;
    } else {
      setRoute(parseHashRoute(normalized));
    }
  }, []);

  return { route, navigate };
}
