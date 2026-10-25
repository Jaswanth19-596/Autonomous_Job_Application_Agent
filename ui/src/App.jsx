import { useEffect, useState } from 'react';
import { isLocal, jobsApi } from './api/jobs.js';
import { jobLabel, safeLink, statuses } from './lib/jobs.js';
import UrlEntry from './components/UrlEntry.jsx';
import JobDetails from './components/JobDetails.jsx';

export default function App() {
  const [jobs, setJobs] = useState([]), [selected, setSelected] = useState([]);
  const [filter, setFilter] = useState('all'), [search, setSearch] = useState('');
  const [busy, setBusy] = useState(false), [loading, setLoading] = useState(true);
  const [error, setError] = useState(''), [notice, setNotice] = useState(''), [detail, setDetail] = useState(null);
  const [confirmStart, setConfirmStart] = useState(false);
  async function refresh() {
    const list = await jobsApi.list();
    if (!Array.isArray(list)) throw new Error('The service returned an invalid job list.');
    setJobs(list); setSelected(ids => ids.filter(id => list.some(j => j.id === id && j.status === 'pending')));
  }
  useEffect(() => {
    let active = true;
    async function load() { try { const list = await jobsApi.list(); if (!Array.isArray(list)) throw new Error('Could not read the job queue.'); if (active) { setJobs(list); setLoading(false); } } catch (e) { if (active) { setError(e.message); setLoading(false); } } }
    load(); const interval = !isLocal && setInterval(load, 5000);
    const handleStorage = () => load(); window.addEventListener('storage', handleStorage);
    return () => { active = false; clearInterval(interval); window.removeEventListener('storage', handleStorage); };
  }, []);
  async function action(work, message) {
    setBusy(true); setError(''); setNotice('');
    try { await work(); await refresh(); setNotice(message); return true; }
    catch (e) { setError(e.message || 'Something went wrong. Please retry.'); return false; }
    finally { setBusy(false); }
  }
  const visible = jobs.filter(j => (filter === 'all' || j.status === filter) && `${j.title || ''} ${j.company_name || ''} ${j.url}`.toLowerCase().includes(search.toLowerCase()));
  const selectable = visible.filter(j => j.status === 'pending');
  const chosen = selected.filter(id => jobs.some(j => j.id === id && j.status === 'pending'));
  const allSelected = selectable.length > 0 && selectable.every(j => chosen.includes(j.id));
  function toggle(id) { setSelected(ids => ids.includes(id) ? ids.filter(i => i !== id) : [...ids, id]); setConfirmStart(false); }
  return <div className="app-shell">
    <header className="topbar"><a className="brand" href="./"><span className="brand-icon" aria-hidden="true">↗</span>Job desk</a><span className="workspace-label">Your application workspace</span><span className="mode"><i/>{isLocal ? 'Local drafts' : 'Application service'}</span></header>
    <main><div className="page-heading"><div><p className="breadcrumb">Workspace / Applications</p><h1>Your next move starts here.</h1><p>A place for the roles you want. A clear view of what happens next.</p></div><div className="queue-summary"><strong>{jobs.length}</strong><span>{jobs.length === 1 ? 'role in your queue' : 'roles in your queue'}</span></div></div>
    {isLocal && <div className="connection-note"><span aria-hidden="true">◌</span><p><strong>Your links stay in this browser.</strong> Applications are not connected yet. You can build and review your queue.</p></div>}
    <div className="workspace-grid"><UrlEntry jobs={jobs} busy={busy} onAdd={(urls, duplicates) => action(() => jobsApi.add(urls), `${urls.length} link${urls.length === 1 ? '' : 's'} added.${duplicates ? ` ${duplicates} duplicate${duplicates === 1 ? '' : 's'} skipped.` : ''}`)}/>
    <section className="queue-panel" aria-labelledby="queue-title"><div className="queue-heading"><div><h2 id="queue-title">Application queue <span className="count">{jobs.length}</span></h2><p>Review your links, then choose where to apply.</p></div><button className="text-button" disabled={busy} onClick={() => action(async () => {}, 'Queue refreshed.')}>↻ Refresh</button></div>
    <div className="filters"><label className="search"><span aria-hidden="true">⌕</span><input aria-label="Search jobs" type="search" placeholder="Search roles, companies or links" value={search} onChange={e => setSearch(e.target.value)}/></label><select aria-label="Filter by status" value={filter} onChange={e => setFilter(e.target.value)}><option value="all">All statuses</option>{Object.entries(statuses).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></div>
    <div role="alert" className={error ? 'message error' : ''}>{error}</div><div role="status" className={notice ? 'message success' : ''}>{notice}</div>
    {loading ? <div className="empty"><p>Loading your queue…</p></div> : visible.length === 0 ? <div className="empty"><div className="paper-stack" aria-hidden="true"><span/><span/><span>↗</span></div><h3>{jobs.length ? 'No matching roles' : 'Make room for your next chapter.'}</h3><p>{jobs.length ? 'Try another search or change the status filter.' : 'Paste the links you’ve been saving. Your job queue will take shape here.'}</p>{!jobs.length && <button className="text-button" onClick={() => document.getElementById('urls').focus()}>Add your first job</button>}</div> : <div className="table-scroll"><table><thead><tr><th className="checkbox-cell"><input aria-label="Select all visible pending jobs" type="checkbox" checked={allSelected} disabled={!selectable.length || busy} onChange={() => { setSelected(ids => allSelected ? ids.filter(id => !selectable.some(j => j.id === id)) : [...new Set([...ids, ...selectable.map(j => j.id)])]); setConfirmStart(false); }}/></th><th>Role / listing</th><th>Status</th><th>Added</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>{visible.map(job => <tr key={job.id} className={chosen.includes(job.id) ? 'selected-row' : ''}><td><input aria-label={`Select ${jobLabel(job)}`} type="checkbox" checked={chosen.includes(job.id)} onChange={() => toggle(job.id)} disabled={job.status !== 'pending' || busy}/></td><td className="job-cell"><button className="job-title" onClick={() => setDetail(job)}>{jobLabel(job)}</button><span>{job.company_name || 'Job details not collected yet'}</span>{safeLink(job.url) && <a href={safeLink(job.url)} target="_blank" rel="noreferrer">{job.url} ↗</a>}</td><td><span className={`badge ${job.status}`}>{statuses[job.status] || job.status}</span></td><td className="date">{new Date(job.created_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}</td><td><button className="icon-button" aria-label={`Remove ${jobLabel(job)} from queue`} disabled={busy || job.status !== 'pending'} onClick={() => { if (window.confirm('Remove this job from your queue?')) action(() => jobsApi.remove(job.id), 'Job removed from the queue.'); }}>×</button></td></tr>)}</tbody></table></div>}
    <div className="queue-footer"><span>{chosen.length ? `${chosen.length} selected` : 'Select pending jobs to get started'}</span><button className="primary" disabled={isLocal || busy || !chosen.length} onClick={() => setConfirmStart(true)}>Apply to selected <span aria-hidden="true">↗</span></button></div>
    {confirmStart && <div className="confirmation" role="region" aria-label="Confirm applications"><p>Start applications for <strong>{chosen.length} selected jobs</strong>? The agent may submit applications on your behalf.</p><button className="primary" disabled={busy || !chosen.length} onClick={async () => { if (await action(() => jobsApi.start(chosen), 'Applications requested. Progress will appear in the queue.')) { setSelected([]); setConfirmStart(false); } }}>Confirm and start</button><button className="text-button" onClick={() => setConfirmStart(false)}>Cancel</button></div>}
    </section></div><footer className="page-footer"><span>You choose the opportunity. Take the next step on your terms.</span><span>Job desk</span></footer></main>
    {detail && <JobDetails key={detail.id} job={jobs.find(j => j.id === detail.id) || detail} onClose={() => setDetail(null)} busy={busy} onRespond={(id, response) => action(() => jobsApi.respond(id, response), 'Response sent.')}/>}</div>;
}
