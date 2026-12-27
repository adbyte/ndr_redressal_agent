"use client";

import { type FormEvent, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import { Panel, reasonLabel } from "@/components/ui";

type Policy = { tone: "standard" | "warm"; languages: string[]; actions: string[] };
type Policies = { defaults: Policy; overrides: Record<string, { policy: Policy; source: "saved" | "environment" }> };
const route = "/api/ops/brand-policies";
const languageLabels: Record<string, string> = { en: "English", hi: "Hindi", hinglish: "Hinglish", ta: "Tamil" };

export default function BrandPolicies({ token, brands }: { token: string; brands: string[] }) {
  const [policies, setPolicies] = useState<Policies>();
  const [brand, setBrand] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    apiRequest<Policies>(route, { signal: abort.signal }, token)
      .then(setPolicies)
      .catch(() => { if (!abort.signal.aborted) setNotice("Brand policies could not load."); });
    return () => abort.abort();
  }, [token]);
  const name = brand.trim();
  const entry = policies && Object.hasOwn(policies.overrides, name) ? policies.overrides[name] : undefined;
  const choices = [...new Set([...brands, ...Object.keys(policies?.overrides ?? {})])].sort();

  return (
    <Panel title="Brand policies" subtitle="Set the greeting tone, language coverage and allowed recovery actions for a brand.">
      <label htmlFor="policy-brand">Exact brand name</label>
      <input id="policy-brand" list="policy-brands" maxLength={200} value={brand} onChange={(e) => {
        setBrand(e.target.value);
        setNotice("");
      }} />
      <datalist id="policy-brands">{choices.map((choice) => <option key={choice} value={choice} />)}</datalist>
      {policies && name && (
        <PolicyEditor key={`${name}:${JSON.stringify(entry)}`} token={token} brand={name}
          initial={entry?.policy ?? policies.defaults} defaults={policies.defaults}
          source={entry?.source ?? "default"} onChange={(next, message) => {
            setPolicies(next);
            setNotice(message);
          }} />
      )}
      {notice && <p role="status">{notice}</p>}
    </Panel>
  );
}

function PolicyEditor({ token, brand, initial, defaults, source, onChange }: {
  token: string;
  brand: string;
  initial: Policy;
  defaults: Policy;
  source: "saved" | "environment" | "default";
  onChange: (data: Policies, message: string) => void;
}) {
  const [policy, setPolicy] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function update(method: "PUT" | "DELETE") {
    setBusy(true);
    setError("");
    try {
      const data = await apiRequest<Policies>(`${route}?${new URLSearchParams({ brand })}`, {
        method, body: method === "PUT" ? JSON.stringify(policy) : undefined,
      }, token);
      onChange(data, method === "PUT" ? `Policy saved for ${brand}.` : `Policy reset for ${brand}.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Policy update failed.");
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void update("PUT");
  }

  return (
    <form className="subsection" onSubmit={submit}>
      <p className="muted">Current source: {source === "saved" ? "Saved override" : source === "environment" ? "Deployment configuration" : "Pilot defaults"}.</p>
      <fieldset disabled={busy}>
        <label htmlFor="policy-tone">Opening tone</label>{" "}
        <select id="policy-tone" value={policy.tone} onChange={(e) => setPolicy({ ...policy, tone: e.target.value === "warm" ? "warm" : "standard" })}>
          <option value="standard">Standard</option><option value="warm">Warm</option>
        </select>
        {([ ["languages", "Supported languages"], ["actions", "Allowed actions"] ] as const).map(([field, label]) => (
          <fieldset key={field}>
            <legend>{label}</legend>
            <div className="pill-row">
              {[...defaults[field]].sort().map((value) => (
                <label key={value}>
                  <input type="checkbox" checked={policy[field].includes(value)} onChange={(event) => {
                    const checked = event.target.checked;
                    setPolicy((old) => ({ ...old, [field]: checked ? [...old[field], value] : old[field].filter((item) => item !== value) }));
                  }} /> {field === "languages" ? languageLabels[value] : reasonLabel(value)}
                </label>
              ))}
            </div>
          </fieldset>
        ))}
        <p className="muted">At least one language is required. Customer opt-outs always apply.</p>
        <div className="button-row">
          <button className="primary" disabled={!policy.languages.length} type="submit">Save policy</button>
          {source === "saved" && <button className="secondary" type="button" onClick={() => void update("DELETE")}>Reset override</button>}
        </div>
      </fieldset>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
