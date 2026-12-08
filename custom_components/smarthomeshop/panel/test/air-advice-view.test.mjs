import test from 'node:test';
import assert from 'node:assert/strict';

import {
  airBadge,
  airCoolBlind,
  airDiagnosis,
  airGone,
  airJudgedOn,
  airStanding,
  airWaitsForSensor,
  airTooFewReadings,
  airEffect,
  airHeadline,
  airPickerOpen,
  airQuoted,
  airRouteHint,
  airLimit, airLimitIcon,
  airList,
  airMoment,
  airMouldNote,
  airReason,
  airReplacedLabel,
  airPaused,
  airReplacedPercent,
  airRoutineClose,
  airDoorRoute,
  airFirstOpenBox,
  airLinkedRoom,
  airRebase,
  airRoute,
  airViaChoices,
  airWithoutLink,
  airViaHelp,
  airShared,
  airWarmToo,
  airSnoozed,
  airWindowIsNeeded,
  airWindowNeeded,
  airWindowOwn,
  airUrgency,
  HUMIDITY_REQUEST_POINTS,
} from '../src/utils/air-advice-view.ts';
import { readFileSync } from 'node:fs';
import { PANEL_TRANSLATIONS, panelText } from '../src/utils/panel-translations.ts';

const NOW = Date.parse('2026-01-10T12:00:00Z');
// The one plan of a window that rooms share.
const plan = (overrides = {}) => ({ minutes: 9, limited_by: null, limit_room: null, cut: false, rooms: ['Bathroom'], rooms_cool: false, asked: ['bedroom', 'bathroom'], cooling: false, ...overrides });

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
  // One colour per label: the same advice never looks more or less urgent.
  assert.deepEqual(airBadge(advice(), NOW), { label: 'Air now', tone: 'urgent' });
  assert.deepEqual(airBadge(advice({ need: 95 }), NOW), { label: 'Air now', tone: 'urgent' });
  assert.deepEqual(airBadge(advice({ state: 'air_briefly' }), NOW), { label: 'Air briefly', tone: 'warn' });
  assert.equal(airBadge(advice({ state: 'ok' }), NOW).label, 'Air is fine');
  // CO2 and a humidity without a temperature, or no humidity at all: only the CO2 is judged.
  assert.equal(airBadge(advice({ state: 'ok', temperature: null }), NOW).label, 'CO2 is fine');
  assert.equal(airBadge(advice({ state: 'ok', humidity: null }), NOW).label, 'CO2 is fine');
  // No CO2: only the humidity is judged.
  assert.equal(airBadge(advice({ state: 'ok', co2: null }), NOW).label, 'Humidity is fine');
  assert.equal(airBadge(advice({ state: 'wait' }), NOW).label, 'Wait before airing');
  assert.equal(airBadge(advice({ state: 'keep_closed' }), NOW).label, 'Keep windows closed');
  assert.equal(airBadge(advice({ state: 'airing' }), NOW).tone, 'active');
  assert.equal(airBadge(advice({ state: 'aired_enough' }), NOW).label, 'Aired enough');
  assert.equal(airBadge(advice({ state: 'close_window' }), NOW).label, 'Close the window');
  assert.equal(airBadge(null, NOW).label, 'No measurements');
  assert.equal(airBadge(advice({ state: 'unknown', available: false, temperature: null, humidity: null, co2: null }), NOW).label, 'No measurements');
  // Some readings, but none the advice can go on.
  assert.equal(airBadge(advice({ state: 'unknown', available: false, humidity: null, co2: null }), NOW).label, 'Not enough measurements');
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
    airHeadline(advice(), { has_window: false, via_names: ['Bedroom'] }),
    ['Open a window in {rooms} for about {minutes} minutes and keep the door open.', { rooms: ['Bedroom'], minutes: 6 }],
  );
  // Two rooms to air through means two doors to keep open.
  assert.deepEqual(
    airHeadline(advice(), { has_window: false, via_names: ['Bedroom', 'Hall'] }),
    ['Open a window in {rooms} for about {minutes} minutes and keep the doors open.', { rooms: ['Bedroom', 'Hall'], minutes: 6 }],
  );
  assert.equal(airHeadline(advice({ minutes: null, reason: 'cooling' }), window)[0], 'Open a window for as long as it stays cooler outside.');
  assert.equal(airHeadline(advice({ minutes: null, reason: 'cooling' }), { ...window, route_windows: 2 })[0], 'Open the windows for as long as it stays cooler outside.');
  assert.equal(airHeadline(advice({ state: 'wait' }), window)[0], 'Airing does not dry this room right now. Heating it a little or a dehumidifier helps more.');
  assert.equal(airHeadline(advice({ state: 'ok' }), window)[0], 'No need to air right now.');
  // CO2 and a humidity without a temperature: only the CO2 is judged.
  assert.equal(airHeadline(advice({ state: 'ok', temperature: null }), window)[0], 'No need to air for its CO2 right now.');
  assert.deepEqual(
    airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 2.4, planned_minutes: 6 } }), window),
    ['Window open for {elapsed} of about {planned} minutes.', { elapsed: 2, planned: 6 }],
  );
  assert.equal(airHeadline(advice({ state: 'close_window', close_reason: 'cooled' }), window)[0], 'The room has cooled down. Close the window to keep the warmth in.');
  assert.equal(airHeadline(advice({ state: 'close_window', close_reason: 'heat' }), window)[0], 'It is warmer outside than inside now. Close the window to keep the heat out.');
  assert.equal(airHeadline(advice({ state: 'close_window', close_reason: 'long' }), window)[0], 'The window has been open for a long time. Close it to keep the warmth in.');
  assert.equal(airHeadline(null, null)[0], 'No measurements from this room right now.');
  assert.equal(airHeadline(advice({ state: 'unknown', available: false, temperature: null, humidity: null, co2: null }), window)[0], 'No measurements from this room right now.');
});

test('the headline asks for every window the time counts on and names the doors', () => {
  assert.equal(airHeadline(advice(), { ...window, route_windows: 2 })[0], 'Open the windows for about {minutes} minutes.');
  assert.equal(airHeadline(advice(), { has_window: false, via_names: ['Hall'], route_windows: 1, route_doors: 2 })[0],
    'Open a window in {rooms} for about {minutes} minutes and keep the doors open.');
  assert.equal(airHeadline(advice(), { has_window: false, via_names: ['Hall'], route_windows: 2, route_doors: 1 })[0],
    'Open the windows in {rooms} for about {minutes} minutes and keep the door open.');
  assert.equal(airHeadline(advice(), { has_window: false, via_names: ['Hall', 'Kitchen'], route_windows: 2, route_doors: 1 })[0],
    'Open the windows in {rooms} for about {minutes} minutes and keep the doors open.');
  // A room without a window and without a room to air through: a short
  // headline, and how to air it under it.
  const missing = { has_window: false, via_names: [], route_missing: true };
  assert.deepEqual(airHeadline(advice(), missing), ['This room needs fresh air but has no window.']);
  assert.deepEqual(airRouteHint(advice(), missing), ['Leave its door open, or choose in the settings which room it is aired through.']);
  // No other room has a window that opens: nothing to choose, so the floor plan.
  assert.deepEqual(airRouteHint(advice(), missing, true, false), ['Leave its door open, or draw a window in the floor plan, here or in a room next to it.']);
  assert.deepEqual(airRouteHint(advice(), missing, false), ['Leave its door open, or ask an administrator to choose which room it is aired through.']);
  assert.deepEqual(airRouteHint(advice(), missing, false, false), ['Leave its door open, or ask an administrator to add a window in the floor plan.']);
  // Not asking: an administrator is told why Choose a room or Open floor plan is there.
  const fine = advice({ state: 'ok', recommended: false });
  assert.deepEqual(airRouteHint(fine, missing), ['This room has no window and no room to air it through yet. Choose one in the settings.']);
  assert.deepEqual(airRouteHint(fine, missing, true, false), ['This room has no window and no room to air it through yet. Draw a window in the floor plan, here or in a room next to it.']);
  assert.equal(airRouteHint(fine, missing, false), null);
  // Without measurements as well: the button still has its reason.
  assert.deepEqual(airRouteHint(advice({ available: false, state: 'unknown', recommended: false }), missing), ['This room has no window and no room to air it through yet. Choose one in the settings.']);
  // With a way to air it, or while airing, nothing.
  assert.equal(airRouteHint(advice(), window), null);
  // Windows drawn, but all as fixed glazing: not "no window", and what to
  // change instead of drawing one.
  const fixed = { ...missing, fixed_only: true };
  assert.deepEqual(airHeadline(advice(), fixed), ['This room needs fresh air, but its windows are drawn as "Fixed window".']);
  // The drawing is only to change if a window really opens; otherwise it is
  // aired through another room, chosen in the settings when there is one.
  assert.deepEqual(airRouteHint(advice(), fixed), ['Leave its door open. If one of its windows does open, set Window to "A window that opens" in its settings, or change its type in the floor plan. If none opens, choose in the settings which room it is aired through.']);
  assert.deepEqual(airRouteHint(advice(), fixed, true, false), ['Leave its door open. If one of its windows does open, set Window to "A window that opens" in its settings, or change its type in the floor plan. If none opens, it needs a room next to it with a window that opens.']);
  assert.deepEqual(airRouteHint(advice(), fixed, false), ['Leave its door open. If one of its windows does open, ask an administrator to change that.']);
  assert.deepEqual(airRouteHint(advice(), fixed, false, false), airRouteHint(advice(), fixed, false));
  assert.deepEqual(airRouteHint(fine, fixed), ['Its windows are drawn as "Fixed window". If one of them does open, or you want to air it through another room, see its settings.']);
  assert.deepEqual(airRouteHint(fine, fixed, true, false), ['Its windows are drawn as "Fixed window". If one of them does open, set Window to "A window that opens" in its settings.']);
  assert.equal(airRouteHint(fine, fixed, false), null);
  assert.equal(airRouteHint(advice({ airing: { elapsed_minutes: 2, planned_minutes: 6 } }), missing), null);
});

test('the headline follows an airing past its planned time and a planned stop', () => {
  assert.deepEqual(
    airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 9.2, planned_minutes: 8, remaining_minutes: 3, extended: true } }), window),
    ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open about {remaining} more minutes.', { elapsed: 9, remaining: 3 }],
  );
  assert.equal(airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 9, planned_minutes: 8, remaining_minutes: null, extended: true } }), window)[0],
    'Window open for {elapsed} minutes. The air is not fresh yet: keep it open a little longer.');
  // With who is in the room too little fresh air comes in through this
  // window: no minutes that would never run out, what does help, and what
  // to do when the window opens no wider. Closing it is not what the card
  // means, and it does not say how the airing ends.
  const stuck = { elapsed_minutes: 34.4, planned_minutes: 30, remaining_minutes: null, extended: true, unreachable: true };
  const cannot = 'Window open for {elapsed} minutes. With somebody in the room, too little fresh air is coming in. Open the window wider if you can, or else keep it open.';
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: stuck }), window), [cannot, { elapsed: 34 }]);
  assert.equal(airHeadline(advice({ state: 'airing', airing: { ...stuck, remaining_minutes: 12 } }), window)[0], cannot);
  // Only past the planned time: before it the card counts down as it did.
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: { ...stuck, elapsed_minutes: 12, remaining_minutes: 18, extended: false } }), window),
    airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 12, planned_minutes: 30, remaining_minutes: 18 } }), window));
  // In every language it starts as the other sentences of an airing past
  // its time do, and keeps its three sentences.
  const longer = 'Window open for {elapsed} minutes. The air is not fresh yet: keep it open a little longer.';
  const open = { nl: 'laat het anders open.', de: 'lassen Sie es sonst offen.', fr: 'sinon laissez-la ouverte.', es: 'si no, déjala abierta.' };
  for (const language of ['nl', 'de', 'fr', 'es']) {
    const text = PANEL_TRANSLATIONS[language][cannot];
    assert.equal(text.split('. ').length, 3, `${language}: ${text}`);
    assert.equal(text.split('. ')[0], PANEL_TRANSLATIONS[language][longer].split('. ')[0], language);
    assert.ok(text.endsWith(open[language]), `${language}: ${text}`);
    // No verdict on how it ends: the room may get fresh once the window
    // has replaced nearly all of the air.
    assert.ok(!/does not get|niet fris|nicht frisch|pas frais|no llega/.test(`${cannot} ${text}`), `${language}: ${text}`);
  }
  // The heating is on and the window closes for the warmth before the air
  // is fresh: the minutes are those until then, and the card says so.
  const warmth = { elapsed_minutes: 15.2, planned_minutes: 11, remaining_minutes: 7, extended: true, closes_first: true };
  const closes = 'Window open for {elapsed} minutes. The air is not fresh yet: keep it open about {remaining} more minutes, then close it to keep the warmth in. Air again a little later.';
  const closesOne = 'Window open for {elapsed} minutes. The air is not fresh yet: keep it open about 1 more minute, then close it to keep the warmth in. Air again a little later.';
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: warmth }), window), [closes, { elapsed: 15, remaining: 7 }]);
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: { ...warmth, elapsed_minutes: 21, remaining_minutes: 1 } }), window), [closesOne, { elapsed: 21 }]);
  // Too little fresh air comes in with who is in the room: the minutes
  // that are left are the time in which opening the window wider helps,
  // so the card asks for that and still says when and why to close.
  const wider = 'Window open for {elapsed} minutes. The air is not fresh yet: open the window wider if you can, and close it in about {remaining} minutes to keep the warmth in. Air again a little later.';
  const widerOne = 'Window open for {elapsed} minutes. The air is not fresh yet: open the window wider if you can, and close it in about 1 minute to keep the warmth in. Air again a little later.';
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: { ...warmth, open_wider: true } }), window), [wider, { elapsed: 15, remaining: 7 }]);
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: { ...warmth, open_wider: true, elapsed_minutes: 21, remaining_minutes: 1 } }), window), [widerOne, { elapsed: 21 }]);
  // Only with the minutes until the window closes: without them the card
  // says what it said, and the sentence without minutes asks for it itself.
  assert.equal(airHeadline(advice({ state: 'airing', airing: { ...warmth, open_wider: true, closes_first: false } }), window)[0],
    'Window open for {elapsed} minutes. The air is not fresh yet: keep it open about {remaining} more minutes.');
  assert.equal(airHeadline(advice({ state: 'airing', airing: { ...warmth, open_wider: true, remaining_minutes: null } }), window)[0],
    'Window open for {elapsed} minutes. The air is not fresh yet: keep it open a little longer.');
  assert.equal(airHeadline(advice({ state: 'airing', airing: { ...stuck, open_wider: true } }), window)[0], cannot);
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: { ...warmth, open_wider: true, elapsed_minutes: 6, remaining_minutes: 5, extended: false } }), window),
    airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 6, planned_minutes: 11, remaining_minutes: 5 } }), window));
  // The integration sends it with its minutes and without "cannot". Should
  // either come otherwise, the card promises no closing time it was not given.
  assert.equal(airHeadline(advice({ state: 'airing', airing: { ...warmth, unreachable: true } }), window)[0], closes);
  assert.equal(airHeadline(advice({ state: 'airing', airing: { ...warmth, remaining_minutes: null } }), window)[0], longer);
  // Without it the minutes are those to fresh air, as they were.
  assert.equal(airHeadline(advice({ state: 'airing', airing: { ...warmth, closes_first: false } }), window)[0],
    'Window open for {elapsed} minutes. The air is not fresh yet: keep it open about {remaining} more minutes.');
  // Before the planned time is up nothing of it shows.
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: { ...warmth, elapsed_minutes: 6, remaining_minutes: 5, extended: false } }), window),
    airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 6, planned_minutes: 11, remaining_minutes: 5 } }), window));
  // What follows the minutes is the card of that airing once the window
  // is to close. It says what the minutes said it would: still not fresh,
  // the same reason to close and the same thing to do next, in every
  // language.
  const closed = { ...warmth, elapsed_minutes: 22, remaining_minutes: null, extended: false, closes_first: false, unfinished: true };
  const closeNow = airHeadline(advice({ state: 'close_window', close_reason: 'long', airing: closed }), window)[0];
  assert.equal(closeNow, 'The air is not fresh yet, but close the window now to keep the warmth in. Air again a little later.');
  const why = { en: 'to keep the warmth in.', nl: 'om de warmte binnen te houden.', de: 'damit die Wärme drin bleibt.', fr: 'pour garder la chaleur.', es: 'para conservar el calor.' };
  const stale = { en: 'The air is not fresh yet', nl: 'De lucht is nog niet fris', de: 'Die Luft ist noch nicht frisch', fr: "L'air n'est pas encore frais", es: 'El aire aún no está fresco' };
  for (const language of ['en', 'nl', 'de', 'fr', 'es']) {
    const read = source => (language === 'en' ? source : PANEL_TRANSLATIONS[language][source]);
    const after = read(closeNow);
    assert.ok(after.startsWith(`${stale[language]}, `), `${language}: ${after}`);
    assert.ok(after.split('. ')[0].endsWith(why[language].slice(0, -1)), `${language}: ${after}`);
    for (const source of [closes, closesOne, wider, widerOne]) {
      const text = read(source);
      assert.equal(text.split('. ')[0], read(longer).split('. ')[0], language);
      assert.ok(text.split('. ')[1].startsWith(`${stale[language]}: `) || text.split('. ')[1].startsWith(`${stale[language]} : `), `${language}: ${text}`);
      assert.ok(text.split('. ')[1].endsWith(why[language].slice(0, -1)), `${language}: ${text}`);
      assert.equal(text.split('. ').at(-1), after.split('. ').at(-1), `${language}: ${text}`);
    }
    if (language === 'en') continue;
    assert.ok(PANEL_TRANSLATIONS[language][closes].includes('{remaining}'), language);
    assert.ok(!PANEL_TRANSLATIONS[language][closesOne].includes('{remaining}'), language);
    assert.ok(PANEL_TRANSLATIONS[language][wider].includes('{remaining}'), language);
    assert.ok(!PANEL_TRANSLATIONS[language][widerOne].includes('{remaining}'), language);
    // It asks for the window as the sentence without minutes does.
    const ask = PANEL_TRANSLATIONS[language][cannot].split('. ')[2].split(/,| y | et | und | en /)[0].toLowerCase();
    assert.ok(PANEL_TRANSLATIONS[language][wider].toLowerCase().includes(ask), `${language}: ${ask}`);
    assert.ok(PANEL_TRANSLATIONS[language][widerOne].toLowerCase().includes(ask), `${language}: ${ask}`);
  }
  // Word for word, as people read them.
  const said = (language, source, values) => panelText({ language }, source, values);
  assert.equal(said('nl', cannot, { elapsed: 34 }), 'Raam staat 34 minuten open. Met iemand in de kamer komt er te weinig frisse lucht binnen. Zet het raam verder open als dat kan, en laat het anders open.');
  assert.equal(said('de', cannot, { elapsed: 34 }), 'Fenster seit 34 Minuten offen. Solange jemand im Raum ist, kommt zu wenig frische Luft herein. Öffnen Sie es weiter, wenn das geht, und lassen Sie es sonst offen.');
  assert.equal(said('fr', cannot, { elapsed: 34 }), "Fenêtre ouverte depuis 34 minutes. Avec quelqu'un dans la pièce, trop peu d'air frais entre. Ouvrez-la davantage si vous le pouvez, sinon laissez-la ouverte.");
  assert.equal(said('es', cannot, { elapsed: 34 }), 'Ventana abierta desde hace 34 minutos. Con alguien en la habitación, entra demasiado poco aire fresco. Ábrela más si puedes y, si no, déjala abierta.');
  assert.equal(said('nl', wider, { elapsed: 15, remaining: 7 }), 'Raam staat 15 minuten open. De lucht is nog niet fris: zet het raam verder open als dat kan en doe het over ongeveer 7 minuten dicht om de warmte binnen te houden. Lucht straks nog een keer.');
  assert.equal(said('de', wider, { elapsed: 15, remaining: 7 }), 'Fenster seit 15 Minuten offen. Die Luft ist noch nicht frisch: Öffnen Sie es weiter, wenn das geht, und schließen Sie es in etwa 7 Minuten, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.');
  assert.equal(said('fr', wider, { elapsed: 15, remaining: 7 }), "Fenêtre ouverte depuis 15 minutes. L'air n'est pas encore frais : ouvrez-la davantage si vous le pouvez, puis fermez-la dans environ 7 minutes pour garder la chaleur. Aérez de nouveau un peu plus tard.");
  assert.equal(said('es', wider, { elapsed: 15, remaining: 7 }), 'Ventana abierta desde hace 15 minutos. El aire aún no está fresco: ábrela más si puedes y ciérrala dentro de unos 7 minutos para conservar el calor. Vuelve a ventilar un poco más tarde.');
  assert.equal(said('nl', widerOne, { elapsed: 21 }), 'Raam staat 21 minuten open. De lucht is nog niet fris: zet het raam verder open als dat kan en doe het over ongeveer 1 minuut dicht om de warmte binnen te houden. Lucht straks nog een keer.');
  assert.equal(said('de', widerOne, { elapsed: 21 }), 'Fenster seit 21 Minuten offen. Die Luft ist noch nicht frisch: Öffnen Sie es weiter, wenn das geht, und schließen Sie es in etwa 1 Minute, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.');
  assert.equal(said('fr', widerOne, { elapsed: 21 }), "Fenêtre ouverte depuis 21 minutes. L'air n'est pas encore frais : ouvrez-la davantage si vous le pouvez, puis fermez-la dans environ 1 minute pour garder la chaleur. Aérez de nouveau un peu plus tard.");
  assert.equal(said('es', widerOne, { elapsed: 21 }), 'Ventana abierta desde hace 21 minutos. El aire aún no está fresco: ábrela más si puedes y ciérrala dentro de 1 minuto para conservar el calor. Vuelve a ventilar un poco más tarde.');
  assert.equal(said('nl', closes, { elapsed: 15, remaining: 7 }), 'Raam staat 15 minuten open. De lucht is nog niet fris: laat het nog ongeveer 7 minuten open en doe het dan dicht om de warmte binnen te houden. Lucht straks nog een keer.');
  assert.equal(said('de', closes, { elapsed: 15, remaining: 7 }), 'Fenster seit 15 Minuten offen. Die Luft ist noch nicht frisch: Lassen Sie es noch etwa 7 Minuten offen und schließen Sie es dann, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.');
  assert.equal(said('fr', closes, { elapsed: 15, remaining: 7 }), "Fenêtre ouverte depuis 15 minutes. L'air n'est pas encore frais : laissez-la ouverte encore environ 7 minutes, puis fermez-la pour garder la chaleur. Aérez de nouveau un peu plus tard.");
  assert.equal(said('es', closes, { elapsed: 15, remaining: 7 }), 'Ventana abierta desde hace 15 minutos. El aire aún no está fresco: déjala abierta unos 7 minutos más y luego ciérrala para conservar el calor. Vuelve a ventilar un poco más tarde.');
  assert.equal(said('nl', closesOne, { elapsed: 21 }), 'Raam staat 21 minuten open. De lucht is nog niet fris: laat het nog ongeveer 1 minuut open en doe het dan dicht om de warmte binnen te houden. Lucht straks nog een keer.');
  assert.equal(said('de', closesOne, { elapsed: 21 }), 'Fenster seit 21 Minuten offen. Die Luft ist noch nicht frisch: Lassen Sie es noch etwa 1 Minute offen und schließen Sie es dann, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.');
  assert.equal(said('fr', closesOne, { elapsed: 21 }), "Fenêtre ouverte depuis 21 minutes. L'air n'est pas encore frais : laissez-la ouverte encore environ 1 minute, puis fermez-la pour garder la chaleur. Aérez de nouveau un peu plus tard.");
  assert.equal(said('es', closesOne, { elapsed: 21 }), 'Ventana abierta desde hace 21 minutos. El aire aún no está fresco: déjala abierta 1 minuto más y luego ciérrala para conservar el calor. Vuelve a ventilar un poco más tarde.');
  assert.equal(airHeadline(advice({ state: 'close_window', close_reason: 'limit' }), window)[0],
    'Close the window now so the room stays warm. Air again a little later.');
  assert.deepEqual(airBadge(advice({ state: 'close_window', close_reason: 'limit' }), NOW), { label: 'Time to close', tone: 'warn' });
  assert.deepEqual(airBadge(advice({ state: 'close_window', close_reason: 'long' }), NOW), { label: 'Close the window', tone: 'urgent' });
  assert.equal(airBadge(advice({ state: 'close_window', close_reason: 'cooled' }), NOW).tone, 'urgent');
});

test('an airing the heating season ends before the air is fresh says so when it closes', () => {
  // The window closes at twice the planned time with the air not fresh
  // yet, as the card counted down to. That is no window that was
  // forgotten: the card says what is the matter and what to do next.
  const airing = { elapsed_minutes: 22, planned_minutes: 11, remaining_minutes: null, unfinished: true };
  const ended = (route = window, overrides = {}) =>
    airHeadline(advice({ state: 'close_window', close_reason: 'long', airing, ...overrides }), route);
  const own = 'The air is not fresh yet, but close the window now to keep the warmth in. Air again a little later.';
  const through = 'The air is not fresh yet, but close the window in {rooms} now to keep the warmth in. Air again a little later.';
  const all = 'The air is not fresh yet, but close the windows now to keep the warmth in. Air again a little later.';
  const allThrough = 'The air is not fresh yet, but close the windows in {rooms} now to keep the warmth in. Air again a little later.';
  assert.deepEqual(ended(), [own]);
  // A room aired through another one names where the window is, and all
  // of its windows when it has more than one.
  assert.deepEqual(ended({ has_window: false, via_names: ['Hall'] }), [through, { rooms: ['Hall'] }]);
  assert.deepEqual(ended({ ...window, route_windows: 2 }), [all]);
  assert.deepEqual(ended({ has_window: false, via_names: ['Hall', 'Kitchen'], route_windows: 2 }), [allThrough, { rooms: ['Hall', 'Kitchen'] }]);
  // Also when the shared window closes for the room next to it: the air
  // of this room is what its own card is about.
  assert.deepEqual(ended(window, { close_from: { room_name: 'Bathroom', cooled: null } }), [own]);
  // A window left open after the air got fresh is one that is open long.
  const long = 'The window has been open for a long time. Close it to keep the warmth in.';
  for (const fresh of [{ ...airing, unfinished: false }, { elapsed_minutes: 22, planned_minutes: 11 }, null]) {
    assert.deepEqual(ended(window, { airing: fresh }), [long]);
  }
  // Only for a window that is open long: an airing past its time that
  // closes for another reason says that reason.
  assert.equal(ended(window, { close_reason: 'cooled' })[0], 'The room has cooled down. Close the window to keep the warmth in.');
  assert.equal(ended(window, { close_reason: 'limit' })[0], 'Close the window now so the room stays warm. Air again a little later.');
  assert.equal(ended(window, { close_reason: 'heat' })[0], 'It is warmer outside than inside now. Close the window to keep the heat out.');
  assert.equal(ended(window, { close_reason: 'not_cooler' })[0], 'It is no longer cooler outside than inside. Close the window before the heat comes in.');
  assert.equal(ended(window, { close_reason: 'brief' })[0], 'The planned time is over. Close the window now.');
  assert.equal(ended(window, { close_reason: 'humid' })[0], 'The room is now about as humid as the air outside, so airing longer does not dry it. Close the window.');
  // A reason this version does not know reads as a window open long, here
  // and in the message.
  assert.deepEqual(ended(window, { close_reason: 'later' }), [own]);
  // The card counted down to this close, so the badge is that of a close
  // the advice planned. A window left open keeps the urgent one.
  assert.deepEqual(airBadge(advice({ state: 'close_window', close_reason: 'long', airing }), NOW), { label: 'Time to close', tone: 'warn' });
  for (const fresh of [{ ...airing, unfinished: false }, { elapsed_minutes: 22, planned_minutes: 11 }, null]) {
    assert.deepEqual(airBadge(advice({ state: 'close_window', close_reason: 'long', airing: fresh }), NOW), { label: 'Close the window', tone: 'urgent' });
  }
  // Word for word, as people read them.
  const said = (language, source, values) => panelText({ language }, source, values);
  assert.equal(said('nl', own), 'De lucht is nog niet fris, maar doe het raam nu dicht om de warmte binnen te houden. Lucht straks nog een keer.');
  assert.equal(said('de', own), 'Die Luft ist noch nicht frisch, aber schließen Sie das Fenster jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.');
  assert.equal(said('fr', own), "L'air n'est pas encore frais, mais fermez la fenêtre maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.");
  assert.equal(said('es', own), 'El aire aún no está fresco, pero cierra la ventana ahora para conservar el calor. Vuelve a ventilar un poco más tarde.');
  assert.equal(said('nl', through, { rooms: 'Hal' }), 'De lucht is nog niet fris, maar doe het raam in Hal nu dicht om de warmte binnen te houden. Lucht straks nog een keer.');
  assert.equal(said('de', allThrough, { rooms: 'Flur' }), 'Die Luft ist noch nicht frisch, aber schließen Sie die Fenster in Flur jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.');
  assert.equal(said('fr', all), "L'air n'est pas encore frais, mais fermez les fenêtres maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.");
  assert.equal(said('es', through, { rooms: 'Pasillo' }), 'El aire aún no está fresco, pero cierra la ventana en Pasillo ahora para conservar el calor. Vuelve a ventilar un poco más tarde.');
  // The message on the phone says the same sentence, in each language: its
  // text with the words for the window filled in.
  const python = readFileSync(new URL('../../air_messages.py', import.meta.url), 'utf8');
  const lines = [...python.matchAll(/^ {8}"close_unfinished": "(.*)",$/gm)].map(match => match[1]);
  const theWindow = ['the window', 'het raam', 'das Fenster', 'la fenêtre', 'la ventana'];
  const card = [own, ...['nl', 'de', 'fr', 'es'].map(language => PANEL_TRANSLATIONS[language][own])];
  assert.equal(lines.length, 5);
  assert.deepEqual(lines.map((line, index) => line.replace('{the_window}', theWindow[index])), card);
  // The other three forms are that sentence with the words for the window
  // of each: where it is, and all of them.
  const words = {
    en: ['the window', 'the windows', 'in'], nl: ['het raam', 'de ramen', 'in'], de: ['das Fenster', 'die Fenster', 'in'],
    fr: ['la fenêtre', 'les fenêtres', 'dans'], es: ['la ventana', 'las ventanas', 'en'],
  };
  for (const [language, [one, many, where]] of Object.entries(words)) {
    const read = source => (language === 'en' ? source : PANEL_TRANSLATIONS[language][source]);
    assert.equal(read(own).split(one).length, 2, language);
    assert.equal(read(through), read(own).replace(one, `${one} ${where} {rooms}`), language);
    assert.equal(read(all), read(own).replace(one, many), language);
    assert.equal(read(allThrough), read(own).replace(one, `${many} ${where} {rooms}`), language);
  }
});

