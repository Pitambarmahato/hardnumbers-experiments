// Constant request rate against one endpoint: 10 s warm-up (not measured), then 30 s measured.
// Optional HEALTH url: a second scenario at 20 req/s during the measured window.
import http from 'k6/http';
const T = __ENV.TARGET, R = +__ENV.RATE;
const scen = {
  warm: { executor: 'constant-arrival-rate', rate: R, timeUnit: '1s', duration: '10s', preAllocatedVUs: 100, maxVUs: 2000, exec: 'hit' },
  measure: { executor: 'constant-arrival-rate', rate: R, timeUnit: '1s', duration: '30s', startTime: '10s', preAllocatedVUs: 100, maxVUs: 2000, exec: 'hit' },
};
if (__ENV.HEALTH) scen.health = { executor: 'constant-arrival-rate', rate: 20, timeUnit: '1s', duration: '30s', startTime: '10s', preAllocatedVUs: 20, maxVUs: 200, exec: 'health' };
if (R === 0) { delete scen.warm; delete scen.measure; }
export const options = {
  discardResponseBodies: true,
  summaryTrendStats: ['avg', 'med', 'p(99)', 'max', 'count'],
  scenarios: scen,
  thresholds: {  // thresholds only to make k6 report these sub-metrics; none can fail
    'http_req_duration{scenario:measure}': ['max>=0'], 'http_req_failed{scenario:measure}': ['rate>=0'],
    'http_req_duration{scenario:health}': ['max>=0'], 'http_req_failed{scenario:health}': ['rate>=0'],
    'dropped_iterations': ['count>=0'],
  },
};
export function hit() { http.post(T); }
export function health() { http.get(__ENV.HEALTH); }
export function handleSummary(d) { return { [`/out/${__ENV.NAME}.json`]: JSON.stringify(d.metrics) }; }
