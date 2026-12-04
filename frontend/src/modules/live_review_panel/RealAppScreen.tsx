import type { ReactNode } from "react";
import { API, previewAssetToken } from "../shared/studioApi";
import type { Project } from "../shared/types";
import type { DraftState } from "./useDraftPreview";

export default function RealAppScreen({
  project,
  draft,
  page,
  fallback,
  compact = false,
}: {
  project: Project;
  draft: DraftState;
  page: string;
  fallback: ReactNode;
  compact?: boolean;
}) {
  if (draft.status === "failed") return <>{fallback}</>;
  const token = previewAssetToken();
  const src =
    draft.directory &&
    API +
      "/projects/" +
      project.id +
      "/preview/" +
      (token ? "~" + encodeURIComponent(token) + "/" : "") +
      "draft/" +
      draft.directory +
      "/index.html?page=" +
      encodeURIComponent(page);
  return (
    <div className={"real-app-phone" + (compact ? " compact" : "")}>
      {src ? (
        <iframe
          key={src}
          title={page + " screen of the generated app"}
          src={src}
          sandbox="allow-scripts"
          referrerPolicy="no-referrer"
          loading="lazy"
        />
      ) : (
        <div className="real-app-loading">Generating the app…</div>
      )}
      {draft.status === "updating" && <span className="real-app-badge">Updating…</span>}
    </div>
  );
}