test('a fresh room says which room at its window is not fresh when the heating season ends the airing', () => {
  // The window of this room closes at twice the planned time. Its own air
  // is fresh, that of a room aired through it is not: the card names that
  // room, as the one message of the window does.
  const airing = { elapsed_minutes: 52, planned_minutes: 26, remaining_minutes: null, unfinished: false, unfinished_for: ['Bathroom'] };
  const ended = (route = window, overrides = {}) =>
    airHeadline(advice({ state: 'close_window', close_reason: 'long', airing, ...overrides }), route);
  const own = 'The air in {other} is not fresh yet, but close the window now to keep the warmth in. Air again a little later.';
  const through = 'The air in {other} is not fresh yet, but close the window in {rooms} now to keep the warmth in. Air again a little later.';
  const all = 'The air in {other} is not fresh yet, but close the windows now to keep the warmth in. Air again a little later.';
  const allThrough = 'The air in {other} is not fresh yet, but close the windows in {rooms} now to keep the warmth in. Air again a little later.';
  assert.deepEqual(ended(), [own, { other: ['Bathroom'] }]);
  assert.deepEqual(ended(window, { airing: { ...airing, unfinished_for: ['Bathroom', 'Hall'] } }), [own, { other: ['Bathroom', 'Hall'] }]);
  assert.deepEqual(ended({ ...window, route_windows: 2 }), [all, { other: ['Bathroom'] }]);
  assert.deepEqual(ended({ has_window: false, via_names: ['Hall'] }), [through, { rooms: ['Hall'], other: ['Bathroom'] }]);
  assert.deepEqual(ended({ has_window: false, via_names: ['Hall', 'Kitchen'], route_windows: 2 }), [allThrough, { rooms: ['Hall', 'Kitchen'], other: ['Bathroom'] }]);
  // A fresh room without a window, aired through the room that is not
  // fresh: that room is named once, and its window is the one "there".
  const there = 'The air in {rooms} is not fresh yet, but close the window there now to keep the warmth in. Air again a little later.';
  const allThere = 'The air in {rooms} is not fresh yet, but close the windows there now to keep the warmth in. Air again a little later.';
  assert.deepEqual(ended({ has_window: false, via_names: ['Bathroom'] }), [there, { rooms: ['Bathroom'] }]);
  assert.deepEqual(ended({ has_window: false, via_names: ['Bathroom'], route_windows: 2 }), [allThere, { rooms: ['Bathroom'] }]);
  const both = { airing: { ...airing, unfinished_for: ['Hall', 'Bathroom'] } };
  assert.deepEqual(ended({ has_window: false, via_names: ['Bathroom', 'Hall'], route_windows: 2 }, both), [allThere, { rooms: ['Bathroom', 'Hall'] }]);
  // Not the same rooms: each list says its own.
  assert.deepEqual(ended({ has_window: false, via_names: ['Bathroom', 'Hall'], route_windows: 2 }), [allThrough, { rooms: ['Bathroom', 'Hall'], other: ['Bathroom'] }]);
  assert.deepEqual(ended({ has_window: false, via_names: ['Bathroom'] }, both), [through, { rooms: ['Bathroom'], other: ['Hall', 'Bathroom'] }]);
  assert.deepEqual(ended({ has_window: false, via_names: ['Hall', 'Kitchen'], route_windows: 2 }, both), [allThrough, { rooms: ['Hall', 'Kitchen'], other: ['Hall', 'Bathroom'] }]);
  // A room with its own window names the others, whatever it is aired through.
  assert.deepEqual(ended({ ...window, via_names: ['Bathroom'] }), [own, { other: ['Bathroom'] }]);
  // Its own air not fresh either: the card is about this room first.
  assert.deepEqual(ended(window, { airing: { ...airing, unfinished: true } }),
    ['The air is not fresh yet, but close the window now to keep the warmth in. Air again a little later.']);
  assert.deepEqual(ended({ has_window: false, via_names: ['Bathroom'] }, { airing: { ...airing, unfinished: true } }),
    ['The air is not fresh yet, but close the window in {rooms} now to keep the warmth in. Air again a little later.', { rooms: ['Bathroom'] }]);
  // No room behind it: a window that is open long, with its urgent badge.
  const long = 'The window has been open for a long time. Close it to keep the warmth in.';
  for (const none of [{ ...airing, unfinished_for: [] }, { ...airing, unfinished_for: undefined }]) {
    assert.deepEqual(ended(window, { airing: none }), [long]);
    assert.deepEqual(airBadge(advice({ state: 'close_window', close_reason: 'long', airing: none }), NOW), { label: 'Close the window', tone: 'urgent' });
  }
  // Only for a window that is open long: another reason says that reason.
  assert.equal(ended(window, { close_reason: 'cooled' })[0], 'The room has cooled down. Close the window to keep the warmth in.');
  assert.equal(ended(window, { close_reason: 'limit' })[0], 'Close the window now so the room stays warm. Air again a little later.');
  assert.equal(ended(window, { close_reason: 'brief' })[0], 'The planned time is over. Close the window now.');
  // The card counted down to it in the room behind: no window left open.
  assert.deepEqual(airBadge(advice({ state: 'close_window', close_reason: 'long', airing }), NOW), { label: 'Time to close', tone: 'warn' });
  // What makes a close one the advice planned.
  const routine = (close_reason, about) => airRoutineClose(advice({ state: 'close_window', close_reason, airing: about }));
  for (const reason of ['limit', 'brief', 'humid']) {
    assert.equal(routine(reason, null), true, reason);
    assert.equal(routine(reason, { unfinished: false }), true, reason);
  }
  assert.equal(routine('long', { unfinished: true }), true);
  assert.equal(routine('long', { unfinished_for: ['Bathroom'] }), true);
  assert.equal(routine('long', { unfinished: false, unfinished_for: [] }), false);
  assert.equal(routine('long', {}), false);
  assert.equal(routine('long', null), false);
  for (const reason of ['cooled', 'heat', 'not_cooler', 'later', null]) {
    assert.equal(routine(reason, { unfinished: true, unfinished_for: ['Bathroom'] }), false, String(reason));
  }
  // Word for word, as people read them.
  const said = (language, source, values) => panelText({ language }, source, values);
  assert.equal(said('en', own, { other: 'Bathroom' }), 'The air in Bathroom is not fresh yet, but close the window now to keep the warmth in. Air again a little later.');
  assert.equal(said('nl', own, { other: 'Badkamer' }), 'De lucht in Badkamer is nog niet fris, maar doe het raam nu dicht om de warmte binnen te houden. Lucht straks nog een keer.');
  assert.equal(said('de', own, { other: 'Bad' }), 'Die Luft in Bad ist noch nicht frisch, aber schließen Sie das Fenster jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.');
  assert.equal(said('fr', own, { other: 'Salle de bain' }), "L'air dans Salle de bain n'est pas encore frais, mais fermez la fenêtre maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.");
  assert.equal(said('es', own, { other: 'Baño' }), 'El aire en Baño aún no está fresco, pero cierra la ventana ahora para conservar el calor. Vuelve a ventilar un poco más tarde.');
  assert.equal(said('nl', through, { other: 'Badkamer', rooms: 'Hal' }), 'De lucht in Badkamer is nog niet fris, maar doe het raam in Hal nu dicht om de warmte binnen te houden. Lucht straks nog een keer.');
  assert.equal(said('de', allThrough, { other: 'Bad', rooms: 'Flur' }), 'Die Luft in Bad ist noch nicht frisch, aber schließen Sie die Fenster in Flur jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.');
  assert.equal(said('fr', all, { other: 'Salle de bain' }), "L'air dans Salle de bain n'est pas encore frais, mais fermez les fenêtres maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.");
  assert.equal(said('es', through, { other: 'Baño', rooms: 'Pasillo' }), 'El aire en Baño aún no está fresco, pero cierra la ventana en Pasillo ahora para conservar el calor. Vuelve a ventilar un poco más tarde.');
  assert.equal(said('en', there, { rooms: 'Kitchen' }), 'The air in Kitchen is not fresh yet, but close the window there now to keep the warmth in. Air again a little later.');
  assert.equal(said('nl', there, { rooms: 'Keuken' }), 'De lucht in Keuken is nog niet fris, maar doe het raam daar nu dicht om de warmte binnen te houden. Lucht straks nog een keer.');
  assert.equal(said('de', allThere, { rooms: 'Küche' }), 'Die Luft in Küche ist noch nicht frisch, aber schließen Sie die Fenster dort jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.');
  assert.equal(said('fr', there, { rooms: 'Cuisine' }), "L'air dans Cuisine n'est pas encore frais, mais fermez-y la fenêtre maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.");
  assert.equal(said('es', allThere, { rooms: 'Cocina' }), 'El aire en Cocina aún no está fresco, pero cierra las ventanas de allí ahora para conservar el calor. Vuelve a ventilar un poco más tarde.');
  // It is the sentence that names both, with the window "there": the same
  // start, the same reason and the same thing to do next.
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const [short, long] of [[there, through], [allThere, allThrough]]) {
      const [first, second] = [PANEL_TRANSLATIONS[language][short], PANEL_TRANSLATIONS[language][long].replace('{other}', '{rooms}')];
      assert.equal(first.split(', ')[0], second.split(', ')[0], `${language}: ${first}`);
      assert.equal(first.split('. ')[1], second.split('. ')[1], `${language}: ${first}`);
      assert.equal(first.match(/\{rooms\}/g).length, 1, `${language}: ${first}`);
    }
  }
  // The message on the phone says the same sentence, in each language: its
  // text with the words for the window filled in, and the rooms it names
  // where the card has them.
  const python = readFileSync(new URL('../../air_messages.py', import.meta.url), 'utf8');
  const lines = [...python.matchAll(/^ {8}"close_unfinished_for": "(.*)",$/gm)].map(match => match[1]);
  const theWindow = ['the window', 'het raam', 'das Fenster', 'la fenêtre', 'la ventana'];
  const card = [own, ...['nl', 'de', 'fr', 'es'].map(language => PANEL_TRANSLATIONS[language][own])];
  assert.equal(lines.length, 5);
  assert.deepEqual(lines.map((line, index) => line.replace('{the_window}', theWindow[index]).replace('{rooms}', '{other}')), card);
  // It is the sentence of the room itself with the room named, and its
  // other three forms are that sentence with the words for the window.
  const itself = 'The air is not fresh yet, but close the window now to keep the warmth in. Air again a little later.';
  const air = { en: ['The air', 'The air in {other}'], nl: ['De lucht', 'De lucht in {other}'], de: ['Die Luft', 'Die Luft in {other}'],
    fr: ["L'air", "L'air dans {other}"], es: ['El aire', 'El aire en {other}'] };
  const words = {
    en: ['the window', 'the windows', 'in'], nl: ['het raam', 'de ramen', 'in'], de: ['das Fenster', 'die Fenster', 'in'],
    fr: ['la fenêtre', 'les fenêtres', 'dans'], es: ['la ventana', 'las ventanas', 'en'],
  };
  for (const [language, [one, many, where]] of Object.entries(words)) {
    const read = source => (language === 'en' ? source : PANEL_TRANSLATIONS[language][source]);
    assert.equal(read(own), read(itself).replace(air[language][0], air[language][1]), language);
    assert.equal(read(own).split(one).length, 2, language);
    assert.equal(read(through), read(own).replace(one, `${one} ${where} {rooms}`), language);
    assert.equal(read(all), read(own).replace(one, many), language);
    assert.equal(read(allThrough), read(own).replace(one, `${many} ${where} {rooms}`), language);
  }
});

test('one minute and one degree are said in the singular', () => {
  assert.deepEqual(airHeadline(advice({ minutes: 1 }), window), ['Open a window for about 1 minute.']);
  assert.deepEqual(airHeadline(advice({ minutes: 1 }), { ...window, route_windows: 2 }), ['Open the windows for about 1 minute.']);
  assert.deepEqual(airHeadline(advice({ minutes: 1 }), { has_window: false, via_names: ['Hall'] }),
    ['Open a window in {rooms} for about 1 minute and keep the door open.', { rooms: ['Hall'] }]);
  assert.deepEqual(
    airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 8, planned_minutes: 7, remaining_minutes: 1, extended: true } }), window),
    ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open about 1 more minute.', { elapsed: 8 }],
  );
  assert.deepEqual(airLimit(advice({ limited_by: 'temperature' }), 1), ['Kept short so the room does not cool down more than 1 degree.']);
});

test('a window that was just opened is not open for 0 minutes', () => {
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 0.3, planned_minutes: 6 } }), window),
    ['The window was just opened. Keep it open for about {planned} minutes.', { planned: 6 }]);
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 0.3, planned_minutes: null } }), window),
    ['The window was just opened.']);
  assert.deepEqual(airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 1, planned_minutes: 1 } }), window),
    ['Window open for 1 minute.']);
});

test('closing names the room whose window is open', () => {
  const via = { has_window: false, via_names: ['Bedroom'] };
  assert.deepEqual(airHeadline(advice({ state: 'aired_enough', airing: { elapsed_minutes: 6 } }), via),
    ['The air is refreshed. You can close the window in {rooms}.', { rooms: ['Bedroom'] }]);
  assert.deepEqual(airHeadline(advice({ state: 'close_window', close_reason: 'cooled' }), via),
    ['The room has cooled down. Close the window in {rooms} to keep the warmth in.', { rooms: ['Bedroom'] }]);
  // Every window that was opened is closed again.
  assert.equal(airHeadline(advice({ state: 'aired_enough', airing: { elapsed_minutes: 6 } }), { ...window, route_windows: 2 })[0],
    'The air is refreshed. You can close the windows.');
  assert.equal(airHeadline(advice({ state: 'close_window', close_reason: 'long' }), { ...via, route_windows: 2 })[0],
    'The windows in {rooms} have been open for a long time. Close them to keep the warmth in.');
  // Without the readings to judge by, the planned time is all that is known.
  assert.equal(airHeadline(advice({ state: 'aired_enough', airing: { elapsed_minutes: 6, unmeasured: true } }), window)[0],
    'The planned airing time is over. You can close the window.');
});

test('somebody who cannot open the settings is pointed to who can', () => {
  const missing = { has_window: false, via_names: [], route_missing: true };
  assert.deepEqual(airRouteHint(advice(), missing, false), ['Leave its door open, or ask an administrator to choose which room it is aired through.']);
  // A room without a way to air it has no airing to speak of.
  assert.equal(airEffect(advice(), missing), null);
  assert.equal(airEffect(advice({ effect: 'moistens' }), missing), null);
});

test('keeping the windows closed says why', () => {
  assert.equal(airHeadline(advice({ state: 'keep_closed', temperature: 26, outdoor_temperature: 29 }), window)[0],
    'Keep the windows closed while it is warmer outside.');
  // Two degrees cooler outside is not enough to cool the room, but it is not warmer either.
  assert.equal(airHeadline(advice({ state: 'keep_closed', temperature: 26, outdoor_temperature: 25 }), window)[0],
    'Keep the windows closed: the outdoor air is not cool enough to help yet.');
});

test('the reason is only given with advice it explains', () => {
  assert.deepEqual(airReason(advice()), ['CO2 is {value} ppm.', { value: 1320 }]);
  assert.equal(airReason(advice({ co2_estimated: true }))[0], 'CO2 is estimated at {value} ppm from how long the room is in use.');
  assert.deepEqual(airReason(advice({ reason: 'humidity', humidity: 71.6 })), ['Humidity is {value}%.', { value: 72 }]);
  assert.deepEqual(
    airReason(advice({ reason: 'mould', surface_humidity: 84 })),
    ['Over the past day the estimated humidity near the coldest wall was about {value}%. If it stays that high, mould can grow.', { value: 84 }],
  );
  // The risk is judged on the day average, so that is the number given.
  assert.deepEqual(
    airReason(advice({ reason: 'mould', surface_humidity: 91, surface_humidity_day: 82.4 }))[1],
    { value: 82 },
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
  assert.deepEqual(airEffect(advice()), ['The outdoor air is drier: after this airing the humidity is about {value}% once the room is warm again.', { value: 38 }]);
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
  assert.deepEqual(airMoment('2026-01-10T15:00:00Z', NOW), ['in {count} hours', { count: 3 }]);
  assert.deepEqual(airMoment('2026-01-10T13:00:00Z', NOW), ['in {count} hour', { count: 1 }]);
  assert.deepEqual(airMoment('2026-01-12T12:00:00Z', NOW), ['in {count} days', { count: 2 }]);
  assert.deepEqual(airMoment('2026-01-10T12:00:20Z', NOW), ['now']);
  // A moment just past is not now.
  assert.deepEqual(airMoment('2026-01-10T11:59:40Z', NOW), ['just now']);
  assert.equal(airMoment(null, NOW), null);
  assert.equal(airMoment('not a date', NOW), null);
});

test('the share of replaced air is a whole percentage', () => {
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.414 } })), 41);
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 1.2 } })), 100);
  assert.equal(airReplacedPercent(advice({ airing: { replaced: null } })), null);
  assert.equal(airReplacedPercent(advice()), null);
  // An airing to cool down ends on the temperature of the room: a bar of
  // replaced air would read as nearly done, so it has none.
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.9, cooling: true } })), null);
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.9, cooling: true, cool_unknown: true, outdoor_unknown: true } })), null);
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.9, cooling: true, outdoor_unknown: true } })), null);
  // Its temperature stopped reporting and the CO2 decides: the bar is back.
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.9, cooling: true, cool_unknown: true } })), 90);
  // Too little fresh air comes in with who is in the room: a bar that
  // fills up to "nearly all of the air" under that would say otherwise.
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.95, extended: true, unreachable: true } })), null);
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.39, extended: true, unreachable: true } })), null);
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.39, extended: true, unreachable: false } })), 39);
  assert.equal(airReplacedPercent(advice({ airing: { replaced: 0.6, extended: true, closes_first: true } })), 60);
  // Unless the airing is expected to end once nearly all of the air is
  // replaced: the bar is then the one thing on the card that says how far
  // along it is, and its line says where it ends and on what. That is
  // what the readings predict, with one person counted for a room
  // somebody is in. More people leave the CO2 higher by then and the
  // airing goes on, so the line promises nothing: it says the condition,
  // and names the state the card shows once that is met.
  const settling = { replaced: 0.78, replaced_from: 'co2', extended: true, unreachable: true, open_wider: true, settles: true };
  assert.equal(airReplacedPercent(advice({ state: 'airing', airing: settling })), 78);
  const ends = 'About {percent}% of the air is replaced. "Aired enough" follows at about 95% if the CO2 is low enough by then.';
  assert.equal(airBadge(advice({ state: 'aired_enough', airing: { replaced: 0.95 } }), NOW).label, 'Aired enough');
  assert.deepEqual(airReplacedLabel(78, false, 'co2', false, true), [ends, { percent: 78 }]);
  assert.deepEqual(airReplacedLabel(94, false, 'co2', false, true), [ends, { percent: 94 }]);
  // At the 95% the airing is done or about to be: nothing to add.
  assert.deepEqual(airReplacedLabel(95, false, 'co2', false, true), ['Nearly all of the air is replaced.']);
  // Any other bar says what it said.
  for (const settles of [false, undefined]) {
    assert.deepEqual(airReplacedLabel(78, false, 'co2', false, settles), ['About {percent}% of the air is replaced.', { percent: 78 }]);
  }
  // A share worked out from the time ends no airing, and says so.
  assert.equal(airReplacedLabel(78, false, 'time', false, true)[0], 'About {percent}% of the air is replaced, estimated from how long the window has been open.');
  assert.equal(airReplacedLabel(78, true, null, false, true)[0], 'About {percent}% of the air is replaced, estimated from the time because a sensor stopped reporting.');
  const worded = (language, source, values) => panelText({ language }, source, values);
  assert.equal(worded('en', ends, { percent: 78 }), 'About 78% of the air is replaced. "Aired enough" follows at about 95% if the CO2 is low enough by then.');
  assert.equal(worded('nl', ends, { percent: 78 }), 'Ongeveer 78% van de lucht is ververst. "Genoeg gelucht" volgt bij ongeveer 95% als de CO2 dan laag genoeg is.');
  assert.equal(worded('de', ends, { percent: 78 }), 'Etwa 78% der Luft sind ausgetauscht. "Genug gelüftet" folgt bei etwa 95%, wenn das CO2 dann niedrig genug ist.');
  assert.equal(worded('fr', ends, { percent: 78 }), 'Environ 78% de l\'air est renouvelé. "Assez aéré" s\'affichera vers 95% si le CO2 est alors assez bas.');
  assert.equal(worded('es', ends, { percent: 78 }), 'Se ha renovado cerca del 78% del aire. "Ya está ventilado" aparecerá cerca del 95% si el CO2 es entonces lo bastante bajo.');
  // The state it names is the badge of the card at that end, in each
  // language, and each says that it takes a CO2 that is low enough.
  const lowEnough = { en: 'if the CO2 is low enough by then.', nl: 'als de CO2 dan laag genoeg is.', de: 'wenn das CO2 dann niedrig genug ist.', fr: 'si le CO2 est alors assez bas.', es: 'si el CO2 es entonces lo bastante bajo.' };
  for (const language of ['en', 'nl', 'de', 'fr', 'es']) {
    assert.ok(worded(language, ends, { percent: 78 }).includes(`"${worded(language, 'Aired enough')}"`), language);
    assert.ok(worded(language, ends, { percent: 78 }).endsWith(` ${lowEnough[language]}`), language);
    assert.ok(worded(language, ends, { percent: 78 }).includes('95%'), language);
  }
  for (const settles of [false, undefined, null]) {
    assert.equal(airReplacedPercent(advice({ state: 'airing', airing: { ...settling, settles } })), null, String(settles));
  }
  // The flag alone takes no bar away and brings none back.
  assert.equal(airReplacedPercent(advice({ state: 'airing', airing: { ...settling, unreachable: false } })), 78);
  assert.equal(airReplacedPercent(advice({ state: 'airing', airing: { ...settling, cooling: true } })), null);
  assert.equal(airReplacedPercent(advice({ state: 'airing', airing: { ...settling, replaced: null } })), null);
  // The window closes for the warmth with the air here fresh and that of
  // a room behind it not: the card names that room, and a full bar under
  // its name would read as that room's. It is the bar of this room.
  const ended = { replaced: 0.97, replaced_from: 'co2', unfinished: false, unfinished_for: ['Bathroom'] };
  assert.equal(airReplacedPercent(advice({ state: 'close_window', close_reason: 'long', airing: ended })), null);
  // Its own air not fresh, or no room named: the bar is about what the
  // card says.
  assert.equal(airReplacedPercent(advice({ state: 'close_window', close_reason: 'long', airing: { ...ended, unfinished: true, unfinished_for: undefined } })), 97);
  assert.equal(airReplacedPercent(advice({ state: 'close_window', close_reason: 'long', airing: { ...ended, unfinished_for: [] } })), 97);
  // While the window is open the list is not there, and would hide nothing.
  assert.equal(airReplacedPercent(advice({ state: 'airing', airing: ended })), 97);
  // The window stays open for a room behind it, and the card counts down
  // to where it closes for the warmth. That sentence names the other
  // room and says nothing of this one: no bar under it.
  const held = { elapsed_minutes: 20, planned_minutes: 12, replaced: 0.88, replaced_from: 'co2', waiting_for: ['Bathroom'], closes_first: true, remaining_minutes: 4 };
  const counts = [
    'Keep the window open about {remaining} more minutes for {rooms}, then close it to keep the warmth in.',
    'Keep the window open about 1 more minute for {rooms}, then close it to keep the warmth in.',
    'Open the window wider for {rooms} if you can, and close it in about {remaining} minutes to keep the warmth in.',
    'Open the window wider for {rooms} if you can, and close it in about 1 minute to keep the warmth in.',
  ];
  for (const more of [{}, { remaining_minutes: 1 }, { waiting_unreachable: ['Bathroom'] }, { waiting_unreachable: ['Bathroom'], remaining_minutes: 1 }, { waiting_for: ['Bathroom', 'Landing'] }]) {
    const card = advice({ state: 'airing', airing: { ...held, ...more } });
    assert.ok(counts.includes(airHeadline(card, window, false)[0]), JSON.stringify(more));
    assert.equal(airReplacedPercent(card), null, JSON.stringify(more));
  }
  // Any other sentence of a window that stays open for another room
  // starts with how this room is, and the bar is this room's.
  for (const more of [{ closes_first: false }, { closes_first: undefined }, { remaining_minutes: null }, { remaining_minutes: 0 }]) {
    const card = advice({ state: 'airing', airing: { ...held, ...more } });
    assert.equal(airHeadline(card, window, false)[0], 'The air here is fresh. Keep the window open a little longer for {rooms}.', JSON.stringify(more));
    assert.equal(airReplacedPercent(card), 88, JSON.stringify(more));
  }
  // A room that counts down for itself says so of its own air.
  for (const waiting_for of [[], undefined, null]) {
    const card = advice({ state: 'airing', airing: { ...held, extended: true, waiting_for } });
    assert.match(airHeadline(card, window, false)[0], /^Window open for \{elapsed\} minutes\. The air is not fresh yet/, String(waiting_for));
    assert.equal(airReplacedPercent(card), 88, String(waiting_for));
  }
  assert.deepEqual(airReplacedLabel(41), ['About {percent}% of the air is replaced.', { percent: 41 }]);
  assert.deepEqual(airReplacedLabel(97), ['Nearly all of the air is replaced.']);
  // Without a CO2 reading to show it, the line says the time is the basis.
  assert.deepEqual(airReplacedLabel(41, false, 'time'), ['About {percent}% of the air is replaced, estimated from how long the window has been open.', { percent: 41 }]);
  assert.deepEqual(airReplacedLabel(97, false, 'time'), ['Nearly all of the air is replaced, estimated from how long the window has been open.']);
  assert.deepEqual(airReplacedLabel(41, false, 'co2'), ['About {percent}% of the air is replaced.', { percent: 41 }]);
  // Somebody in a room of 40 m3 that went from 1500 to 1262 ppm in half an
  // hour: the window replaced 39% of the air, though the CO2 came down 22%
  // of the way. The bar and its line say what the window did.
  const inUse = advice({ state: 'airing', airing: { elapsed_minutes: 30, planned_minutes: 30, replaced: 0.39, replaced_from: 'co2', extended: true } });
  assert.equal(airReplacedPercent(inUse), 39);
  assert.deepEqual(airReplacedLabel(airReplacedPercent(inUse), false, inUse.airing.replaced_from), ['About {percent}% of the air is replaced.', { percent: 39 }]);
  // A CO2 sensor that stopped or came back during the airing did not stop
  // reporting: the time is the basis, said as such.
  assert.deepEqual(airReplacedLabel(41, true, 'time', true), ['About {percent}% of the air is replaced, estimated from how long the window has been open.', { percent: 41 }]);
  assert.deepEqual(airReplacedLabel(41, true, null, true), ['About {percent}% of the air is replaced, estimated from how long the window has been open.', { percent: 41 }]);
  assert.deepEqual(airReplacedLabel(41, true, 'time')[0], 'About {percent}% of the air is replaced, estimated from the time because a sensor stopped reporting.');
});

