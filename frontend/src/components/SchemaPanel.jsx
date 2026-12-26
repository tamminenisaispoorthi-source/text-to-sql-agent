/** Sidebar listing the tables the agent can see (from GET /v1/schema). */
export default function SchemaPanel({ schema }) {
  return (
    <aside className="schema" aria-labelledby="schema-title">
      <h2 id="schema-title">Schema</h2>
      {schema === null ? (
        <p className="muted small">Connect to load the tables the agent can see.</p>
      ) : (
        <p className="muted small">{schema.length} tables. Click one to see its columns.</p>
      )}
      {schema?.map((table) => (
        <details key={table.name} className="table-item">
          <summary>
            <code>{table.name}</code>
          </summary>
          {table.comment && <p className="small muted">{table.comment}</p>}
          <ul className="columns">
            {table.columns.map((col) => (
              <li key={col.name}>
                <code>{col.name}</code> <span className="muted">{col.data_type}</span>
                {col.comment && <div className="small muted">{col.comment}</div>}
                {col.sample_values.length > 0 && (
                  <div className="small values">values: {col.sample_values.join(", ")}</div>
                )}
              </li>
            ))}
          </ul>
        </details>
      ))}
    </aside>
  );
}
