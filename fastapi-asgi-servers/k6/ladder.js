// One capacity step: constant arrival RATE to TARGET, 10 s warm-up (not measured) then 30 s measured.
import http from 'k6/http';
const T = __ENV.TARGET, R = +__ENV.RATE;
// A4: fixed pool of 1,000 VUs (= 1,000 connections) at every step and for every server, so connection count is not a hidden variable.
// 1,000 VUs cover 16,000 req/s on /io (about 60 ms each); a step that needs more is the server's latency, not k6.
const VUS = +(__ENV.VUS || 1000);  // A5 follow-up only overrides this
export const options = {
  discardResponseBodies: true,
  summaryTrendStats: ['med', 'p(99)', 'max', 'count'],
  scenarios: {
    warm: { executor: 'constant-arrival-rate', rate: R, timeUnit: '1s', duration: '10s', preAllocatedVUs: VUS, maxVUs: VUS },
    measure: { executor: 'constant-arrival-rate', rate: R, timeUnit: '1s', duration: '30s', startTime: '10s', preAllocatedVUs: VUS, maxVUs: VUS },
  },
  thresholds: { 'http_req_duration{scenario:measure}': ['max>=0'], 'http_req_failed{scenario:measure}': ['rate>=0'],
                'dropped_iterations{scenario:measure}': ['count>=0'], 'iterations{scenario:measure}': ['count>=0'] },
};
export default function () { http.get(T); }
export function handleSummary(d) { return { [`/out/${__ENV.NAME}.json`]: JSON.stringify(d.metrics) }; }
