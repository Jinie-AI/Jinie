import { assetUrl } from "../shared/studioApi";
import { API } from "../shared/studioApi";
import type { StudioContext } from "../shared/useStudioController";
import PhoneInstall from "./PhoneInstall";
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
        Put the app on any phone in seconds with a QR code, download its own
        React Native project, or build a native app for the stores in one click.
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
        <PhoneInstall
          project={project}
          current={!!current}
          busy={busy}
          active={active}
          endpoint={endpoint}
          action={action}
          accept={accept}
        />
      </div>
      <StorePublish project={project} current={!!current} endpoint={endpoint} accept={accept} />
    </section>
  );
}
