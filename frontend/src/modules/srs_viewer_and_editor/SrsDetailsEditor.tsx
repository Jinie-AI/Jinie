import { useEffect, useState } from "react";
import { API, authHeaders, request } from "../shared/studioApi";
import type { Project } from "../shared/types";

type Editable = {
  purpose: string;
  users: string[];
  constraints: string[];
  assumptions: string[];
  acceptance: Record<string, string[]>;
  priority: Record<string, "Must" | "Should" | "Could">;
};
type Nfr = { id: string; category: string; text: string };

const lines = (value: string) => value.split("\n").map((v) => v.trim()).filter(Boolean);
const NFR_CATEGORIES = ["Performance", "Accessibility", "Responsiveness", "Reliability", "Security & Privacy", "Usability", "Maintainability", "Portability"];

// SRS editor: purpose, users, constraints, assumptions, per-requirement priority and acceptance criteria, and NFRs.
export default function SrsDetailsEditor({
  project,
  endpoint,
  accept,
  disabled,
  setNotice,
}: {
  project: Project;
  endpoint: (path: string) => string;
  accept: (p: Project) => void;
  disabled: boolean;
  setNotice: (message: string) => void;
}) {
  const [form, setForm] = useState<{ purpose: string; users: string; constraints: string; assumptions: string } | null>(null);
  const [details, setDetails] = useState<Record<string, { priority: "Must" | "Should" | "Could"; acceptance: string }>>({});
  const [nfr, setNfr] = useState<Nfr[]>([]);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (dirty) return;
    fetch(API + endpoint("/srs.json"), { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("Could not load the SRS."))))
      .then((doc: { editable: Editable }) => {
        const e = doc.editable;
        setForm({ purpose: e.purpose, users: e.users.join("\n"), constraints: e.constraints.join("\n"), assumptions: e.assumptions.join("\n") });
        setDetails(Object.fromEntries(project.requirements.map((r) => [r.id, {
          priority: e.priority[r.id] || "Must", acceptance: (e.acceptance[r.id] || []).join("\n") }])));
        setNfr((project.nfr || []).map((n) => ({ id: n.id, category: n.category || "Usability", text: n.text })));
      })
      .catch((e) => setError(e.message));
    // Reload when the saved project changes, unless the user has unsaved edits.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [project.revision, project.srs_history?.length, project.requirements.length]);

  if (!form) return <p className="subtle">{error || "Loading SRS details…"}</p>;
  const edit = <T,>(fn: (value: T) => void) => (value: T) => { fn(value); setDirty(true); };

  async function save() {
    setSaving(true);
    setError("");
    try {
      const updated = await request<Project>(endpoint("/srs"), "PUT", {
        purpose: form!.purpose,
        users: lines(form!.users),
        constraints: lines(form!.constraints),
        assumptions: lines(form!.assumptions),
        requirements: project.requirements.map((r) => ({ id: r.id, priority: details[r.id]?.priority || "Must", acceptance: lines(details[r.id]?.acceptance || "") })),
        nfr: nfr.filter((n) => n.text.trim().length >= 5).map((n) => ({ ...n, text: n.text.trim() })),
      });
      setDirty(false);
      accept(updated);
      setNotice("SRS saved. The document, PDF and Markdown now include your edits.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the SRS.");
    } finally {
      setSaving(false);
    }
  }

  const textArea = (label: string, key: keyof typeof form, rows: number, hint: string) => (
    <label className="srs-field">
      <span>{label}</span>
      <textarea rows={rows} value={form[key]} disabled={disabled} onChange={(e) => edit<string>((v) => setForm({ ...form, [key]: v }))(e.target.value)} />
      <small>{hint}</small>
    </label>
  );

  return (
    <div className="srs-editor">
      <h3><span style={{ color: "var(--purple)" }}>2.</span> Specification details</h3>
      <p className="subtle">Everything here is written into the SRS document, PDF and Markdown. Generated text is a starting point; your edits replace it.</p>
      {textArea("1.1 Purpose", "purpose", 3, "Why the app exists and who the document is for.")}
      <div className="srs-two">
        {textArea("2.3 User classes", "users", 3, "One user group per line.")}
        {textArea("2.5 Constraints", "constraints", 3, "One constraint per line.")}
      </div>
      {textArea("2.6 Assumptions & dependencies", "assumptions", 2, "One assumption per line.")}

      <h4>3.2 Priority and acceptance criteria</h4>
      {project.requirements.map((r) => (
        <div key={r.id} className="srs-req">
          <div>
            <span className="id-badge">{r.id}</span> <b>{r.page.replace(/^custom_/, "").replaceAll("_", " ")}</b>
            <select value={details[r.id]?.priority || "Must"} disabled={disabled}
              onChange={(e) => edit<"Must" | "Should" | "Could">((v) => setDetails({ ...details, [r.id]: { ...details[r.id], priority: v } }))(e.target.value as "Must" | "Should" | "Could")}
              aria-label={r.id + " priority"}>
              <option>Must</option><option>Should</option><option>Could</option>
            </select>
          </div>
          <textarea rows={3} value={details[r.id]?.acceptance || ""} disabled={disabled} aria-label={r.id + " acceptance criteria"}
            onChange={(e) => edit<string>((v) => setDetails({ ...details, [r.id]: { ...details[r.id], acceptance: v } }))(e.target.value)} />
          <small>One criterion per line, ideally "Given … when … then …".</small>
        </div>
      ))}

      <h4>3.4 Non-functional requirements</h4>
      {nfr.map((n, i) => (
        <div key={n.id} className="srs-nfr">
          <span className="id-badge">{n.id}</span>
          <select value={n.category} disabled={disabled} aria-label={n.id + " category"}
            onChange={(e) => edit<string>((v) => setNfr(nfr.map((x, j) => (j === i ? { ...x, category: v } : x))))(e.target.value)}>
            {[...new Set([n.category, ...NFR_CATEGORIES])].map((c) => <option key={c}>{c}</option>)}
          </select>
          <textarea rows={2} value={n.text} disabled={disabled} aria-label={n.id + " text"}
            onChange={(e) => edit<string>((v) => setNfr(nfr.map((x, j) => (j === i ? { ...x, text: v } : x))))(e.target.value)} />
          <button className="remove" disabled={disabled} aria-label={"Remove " + n.id} onClick={() => edit<void>(() => setNfr(nfr.filter((_, j) => j !== i)))()}>×</button>
        </div>
      ))}
      <button className="secondary" disabled={disabled || nfr.length >= 30}
        onClick={() => edit<void>(() => {
          const next = Math.max(0, ...nfr.map((n) => Number(n.id.slice(4)) || 0)) + 1;
          setNfr([...nfr, { id: "NFR-" + String(next).padStart(3, "0"), category: "Usability", text: "" }]);
        })()}>
        ＋ Add quality requirement
      </button>

      <div className="srs-save">
        <button className="primary" disabled={disabled || saving || !dirty} onClick={save}>
          {saving ? "Saving…" : dirty ? "Save SRS details" : "SRS details saved"}
        </button>
        {error && <span className="store-warning">{error}</span>}
      </div>

      {!!project.srs_history?.length && (
        <details className="srs-history">
          <summary>Revision history ({project.srs_history.length})</summary>
          <ul>
            {project.srs_history.slice().reverse().map((h, i) => (
              <li key={i}>{h.time.slice(0, 16).replace("T", " ")} · revision {h.revision} · {h.change}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