test('Escape closes the settings unless an entity picker has its list open', () => {
  const el = (localName, attributes = {}, extra = {}) => ({
    localName,
    getAttribute: name => attributes[name] ?? null,
    hasAttribute: name => name in attributes,
    ...extra,
  });
  const dialog = el('section', { role: 'dialog' });
  const room = el('details', { open: '' });
  // The picker's list is open: its input says so, or its popup.
  assert.equal(airPickerOpen([el('input', { 'aria-expanded': 'true' }), el('ha-combo-box'), el('ha-entity-picker'), room, dialog]), true);
  assert.equal(airPickerOpen([el('input'), el('wa-popover', { open: '' }), el('ha-generic-picker'), dialog]), true);
  assert.equal(airPickerOpen([el('input'), el('vaadin-combo-box', {}, { opened: true }), el('ha-entity-picker'), dialog]), true);
  // Closed: Escape closes the dialog, also inside an open room section.
  assert.equal(airPickerOpen([el('input', { 'aria-expanded': 'false' }), el('ha-entity-picker'), room, dialog]), false);
  assert.equal(airPickerOpen([el('input'), room, dialog]), false);
  assert.equal(airPickerOpen([]), false);
});

test('every sentence is translated in every language', () => {
  const sources = new Set();
  const collect = phrase => { if (phrase) sources.add(phrase[0]); };
  const states = ['air', 'air_briefly', 'wait', 'keep_closed', 'airing', 'aired_enough', 'close_window', 'warming_up', 'ok', 'unknown'];
  for (const state of states) {
    sources.add(airBadge(advice({ state }), NOW).label);
    const routes = [
      window,
      { ...window, route_windows: 2 },
      { has_window: false, via_names: ['Hall'] },
      { has_window: false, via_names: ['Hall'], route_windows: 1, route_doors: 2 },
      { has_window: false, via_names: ['Hall'], route_windows: 2, route_doors: 1 },
      { has_window: false, via_names: ['Hall', 'Kitchen'], route_windows: 2, route_doors: 2 },
      { has_window: false, via_names: [], route_missing: true },
    ];
    for (const route of routes) {
      collect(airHeadline(advice({ state }), route));
      collect(airHeadline(advice({ state, minutes: null }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 3, planned_minutes: null } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 3, planned_minutes: 5 } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, remaining_minutes: 2, extended: true } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, remaining_minutes: null, extended: true } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, remaining_minutes: null, extended: true, unreachable: true } }), route));
      for (const remaining_minutes of [1, 3]) collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, remaining_minutes, extended: true, closes_first: true } }), route));
      collect(airHeadline(advice({ state, outdoor_temperature: 30 }), route));
      collect(airHeadline(advice({ state, minutes: 1 }), route));
      collect(airHeadline(advice({ state }), route, false));
      for (const admin of [true, false]) {
        for (const choosable of [true, false]) {
          const hint = airRouteHint(advice({ state }), route, admin, choosable);
          if (hint) collect(hint);
        }
      }
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 0.2, planned_minutes: 5 } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 0.2, planned_minutes: 1 } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 0.2, planned_minutes: null } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 1, planned_minutes: null } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, remaining_minutes: 1, extended: true } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, unmeasured: true } }), route));
      collect(airHeadline(advice({ state, minutes: null, outdoor_temperature: null }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, waiting_for: ['Hall'] } }), route));
      for (const warm_up_minutes of [null, 1, 12]) {
        collect(airHeadline(advice({ state, warm_up_minutes }), route));
        collect(airHeadline(advice({ state, warm_up_minutes, warm_up_via: true, warm_up_rooms: ['Hall'] }), route));
      }
      sources.add(airBadge(advice({ state, warm_up_via: true, warm_up_rooms: ['Hall'] }), NOW).label);
      collect(airHeadline(advice({ state, outdoor_humidity_assumed: true }), route));
      sources.add(airBadge(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, unmeasured: true } }), NOW).label);
      for (const close_reason of ['cooled', 'heat', 'not_cooler', 'long', 'limit', 'humid']) {
        collect(airHeadline(advice({ state, close_reason }), route));
        collect(airHeadline(advice({ state, close_reason, close_from: { room_name: 'Hall', cooled: 1 } }), route));
      }
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, cooling: true } }), route));
      for (const elapsed_minutes of [0.2, 1, 7]) collect(airHeadline(advice({ state, airing: { elapsed_minutes, cooling: true, cool_to: 24 } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, cooling: true, not_cooler: true, waiting_for: ['Hall'] } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, warmer_outside: true, waiting_for: ['Hall'] } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, cooling: true, cool_unknown: true, outdoor_unknown: true } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, cooling: true, cool_unknown: true, outdoor_unknown: true, waiting_for: ['Hall'] } }), route));
      collect(airCoolBlind(advice({ state, airing: { elapsed_minutes: 7, cooling: true, outdoor_unknown: true } }), route) ?? undefined);
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, cooling: true, waiting_for: ['Hall'] } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, humid: true, waiting_for: ['Hall'] } }), route));
      collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, unmeasured: true, waiting_for: ['Hall'] } }), route));
      for (const held of [{}, { cooling: true }, { cooling: true, not_cooler: true }, { humid: true }, { unmeasured: true }, { cooling: true, cool_unknown: true }, { cooling: true, cool_unknown: true, outdoor_unknown: true }]) {
        collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, ...held, waiting_for: ['Hall'], waiting_unreachable: ['Hall'] } }), route));
      }
      for (const remaining_minutes of [1, 3]) {
        for (const waiting_unreachable of [[], ['Hall']]) {
          collect(airHeadline(advice({ state, airing: { elapsed_minutes: 7, planned_minutes: 5, remaining_minutes, closes_first: true, waiting_for: ['Hall'], waiting_unreachable } }), route));
        }
      }
      for (const unfinished_for of [['Bathroom'], ['Hall'], ['Hall', 'Kitchen']]) {
        collect(airHeadline(advice({ state, close_reason: 'long', airing: { elapsed_minutes: 14, planned_minutes: 7, unfinished: false, unfinished_for } }), route));
      }
      for (const effect of ['moistens', 'neutral', null]) collect(airHeadline(advice({ state, effect }), route));
      sources.add(airBadge(advice({ state, airing: { elapsed_minutes: 7, cooling: true } }), NOW).label);
      sources.add(airBadge(advice({ state, reason: 'cooling', minutes: null, outdoor_temperature: null }), NOW).label);
    }
    for (const close_reason of ['cooled', 'heat', 'not_cooler', 'long', 'limit', 'humid']) {
      collect(airHeadline(advice({ state, close_reason }), window));
      collect(airHeadline(advice({ state, close_reason, close_from: { room_name: 'Hall', cooled: 1 } }), window));
    }
  }
  // The help under Aired through, in each of its forms.
  const found = (hasWindow, via, source) => ({ hasWindow, via, doorsAway: via.length ? 1 : 0, source, missing: !hasWindow && !via.length });
  const helps = new Set();
  for (const blank of [found(false, ['hall'], 'plan'), found(false, [], 'setting'), found(true, [], 'assumed'), found(true, [], 'plan')]) {
    for (const phrase of [
      airViaHelp(blank, blank, [], ['Hall']),
      airViaHelp(blank, blank, [], ['Hall'], true),
      airViaHelp(found(false, ['living'], 'setting'), blank, ['living'], ['Hall']),
    ]) {
      collect(phrase);
      helps.add(phrase[0]);
    }
  }
  assert.equal(helps.size, 8);
  for (const percent of [40, 98]) collect(airReplacedLabel(percent));
  collect(airReplacedLabel(40, false, 'co2', false, true));
  collect(airReplacedLabel(40, true));
  for (const percent of [40, 98]) collect(airReplacedLabel(percent, false, 'time'));
  sources.add(airBadge(advice({ snoozed_until: '2026-01-10T13:00:00Z' }), NOW).label);
  collect(airHeadline(advice({ state: 'unknown', available: false }), window, false));
  for (const admin of [true, false]) {
    for (const readings of [{}, { humidity: null, co2: null }, { temperature: null, co2: null }, { temperature: null, humidity: null, co2: null }]) {
      const missing = advice({ state: 'unknown', available: false, ...readings });
      collect(airHeadline(missing, window, admin));
      collect(airDiagnosis(missing, window, admin)?.text);
      sources.add(airBadge(missing, NOW).label);
    }
  }
  for (const admin of [true, false]) {
    for (const readings of [{ available: true }, { humidity: null }, { temperature: null, humidity: null, co2: null, state: 'unknown' }]) {
      const standing = advice({ state: 'ok', recommended: false, available: false, co2: 640, co2_estimated: true, co2_standing: true, ...readings });
      collect(airHeadline(standing, window, admin));
      collect(airDiagnosis(standing, window, admin)?.text);
      collect(airStanding(standing, admin));
      collect(airWindowOwn({ ...standing, shared: plan() }, window));
      sources.add(airBadge(standing, NOW).label);
    }
    collect(airStanding(advice({ co2_estimated: true, co2_standing: true }), admin));
    // A CO2 sensor of the room that is quiet, with its last reading or an estimate since.
    for (const last of [true, false]) {
      collect(airStanding(advice({ co2_estimated: true, co2_standing: true, co2_sensor_silent: true, co2_last_reading: last }), admin));
    }
  }
  // What a room that asks for nothing is judged on: both, its humidity or its CO2.
  for (const readings of [{}, { co2: null }, { humidity: null }]) {
    const fine = advice({ state: 'ok', recommended: false, reason: null, minutes: null, ...readings });
    sources.add(airBadge(fine, NOW).label);
    collect(airHeadline(fine, window));
    collect(airWindowOwn({ ...fine, shared: plan() }, window));
  }
  for (const reason of ['co2', 'humidity', 'mould', 'cooling']) {
    collect(airReason(advice({ reason })));
    collect(airReason(advice({ reason, day_hours: 8 })));
    collect(airReason(advice({ reason, co2_estimated: true })));
    collect(airReason(advice({ reason, co2_estimated: true, co2_held: true })));
    collect(airReason(advice({ reason, co2_estimated: true, co2_standing: true })));
    collect(airReason(advice({ reason, outdoor_temperature: null })));
  }
  for (const effect of ['dries', 'neutral', 'moistens']) {
    collect(airEffect(advice({ effect })));
    collect(airEffect(advice({ effect, humidity_after: null })));
    collect(airEffect(advice({ effect, outdoor_humidity_assumed: true })));
    collect(airEffect(advice({ effect, state: 'ok' })));
    collect(airEffect(advice({ effect, state: 'ok', outdoor_humidity_assumed: true })));
    collect(airEffect(advice({ effect, state: 'airing', airing: { elapsed_minutes: 3 } })));
  }
  for (const limited_by of ['temperature', 'dry_air']) collect(airLimit(advice({ limited_by }), 2));
  collect(airMouldNote(advice({ state: 'ok', mould_level: 'high' })));
  collect(airMoment('2026-01-10T11:59:40Z', NOW));
  collect(airLimit(advice({ state: 'air_briefly', effect: 'moistens' }), 2));
  collect(airLimit(advice({ state: 'air_briefly', outdoor_temperature: 30, temperature: 26 }), 2));
  collect(airLimit(advice({ limited_by: 'temperature' }), 1));
  for (const maxDrop of [1, 2]) {
    collect(airLimit(advice({ minutes: 18, shared: plan({ minutes: 6, limited_by: 'temperature', limit_room: 'Bedroom', cut: true }) }), maxDrop));
  }
  for (const rooms of [['Bathroom'], ['Bathroom', 'Hall']]) {
    for (const rooms_cool of [false, true]) collect(airShared(advice({ shared: plan({ rooms, rooms_cool }) }), window));
    collect(airShared(advice({ shared: plan({ rooms, rooms_cool: true, cool_to: 24 }) }), window));
  }
  sources.add(airBadge(advice({ state: 'close_window', close_reason: 'limit' }), NOW).label);
  for (const state of ['ok', 'unknown', 'keep_closed', 'wait']) {
    for (const route_windows of [1, 2]) {
      for (const shared of [plan(), plan({ minutes: 1 }), plan({ minutes: null }), plan({ minutes: null, cooling: true, rooms_cool: true })]) {
        const needed = advice({ state, recommended: false, shared });
        collect(airWindowNeeded(needed, { ...window, route_windows }));
        collect(airWindowOwn(needed, { ...window, route_windows }));
        collect(airWindowOwn(advice({ state, recommended: false, shared, outdoor_temperature: 20, temperature: 22, outdoor_humidity_assumed: true }), { ...window, route_windows }));
        collect(airShared(needed, window));
        sources.add(airBadge(needed, NOW, window).label);
      }
    }
  }
  for (const key of ['maximum']) collect(airHeadline(advice({ state: 'close_window', recommended: false, close_reason: 'limit', airing: { started: '2026-01-10T11:50:00Z', source: 'window', elapsed_minutes: 30, planned_minutes: 30, limited_by: key } }), window, true));
  for (const iso of ['2026-01-10T12:25:00Z', '2026-01-10T13:00:00Z', '2026-01-10T15:00:00Z', '2026-01-11T13:00:00Z', '2026-01-13T12:00:00Z']) collect(airMoment(iso, NOW));

  assert.ok(sources.size >= 30);
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const source of sources) {
      assert.ok(PANEL_TRANSLATIONS[language][source], `${language}: ${source}`);
    }
  }
  assert.equal(panelText({ language: 'nl' }, 'Open a window for about {minutes} minutes.', { minutes: 6 }), 'Zet een raam ongeveer 6 minuten open.');
});

test('every text of the air advice section is translated in every language', () => {
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  // Every literal handed to this._t, also inside a ternary.
  const texts = new Set();
  for (const [, call] of source.matchAll(/this\._t\(([^)]*?)(?:,\s*\{|\))/g)) {
    // Skip what is only compared, such as mould_level === 'high'.
    for (const [, compared, text] of call.matchAll(/((?:[=!]==\s*)?)'((?:[^'\\]|\\.)*)'/g)) {
      if (!compared) texts.add(text.replace(/\\'/g, "'"));
    }
  }
  assert.ok(texts.size >= 80, `only ${texts.size} texts found`);
  for (const language of ['nl', 'de', 'fr', 'es']) {
    const missing = [...texts].filter(text => !PANEL_TRANSLATIONS[language][text]);
    assert.deepEqual(missing, [], language);
  }
});

test('a room that warms up after a cut short airing says when to air again', () => {
  const warming = advice({ state: 'warming_up', warm_up_minutes: 12 });
  assert.deepEqual(airBadge(warming, NOW), { label: 'Warming up after airing', tone: 'info' });
  assert.deepEqual(airHeadline(warming, window), ['The room is warming up after airing. Air again in about {minutes} minutes.', { minutes: 12 }]);
  assert.deepEqual(airHeadline(advice({ state: 'warming_up', warm_up_minutes: 1 }), window), ['The room is warming up after airing. Air again in about 1 minute.']);
  // Why it still needs air is said too.
  assert.deepEqual(airReason(warming), ['CO2 is {value} ppm.', { value: 1320 }]);
});

test('a room behind a window that warms up waits for that room, by name', () => {
  const route = { has_window: false, via_names: ['Kitchen', 'Hall'] };
  const waiting = advice({ state: 'warming_up', warm_up_minutes: 9, warm_up_via: true, warm_up_rooms: ['Kitchen'] });
  // Only the room that warms up is named, and the room itself is not called warm or cold.
  assert.deepEqual(airBadge(waiting, NOW), { label: 'Wait before airing', tone: 'info' });
  assert.deepEqual(airHeadline(waiting, route), ['Wait for {rooms} to warm up after airing. Air this room in about {minutes} minutes.', { rooms: ['Kitchen'], minutes: 9 }]);
  assert.deepEqual(airHeadline({ ...waiting, warm_up_minutes: 1 }, route), ['Wait for {rooms} to warm up after airing. Air this room in about 1 minute.', { rooms: ['Kitchen'] }]);
  // Its own warm-up after its own airing keeps the usual words.
  assert.deepEqual(airHeadline(advice({ state: 'warming_up', warm_up_minutes: 9 }), route), ['The room is warming up after airing. Air again in about {minutes} minutes.', { minutes: 9 }]);
});

test('a room whose window stays open for another room gives no humidity for its own time', () => {
  const own = { effect: 'dries', minutes: 1, humidity_after: 66 };
  assert.deepEqual(airEffect(advice(own)), ['The outdoor air is drier: after this airing the humidity is about {value}% once the room is warm again.', { value: 66 }]);
  assert.deepEqual(airEffect(advice({ ...own, shared: plan({ minutes: 6 }) })), ['The outdoor air is drier, so airing dries this room.']);
  // The same time as its own: the number holds.
  assert.equal(airEffect(advice({ ...own, shared: plan({ minutes: 1 }) }))[1].value, 66);
});

test('rooms that share a window say the time of its one message', () => {
  const behind = { has_window: false, via_names: ['Bedroom'], route_windows: 1, route_doors: 1 };
  assert.deepEqual(airHeadline(advice({ minutes: 4, shared: plan({ minutes: 9, rooms: ['Bedroom'] }) }), behind), ['Open a window in {rooms} for about {minutes} minutes and keep the door open.', { rooms: ['Bedroom'], minutes: 9 }]);
  assert.deepEqual(airHeadline(advice({ minutes: 9 }), window), ['Open a window for about {minutes} minutes.', { minutes: 9 }]);
  // A brief airing kept open longer for the room behind it is no brief airing.
  const brief = advice({ state: 'air_briefly', limited_by: 'dry_air', minutes: 2, shared: plan({ minutes: 9 }) });
  assert.deepEqual(airBadge(brief, NOW), { label: 'Air now', tone: 'urgent' });
  assert.equal(airLimit(brief, 2), null);
  assert.deepEqual(airBadge({ ...brief, shared: null }, NOW), { label: 'Air briefly', tone: 'warn' });
  // A plan without a time of its own keeps the room's time.
  assert.deepEqual(airBadge({ ...brief, shared: plan({ minutes: null }) }, NOW), { label: 'Air briefly', tone: 'warn' });
  // The share of fresh air measured by CO2 is not called estimated.
  assert.deepEqual(airReplacedLabel(52, true, 'co2'), ['About {percent}% of the air is replaced.', { percent: 52 }]);
});

test('the card of a window room asks to keep the doors of the rooms behind it open', () => {
  const asked = advice({ minutes: 5, shared: plan({ minutes: 9 }) });
  assert.deepEqual(airShared(asked, window), ['Keep the door to {rooms} open too, so it is aired as well.', { rooms: ['Bathroom'] }]);
  assert.deepEqual(airShared(advice({ shared: plan({ rooms: ['Bathroom', 'Hall'] }) }), window), ['Keep the doors to {rooms} open too, so they are aired as well.', { rooms: ['Bathroom', 'Hall'] }]);
  // The room behind it cools down: the window stays open while it is cooler outside.
  const cool = advice({ minutes: 5, shared: plan({ minutes: null, cooling: true, rooms_cool: true }) });
  assert.deepEqual(airShared(cool, window), ['Keep the door to {rooms} open too, so it cools down as well.', { rooms: ['Bathroom'] }]);
  assert.deepEqual(airShared(advice({ shared: plan({ rooms: ['Bathroom', 'Hall'], rooms_cool: true }) }), window), ['Keep the doors to {rooms} open too, so they cool down as well.', { rooms: ['Bathroom', 'Hall'] }]);
  assert.deepEqual(airHeadline(cool, window), ['Open a window for as long as it stays cooler outside.']);
  assert.deepEqual(airBadge({ ...cool, state: 'air_briefly' }, NOW), { label: 'Air now', tone: 'urgent' });
  // The room behind says where to open: its headline names the window room
  // already. Another room aired through the same window gets the door line.
  const behind = { has_window: false, via_names: ['Bedroom'], route_windows: 1, route_doors: 1 };
  assert.equal(airShared(advice({ shared: plan({ rooms: [] }) }), behind), null);
  assert.deepEqual(airShared(advice({ shared: plan({ rooms: ['Toilet'] }) }), behind), ['Keep the door to {rooms} open too, so it is aired as well.', { rooms: ['Toilet'] }]);
  // Fine itself while the rooms behind it ask: the same line, with its Window needed headline.
  assert.deepEqual(airShared(advice({ state: 'ok', recommended: false, shared: plan() }), window), ['Keep the door to {rooms} open too, so it is aired as well.', { rooms: ['Bathroom'] }]);
  // Nothing asked for: no line.
  assert.equal(airShared(advice({ state: 'ok', recommended: false, shared: plan({ asked: [] }) }), window), null);
  assert.equal(airShared(advice({ minutes: 5 }), window), null);
});

test('the door line of rooms that cool down says until when, as the message of the request does', () => {
  const cools = extra => plan({ minutes: null, cooling: true, rooms_cool: true, cool_to: 24, ...extra });
  const one = ['Keep the door to {rooms} open too, until it is down to {target} there.', { rooms: ['Bathroom'], target: '24\u00a0°C' }];
  const many = ['Keep the doors to {rooms} open too, until it is down to {target} there.', { rooms: ['Bathroom', 'Hall'], target: '24\u00a0°C' }];
  // A window room that asks for its own air, and one that is fine itself.
  const asking = advice({ reason: 'co2', minutes: 7, shared: cools() });
  assert.deepEqual(airShared(asking, window), one);
  assert.deepEqual(airShared(advice({ shared: cools({ rooms: ['Bathroom', 'Hall'] }) }), window), many);
  assert.deepEqual(airShared(advice({ state: 'ok', recommended: false, shared: cools({ asked: ['bathroom'] }) }), window), one);
  // A room without a window, next to one that cools down through the same window.
  const behind = { has_window: false, via_names: ['Bedroom'], route_windows: 1, route_doors: 1 };
  assert.deepEqual(airShared(advice({ shared: cools() }), behind), one);
  // A limit in tenths is said in tenths, in the notation of the language.
  const comma = (value, digits) => value.toFixed(digits).replace('.', ',');
  assert.equal(airShared(advice({ shared: cools({ cool_to: 24.5 }) }), window, comma)[1].target, '24,5\u00a0°C');
  // Without the temperature the line stays as it was, and rooms that are
  // aired for their air are not said to cool down.
  assert.deepEqual(airShared(advice({ shared: cools({ cool_to: null }) }), window), ['Keep the door to {rooms} open too, so it cools down as well.', { rooms: ['Bathroom'] }]);
  assert.deepEqual(airShared(advice({ shared: cools({ cool_to: undefined, rooms: ['Bathroom', 'Hall'] }) }), window), ['Keep the doors to {rooms} open too, so they cool down as well.', { rooms: ['Bathroom', 'Hall'] }]);
  assert.deepEqual(airShared(advice({ shared: cools({ rooms_cool: false }) }), window), ['Keep the door to {rooms} open too, so it is aired as well.', { rooms: ['Bathroom'] }]);
  // In every language the door part of the line it replaces, then until
  // when in the words of the message: nothing of it depends on how many rooms.
  for (const language of ['nl', 'de', 'fr', 'es']) {
    const table = PANEL_TRANSLATIONS[language];
    const [door, until] = table[one[0]].split(', ');
    const [doors, untilMany] = table[many[0]].split(', ');
    assert.ok(table['Keep the door to {rooms} open too, so it cools down as well.'].startsWith(door), `${language}: ${door}`);
    assert.ok(table['Keep the doors to {rooms} open too, so they cool down as well.'].startsWith(doors), `${language}: ${doors}`);
    assert.notEqual(door, doors, language);
    assert.equal(until, untilMany, language);
    assert.ok(until.includes('{target}') && until.endsWith('.') && door.includes('{rooms}'), `${language}: ${until}`);
  }
  const there = { nl: 'tot het daar is afgekoeld naar {target}.', de: 'bis es dort auf {target} abgekühlt ist.', fr: "jusqu'à ce que la température y soit redescendue à {target}.", es: 'hasta que la temperatura allí baje a {target}.' };
  for (const [language, until] of Object.entries(there)) assert.equal(PANEL_TRANSLATIONS[language][one[0]].split(', ')[1], until);
  // The card writes the number the way the language does.
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.ok(source.includes('const shared = this._p(airShared(advice, room.plan, this._number));'));
});

test('a room that asks for another reason and cools down as well says how warm it is', () => {
  const stuffy = advice({ reason: 'co2', co2: 1700, minutes: null, temperature: 28, outdoor_temperature: 18.2, cool_to: 24 });
  // Next to its reason, in the words of a room that asks to cool down.
  assert.deepEqual(airReason(stuffy), ['CO2 is {value} ppm.', { value: 1700 }]);
  assert.deepEqual(airWarmToo(stuffy), airReason({ ...stuffy, reason: 'cooling' }));
  assert.deepEqual(airWarmToo(stuffy), ['It is {indoor} °C inside and {outdoor} °C outside.', { indoor: '28.0', outdoor: '18.2' }]);
  const comma = (value, digits) => value.toFixed(digits).replace('.', ',');
  assert.deepEqual(airWarmToo(stuffy, comma)[1], { indoor: '28,0', outdoor: '18,2' });
  assert.deepEqual(airWarmToo({ ...stuffy, reason: 'humidity', state: 'air_briefly' })[1], { indoor: '28.0', outdoor: '18.2' });
  assert.deepEqual(airWarmToo({ ...stuffy, outdoor_temperature: null }), ['It is {indoor} °C inside. The outdoor temperature is unknown.', { indoor: '28.0' }]);
  // Not twice on a room whose reason is the warmth, not on a room that does
  // not cool down, and not once the window is open: its airing line says it.
  assert.equal(airWarmToo({ ...stuffy, reason: 'cooling' }), null);
  assert.equal(airWarmToo({ ...stuffy, cool_to: null }), null);
  assert.equal(airWarmToo({ ...stuffy, cool_to: undefined }), null);
  assert.equal(airWarmToo({ ...stuffy, reason: null }), null);
  assert.equal(airWarmToo({ ...stuffy, temperature: null }), null);
  for (const state of ['airing', 'ok', 'wait', 'keep_closed', 'aired_enough', 'close_window', 'warming_up']) assert.equal(airWarmToo({ ...stuffy, state }), null, state);
  assert.equal(airWarmToo(null), null);
  // The card says it in the line of the reason, after it, in the numbers of the language.
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.ok(source.includes("const reason = [airReason(advice, this._number), airWarmToo(advice, this._number)].map(phrase => this._p(phrase)).filter(Boolean).join(' ');"));
  assert.ok(source.includes('${reason ? html`<p class="why">${reason}</p>` : nothing}'));
});

test('a shared window kept short says for which room', () => {
  // The bathroom needs 18 minutes, the bedroom may only be aired 6 before it cools too far.
  const behind = advice({ minutes: 18, shared: plan({ minutes: 6, limited_by: 'temperature', limit_room: 'Bedroom', cut: true, rooms: ['Bedroom'] }) });
  assert.deepEqual(airLimit(behind, 2), ['Kept short so {room} does not cool down more than {degrees} degrees.', { room: 'Bedroom', degrees: '2' }]);
  assert.deepEqual(airLimit(behind, 1), ['Kept short so {room} does not cool down more than 1 degree.', { room: 'Bedroom' }]);
  // The window room itself: its own words, also when the plan raised its own time.
  const own = advice({ minutes: 5, shared: plan({ minutes: 6, limited_by: 'temperature', cut: true }) });
  assert.deepEqual(airLimit(own, 2), ['Kept short so the room does not cool down more than {degrees} degrees.', { degrees: '2' }]);
  // Kept open longer, not cut: no reason to give.
  assert.equal(airLimit(advice({ minutes: 5, shared: plan({ minutes: 9 }) }), 2), null);
  // Cut by the longest airing: no warmth to keep in.
  assert.equal(airLimit(advice({ minutes: 18, shared: plan({ minutes: 12, limited_by: 'maximum', cut: true }) }), 2), null);
});

test('room names are joined as the language does', () => {
  assert.equal(airList(['Bedroom'], 'en'), 'Bedroom');
  assert.equal(airList(['Kitchen', 'Hall'], 'en'), 'Kitchen and Hall');
  // British English, as the phone messages and the help lines: no comma before "and".
  assert.equal(airList(['Utility room', 'Guest toilet', 'Guest room'], 'en'), 'Utility room, Guest toilet and Guest room');
  assert.equal(airList(['Utility room', 'Guest toilet', 'Guest room'], 'en-US'), 'Utility room, Guest toilet and Guest room');
  assert.equal(airList(['Keuken', 'Hal', 'Zolder'], 'nl'), 'Keuken, Hal en Zolder');
  assert.equal(airList(['Küche', 'Flur'], 'de'), 'Küche und Flur');
  assert.equal(airList(['Cuisine', 'Entrée'], 'fr'), 'Cuisine et Entrée');
  assert.equal(airList(['Cocina', 'Pasillo'], 'es'), 'Cocina y Pasillo');
});

