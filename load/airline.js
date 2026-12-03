import http from 'k6/http';
import exec from 'k6/execution';
import { check, sleep } from 'k6';
import { SharedArray } from 'k6/data';

const TARGET = (__ENV.TARGET || 'http://10.77.0.200').replace(/\/+$/, '');
const DURATION = __ENV.DURATION || '42m';
const HEALTHY_RATE = whole('HEALTHY_RATE', 8);
const DECOY_PER_MINUTE = whole('DECOY_PER_MINUTE', 20);
const DECOY_MAX_CONCURRENT = positive('DECOY_MAX_CONCURRENT', 4);
const REPORT_AIRPORT = (__ENV.REPORT_AIRPORT || 'JFK').toUpperCase();
const REPORT_LAST_DAY = day('REPORT_LAST_DAY', '2024-08-04');
const REPORT_DAYS = (__ENV.REPORT_DAYS || '1,2,1,1,2,1,2,1,1,2,7,2,2,5,7,2,2,5,7,2')
  .split(',')
  .map((value) => {
    const days = Number(value.trim());
    if (!Number.isInteger(days) || days < 1) {
      throw new Error(`REPORT_DAYS must be a comma-separated list of whole numbers of days, found '${value}'`);
    }
    return days;
  });
const REPORT_START = __ENV.REPORT_START || '1m';
const REPORT_INTERVAL = positive('REPORT_INTERVAL', 120);
const DEPARTURES_FIRST_DAY = day('DEPARTURES_FIRST_DAY', '2024-05-26');
const DEPARTURES_LAST_DAY = day('DEPARTURES_LAST_DAY', '2024-11-25');
const DEPARTURE_DAYS = Math.round((DEPARTURES_LAST_DAY - DEPARTURES_FIRST_DAY) / 86400000) + 1;
const RANDOM_SEED = positive('RANDOM_SEED', 20240813);

const airports = new SharedArray('airports', () => JSON.parse(open('./data.json')).airports);
const flights = new SharedArray('flights', () => JSON.parse(open('./data.json')).flights);
const bookings = new SharedArray('bookings', () => JSON.parse(open('./data.json')).bookings);
const prefixes = new SharedArray('prefixes', () => JSON.parse(open('./data.json')).lastNamePrefixes);

export const options = {
  userAgent: __ENV.USER_AGENT || 'Mozilla/5.0 (X11; Linux x86_64; rv:145.0) Gecko/20100101 Firefox/145.0',
  discardResponseBodies: true,
  scenarios: Object.fromEntries(Object.entries({
    healthy: {
      executor: 'constant-arrival-rate',
      exec: 'healthy',
      rate: HEALTHY_RATE,
      timeUnit: '1s',
      duration: DURATION,
      preAllocatedVUs: 10,
      maxVUs: 40,
    },
    decoy: {
      executor: 'constant-arrival-rate',
      exec: 'decoy',
      rate: DECOY_PER_MINUTE,
      timeUnit: '1m',
      duration: DURATION,
      preAllocatedVUs: Math.min(2, DECOY_MAX_CONCURRENT),
      maxVUs: DECOY_MAX_CONCURRENT,
    },
    report: {
      executor: 'per-vu-iterations',
      exec: 'report',
      vus: 1,
      iterations: REPORT_DAYS.length,
      startTime: REPORT_START,
      maxDuration: '3h',
    },
  }).filter(([name]) => (name !== 'healthy' || HEALTHY_RATE > 0) && (name !== 'decoy' || DECOY_PER_MINUTE > 0))),
};

export function healthy() {
  const random = iterationRandom(1);
  const draw = random();
  let response;
  if (draw < 0.15) {
    response = http.get(`${TARGET}/api/airports/${pick(airports, random)}`, { tags: { name: 'airport' } });
  } else if (draw < 0.4) {
    response = http.get(`${TARGET}/api/airports/${pick(airports, random)}/departures?date=${departureDay(random)}`, {
      tags: { name: 'departures' },
    });
  } else if (draw < 0.75) {
    response = http.get(`${TARGET}/api/flights/${pick(flights, random)}`, { tags: { name: 'flight' } });
  } else {
    response = http.get(`${TARGET}/api/bookings/${pick(bookings, random)}`, { tags: { name: 'booking' } });
  }
  check(response, { 'status is 200': (r) => r.status === 200 });
}

export function decoy() {
  const prefix = pick(prefixes, iterationRandom(2));
  const lastName = prefix.charAt(0) + prefix.slice(1).toLowerCase();
  const response = http.get(`${TARGET}/api/passengers?lastName=${encodeURIComponent(lastName)}&page=0`, {
    tags: { name: 'passengers' },
  });
  check(response, { 'status is 200': (r) => r.status === 200 });
}

export function report() {
  const started = Date.now();
  const days = REPORT_DAYS[exec.scenario.iterationInTest];
  const from = new Date(REPORT_LAST_DAY.getTime() - (days - 1) * 86400000);
  const response = http.get(
    `${TARGET}/api/reports/occupancy?airport=${REPORT_AIRPORT}&from=${iso(from)}&to=${iso(REPORT_LAST_DAY)}`,
    { tags: { name: 'report', days: String(days) }, timeout: '90s' },
  );
  check(response, { 'status is 200': (r) => r.status === 200 }, { days: String(days) });
  const left = REPORT_INTERVAL - (Date.now() - started) / 1000;
  if (left > 0) {
    sleep(left);
  }
}

function iterationRandom(stream) {
  let state = (RANDOM_SEED ^ Math.imul(exec.scenario.iterationInTest + 1, 0x9e3779b1) ^ Math.imul(stream, 0x85ebca6b)) >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function pick(list, random) {
  return list[Math.floor(random() * list.length)];
}

function departureDay(random) {
  const offset = Math.floor(random() * DEPARTURE_DAYS);
  return iso(new Date(DEPARTURES_FIRST_DAY.getTime() + offset * 86400000));
}

function iso(date) {
  return date.toISOString().slice(0, 10);
}

function day(name, fallback) {
  const value = __ENV[name] || fallback;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    throw new Error(`${name} must be a date written as YYYY-MM-DD, found '${value}'`);
  }
  return new Date(`${value}T00:00:00Z`);
}

function whole(name, fallback) {
  const value = Number(__ENV[name] || fallback);
  if (!Number.isInteger(value) || value < 0) {
    throw new Error(`${name} must be a whole number, zero or more, found '${__ENV[name]}'`);
  }
  return value;
}

function positive(name, fallback) {
  const value = Number(__ENV[name] || fallback);
  if (!Number.isInteger(value) || value < 1) {
    throw new Error(`${name} must be a positive whole number, found '${__ENV[name]}'`);
  }
  return value;
}
