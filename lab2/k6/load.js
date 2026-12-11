// Основной нагрузочный тест: GET /users/{id} со случайным id.
//
// Параметры через env:
//   BASE_URL  (http://127.0.0.1:8080)
//   VUS       (400)  — число виртуальных пользователей на плато
//   RAMP      (15s)  — разгон
//   HOLD      (2m)   — длительность плато
//   MAX_ID    (50000)
import http from 'k6/http';
import { check } from 'k6';

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8080';
const VUS = parseInt(__ENV.VUS || '400');
const MAX_ID = parseInt(__ENV.MAX_ID || '50000');

export const options = {
  discardResponseBodies: true,
  scenarios: {
    load: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: __ENV.RAMP || '15s', target: VUS },
        { duration: __ENV.HOLD || '2m', target: VUS },
        { duration: '5s', target: 0 },
      ],
      gracefulRampDown: '5s',
    },
  },
  // SLO для отчёта (тест не прерывают, только помечают нарушение).
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<100', 'p(99)<250'],
  },
};

export default function () {
  const id = 1 + Math.floor(Math.random() * MAX_ID);
  const res = http.get(`${BASE_URL}/users/${id}`, { tags: { name: 'GET /users/{id}' } });
  check(res, { 'status 200': (r) => r.status === 200 });
}
