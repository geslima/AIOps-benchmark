import { decoy, healthy } from './airline.js';

export { decoy, healthy };

function rate(name, fallback, minimum) {
  const value = Number(__ENV[name] || fallback);
  if (!Number.isInteger(value) || value < minimum) {
    throw new Error(`${name} must be a whole number of at least ${minimum}, found '${__ENV[name]}'`);
  }
  return value;
}

const healthyRate = rate('BACKGROUND_RATE', 8, 1);
const decoyPerMinute = rate('BACKGROUND_DECOY_PER_MINUTE', 20, 0);
const decoyMaxConcurrent = rate('DECOY_MAX_CONCURRENT', 4, 1);

const scenarios = {
  healthy: {
    executor: 'constant-arrival-rate',
    exec: 'healthy',
    rate: healthyRate,
    timeUnit: '1s',
    duration: '24h',
    preAllocatedVUs: 10,
    maxVUs: 40,
  },
};

if (decoyPerMinute > 0) {
  scenarios.decoy = {
    executor: 'constant-arrival-rate',
    exec: 'decoy',
    rate: decoyPerMinute,
    timeUnit: '1m',
    duration: '24h',
    preAllocatedVUs: Math.min(2, decoyMaxConcurrent),
    maxVUs: decoyMaxConcurrent,
  };
}

export const options = {
  userAgent: __ENV.USER_AGENT || 'Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0',
  discardResponseBodies: true,
  scenarios,
};
