// Прогрев кэша: ровно по одному запросу на каждый id 1..MAX_ID.
import http from 'k6/http';
import exec from 'k6/execution';

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:8080';
const MAX_ID = parseInt(__ENV.MAX_ID || '50000');

export const options = {
  discardResponseBodies: true,
  summaryTrendStats: ['avg', 'med', 'p(95)', 'max'],
  scenarios: {
    warmup: {
      executor: 'shared-iterations',
      vus: 50,
      iterations: MAX_ID,
      maxDuration: '5m',
    },
  },
};

export default function () {
  const id = exec.scenario.iterationInTest + 1;
  http.get(`${BASE_URL}/users/${id}`);
}
