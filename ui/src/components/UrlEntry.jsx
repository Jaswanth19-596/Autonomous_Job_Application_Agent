import { useState } from 'react';
import { parseUrls } from '../lib/jobs.js';
export default function UrlEntry({ jobs, onAdd, busy }) {
  const [text, setText] = useState('');
  const [errors, setErrors] = useState([]);
  async function submit(event) {
    event.preventDefault();
    const parsed = parseUrls(text, jobs);
    setErrors(parsed.errors);
    if (parsed.errors.length) return;
    if (!parsed.urls.length) { setErrors([parsed.duplicates ? 'These links are already in your queue.' : 'Paste at least one job URL.']); return; }
    if (await onAdd(parsed.urls, parsed.duplicates)) { setText(''); setErrors([]); }
  }
  return <section className="entry-panel" aria-labelledby="add-title">
    <div className="section-icon" aria-hidden="true">↗</div>
    <h2 id="add-title">Found a good fit?</h2>
    <p>Bring your job links here.<br/>Decide what to apply for next.</p>
    <form onSubmit={submit}>
      <label htmlFor="urls">Job URLs</label>
      <textarea id="urls" value={text} onChange={e => setText(e.target.value)} placeholder={'https://company.com/careers/role\nhttps://jobs.example.com/position'} rows={8} aria-describedby="url-hint url-errors" spellCheck="false" disabled={busy}/>
      <div id="url-hint" className="hint">One link per line. Duplicates are skipped.</div>
      <div id="url-errors" role="alert">{errors.map(error => <p className="field-error" key={error}>{error}</p>)}</div>
      <button className="primary full" disabled={busy || !text.trim()}>{busy ? 'Saving…' : 'Add to queue'}<span aria-hidden="true">＋</span></button>
    </form>
    <div className="quiet-note"><span aria-hidden="true">✓</span><p>Adding links does not submit applications. You choose when to start.</p></div>
  </section>;
}
