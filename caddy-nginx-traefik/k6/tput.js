// Closed loop: VUS clients send GET BASE/ back to back; 10 s warm-up (not measured) then 30 s measured.
import http from 'k6/http';
const V = +(__ENV.VUS || 200);
export const options = {
  discardResponseBodies: true,
  summaryTrendStats: ['med', 'p(99)', 'max', 'count'],
  scenarios: {
    warm: { executor: 'constant-vus', vus: V, duration: '10s' },
    measure: { executor: 'constant-vus', vus: V, duration: '30s', startTime: '10s' },
  },
  thresholds: { 'http_req_duration{scenario:measure}': ['max>=0'], 'http_req_failed{scenario:measure}': ['rate>=0'],
                'http_reqs{scenario:measure}': ['count>=0'] },
};
export default function () { http.get(__ENV.BASE + '/'); }
export function handleSummary(d) { return { [`/out/${__ENV.NAME}.json`]: JSON.stringify(d.metrics) }; }
