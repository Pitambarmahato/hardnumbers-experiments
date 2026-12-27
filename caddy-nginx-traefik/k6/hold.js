// VUS clients each send one request, then keep the keep-alive connection open (idle) for HOLD s.
import http from 'k6/http';
import { sleep } from 'k6';
const V = +(__ENV.VUS || 1000), H = +(__ENV.HOLD || 40);
export const options = { discardResponseBodies: true,
  scenarios: { hold: { executor: 'per-vu-iterations', vus: V, iterations: 1, maxDuration: `${H + 30}s` } } };
export default function () { const r = http.get(__ENV.BASE + '/'); if (r.status === 200) sleep(H); }
export function handleSummary() { return {}; }
