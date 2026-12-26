import { useState } from "react";

const EXAMPLES = [
  "How many customers do we have?",
  "What is the total revenue by product category, highest first?",
  "Top 5 customers by revenue",
  "Number of orders per month in 2025",
  "Which region has the most enterprise customers?",
  "How many open support tickets are there by priority?",
];

/** Question box, example chips, strategy picker and the Ask button. */
export default function AskForm({ strategies, loading, onAsk }) {
  const [question, setQuestion] = useState("");
  const [strategy, setStrategy] = useState(""); // "" = server default

  function submit(e) {
    e.preventDefault();
    const q = question.trim();
    if (q.length >= 3 && !loading) onAsk(q, strategy || null);
  }

  return (
    <form onSubmit={submit}>
      <label htmlFor="question" className="label">
        Ask a question about the data
      </label>
      <textarea
        id="question"
        rows={3}
        maxLength={500}
        required
        placeholder="e.g. What is the total revenue by product category, highest first?"
        value={question}
        onChange={(e) => setQuestion(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit(e);
        }}
      />

      <div className="chips" aria-label="Example questions">
        {EXAMPLES.map((q) => (
          <button key={q} type="button" className="chip" onClick={() => setQuestion(q)}>
            {q}
          </button>
        ))}
      </div>

      <div className="form-row">
        <label htmlFor="strategy" className="small muted">
          Strategy
        </label>
        <select id="strategy" value={strategy} onChange={(e) => setStrategy(e.target.value)}>
          <option value="">Server default</option>
          {strategies.map((s) => (
            <option key={s.name} value={s.name} title={s.description}>
              {s.default ? `${s.name} (default)` : s.name}
            </option>
          ))}
        </select>
        <span className="spacer" />
        <span className="small muted">Ctrl+Enter to ask</span>
        <button type="submit" disabled={loading}>
          {loading ? "Thinking…" : "Ask"}
        </button>
      </div>
    </form>
  );
}
