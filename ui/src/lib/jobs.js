export const statuses = { pending: 'Pending', running: 'In progress', needs_input: 'Needs your input', applied: 'Applied', rejected: 'Rejected', not_eligible: 'Not eligible', error: 'Error' };
export function normalizeUrl(value) {
  const url = new URL(value.trim());
  if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || !url.hostname.includes('.')) throw new Error('Enter a complete http:// or https:// job link.');
  url.hash = '';
  return url.href;
}
export function parseUrls(text, existing = []) {
  const seen = new Set(existing.map(j => { try { return normalizeUrl(j.url); } catch { return j.url; } }));
  const urls = [], errors = []; let duplicates = 0;
  text.split(/\r?\n/).forEach((line, index) => {
    if (!line.trim()) return;
    try { const url = normalizeUrl(line); if (seen.has(url)) duplicates++; else { seen.add(url); urls.push(url); } }
    catch { errors.push(`Line ${index + 1}: use a complete http:// or https:// job URL.`); }
  });
  return { urls, errors, duplicates };
}
export function jobLabel(job) { try { return job.title || new URL(job.url).hostname.replace(/^www\./, ''); } catch { return job.title || 'Job listing'; } }
export function safeLink(value) { try { return normalizeUrl(value); } catch { return null; } }
