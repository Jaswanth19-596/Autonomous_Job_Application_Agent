import { normalizeUrl } from '../lib/jobs.js';
const base = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const key = 'job-desk.drafts.v1';
export const isLocal = !base;
function readDrafts() {
  const data = JSON.parse(localStorage.getItem(key) || '[]');
  if (!Array.isArray(data)) throw new Error('Saved drafts could not be read. Check your browser storage.');
  return data;
}
function saveDrafts(jobs) { localStorage.setItem(key, JSON.stringify(jobs)); }
async function request(path, options = {}) {
  const response = await fetch(`${base}${path}`, { credentials: 'include', ...options, headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers }, signal: AbortSignal.timeout(15000) });
  if (!response.ok) throw new Error(`The application service could not complete the request (${response.status}). Please retry.`);
  return response.status === 204 ? null : response.json();
}
export const jobsApi = {
  async list() { return isLocal ? readDrafts() : (await request('/jobs')).jobs; },
  async add(urls) {
    if (!isLocal) return request('/jobs', { method: 'POST', body: JSON.stringify({ urls }) });
    const current = readDrafts();
    const known = new Set(current.map(j => j.url));
    const jobs = urls.map(normalizeUrl).filter(url => !known.has(url)).map(url => ({ id: crypto.randomUUID(), url, status: 'pending', created_at: new Date().toISOString() }));
    saveDrafts([...jobs, ...current]); return { added: jobs.length };
  },
  async remove(id) {
    if (!isLocal) return request(`/jobs/${encodeURIComponent(id)}`, { method: 'DELETE' });
    saveDrafts(readDrafts().filter(job => job.id !== id));
  },
  async start(ids) {
    if (isLocal) throw new Error('Applications are not connected. Your links are saved as drafts in this browser.');
    return request('/applications', { method: 'POST', body: JSON.stringify({ job_ids: ids }) });
  },
  async respond(id, response) { return request(`/jobs/${encodeURIComponent(id)}/response`, { method: 'POST', body: JSON.stringify({ response }) }); },
};
