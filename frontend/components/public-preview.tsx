"use client";

import { useState } from "react";
import { apiRequest } from "@/lib/api";

type Preview = { opening: string; reply: string; status: string; events: number };

export default function PublicPreview() {
  const [result, setResult] = useState<Preview>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  async function replay() {
    setBusy(true);
    setError(false);
    try {
      setResult(await apiRequest<Preview>("/api/preview", { method: "POST" }));
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section style={{ marginTop: 18 }} aria-live="polite">
      <button className="secondary full" disabled={busy} onClick={replay}>
        {busy ? "Running recovery workflow…" : "Try a simulated TMS timeout"}
      </button>
      <p className="muted">No login needed. This replay uses a temporary shipment and makes no external writes.</p>
      {error && <p role="alert">Could not load the replay. Please retry in a minute.</p>}
      {result && <div style={{ padding: 16, border: "1px solid currentColor", borderRadius: 12 }}>
        <strong>Customer confirmed a morning re-attempt</strong>
        <p>The TMS response was lost. The agent checks the shipment timeline before retrying.</p>
        <p>{result.reply}</p>
        <small>Action status · {result.status} · {result.events} timeline events</small>
      </div>}
    </section>
  );
}
