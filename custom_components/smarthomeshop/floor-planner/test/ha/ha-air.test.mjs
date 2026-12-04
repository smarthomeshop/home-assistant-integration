import test from 'node:test';
import assert from 'node:assert/strict';
import { airRoomNotes, airText } from '../../src/ha/ha-air.js';

const NOW = Date.parse('2026-01-10T12:00:00Z');
// Dashes, curly quotes and the ellipsis sign, which the texts must not contain.
const typographic = new RegExp(`[${String.fromCodePoint(0x2013, 0x2014, 0x2018, 0x2019, 0x201c, 0x201d, 0x2026)}]`);
const advice = (overrides = {}) => ({ state: 'ok', need: 10, recommended: false, minutes: null, airing: null, snoozed_until: null, ...overrides });
const overview = rooms => ({
    settings: { enabled: true },
    rooms: Object.entries(rooms).map(([room_id, entry]) => ({ room_id, settings: { enabled: true }, advice: entry })),
});

test('only rooms with something to do get a line', () => {
    const notes = airRoomNotes(overview({
        fine: advice(),
        stale: advice({ state: 'air', need: 70, recommended: true, minutes: 6 }),
        damp: advice({ state: 'air', need: 96, recommended: true, minutes: 4 }),
        dry: advice({ state: 'air_briefly', need: 62, recommended: true, minutes: 3 }),
        hot: advice({ state: 'air', need: 70, recommended: true }),
        waiting: advice({ state: 'wait', need: 70 }),
        unknown: null,
    }), 'en', NOW);
    assert.deepEqual(notes, {
        // The same colour as the dashboard badge: Air now is always urgent.
        stale: { text: 'Air now, 6 min', tone: 'urgent' },
        damp: { text: 'Air now, 4 min', tone: 'urgent' },
        dry: { text: 'Air briefly, 3 min', tone: 'warn' },
        hot: { text: 'Air now', tone: 'urgent' },
    });
});

test('an airing shows how far it is and when the window can close', () => {
    const notes = airRoomNotes(overview({
        open: advice({ state: 'airing', airing: { elapsed_minutes: 2.6, planned_minutes: 7 } }),
        noticed: advice({ state: 'airing', airing: { elapsed_minutes: 4, planned_minutes: null } }),
        done: advice({ state: 'aired_enough', airing: { elapsed_minutes: 8, planned_minutes: 7 } }),
        cold: advice({ state: 'close_window', airing: { elapsed_minutes: 15, planned_minutes: 5 } }),
        summer: advice({ state: 'keep_closed', need: 80 }),
    }), 'nl', NOW);
    assert.deepEqual(notes, {
        open: { text: 'Aan het luchten, 3 van 7 min', tone: 'active' },
        noticed: { text: 'Aan het luchten, 4 min', tone: 'active' },
        done: { text: 'Genoeg gelucht', tone: 'good' },
        cold: { text: 'Raam dichtdoen', tone: 'urgent' },
        summer: { text: 'Ramen dicht houden', tone: 'info' },
    });
});

test('paused advice, rooms that are off and a home without advice stay quiet', () => {
    const asking = advice({ state: 'air', need: 70, recommended: true, minutes: 6 });
    assert.deepEqual(airRoomNotes(overview({ a: { ...asking, recommended: false, snoozed_until: '2026-01-10T13:00:00Z' } }), 'en', NOW), {});
    assert.deepEqual(airRoomNotes(overview({ a: { ...asking, snoozed_until: '2026-01-10T11:00:00Z' } }), 'en', NOW),
        { a: { text: 'Air now, 6 min', tone: 'urgent' } });
    const off = overview({ a: asking });
    off.rooms[0].settings.enabled = false;
    assert.deepEqual(airRoomNotes(off, 'en', NOW), {});
    assert.deepEqual(airRoomNotes({ ...overview({ a: asking }), settings: { enabled: false } }, 'en', NOW), {});
    assert.deepEqual(airRoomNotes(undefined, 'en', NOW), {});
    assert.deepEqual(airRoomNotes({ settings: { enabled: true } }, 'en', NOW), {});
});