test('cooling through another room asks to keep every door on the way open', () => {
  const cool = advice({ reason: 'cooling', minutes: null, outdoor_temperature: 18, temperature: 26 });
  const later = advice({ reason: 'cooling', minutes: null, outdoor_temperature: null, temperature: 26 });
  const one = { has_window: false, via_names: ['Hall'], route_windows: 1, route_doors: 1 };
  const twoDoors = { has_window: false, via_names: ['Hall'], route_windows: 1, route_doors: 2 };
  const twoRooms = { has_window: false, via_names: ['Hall', 'Kitchen'], route_windows: 2, route_doors: 1 };
  assert.equal(airHeadline(cool, one)[0], 'Open a window in {rooms} and keep the door open for as long as it stays cooler outside.');
  assert.equal(airHeadline(cool, twoDoors)[0], 'Open a window in {rooms} and keep the doors open for as long as it stays cooler outside.');
  assert.equal(airHeadline(cool, twoRooms)[0], 'Open the windows in {rooms} and keep the doors open for as long as it stays cooler outside.');
  assert.equal(airHeadline(later, twoDoors)[0], 'Open a window in {rooms} and keep the doors open once it is cooler outside than inside.');
  assert.equal(airHeadline(later, one)[0], 'Open a window in {rooms} and keep the door open once it is cooler outside than inside.');
});

test('a room that asks to cool down says to what temperature before the window opens', () => {
  const window = { has_window: true, via_names: [] };
  const cool = advice({ reason: 'cooling', minutes: null, outdoor_temperature: 18, temperature: 26, cool_to: 24 });
  // As its message does and as the card does once the window is open: the unit stays with its number.
  assert.deepEqual(airHeadline(cool, window), ['Open a window for as long as it stays cooler outside, until the room is down to {target}.', { target: '24\u00a0°C' }]);
  assert.deepEqual(airHeadline(cool, { ...window, route_windows: 2 }), ['Open the windows for as long as it stays cooler outside, until the room is down to {target}.', { target: '24\u00a0°C' }]);
  // Warmer outside than what the room goes down to, and still cooler than
  // inside: the window helps and the room does not get to 24. The sentence
  // holds because it says both ends, as the line of an open window does.
  const mild = { ...cool, temperature: 28, outdoor_temperature: 25 };
  assert.deepEqual(airHeadline(mild, window), airHeadline(cool, window));
  assert.ok(airHeadline(mild, window)[0].includes('for as long as it stays cooler outside, until'));
  assert.deepEqual(airReason(mild), ['It is {indoor} °C inside and {outdoor} °C outside.', { indoor: '28.0', outdoor: '25.0' }]);
  // A limit in tenths is said in tenths, in the notation of the language.
  const comma = (value, digits) => value.toFixed(digits).replace('.', ',');
  assert.equal(airHeadline({ ...cool, cool_to: 24.5 }, window, true, true, comma)[1].target, '24,5\u00a0°C');
  // Stuffy and warm at once: the CO2 is the reason it names, and it cools down as well.
  const stuffy = { ...cool, reason: 'co2', co2: 1700 };
  assert.equal(airHeadline(stuffy, window)[0], 'Open a window for as long as it stays cooler outside, until the room is down to {target}.');
  assert.deepEqual(airReason(stuffy), ['CO2 is {value} ppm.', { value: 1700 }]);
  // Through another room it is this room that cools down, whichever window opens.
  const one = { has_window: false, via_names: ['Hall'], route_windows: 1, route_doors: 1 };
  const via = {
    'one,one': one,
    'one,many': { ...one, route_doors: 2 },
    'many,one': { ...one, route_windows: 2 },
    'many,many': { ...one, via_names: ['Hall', 'Kitchen'], route_windows: 2 },
  };
  const said = {
    'one,one': 'Open a window in {rooms} and keep the door open for as long as it stays cooler outside, until this room is down to {target}.',
    'one,many': 'Open a window in {rooms} and keep the doors open for as long as it stays cooler outside, until this room is down to {target}.',
    'many,one': 'Open the windows in {rooms} and keep the door open for as long as it stays cooler outside, until this room is down to {target}.',
    'many,many': 'Open the windows in {rooms} and keep the doors open for as long as it stays cooler outside, until this room is down to {target}.',
  };
  // In every language the sentence without the temperature, followed by
  // the words the card uses for it once the window is open.
  const open = 'Window open for 1 minute. Keep it open while it stays cooler outside, until the room is down to {target}.';
  const thisRoom = { nl: ['de kamer', 'deze kamer'], de: ['der Raum', 'dieser Raum'], fr: ['la pièce', 'cette pièce'], es: ['la habitación', 'esta habitación'] };
  const translated = (language, key, clause) => {
    const text = PANEL_TRANSLATIONS[language][key];
    const plain = PANEL_TRANSLATIONS[language][key.replace(/, until (the|this) room is down to \{target\}\.$/, '.')];
    assert.equal(text, `${plain.slice(0, -1)}, ${clause}`, `${language}: ${key}`);
  };
  for (const language of ['nl', 'de', 'fr', 'es']) {
    const clause = PANEL_TRANSLATIONS[language][open].split(', ').pop();
    assert.ok(clause.includes('{target}') && clause.includes(thisRoom[language][0]), `${language}: ${clause}`);
    translated(language, 'Open a window for as long as it stays cooler outside, until the room is down to {target}.', clause);
    translated(language, 'Open the windows for as long as it stays cooler outside, until the room is down to {target}.', clause);
    // Through another room "the room" could be either: it says this room.
    for (const key of Object.values(said)) translated(language, key, clause.replace(...thisRoom[language]));
  }
  for (const [kind, route] of Object.entries(via)) {
    assert.deepEqual(airHeadline(cool, route), [said[kind], { rooms: route.via_names, target: '24\u00a0°C' }], kind);
  }
  // Not this room that cools down: a window shared with one that does, or
  // nothing known about outside. The sentence stays as it was.
  assert.deepEqual(airHeadline({ ...cool, cool_to: null }, window), ['Open a window for as long as it stays cooler outside.']);
  assert.deepEqual(airHeadline({ ...cool, cool_to: undefined }, one), ['Open a window in {rooms} and keep the door open for as long as it stays cooler outside.', { rooms: ['Hall'] }]);
  assert.deepEqual(airHeadline({ ...cool, outdoor_temperature: null }, window), ['Open a window once it is cooler outside than inside.']);
  assert.deepEqual(airHeadline({ ...cool, outdoor_temperature: null }, one), ['Open a window in {rooms} and keep the door open once it is cooler outside than inside.', { rooms: ['Hall'] }]);
  // A room with a time says its time, whatever it would cool down to.
  assert.deepEqual(airHeadline({ ...cool, minutes: 6 }, window), ['Open a window for about {minutes} minutes.', { minutes: 6 }]);
});

test('an airing ended by the clock is not called aired enough', () => {
  const ended = advice({ state: 'aired_enough', airing: { elapsed_minutes: 7, planned_minutes: 6, unmeasured: true } });
  assert.deepEqual(airBadge(ended, NOW), { label: 'Airing time is over', tone: 'info' });
  assert.equal(airHeadline(ended, window)[0], 'The planned airing time is over. You can close the window.');
  assert.deepEqual(airReplacedLabel(52, true), ['About {percent}% of the air is replaced, estimated from the time because a sensor stopped reporting.', { percent: 52 }]);
});

test('within one state red comes first, then amber', () => {
  const cooled = airUrgency(advice({ state: 'close_window', close_reason: 'cooled' }), NOW);
  const routine = airUrgency(advice({ state: 'close_window', close_reason: 'limit' }), NOW);
  assert.ok(cooled < routine);
  const check = airUrgency(advice({ state: 'aired_enough', airing: { elapsed_minutes: 40, cooling: true, cool_unknown: true } }), NOW);
  const enough = airUrgency(advice({ state: 'aired_enough', airing: { elapsed_minutes: 9 } }), NOW);
  assert.ok(check < enough);
  // Still behind every Close the window, and before Air now.
  assert.ok(routine < check);
  assert.ok(enough < airUrgency(advice({ state: 'air', recommended: true, minutes: 6 }), NOW));
});

test('cooling whose temperature went quiet asks to check the window', () => {
  // Nothing tells any more when the room is cool enough: no "cool enough".
  const quiet = advice({ state: 'aired_enough', airing: { elapsed_minutes: 40, cooling: true, unmeasured: true, open_ended: true, cool_unknown: true } });
  assert.deepEqual(airBadge(quiet, NOW), { label: 'Check the window', tone: 'warn' });
  assert.equal(airHeadline(quiet, window)[0], 'The temperature is unknown now. Close the window once the room feels cool enough.');
  const through = { has_window: false, via_names: ['Hall'], route_windows: 2, route_doors: 1 };
  assert.deepEqual(airHeadline(quiet, through), ['The temperature is unknown now. Close the windows in {rooms} once this room feels cool enough.', { rooms: ['Hall'] }]);
  // Stuffy when the window opened: the CO2 decides, and it says so.
  const fresh = advice({ state: 'airing', airing: { elapsed_minutes: 12, cooling: true, cool_unknown: true } });
  assert.deepEqual(airHeadline(fresh, window), ['Window open for {elapsed} minutes. The temperature is unknown now, so the CO2 decides when it is done.', { elapsed: 12 }]);
  // Held for another room: what is known here is that nothing is known.
  const held = advice({ state: 'airing', airing: { elapsed_minutes: 30, cooling: true, cool_unknown: true, waiting_for: ['Bathroom'] } });
  assert.deepEqual(airHeadline(held, window), ['The temperature here is unknown now. Keep the window open a little longer for {rooms}.', { rooms: ['Bathroom'] }]);
});

test('an airing to cool down follows the outdoor temperature', () => {
  const cooling = { elapsed_minutes: 40, cooling: true };
  const through = { has_window: false, via_names: ['Hall'], route_windows: 2, route_doors: 1 };
  // As warm outside as inside is not yet warmer, so the card does not say warmer.
  const closed = advice({ state: 'close_window', close_reason: 'not_cooler', airing: cooling });
  assert.deepEqual(airBadge(closed, NOW), { label: 'Close the window', tone: 'urgent' });
  assert.deepEqual(airHeadline(closed, window), ['It is no longer cooler outside than inside. Close the window before the heat comes in.']);
  assert.deepEqual(airHeadline(closed, through), ['It is no longer cooler outside than inside. Close the windows in {rooms} before the heat comes in.', { rooms: ['Hall'] }]);
  // It is about this room alone, so no other room is named with it.
  assert.deepEqual(
    airHeadline(advice({ state: 'close_window', close_reason: 'not_cooler', airing: cooling, close_from: { room_name: 'Bathroom', cooled: null } }), window),
    ['It is no longer cooler outside than inside. Close the window before the heat comes in.'],
  );
  // Warmer outside is the heat, for an airing to cool down as for one for
  // fresh air, and for every room at a shared window.
  const warmer = advice({ state: 'close_window', close_reason: 'heat', airing: cooling });
  assert.deepEqual(airHeadline(warmer, window), ['It is warmer outside than inside now. Close the window to keep the heat out.']);
  const fresh = advice({ state: 'close_window', close_reason: 'heat', airing: { elapsed_minutes: 9 } });
  assert.deepEqual(airHeadline(fresh, window), ['It is warmer outside than inside now. Close the window to keep the heat out.']);
  // Closed for the heat in another room: the card names that room, as this
  // room's own temperature may well be above the outdoor one.
  const shared = advice({ state: 'close_window', temperature: 27.6, outdoor_temperature: 27.1, close_reason: 'heat', airing: { elapsed_minutes: 9 }, close_from: { room_name: 'Bathroom', cooled: null } });
  assert.deepEqual(airHeadline(shared, window), ['It is warmer outside than in {other} now. Close the window to keep the heat out.', { other: 'Bathroom' }]);
  assert.deepEqual(airHeadline(shared, { ...window, route_windows: 2 }), ['It is warmer outside than in {other} now. Close the windows to keep the heat out.', { other: 'Bathroom' }]);
  assert.deepEqual(airHeadline(shared, { has_window: false, via_names: ['Hall'], route_windows: 1, route_doors: 1 }), ['It is warmer outside than in {other} now. Close the window in {rooms} to keep the heat out.', { rooms: ['Hall'], other: 'Bathroom' }]);
  assert.deepEqual(airHeadline(shared, through), ['It is warmer outside than in {other} now. Close the windows in {rooms} to keep the heat out.', { rooms: ['Hall'], other: 'Bathroom' }]);
  // Warmer outside than in a room behind the window, while the room at the
  // window still cools through it: done here, and the window stays open.
  // The card says why it stays open: the window still cools the room at it.
  // Another room behind that window may wait for it too, and is not named.
  const behind = advice({ state: 'airing', temperature: 26, outdoor_temperature: 27, airing: { elapsed_minutes: 32, planned_minutes: 30, timed: true, warmer_outside: true, waiting_for: ['Bedroom', 'Study'], still_cools: ['Bedroom'] } });
  assert.deepEqual(airBadge(behind, NOW), { label: 'Airing', tone: 'active' });
  assert.deepEqual(airHeadline(behind, through), ['It is warmer outside than in this room now, but the window still cools {rooms}. Keep it open while it does.', { rooms: ['Bedroom'] }]);
  // An integration that does not name them yet: the rooms it waits for.
  const unnamed = advice({ ...behind, airing: { ...behind.airing, still_cools: undefined } });
  assert.deepEqual(airHeadline(unnamed, through)[1], { rooms: ['Bedroom', 'Study'] });
  for (const language of ['nl', 'de', 'fr', 'es']) assert.ok(PANEL_TRANSLATIONS[language][airHeadline(behind, through)[0]], language);
  // As warm outside as in this room lets no heat in: the window stays open
  // for a room that still needs air, and the card says what is known here.
  const keeps = advice({ state: 'airing', temperature: 27, airing: { ...cooling, not_cooler: true, waiting_for: ['Bathroom'] } });
  assert.deepEqual(airBadge(keeps, NOW), { label: 'Airing', tone: 'active' });
  assert.deepEqual(airHeadline(keeps, window), ['This room will not get any cooler now. Keep the window open a little longer for {rooms}.', { rooms: ['Bathroom'] }]);

  // The outdoor temperature it counted on went: the window is to check, and
  // the sentence is about the outdoor air, as the room's own is still known.
  const blind = advice({ state: 'aired_enough', temperature: 27, airing: { ...cooling, cool_unknown: true, outdoor_unknown: true } });
  assert.deepEqual(airBadge(blind, NOW), { label: 'Check the window', tone: 'warn' });
  assert.deepEqual(airHeadline(blind, window), ['The outdoor temperature is unknown. Close the window once the air coming in no longer feels cooler.']);
  assert.deepEqual(airHeadline(blind, through), ['The outdoor temperature is unknown. Close the windows in {rooms} once the air coming in no longer feels cooler.', { rooms: ['Hall'] }]);
  assert.equal(airCoolBlind(blind, window), null);
  // Held open for another room: nothing is said about the temperature here.
  const held = advice({ state: 'airing', temperature: 27, airing: { ...cooling, cool_unknown: true, outdoor_unknown: true, waiting_for: ['Bathroom'] } });
  assert.deepEqual(airHeadline(held, window), ['The outdoor temperature is unknown. Keep the window open a little longer for {rooms}.', { rooms: ['Bathroom'] }]);
  assert.equal(airCoolBlind(held, window), null);

  // While it cools, the card says both things that end the airing: the
  // outdoor air stops being cooler, or the room is down to the temperature
  // it cools to, which the reading on the card can be held against.
  const going = (elapsed_minutes, cool_to = 24, outdoor_temperature = 19.5) => advice({ state: 'airing', temperature: 27, outdoor_temperature, airing: { elapsed_minutes, cooling: true, cool_to } });
  assert.deepEqual(airHeadline(going(0.4), window), ['The window was just opened. Keep it open while it stays cooler outside, until the room is down to {target}.', { target: '24\u00a0°C' }]);
  assert.deepEqual(airHeadline(going(1), window), ['Window open for 1 minute. Keep it open while it stays cooler outside, until the room is down to {target}.', { target: '24\u00a0°C' }]);
  assert.deepEqual(airHeadline(going(12), window), ['Window open for {elapsed} minutes. Keep it open while it stays cooler outside, until the room is down to {target}.', { elapsed: 12, target: '24\u00a0°C' }]);
  // With more than that temperature outside the room cannot get down to it
  // by airing: the sentence is the same, and its first half is what ends it.
  const warm = airHeadline(going(12, 24, 27.2), window);
  assert.deepEqual(warm, airHeadline(going(12), window));
  assert.match(warm[0], /while it stays cooler outside, until the room is down to \{target\}\.$/);
  // No cooling headline promises the temperature without the outdoor air.
  for (const elapsed of [0.4, 1, 12]) {
    for (const cool_to of [24, null]) assert.match(airHeadline(going(elapsed, cool_to, 27.2), window)[0], /Keep it open while it stays cooler outside, until /);
  }
  // A half degree is written as the reader's language writes it.
  const comma = (value, digits) => value.toFixed(digits).replace('.', ',');
  assert.deepEqual(airHeadline(going(12, 24.5), window, true, true, comma)[1], { elapsed: 12, target: '24,5\u00a0°C' });
  // An integration that does not send it yet: no number, the same promise.
  assert.deepEqual(airHeadline(going(0.4, null), window), ['The window was just opened. Keep it open while it stays cooler outside, until the room is cool enough.']);
  assert.deepEqual(airHeadline(going(1, null), window), ['Window open for 1 minute. Keep it open while it stays cooler outside, until the room is cool enough.']);
  assert.deepEqual(airHeadline(going(12, null), window), ['Window open for {elapsed} minutes. Keep it open while it stays cooler outside, until the room is cool enough.', { elapsed: 12 }]);
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const elapsed of [0.4, 1, 12]) {
      for (const cool_to of [24, null]) assert.ok(PANEL_TRANSLATIONS[language][airHeadline(going(elapsed, cool_to), window)[0]], language);
    }
  }

  // It never had one: an airing like any other, with a line under it that
  // says when to close, as nothing else will.
  const never = advice({ state: 'airing', temperature: 27, airing: { elapsed_minutes: 12, cooling: true, outdoor_unknown: true } });
  assert.deepEqual(airBadge(never, NOW), { label: 'Airing', tone: 'active' });
  assert.deepEqual(airHeadline(never, window), ['Window open for {elapsed} minutes.', { elapsed: 12 }]);
  assert.deepEqual(airCoolBlind(never, window), ['The outdoor temperature is unknown. Close the window once the air coming in no longer feels cooler.']);
  assert.deepEqual(airCoolBlind(never, { ...window, route_windows: 2 }), ['The outdoor temperature is unknown. Close the windows once the air coming in no longer feels cooler.']);
  assert.deepEqual(airCoolBlind(never, { has_window: false, via_names: ['Hall'], route_windows: 1 }), ['The outdoor temperature is unknown. Close the window in {rooms} once the air coming in no longer feels cooler.', { rooms: ['Hall'] }]);
  // No such line for any other airing, or once the airing is over.
  assert.equal(airCoolBlind(advice({ state: 'airing', airing: { elapsed_minutes: 12, cooling: true } }), window), null);
  assert.equal(airCoolBlind(advice({ state: 'close_window', close_reason: 'not_cooler', airing: { ...cooling, outdoor_unknown: true } }), window), null);
  assert.equal(airCoolBlind(null, window), null);
  // Nor where the headline already says what to do: the window is to check,
  // or it stays open for another room.
  assert.equal(airCoolBlind(advice({ state: 'airing', temperature: 27, airing: { elapsed_minutes: 12, cooling: true, outdoor_unknown: true, cool_unknown: true } }), window), null);
  assert.equal(airCoolBlind(advice({ state: 'airing', temperature: 27, airing: { elapsed_minutes: 12, cooling: true, outdoor_unknown: true, waiting_for: ['Bathroom'] } }), window), null);

  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.ok(source.includes('const coolBlind = airCoolBlind(advice, room.plan);'));
  assert.ok(source.includes('${coolBlind ? html`<p class="hint" data-cool-blind><ha-icon icon="mdi:weather-cloudy-alert"></ha-icon><span>${this._p(coolBlind)}</span></p>` : nothing}'));
  // The line about the room's own sensors is not for an outdoor temperature.
  assert.ok(source.includes('${admin && airing?.cool_unknown && !airing.outdoor_unknown ? html`<p class="hint"><ha-icon icon="mdi:thermometer-off"></ha-icon>'));
  // The header says what is missing, also when a weather source is there
  // but gives no temperature the advice can use.
  assert.ok(source.includes("const label = this._t('Outdoor temperature is unknown');"));
  assert.ok(source.includes("title=${this._t('Check the weather source and the outdoor temperature sensor in the settings, so the advice knows the outdoor air.')}"));
  assert.ok(!source.includes('No outdoor weather found'));
  // On a phone the outdoor reading gets the line under the title, the
  // sentence that it is unknown as well as the numbers: next to a long title
  // a number would be cut short. That line is a copy after the cog, and the
  // one next to the title is hidden there: the keyboard and a screen reader
  // meet the cog first, as the eye does, and exactly one of the two is shown.
  assert.ok(source.includes("${outdoorShown ? this._renderOutdoor(overview, admin) : nothing}"));
  assert.ok(source.includes("${outdoorShown ? this._renderOutdoor(overview, admin, true) : nothing}"));
  assert.ok(source.indexOf('data-air-settings aria-label') < source.indexOf('this._renderOutdoor(overview, admin, true)'));
  assert.ok(source.includes("const kind = below ? 'outdoor missing below' : 'outdoor missing';"));
  // The copy of a known reading has the words, as its own line has room.
  assert.ok(source.includes('if (below) return html`<span class="outdoor below"><ha-icon icon="mdi:weather-partly-cloudy"></ha-icon><span>${text}</span></span>`;'));
  assert.ok(source.includes('.outdoor.below { display: none; }'));
  assert.ok(source.includes('.section-header:has(.outdoor) { display: grid; grid-template-columns: minmax(0, 1fr) auto; row-gap: 8px; }'));
  assert.ok(source.includes('.head-side .outdoor { display: none; }'));
  assert.ok(!source.includes('.head-side .outdoor.missing { display: none; }'));
  assert.ok(source.includes('.outdoor.below { display: inline-flex; grid-column: 1 / -1; justify-self: start; max-width: 100%; }'));
  assert.ok(source.indexOf('.outdoor.below { display: none; }') < source.indexOf('.outdoor.below { display: inline-flex;'));
  assert.ok(source.indexOf('@media (max-width: 480px)') < source.indexOf('.head-side .outdoor { display: none; }'));
  // The sentence with the temperature a room cools down to gets the number
  // format of the card, so 24,5 is written as the other readings on it.
  assert.ok(source.includes('this._p(airHeadline(advice, room.plan, admin, !nothingToChoose, this._number))'));
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const text of [
      'Outdoor temperature is unknown',
      'Check the weather source and the outdoor temperature sensor in the settings, so the advice knows the outdoor air.',
      'The outdoor temperature is unknown. Keep the window open a little longer for {rooms}.',
      'This room will not get any cooler now. Keep the window open a little longer for {rooms}.',
      'The outdoor temperature is unknown. Close the windows in {rooms} once the air coming in no longer feels cooler.',
    ]) {
      assert.ok(PANEL_TRANSLATIONS[language][text], `${language}: ${text}`);
    }
    assert.equal(PANEL_TRANSLATIONS[language]['No outdoor weather found'], undefined);
  }
  assert.equal(panelText({ language: 'nl' }, 'It is no longer cooler outside than inside. Close the window before the heat comes in.'), 'Buiten is het niet meer koeler dan binnen. Doe het raam dicht voordat de warmte binnenkomt.');
  // The old ending said the heat was already there to keep out.
  for (const language of ['nl', 'de', 'fr', 'es']) {
    assert.equal(PANEL_TRANSLATIONS[language]['It is no longer cooler outside than inside. Close the window to keep the heat out.'], undefined);
  }
  // The French asks whether the air still cools the room, not whether it feels cool.
  assert.equal(
    panelText({ language: 'fr' }, 'The outdoor temperature is unknown. Close the window once the air coming in no longer feels cooler.'),
    "La température extérieure est inconnue. Fermez la fenêtre dès que l'air qui entre ne vous semble plus rafraîchir la pièce.",
  );
  for (const [english, french] of Object.entries(PANEL_TRANSLATIONS.fr)) {
    if (english.startsWith('The outdoor temperature is unknown. Close')) assert.ok(french.endsWith('ne vous semble plus rafraîchir la pièce.'), english);
  }
  assert.equal(panelText({ language: 'de' }, 'The outdoor temperature is unknown. Close the window once the air coming in no longer feels cooler.'), 'Die Außentemperatur ist unbekannt. Schließen Sie das Fenster, sobald sich die hereinkommende Luft nicht mehr kühler anfühlt.');
});

test('the CO2 reads on the card as it does in the message', () => {
  // A request reads the same on the phone and on the card: the sentence of
  // the reading, and that of a last reading, in each language.
  const python = readFileSync(new URL('../../air_messages.py', import.meta.url), 'utf8');
  for (const [key, source] of [['co2', 'CO2 is {value} ppm.'], ['co2_held', 'CO2 was {value} ppm at the last reading.']]) {
    const said = ['nl', 'de', 'fr', 'es'].map(language => PANEL_TRANSLATIONS[language][source]);
    assert.ok(said.every(Boolean), source);
    const lines = [...python.matchAll(new RegExp(`^ {8}"${key}": (".*"),$`, 'gm'))].map(match => match[1]);
    assert.deepEqual(lines, [source, ...said].map(text => `"${text.replace('{value}', '{co2}')}"`), key);
  }
});

test('a room keeps a shared window open for the room that still needs it', () => {
  const held = advice({ state: 'airing', airing: { elapsed_minutes: 6, planned_minutes: 4, waiting_for: ['Bathroom'] } });
  assert.deepEqual(airHeadline(held, window), ['The air here is fresh. Keep the window open a little longer for {rooms}.', { rooms: ['Bathroom'] }]);
});

