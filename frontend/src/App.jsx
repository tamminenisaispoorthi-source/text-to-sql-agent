import { useCallback, useEffect, useState } from "react";

import { apiFetch, describeError, loadKey, saveKey } from "./api.js";
import AskForm from "./components/AskForm.jsx";
import ConnectionBar from "./components/ConnectionBar.jsx";
import ResultView from "./components/ResultView.jsx";
import SchemaPanel from "./components/SchemaPanel.jsx";

export default function App() {
  const [apiKey, setApiKey] = useState(loadKey);
  const [ready, setReady] = useState(null); // null = checking, else { ok, title }
  const [strategies, setStrategies] = useState([]);
  const [schema, setSchema] = useState(null);
  const [result, setResult] = useState(null);
  const [notice, setNotice] = useState(null); // { kind: "info" | "error", text }
  const [loading, setLoading] = useState(false);

  // Is the API up and can it reach the database? (/ready needs no key.)
  useEffect(() => {
    apiFetch("/ready")
      .then((r) =>
        setReady(r.ok ? { ok: true, title: `Database ready (${r.data.tables} tables)` } : { ok: false, title: "Database unavailable" }),
      )
      .catch(() => setReady({ ok: false, title: "API unreachable" }));
  }, []);

  // Load strategies and schema with the current key. Returns true on success.
  const connect = useCallback(async (key, { quiet = false } = {}) => {
    const r = await apiFetch("/v1/strategies", { key });
    if (!r.ok) {
      if (!quiet) setNotice({ kind: "error", text: describeError(r) });
      return false;
    }
    setStrategies(r.data);
    const s = await apiFetch("/v1/schema", { key });
    if (s.ok) setSchema(s.data);
    return true;
  }, []);

  // On first load, try the saved key. This also works when the server has auth disabled.
  useEffect(() => {
    connect(loadKey(), { quiet: true });
  }, [connect]);

  async function handleConnect(key) {
    saveKey(key);
    setApiKey(key);
    if (await connect(key)) setNotice({ kind: "info", text: "Connected." });
  }

  async function handleAsk(question, strategy) {
    setLoading(true);
    setNotice({ kind: "info", text: "Finding tables, writing SQL, checking it and running it…" });
    try {
      const body = strategy ? { question, strategy } : { question };
      const r = await apiFetch("/v1/query", { key: apiKey, body });
      // 200, 400 (refused) and 422 (failed) all carry a full QueryResponse with a status.
      if (r.data?.status) {
        setResult(r.data);
        setNotice(null);
      } else {
        setResult(null);
        setNotice({ kind: "error", text: describeError(r) });
      }
    } catch {
      setNotice({ kind: "error", text: "Could not reach the API. Is the server running?" });
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <ConnectionBar apiKey={apiKey} ready={ready} onConnect={handleConnect} />
      <main className="layout">
        <SchemaPanel schema={schema} />
        <section className="workspace">
          <AskForm strategies={strategies} loading={loading} onAsk={handleAsk} />
          {notice && (
            <div className={`notice ${notice.kind}`} role="alert">
              {notice.text}
            </div>
          )}
          {result && <ResultView result={result} />}
        </section>
      </main>
    </>
  );
}
