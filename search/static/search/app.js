/* The whole screen: upload documents, ask a question, read the answer and its sources. */
const html = htm.bind(React.createElement);
const { useEffect, useState } = React;

async function api(path, options) {
  const response = await fetch(path, options);
  if (response.status === 204) return null;
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
  return body;
}

function Documents({ documents, onChange, setError }) {
  const [busy, setBusy] = useState(false);

  async function upload(event) {
    const files = [...event.target.files];
    event.target.value = "";
    setBusy(true);
    setError("");
    try {
      for (const file of files) {
        const form = new FormData();
        form.append("file", file);
        await api("/api/documents/", { method: "POST", body: form });
      }
    } catch (problem) {
      setError(problem.message);
    }
    setBusy(false);
    onChange();
  }

  async function remove(id) {
    setError("");
    try {
      await api(`/api/documents/${id}/`, { method: "DELETE" });
    } catch (problem) {
      setError(problem.message);
    }
    onChange();
  }

  return html`
    <section>
      <h2>1. Documents</h2>
      <label className="upload">
        <input type="file" multiple accept=".txt,.md,.pdf" onChange=${upload} disabled=${busy} />
        <span>${busy ? "Reading…" : "Add .txt, .md or .pdf files"}</span>
      </label>
      ${documents.length === 0 && html`<p className="muted">No documents yet.</p>`}
      <ul className="documents">
        ${documents.map(
          (d) => html`
            <li key=${d.id}>
              <span className="name">${d.name}</span>
              <span className="muted">${d.passages} ${d.passages === 1 ? "passage" : "passages"}</span>
              <button className="link" onClick=${() => remove(d.id)} aria-label=${`Remove ${d.name}`}>Remove</button>
            </li>
          `
        )}
      </ul>
    </section>
  `;
}

function Result({ result }) {
  return html`
    <div className="result">
      ${result.answer && html`
        <div className="answer">
          <div className="tag">Answer written from the passages below</div>
          <p>${result.answer}</p>
        </div>
      `}
      ${result.note && html`<p className="note">${result.note}</p>`}
      ${result.sources.map(
        (s) => html`
          <article className="source" key=${s.number}>
            <header>
              <span className="number">[${s.number}]</span>
              <span className="name">${s.document}</span>
              <span className="muted">passage ${s.position} · score ${s.score}</span>
            </header>
            <p>${s.text}</p>
          </article>
        `
      )}
    </div>
  `;
}

function App() {
  const [documents, setDocuments] = useState([]);
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");

  const load = () => api("/api/documents/").then(setDocuments).catch((p) => setError(p.message));
  useEffect(() => { load(); }, []);

  async function ask(event) {
    event.preventDefault();
    if (!question.trim()) return;
    setAsking(true);
    setError("");
    try {
      setResult(
        await api("/api/ask/", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question }),
        })
      );
    } catch (problem) {
      setResult(null);
      setError(problem.message);
    }
    setAsking(false);
  }

  return html`
    <main>
      <h1>Document search</h1>
      <p className="muted">Ask a question and get the passages that answer it, with the source shown.</p>
      ${error && html`<p className="error" role="alert">${error}</p>`}
      <${Documents} documents=${documents} onChange=${load} setError=${setError} />
      <section>
        <h2>2. Question</h2>
        <form onSubmit=${ask}>
          <input
            type="text"
            value=${question}
            maxLength="500"
            placeholder="For example: how many days of leave do I get?"
            aria-label="Your question"
            onChange=${(e) => setQuestion(e.target.value)}
          />
          <button type="submit" disabled=${asking || documents.length === 0}>${asking ? "Searching…" : "Ask"}</button>
        </form>
        ${result && html`<${Result} result=${result} />`}
      </section>
    </main>
  `;
}

ReactDOM.createRoot(document.getElementById("root")).render(html`<${App} />`);
