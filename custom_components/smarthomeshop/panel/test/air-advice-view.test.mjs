import test from 'node:test';
import assert from 'node:assert/strict';

import {
  airBadge,
  airEffect,
  airHeadline,
  airLimit,
  airMoment,
  airReason,
  airReplacedPercent,
  airSnoozed,
} from '../src/utils/air-advice-view.ts';
import { PANEL_TRANSLATIONS, panelText } from '../src/utils/panel-translations.ts';

const NOW = Date.parse('2026-01-10T12:00:00Z');

const advice = (overrides = {}) => ({
  state: 'air',
  need: 70,
  recommended: true,
  reason: 'co2',
  scores: { co2: 70 },
  blocked: [],
  effect: 'dries',
  outdoor_humidity_assumed: false,
  minutes: 6,
  limited_by: null,
  surface_humidity: 62,
  mould_level: 'low',
  humidity_after: 38,
  available: true,
  temperature: 20.5,
  humidity: 55,
  co2: 1320,
  co2_estimated: false,
  outdoor_temperature: 6,
  airing: null,
  close_reason: null,
  last_aired: null,
  next_airing: null,
  airings_today: 0,
  minutes_today: 0,
  snoozed_until: null,
  learned: false,
  ...overrides,
});

const window = { has_window: true, via_names: [] };

test('the badge follows the state and how urgent it is', () => {
  assert.deepEqual(airBadge(advice(), NOW), { label: 'Air now', tone: 'warn' });
  assert.deepEqual(airBadge(advice({ need: 95 }), NOW), { label: 'Air now', tone: 'urgent' });
  assert.equal(airBadge(advice({ state: 'ok' }), NOW).label, 'Air is fine');
  assert.equal(airBadge(advice({ state: 'wait' }), NOW).label, 'Wait with airing');
  assert.equal(airBadge(advice({ state: 'keep_closed' }), NOW).label, 'Keep closed');
  assert.equal(airBadge(advice({ state: 'airing' }), NOW).tone, 'active');
  assert.equal(airBadge(advice({ state: 'aired_enough' }), NOW).label, 'Aired enough');
  assert.equal(airBadge(advice({ state: 'close_window' }), NOW).label, 'Close the window');
  assert.equal(airBadge(null, NOW).label, 'No measurements');
  assert.equal(airBadge(advice({ state: 'unknown', available: false }), NOW).label, 'No measurements');
});

test('a paused room says so until the pause is over', () => {
  const paused = advice({ snoozed_until: '2026-01-10T13:00:00Z', recommended: false });
  assert.equal(airSnoozed(paused, NOW), true);
  assert.equal(airBadge(paused, NOW).label, 'Paused');
  assert.equal(airSnoozed(advice({ snoozed_until: '2026-01-10T11:00:00Z' }), NOW), false);
  // A pause only hides advice to air, never an airing that is going on.
  assert.equal(airSnoozed(advice({ state: 'airing', snoozed_until: '2026-01-10T13:00:00Z' }), NOW), false);
});

test('the headline tells what to do', () => {
  assert.deepEqual(airHeadline(advice(), window), ['Open a window for about {minutes} minutes.', { minutes: 6 }]);
  assert.deepEqual(
    airHeadline(advice(), { has_window: false, via_names: ['Bedroom', 'Hall'] }),
    ['Open a window in {rooms} for about {minutes} minutes and keep the door open.', { rooms: 'Bedroom, Hall', minutes: 6 }],
  );
  assert.equal(airHeadline(advice({ minutes: null, reason: 'cooling' }), window)[0], 'Open the windows to let cooler air in.');
  assert.equal(airHeadline(advice({ state: 'wait' }), window)[0], 'Airing does not help right now.');
  assert.equal(airHeadline(advice({ state: 'ok' }), window)[0], 'No need to air right now.');
  assert.deepEqual(
    airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 2.4, planned_minutes: 6 } }), window),
    ['Window open for {elapsed} of about {planned} minutes.', { elapsed: 2, planned: 6 }],
  );
  assert.equal(airHeadline(advice({ state: 'close_window', close_reason: 'cooled' }), window)[0], 'The room is cooling down. Close the window.');
  assert.equal(airHeadline(advice({ state: 'close_window', close_reason: 'heat' }), window)[0], 'It is getting warmer outside. Close the window.');
  assert.equal(airHeadline(advice({ state: 'close_window', close_reason: 'long' }), window)[0], 'The window has been open long enough. Close it.');
  assert.equal(airHeadline(null, null)[0], 'Waiting for measurements from this room.');
});

test('the reason is only given with advice it explains', () => {
  assert.deepEqual(airReason(advice()), ['CO2 is {value} ppm.', { value: 1320 }]);
  assert.equal(airReason(advice({ co2_estimated: true }))[0], 'CO2 is estimated at {value} ppm from how long the room is in use.');
  assert.deepEqual(airReason(advice({ reason: 'humidity', humidity: 71.6 })), ['Humidity is {value}%.', { value: 72 }]);
  assert.deepEqual(
    airReason(advice({ reason: 'mould', surface_humidity: 84 })),
    ['Humidity at the coldest wall is about {value}%, which lets mould grow.', { value: 84 }],
  );
  assert.deepEqual(
    airReason(advice({ state: 'keep_closed', reason: 'cooling', temperature: 26.24, outdoor_temperature: 29 }), (value, digits) => value.toFixed(digits).replace('.', ',')),
    ['It is {indoor} °C inside and {outdoor} °C outside.', { indoor: '26,2', outdoor: '29,0' }],
  );
  // A room that is fine does not get a warning sentence.
  assert.equal(airReason(advice({ state: 'ok', reason: 'mould', surface_humidity: 73 })), null);
  assert.equal(airReason(advice({ reason: null })), null);
});

