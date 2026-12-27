// Steady RATE req/s of GET BASE/ for DUR s, plus SLOW optional in-flight requests of 5 s (/?wait=5s).
// One JSON line per request (console.log): kind, start/end ms since epoch, status, k6 error code.
// A slow request prints {"k":"slow_start"} just before it is sent, so the runner can reload while all are in flight.
import http from 'k6/http';
const B = __ENV.BASE, RATE = +__ENV.RATE, DUR = +__ENV.DUR, SLOW = +(__ENV.SLOW || 0);
const scen = { steady: { executor: 'constant-arrival-rate', rate: RATE, timeUnit: '1s', duration: `${DUR}s`,
                         preAllocatedVUs: Math.ceil(RATE * 0.05) + 50, maxVUs: Math.ceil(RATE * 0.5) + 200, exec: 'steady' } };
if (SLOW > 0) scen.slow = { executor: 'per-vu-iterations', vus: SLOW, iterations: 1, startTime: '2s', maxDuration: '60s', exec: 'slow' };
export const options = { discardResponseBodies: true, scenarios: scen };
function rec(kind, url) {
  const t0 = Date.now();
  const r = http.get(url, { timeout: '30s' });
  console.log(JSON.stringify({ k: kind, t0, t1: Date.now(), s: r.status, e: r.error_code || 0 }));
}
export function steady() { rec('get', `${B}/`); }
export function slow() { console.log('{"k":"slow_start"}'); rec('slow', `${B}/?wait=5s`); }
export function handleSummary() { return {}; }
