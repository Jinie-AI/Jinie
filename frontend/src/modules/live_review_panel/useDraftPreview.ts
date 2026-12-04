import { useEffect, useState } from "react";
import { request } from "../shared/studioApi";
import type { Project } from "../shared/types";
import type { ScreenConfigData } from "./HtmlScreenMockup";

export type DraftState = {
  directory: string | null;
  status: "loading" | "ready" | "updating" | "failed";
};

// Compiles the real generated app (same code generator and bundler as a build) from the current, possibly unsaved,
// design. The Screens tab shows this app, so what is reviewed is exactly what Preview and the export contain.
export function useDraftPreview(
  project: Project,
  screenConfigs: Record<string, ScreenConfigData>,
): DraftState {
  const key = JSON.stringify([
    project.id,
    project.revision,
    project.design,
    screenConfigs,
    project.requirements.map((r) => r.page),
  ]);
  const [result, setResult] = useState<{ key: string; directory: string | null; failed: boolean }>({
    key: "",
    directory: null,
    failed: false,
  });
  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(() => {
      request<{ directory: string }>("/projects/" + project.id + "/draft-preview", "POST", {
        design: project.design,
        screen_configs: screenConfigs,
      })
        .then((draft) => !cancelled && setResult({ key, directory: draft.directory, failed: false }))
        .catch(() => !cancelled && setResult((r) => ({ key, directory: r.directory, failed: !r.directory })));
    }, 600);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // `key` captures every input that changes the generated app.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  if (result.failed) return { directory: null, status: "failed" };
  if (!result.directory) return { directory: null, status: "loading" };
  return { directory: result.directory, status: result.key === key ? "ready" : "updating" };
}