test('the effect says whether airing dries the room', () => {
  assert.deepEqual(airEffect(advice()), ['The outdoor air is drier: airing brings the humidity to about {value}%.', { value: 38 }]);
  assert.equal(airEffect(advice({ humidity_after: null }))[0], 'The outdoor air is drier, so airing dries this room.');
  assert.equal(airEffect(advice({ effect: 'moistens' }))[0], 'The outdoor air is more humid, so airing will not dry this room.');
  assert.equal(airEffect(advice({ effect: 'neutral' }))[0], 'The outdoor air is about as humid as inside, so airing does not change the humidity.');
  assert.equal(airEffect(advice({ effect: null })), null);
});

test('a short advice explains why it is short', () => {
  assert.deepEqual(
    airLimit(advice({ limited_by: 'temperature' }), 2),
    ['Kept short so the room does not cool down more than {degrees} degrees.', { degrees: '2' }],
  );
  assert.equal(airLimit(advice({ limited_by: 'temperature' }), 1.5)[1].degrees, '1.5');
  assert.equal(airLimit(advice({ limited_by: 'dry_air', state: 'air_briefly' }), 2)[0], 'Kept short because the air is already dry.');
  assert.equal(airLimit(advice({ limited_by: 'maximum' }), 2), null);
  assert.equal(airLimit(advice({ state: 'ok', limited_by: 'temperature' }), 2), null);
});

test('moments read as time ago or time ahead', () => {
  assert.deepEqual(airMoment('2026-01-10T11:48:00Z', NOW), ['{count} min ago', { count: 12 }]);
  assert.deepEqual(airMoment('2026-01-10T09:00:00Z', NOW), ['{count} hours ago', { count: 3 }]);
  assert.deepEqual(airMoment('2026-01-10T11:00:00Z', NOW), ['{count} hour ago', { count: 1 }]);
  assert.deepEqual(airMoment('2026-01-08T12:00:00Z', NOW), ['{count} days ago', { count: 2 }]);
  assert.deepEqual(airMoment('2026-01-10T12:25:00Z', NOW), ['in {count} min', { count: 25 }]);
  assert.deepEqual(airMoment('2026-01-10T15:00:00Z', NOW), ['in {count} h', { count: 3 }]);
  assert.deepEqual(airMoment('2026-01-12T12:00:00Z', NOW), ['in {count} days', { count: 2 }]);
  assert.deepEqual(airMoment('2026-01-10T12:00:20Z', NOW), ['now']);
  assert.equal(airMoment(null, NOW), null);
  assert.equal(airMoment('not a date', NOW), null);
});

test('the share of replaced air is a whole percentage', () => {
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.414 } })), 41);
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 1.2 } })), 100);
  assert.equal(airReplacedPercent(advice({ airing: { replaced: null } })), null);
  assert.equal(airReplacedPercent(advice()), null);
});

test('every sentence is translated in every language', () => {
  const sources = new Set();
  const collect = phrase => { if (phrase) sources.add(phrase[0]); };
  const states = ['air', 'air_briefly', 'wait', 'keep_closed', 'airing', 'aired_enough', 'close_window', 'ok', 'unknown'];
  for (const state of states) {
    sources.add(airBadge(advice({ state }), NOW).label);
    for (const route of [window, { has_window: false, via_names: ['Hall'] }]) {
      collect(airHeadline(advice({ state }), route));
      collect(airHeadline(advice({ state, minutes: null }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 3, planned_minutes: null } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 3, planned_minutes: 5 } }), route));
    }
    for (const close_reason of ['cooled', 'heat', 'long']) collect(airHeadline(advice({ state, close_reason }), window));
  }
  sources.add(airBadge(advice({ snoozed_until: '2026-01-10T13:00:00Z' }), NOW).label);
  for (const reason of ['co2', 'humidity', 'mould', 'cooling']) {
    collect(airReason(advice({ reason })));
    collect(airReason(advice({ reason, co2_estimated: true })));
  }
  for (const effect of ['dries', 'neutral', 'moistens']) {
    collect(airEffect(advice({ effect })));
    collect(airEffect(advice({ effect, humidity_after: null })));
  }
  for (const limited_by of ['temperature', 'dry_air']) collect(airLimit(advice({ limited_by }), 2));
  for (const iso of ['2026-01-10T12:25:00Z', '2026-01-10T15:00:00Z', '2026-01-11T13:00:00Z', '2026-01-13T12:00:00Z']) collect(airMoment(iso, NOW));

  assert.ok(sources.size >= 30);
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const source of sources) {
      assert.ok(PANEL_TRANSLATIONS[language][source], `${language}: ${source}`);
    }
  }
  assert.equal(panelText({ language: 'nl' }, 'Open a window for about {minutes} minutes.', { minutes: 6 }), 'Zet een raam ongeveer 6 minuten open.');
});