test('a room that waits for one too little fresh air reaches says what helps and for how long that is', () => {
  // The card of the bathroom says that too little fresh air comes in
  // with somebody in. "A little longer" on the card of the room at the
  // window would never end: it says what it is waiting for. And it is the
  // room that can open the window wider, so its card is the one that asks.
  const waits = (about, waiting = { waiting_for: ['Bathroom'], waiting_unreachable: ['Bathroom'] }) =>
    airHeadline(advice({ state: 'airing', airing: { elapsed_minutes: 36, planned_minutes: 30, ...about, ...waiting } }), window);
  const forms = [
    [{}, 'The air here is fresh.'],
    [{ timed: true }, 'The planned time is over here.'],
    [{ unmeasured: true }, 'The planned time is over here.'],
    [{ humid: true }, 'This room will not get any drier now.'],
    [{ cooling: true, not_cooler: true }, 'This room will not get any cooler now.'],
    [{ cooling: true }, 'This room is cool enough.'],
    [{ cooling: true, cool_unknown: true }, 'The temperature here is unknown now.'],
    [{ cooling: true, cool_unknown: true, outdoor_unknown: true }, 'The outdoor temperature is unknown.'],
  ];
  // What it waits for, word for word.
  const keep = {
    nl: 'Zet het raam verder open voor {rooms} als dat kan, en laat het open zolang daar iemand is.',
    de: 'Öffnen Sie das Fenster für {rooms} weiter, wenn das geht, und lassen Sie es offen, solange dort jemand ist.',
    fr: "Ouvrez davantage la fenêtre pour {rooms} si vous le pouvez, et laissez-la ouverte tant que quelqu'un s'y trouve.",
    es: 'Abre más la ventana para {rooms} si puedes, y déjala abierta mientras haya alguien allí.',
  };
  for (const [about, here] of forms) {
    const stuck = `${here} Open the window wider for {rooms} if you can, and keep it open while somebody is in there.`;
    const longer = `${here} Keep the window open a little longer for {rooms}.`;
    assert.deepEqual(waits(about), [stuck, { rooms: ['Bathroom'] }]);
    // Without such a room, and with an empty list, it is a little longer.
    assert.deepEqual(waits(about, { waiting_for: ['Bathroom'] }), [longer, { rooms: ['Bathroom'] }]);
    assert.deepEqual(waits(about, { waiting_for: ['Bathroom'], waiting_unreachable: [] }), [longer, { rooms: ['Bathroom'] }]);
    // Two rooms wait and one of them gets there in a few minutes: the one
    // that does not is the one the window stays open for.
    assert.deepEqual(waits(about, { waiting_for: ['Bathroom', 'Landing'], waiting_unreachable: ['Bathroom'] }), [stuck, { rooms: ['Bathroom'] }]);
    assert.deepEqual(waits(about, { waiting_for: ['Bathroom', 'Landing'] }), [longer, { rooms: ['Bathroom', 'Landing'] }]);
    // What this room says about itself is the same in both, and what it
    // waits for is the same in every form, in every language.
    for (const language of ['nl', 'de', 'fr', 'es']) {
      const text = PANEL_TRANSLATIONS[language][stuck];
      const [first, ...rest] = text.split('. ');
      assert.equal(first, PANEL_TRANSLATIONS[language][longer].split('. ')[0], `${language}: ${text}`);
      assert.equal(rest.join('. '), keep[language], `${language}: ${text}`);
    }
  }
  assert.equal(panelText({ language: 'nl' }, 'The air here is fresh. Open the window wider for {rooms} if you can, and keep it open while somebody is in there.', { rooms: 'Badkamer' }),
    'De lucht is hier fris. Zet het raam verder open voor Badkamer als dat kan, en laat het open zolang daar iemand is.');
  // The heating is on: the card of the bathroom counts down the minutes
  // until the window closes for the warmth, and so does the card of the
  // room whose window it is. With the request to open it wider while that
  // helps the bathroom, and without it when the window lets enough through.
  const countdown = 'Keep the window open about {remaining} more minutes for {rooms}, then close it to keep the warmth in.';
  const countdownOne = 'Keep the window open about 1 more minute for {rooms}, then close it to keep the warmth in.';
  const wider = 'Open the window wider for {rooms} if you can, and close it in about {remaining} minutes to keep the warmth in.';
  const widerOne = 'Open the window wider for {rooms} if you can, and close it in about 1 minute to keep the warmth in.';
  const closing = { closes_first: true, remaining_minutes: 9 };
  for (const [about] of forms) {
    // Whatever this room says of itself otherwise: the minutes come first.
    assert.deepEqual(waits({ ...about, ...closing }), [wider, { rooms: ['Bathroom'], remaining: 9 }]);
    assert.deepEqual(waits({ ...about, ...closing, remaining_minutes: 1 }), [widerOne, { rooms: ['Bathroom'] }]);
    assert.deepEqual(waits({ ...about, ...closing }, { waiting_for: ['Bathroom'] }), [countdown, { rooms: ['Bathroom'], remaining: 9 }]);
    assert.deepEqual(waits({ ...about, ...closing }, { waiting_for: ['Bathroom'], waiting_unreachable: [] }), [countdown, { rooms: ['Bathroom'], remaining: 9 }]);
    assert.deepEqual(waits({ ...about, ...closing, remaining_minutes: 1 }, { waiting_for: ['Bathroom', 'Landing'] }), [countdownOne, { rooms: ['Bathroom', 'Landing'] }]);
    // Opening it wider is asked for the room it helps.
    assert.deepEqual(waits({ ...about, ...closing }, { waiting_for: ['Bathroom', 'Landing'], waiting_unreachable: ['Bathroom'] }), [wider, { rooms: ['Bathroom'], remaining: 9 }]);
    assert.deepEqual(waits({ ...about, ...closing, remaining_minutes: 1 }, { waiting_for: ['Bathroom', 'Landing'], waiting_unreachable: ['Bathroom'] }), [widerOne, { rooms: ['Bathroom'] }]);
  }
  // Only with minutes to count down, and only when they are those until
  // the window closes: otherwise the card says what it said.
  const fresh = 'The air here is fresh. Open the window wider for {rooms} if you can, and keep it open while somebody is in there.';
  assert.equal(waits({ closes_first: true, remaining_minutes: null })[0], fresh);
  assert.equal(waits({ closes_first: true, remaining_minutes: 0 })[0], fresh);
  assert.equal(waits({ closes_first: false, remaining_minutes: 9 })[0], fresh);
  assert.equal(waits({ remaining_minutes: 9 }, { waiting_for: ['Bathroom'] })[0], 'The air here is fresh. Keep the window open a little longer for {rooms}.');
  // It says what the card of the room behind it says: the same request,
  // the same minutes and the same reason to close, in every language.
  const behind = 'Window open for {elapsed} minutes. The air is not fresh yet: open the window wider if you can, and close it in about {remaining} minutes to keep the warmth in. Air again a little later.';
  const why = { en: 'to keep the warmth in.', nl: 'om de warmte binnen te houden.', de: 'damit die Wärme drin bleibt.', fr: 'pour garder la chaleur.', es: 'para conservar el calor.' };
  const inAbout = { en: 'close it in about {remaining} minutes', nl: 'doe het over ongeveer {remaining} minuten dicht', de: 'schließen Sie es in etwa {remaining} Minuten', fr: 'fermez-la dans environ {remaining} minutes', es: 'ciérrala dentro de unos {remaining} minutos' };
  for (const language of ['en', 'nl', 'de', 'fr', 'es']) {
    const read = source => (language === 'en' ? source : PANEL_TRANSLATIONS[language][source]);
    for (const source of [countdown, countdownOne, wider, widerOne]) {
      assert.ok(read(source).endsWith(why[language]), `${language}: ${read(source)}`);
      assert.ok(read(source).includes('{rooms}'), `${language}: ${read(source)}`);
      assert.equal(read(source).split('. ').length, 1, `${language}: ${read(source)}`);
    }
    for (const source of [wider, behind]) assert.ok(read(source).includes(inAbout[language]), `${language}: ${read(source)}`);
    assert.equal(read(wider).includes('{remaining}'), true, language);
    assert.equal(read(widerOne).includes('{remaining}'), false, language);
    assert.equal(read(countdownOne).includes('{remaining}'), false, language);
  }
  const said = (language, source, values) => panelText({ language }, source, values);
  assert.equal(said('en', wider, { rooms: 'Bathroom', remaining: 9 }), 'Open the window wider for Bathroom if you can, and close it in about 9 minutes to keep the warmth in.');
  assert.equal(said('nl', wider, { rooms: 'Badkamer', remaining: 9 }), 'Zet het raam verder open voor Badkamer als dat kan en doe het over ongeveer 9 minuten dicht om de warmte binnen te houden.');
  assert.equal(said('de', widerOne, { rooms: 'Bad' }), 'Öffnen Sie das Fenster für Bad weiter, wenn das geht, und schließen Sie es in etwa 1 Minute, damit die Wärme drin bleibt.');
  assert.equal(said('fr', countdown, { rooms: 'Salle de bain', remaining: 9 }), 'Laissez la fenêtre ouverte encore environ 9 minutes pour Salle de bain, puis fermez-la pour garder la chaleur.');
  assert.equal(said('es', countdownOne, { rooms: 'Baño' }), 'Deja la ventana abierta 1 minuto más para Baño y luego ciérrala para conservar el calor.');
  assert.equal(said('nl', countdown, { rooms: 'Badkamer', remaining: 9 }), 'Laat het raam nog ongeveer 9 minuten open voor Badkamer en doe het dan dicht om de warmte binnen te houden.');
  assert.equal(said('de', countdown, { rooms: 'Bad', remaining: 9 }), 'Lassen Sie das Fenster für Bad noch etwa 9 Minuten offen und schließen Sie es dann, damit die Wärme drin bleibt.');
  assert.equal(said('fr', wider, { rooms: 'Salle de bain', remaining: 9 }), 'Ouvrez davantage la fenêtre pour Salle de bain si vous le pouvez, puis fermez-la dans environ 9 minutes pour garder la chaleur.');
  assert.equal(said('es', wider, { rooms: 'Baño', remaining: 9 }), 'Abre más la ventana para Baño si puedes y ciérrala dentro de unos 9 minutos para conservar el calor.');
  assert.equal(said('de', wider, { rooms: 'Bad', remaining: 9 }), 'Öffnen Sie das Fenster für Bad weiter, wenn das geht, und schließen Sie es in etwa 9 Minuten, damit die Wärme drin bleibt.');
  assert.equal(said('es', countdown, { rooms: 'Baño', remaining: 9 }), 'Deja la ventana abierta unos 9 minutos más para Baño y luego ciérrala para conservar el calor.');
  // And the last minute, in the languages not read above.
  assert.equal(said('nl', widerOne, { rooms: 'Badkamer' }), 'Zet het raam verder open voor Badkamer als dat kan en doe het over ongeveer 1 minuut dicht om de warmte binnen te houden.');
  assert.equal(said('fr', widerOne, { rooms: 'Salle de bain' }), 'Ouvrez davantage la fenêtre pour Salle de bain si vous le pouvez, puis fermez-la dans environ 1 minute pour garder la chaleur.');
  assert.equal(said('es', widerOne, { rooms: 'Baño' }), 'Abre más la ventana para Baño si puedes y ciérrala dentro de 1 minuto para conservar el calor.');
  assert.equal(said('nl', countdownOne, { rooms: 'Badkamer' }), 'Laat het raam nog ongeveer 1 minuut open voor Badkamer en doe het dan dicht om de warmte binnen te houden.');
  assert.equal(said('de', countdownOne, { rooms: 'Bad' }), 'Lassen Sie das Fenster für Bad noch etwa 1 Minute offen und schließen Sie es dann, damit die Wärme drin bleibt.');
  assert.equal(said('fr', countdownOne, { rooms: 'Salle de bain' }), 'Laissez la fenêtre ouverte encore environ 1 minute pour Salle de bain, puis fermez-la pour garder la chaleur.');
  // Warmer outside than in here: the card says why the window is open at
  // all, and names the rooms it still cools.
  assert.equal(waits({ warmer_outside: true, still_cools: ['Bedroom'] })[0],
    'It is warmer outside than in this room now, but the window still cools {rooms}. Keep it open while it does.');
});

test('without outdoor data nothing is claimed about the outdoor air', () => {
  const cooling = advice({ state: 'air', reason: 'cooling', minutes: null, outdoor_temperature: null, temperature: 28 });
  assert.equal(airHeadline(cooling, window)[0], 'Open a window once it is cooler outside than inside.');
  assert.deepEqual(airReason(cooling), ['It is {indoor} °C inside. The outdoor temperature is unknown.', { indoor: '28.0' }]);
  assert.deepEqual(
    airEffect(advice({ state: 'ok', effect: 'neutral', outdoor_humidity_assumed: true })),
    ['Outdoor humidity is unknown, so it is not certain that airing dries this room.'],
  );
  // Cooling while the outdoor temperature is unknown is no "now".
  assert.deepEqual(airBadge(cooling, NOW), { label: 'Air when cooler outside', tone: 'info' });
  assert.deepEqual(airBadge(advice({ state: 'air', reason: 'cooling', minutes: null, outdoor_temperature: 19 }), NOW),
    { label: 'Air now', tone: 'urgent' });
});

test('a room that needs nothing says what an airing would do', () => {
  assert.deepEqual(
    airEffect(advice({ state: 'ok', minutes: 5, humidity_after: 52 })),
    ['The outdoor air is drier: an airing of about {minutes} minutes would bring the humidity to about {value}%.', { minutes: 5, value: 52 }],
  );
  // Asked for: what this airing will do.
  assert.deepEqual(
    airEffect(advice({ state: 'air', minutes: 5, humidity_after: 52 })),
    ['The outdoor air is drier: after this airing the humidity is about {value}% once the room is warm again.', { value: 52 }],
  );
  // While the window is open the number would be for a whole new airing: none.
  for (const state of ['airing', 'aired_enough', 'close_window']) {
    assert.deepEqual(
      airEffect(advice({ state, minutes: 5, humidity_after: 52, airing: { elapsed_minutes: 4, planned_minutes: 6 } })),
      ['The outdoor air is drier, so this airing dries the room.'],
    );
  }
});

test('an unknown outdoor humidity makes waiting a maybe', () => {
  assert.equal(airHeadline(advice({ state: 'wait', outdoor_humidity_assumed: true }), window)[0], 'Outdoor humidity is unknown, so airing may not dry this room now. Heating it a little or a dehumidifier helps more.');
  assert.equal(airHeadline(advice({ state: 'wait', effect: null }), window)[0], 'Airing does not dry this room right now. Heating it a little or a dehumidifier helps more.');
});

test('a wait says why once, in its headline', () => {
  assert.equal(airHeadline(advice({ state: 'wait', effect: 'moistens' }), window)[0],
    'The outdoor air is more humid, so airing will not dry this room now. Heating it a little or a dehumidifier helps more.');
  assert.equal(airHeadline(advice({ state: 'wait', effect: 'neutral' }), window)[0],
    'The outdoor air is about as humid as inside, so airing will not dry this room now. Heating it a little or a dehumidifier helps more.');
  for (const effect of ['moistens', 'neutral', 'dries']) {
    assert.equal(airEffect(advice({ state: 'wait', effect })), null);
    assert.equal(airEffect(advice({ state: 'wait', effect, outdoor_humidity_assumed: true })), null);
  }
});

test('a cooling airing is cool enough, not fresh', () => {
  const cool = advice({ state: 'aired_enough', airing: { elapsed_minutes: 30, cooling: true } });
  assert.deepEqual(airBadge(cool, NOW), { label: 'Cool enough', tone: 'good' });
  assert.equal(airHeadline(cool, window)[0], 'The room is cool enough. You can close the window.');
  assert.deepEqual(airHeadline(cool, { has_window: false, via_names: ['Hall'] }),
    ['The room is cool enough. You can close the window in {rooms}.', { rooms: ['Hall'] }]);
  const held = advice({ state: 'airing', airing: { elapsed_minutes: 30, cooling: true, waiting_for: ['Hall'] } });
  assert.equal(airHeadline(held, window)[0], 'This room is cool enough. Keep the window open a little longer for {rooms}.');
  // The highest need when the airing started says nothing: this airing was
  // for fresh air, so it ends fresh, not cool.
  const fresh = advice({ state: 'aired_enough', airing_reason: 'cooling', airing: { elapsed_minutes: 9 } });
  assert.deepEqual(airBadge(fresh, NOW), { label: 'Aired enough', tone: 'good' });
  assert.notEqual(airHeadline(fresh, window)[0], 'The room is cool enough. You can close the window.');
});

test('a held room whose sensor went quiet is not called fresh', () => {
  const held = advice({ state: 'airing', airing: { elapsed_minutes: 8, planned_minutes: 6, unmeasured: true, waiting_for: ['Bathroom'] } });
  assert.deepEqual(airHeadline(held, window),
    ['The planned time is over here. Keep the window open a little longer for {rooms}.', { rooms: ['Bathroom'] }]);
});

test('a shared window closing for another room names that room', () => {
  const cooled = advice({ state: 'close_window', close_reason: 'cooled', close_from: { room_name: 'Bathroom', cooled: 2.1 } });
  assert.deepEqual(airHeadline(cooled, window),
    ['{other} has cooled down. Close the window to keep the warmth in.', { other: 'Bathroom' }]);
  const limit = advice({ state: 'close_window', close_reason: 'limit', close_from: { room_name: 'Bathroom', cooled: null } });
  assert.deepEqual(airHeadline(limit, { has_window: false, via_names: ['Hall'] }),
    ['Close the window in {rooms} now so {other} stays warm. Air again a little later.', { rooms: ['Hall'], other: 'Bathroom' }]);
  // The heat as well: it is warmer outside than in that room.
  const heat = advice({ state: 'close_window', close_reason: 'heat', close_from: { room_name: 'Bathroom', cooled: null } });
  assert.deepEqual(airHeadline(heat, window), ['It is warmer outside than in {other} now. Close the window to keep the heat out.', { other: 'Bathroom' }]);
  // Without a name to give, the plain sentence.
  const nameless = advice({ state: 'close_window', close_reason: 'heat', close_from: { room_name: '', cooled: null } });
  assert.deepEqual(airHeadline(nameless, window), ['It is warmer outside than inside now. Close the window to keep the heat out.']);
});

test('a short advice on a hot or humid day says why', () => {
  assert.deepEqual(airLimit(advice({ state: 'air_briefly', outdoor_temperature: 31, temperature: 26 }), 2), ['Kept short because it is warmer outside.']);
  assert.deepEqual(airLimit(advice({ state: 'air_briefly', effect: 'moistens' }), 2), ['Kept short because the outdoor air is more humid.']);
});

test('a pause stays visible while the room needs nothing', () => {
  const fine = advice({ state: 'ok', snoozed_until: '2026-01-10T15:00:00Z' });
  assert.equal(airPaused(fine, NOW), true);
  assert.equal(airSnoozed(fine, NOW), false);
  assert.equal(airPaused(advice({ snoozed_until: '2026-01-10T11:00:00Z' }), NOW), false);
});

test('the rooms that ask for something come first', () => {
  const order = ['ok', 'air', 'close_window', 'airing', 'aired_enough']
    .map(state => [state, airUrgency(advice({ state }), NOW)])
    .sort((left, right) => left[1] - right[1])
    .map(([state]) => state);
  assert.deepEqual(order, ['close_window', 'aired_enough', 'air', 'airing', 'ok']);
  // A paused request waits behind the airings; no measurements go last.
  assert.ok(airUrgency(advice({ snoozed_until: '2026-01-10T15:00:00Z' }), NOW) > airUrgency(advice({ state: 'airing' }), NOW));
  // A hint for once it is cooler outside asks nothing yet: after the requests and the airings.
  const hint = airUrgency(advice({ reason: 'cooling', minutes: null, outdoor_temperature: null }), NOW);
  assert.ok(hint > airUrgency(advice({ state: 'airing' }), NOW));
  assert.ok(hint > airUrgency(advice({ state: 'air_briefly' }), NOW));
  assert.ok(hint < airUrgency(advice({ state: 'ok' }), NOW));
  assert.equal(airUrgency(advice({ available: false }), NOW), 9);
});

test('an airing for humidity ends when the outdoor air stops drying the room', () => {
  const humid = advice({ state: 'close_window', close_reason: 'humid' });
  // Routine, like the planned limit: no alarm.
  assert.deepEqual(airBadge(humid, NOW), { label: 'Time to close', tone: 'warn' });
  assert.equal(airHeadline(humid, window)[0],
    'The room is now about as humid as the air outside, so airing longer does not dry it. Close the window.');
  // Said once: the headline already says why, so no effect line repeats it.
  assert.equal(airEffect(advice({ state: 'close_window', close_reason: 'humid', effect: 'neutral' })), null);
  // Humidity does not close a window another room still needs: this room is
  // held open, and says it cannot get any drier rather than that it is fresh.
  const held = advice({ state: 'airing', effect: 'neutral', airing: { elapsed_minutes: 12, humid: true, waiting_for: ['Bathroom'] } });
  assert.deepEqual(airHeadline(held, window),
    ['This room will not get any drier now. Keep the window open a little longer for {rooms}.', { rooms: ['Bathroom'] }]);
  assert.equal(airEffect(held), null);
});

test('a high mould risk while the room is dry says where it comes from', () => {
  assert.deepEqual(airMouldNote(advice({ state: 'ok', mould_level: 'high' })),
    ['The mould risk comes from damp hours earlier, mostly of the past day. The room is dry enough now.']);
  // Only when nothing is asked: a room asked to air says why in its reason.
  assert.equal(airMouldNote(advice({ state: 'air', mould_level: 'high' })), null);
  assert.equal(airMouldNote(advice({ state: 'ok', mould_level: 'raised' })), null);
  assert.equal(airMouldNote(null), null);
});

test('the mould reason says how many hours it is based on until a day is known', () => {
  assert.deepEqual(
    airReason(advice({ reason: 'mould', surface_humidity_day: 83.6, day_hours: 9 })),
    ['Over the past {hours} hours the estimated humidity near the coldest wall was about {value}%. If it stays that high, mould can grow.', { hours: 9, value: 84 }],
  );
  assert.equal(airReason(advice({ reason: 'mould', surface_humidity_day: 83.6, day_hours: 24 }))[0],
    'Over the past day the estimated humidity near the coldest wall was about {value}%. If it stays that high, mould can grow.');
});

test('a room without measurements asks only an administrator to check its sensors', () => {
  const missing = advice({ state: 'unknown', available: false, temperature: null, humidity: null, co2: null });
  // A short headline, and what to check under it.
  assert.equal(airHeadline(missing, window, true)[0], 'No measurements from this room right now.');
  assert.equal(airHeadline(missing, window, false)[0], 'No measurements from this room right now.');
  // Only the room's own SmartHomeShop sensors give it readings.
  assert.deepEqual(airDiagnosis(missing, window, true), {
    icon: 'mdi:access-point-network-off',
    text: ['Check that a SmartHomeShop sensor with CO2 or humidity is linked to this room and online.'],
  });
  assert.deepEqual(airDiagnosis(null, window, false).text, ['An administrator can check its sensors.']);
  // A room with advice, or one being aired, needs none.
  assert.equal(airDiagnosis(advice(), window), null);
  assert.equal(airDiagnosis(advice({ available: false, airing: { elapsed_minutes: 2 } }), window), null);
});

test('a room with too few readings says which one is missing', () => {
  // Only a temperature: nothing to judge the air by. The headline says what
  // the room reports, the hint under it what to check.
  const warmth = advice({ state: 'unknown', available: false, humidity: null, co2: null });
  assert.equal(airHeadline(warmth, window, true)[0], 'This room reports only its temperature.');
  assert.deepEqual(airDiagnosis(warmth, window, true), {
    icon: 'mdi:access-point-network-off',
    text: ['Air advice also needs CO2 or humidity. Check that a SmartHomeShop sensor that measures one of them is linked to this room and online.'],
  });
  // A humidity without the temperature it needs.
  const damp = advice({ state: 'unknown', available: false, temperature: null, co2: null });
  assert.equal(airHeadline(damp, window, true)[0], 'This room reports its humidity but not its temperature.');
  assert.equal(airHeadline(damp, window, false)[0], 'This room reports its humidity but not its temperature.');
  assert.deepEqual(airDiagnosis(damp, window, true), {
    icon: 'mdi:thermometer-off',
    text: ['The humidity can only be judged together with the temperature. Check the SmartHomeShop sensors of this room in Home Assistant.'],
  });
  assert.deepEqual(airDiagnosis(damp, window, false).text, ['An administrator can check its sensors.']);
  // The headlines stay short, in every language.
  for (const text of ['This room reports only its temperature.', 'This room reports its humidity but not its temperature.', 'No measurements from this room right now.']) {
    assert.ok(text.split('. ').length === 1, text);
  }
  // The card still shows the readings it has, and the hint under the headline.
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.ok(source.includes('advice && (advice.available || advice.co2 != null || advice.temperature != null || advice.humidity != null) ? html`'));
  assert.ok(source.includes('? html`<p class="hint" data-diagnosis><ha-icon icon=${diagnosis.icon}></ha-icon><span>${this._p(diagnosis.text)}</span></p>`'));
  // Under the headline, or on a room whose window is needed under what the room says about itself.
  assert.match(source, /<\/p>\n\s+\$\{needed \? nothing : diagnosisLine\}\n\s+\$\{routeHint \?/);
  // There it is the second sentence of that line, under its one icon; on its own line only when the room says nothing about itself.
  assert.ok(source.includes("const ownPointer = needed && own && diagnosis ? this._p(diagnosis.text) : '';"));
  assert.ok(source.includes('<span>${own}${ownPointer ? html` <span data-diagnosis>${ownPointer}</span>` : nothing}${ownPaused ? html`'));
  assert.match(source, /\$\{own \? html`[^\n]+\n[^\n]+<\/span><\/p>` : nothing\}\n\s+\$\{needed && !ownPointer \? diagnosisLine : nothing\}\n\s+\$\{recognised \?/);
  // Nothing is being learned without readings.
  assert.ok(source.includes("unmeasured ? nothing : html`<span>${this._t('Still learning this room')}</span>`"));
  // An administrator gets a way to where sensors are linked, unless only a
  // temperature is missing next to a humidity: that sensor is to check.
  assert.ok(source.includes("const plan = admin && !advice.airing && (Boolean(room.plan.route_missing) && nothingToChoose\n      || !advice.available && !needed && advice.humidity == null && !advice.co2_standing);"));
  // With no room to choose, Open floor plan takes the place of Choose a room,
  // unless the windows are fixed glazing: then the settings come too.
  assert.ok(source.includes("const choose = Boolean(admin && room.plan.route_missing && !advice.airing && (!nothingToChoose || fixedOnly));"));
  assert.ok(source.includes("&& !overview.rooms.some(other => other.room_id !== room.room_id && this._opens(other, other.settings.window_mode));"));
  assert.ok(source.includes("<ha-icon icon=\"mdi:floor-plan\"></ha-icon>${this._t('Open floor plan')}"));
  // CO2 with a humidity but no temperature: the humidity is not judged, said
  // to everyone.
  assert.ok(source.includes("const noWarmth = Boolean(!unmeasured && advice?.humidity != null && advice.temperature == null);"));
  assert.ok(source.includes("this._t('No temperature comes from the SmartHomeShop sensors of this room, so its humidity is not judged. Check them in Home Assistant.')"));
  assert.ok(source.includes("this._t('Its humidity is not judged without a temperature. An administrator can check its sensors.')"));
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const text of [
      'Not enough measurements',
      'No measurements from this room right now.',
      'This room reports only its temperature.',
      'This room reports its humidity but not its temperature.',
      'An administrator can check its sensors.',
      'The humidity can only be judged together with the temperature. Check the SmartHomeShop sensors of this room in Home Assistant.',
      'Air advice also needs CO2 or humidity. Check that a SmartHomeShop sensor that measures one of them is linked to this room and online.',
      'Check that a SmartHomeShop sensor with CO2 or humidity is linked to this room and online.',
      'No temperature comes from the SmartHomeShop sensors of this room, so its humidity is not judged. Check them in Home Assistant.',
    ]) {
      assert.ok(PANEL_TRANSLATIONS[language][text], `${language}: ${text}`);
    }
  }
});

test('the settings say how many rooms, contacts and phones can be ticked', () => {
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  // The same limits as the integration keeps.
  const python = readFileSync(new URL('../../air_settings.py', import.meta.url), 'utf8');
  const view = readFileSync(new URL('../src/utils/air-advice-view.ts', import.meta.url), 'utf8');
  for (const [name, python_name] of [['AIR_MAX_VIA_ROOMS', 'MAX_VIA_ROOMS'], ['AIR_MAX_CONTACTS', 'MAX_CONTACTS'], ['AIR_MAX_PHONES', 'MAX_SERVICES']]) {
    const panel = view.match(new RegExp(`export const ${name} = (\\d+);`))?.[1];
    const kept = python.match(new RegExp(`^${python_name} = (\\d+)$`, 'm'))?.[1];
    assert.ok(panel && panel === kept, `${name}: ${panel} against ${kept}`);
  }
  // Once full, the boxes not ticked cannot be ticked, and the line says why.
  assert.ok(source.includes('?disabled=${viaFull && !settings.via_room_ids.includes(other.room_id)}'));
  assert.ok(source.includes('?disabled=${contactsFull && !settings.window_entities.includes(contact.entity_id)}'));
  assert.ok(source.includes('?disabled=${phonesFull && !home.notify.services.includes(service)}'));
  assert.ok(source.includes("const most = this._t('You can tick up to {max}.', { max });"));
  assert.ok(source.includes("this._t('Untick one to tick another.')"));
  // A save the integration refuses keeps the dialog open and says why.
  assert.ok(source.includes("const refused = error as { code?: string; rooms?: { room_id?: string }[] } | null;"));
  assert.ok(source.includes("const code = refused?.code;"));
  assert.ok(source.includes("this._t('{room}: more rooms or contacts are ticked than can be kept. Untick some and save again.', { room: overName })"));
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const text of ['You can tick up to {max}.', 'Untick one to tick another.', 'More rooms, contacts or phones are ticked than can be kept. Untick some and save again.']) {
      assert.ok(PANEL_TRANSLATIONS[language][text], `${language}: ${text}`);
    }
  }
  // With no kind of message ticked, the warning is read first.
  assert.ok(source.includes("noKind ? 'air-notify-kinds-none air-notify-kinds-help' : 'air-notify-kinds-help'"));
  // In forced colours badges, chips and notices keep an outline.
  assert.ok(source.includes('.badge, .chip, .status, .tag { border: 1px solid CanvasText; }'));
  assert.ok(source.includes('.chip-toggle { border: 1px solid ButtonText; }'));
});

test('ticked rooms, contacts and phones that are gone stay listed to untick', () => {
  // Saved before or ticked now, each once, and only those no longer offered.
  assert.deepEqual(airGone(['a', 'gone', 'b'], ['b', 'gone', 'new'], ['a', 'b']), ['gone', 'new']);
  assert.deepEqual(airGone(undefined, ['a'], new Set(['a'])), []);
  // Unticked, a gone one stays listed until the dialog closes.
  assert.deepEqual(airGone(['gone'], [], []), ['gone']);
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.ok(source.includes('${[...options.notify_services, ...gonePhones].map(service => html`'));
  assert.ok(source.includes('${repeat(goneVia, other => other, (other, index) => html`'));
  assert.ok(source.includes("goneVia.length > 1 ? this._t('Removed room {number}', { number: index + 1 }) : this._t('Removed room')"));
  assert.ok(source.includes('${goneContacts.map(entity => html`'));
  // They count toward the limit; the line says so once a group is full and is
  // a live region, so filling a group is announced.
  assert.ok(source.includes('const phonesCapped = options.notify_services.length + gonePhones.length > AIR_MAX_PHONES;'));
  assert.ok(source.includes('const viaCapped = candidates.length + goneVia.length > AIR_MAX_VIA_ROOMS;'));
  assert.ok(source.includes('const contactsCapped = contacts.length + goneContacts.length > AIR_MAX_CONTACTS;'));
  assert.ok(source.includes('<span id=${id} role="status">${this._limitText(max, full)}</span></small>'));
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const text of ['No longer available', 'Removed room', 'Chosen contacts', 'Its humidity is not judged without a temperature. An administrator can check its sensors.']) {
      assert.ok(PANEL_TRANSLATIONS[language][text], `${language}: ${text}`);
    }
  }
});

