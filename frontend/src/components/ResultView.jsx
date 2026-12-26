import { useState } from "react";

const STATUS_LABELS = { success: "Success", refused: "Refused", failed: "Failed" };

/** Everything returned by POST /v1/query: status, SQL, rows and attempt history. */
export default function ResultView({ result: r }) {
  const lastAttempt = r.attempts.at(-1);
  const sql = r.sql || lastAttempt?.sql || "";
  const meta = [
    `${(r.latency_ms / 1000).toFixed(1)} s`,
    `${r.attempts.length} attempt${r.attempts.length === 1 ? "" : "s"}`,
    `${r.usage.input_tokens} in / ${r.usage.output_tokens} out tokens`,
    r.strategy,
    `request ${r.request_id.slice(0, 12)}`,
  ].join(" · ");

  return (
    <section className="result" aria-live="polite">
      <div className="summary">
        <span className={`badge ${r.status}`}>{STATUS_LABELS[r.status] ?? r.status}</span>
        <span className="small muted">{meta}</span>
      </div>

      {r.status !== "success" && r.error && <div className="error-box">{r.error}</div>}

      {r.tables_considered.length > 0 && (
        <div className="chips small">
          <span className="muted">Tables considered:</span>
          {r.tables_considered.map((t) => (
            <code key={t} className="chip static">
              {t}
            </code>
          ))}
        </div>
      )}

      <SqlCard sql={sql} />
      {r.status === "success" && <ResultTable result={r} />}
      {r.attempts.length > 0 && (
        // Open automatically when something went wrong or a repair happened.
        <AttemptList attempts={r.attempts} defaultOpen={r.status !== "success" || r.attempts.length > 1} />
      )}
    </section>
  );
}

function SqlCard({ sql }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(sql);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard can be blocked (e.g. plain http on a non-localhost host); the SQL is still selectable.
    }
  }

  return (
    <div className="card">
      <div className="card-head">
        <h3>SQL</h3>
        {sql && (
          <button type="button" className="secondary small-btn" onClick={copy}>
            {copied ? "Copied" : "Copy"}
          </button>
        )}
      </div>
      <pre>
        <code>{sql || "(no SQL was generated)"}</code>
      </pre>
    </div>
  );
}

function ResultTable({ result }) {
  const { columns, rows, row_count: count, truncated } = result;
  return (
    <div className="card">
      <div className="card-head">
        <h3>Results</h3>
        <span className="small muted">
          {truncated ? `first ${count} rows (result truncated)` : `${count} row${count === 1 ? "" : "s"}`}
        </span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {columns.map((c, i) => (
                <th key={i}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map((value, j) => (
                  <Cell key={j} value={value} />
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Cell({ value }) {
  if (value === null) return <td className="null">NULL</td>;
  if (typeof value === "number") {
    return <td className="num">{value.toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>;
  }
  return <td>{String(value)}</td>;
}

function AttemptList({ attempts, defaultOpen }) {
  return (
    <details className="card" open={defaultOpen}>
      <summary>
        <h3>Attempts</h3> <span className="small muted">({attempts.length})</span>
      </summary>
      <ol className="attempts">
        {attempts.map((a, i) => (
          <li key={i} className={a.error ? "attempt failed" : "attempt ok"}>
            <div className="small">
              <strong>Attempt {i + 1}</strong> · {a.error ? `failed at ${a.stage}` : "ran successfully"} · LLM{" "}
              {a.llm_latency_ms} ms · DB {a.db_latency_ms} ms
            </div>
            <pre>
              <code>{a.sql}</code>
            </pre>
            {a.error && <pre className="attempt-error">{a.error}</pre>}
          </li>
        ))}
      </ol>
    </details>
  );
}
