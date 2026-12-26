import { useState } from "react";

/** Top bar: title, database status light, API key field. */
export default function ConnectionBar({ apiKey, ready, onConnect }) {
  const [draft, setDraft] = useState(apiKey);

  const dotClass = ready === null ? "dot" : ready.ok ? "dot ok" : "dot bad";

  return (
    <header className="topbar">
      <div className="brand">
        Text-to-SQL <span className="muted">Analytics</span>
      </div>
      <form
        className="conn"
        autoComplete="off"
        onSubmit={(e) => {
          e.preventDefault();
          onConnect(draft.trim());
        }}
      >
        <span className={dotClass} title={ready?.title ?? "Checking database…"} aria-label="Database status" />
        <label htmlFor="api-key" className="sr-only">
          API key
        </label>
        <input
          id="api-key"
          type="password"
          placeholder="API key"
          spellCheck={false}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button type="submit" className="secondary">
          Connect
        </button>
      </form>
    </header>
  );
}
