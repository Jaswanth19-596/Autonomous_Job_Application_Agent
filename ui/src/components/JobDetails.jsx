import { useEffect, useRef, useState } from 'react';
import { jobLabel, safeLink, statuses } from '../lib/jobs.js';
export default function JobDetails({ job, onClose, onRespond, busy }) {
  const ref = useRef(null);
  const [answer, setAnswer] = useState('');
  useEffect(() => { ref.current.showModal(); }, []);
  const link = safeLink(job.url);
  return <dialog ref={ref} onCancel={onClose} onClick={e => { if (e.target === ref.current) onClose(); }} aria-labelledby="detail-title">
    <div className="dialog-heading"><span className={`badge ${job.status}`}>{statuses[job.status] || job.status}</span><button className="icon-button" onClick={onClose} aria-label="Close job details">×</button></div>
    <h2 id="detail-title">{jobLabel(job)}</h2><p>{job.company_name || 'Company details will appear when this job is processed.'}</p>
    <dl>{[['Location', job.location], ['Salary', job.salary], ['Current step', job.current_node?.replaceAll('_', ' ')], ['Added', new Date(job.created_at).toLocaleDateString()], ['Reason', job.reason]].filter(([, value]) => value).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {job.description && <p className="description">{job.description}</p>}
    {link && <a className="text-link" href={link} target="_blank" rel="noreferrer">Open original listing ↗</a>}
    {job.status === 'needs_input' && job.question && <form className="response-form" onSubmit={async e => { e.preventDefault(); if (await onRespond(job.id, answer)) onClose(); }}><label htmlFor="answer">{job.question}</label><textarea id="answer" value={answer} onChange={e => setAnswer(e.target.value)} required/><button className="primary" disabled={busy || !answer.trim()}>Send response</button></form>}
  </dialog>;
}