test('what keeps a window from counting as closed, or a room from being aired, is said', () => {
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  // Contacts Home Assistant no longer has: on the card, with a way to the
  // room settings for an administrator, and a tag in the room list.
  assert.ok(source.includes('const missing = advice?.missing_contacts ?? [];'));
  assert.ok(source.includes('data-contact-settings'));
  assert.ok(source.includes("this._t('Contact gone')"));
  assert.ok(source.includes("(${this._t('no longer available')})"));
  // A ticked room without a window that opens is marked, and the save waits
  // until it is unticked; the integration refuses one as well.
  assert.ok(source.includes("const closedVia = candidates.filter(other => settings.via_room_ids.includes(other.room_id) && !opens(other));"));
  assert.ok(source.includes("${!opens(other) ? html` <span class=\"gone\">${this._t('No window that opens')}</span>` : nothing}"));
  assert.ok(source.includes("const closed = this._closedRoute();"));
  assert.ok(source.includes("code === 'via_closed'"));
  // The same rule as the integration for a window that opens, and like it,
  // only a conflict this dialog adds holds the save.
  assert.ok(source.includes('return room.plan.auto_opens ??'));
  assert.ok(source.includes('const windowless = !route.hasWindow;'));
  assert.ok(source.includes("const before = new Set(onlyNew ? this._closedPairs(room => this._base?.rooms[room.room_id] ?? room.settings) : []);"));
  // A refused save opens the room again, also when it was closed by hand,
  // and a change clears the message.
  assert.ok(source.includes('details.open = true;'));
  assert.ok(source.includes("this._confirmDiscard = false;\n    this._dialogError = '';"));
  assert.ok(source.includes("this._t('Room gone')"));
  // Tagged only where the rooms can be unticked; with no room to choose, it says why.
  assert.ok(source.includes('settings.enabled && viaField && goneVia.some('));
  assert.ok(source.includes('data-via-empty'));
  // Not judged is not shown with the tick of a room that is fine.
  assert.ok(source.includes("advice && !advice.available && !advice.airing ? 'mdi:access-point-network-off' : OWN_ICON["));
  // A gone weather source says what is used, the phones a message missed are
  // named, and a disabled contact by the name it still has.
  assert.ok(source.includes('weatherHelp,'));
  assert.ok(source.includes('return (failed ?? [])'));
  // Only the phones messages still go to, as the dialog stands, and on the
  // dashboard for an administrator, with a way to that line.
  assert.ok(source.includes(".filter(service => notify.targets !== 'services' || notify.services.includes(service))"));
  assert.ok(source.includes('const failedPhones = this._failedPhones(overview.failed_phones, overview.settings.notify);'));
  assert.ok(source.includes('const failedPhones = this._failedPhones(overview.failed_phones, home.notify);'));
  // Heard when it appears, and amber in both places: the note and its live
  // region stay in place, and the region holds the sentence, not the button.
  assert.ok(source.includes('const failedShown = Boolean(overview.settings.enabled && rooms.length && failedPhones.length);'));
  assert.ok(source.includes("<div class=${failedShown ? 'note stale failed-note' : 'failed-slot'} ?data-failed-note=${failedShown}>"));
  assert.ok(source.includes('<p class="failed-text" role="status">${failedShown ? html`<ha-icon icon="mdi:cellphone-off"></ha-icon>'));
  assert.ok(source.includes('<div role="status">${overview.settings.enabled && overview.available === false && rooms.length ? html`'));
  // Status lines in the settings in the main text colour, for contrast.
  assert.ok(source.includes('.group > p.status { color: var(--primary-text-color); }'));
  assert.ok(source.includes('.status.pending { color: var(--primary-text-color);'));
  // Escape: whether the picker's list was open is seen before it acts.
  assert.ok(source.includes("this.renderRoot?.addEventListener('keydown', this._keyCapture, true);"));
  assert.ok(source.includes("if (event.key === 'Escape' && (this._escapeInOpenPicker || this._pickerOpen(event) || event.defaultPrevented)) return;"));
  // A room without a way to air it: only Mark as aired counts.
  assert.ok(source.includes('const noWay = route.missing;'));
  assert.ok(source.includes(`this._t('Until this room has a window that opens or a room to air it through, an airing only counts when you tap "Mark as aired" on its card.')`));
  // A cooling airing whose temperature sensors changed says so to an administrator.
  assert.ok(source.includes("${airing.sensors_changed?.includes('temperature')"));
  assert.ok(source.includes(`this._t('One of this room\\'s temperature sensors stopped or started reporting during this airing, so the temperature is left out until the airing ends.')`));
  // Its contacts are not used there, so they are not listed or looked for.
  assert.ok(source.includes("${contactMode === 'auto' && !noWay ? html`"));
  // Try again shows it is busy and keeps the focus; the load under way is
  // kept as its promise, not as a flag of its own.
  assert.ok(!source.includes('_loading'));
  // Window is closed names and sends the other airings it ends, and the
  // note says whose airing ended.
  assert.ok(source.includes("const others = aired ? this._overview?.rooms.find(room => room.room_id === roomId)?.advice?.closes_with_ids ?? [] : [];"));
  assert.ok(source.includes('...(aired ? { room_ids: others } : {})'));
  assert.ok(source.includes("this._t('Airing ended for {rooms}.', { rooms: this._list(rooms) })"));
  assert.ok(source.includes('const closing = ending ? advice.closes_with ?? [] : [];'));
  assert.ok(source.includes('aria-describedby=${closing.length ? `${heading} ${closeScope}` : heading}'));
  // The tags of a room in the settings follow the dialog, unsaved changes included.
  assert.ok(source.includes('${settings.enabled && noWay ? html`<span class="tag warn">'));
  assert.ok(source.includes("const assumed = route.source === 'assumed';"));
  assert.ok(source.includes('id="air-window-${id}-help">${room.plan.fixed_only && settings.window_mode === \'auto\''));
  // One cog for the settings, in the header and on a card.
  assert.ok(!source.includes("'mdi:cog'"));
  // The route of a room in the settings is worked out from the dialog as it
  // stands, by the rule of the integration: the tag, the rooms whose
  // contacts count and the help under Aired through all read that one route.
  assert.ok(source.includes('const routeRooms = this._routeRooms(overview);'));
  assert.ok(source.includes('const route = airRoute(id, routeRooms);'));
  assert.ok(source.includes('const doorIds = airDoorRoute(id, routeRooms);'));
  assert.ok(source.includes('const viaRooms = named(route.via);'));
  assert.ok(source.includes('const settings = this._rooms[room.room_id] ?? room.settings;'));
  assert.ok(source.includes('doors: room.plan.door_neighbours ?? [],'));
  assert.ok(source.includes('drawn: room.plan.windows_drawn ?? (room.plan.fixed_only ? 1 : room.plan.windows),'));
  assert.ok(source.includes('area: room.plan.opening_area_m2 ?? 0,'));
  assert.ok(!source.includes('door_via'));
  // The help under Aired through says what a save does, from the route as
  // the dialog stands and the route with nothing ticked.
  assert.ok(source.includes("? airRoute(id, routeRooms.map(other => (other.id === id ? { ...other, via: [] } : other)))"));
  assert.ok(source.includes('const viaHelp = this._p(airViaHelp(route, blank, settings.via_room_ids, named(blank.via).map(other => other.room_name), doorsNow));'));
  assert.ok(source.includes('<small class="help" id="air-via-${id}-help">${viaHelp}</small>'));
  // The boxes keep their place: the order comes from airViaChoices, which
  // does not read the ticks, each box is tied to its room, and a room
  // ticked in this dialog stays listed until it closes.
  assert.ok(source.includes('const choices = airViaChoices({'));
  assert.ok(source.includes('doorRoute: doorIds,'));
  assert.ok(source.includes('opened: saved?.via_room_ids ?? [],'));
  assert.ok(source.includes('kept: [...kept],'));
  // Show all rooms goes once pressed: the keyboard moves to the first room
  // it added, which is the box after the ones that were listed.
  assert.ok(source.includes('@click=${() => this._showAllVia(id, others.length)}'));
  assert.ok(source.includes('const next = airFirstOpenBox(boxes.map(box => box.disabled), shown);'));
  assert.ok(source.includes('<div class="checks" data-via-checks>'));
  assert.ok(source.includes('const kept = new Set([...(this._viaKept[id] ?? []), ...settings.via_room_ids]);'));
  assert.ok(source.includes('${repeat(others, other => other.room_id, other => html`'));
  assert.ok(source.includes('${repeat(goneVia, other => other, (other, index) => html`'));
  assert.ok(source.includes('@change=${(event: Event) => this._setVia(id, other.room_id, checked(event), showAll)}'));
  assert.ok(source.includes('if (on && !kept.includes(otherId)) this._viaKept = { ...this._viaKept, [roomId]: [...kept, otherId] };'));
  assert.ok(source.includes('if (all && !this._allVia.includes(roomId)) this._allVia = [...this._allVia, roomId];'));
  assert.ok(source.includes('this._viaKept = Object.fromEntries(this._overview.rooms.map(room => [room.room_id, [...room.settings.via_room_ids]]));'));
  // "used now" only marks a room that still airs it with the dialog as it stands.
  assert.ok(source.includes('const usedNow = (other: AirRoom): boolean => !ticked && current.has(other.room_id) && route.via.includes(other.room_id);'));
  // The boxes stay for a room that gets a window of its own as the dialog
  // stands while a room was ticked for it: unticking the last one does not
  // take them away, and a tick is not kept out of sight. The Room gone tag
  // goes with the boxes.
  assert.ok(source.includes("const viaField = windowless || (settings.window_mode !== 'window'"));
  assert.ok(source.includes("&& (kept.size > 0 || (route.source === 'assumed' && !room.plan.has_window)));"));
  assert.ok(source.includes("${settings.enabled && viaField && goneVia.some(other => settings.via_room_ids.includes(other)) ? html`<span class=\"tag warn\">${this._t('Room gone')}</span>` : nothing}"));
  // A save refused for what another dialog saved meanwhile: the settings
  // catch up first, and the room the integration names opens.
  assert.ok(source.includes("const caughtUp = code === 'via_closed' && await this._catchUp();"));
  assert.ok(source.includes("const told = code === 'via_closed' ? this._overview?.rooms.find(room => room.room_id === refused?.rooms?.[0]?.room_id) : undefined;"));
  assert.ok(source.includes("const closed = code === 'via_closed' ? told ?? this._closedRoute() ?? this._closedRoute(false) : undefined;"));
  assert.ok(source.includes('? airRebase(this._rooms[id], this._base.rooms[id], room.settings)'));
  assert.ok(source.includes('const home = airRebase(this._home, this._base.settings, stored.settings);'));
  assert.ok(source.includes("`${this._t('The settings were changed in another window or on another device in the meantime. They are shown as they are now, with your changes kept.')} ${viaClosed}`"));
  // A Window choice other than the floor plan says it is used instead.
  assert.ok(source.includes("this._t('Windows that open in the floor plan: {count}. This choice is used instead.', { count: room.plan.windows })"));
  // Window is closed names the rooms it ends while it runs, on its own card
  // and on the cards that wait for it.
  assert.ok(source.includes("this._t('Ending the airing for {rooms}...', { rooms: this._list([this._roomName(roomId), ...others]) })"));
  assert.ok(source.includes("end: 'Ending the airing from the card of {room}...',"));
  // What decides the heating season without a thermostat or switch.
  assert.ok(source.includes("this._t('Without one, or while it is unavailable, the outdoor temperature below decides.')"));
  assert.ok(source.includes("data-air-retry aria-disabled=${this._retrying ? 'true' : 'false'} @click=${() => !this._retrying && this._load(true)}>${this._retrying ? html`<span class=\"spinner\" aria-hidden=\"true\"></span>` : nothing}${this._t('Try again')}"));
  // The refresh behind the note leaves the button as it is; a press while
  // it is under way waits for that answer.
  assert.ok(source.includes("if (retry && !this._overview) this._retrying = true;\n    // Asked while a load is under way"));
  // A load asked for while one is under way waits for that answer, so the
  // note after a refused correction is chosen against the cards shown.
  assert.ok(source.includes("if (!this._loadRun) this._loadRun = this._fetch().finally(() => { this._loadRun = null; });\n    return this._loadRun;"));
  // Back on the page the cards catch up at once; the listener goes with the panel.
  assert.ok(source.includes("document.addEventListener('visibilitychange', this._onVisible);"));
  assert.ok(source.includes("document.removeEventListener('visibilitychange', this._onVisible);"));
  assert.ok(source.includes("if (document.hidden) return;\n    this._now = Date.now();\n    if (!this._dialog) void this._load();"));
  assert.ok(source.includes("else if (this._retrying) {\n        // Read out again, in words of its own."));
  assert.ok(source.includes("} finally {\n      this._retrying = false;\n    }"));
  // A repeated failure is read out again, in its own words; after a retry
  // that works the keyboard goes to the settings button or the heading.
  assert.ok(source.includes('${keyed(this._failures, html`<span>${this._error}</span>`)}'));
  assert.ok(source.includes("this._error = this._t('Still could not load the air advice.');\n        this._failures += 1;"));
  // A refresh behind the note that keeps failing changes nothing on screen,
  // and a load that works again, by Try again or not, moves the keyboard on.
  assert.ok(source.includes("} else if (!this._error) {"));
  assert.ok(source.includes("const recovering = !this._overview && Boolean(this._error);"));
  assert.ok(source.includes("const onRetry = this._retrying || Boolean(this.shadowRoot?.activeElement?.hasAttribute('data-air-retry'));"));
  assert.ok(source.includes("if (recovering && onRetry) {"));
  // The dialog fits a phone browser with its toolbar showing.
  assert.ok(source.includes('max-height: min(820px, calc(100dvh - 40px));'));
  // Its description scrolls with the settings; only the title stays.
  assert.ok(source.includes('<p class="dialog-intro" id="air-settings-intro">'));
  assert.ok(source.includes('aria-describedby="air-settings-intro"'));
  assert.ok(!source.includes('.dialog-head p {'));
  // Window is closed and I did not air name the airing the card shows.
  assert.ok(source.includes("type: 'smarthomeshop/air/end_airing', room_id: roomId, aired, ...(started ? { started } : {})"));
  assert.ok(source.includes('this._endAiring(id, true, advice.airing?.started)'));
  assert.ok(source.includes('this._endAiring(id, false, advice.airing?.started)'));
  // When another airing began meanwhile, the card says so after the refresh.
  assert.ok(source.includes("? this._t('That airing had already ended. The card now shows a newer airing.')"));
  // An airing recognised from the readings says so, and which button corrects it.
  assert.ok(source.includes("const recognised = airing?.source === 'detected';"));
  assert.ok(source.includes("${recognised ? html`<p class=\"hint\" data-recognised><ha-icon icon=\"mdi:chart-line\"></ha-icon><span>${this._q(this._t('Airing recognised from the measurements, not from a window contact. No window open? Tap \"I did not air\".'))}</span></p>` : nothing}"));
  // A correction refused because a window contact reported the airing says
  // that it goes on, not that it ended.
  assert.ok(source.includes("} else if (roomId && error?.code === 'airing_goes_on') {"));
  assert.ok(source.includes("this._notice(roomId, this._t('A window contact now confirms this airing. It is still going on.'), false, true);"));
  // That an action failed is not taken away after a few seconds, as what it
  // did is: it has no timer, goes with the next action on the card, and
  // otherwise stays for as long as the refreshed card shows the same.
  const notice = source.slice(source.indexOf('private _notice(roomId: string'), source.indexOf('private _holdError('));
  assert.ok(notice.indexOf('if (error) return;') > notice.indexOf('this._notices = { ...this._notices, [roomId]: { text, error, info, state } };'));
  assert.ok(notice.indexOf('if (error) return;') < notice.indexOf('this._noticeTimers.set(roomId, window.setTimeout('));
  const act = source.slice(source.indexOf('private async _act('), source.indexOf('private _clearNotice('));
  assert.ok(act.includes('if (roomId && this._notices[roomId]?.error) this._clearNotice(roomId);'));
  assert.ok(act.indexOf('this._notices[roomId]?.error') < act.indexOf('await this.hass.callWS<AirOverview>(message)'));
  assert.ok(act.includes("} else if (roomId) this._notice(roomId, this._t('That did not work. Try again in a moment.'), true);"));
  assert.ok(act.indexOf('if (roomId) this._holdError(roomId);') > act.indexOf('void this._load().then(() => {'));
  const hold = source.slice(source.indexOf('private _holdError('), source.indexOf('private _pruneNotices('));
  assert.ok(hold.includes('if (!said?.error || said.state !== undefined) return;'));
  assert.ok(hold.includes('this._notices = { ...this._notices, [roomId]: { ...said, state: this._shown(room) } };'));
  // Turn on is the one action without a card. That it failed is said with
  // its button, in a state of its own: the refresh that follows a failed
  // action clears the error of the section, and would take this one away
  // with it. It goes with the next press, or once the advice is on.
  assert.ok(act.includes('else this._enableFailed = true;'));
  assert.ok(!act.includes("else this._error = this._t('That did not work. Try again in a moment.');"));
  assert.ok(act.includes('if (!roomId) this._enableFailed = false;'));
  assert.ok(act.indexOf('if (!roomId) this._enableFailed = false;') < act.indexOf('await this.hass.callWS<AirOverview>(message)'));
  const fetched = source.slice(source.indexOf('private async _fetch('), source.indexOf('private async _act('));
  assert.ok(fetched.includes("this._error = '';") && !fetched.includes('_enableFailed'));
  assert.ok(source.includes('if (this._enableFailed && this._overview?.settings.enabled) this._enableFailed = false;'));
  assert.ok(source.includes("<div class=${this._enableFailed ? 'note enable-failed' : 'note'}>"));
  assert.ok(source.includes('${this._enableFailed ? html`<p class="status error" role="alert" data-enable-failed><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>${this._t(\'That did not work. Try again in a moment.\')}</span></p>` : nothing}'));
  assert.ok(source.includes('.note.enable-failed { flex-wrap: wrap; }') && source.includes('.note.enable-failed .status { flex: 1 1 100%; }'));
  // A room with only fixed glazing: its settings are one press away, also
  // with no room to choose.
  assert.ok(source.includes("const choose = Boolean(admin && room.plan.route_missing && !advice.airing && (!nothingToChoose || fixedOnly));"));
  assert.ok(source.includes("${this._t(fixedOnly ? 'Open the room settings' : 'Choose a room')}"));
  assert.ok(source.includes('later?.();'));
  assert.ok(source.includes("(this.renderRoot.querySelector<HTMLElement>('[data-air-settings]') ?? this.renderRoot.querySelector<HTMLElement>('h2.section-title'))?.focus();"));
  assert.ok(source.includes('<h2 class="section-title" tabindex="-1">'));
  // Turn on and the test message stay focusable while they work.
  assert.ok(source.includes("aria-disabled=${this._busy.enable ? 'true' : 'false'} @click=${() => !this._busy.enable && this._turnOn()}>"));
  assert.ok(source.includes("aria-disabled=${this._testing ? 'true' : 'false'} @click=${() => !this._testing && this._sendTest()}>"));
  assert.ok(source.includes("aria-disabled=${this._testing ? 'true' : 'false'} @click=${() => !this._testing && this._sendTest('all')}>"));
  assert.ok(!source.includes('?disabled=${this._testing}'));
  assert.ok(source.includes("<div role=\"status\" aria-live=\"polite\">${this._testing ? html`<p class=\"status sending\">${this._t('Sending...')}</p>`"))
  // Card buttons act only for the rooms the card named.
  assert.ok(source.includes("{ type: 'smarthomeshop/air/mark_aired', room_id: roomId, room_ids: asked }"));
  assert.ok(source.includes("{ type: 'smarthomeshop/air/snooze', room_id: roomId, hours, room_ids: asked }"));;
  // An empty status region on a card adds no gap.
  assert.ok(source.includes('.room > div[role="status"]:empty { margin-top: -10px; }'));
  // A CO2 sensor that changed is no sensor that stopped.
  assert.ok(source.includes("Boolean(airing?.sensors_changed?.length)"));
  // The reminder interval says when a reminder comes sooner.
  assert.ok(source.includes("${this._t('A reminder can come sooner when another room starts to need the same window.')}"));
  // Back to the settings button when the reload takes Check the phones away.
  assert.ok(source.includes("if (!this._dialog && this._focusLost()) this.renderRoot.querySelector<HTMLElement>('[data-air-settings]')?.focus();"));
  assert.ok(source.includes('const routeHint = airRouteHint(advice, room.plan, admin, !nothingToChoose);'));
  assert.ok(source.includes("@click=${() => this._openSettings('', 'phones')}>${this._t('Check the phones')}</button>"));
  assert.ok(source.includes('<p class="status warn failed-phones" tabindex="-1">'));
  assert.ok(source.includes('advice?.missing_contact_names?.[entity]'));
  // The warning colour and "untick one" only when a box cannot be ticked:
  // in a list longer than what can be ticked, once it is full.
  assert.ok(source.includes('if (!capped) return html`<small class="limit" id=${id} role="status"></small>`;'));
  assert.ok(source.includes('<small class="limit${full ? \' full\' : \'\'}">'));
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const text of [
      'No need to air for its CO2 right now.',
      'CO2 is fine',
      'A window contact of this room is no longer available in Home Assistant: {contacts}. Until it is unticked, the window cannot count as closed.',
      'Window contacts of this room are no longer available in Home Assistant: {contacts}. Until they are unticked, the window cannot count as closed.',
      'The CO2 in this room itself is fine.',
      'Room gone',
      'This room itself has too few measurements to judge its air.',
      'This weather source is no longer available. Until you choose another, {name} is used.',
      'This weather source is no longer available. Choose another so the advice knows the outdoor air.',
      'Set both to the same time to get messages at any hour.',
      'The last message to {phones} could not be sent.',
      'Send a test message to check.',
      'If a phone keeps failing, untick it under Chosen phones.',
      'Check the phones',
      'No other room has a window that opens yet, so there is nothing to choose. Draw one in the floor plan, or set Window to "A window that opens" for a room next to it.',
      'This room itself reports only its temperature, so its air is not judged.',
      'This room itself reports its humidity but not its temperature, so its air is not judged.',
      'This room needs fresh air but has no window.',
      'A room asks for fresh air from 1200 ppm CO2, and an airing aims for about 650 ppm.',
      'Open the room settings',
      'An administrator can untick it in the settings.',
      'An administrator can untick them in the settings.',
      'Contact gone',
      'no longer available',
      'Removed room {number}',
      'A ticked room has no window that opens, so it cannot air this room. Untick it, or set a window that opens there.',
      '{room} is aired through a room without a window that opens. Untick that room or set a window that opens there, and save again.',
      'A room is aired through a room without a window that opens. Untick that room or set a window that opens there, and save again.',
      '{room}: more rooms or contacts are ticked than can be kept. Untick some and save again.',
      'In the heating season, airing is kept short so the room does not cool down too much.',
    ]) {
      assert.ok(PANEL_TRANSLATIONS[language][text], `${language}: ${text}`);
    }
  }
});

