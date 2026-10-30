const filters = {
  jobTitle: 'AI Engineer, Machine Learning Engineer',
  jobTaxonomyList: [
    { taxonomyId: '00-00-00', title: 'AI Engineer' },
    { taxonomyId: '00-00-00', title: 'Machine Learning Engineer' },
  ],
  country: 'US',
  workModel: [1, 2, 3],
  jobTypes: [1],
  seniority: [2], // Entry Level, matching the selected UI filter.
  daysAgo: 1, // Past 24 hours.
  annualSalaryMinimum: 80000,
  excludeSecurityClearance: true,
  excludeUsCitizen: true,
};

const query = new URLSearchParams({
  searchType: 'job_title',
  refresh: 'true',
  count: '10',
  position: '0',
  sortCondition: '0', // Recommended
});

async function main() {
  // Load project settings while preserving variables exported in the terminal.
  try {
    process.loadEnvFile(require('node:path').join(__dirname, '.env'));
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }

  // Node does not share the browser's authenticated cookies.
  let cookie = process.env.JOBRIGHT_COOKIE?.trim();
  if (!cookie) {
    throw new Error(
      'Set JOBRIGHT_COOKIE in .env or export it in your terminal using the Cookie request header from your signed-in Jobright browser session.'
    );
  }
  cookie = cookie.replace(/^Cookie:\s*/i, '').trim();
  if (!cookie.includes('=')) cookie = `SESSION_ID=${cookie}`;
  if (/[\r\n]/.test(cookie) || cookie.includes('…') || cookie.includes('...')) {
    throw new Error('Copy the complete cookie value from Jobright without line breaks or ellipses.');
  }

  const url = new URL('/swan/recommend/search', 'https://jobright.ai');
  url.search = query.toString();
  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
      Cookie: cookie,
    },
    body: JSON.stringify(filters),
    signal: AbortSignal.timeout(30000),
  });

  if (!response.ok) {
    throw new Error(`Jobright returned HTTP ${response.status}.`);
  }
  if (!response.headers.get('content-type')?.includes('application/json')) {
    throw new Error('Jobright returned a non-JSON response. Check your session and browser request.');
  }
  const data = await response.json();
  if (data.success === false) {
    throw new Error(`Jobright API ${data.errorCode}: ${data.errorMsg}`);
  }
  // Jobright can include listings tagged with both entry and senior levels.
  const receivedJobs = data.result?.jobList;
  if (!Array.isArray(receivedJobs)) {
    throw new Error('Jobright returned an unexpected response without a job list.');
  }
  data.result.jobList = receivedJobs.filter(({ jobResult: job = {} }) => {
    const level = job.jobSeniority || '';
    const isJunior = /\b(entry|junior)\b/i.test(level);
    const higherLevel = /\b(mid|senior|lead|staff|principal|director|executive|manager)\b/i;
    const seniorTitle = /\b(senior|sr\.?|lead|staff|principal|director|executive|manager)\b/i;
    return isJunior && !higherLevel.test(level) && !seniorTitle.test(job.jobTitle || '');
  });
  data.result.juniorFilter = {
    received: receivedJobs.length,
    saved: data.result.jobList.length,
    excluded: receivedJobs.length - data.result.jobList.length,
  };
  const outputPath = require('node:path').join(__dirname, 'jobright-results.json');
  await require('node:fs/promises').writeFile(
    outputPath,
    JSON.stringify(data, null, 2) + '\n',
    'utf8'
  );
  console.log(`Saved ${data.result?.jobList?.length ?? 0} jobs to ${outputPath}`);
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
