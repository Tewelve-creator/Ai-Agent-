import { useEffect, useState } from "react";

export type CoachViewDetail = { path: string; step: number; view?: string };

export function useCoachView(path: string, initial: string) {
  const [view, setView] = useState(initial);
  useEffect(() => {
    const prepare = (event: Event) => {
      const detail = (event as CustomEvent<CoachViewDetail>).detail;
      if (detail.path === path && detail.view) setView(detail.view);
    };
    window.addEventListener("aioffice-feature-coach", prepare);
    return () => window.removeEventListener("aioffice-feature-coach", prepare);
  }, [path]);
  return [view, setView] as const;
}