test('the help lines quote the message labels they name', () => {
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.ok(source.includes(`'"Aired enough" also covers "Cool enough", "Airing time is over" and "Check the window". "Close the window" also covers "Time to close the window".'`));
  assert.ok(source.includes(`'Messages wait until these hours end. "Aired enough" and "Close the window" still come when the window was opened less than an hour ago. "Open the window wider" always waits.'`));
  // Every language quotes them too, with straight quotes.
  const help = '"Aired enough" also covers "Cool enough", "Airing time is over" and "Check the window". "Close the window" also covers "Time to close the window".';
  for (const text of [help, ...['nl', 'de', 'fr', 'es'].map(language => PANEL_TRANSLATIONS[language][help])]) {
    assert.equal((text.match(/"/g) || []).length, 12, text);
  }
  const quiet = 'Messages wait until these hours end. "Aired enough" and "Close the window" still come when the window was opened less than an hour ago. "Open the window wider" always waits.';
  for (const text of [quiet, ...['nl', 'de', 'fr', 'es'].map(language => PANEL_TRANSLATIONS[language][quiet])]) {
    assert.equal((text.match(/"/g) || []).length, 6, text);
  }
  // It starts with what waits, then says which messages still come, word for word.
  assert.equal(panelText({ language: 'nl' }, quiet), 'Berichten wachten tot deze uren voorbij zijn. "Genoeg gelucht" en "Raam dichtdoen" komen wel als het raam minder dan een uur geleden is geopend. "Raam verder openzetten" wacht altijd.');
  assert.equal(panelText({ language: 'de' }, quiet), 'Nachrichten warten, bis diese Stunden vorbei sind. "Genug gelüftet" und "Fenster schließen" kommen trotzdem, wenn das Fenster vor weniger als einer Stunde geöffnet wurde. "Fenster weiter öffnen" wartet immer.');
  assert.equal(panelText({ language: 'fr' }, quiet), 'Les messages attendent la fin de ces heures. "Assez aéré" et "Fermez la fenêtre" arrivent quand même si la fenêtre a été ouverte il y a moins d\'une heure. "Ouvrez davantage la fenêtre" attend toujours.');
  assert.equal(panelText({ language: 'es' }, quiet), 'Los mensajes esperan a que terminen estas horas. "Ya está ventilado" y "Cierra la ventana" llegan igualmente si la ventana se abrió hace menos de una hora. "Abre más la ventana" siempre espera.');
  // The message that asks to open the window wider has a box of its own,
  // so the first line does not name it. The second says that it always
  // waits, by the label of that box, in each language.
  const wider = { en: 'Open the window wider', nl: 'Raam verder openzetten', de: 'Fenster weiter öffnen', fr: 'Ouvrez davantage la fenêtre', es: 'Abre más la ventana' };
  const waits = { en: 'always waits.', nl: 'wacht altijd.', de: 'wartet immer.', fr: 'attend toujours.', es: 'siempre espera.' };
  for (const language of ['en', 'nl', 'de', 'fr', 'es']) {
    assert.equal(panelText({ language }, 'Open the window wider'), wider[language], language);
    assert.ok(!panelText({ language }, help).includes(wider[language]), language);
    assert.ok(panelText({ language }, quiet).endsWith(`. "${wider[language]}" ${waits[language]}`), language);
    // The lines quote the other boxes by their labels as well.
    for (const label of ['Aired enough', 'Close the window']) {
      assert.ok(panelText({ language }, help).includes(`"${panelText({ language }, label)}"`), `${language}: ${label}`);
      assert.ok(panelText({ language }, quiet).includes(`"${panelText({ language }, label)}"`), `${language}: ${label}`);
    }
  }
  // Unticking every kind says that nothing is sent, as unticking every phone does.
  assert.ok(source.includes("this._t('Tick at least one, or no messages are sent.')"));
  // The line above the boxes names what each of the four is for, in their order.
  const intro = 'A message on your phone when a room needs air, when its window should be opened wider, when it is aired enough and when the window should close.';
  assert.ok(source.includes(`<p>\${this._t('${intro}')}</p>`));
  const kinds = ['recommend', 'wider', 'enough', 'close'].map(kind => source.indexOf(`.checked=\${home.notify.${kind}}`));
  assert.ok(kinds.every((at, index) => at > 0 && (index === 0 || at > kinds[index - 1])), String(kinds));
  assert.equal(panelText({ language: 'nl' }, intro), 'Een bericht op je telefoon als een kamer lucht nodig heeft, als het raam verder open moet, als er genoeg gelucht is en als het raam dicht moet.');
  assert.equal(panelText({ language: 'de' }, intro), 'Eine Nachricht auf Ihrem Telefon, wenn ein Raum Luft braucht, wenn das Fenster weiter geöffnet werden sollte, wenn genug gelüftet wurde und wenn das Fenster geschlossen werden sollte.');
  assert.equal(panelText({ language: 'fr' }, intro), "Un message sur votre téléphone quand une pièce a besoin d'air, quand il faut ouvrir davantage la fenêtre, quand elle est assez aérée et quand il faut fermer la fenêtre.");
  assert.equal(panelText({ language: 'es' }, intro), 'Un mensaje en tu teléfono cuando una habitación necesita aire, cuando hay que abrir más la ventana, cuando ya está ventilada y cuando hay que cerrar la ventana.');
});

test('a label that a sentence quotes stays on one line', () => {
  // The label with the mark after it is one part, the words around it the others.
  assert.deepEqual(airQuoted('About 78% of the air is replaced. "Aired enough" follows at about 95% if the CO2 is low enough by then.'), [
    { text: 'About 78% of the air is replaced. ', label: false },
    { text: '"Aired enough"', label: true },
    { text: ' follows at about 95% if the CO2 is low enough by then.', label: false },
  ]);
  assert.deepEqual(airQuoted('"Open the window wider" always waits.').map(part => part.text), ['"Open the window wider"', ' always waits.']);
  assert.deepEqual(
    airQuoted('Tap "I did not air". Or "Mark as aired", "Close the window"; then wait').filter(part => part.label).map(part => part.text),
    ['"I did not air".', '"Mark as aired",', '"Close the window";'],
  );
  // Nothing is lost or added, and a sentence without labels is one part.
  for (const text of ['Nearly all of the air is replaced.', '"Aired enough" also covers "Cool enough", "Airing time is over" and "Check the window".', '']) {
    assert.equal(airQuoted(text).map(part => part.text).join(''), text);
  }
  assert.deepEqual(airQuoted('Nearly all of the air is replaced.'), [{ text: 'Nearly all of the air is replaced.', label: false }]);
  // A quote that never closes is no label.
  assert.deepEqual(airQuoted('5" wide'), [{ text: '5" wide', label: false }]);
  // The card shows such a part in a span that does not wrap: the line
  // under the bar, the help under the boxes and every other line that
  // names a button or a choice. What a screen reader is told stays plain.
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.ok(source.includes('.quoted { white-space: nowrap; }'));
  assert.ok(source.includes('airQuoted(text).map(part => (part.label ? html`<span class="quoted">${part.text}</span>` : part.text))'));
  assert.ok(source.includes('<p class="progress-label" aria-hidden="true">${this._q(progressLabel)}</p>'));
  assert.ok(source.includes('aria-valuetext=${progressLabel}>'));
  // Where the browser can, the line under the bar does not end on a
  // word of its own, now that a label no longer breaks to fill a line.
  assert.ok(source.includes('.progress-label { margin: -4px 0 0; font-size: 12px; color: var(--secondary-text-color); text-wrap: pretty; }'));
  // Every sentence of the card that quotes a label goes through it.
  const quoting = [...source.matchAll(/this\._t\('((?:[^'\\]|\\.)*"[^']*)'/g)].map(match => match.index);
  assert.equal(quoting.length, 6);
  for (const index of quoting) {
    assert.equal(source.slice(index - 8, index), 'this._q(', source.slice(index, index + 60));
  }
});

test('the message to open the window wider has a box of its own', () => {
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  // Four boxes, in the order the messages of an airing come in.
  const boxes = [...source.matchAll(/<label class="check"><input type="checkbox" \.checked=\$\{home\.notify\.(\w+)\} @change=\$\{\(event: Event\) => this\._setHome\(\{ notify: \{ \.\.\.home\.notify, (\w+): checked\(event\) \} \}\)\}><span>\$\{this\._t\('([^']+)'\)\}<\/span><\/label>/g)];
  assert.deepEqual(
    boxes.map(([, shown, set, label]) => [shown, set, label]),
    [
      ['recommend', 'recommend', 'Time to air'],
      ['wider', 'wider', 'Open the window wider'],
      ['enough', 'enough', 'Aired enough'],
      ['close', 'close', 'Close the window'],
    ],
  );
  // Nothing is sent only with all four unticked.
  assert.ok(source.includes('const noKind = !home.notify.recommend && !home.notify.wider && !home.notify.enough && !home.notify.close;'));
});

test('an airing ended by the clock never claims the room is dry', () => {
  // Without the outdoor humidity a humid room has no target to check.
  const timed = advice({ state: 'aired_enough', airing: { elapsed_minutes: 7, planned_minutes: 6, timed: true } });
  assert.deepEqual(airBadge(timed, NOW), { label: 'Airing time is over', tone: 'info' });
  assert.equal(airHeadline(timed, window)[0], 'The planned airing time is over. You can close the window.');
  const held = advice({ state: 'airing', airing: { elapsed_minutes: 8, planned_minutes: 6, timed: true, waiting_for: ['Bathroom'] } });
  assert.equal(airHeadline(held, window)[0], 'The planned time is over here. Keep the window open a little longer for {rooms}.');
});

test('a CO2 reading kept while the sensor is quiet is said as the last reading', () => {
  assert.deepEqual(airReason(advice({ co2: 1240, co2_estimated: true, co2_held: true })), ['CO2 was {value} ppm at the last reading.', { value: 1240 }]);
  assert.equal(airReason(advice({ co2: 1240, co2_estimated: true }))[0], 'CO2 is estimated at {value} ppm from how long the room is in use.');
});

test('an estimate that stands still while nobody knows who is in the room says so', () => {
  const standing = advice({ co2: 1480, co2_estimated: true, co2_standing: true });
  const said = airReason(standing);
  assert.deepEqual(said, ['CO2 was last estimated at {value} ppm.', { value: 1480 }]);
  // Why it stands still, and who can see to it, on a line of its own.
  const why = airStanding(standing);
  const whyUser = airStanding(standing, false);
  assert.deepEqual(why, ['Whether this room is in use is not known now, so its CO2 estimate stays where it is. Check the SmartHomeShop sensors of this room in Home Assistant.']);
  assert.deepEqual(whyUser, ['Whether this room is in use is not known now, so its CO2 estimate stays where it is. An administrator can check its sensors.']);
  for (const language of ['nl', 'de', 'fr', 'es']) {
    assert.ok(PANEL_TRANSLATIONS[language][said[0]].includes('{value}'), language);
    assert.ok(PANEL_TRANSLATIONS[language][why[0]], language);
    assert.ok(PANEL_TRANSLATIONS[language][whyUser[0]], language);
    assert.notEqual(panelText({ language }, 'last estimate'), 'last estimate');
  }
  // Also while the room is aired: the number under it is still the last estimate.
  assert.deepEqual(airStanding(advice({ state: 'airing', co2: 900, co2_estimated: true, co2_standing: true, airing: { elapsed_minutes: 3, planned_minutes: 5 } })), why);
  // Not for an estimate that moves, a reading, or a room with no number to explain.
  assert.equal(airStanding(advice({ co2: 1480, co2_estimated: true })), null);
  assert.equal(airStanding(advice()), null);
  assert.equal(airStanding(advice({ state: 'unknown', available: false, temperature: null, humidity: null, co2: null, co2_standing: true })), null);
  // An airing of a room that is offline shows no number either.
  assert.equal(airStanding(advice({ state: 'airing', temperature: null, humidity: null, co2: null, co2_standing: true, airing: { elapsed_minutes: 3, planned_minutes: 5 } })), null);
  assert.equal(airStanding(null), null);
  // A reading of the sensor itself is never called an estimate that stands.
  assert.equal(airReason(advice({ co2: 1480, co2_estimated: true, co2_held: true, co2_standing: true }))[0], 'CO2 was {value} ppm at the last reading.');
  assert.equal(airReason(advice({ co2: 1480, co2_standing: true }))[0], 'CO2 is {value} ppm.');
  // The chip under it calls the number the last estimate, or the last reading of a sensor that is quiet, not a current one.
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.match(source, /advice\.co2_estimated && !advice\.co2_held \? html` <small>\$\{this\._t\(advice\.co2_standing \? \(advice\.co2_last_reading \? 'last reading' : 'last estimate'\) : 'estimated'\)\}<\/small>`/);
  // The line is drawn right under the number it explains, for administrators and others in their own words.
  assert.match(source, /const standing = this\._p\(airStanding\(advice, admin\)\);/);
  assert.match(source, /\$\{reason \? html`<p class="why">\$\{reason\}<\/p>` : nothing\}\n\s+\$\{standing \? html`<p class="hint" data-standing><ha-icon icon="mdi:access-point-network-off"><\/ha-icon><span>\$\{standing\}<\/span><\/p>` : nothing\}/);
});

test('a room whose CO2 sensor went quiet says so, not that its use is unknown', () => {
  // The room has a CO2 sensor that stopped: its last reading stands, and is called that.
  const quiet = advice({ co2: 1500, co2_estimated: true, co2_standing: true, co2_sensor_silent: true, co2_last_reading: true });
  assert.deepEqual(airReason(quiet), ['CO2 was {value} ppm at the last reading.', { value: 1500 }]);
  const why = airStanding(quiet);
  const whyUser = airStanding(quiet, false);
  assert.deepEqual(why, ['The SmartHomeShop sensors of this room are not reporting CO2 readings, so the last reading is kept. Check them in Home Assistant.']);
  assert.deepEqual(whyUser, ['The SmartHomeShop sensors of this room are not reporting CO2 readings, so the last reading is kept. An administrator can check them.']);
  // Aired since, or estimated on from that reading while the room was in use: an estimate again, of a room whose sensor is quiet.
  const moved = { ...quiet, co2: 900, co2_last_reading: false };
  assert.deepEqual(airReason(moved), ['CO2 was last estimated at {value} ppm.', { value: 900 }]);
  const kept = airStanding(moved);
  const keptUser = airStanding(moved, false);
  assert.deepEqual(kept, ['The SmartHomeShop sensors of this room are not reporting CO2 readings, so the CO2 estimate stays where it is. Check them in Home Assistant.']);
  assert.deepEqual(keptUser, ['The SmartHomeShop sensors of this room are not reporting CO2 readings, so the CO2 estimate stays where it is. An administrator can check them.']);
  // A room without a CO2 sensor keeps the sentence about its use, whatever the number.
  assert.match(airStanding({ ...quiet, co2_sensor_silent: false, co2_last_reading: false })[0], /^Whether this room is in use is not known now/);
  // Somebody is known to be in the room, or to have left: the estimate moves, as in a room without a CO2 sensor. The sensor is as quiet, and the card says so.
  const moving = { ...quiet, co2: 1310, co2_standing: false, co2_last_reading: false };
  assert.deepEqual(airReason(moving), ['CO2 is estimated at {value} ppm from how long the room is in use.', { value: 1310 }]);
  assert.equal(airJudgedOn({ ...moving, state: 'ok' }), 'air');
  // The reason above it says that the CO2 is estimated, so the line only names the sensor: "estimated" is not said twice in a row.
  const named = airStanding(moving);
  const namedUser = airStanding(moving, false);
  assert.deepEqual(named, ['The SmartHomeShop sensors of this room are not reporting CO2 readings. Check them in Home Assistant.']);
  assert.deepEqual(namedUser, ['The SmartHomeShop sensors of this room are not reporting CO2 readings. An administrator can check them.']);
  // Fine: no reason is on that card, so the line says both, that the sensor is quiet and that the number is an estimate.
  const calm = { ...moving, state: 'ok', recommended: false, reason: null, minutes: null, co2: 640 };
  assert.equal(airReason(calm), null);
  const estimated = airStanding(calm);
  const estimatedUser = airStanding(calm, false);
  assert.deepEqual(estimated, ['The SmartHomeShop sensors of this room are not reporting CO2 readings, so the CO2 is estimated. Check them in Home Assistant.']);
  assert.deepEqual(estimatedUser, ['The SmartHomeShop sensors of this room are not reporting CO2 readings, so the CO2 is estimated. An administrator can check them.']);
  // It asks for its humidity: the reason is about that, so the line still says what the number on the chip is.
  const humid = { ...moving, reason: 'humidity', humidity: 72, co2: 640 };
  assert.deepEqual(airReason(humid), ['Humidity is {value}%.', { value: 72 }]);
  assert.deepEqual(airStanding(humid), estimated);
  assert.deepEqual(airStanding(humid, false), estimatedUser);
  // The short line goes by the reason that is drawn, not by the reason alone: a card that draws none says both.
  assert.equal(airReason({ ...moving, state: 'ok' }), null);
  assert.deepEqual(airStanding({ ...moving, state: 'ok' }), estimated);
  // A room without a CO2 sensor has such an estimate by design: nothing to check.
  assert.equal(airStanding({ ...moving, co2_sensor_silent: false }), null);
  // While it is aired the progress line says that a sensor stopped reporting.
  assert.equal(airStanding({ ...moving, state: 'airing', airing: { elapsed_minutes: 3, planned_minutes: 5 } }), null);
  // A reading held for a moment is no quiet sensor yet.
  assert.equal(airStanding({ ...moving, co2_held: true, co2_sensor_silent: false }), null);
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const phrase of [why, whyUser, kept, keptUser, estimated, estimatedUser, named, namedUser]) assert.ok(PANEL_TRANSLATIONS[language][phrase[0]], `${language}: ${phrase[0]}`);
    assert.notEqual(panelText({ language }, 'last reading'), 'last reading');
  }
  // None of them reads as if the sensor gives off CO2.
  for (const language of ['en', 'nl', 'de', 'fr', 'es']) {
    for (const phrase of [why, kept, estimated, named]) assert.doesNotMatch(panelText({ language }, phrase[0]), /No CO2 comes|Er komt geen CO2|kommt kein CO2|Aucun CO2 ne vient|No llega ning/);
    // A number that stands is said to stay, not to be kept as it was: an airing may just have lowered it.
    const unknownUse = { ...quiet, co2_sensor_silent: false, co2_last_reading: false };
    for (const phrase of [kept, keptUser, airStanding(unknownUse), airStanding(unknownUse, false)]) {
      assert.doesNotMatch(panelText({ language }, phrase[0]), /as it was|como estaba/);
    }
  }
  // Fine on its humidity: the same line, no other sensor asked for.
  const fine = { ...quiet, state: 'ok', recommended: false, reason: null, minutes: null, co2: 620 };
  assert.deepEqual(airBadge(fine, NOW), { label: 'Humidity is fine', tone: 'good' });
  assert.deepEqual(airStanding(fine), why);
  assert.equal(airDiagnosis(fine, window), null);

  // Without advice it still reports something: it says what it reports, as any room with too few, and under it that its CO2 sensor is what is quiet.
  const warm = { ...fine, available: false, humidity: null };
  assert.equal(airWaitsForSensor(warm), false);
  assert.deepEqual(airBadge(warm, NOW), { label: 'Not enough measurements', tone: 'muted' });
  assert.deepEqual(airHeadline(warm, window), ['This room reports only its temperature.']);
  const silent = airDiagnosis(warm, window);
  assert.deepEqual(silent, { icon: 'mdi:access-point-network-off', text: ['The SmartHomeShop sensors of this room are not reporting CO2 readings. Check them in Home Assistant.'] });
  // Somebody who cannot open the settings is told the same, and who can check them.
  const silentUser = airDiagnosis(warm, window, false);
  assert.deepEqual(silentUser, { icon: 'mdi:access-point-network-off', text: ['The SmartHomeShop sensors of this room are not reporting CO2 readings. An administrator can check them.'] });
  for (const language of ['nl', 'de', 'fr', 'es']) {
    assert.ok(PANEL_TRANSLATIONS[language][silent.text[0]], language);
    assert.ok(PANEL_TRANSLATIONS[language][silentUser.text[0]], language);
  }
  assert.equal(airStanding(warm), null);
  // Its window is needed for a room behind it: the headline asks for that, the room says what it reports itself, and the number on its card is still explained.
  const asked = { ...warm, shared: plan() };
  assert.equal(airWindowIsNeeded(asked, window), true);
  assert.deepEqual(airBadge(asked, NOW, window), { label: 'Window needed', tone: 'urgent' });
  assert.deepEqual(airWindowOwn(asked, window), ['This room itself reports only its temperature, so its air is not judged.']);
  assert.deepEqual(airDiagnosis(asked, window), silent);
  assert.deepEqual(airDiagnosis(asked, window, false), silentUser);
  // Any other room whose window is needed has nothing under its headline: what it lacks is said by the room itself.
  assert.equal(airDiagnosis({ ...asked, co2: null, co2_estimated: false, co2_standing: false, co2_sensor_silent: false, co2_last_reading: false }, window), null);
  assert.equal(airDiagnosis({ ...asked, co2_sensor_silent: false, co2_last_reading: false }, window), null);
  assert.equal(airDiagnosis({ ...asked, temperature: null, humidity: 60 }, window), null);
  // The same once the number was moved: the sensor is as quiet.
  assert.deepEqual(airDiagnosis({ ...warm, co2_last_reading: false }, window), silent);
  // A room without a CO2 sensor is not told that one is quiet.
  assert.deepEqual(airDiagnosis({ ...warm, co2_sensor_silent: false, co2_last_reading: false }, window).text, ['Check the SmartHomeShop sensors of this room in Home Assistant.']);
  // A humidity without its temperature is what is said first: both are the sensors to check.
  const damp = { ...fine, available: false, temperature: null };
  assert.deepEqual(airHeadline(damp, window), ['This room reports its humidity but not its temperature.']);
  assert.equal(airDiagnosis(damp, window).icon, 'mdi:thermometer-off');
  assert.match(airDiagnosis(damp, window).text[0], /^The humidity can only be judged together with the temperature\./);
  // Nothing of it reports: its sensors are linked, so they are the ones to check.
  const offline = { ...fine, state: 'unknown', available: false, temperature: null, humidity: null, co2: null, co2_estimated: false, co2_last_reading: false };
  assert.equal(airWaitsForSensor(offline), true);
  assert.deepEqual(airHeadline(offline, window), ['No measurements from this room right now.']);
  assert.deepEqual(airDiagnosis(offline, window).text, ['Check the SmartHomeShop sensors of this room in Home Assistant.']);
});

test('a room that asks for nothing says what it is judged on', () => {
  const fine = advice({ state: 'ok', recommended: false, reason: null, need: 0, minutes: null, co2: 640 });
  // Its CO2 and its humidity are both judged: the air as a whole is fine.
  assert.equal(airJudgedOn(fine), 'air');
  assert.deepEqual(airBadge(fine, NOW), { label: 'Air is fine', tone: 'good' });
  assert.deepEqual(airHeadline(fine, window), ['No need to air right now.']);
  assert.deepEqual(airWindowOwn({ ...fine, shared: plan() }, window), ['The air in this room itself is fine.']);
  // An estimate that moves is a verdict like a reading, and so is a reading held for a moment.
  assert.equal(airJudgedOn({ ...fine, co2_estimated: true }), 'air');
  assert.equal(airJudgedOn({ ...fine, co2_held: true }), 'air');
  // No CO2 at all, or one that stands still: the humidity alone.
  for (const co2 of [{ co2: null }, { co2_estimated: true, co2_standing: true }]) {
    const humid = { ...fine, ...co2 };
    assert.equal(airJudgedOn(humid), 'humidity');
    assert.deepEqual(airBadge(humid, NOW), { label: 'Humidity is fine', tone: 'good' });
    assert.deepEqual(airHeadline(humid, window), ['No need to air for its humidity right now.']);
    assert.deepEqual(airWindowOwn({ ...humid, shared: plan() }, window), ['The humidity in this room itself is fine.']);
  }
  // A room without any CO2 has no number to explain.
  assert.equal(airStanding({ ...fine, co2: null }), null);
  // No humidity, or one without its temperature: the CO2 alone.
  for (const readings of [{ humidity: null }, { temperature: null }, { humidity: null, temperature: null }]) {
    const stuffy = { ...fine, ...readings };
    assert.equal(airJudgedOn(stuffy), 'co2');
    assert.deepEqual(airBadge(stuffy, NOW), { label: 'CO2 is fine', tone: 'good' });
    assert.deepEqual(airHeadline(stuffy, window), ['No need to air for its CO2 right now.']);
    assert.deepEqual(airWindowOwn({ ...stuffy, shared: plan() }, window), ['The CO2 in this room itself is fine.']);
  }
});

test('a pause is said before what a fine room is judged on', () => {
  // A window room that is fine on its humidity, its CO2 an estimate that
  // stands still; the request of the rooms behind it is paused with it.
  const paused = advice({ state: 'ok', recommended: false, reason: null, minutes: null, co2: 640, co2_estimated: true, co2_standing: true, snoozed_until: '2026-01-10T13:00:00Z', paused_request: true, action_rooms: ['Bijkeuken', 'Gastentoilet'] });
  assert.equal(airSnoozed(paused, NOW, window), true);
  assert.deepEqual(airBadge(paused, NOW, window), { label: 'Paused', tone: 'muted' });
  assert.equal(airUrgency(paused, NOW, window), airUrgency(advice({ snoozed_until: '2026-01-10T13:00:00Z' }), NOW));
  // The same for a room judged on its CO2 alone, and for one that is fine as a whole.
  assert.equal(airBadge({ ...paused, co2_estimated: false, co2_standing: false, temperature: null }, NOW, window).label, 'Paused');
  assert.equal(airBadge({ ...paused, co2_estimated: false, co2_standing: false }, NOW, window).label, 'Paused');
  // Resumed, or the pause over: what it is judged on again.
  assert.deepEqual(airBadge({ ...paused, snoozed_until: null, paused_request: false }, NOW, window), { label: 'Humidity is fine', tone: 'good' });
  assert.deepEqual(airBadge(paused, Date.parse('2026-01-10T13:30:00Z'), window), { label: 'Humidity is fine', tone: 'good' });
  // A request that is not paused needs its window: that comes before both.
  const needed = { ...paused, paused_request: false, shared: plan({ rooms: ['Bijkeuken'], asked: ['r38'] }) };
  assert.equal(airWindowIsNeeded(needed, window), true);
  assert.deepEqual(airBadge(needed, NOW, window), { label: 'Window needed', tone: 'urgent' });
  assert.deepEqual(airWindowOwn(needed, window), ['The humidity in this room itself is fine.']);
});

test('a room with an estimate that stands still is never called fine as a whole', () => {
  // Nothing asks, humidity and temperature are judged: the verdict is on the humidity alone.
  const fine = advice({ state: 'ok', recommended: false, reason: null, need: 0, scores: { co2: 0, humidity: 0 }, minutes: null, co2: 640, co2_estimated: true, co2_standing: true });
  assert.equal(airJudgedOn(fine), 'humidity');
  assert.equal(airTooFewReadings(fine), false);
  assert.deepEqual(airBadge(fine, NOW), { label: 'Humidity is fine', tone: 'good' });
  assert.notEqual(airBadge({ ...fine, co2_standing: false }, NOW).label, 'Humidity is fine');
  assert.deepEqual(airHeadline(fine, window), ['No need to air for its humidity right now.']);
  // Why its CO2 is not judged is the line under it; nothing else is to be checked.
  assert.equal(airDiagnosis(fine, window), null);
  assert.equal(airDiagnosis(fine, window, false), null);
  assert.equal(airStanding(fine)[0], 'Whether this room is in use is not known now, so its CO2 estimate stays where it is. Check the SmartHomeShop sensors of this room in Home Assistant.');
  assert.equal(airStanding(fine, false)[0], 'Whether this room is in use is not known now, so its CO2 estimate stays where it is. An administrator can check its sensors.');
  // In the list it stands with the rooms that ask nothing, before those without advice.
  assert.equal(airUrgency(fine, NOW), airUrgency(advice({ state: 'ok', recommended: false }), NOW));
  assert.ok(airUrgency(fine, NOW) < airUrgency(advice({ state: 'unknown', available: false }), NOW));
  // A room that asks or is aired says that, whatever stands still in it.
  assert.equal(airBadge(advice({ co2_standing: true }), NOW).label, 'Air now');
  assert.equal(airBadge(advice({ state: 'airing', co2_standing: true, airing: { elapsed_minutes: 3, planned_minutes: 5 } }), NOW).label, 'Airing');

  // Only a temperature next to the estimate: nothing of the room is judged, and the card says why.
  for (const readings of [{ humidity: null }, { temperature: null }, { temperature: null, humidity: null }]) {
    const unjudged = advice({ state: 'ok', recommended: false, reason: null, scores: { co2: 0 }, minutes: null, available: false, co2: 640, co2_estimated: true, co2_standing: true, ...readings });
    assert.equal(airWaitsForSensor(unjudged), true);
    assert.deepEqual(airBadge(unjudged, NOW), { label: 'Not enough measurements', tone: 'muted' });
    assert.deepEqual(airHeadline(unjudged, window), ['Whether this room is in use is not known now, so its air is not judged.']);
    // The sensor it waits for is checked, not a sensor with CO2 or humidity added.
    assert.deepEqual(airDiagnosis(unjudged, window), { icon: 'mdi:access-point-network-off', text: ['Check the SmartHomeShop sensors of this room in Home Assistant.'] });
    assert.deepEqual(airDiagnosis(unjudged, window, false), { icon: 'mdi:access-point-network-off', text: ['An administrator can check its sensors.'] });
    assert.equal(airStanding(unjudged), null);
  }

  // Nothing of the room reports: no number is shown, and the same sensors are pointed at.
  const silent = advice({ state: 'unknown', recommended: false, reason: null, scores: {}, minutes: null, available: false, temperature: null, humidity: null, co2: null, co2_estimated: false, co2_standing: true });
  assert.equal(airTooFewReadings(silent), false);
  assert.deepEqual(airBadge(silent, NOW), { label: 'No measurements', tone: 'muted' });
  assert.deepEqual(airHeadline(silent, window), ['No measurements from this room right now.']);
  assert.deepEqual(airDiagnosis(silent, window), { icon: 'mdi:access-point-network-off', text: ['Check the SmartHomeShop sensors of this room in Home Assistant.'] });
  assert.deepEqual(airDiagnosis(silent, window, false), { icon: 'mdi:access-point-network-off', text: ['An administrator can check its sensors.'] });
  // A room that never had an estimate is still asked for a sensor that measures.
  assert.equal(airDiagnosis(advice({ state: 'unknown', available: false, temperature: null, humidity: null, co2: null }), window).text[0], 'Check that a SmartHomeShop sensor with CO2 or humidity is linked to this room and online.');

  // Its sensors are checked in Home Assistant, so the floor plan is not offered for them.
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.match(source, /\|\| !advice\.available && !needed && advice\.humidity == null && !advice\.co2_standing\);/);
});

test('a room whose window is needed says what is known of its own air', () => {
  const needed = { state: 'ok', recommended: false, reason: null, minutes: null, shared: plan(), co2: 640, co2_estimated: true, co2_standing: true };
  assert.deepEqual(airWindowOwn(advice(needed), window), ['The humidity in this room itself is fine.']);
  assert.deepEqual(airWindowOwn(advice({ ...needed, available: false, humidity: null }), window), ['Whether this room itself is in use is not known now, so its air is not judged.']);
  assert.deepEqual(airWindowOwn(advice({ ...needed, available: false, state: 'unknown', temperature: null, humidity: null, co2: null }), window), ['This room itself has no readings right now.']);
  for (const language of ['nl', 'de', 'fr', 'es']) {
    for (const text of ['The humidity in this room itself is fine.', 'Whether this room itself is in use is not known now, so its air is not judged.']) {
      assert.ok(PANEL_TRANSLATIONS[language][text], `${language}: ${text}`);
    }
  }
});

test('a pause does not hide the hint to air once it is cooler outside', () => {
  const hint = advice({ recommended: false, reason: 'cooling', minutes: null, outdoor_temperature: null, temperature: 27, snoozed_until: '2026-01-10T15:00:00Z' });
  assert.equal(airSnoozed(hint, NOW), false);
  assert.deepEqual(airBadge(hint, NOW), { label: 'Air when cooler outside', tone: 'info' });
  // A real request that is paused still says so.
  assert.equal(airSnoozed(advice({ snoozed_until: '2026-01-10T15:00:00Z' }), NOW), true);
});

test('the humidity help names the level at which a room asks for air', () => {
  // The humidity score reaches the action need this many points above the setting.
  const source = readFileSync(new URL('../../air_advice.py', import.meta.url), 'utf8');
  const anchors = source.match(/need_score\(humidity, target, target \+ (\d+), target \+ \d+\)/);
  assert.ok(anchors, 'humidity anchors not found');
  assert.equal(Number(anchors[1]), HUMIDITY_REQUEST_POINTS);
});

test('the room whose window a request needs says so while it does not ask itself', () => {
  const fresh = advice({ state: 'ok', recommended: false, shared: plan({ rooms: ['Bijkeuken', 'Gastentoilet'], asked: ['r38', 'r39'] }) });
  // What to do there is the headline, in red like the rooms that ask, and
  // the card sits next to them.
  assert.deepEqual(airHeadline(fresh, window, true), ['Open the window here for about {minutes} minutes to air {rooms}.', { rooms: ['Bijkeuken', 'Gastentoilet'], minutes: 9 }]);
  assert.deepEqual(airBadge(fresh, NOW, window), { label: 'Window needed', tone: 'urgent' });
  assert.equal(airUrgency(fresh, NOW, window), airUrgency(advice(), NOW));
  assert.deepEqual(airWindowOwn(fresh, window), ['The air in this room itself is fine.']);
  // Without a temperature only its CO2 is judged.
  assert.deepEqual(airWindowOwn({ ...fresh, temperature: null }, window), ['The CO2 in this room itself is fine.']);
  // Too little measured to judge its air: said so, not called fine.
  // Which one it lacks, as its own headline would say.
  assert.deepEqual(airWindowOwn({ ...fresh, available: false, co2: null, humidity: null, temperature: 21 }, window), ['This room itself reports only its temperature, so its air is not judged.']);
  assert.deepEqual(airWindowOwn({ ...fresh, available: false, co2: null, humidity: 60, temperature: null }, window), ['This room itself reports its humidity but not its temperature, so its air is not judged.']);
  assert.deepEqual(airWindowOwn({ ...fresh, state: 'unknown', available: false, co2: null, humidity: 60, temperature: null }, window), ['This room itself reports its humidity but not its temperature, so its air is not judged.']);
  assert.deepEqual(airWindowOwn({ ...fresh, available: false, co2: 900, humidity: null, temperature: 21 }, window), ['This room itself has too few measurements to judge its air.']);
  assert.deepEqual(airWindowNeeded(advice({ ...fresh, shared: plan({ minutes: 1 }) }), window), ['Open the window here for about 1 minute to air {rooms}.', { rooms: ['Bathroom'] }]);
  assert.deepEqual(airWindowNeeded(advice({ ...fresh, shared: plan({ minutes: null, cooling: true, rooms_cool: true }) }), window), ['Open the window here to cool {rooms}, for as long as it stays cooler outside.', { rooms: ['Bathroom'] }]);
  assert.deepEqual(airWindowNeeded(fresh, { ...window, route_windows: 2 }), ['Open the windows here for about {minutes} minutes to air {rooms}.', { rooms: ['Bijkeuken', 'Gastentoilet'], minutes: 9 }]);
  // The doors to the rooms behind it, as the message says.
  assert.deepEqual(airShared(fresh, window), ['Keep the doors to {rooms} open too, so they are aired as well.', { rooms: ['Bijkeuken', 'Gastentoilet'] }]);
  // Better kept closed itself: still asked, and told to close it again, and why.
  const warm = advice({ ...fresh, state: 'keep_closed', outdoor_temperature: 27, temperature: 25 });
  assert.deepEqual(airHeadline(warm, window, true)[0], 'Open the window here for about {minutes} minutes to air {rooms}.');
  assert.deepEqual(airWindowOwn(warm, window), ['Afterwards, close the window again: it is warmer outside.']);
  // Cooler outside, but not by enough to help: not "warmer outside".
  const mild = advice({ ...warm, outdoor_temperature: 25, temperature: 26 });
  assert.deepEqual(airWindowOwn(mild, { ...window, route_windows: 2 }), ['Afterwards, close the windows again: the outdoor air is not cool enough to help yet.']);
  assert.deepEqual(airWindowOwn(advice({ ...fresh, state: 'wait' }), window), ['Afterwards, close the window again: the outdoor air would not dry this room now.']);
  // Without the route it is the room's own badge.
  assert.deepEqual(airBadge(fresh, NOW), { label: 'Air is fine', tone: 'good' });
  // Asking itself, airing, or without a window: the other lines say it.
  assert.equal(airWindowNeeded(advice({ shared: plan() }), window), null);
  assert.equal(airWindowNeeded(advice({ ...fresh, airing: { started: '2026-01-10T11:55:00Z' } }), window), null);
  assert.equal(airWindowNeeded(fresh, { has_window: false, via_names: ['Bedroom'] }), null);
  assert.equal(airWindowNeeded(advice({ ...fresh, shared: plan({ asked: [] }) }), window), null);
  // Paused on its own while the rooms behind it ask (only rooms that are
  // not paused ask): the request is on, so its window is still needed.
  const pausedAlone = advice({ ...fresh, snoozed_until: '2026-01-10T13:00:00Z' });
  assert.equal(airWindowIsNeeded(pausedAlone, window), true);
  assert.equal(airSnoozed(pausedAlone, NOW, window), false);
  assert.deepEqual(airBadge(pausedAlone, NOW, window), { label: 'Window needed', tone: 'urgent' });
  // Also when it would ask itself: its own pause does not hide the window.
  const askingAlone = advice({ ...fresh, state: 'air', recommended: false, minutes: 6, snoozed_until: '2026-01-10T13:00:00Z' });
  assert.equal(airWindowIsNeeded(askingAlone, window), true);
  assert.equal(airSnoozed(askingAlone, NOW, window), false);
  assert.deepEqual(airBadge(askingAlone, NOW, window), { label: 'Window needed', tone: 'urgent' });
  assert.deepEqual(airHeadline(askingAlone, window, true)[0], 'Open the window here for about {minutes} minutes to air {rooms}.');
  assert.deepEqual(airWindowOwn(askingAlone, window), ['This room needs fresh air too. Its own reminders are paused until {time}.', { time: askingAlone.snoozed_until }]);
  // Not paused, it asks itself and opens the window anyway.
  assert.equal(airWindowIsNeeded(advice({ ...askingAlone, recommended: true, snoozed_until: null }), window), false);
  // Paused together with that request: nobody asks, so nothing is shared;
  // the pause holds the request back, so it is paused like the rooms behind it.
  const pausedWith = advice({ state: 'ok', recommended: false, snoozed_until: '2026-01-10T13:00:00Z', paused_request: true, action_rooms: ['Bijkeuken', 'Gastentoilet'] });
  assert.equal(airWindowIsNeeded(pausedWith, window), false);
  assert.equal(airSnoozed(pausedWith, NOW, window), true);
  assert.deepEqual(airBadge(pausedWith, NOW, window), { label: 'Paused', tone: 'muted' });
  assert.equal(airUrgency(pausedWith, NOW, window), airUrgency(advice({ snoozed_until: '2026-01-10T13:00:00Z' }), NOW));
  // Once the rooms behind it are fresh, the pause holds nothing back.
  assert.equal(airSnoozed({ ...pausedWith, paused_request: false }, NOW, window), false);
  // An airing paused with others is still an airing.
  assert.equal(airSnoozed({ ...pausedWith, state: 'airing', airing: { started: '2026-01-10T11:55:00Z' } }, NOW, window), false);
  // The pause over: its own state again.
  assert.equal(airSnoozed(pausedWith, Date.parse('2026-01-10T13:30:00Z'), window), false);
});

test('a brief airing and the longest airing time close with their own words', () => {
  const airing = { started: '2026-01-10T11:50:00Z', source: 'window', elapsed_minutes: 7, planned_minutes: 6, remaining_minutes: null, replaced: 0.5, cooled: null };
  const brief = advice({ state: 'close_window', recommended: false, close_reason: 'brief', airing: { ...airing, brief: 'humid' } });
  assert.deepEqual(airHeadline(brief, window, true), ['The planned time is over. Close the window now.']);
  assert.deepEqual(airBadge(brief, NOW), { label: 'Time to close', tone: 'warn' });
  assert.deepEqual(airLimit(brief, 2), ['Kept short because the outdoor air is more humid.']);
  // Closed for another room that is already dry.
  const fromOther = advice({ ...brief, airing, close_from: { room_name: 'Bathroom', cooled: null, brief: 'dry' } });
  assert.deepEqual(airLimit(fromOther, 2), ['Kept short because the air in {room} is already dry.', { room: 'Bathroom' }]);
  // Ended by the maximum: it was planned at exactly that time.
  const longest = advice({ state: 'close_window', recommended: false, close_reason: 'limit', airing: { ...airing, planned_minutes: 30, limited_by: 'maximum' } });
  assert.deepEqual(airHeadline(longest, window, true), ['This airing has reached the maximum of {minutes} minutes. Close the window now to keep the warmth in. Air again a little later.', { minutes: 30 }]);
  const longer = advice({ ...longest, airing: { ...longest.airing, planned_minutes: 45 } });
  assert.deepEqual(airHeadline(longer, window, true)[1], { minutes: 45 });
});

test('the line that says why an airing is kept short has an icon for its reason', () => {
  assert.equal(airLimitIcon(['Kept short because the outdoor air is more humid.']), 'mdi:water-percent');
  assert.equal(airLimitIcon(['Kept short because the air is already dry.']), 'mdi:water-percent');
  assert.equal(airLimitIcon(['Kept short because it is warmer outside.']), 'mdi:thermometer-high');
  assert.equal(airLimitIcon(['Kept short so the room does not cool down more than {drop} degrees.', { drop: '2' }]), 'mdi:thermometer-chevron-down');
});

// The cases the integration runs as well (tests/test_air_geometry.py): the
// settings repeat its route search for choices that are not saved yet.
const routeCases = JSON.parse(readFileSync(new URL('../../../../tests/fixtures/air_routes.json', import.meta.url), 'utf8')).cases;
const routeRooms = item => item.rooms.map(room => ({
  id: room.id,
  doors: room.doors,
  windows: room.plan.windows,
  drawn: room.plan.windows_drawn,
  area: room.plan.opening_area_m2,
  mode: room.settings?.window_mode ?? 'auto',
  via: room.settings?.via_room_ids ?? [],
}));

test('the settings find the same route for a room as the integration', () => {
  assert.ok(routeCases.length >= 18);
  for (const item of routeCases) {
    const rooms = routeRooms(item);
    assert.deepEqual(rooms.map(room => room.id).sort(), Object.keys(item.routes).sort(), item.name);
    for (const room of rooms) {
      const route = airRoute(room.id, rooms);
      assert.deepEqual(
        { has_window: route.hasWindow, via: route.via, doors_away: route.doorsAway, source: route.source },
        item.routes[room.id],
        `${item.name}: ${room.id}`,
      );
      assert.equal(route.missing, !route.hasWindow && !route.via.length, `${item.name}: ${room.id}`);
      // What the doors give is the route of "No window that opens" with no
      // room ticked, whatever is chosen for the room now.
      const bare = rooms.map(other => (other.id === room.id ? { ...other, mode: 'none', via: [] } : other));
      assert.deepEqual(airDoorRoute(room.id, rooms), airRoute(room.id, bare).via, `${item.name}: ${room.id}`);
    }
  }
});

test('the boxes under Aired through keep their place when one is ticked', () => {
  // A bedroom whose doors give the landing and the kitchen; the bathroom is
  // behind a door without a window, the attic and the study are further off.
  const rooms = [
    { id: 'bedroom', opens: false },
    { id: 'attic', opens: true },
    { id: 'bathroom', opens: false },
    { id: 'kitchen', opens: true },
    { id: 'landing', opens: true },
    { id: 'study', opens: true },
  ];
  const base = { roomId: 'bedroom', rooms, doors: ['landing', 'bathroom'], doorRoute: ['landing', 'kitchen'], current: [], opened: [], kept: [] };
  const blank = airViaChoices(base);
  // The rooms the help names come first, in its order; the room itself and
  // a room without a window that opens are not offered.
  assert.deepEqual(blank.near, ['landing', 'kitchen']);
  assert.deepEqual(blank.all, ['landing', 'kitchen', 'attic', 'study']);
  // Ticking the kitchen, or the landing, moves and removes nothing.
  for (const kept of [['kitchen'], ['landing'], ['kitchen', 'landing']]) {
    assert.deepEqual(airViaChoices({ ...base, kept }), blank, kept.join());
  }
  // A room ticked from the whole list keeps its place there.
  const study = airViaChoices({ ...base, kept: ['study'] });
  assert.deepEqual(study.all, blank.all);
  assert.deepEqual(study.near, ['landing', 'kitchen', 'study']);
  // A room ticked when the settings opened that has no window that opens
  // stays listed, also once it is unticked: its box does not go away under
  // the pointer. It stands with the rooms by the doors, before the rest.
  const closed = airViaChoices({ ...base, opened: ['bathroom'], kept: ['bathroom'] });
  assert.deepEqual(closed.near, ['landing', 'kitchen', 'bathroom']);
  assert.deepEqual(closed.all, ['landing', 'kitchen', 'bathroom', 'attic', 'study']);
  assert.deepEqual(airViaChoices({ ...base, opened: ['bathroom'], kept: ['bathroom', 'attic'] }).all, closed.all);
  // The rooms it is aired through as saved follow the rooms by its doors.
  const saved = airViaChoices({ ...base, current: ['study'], opened: ['study'], kept: ['study'] });
  assert.deepEqual(saved.near, ['landing', 'kitchen', 'study']);
  assert.deepEqual(saved.all, ['landing', 'kitchen', 'study', 'attic']);
  // A room a door leads to that the doors do not air it through (the hall
  // behind the landing, say) stands before the rooms no door leads to.
  const hall = airViaChoices({ ...base, rooms: [...rooms, { id: 'hall', opens: true }], doors: ['landing', 'bathroom', 'hall'] });
  assert.deepEqual(hall.near, ['landing', 'kitchen', 'hall']);
  assert.deepEqual(hall.all, ['landing', 'kitchen', 'hall', 'attic', 'study']);
  // Show all rooms only adds rooms below the ones listed: with the ticks as
  // they were when the settings opened, the short list is the start of the
  // whole one.
  for (const listed of [blank, closed, saved, hall]) {
    assert.deepEqual(listed.all.slice(0, listed.near.length), listed.near);
  }
  // No door and nothing ticked: nothing is near, so the whole list is offered.
  assert.deepEqual(airViaChoices({ ...base, doors: [], doorRoute: [] }).near, []);
});

test('a tapped phone message leads to the card of its room once', () => {
  // The messages open the panel with the room in its address.
  assert.equal(airLinkedRoom('?air=bedroom'), 'bedroom');
  assert.equal(airLinkedRoom('?edit=1&air=room%201%26x%3D%2Fy'), 'room 1&x=/y');
  assert.equal(airLinkedRoom(''), null);
  assert.equal(airLinkedRoom('?energy-settings=automations'), null);
  // Taken out of the address once read, with the rest left as it was.
  assert.equal(airWithoutLink('?air=bedroom'), '');
  assert.equal(airWithoutLink('?edit=1&air=bedroom'), '?edit=1');
  assert.equal(airWithoutLink('?edit=1'), '?edit=1');
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.ok(source.includes("window.addEventListener('location-changed', this._onLocation);"));
  assert.ok(source.includes("window.removeEventListener('location-changed', this._onLocation);"));
  assert.ok(source.includes("window.history.replaceState(window.history.state, '', `${window.location.pathname}${airWithoutLink(window.location.search)}${window.location.hash}`);"));
  // The card comes into view once the advice is there, with the keyboard
  // on the name of the room; the section when that room is gone.
  assert.ok(source.includes("let target = heading?.closest<HTMLElement>('[data-room-card]') ?? null;"));
  assert.ok(source.includes("target ??= this.renderRoot.querySelector<HTMLElement>('.section-header');"));
  assert.ok(source.includes("focus ??= this.renderRoot.querySelector<HTMLElement>('h2.section-title');"));
  assert.ok(source.includes("const show = (): void => { if (target.offsetHeight) target.scrollIntoView({ block: 'center' }); };"));
  assert.ok(source.includes('focus?.focus({ preventScroll: true });'));
  // A room whose advice was turned off since: the line that says so.
  assert.ok(source.includes('const off = heading ? undefined : this._overview?.rooms.find(room => room.room_id === roomId && !room.settings.enabled);'));
  assert.ok(source.includes('this._gone = { id: off.room_id, name: off.room_name };'));
  assert.ok(source.includes("target = focus = this.renderRoot.querySelector<HTMLElement>('[data-air-gone]');"));
  // Not behind open settings: the card waits until they close, by Cancel
  // (which loads the advice again) or by a save.
  assert.ok(source.includes('if (this._linked === null || !this._overview || this._dialog) return;'));
  assert.match(source, /this\._restoreFocus\(\);\n      \/\/ A message tapped while the settings were open now shows its card\.\n      void this\._showLinked\(\);/);
  // Advice that comes back by itself after a failed first load leaves the
  // page where it is; after Try again the card is shown.
  assert.match(source, /if \(recovering && !onRetry\) this\._linked = null;\n      void this\._showLinked\(\);/);
  // Kept in view while the page above still loads, until the user scrolls
  // or presses something (a click too: assistive technology sends no pointer
  // or key event), and only while the card or the line is still shown.
  assert.ok(source.includes('const observer = new ResizeObserver(show);'));
  assert.ok(source.includes("const moves = ['wheel', 'touchstart', 'pointerdown', 'keydown', 'click'];"));
  // From another page of the panel, the Dashboard is shown first.
  const shell = readFileSync(new URL('../src/index.ts', import.meta.url), 'utf8');
  assert.ok(shell.includes("if (airLinkedRoom(window.location.search) !== null && this._currentPage !== 'dashboard') this._navigateTo('dashboard');"));
  assert.ok(shell.includes("window.addEventListener('location-changed', this._handleLocationChanged);"));
});

test('the limit of a list is said above its boxes', () => {
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  // Under the help and before the first box, so it is in view with a long
  // list too: the rooms a room is aired through, the phones, the contacts.
  assert.match(source, /<small class="help" id="air-via-\$\{id\}-help">\$\{viaHelp\}<\/small>\n\s+\$\{this\._limitLine\(`air-via-\$\{id\}-limit`, AIR_MAX_VIA_ROOMS, viaCapped, viaFull\)\}\n\s+<div class="checks" data-via-checks>/);
  assert.match(source, /\$\{this\._limitLine\('air-phones-limit', AIR_MAX_PHONES, phonesCapped, phonesFull\)\}\n\s+<div class="checks" role="group" aria-label=\$\{this\._t\('Chosen phones'\)\}/);
  assert.match(source, /\$\{this\._limitLine\(`air-contacts-\$\{id\}-limit`, AIR_MAX_CONTACTS, contactsCapped, contactsFull\)\}\n\s+<div class="checks" role="group" aria-label=\$\{this\._t\('Chosen contacts'\)\}/);
  // Each group has the line once, and it stays a live region that is always there.
  assert.equal(source.split('this._limitLine(').length - 1, 3);
  // Only for a list longer than what can be ticked: a list that can be
  // ticked whole gets no line when its last box is ticked.
  assert.ok(source.includes('if (!capped) return html`<small class="limit" id=${id} role="status"></small>`;'));
  // The boxes under it keep their place when the group fills up: the longer
  // text is in the line from the start, unseen, and sets its height.
  assert.ok(source.includes('<span class="limit-room" aria-hidden="true">${this._limitText(max, true)}</span><span id=${id} role="status">${this._limitText(max, full)}</span>'));
  assert.ok(source.includes('.limit > span { grid-area: 1 / 1; }'));
  assert.ok(source.includes('.limit-room { visibility: hidden; }'));
  // The group points at what the line says, and only when it says something.
  assert.ok(source.includes("phonesCapped ? 'air-phones-limit' : ''"));
  assert.ok(source.includes("${viaCapped ? ` air-via-${id}-limit` : ''}"));
  assert.ok(source.includes('aria-describedby=${contactsCapped ? `air-contacts-${id}-limit` : nothing}'));
  assert.ok(!source.includes('Capped || '));
});

test('the line of a room turned off leads an administrator to its settings', () => {
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  // Only for an administrator, and only while the room is still there.
  assert.ok(source.includes('const goneKnown = Boolean(gone && overview.rooms.some(room => room.room_id === gone.id));'));
  assert.ok(source.includes("${gone && admin && goneKnown ? html` <button class=\"link\" type=\"button\" data-gone-settings @click=${() => this._openSettings(gone.id)}>${this._t('Open the room settings')}</button>` : nothing}"));
  // The live region is there before the sentence is, and holds the text
  // only: the link comes after it, so it is not read out as part of the news.
  // Someone who is not an administrator is told who can turn it on again.
  assert.ok(source.includes("<span><span role=\"status\">${gone ? `${this._t('Air advice was turned off for {room}.', { room: gone.name })}${!admin && goneKnown ? ` ${this._t('Ask an administrator to turn it on.')}` : ''}` : nothing}</span>${gone && admin"));
  assert.ok(source.includes("<div class=${gone ? 'status info' : 'gone-slot'} tabindex=${gone ? '-1' : nothing} ?data-air-gone=${Boolean(gone)}>"));
  // The focus ring of the link stays clear of the full stop before it.
  assert.ok(source.includes('.status[data-air-gone] .link { font-size: inherit; }'));
  assert.ok(source.includes('.status[data-air-gone] .link:focus-visible { outline-offset: 0; }'));
});

test('Show all rooms hands the keyboard to a box that takes it', () => {
  // Two rooms were listed; the first one added can be ticked.
  assert.equal(airFirstOpenBox([false, false, false, false], 2), 2);
  // An added room that cannot be ticked is passed over.
  assert.equal(airFirstOpenBox([false, false, true, false], 2), 3);
  // As many ticked as can be: no added box can be ticked, so the first
  // box that can be used, a ticked one.
  assert.equal(airFirstOpenBox([true, false, false, true, true, true], 3), 1);
  // Nothing was listed before: the first box.
  assert.equal(airFirstOpenBox([false, false], 0), 0);
  // No box can be used at all.
  assert.equal(airFirstOpenBox([true, true], 1), -1);
  assert.equal(airFirstOpenBox([], 0), -1);
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  assert.ok(source.includes('const next = airFirstOpenBox(boxes.map(box => box.disabled), shown);'));
  assert.ok(source.includes("(boxes[next] ?? this.renderRoot.querySelector<HTMLElement>('.dialog'))?.focus();"));
  assert.ok(source.includes('@click=${() => this._showAllVia(id, others.length)}'));
});

test('an error is said in the text colour, with red on its icon', () => {
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  // Small red text on a red tint is too faint: no rule colours the sentence.
  assert.ok(!/\.error\s*\{[^}]*color:/.test(source.replace(/\.status\.error ha-icon \{[^}]*\}/, '')));
  assert.ok(source.includes('.status.error ha-icon { color: var(--error-color, #ef4444); }'));
  // The alerts of the section and of the settings footer use the same notice as the cards.
  assert.ok(source.includes('<p class="status error section-error" role="alert"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>${this._error}</span></p>'));
  assert.ok(source.includes('<p class="status error" role="alert"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>${this._dialogError}</span></p>'));
});

test('a box in the settings shows where the keyboard is', () => {
  const source = readFileSync(new URL('../src/components/air-advice.ts', import.meta.url), 'utf8');
  // Every control gets the ring; a text field swaps it for its line.
  assert.ok(source.includes('button:focus-visible, select:focus-visible, input:focus-visible, summary:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; }'));
  assert.ok(source.includes('.field select:focus-visible, .field input:not([type="checkbox"]):focus-visible { outline: none; border-bottom: 2px solid var(--shs-primary); }'));
  // No rule takes the ring off a box: a native box draws no line to show it on.
  const rules = source.match(/[^{}]*\{[^{}]*outline:\s*none[^{}]*\}/g) ?? [];
  for (const rule of rules) {
    const selector = rule.slice(0, rule.indexOf('{'));
    for (const part of selector.split(',')) {
      if (/\binput\b/.test(part)) assert.ok(part.includes(':not([type="checkbox"])'), part.trim());
    }
  }
});

test('the help under Aired through says what a save does', () => {
  const room = (id, doors, windows, mode = 'auto', via = []) => ({ id, doors, windows, drawn: windows, area: windows * 0.8, mode, via });
  const help = (rooms, id = 'toilet', doorsNow = false) => {
    const route = airRoute(id, rooms);
    const ticked = rooms.find(item => item.id === id).via;
    const blank = airRoute(id, rooms.map(item => (item.id === id ? { ...item, via: [] } : item)));
    return airViaHelp(route, blank, ticked, blank.via.map(name => name.toUpperCase()), doorsNow);
  };
  const nowDoors = ['Now aired through {rooms}, from the doors in the floor plan. Tick rooms to choose yourself.', { rooms: ['HALL'] }];
  const blankDoors = ['Leave blank to air it through {rooms}, from the doors in the floor plan.', { rooms: ['HALL'] }];
  // A toilet behind a hall with a window; the living room has one too.
  const home = (via = [], mode = 'auto', hall = 'auto') => [
    room('toilet', ['hall'], 0, mode, via),
    room('hall', ['toilet', 'living'], 1, hall),
    room('living', ['hall'], 2),
  ];
  // Aired by its doors as saved, and a save leaves it so.
  assert.deepEqual(help(home(), 'toilet', true), nowDoors);
  // The same route, but not what is saved yet.
  assert.deepEqual(help(home()), blankDoors);
  // The living room ticked: unticking it gives the hall again.
  assert.deepEqual(help(home(['living'])), blankDoors);
  assert.deepEqual(help(home(['living']), 'toilet', true), blankDoors);

  // No room behind its doors has a window that opens.
  const alone = (via = [], living = 'auto') => [
    room('toilet', [], 0, 'none', via),
    room('living', [], 2, living),
  ];
  assert.deepEqual(help(alone()), ['No room with a window that opens was found behind its doors. Choose the room it is aired through.']);
  // A ticked room airs it: without it nothing does.
  assert.deepEqual(help(alone(['living'])), ['If you leave this blank, nothing airs it: no room behind its doors has a window that opens.']);
  // The ticked room has no window that opens: it airs nothing, as said for no tick.
  assert.deepEqual(help(alone(['living'], 'none')), help(alone([], 'none')));

  // A home without any window drawn: a window is taken for granted.
  const bare = (via = []) => [room('toilet', [], 0, 'auto', via), room('living', [], 0, 'window')];
  assert.deepEqual(help(bare()), ['The advice assumes a window here. Tick a room with a window that opens to air it through.']);
  assert.deepEqual(help(bare(['living'])), ['If you leave this blank, the advice assumes a window here.']);

  // A window of its own in the floor plan, with a room ticked from before
  // it was drawn: the tick wins until it is taken away.
  const own = (via = []) => [room('toilet', [], 1, 'auto', via), room('living', [], 2)];
  assert.equal(airRoute('toilet', own(['living'])).hasWindow, false);
  assert.deepEqual(help(own(['living'])), ['Leave blank to use its own window from the floor plan.']);
  assert.deepEqual(help(own()), ['Its own window from the floor plan is used. Tick a room to air it through that room instead.']);
});

test('open settings catch up with a save from another dialog and keep what was changed here', () => {
  const loaded = { enabled: true, window_mode: 'auto', via_room_ids: [], window_entities: ['binary_sensor.a'], humidity_target: null };
  // Nothing changed here: what is stored now is shown, and the next save starts from it.
  const stored = { ...loaded, window_mode: 'none', via_room_ids: ['hall'] };
  const untouched = airRebase({ ...loaded }, { ...loaded }, stored);
  assert.deepEqual(untouched, { local: stored, base: stored });
  assert.notEqual(untouched.local, stored);
  assert.notEqual(untouched.local.via_room_ids, untouched.base.via_room_ids);
  // Changed here: that stays, with what it was loaded as, so a save still
  // sends it as a change; the rest follows what is stored.
  const edited = { ...loaded, via_room_ids: ['living'], humidity_target: 55 };
  const mixed = airRebase(edited, { ...loaded }, stored);
  assert.deepEqual(mixed.local, { ...stored, via_room_ids: ['living'], humidity_target: 55 });
  assert.deepEqual(mixed.base, { ...stored, via_room_ids: [], humidity_target: null });
  // Nested settings go field by field, a list as a whole.
  const home = { humidity_target: 60, notify: { enabled: true, services: ['a', 'b'], quiet: { start: '22:00', end: '07:00' } } };
  const mine = { humidity_target: 60, notify: { enabled: true, services: ['a'], quiet: { start: '23:00', end: '07:00' } } };
  const theirs = { humidity_target: 58, notify: { enabled: false, services: ['a', 'b', 'c'], quiet: { start: '22:00', end: '06:00' } } };
  const merged = airRebase(mine, home, theirs);
  assert.deepEqual(merged.local, { humidity_target: 58, notify: { enabled: false, services: ['a'], quiet: { start: '23:00', end: '06:00' } } });
  assert.deepEqual(merged.base, { humidity_target: 58, notify: { enabled: false, services: ['a', 'b'], quiet: { start: '22:00', end: '06:00' } } });
  // A setting only this dialog knows stays; one that is new in what is stored comes along.
  const extra = airRebase({ a: 1, mine: 2 }, { a: 1, mine: 2 }, { a: 1, theirs: 3 });
  assert.deepEqual(extra, { local: { a: 1, mine: 2, theirs: 3 }, base: { a: 1, mine: 2, theirs: 3 } });
});

test('the route in the settings follows a window taken away and put back before saving', () => {
  // Toilet, behind the hall, behind the living room; both have a window.
  const home = mode => [
    { id: 'toilet', doors: ['hall'], windows: 0, drawn: 0, area: 0, mode: 'auto', via: [] },
    { id: 'hall', doors: ['living', 'toilet'], windows: 1, drawn: 1, area: 0.6, mode, via: [] },
    { id: 'living', doors: ['hall'], windows: 2, drawn: 2, area: 2.4, mode: 'auto', via: [] },
  ];
  assert.deepEqual(airRoute('toilet', home('auto')).via, ['hall']);
  // The hall set to "No window that opens": the next room by the doors.
  const without = airRoute('toilet', home('none'));
  assert.deepEqual([without.via, without.doorsAway, without.missing], [['living'], 2, false]);
  assert.deepEqual(airRoute('hall', home('none')).via, ['living']);
  // Put back, by the floor plan or by hand: the hall airs it again.
  assert.deepEqual(airRoute('toilet', home('auto')).via, ['hall']);
  assert.deepEqual(airRoute('toilet', home('window')).via, ['hall']);
  // The living room closed as well: nothing is left to air either through.
  const closed = home('none').map(room => (room.id === 'living' ? { ...room, mode: 'none' } : room));
  assert.equal(airRoute('toilet', closed).hasWindow, true);
  assert.equal(airRoute('toilet', closed).source, 'assumed');
  assert.equal(airRoute('hall', closed).missing, true);
  assert.deepEqual(airDoorRoute('hall', closed), []);
  // A room ticked for the toilet wins while a window opens there, and is
  // passed over once it does not: the doors decide again.
  const ticked = mode => home('auto').map(room => (room.id === 'toilet' ? { ...room, mode: 'none', via: ['living'] } : room.id === 'living' ? { ...room, mode } : room));
  assert.deepEqual(airRoute('toilet', ticked('auto')).via, ['living']);
  assert.deepEqual(airDoorRoute('toilet', ticked('auto')), ['hall']);
  assert.deepEqual(airRoute('toilet', ticked('none')).via, ['hall']);
  // A room that is not in the overview has nothing to say.
  assert.deepEqual(airDoorRoute('gone', home('auto')), []);
});
