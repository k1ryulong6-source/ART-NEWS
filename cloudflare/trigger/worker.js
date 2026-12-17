// 幕间休息 / ART-NEWS: a free Cloudflare scheduled Worker that starts the
// collection and translation workflows on time, because GitHub's own cron
// often starts them many hours late or not at all.
//
// It only calls the GitHub Actions API for this one repository. It never
// runs a translation model and never changes repository data itself.
//
// Settings (Cloudflare dashboard, Worker > Settings > Variables and Secrets):
//   GITHUB_TOKEN  secret: fine-grained token for this repository only, with
//                 the single repository permission "Actions: Read and write".
//   GITHUB_REPOSITORY  optional text variable, defaults to the value below.
// Cron triggers (Worker > Settings > Triggers), both in UTC:
//   15 */2 * * *   news collection, as refresh.yml's own schedule
//   5,35 * * * *   translation batch, as autotranslate.yml's own schedule

export const DEFAULT_REPOSITORY = 'k1ryulong6-source/ART-NEWS';
export const SCHEDULES = {
  '15 */2 * * *': 'refresh.yml',
  '5,35 * * * *': 'autotranslate.yml',
};
const ACTIVE = new Set(['queued', 'pending', 'waiting', 'requested', 'in_progress']);

// Collection already dispatches a translation batch when it finishes, and the
// two share one write queue. Skip a start that would only pile up behind one.
export const BLOCKERS = {
  'refresh.yml': ['refresh.yml'],
  'autotranslate.yml': ['autotranslate.yml', 'refresh.yml'],
};

export function shouldDispatch(workflow, activeByWorkflow) {
  return !(BLOCKERS[workflow] || [workflow]).some((name) => (activeByWorkflow[name] || 0) > 0);
}

async function github(env, path, init = {}) {
  const response = await fetch('https://api.github.com/repos/' + (env.GITHUB_REPOSITORY || DEFAULT_REPOSITORY) + path, {
    ...init,
    headers: {
      Authorization: 'Bearer ' + env.GITHUB_TOKEN,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
      'User-Agent': 'intermission-cloudflare-trigger',
      ...(init.body ? { 'Content-Type': 'application/json' } : {}),
    },
  });
  if (!response.ok) throw new Error('github_http_' + response.status + ' ' + path.split('?')[0]);
  return response.status === 204 ? null : response.json();
}

async function activeRuns(env, workflow) {
  const data = await github(env, '/actions/workflows/' + workflow + '/runs?branch=main&per_page=20');
  return data.workflow_runs.filter((run) => ACTIVE.has(run.status)).length;
}

export async function trigger(env, cron) {
  const workflow = SCHEDULES[cron];
  if (!workflow) return { cron, result: 'unknown_schedule' };
  if (!env.GITHUB_TOKEN) throw new Error('GITHUB_TOKEN secret is not set');
  const active = {};
  for (const name of BLOCKERS[workflow]) active[name] = await activeRuns(env, name);
  if (!shouldDispatch(workflow, active)) return { cron, workflow, result: 'skipped_already_running', active };
  await github(env, '/actions/workflows/' + workflow + '/dispatches', {
    method: 'POST', body: JSON.stringify({ ref: 'main' }),
  });
  return { cron, workflow, result: 'dispatched' };
}

export default {
  async scheduled(event, env, ctx) {
    const outcome = await trigger(env, event.cron);
    console.log(JSON.stringify(outcome));
  },
};
