import { useEffect, useState } from "react";
import { request } from "../shared/studioApi";
import type { Project } from "../shared/types";

type WebStatus = { ready: boolean; node: boolean; signed_in: boolean; project: string; setup: string | null };
type PhoneLink = { url: string; qr: string; network: string };

// Phone QR: every built app gets a QR code automatically (same Wi-Fi, no setup). Publishing online is optional
// and gives a link that works anywhere.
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
  // The phone link belongs to one build; results for an older build are ignored.
  const buildKey = project.id + ":" + project.build_revision;
  const [fetched, setFetched] = useState<{ key: string; link: PhoneLink | null; error: string } | null>(null);
  const local = current && fetched?.key === buildKey ? fetched.link : null;
  const localError = current && fetched?.key === buildKey ? fetched.error : "";
  const deployment = project.deployment;
  const publishing = project.status === "deploying";

  useEffect(() => {
    request<WebStatus>("/deploy/web-status").then(setStatus).catch(() => setStatus(null));
  }, [publishing]);

  useEffect(() => {
    if (!current) return;
    const key = project.id + ":" + project.build_revision;
    request<PhoneLink>("/projects/" + project.id + "/phone-link")
      .then((link) => setFetched({ key, link, error: "" }))
      .catch((e: unknown) =>
        setFetched({ key, link: null, error: e instanceof Error ? e.message : "Phone link unavailable." }),
      );
  }, [current, project.id, project.build_revision]);

  const publish = () => action(async () => accept(await request<Project>(endpoint("/deploy"), "POST")));
  // An online link works anywhere, so it is shown first once published.
  const shown = deployment ? { url: deployment.url, qr: deployment.qr, note: "Works on any network." } : local
    ? { url: local.url, qr: local.qr, note: "Phone on the same Wi-Fi as this computer." } : null;

  return (
    <div className="phone-install">
      <span>02 / ON YOUR PHONE</span>
      <h3>Scan the QR code with your phone camera.</h3>
      {shown ? (
        <div className="phone-install-result">
          {shown.qr && <img src={shown.qr} alt={"QR code for " + shown.url} width={164} height={164} />}
          <div>
            <a className="phone-install-link" href={shown.url} target="_blank" rel="noreferrer">
              {shown.url} ↗
            </a>
            <p>{shown.note} The app opens straight away. To keep it, use “Add to Home Screen”.</p>
          </div>
        </div>
      ) : (
        <p>{current ? localError || "Making the QR code…" : "Build the app to get its QR code."}</p>
      )}
      <details className="phone-install-online">
        <summary>{deployment ? "Online link" : "Need a link that works anywhere?"}</summary>
        {status && !status.ready ? (
          <p>
            Sign in to Firebase once on this computer: <code>npx firebase-tools login</code> (Google account that owns
            the Firebase project <code>{status.project}</code>). After that, publishing is one click.
          </p>
        ) : null}
        <button
          className="secondary"
          disabled={!current || busy || active || (status !== null && !status.ready)}
          onClick={publish}
        >
          {publishing ? "Publishing…" : deployment ? "Publish again ↻" : "Publish online ↗"}
        </button>
        {deployment && <small> Published {deployment.time}.</small>}
      </details>
      {project.error && project.status === "ready" && /deploy|firebase|hosting/i.test(project.error) && (
        <p className="phone-install-error">{project.error}</p>
      )}
    </div>
  );
}
