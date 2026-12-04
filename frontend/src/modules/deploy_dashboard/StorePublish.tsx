import { useEffect, useState } from "react";
import { API, authHeaders, request } from "../shared/studioApi";
import type { Project, StoreBuild } from "../shared/types";

type StoreStatus = {
  expo_account: string | null;
  personal_token: boolean;
  error: string | null;
  google_key: boolean;
  apple_key: boolean;
};
type Target = "apk" | "play_store" | "app_store";

const RUNNING = new Set(["PREPARING", "NEW", "IN_QUEUE", "IN_PROGRESS", "PENDING_CANCEL"]);
const LABELS: Record<Target, string> = { apk: "Android APK", play_store: "Google Play", app_store: "App Store" };
const STATUS_TEXT: Record<string, string> = {
  PREPARING: "Preparing project and uploading to Expo…",
  NEW: "Queued on Expo…",
  IN_QUEUE: "Waiting for a free build machine on Expo…",
  IN_PROGRESS: "Building on Expo's servers…",
  FINISHED: "Build finished",
  ERRORED: "Build failed",
  CANCELED: "Build cancelled",
  FAILED: "Could not start the build",
  TIMEOUT: "Still queued on Expo — check again later",
};

async function upload(path: string, body: FormData) {
  const response = await fetch(API + path, { method: "POST", headers: authHeaders(), body });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Upload failed.");
  return result;
}