test('the lines are translated in every supported language', () => {
    const keys = Object.keys(airText('en')).sort();
    for (const language of ['nl', 'en', 'de', 'fr', 'es']) {
        const text = airText(language);
        assert.deepEqual(Object.keys(text).sort(), keys);
        for (const key of keys) {
            assert.ok(text[key].trim(), `${language}.${key}`);
            // Plain characters only, as everywhere in the planner.
            assert.doesNotMatch(text[key], typographic, `${language}.${key}`);
        }
        assert.match(text.air, /\{minutes\}/);
        assert.match(text.brief, /\{minutes\}/);
        assert.match(text.airing, /\{elapsed\}.*\{planned\}/);
        assert.match(text.airingOpen, /\{elapsed\}/);
    }
    assert.equal(airText('it'), airText('en'));
});

test('a regional language falls back to its base language', () => {
    assert.equal(airText('nl-BE'), airText('nl'));
    assert.equal(airText('pt-BR'), airText('en'));
    assert.equal(airText(undefined), airText('en'));
});

test('a room without a window says where to air it, or that it needs a way', () => {
    const asking = advice({ state: 'air', need: 70, recommended: true, minutes: 8 });
    const notes = airRoomNotes({
        settings: { enabled: true },
        rooms: [
            { room_id: 'bath', settings: { enabled: true }, advice: asking, plan: { has_window: false, via_names: ['Hall'] } },
            { room_id: 'cellar', settings: { enabled: true }, advice: asking, plan: { has_window: false, via_names: [], route_missing: true } },
            { room_id: 'hot', settings: { enabled: true }, advice: { ...asking, minutes: null }, plan: { has_window: false, via_names: ['Hall'] } },
        ],
    }, 'en', NOW);
    assert.deepEqual(notes, {
        bath: { text: 'Air via Hall, 8 min', tone: 'urgent' },
        cellar: { text: 'Needs fresh air', tone: 'urgent' },
        hot: { text: 'Air via Hall', tone: 'urgent' },
    });
});

test('closing names the room whose window is open', () => {
    const via = { has_window: false, via_names: ['Hall'] };
    const notes = airRoomNotes({
        settings: { enabled: true },
        rooms: [
            { room_id: 'done', settings: { enabled: true }, advice: advice({ state: 'aired_enough' }), plan: via },
            { room_id: 'cold', settings: { enabled: true }, advice: advice({ state: 'close_window', close_reason: 'cooled' }), plan: via },
            { room_id: 'limit', settings: { enabled: true }, advice: advice({ state: 'close_window', close_reason: 'limit' }), plan: via },
        ],
    }, 'en', NOW);
    assert.deepEqual(notes, {
        done: { text: 'Aired enough, close the window in Hall', tone: 'good' },
        cold: { text: 'Close the window in Hall', tone: 'urgent' },
        limit: { text: 'Time to close the window in Hall', tone: 'warn' },
    });
});

test('an airing past its time and a planned stop read differently', () => {
    const notes = airRoomNotes(overview({
        longer: advice({ state: 'airing', airing: { elapsed_minutes: 9, planned_minutes: 7, extended: true } }),
        planned: advice({ state: 'close_window', close_reason: 'limit' }),
    }), 'en', NOW);
    assert.deepEqual(notes, {
        longer: { text: 'Not fresh yet, keep it open', tone: 'active' },
        planned: { text: 'Time to close', tone: 'warn' },
    });
});

test('advice that could not be updated stays off the plan', () => {
    const asking = advice({ state: 'air', need: 70, recommended: true, minutes: 6 });
    assert.deepEqual(airRoomNotes({ ...overview({ a: asking }), available: false }, 'en', NOW), {});
    assert.deepEqual(airRoomNotes({ ...overview({ a: asking }), available: true }, 'en', NOW),
        { a: { text: 'Air now, 6 min', tone: 'urgent' } });
});
