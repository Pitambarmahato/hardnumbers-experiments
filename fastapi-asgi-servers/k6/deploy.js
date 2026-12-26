// Deploy test: SLOW in-flight requests of S seconds start at t=0; steady RATE req/s to /io for DUR s.
// Every request's outcome is printed as one JSON line (console.log) with its start/end time in ms since epoch.
import http from 'k6/http';
const B = __ENV.BASE, RATE = +__ENV.RATE, DUR = +__ENV.DUR, SLOW = +__ENV.SLOW, S = __ENV.S || '5';
const scen = { steady: { executor: 'constant-arrival-rate', rate: RATE, timeUnit: '1s', duration: `${DUR}s`, preAllocatedVUs: 100, maxVUs: 1000, exec: 'steady' } };
if (SLOW > 0) scen.slow = { executor: 'per-vu-iterations', vus: SLOW, iterations: 1, maxDuration: '60s', exec: 'slow' };
export const options = { discardResponseBodies: true, scenarios: scen };
function rec(kind, url) {
  const t0 = Date.now();
  const r = http.get(url, { timeout: '30s' });
  console.log(JSON.stringify({ k: kind, t0, t1: Date.now(), s: r.status, e: r.error_code || 0 }));
}
export function steady() { rec('io', `${B}/io`); }
export function slow() { rec('slow', `${B}/slow?s=${S}`); }
export function handleSummary() { return {}; }
