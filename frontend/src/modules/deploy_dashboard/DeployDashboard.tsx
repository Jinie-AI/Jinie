import { assetUrl } from "../shared/studioApi";
import { API, request } from "../shared/studioApi";
import type { StudioContext } from "../shared/useStudioController";
import StorePublish from "./StorePublish";
// Deployment dashboard: download the app-specific project, publish the native app to the stores, or host the web build.
export default function DeployDashboard({
  project,
  busy,
  active,
  current,
  endpoint,
  action,
  accept,
}: Pick<
  StudioContext,
  | "project"
  | "busy"
  | "device"
  | "active"
  | "current"
  | "endpoint"
  | "action"
  | "accept"
>) {
  if (!project) return null;
  return (
    <section className="panel deploy-panel">
      <div className="small-orb">↗</div>
      <span className="eyebrow">TAKE IT FURTHER</span>
      <h2>A build you can take with you.</h2>
      <p>
        Download this app's own React Native project, build an installable
        Android app or publish to the app stores in one click, or host its web build.
      </p>
      <div className="deploy-cards">
        <div>
          <span>01 / NATIVE PROJECT</span>
          <h3>Open it. Run it. Make it yours.</h3>
          <p>
            One file per approved screen, this app's theme, catalogue and store
            identifiers, a tested Expo SDK 58 lockfile, plus SRS, traceability and
            build checks in docs/.
          </p>
          {current ? (
            <a className="primary" href={assetUrl(API + endpoint("/download"))}>
              Download ZIP ↓
            </a>
          ) : (
            <small>Finish a current build first.</small>
          )}
        </div>
        <div>
          <span>02 / FIREBASE HOSTING</span>
          <h3>Share the browser experience.</h3>
          <p>
            Requires Firebase CLI login and JINIE_FIREBASE_PROJECT on the
            backend. Hosting publishes the web build; it does not install a
            native app.
          </p>
          <button
            className="secondary"
            disabled={!current || busy || active}
            onClick={() =>
              action(async () =>
                accept(await request(endpoint("/deploy"), "POST")),
              )
            }
          >
            Deploy to Firebase ↗
          </button>
        </div>
      </div>
      <StorePublish project={project} current={!!current} endpoint={endpoint} accept={accept} />
      {project.deployment && (
        <div className="alert">
          <a href={project.deployment.url} target="_blank" rel="noreferrer">
            {project.deployment.url}
          </a>
          <span>{project.deployment.time}</span>
        </div>
      )}
    </section>
  );
}
