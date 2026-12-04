import { API, assetUrl } from "../shared/studioApi";
import type { StudioContext } from "../shared/useStudioController";
// Live activity: timestamped backend events with their level; the full log can be downloaded as a text file.
export default function LiveLogStream({
  project,
  active,
  endpoint,
}: Pick<StudioContext, "project" | "active" | "endpoint">) {
  if (!project) return null;
  const problems = project.events.filter((e) => e.level === "error" || e.level === "warning").length;
  return (
    <details className="panel live-logs" open={active}>
      <summary>
        <span className="tiny-dot" /> Engine activity{" "}
        <small>
          {project.events.length} events{problems ? ` · ${problems} warnings/errors` : ""}
        </small>
        <a className="log-download" href={assetUrl(API + endpoint("/logs"))} download onClick={(e) => e.stopPropagation()}>
          Download log ↓
        </a>
      </summary>
      <div role="log">
        {project.events.map((e) => (
          <div key={e.id} className={"log-" + (e.level || "info")}>
            <time>{new Date(e.time).toLocaleTimeString()}</time>
            <b>{e.stage}</b>
            <span>{e.message}</span>
          </div>
        ))}
      </div>
    </details>
  );
}
