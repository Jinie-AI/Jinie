import { useEffect, useState } from "react";
import { request } from "../shared/studioApi";
import type { Project } from "../shared/types";

type WebStatus = { ready: boolean; node: boolean; signed_in: boolean; project: string; setup: string | null };

// No-code install: publishes the web build to its own link, then a QR code puts the app on any phone's home screen.
export default function PhoneInstall({
  project,
  current,
  busy,
  active,
  endpoint,
  action,
  accept,
}: {
  project: Project;
  current: boolean;
  busy: boolean;
  active: boolean;
  endpoint: (path: string) => string;
  action: (work: () => Promise<void>) => void;
  accept: (p: Project) => void;
}) {
  const [status, setStatus] = useState<WebStatus | null>(null);
  const deployment = project.deployment;
  const publishing = project.status === "deploying";

  useEffect(() => {
    request<WebStatus>("/deploy/web-status").then(setStatus).catch(() => setStatus(null));
  }, [publishing]);

  const publish = () => action(async () => accept(await request<Project>(endpoint("/deploy"), "POST")));

  return (
    <div className="phone-install">
      <span>02 / ON YOUR PHONE — NO CODING</span>
      <h3>Scan it. Tap “Add to Home Screen”. Done.</h3>
      <p>
        Publishes this app to its own web address. Anyone can open it on Android or iPhone, and install it with its
        own icon and name. It opens full screen, like a store app. No Expo, no app store, no account needed.
      </p>
      {deployment ? (
        <div className="phone-install-result">
          {deployment.qr && <img src={deployment.qr} alt={"QR code for " + deployment.url} width={164} height={164} />}
          <div>
            <a className="phone-install-link" href={deployment.url} target="_blank" rel="noreferrer">
              {deployment.url} ↗
            </a>
            <ol>
              <li>Scan the QR code with the phone camera and open the link.</li>
              <li>
                <b>Android (Chrome):</b> tap ⋮ → <i>Install app</i> or <i>Add to Home screen</i>.
              </li>
              <li>
                <b>iPhone (Safari):</b> tap Share ⬆ → <i>Add to Home Screen</i>.
              </li>
            </ol>
            <small>Published {deployment.time}. Rebuild and publish again after changes.</small>
          </div>
        </div>
      ) : null}
      {status && !status.ready ? (
        <div className="phone-install-setup">
          <b>One-time setup on this computer</b>
          <p>
            Open a terminal and run <code>npx firebase-tools login</code>. Sign in with the Google account that owns
            the Firebase project <code>{status.project}</code>, then come back and publish.
          </p>
        </div>
      ) : null}
      <button
        className={deployment ? "secondary" : "primary"}
        disabled={!current || busy || active || (status !== null && !status.ready)}
        onClick={publish}
      >
        {publishing ? "Publishing…" : deployment ? "Publish again ↻" : "Publish & get QR code ↗"}
      </button>
      {!current && <small> Finish a current build first.</small>}
      {project.error && project.status === "ready" && /deploy|firebase|hosting/i.test(project.error) && (
        <p className="phone-install-error">{project.error}</p>
      )}
    </div>
  );
}