// One-click native publishing: builds the exported app on Expo (EAS) as an installable APK or submits it to the stores.
export default function StorePublish({
  project,
  current,
  endpoint,
  accept,
}: {
  project: Project;
  current: boolean;
  endpoint: (path: string) => string;
  accept: (p: Project) => void;
}) {
  const [status, setStatus] = useState<StoreStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [setup, setSetup] = useState(false);
  const [token, setToken] = useState("");
  const [apple, setApple] = useState({ key_id: "", issuer_id: "", team_id: "" });
  const build: StoreBuild | undefined = project.store;
  const running = !!build && RUNNING.has(build.status);

  useEffect(() => {
    request<StoreStatus>("/store/status").then(setStatus).catch((e) => setError(e.message));
  }, []);

  // Store builds take minutes; refresh the project while one is running.
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(async () => {
      try {
        accept(await request<Project>(endpoint("")));
      } catch {
        /* keep polling */
      }
    }, 10000);
    return () => window.clearInterval(timer);
  }, [running, endpoint, accept]);

  async function run(job: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await job();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }
  const publish = (target: Target) =>
    run(async () => accept(await request<Project>(endpoint("/store-deploy"), "POST", { target })));
  const refreshStatus = async () => setStatus(await request<StoreStatus>("/store/status?refresh=true"));

  const connected = !!status?.expo_account;
  const disabled = !current || busy || running || !connected;

  return (
    <div className="store-publish">
      <span>03 / APP STORES</span>
      <h3>Publish the native app in one click.</h3>
      <p>
        Jinie builds this exact export on Expo's cloud build servers. The Android APK is free and installs on
        any Android phone. Store publishing submits a signed build to Google Play (internal testing) or the App
        Store (TestFlight) using your developer account keys.
      </p>
      <div className="store-account">
        {status === null ? (
          <small>Checking Expo connection…</small>
        ) : connected ? (
          <small>
            ✓ Expo account <b>{status.expo_account}</b>
            {status.personal_token ? " (your token)" : " (server login)"} · Play key{" "}
            {status.google_key ? "✓" : "—"} · App Store key {status.apple_key ? "✓" : "—"}
          </small>
        ) : (
          <small className="store-warning">{status.error}</small>
        )}
        <button className="link-button" onClick={() => setSetup(!setup)}>
          {setup ? "Hide setup" : "Accounts & keys"}
        </button>
      </div>

      <div className="store-actions">
        <button className="primary" disabled={disabled} onClick={() => publish("apk")}>
          Build Android app (free) ↓
        </button>
        <button className="secondary" disabled={disabled || !status?.google_key} onClick={() => publish("play_store")}
          title={status?.google_key ? "" : "Add a Google Play key under Accounts & keys"}>
          Publish to Play Store ▶
        </button>
        <button className="secondary" disabled={disabled || !status?.apple_key} onClick={() => publish("app_store")}
          title={status?.apple_key ? "" : "Add an App Store Connect key under Accounts & keys"}>
          Publish to App Store
        </button>
      </div>
      {!current && <small>Finish a current build first.</small>}

      {build && (
        <div className={"store-build " + (build.status === "FINISHED" ? "done" : build.error ? "failed" : "")}>
          <div>
            <b>{LABELS[build.target as Target] || "Build"}</b> · {STATUS_TEXT[build.status] || build.status}
            {running && <i className="store-spinner" aria-hidden />}
            {build.revision !== project.revision && <small> (built from an older revision)</small>}
          </div>
          {build.error && <pre>{build.error}</pre>}
          {build.status === "FINISHED" && (
            <div className="store-result">
              {build.qr && <img src={build.qr} alt="Scan to install" width={150} height={150} />}
              <div>
                {build.target === "apk" ? (
                  <>
                    <p>Scan with an Android phone camera, or download the APK and open it on the phone.</p>
                    {build.artifact_url && (
                      <a className="primary" href={build.artifact_url} target="_blank" rel="noreferrer">
                        Download APK ↓
                      </a>
                    )}
                  </>
                ) : (
                  <p>
                    The build was submitted to {LABELS[build.target as Target]}. Review and release it in{" "}
                    {build.target === "play_store" ? "Google Play Console → Testing → Internal testing" : "App Store Connect → TestFlight"}.
                  </p>
                )}
              </div>
            </div>
          )}
          {build.build_id && !["FINISHED", "ERRORED", "CANCELED"].includes(build.status) && (
            <button
              type="button"
              className="text-button"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  await request(endpoint("/store-deploy/refresh"), "POST");
                  accept(await request<Project>(endpoint("")));
                })
              }
            >
              ↻ Check again
            </button>
          )}
          {build.build_page && (
            <a href={build.build_page} target="_blank" rel="noreferrer">
              Open build page and logs on expo.dev ↗
            </a>
          )}
        </div>
      )}

      {setup && (
        <div className="store-setup">
          <div>
            <h4>1 · Expo account (free)</h4>
            <p>
              Create a free account at expo.dev, then Account settings → Access tokens → Create token. Builds run
              on that account's free build quota.
            </p>
            <div className="store-row">
              <input type="password" placeholder="Expo access token" value={token} onChange={(e) => setToken(e.target.value)} />
              <button className="secondary" disabled={busy || token.length < 20}
                onClick={() => run(async () => { setStatus(await request<StoreStatus>("/store/expo-token", "POST", { token })); setToken(""); })}>
                Connect
              </button>
            </div>
          </div>
          <div>
            <h4>2 · Google Play (optional)</h4>
            <p>
              Needs a Google Play developer account. Create a service account with release access in Play Console
              and upload its JSON key. Google requires the very first release of a new app to be uploaded by hand
              in Play Console; after that Jinie publishes updates in one click.
            </p>
            <input type="file" accept="application/json,.json"
              onChange={(e) => { const file = e.target.files?.[0]; if (file) run(async () => { const body = new FormData(); body.append("file", file); await upload("/store/google-key", body); await refreshStatus(); }); }} />
          </div>
          <div>
            <h4>3 · App Store (optional)</h4>
            <p>Needs the Apple Developer Program. Upload an App Store Connect API key (.p8) with its IDs.</p>
            <div className="store-row">
              <input placeholder="Key ID" value={apple.key_id} onChange={(e) => setApple({ ...apple, key_id: e.target.value })} />
              <input placeholder="Issuer ID" value={apple.issuer_id} onChange={(e) => setApple({ ...apple, issuer_id: e.target.value })} />
              <input placeholder="Team ID" value={apple.team_id} onChange={(e) => setApple({ ...apple, team_id: e.target.value })} />
            </div>
            <input type="file" accept=".p8"
              onChange={(e) => { const file = e.target.files?.[0]; if (file) run(async () => { const body = new FormData(); body.append("file", file); Object.entries(apple).forEach(([k, v]) => body.append(k, v.trim())); await upload("/store/apple-key", body); await refreshStatus(); }); }} />
          </div>
        </div>
      )}
      {error && <div className="alert store-warning">{error}</div>}
    </div>
  );
}
