import test from 'node:test';
import assert from 'node:assert/strict';
import { airList, airNotesSpoken, airRoomNotes as roomNotesWithShort, airText } from '../../src/ha/ha-air.js';

// The lines as shown; their short forms are checked on their own.
const airRoomNotes = (...args) => Object.fromEntries(Object.entries(roomNotesWithShort(...args)).map(([id, { text, tone }]) => [id, { text, tone }]));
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
        unsure: advice({ state: 'wait', need: 70, outdoor_humidity_assumed: true }),
        unknown: null,
    }), 'en', NOW);
    assert.deepEqual(notes, {
        // The same colour as the dashboard badge: Air now is always urgent.
        stale: { text: 'Air now, 6 min', tone: 'urgent' },
        damp: { text: 'Air now, 4 min', tone: 'urgent' },
        dry: { text: 'Air briefly, 3 min', tone: 'warn' },
        hot: { text: 'Air now', tone: 'urgent' },
        // Airing would not dry it: said once, in the calm colour.
        waiting: { text: 'Airing will not dry it now', tone: 'info' },
        unsure: { text: 'Airing may not dry it now', tone: 'info' },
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
        done: { text: 'Genoeg gelucht, raam dichtdoen', tone: 'good' },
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
        cellar: { text: 'Needs fresh air, leave the door open', tone: 'urgent' },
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
        // With who is in the room too little fresh air comes in through
        // the window: the plan says what helps, as the card does, not only
        // to wait.
        stuck: advice({ state: 'airing', airing: { elapsed_minutes: 34, planned_minutes: 30, extended: true, unreachable: true } }),
        // Only past its time: until then the airing counts as any other.
        early: advice({ state: 'airing', airing: { elapsed_minutes: 12, planned_minutes: 30, extended: false, unreachable: true } }),
        // The heating closes it before the air is fresh: still to keep open.
        warmth: advice({ state: 'airing', airing: { elapsed_minutes: 15, planned_minutes: 11, extended: true, closes_first: true, remaining_minutes: 7 } }),
        // Too little fresh air comes in until then: opening it wider is
        // what helps in the minutes that are left, as the card says.
        widerWarmth: advice({ state: 'airing', airing: { elapsed_minutes: 15, planned_minutes: 11, extended: true, closes_first: true, remaining_minutes: 7, open_wider: true } }),
        // Only past its time.
        widerEarly: advice({ state: 'airing', airing: { elapsed_minutes: 12, planned_minutes: 30, extended: false, open_wider: true } }),
    }), 'en', NOW);
    assert.deepEqual(notes, {
        longer: { text: 'Not fresh yet, keep it open', tone: 'active' },
        planned: { text: 'Time to close', tone: 'warn' },
        stuck: { text: 'Too little fresh air, open it wider', tone: 'active' },
        early: { text: 'Airing, 12 of 30 min', tone: 'active' },
        warmth: { text: 'Not fresh yet, keep it open', tone: 'active' },
        widerWarmth: { text: 'Too little fresh air, open it wider', tone: 'active' },
        widerEarly: { text: 'Airing, 12 of 30 min', tone: 'active' },
    });
    const stuck = { stuck: advice({ state: 'airing', airing: { elapsed_minutes: 34, planned_minutes: 30, extended: true, unreachable: true } }) };
    const said = {
        nl: ['Te weinig frisse lucht, raam verder openzetten', 'Raam verder openzetten'],
        de: ['Zu wenig frische Luft, weiter öffnen', 'Weiter öffnen'],
        fr: ["Trop peu d'air frais, ouvrez davantage", 'Ouvrez davantage'],
        es: ['Entra poco aire fresco, ábrela más', 'Ábrela más'],
        en: ['Too little fresh air, open it wider', 'Open it wider'],
    };
    for (const [language, [text, short]] of Object.entries(said)) {
        const note = roomNotesWithShort(overview(stuck), language, NOW).stuck;
        assert.deepEqual([note.text, note.short, note.tiny, note.tone], [text, short, undefined, 'active'], language);
        // In a small room the line is what the long one ends with: what to do.
        assert.ok(note.text.toLowerCase().endsWith(`, ${short.toLowerCase()}`), language);
        // No verdict on how the airing ends, as on the card.
        assert.ok(!/not fresh|niet fris|nicht frisch|pas frais|no llega/i.test(note.text), language);
    }
});

test('a close the heating season ends an airing with is no window left open', () => {
    // The window closes at twice the planned time with the air not fresh,
    // in this room or in a room aired through its window. The card counted
    // down to it: the plan says it is time to close, in the colour of a
    // close the advice planned, and names where the window is.
    const airing = { elapsed_minutes: 22, planned_minutes: 11 };
    const via = { has_window: false, via_names: ['Hall'], route_windows: 1 };
    const both = { has_window: false, via_names: ['Hall'], route_windows: 2 };
    const notes = roomNotesWithShort(planned({
        own: advice({ state: 'close_window', close_reason: 'long', airing: { ...airing, unfinished: true } }),
        behind: advice({ state: 'close_window', close_reason: 'long', airing: { ...airing, unfinished: true } }),
        windows: advice({ state: 'close_window', close_reason: 'long', airing: { ...airing, unfinished: true } }),
        fresh: advice({ state: 'close_window', close_reason: 'long', airing: { ...airing, unfinished: false, unfinished_for: ['Bathroom'] } }),
        // A window that was left open after the air got fresh.
        left: advice({ state: 'close_window', close_reason: 'long', airing: { ...airing, unfinished: false, unfinished_for: [] } }),
        plain: advice({ state: 'close_window', close_reason: 'long', airing }),
        none: advice({ state: 'close_window', close_reason: 'long' }),
        // Only for a window that is open long: a room that cooled down
        // keeps its urgent line.
        cold: advice({ state: 'close_window', close_reason: 'cooled', airing: { ...airing, unfinished: true, unfinished_for: ['Bathroom'] } }),
    }, { behind: via, windows: both }), 'en', NOW);
    assert.deepEqual(Object.fromEntries(Object.entries(notes).map(([id, { text, tone }]) => [id, [text, tone]])), {
        own: ['Time to close', 'warn'],
        behind: ['Time to close the window in Hall', 'warn'],
        windows: ['Time to close the windows in Hall', 'warn'],
        fresh: ['Time to close', 'warn'],
        left: ['Close the window', 'urgent'],
        plain: ['Close the window', 'urgent'],
        none: ['Close the window', 'urgent'],
        cold: ['Close the window', 'urgent'],
    });
    // As any planned close: the short form names the window, the smallest
    // rooms only say that it is time.
    assert.deepEqual([notes.behind.short, notes.behind.tiny], ['Close the window in Hall', 'Time to close']);
    assert.equal(notes.own.short, undefined);
    const said = { nl: 'Tijd om dicht te doen', de: airText('de').timeToClose, fr: airText('fr').timeToClose, es: airText('es').timeToClose };
    for (const [language, text] of Object.entries(said)) {
        const note = roomNotesWithShort(overview({ own: advice({ state: 'close_window', close_reason: 'long', airing: { ...airing, unfinished: true } }) }), language, NOW).own;
        assert.deepEqual([note.text, note.tone], [text, 'warn'], language);
    }
});

test('advice that could not be updated stays off the plan', () => {
    const asking = advice({ state: 'air', need: 70, recommended: true, minutes: 6 });
    assert.deepEqual(airRoomNotes({ ...overview({ a: asking }), available: false }, 'en', NOW), {});
    assert.deepEqual(airRoomNotes({ ...overview({ a: asking }), available: true }, 'en', NOW),
        { a: { text: 'Air now, 6 min', tone: 'urgent' } });
});

const planned = (rooms, plans) => {
    const result = overview(rooms);
    for (const room of result.rooms) room.plan = plans[room.room_id];
    return result;
};

test('the plan never claims fresh air that was not measured', () => {
    const notes = airRoomNotes(planned({
        clock: advice({ state: 'aired_enough', airing: { elapsed_minutes: 7, planned_minutes: 6, unmeasured: true } }),
        hall: advice({ state: 'aired_enough', airing: { elapsed_minutes: 7, planned_minutes: 6, unmeasured: true } }),
        // Without the outdoor humidity, a humid room is not known to be dry either.
        damp: advice({ state: 'aired_enough', airing: { elapsed_minutes: 7, planned_minutes: 6, timed: true } }),
    }, {
        clock: { has_window: true, via_names: [], route_windows: 1 },
        hall: { has_window: false, via_names: ['Kitchen'], route_windows: 2 },
        damp: { has_window: true, via_names: [], route_windows: 1 },
    }), 'en', NOW);
    assert.deepEqual(notes, {
        clock: { text: 'Airing time is over, close the window', tone: 'info' },
        hall: { text: 'Airing time is over, close the windows in Kitchen', tone: 'info' },
        damp: { text: 'Airing time is over, close the window', tone: 'info' },
    });
});

test('cooling whose temperature went quiet asks to check the window', () => {
    const quiet = { elapsed_minutes: 40, cooling: true, unmeasured: true, open_ended: true, cool_unknown: true };
    const notes = airRoomNotes(planned({
        own: advice({ state: 'aired_enough', airing: quiet }),
        hall: advice({ state: 'aired_enough', airing: quiet }),
        held: advice({ state: 'airing', airing: { ...quiet, waiting_for: ['Bathroom'] } }),
    }, {
        own: { has_window: true, via_names: [], route_windows: 1 },
        hall: { has_window: false, via_names: ['Kitchen'], route_windows: 2 },
        held: { has_window: true, via_names: [], route_windows: 1 },
    }), 'en', NOW);
    // Never "cool enough": nothing measured it. Yellow, as on the card.
    assert.deepEqual(notes, {
        own: { text: 'Temperature unknown, check the window', tone: 'warn' },
        hall: { text: 'Temperature unknown, check the windows in Kitchen', tone: 'warn' },
        held: { text: 'Temperature unknown here, keep open for Bathroom', tone: 'active' },
    });
    // The smallest form of a room without a window names no window there.
    const tiny = roomNotesWithShort(planned({ hall: advice({ state: 'aired_enough', airing: quiet }) },
        { hall: { has_window: false, via_names: ['Kitchen'], route_windows: 2 } }), 'en', NOW).hall;
    assert.equal(tiny.short, 'Check the windows in Kitchen');
    assert.equal(tiny.tiny, 'Close when cool');
});

test('cooling whose outdoor temperature went only says to check the window', () => {
    // The room's own temperature is known, so no note calls it unknown.
    const blind = { elapsed_minutes: 40, cooling: true, cool_unknown: true, outdoor_unknown: true };
    const rooms = {
        own: advice({ state: 'aired_enough', airing: blind }),
        many: advice({ state: 'aired_enough', airing: blind }),
        hall: advice({ state: 'aired_enough', airing: blind }),
        held: advice({ state: 'airing', airing: { ...blind, waiting_for: ['Bathroom'] } }),
        // Never had one: an airing like any other, the card says when to close.
        never: advice({ state: 'airing', airing: { elapsed_minutes: 12, cooling: true, outdoor_unknown: true } }),
    };
    const plans = {
        own: { has_window: true, via_names: [], route_windows: 1 },
        many: { has_window: true, via_names: [], route_windows: 2 },
        hall: { has_window: false, via_names: ['Kitchen'], route_windows: 2 },
        held: { has_window: true, via_names: [], route_windows: 1 },
        never: { has_window: true, via_names: [], route_windows: 1 },
    };
    assert.deepEqual(airRoomNotes(planned(rooms, plans), 'en', NOW), {
        own: { text: 'Check the window', tone: 'warn' },
        many: { text: 'Check the windows', tone: 'warn' },
        hall: { text: 'Check the windows in Kitchen', tone: 'warn' },
        held: { text: 'Keep open for Bathroom', tone: 'active' },
        never: { text: 'Airing, 12 min', tone: 'active' },
    });
    assert.deepEqual(airRoomNotes(planned(rooms, plans), 'de', NOW), {
        own: { text: 'Fenster prüfen', tone: 'warn' },
        many: { text: 'Fenster prüfen', tone: 'warn' },
        hall: { text: 'Fenster in Kitchen prüfen', tone: 'warn' },
        held: { text: 'Für Bathroom offen lassen', tone: 'active' },
        never: { text: 'Wird gelüftet, 12 Min.', tone: 'active' },
    });
    // The smallest form of a held room is the action alone, and a room
    // without a window is never told to close when cool.
    const small = roomNotesWithShort(planned(rooms, plans), 'en', NOW);
    assert.equal(small.held.tiny, 'Keep it open');
    assert.equal(small.hall.tiny, undefined);
});

test('a shared window stays open for the room that still needs it', () => {
    const notes = airRoomNotes(overview({
        bedroom: advice({ state: 'airing', airing: { elapsed_minutes: 6, planned_minutes: 4, waiting_for: ['Bathroom'] } }),
    }), 'nl', NOW);
    assert.deepEqual(notes, { bedroom: { text: 'Fris, open laten voor Bathroom', tone: 'active' } });
});

test('after a cut short airing the room says when it can be aired again', () => {
    const notes = airRoomNotes(overview({
        counted: advice({ state: 'warming_up', warm_up_minutes: 14 }),
        open: advice({ state: 'warming_up', warm_up_minutes: null }),
    }), 'de', NOW);
    assert.deepEqual(notes, {
        counted: { text: 'Wärmt auf, in 14 Min. wieder lüften', tone: 'info' },
        open: { text: 'Wärmt nach dem Lüften auf', tone: 'info' },
    });
    // A room aired through one that warms up waits for that room, by name.
    const waiting = advice({ state: 'warming_up', warm_up_minutes: 9, warm_up_via: true, warm_up_rooms: ['Küche'] });
    const shown = roomNotesWithShort(planned({ bad: waiting }, { bad: { has_window: false, via_names: ['Küche', 'Flur'], route_windows: 1 } }), 'de', NOW);
    assert.equal(shown.bad.text, 'Warten, bis Küche wieder warm ist');
    // Short: when to air, as its own warm-up says.
    assert.equal(shown.bad.short, 'In 9 Min. lüften');
    const unknown = roomNotesWithShort(planned({ bad: { ...waiting, warm_up_minutes: null } }, { bad: { has_window: false, via_names: ['Küche'], route_windows: 1 } }), 'de', NOW);
    assert.equal(unknown.bad.short, 'Später lüften');
    // Two rooms take the plural, in every language that has one.
    const both = { ...waiting, warm_up_rooms: ['Küche', 'Flur'] };
    const plural = { nl: 'Wacht tot Küche en Flur weer warm zijn', de: 'Warten, bis Küche und Flur wieder warm sind', fr: 'Attendez que Küche et Flur se réchauffent', es: 'Espera a que Küche y Flur se calienten' };
    for (const [language, text] of Object.entries(plural)) {
        assert.equal(roomNotesWithShort(planned({ bad: both }, { bad: { has_window: false, via_names: ['Küche', 'Flur'], route_windows: 1 } }), language, NOW).bad.text, text);
    }
    // Warming up says when to air, not only what goes on.
    assert.equal(roomNotesWithShort(planned({ counted: advice({ state: 'warming_up', warm_up_minutes: 14 }) }, { counted: { has_window: true, via_names: [] } }), 'de', NOW).counted.short, 'In 14 Min. lüften');
});

test('rooms that share a window show the time of its one message on the plan', () => {
    const plan = (minutes, extra = {}) => ({ minutes, limited_by: null, limit_room: null, cut: false, rooms: [], asked: ['bed', 'bath'], cooling: false, ...extra });
    const shared = advice({ state: 'air_briefly', recommended: true, minutes: 2, shared: plan(9) });
    const notes = airRoomNotes(planned({ bed: shared, bath: advice({ state: 'air', recommended: true, minutes: 4, shared: plan(9) }) }, {
        bed: { has_window: true, via_names: [] },
        bath: { has_window: false, via_names: ['Bedroom'] },
    }), 'en', NOW);
    assert.deepEqual(notes, {
        bed: { text: 'Air now, 9 min', tone: 'urgent' },
        bath: { text: 'Air via Bedroom, 9 min', tone: 'urgent' },
    });
    // A room behind it cools down: the window stays open while it is cooler
    // outside, on both notes, as on the cards and the phone.
    const cooling = plan(null, { cooling: true });
    const cool = airRoomNotes(planned({ bed: advice({ state: 'air', recommended: true, minutes: 5, shared: cooling }), bath: advice({ state: 'air', recommended: true, reason: 'cooling', minutes: null, outdoor_temperature: 18, shared: cooling }) }, {
        bed: { has_window: true, via_names: [] },
        bath: { has_window: false, via_names: ['Bedroom'] },
    }), 'en', NOW);
    assert.equal(cool.bed.text, airText('en').airOpen);
    assert.equal(cool.bath.text, airText('en').viaOpen.replace('{rooms}', 'Bedroom'));
    // A plan without a time keeps the room's own time.
    const own = airRoomNotes(planned({ bed: advice({ state: 'air_briefly', recommended: true, minutes: 2, shared: plan(null) }) }, { bed: { has_window: true, via_names: [] } }), 'en', NOW);
    assert.equal(own.bed.tone, 'warn');
    // Kept shorter still by the one request: still brief, as on the card.
    const shorter = airRoomNotes(planned({ bed: advice({ state: 'air_briefly', recommended: true, minutes: 5, shared: plan(3) }) }, { bed: { has_window: true, via_names: [] } }), 'en', NOW);
    assert.deepEqual(shorter.bed, { text: 'Air briefly, 3 min', tone: 'warn' });
});

test('room names join in the language of the note around them', () => {
    // Italian is not one of the five: the note is English, so is the "and".
    const notes = roomNotesWithShort(planned({
        via: advice({ state: 'air', need: 70, recommended: true, minutes: 6 }),
    }, {
        via: { has_window: false, via_names: ['Kitchen', 'Hall'], route_windows: 1 },
    }), 'it', NOW);
    assert.equal(notes.via.text, 'Air via Kitchen and Hall, 6 min');
});

test('room names on the plan are joined as the language does', () => {
    assert.equal(airList(['Kitchen', 'Hall'], 'en'), 'Kitchen and Hall');
    // British English, as the panel and the phone messages: no comma before "and".
    assert.equal(airList(['Utility room', 'Guest toilet', 'Guest room'], 'en'), 'Utility room, Guest toilet and Guest room');
    assert.equal(airList(['Keuken', 'Hal', 'Zolder'], 'nl-NL'), 'Keuken, Hal en Zolder');
    assert.equal(airList(['Bad'], 'de'), 'Bad');
});

test('closing asks for every window that was opened', () => {
    const cold = advice({ state: 'close_window', close_reason: 'cooled', airing: { elapsed_minutes: 12, planned_minutes: 6 } });
    const limit = advice({ state: 'close_window', close_reason: 'limit', airing: { elapsed_minutes: 12, planned_minutes: 6 } });
    const notes = airRoomNotes(planned({ one: cold, two: cold, via: limit }, {
        one: { has_window: true, via_names: [], route_windows: 1 },
        two: { has_window: true, via_names: [], route_windows: 2 },
        via: { has_window: false, via_names: ['Living room'], route_windows: 2 },
    }), 'fr', NOW);
    assert.deepEqual(notes, {
        one: { text: 'Fermez la fenêtre', tone: 'urgent' },
        two: { text: 'Fermez les fenêtres', tone: 'urgent' },
        via: { text: 'Il est temps de fermer les fenêtres dans Living room', tone: 'warn' },
    });
});

test('every line that names rooms has a form for more windows', () => {
    for (const language of ['nl', 'en', 'de', 'fr', 'es']) {
        const text = airText(language);
        for (const key of ['closeVia', 'enoughVia', 'timeToCloseVia', 'timeUpVia', 'coolVia', 'humidVia']) {
            assert.match(text[key], /\{rooms\}/, `${language}.${key}`);
            assert.match(text[`${key}Many`], /\{rooms\}/, `${language}.${key}Many`);
        }
        assert.match(text.held, /\{rooms\}/);
        assert.match(text.heldTime, /\{rooms\}/);
        assert.match(text.heldCool, /\{rooms\}/);
        assert.match(text.heldHumid, /\{rooms\}/);
        assert.match(text.heldWarm, /\{rooms\}/);
        assert.match(text.heldHeat, /\{rooms\}/);
        assert.match(text.heldWider, /\{rooms\}/);
        assert.match(text.laterVia, /\{rooms\}/);
        assert.match(text.warm, /\{minutes\}/);
        assert.ok(text.humid && text.humidMany, `${language}.humid`);
        // Said once, in plain words.
        assert.doesNotMatch(text.warm, /réaér/);
    }
});

test('cooling while the outdoor temperature is unknown is not an air now', () => {
    const notes = airRoomNotes(planned({
        study: advice({ state: 'air', recommended: true, reason: 'cooling', minutes: null, outdoor_temperature: null }),
        hall: advice({ state: 'air', recommended: true, reason: 'cooling', minutes: null, outdoor_temperature: null }),
        known: advice({ state: 'air', recommended: true, reason: 'cooling', minutes: null, outdoor_temperature: 18 }),
    }, {
        study: { has_window: true, via_names: [], route_windows: 1 },
        hall: { has_window: false, via_names: ['Kitchen'], route_windows: 1 },
        known: { has_window: true, via_names: [], route_windows: 1 },
    }), 'en', NOW);
    assert.deepEqual(notes, {
        study: { text: 'Air when cooler outside', tone: 'info' },
        hall: { text: 'Air via Kitchen when cooler outside', tone: 'info' },
        known: { text: 'Air now', tone: 'urgent' },
    });
    // The hint is no request: the advice says so, and the plan still shows it.
    const hint = advice({ state: 'air', recommended: false, reason: 'cooling', minutes: null, outdoor_temperature: null });
    assert.deepEqual(airRoomNotes(overview({ a: hint }), 'nl', NOW), { a: { text: 'Luchten zodra het buiten koeler is', tone: 'info' } });
    // A hint sends no reminders, so a pause does not hide it; a paused request stays hidden.
    const paused = '2026-01-10T13:00:00Z';
    assert.deepEqual(airRoomNotes(overview({ a: { ...hint, snoozed_until: paused } }), 'nl', NOW), { a: { text: 'Luchten zodra het buiten koeler is', tone: 'info' } });
    assert.deepEqual(airRoomNotes(overview({ a: advice({ state: 'air', recommended: true, reason: 'co2', minutes: 6, snoozed_until: paused }) }), 'nl', NOW), {});
});

test('an airing the outdoor air no longer dries is closed without alarm', () => {
    const humid = advice({ state: 'close_window', close_reason: 'humid' });
    const notes = airRoomNotes(planned({ own: humid, two: humid, via: humid, many: humid }, {
        own: { has_window: true, via_names: [], route_windows: 1 },
        two: { has_window: true, via_names: [], route_windows: 2 },
        via: { has_window: false, via_names: ['Kitchen'], route_windows: 1 },
        many: { has_window: false, via_names: ['Kitchen'], route_windows: 2 },
    }), 'en', NOW);
    assert.deepEqual(notes, {
        own: { text: 'No longer drying, close the window', tone: 'warn' },
        two: { text: 'No longer drying, close the windows', tone: 'warn' },
        via: { text: 'No longer drying, close the window in Kitchen', tone: 'warn' },
        many: { text: 'No longer drying, close the windows in Kitchen', tone: 'warn' },
    });
});

test('a held room says only what is known about its own air', () => {
    const notes = airRoomNotes(overview({
        clock: advice({ state: 'airing', airing: { elapsed_minutes: 8, planned_minutes: 6, unmeasured: true, waiting_for: ['Bathroom'] } }),
        cool: advice({ state: 'airing', airing: { elapsed_minutes: 30, cooling: true, waiting_for: ['Bathroom'] } }),
        timed: advice({ state: 'airing', airing: { elapsed_minutes: 8, planned_minutes: 6, timed: true, waiting_for: ['Bathroom'] } }),
        dry: advice({ state: 'airing', airing: { elapsed_minutes: 12, planned_minutes: 10, humid: true, waiting_for: ['Bathroom'] } }),
        // As warm outside as in this room: it cools no more, which is not cool enough.
        warm: advice({ state: 'airing', airing: { elapsed_minutes: 30, cooling: true, not_cooler: true, waiting_for: ['Bathroom'] } }),
        // Warmer outside than in this room behind the window, past its time:
        // the heat is what it would have closed for.
        heat: advice({ state: 'airing', airing: { elapsed_minutes: 32, planned_minutes: 30, timed: true, warmer_outside: true, waiting_for: ['Bathroom'] } }),
        // The highest need at the start says nothing: the airing itself was for fresh air.
        fresh: advice({ state: 'airing', airing_reason: 'cooling', airing: { elapsed_minutes: 9, waiting_for: ['Bathroom'] } }),
    }), 'es', NOW);
    assert.deepEqual(notes, {
        clock: { text: 'Tiempo de ventilación cumplido, déjala abierta para Bathroom', tone: 'active' },
        timed: { text: 'Tiempo de ventilación cumplido, déjala abierta para Bathroom', tone: 'active' },
        cool: { text: 'Ya está fresco, déjala abierta para Bathroom', tone: 'active' },
        dry: { text: 'Ya no seca, déjala abierta para Bathroom', tone: 'active' },
        warm: { text: 'Ya no refresca, déjala abierta para Bathroom', tone: 'active' },
        heat: { text: 'Más calor fuera, déjala abierta para Bathroom', tone: 'active' },
        fresh: { text: 'Fresco, déjala abierta para Bathroom', tone: 'active' },
    });
    const said = Object.fromEntries(['en', 'nl', 'de', 'fr'].map((language) => [
        language,
        airRoomNotes(overview({ warm: advice({ state: 'airing', airing: { elapsed_minutes: 30, cooling: true, not_cooler: true, waiting_for: ['Bathroom'] } }) }), language, NOW).warm,
    ]));
    assert.deepEqual(said, {
        en: { text: 'No longer cooling, keep open for Bathroom', tone: 'active' },
        nl: { text: 'Koelt niet verder af, open laten voor Bathroom', tone: 'active' },
        de: { text: 'Kühlt nicht mehr ab, für Bathroom offen lassen', tone: 'active' },
        fr: { text: 'Ne rafraîchit plus, laissez ouvert pour Bathroom', tone: 'active' },
    });
    const heat = Object.fromEntries(['en', 'nl', 'de', 'fr'].map((language) => [
        language,
        airRoomNotes(overview({ heat: advice({ state: 'airing', airing: { elapsed_minutes: 32, warmer_outside: true, waiting_for: ['Bathroom'] } }) }), language, NOW).heat.text,
    ]));
    assert.deepEqual(heat, {
        en: 'Warmer outside, keep open for Bathroom',
        nl: 'Buiten warmer, open laten voor Bathroom',
        de: 'Draußen wärmer, für Bathroom offen lassen',
        fr: 'Plus chaud dehors, laissez ouvert pour Bathroom',
    });
});

test('the room at the window is asked to open it wider for the room behind it', () => {
    // Too little fresh air reaches the bathroom with somebody in it. Its
    // own note says to open the window wider, but the window is in the
    // bedroom: the note there asks for it, and says for whom.
    const held = { elapsed_minutes: 36, planned_minutes: 30, waiting_for: ['Bathroom', 'Landing'], waiting_unreachable: ['Bathroom'] };
    const rooms = {
        stuck: advice({ state: 'airing', airing: held }),
        // The same while the heating counts down to where the window closes.
        closing: advice({ state: 'airing', airing: { ...held, closes_first: true, remaining_minutes: 9 } }),
        // Whatever this room says of itself otherwise.
        clock: advice({ state: 'airing', airing: { ...held, timed: true } }),
        dry: advice({ state: 'airing', airing: { ...held, humid: true } }),
        cool: advice({ state: 'airing', airing: { ...held, cooling: true } }),
        blind: advice({ state: 'airing', airing: { ...held, cooling: true, cool_unknown: true } }),
        // No such room, or an empty list: kept open as it was.
        none: advice({ state: 'airing', airing: { ...held, waiting_unreachable: [] } }),
        plain: advice({ state: 'airing', airing: { ...held, waiting_unreachable: undefined } }),
        // Warmer outside than in this room: why the window is open at all.
        heat: advice({ state: 'airing', airing: { ...held, warmer_outside: true } }),
    };
    const notes = roomNotesWithShort(overview(rooms), 'en', NOW);
    const wider = { text: 'Open it wider for Bathroom', short: 'Open it wider', tone: 'active' };
    assert.deepEqual(notes, {
        stuck: wider,
        closing: wider,
        clock: wider,
        dry: wider,
        cool: wider,
        blind: wider,
        none: { text: 'Fresh, keep open for Bathroom and Landing', short: 'Keep open for Bathroom and Landing', tiny: 'Keep it open', tone: 'active' },
        plain: { text: 'Fresh, keep open for Bathroom and Landing', short: 'Keep open for Bathroom and Landing', tiny: 'Keep it open', tone: 'active' },
        heat: { text: 'Warmer outside, keep open for Bathroom and Landing', short: 'Keep open for Bathroom and Landing', tiny: 'Keep it open', tone: 'active' },
    });
    // In every language it is what the note of the room behind it ends
    // with, and the same short form.
    const said = {
        nl: ['Raam verder openzetten voor Bathroom', 'Raam verder openzetten'],
        de: ['Für Bathroom weiter öffnen', 'Weiter öffnen'],
        fr: ['Ouvrez davantage pour Bathroom', 'Ouvrez davantage'],
        es: ['Ábrela más para Bathroom', 'Ábrela más'],
        en: ['Open it wider for Bathroom', 'Open it wider'],
    };
    const behind = { behind: advice({ state: 'airing', airing: { elapsed_minutes: 36, planned_minutes: 30, extended: true, unreachable: true } }) };
    for (const [language, [text, short]] of Object.entries(said)) {
        const note = roomNotesWithShort(overview({ stuck: rooms.stuck }), language, NOW).stuck;
        assert.deepEqual([note.text, note.short, note.tiny, note.tone], [text, short, undefined, 'active'], language);
        assert.equal(roomNotesWithShort(overview(behind), language, NOW).behind.short, short, language);
        assert.match(airText(language).heldWider, /\{rooms\}/, language);
    }
});

test('a cooling airing ends cool enough', () => {
    const cool = advice({ state: 'aired_enough', airing: { elapsed_minutes: 30, cooling: true } });
    const notes = airRoomNotes(planned({ own: cool, via: cool, many: cool }, {
        own: { has_window: true, via_names: [], route_windows: 1 },
        via: { has_window: false, via_names: ['Kitchen'], route_windows: 1 },
        many: { has_window: false, via_names: ['Kitchen'], route_windows: 2 },
    }), 'nl', NOW);
    assert.deepEqual(notes, {
        own: { text: 'Koel genoeg, raam dichtdoen', tone: 'good' },
        via: { text: 'Koel genoeg, raam in Kitchen dichtdoen', tone: 'good' },
        many: { text: 'Koel genoeg, ramen in Kitchen dichtdoen', tone: 'good' },
    });
    // An airing for fresh air on a warm day ends aired enough, not cool enough.
    const fresh = advice({ state: 'aired_enough', airing_reason: 'cooling', airing: { elapsed_minutes: 9 } });
    assert.deepEqual(airRoomNotes(overview({ a: fresh }), 'nl', NOW), { a: { text: 'Genoeg gelucht, raam dichtdoen', tone: 'good' } });
});

test('the notes drawn on the map are also there as text', () => {
    const rooms = [
        { id: 'r1', haRoom: 'bath', name: 'Bathroom' },
        { id: 'r2', name: 'Hall' },
        { id: 'r3', haRoom: 'quiet', name: 'Study' },
    ];
    const notes = { bath: { text: 'Air now, 6 min', tone: 'urgent' }, r2: { text: 'Time is up', tone: 'info' } };
    assert.deepEqual(airNotesSpoken(rooms, notes), ['Bathroom: Air now, 6 min', 'Hall: Time is up']);
    assert.deepEqual(airNotesSpoken(rooms, null), []);
});

test('a long line has a short form that keeps what to do', () => {
    const notes = roomNotesWithShort(planned({
        via: advice({ state: 'air', need: 70, recommended: true, minutes: 6 }),
        humid: advice({ state: 'close_window', close_reason: 'humid' }),
        held: advice({ state: 'airing', airing: { elapsed_minutes: 8, planned_minutes: 6, waiting_for: ['Bathroom'] } }),
        plain: advice({ state: 'keep_closed' }),
    }, {
        via: { has_window: false, via_names: ['Kitchen', 'Hall'], route_windows: 1 },
        humid: { has_window: true, via_names: [], route_windows: 1 },
        held: { has_window: true, via_names: [], route_windows: 1 },
        plain: { has_window: true, via_names: [], route_windows: 1 },
    }), 'fr', NOW);
    // The rooms stay whole, joined as the language does.
    assert.equal(notes.via.short, 'Aérez par Kitchen et Hall');
    // What to do, not only what is going on.
    assert.equal(notes.humid.short, 'Fermez la fenêtre');
    assert.equal(notes.held.short, 'Laissez ouvert pour Bathroom');
    assert.equal(notes.plain.short, "N'ouvrez pas");
    // In the smallest rooms only the action is left.
    assert.equal(notes.via.tiny, 'Aérez maintenant');
    assert.equal(notes.held.tiny, 'Laissez ouvert');
    assert.equal(notes.humid.tiny, undefined);
    // Every short form in every language says what to do, and is shorter.
    const rooms = { has_window: false, via_names: ['Kitchen'], route_windows: 1 };
    const own = { has_window: true, via_names: [], route_windows: 1 };
    const states = {
        air: [advice({ state: 'air', recommended: true, minutes: 6 }), own],
        brief: [advice({ state: 'air_briefly', recommended: true, minutes: 3 }), own],
        more: [advice({ state: 'airing', airing: { elapsed_minutes: 9, planned_minutes: 6, extended: true } }), own],
        wider: [advice({ state: 'airing', airing: { elapsed_minutes: 34, planned_minutes: 30, extended: true, unreachable: true } }), own],
        held: [advice({ state: 'airing', airing: { elapsed_minutes: 9, humid: true, waiting_for: ['Bathroom'] } }), own],
        heldWarm: [advice({ state: 'airing', airing: { elapsed_minutes: 9, cooling: true, not_cooler: true, waiting_for: ['Bathroom'] } }), own],
        heldHeat: [advice({ state: 'airing', airing: { elapsed_minutes: 9, warmer_outside: true, waiting_for: ['Bathroom'] } }), rooms],
        humid: [advice({ state: 'close_window', close_reason: 'humid' }), own],
        enough: [advice({ state: 'aired_enough', airing: { elapsed_minutes: 9 } }), rooms],
        warm: [advice({ state: 'warming_up', warm_up_minutes: 12 }), own],
        // Lines that had no short form before: they turned into columns of words.
        warmOpen: [advice({ state: 'warming_up', warm_up_minutes: null }), own],
        warmVia: [advice({ state: 'warming_up', warm_up_minutes: 6, warm_up_via: true, warm_up_rooms: ['Kitchen'] }), rooms],
        warmViaMany: [advice({ state: 'warming_up', warm_up_minutes: 6, warm_up_via: true, warm_up_rooms: ['Kitchen', 'Hall'] }), rooms],
        noWindow: [advice({ state: 'air', recommended: true, minutes: 6 }), { has_window: false, via_names: [], route_missing: true }],
        wait: [advice({ state: 'wait' }), own],
        waitUnknown: [advice({ state: 'wait', outdoor_humidity_assumed: true }), own],
        later: [advice({ state: 'air', reason: 'cooling', minutes: null, outdoor_temperature: null }), own],
        laterVia: [advice({ state: 'air', reason: 'cooling', minutes: null, outdoor_temperature: null }), rooms],
        keepClosed: [advice({ state: 'keep_closed' }), own],
        // With a window of its own, the end of an airing says to close it.
        enoughOwn: [advice({ state: 'aired_enough', airing: { elapsed_minutes: 9 } }), own],
        coolOwn: [advice({ state: 'aired_enough', airing: { elapsed_minutes: 30, cooling: true } }), own],
        timeUpOwn: [advice({ state: 'aired_enough', airing: { elapsed_minutes: 9, unmeasured: true } }), own],
        checkOwn: [advice({ state: 'aired_enough', airing: { elapsed_minutes: 40, cooling: true, unmeasured: true, cool_unknown: true } }), own],
        checkVia: [advice({ state: 'aired_enough', airing: { elapsed_minutes: 40, cooling: true, unmeasured: true, cool_unknown: true } }), rooms],
    };
    const actions = {
        en: /^(Air|Keep|Close|Leave|Time to close|Check|Open)/, nl: /([Ll]uchten|laten|dichtdoen|Tijd om dicht te doen|Controleer|Dicht als|openzetten)/, de: /([Ll]üften|lassen|schließen|Schließen|Zeit zum Schließen|prüfen|öffnen)/,
        fr: /^(Aérez|Laissez|N'ouvrez|Fermez|Il est temps de fermer|Vérifiez|Ouvrez)/, es: /^(Ventila|Déjala|Deja|No abras|Cierra|Hora de cerrar|Revisa|Ábrela)/,
    };
    for (const language of Object.keys(actions)) {
        const shown = roomNotesWithShort(planned(Object.fromEntries(Object.entries(states).map(([key, [room]]) => [key, room])),
            Object.fromEntries(Object.entries(states).map(([key, [, plan]]) => [key, plan]))), language, NOW);
        assert.deepEqual(Object.keys(shown).sort(), Object.keys(states).sort(), language);
        for (const [key, note] of Object.entries(shown)) {
            assert.ok(note.short && note.short.length < note.text.length, `${language}.${key}: ${note.text}`);
            assert.match(note.short, actions[language], `${language}.${key}: ${note.short}`);
            if (note.tiny) {
                assert.ok(note.tiny.length < note.short.length, `${language}.${key}: ${note.tiny}`);
                assert.match(note.tiny, actions[language], `${language}.${key}: ${note.tiny}`);
            }
        }
        // A room held open for another one has the action alone as well,
        // whatever it says about its own air.
        assert.ok(shown.held.tiny, language);
        assert.equal(shown.heldWarm.tiny, shown.held.tiny, language);
        assert.equal(shown.heldHeat.short, shown.heldWarm.short, language);
        assert.equal(shown.heldHeat.tiny, shown.held.tiny, language);
    }
    // A room aired through another one has no window of its own to close.
    const through = roomNotesWithShort(planned({ enough: states.enough[0] }, { enough: rooms }), 'en', NOW);
    assert.equal(through.enough.short, 'Close the window in Kitchen');
    assert.equal(through.enough.tiny, 'Time to close');
    for (const language of ['en', 'nl', 'de', 'fr', 'es']) {
        for (const note of Object.values(roomNotesWithShort(planned({ a: advice({ state: 'air', need: 70, recommended: true, minutes: 6 }) }, { a: { has_window: false, via_names: ['Kitchen'], route_windows: 1 } }), language, NOW))) {
            assert.ok(note.short && note.text.startsWith(note.short) && note.short.length < note.text.length, `${language}: ${note.text}`);
        }
    }
});

test('the room whose window a request needs says to open it for the rooms behind it', () => {
    const shared = { minutes: 9, rooms: ['Bijkeuken', 'Gastentoilet'], asked: ['r38', 'r39'], cooling: false };
    const data = overview({ guest: advice({ shared }), other: advice({ shared: { ...shared, asked: [] } }) });
    for (const room of data.rooms) room.plan = { has_window: true, via_names: [] };
    const notes = roomNotesWithShort(data, 'en', NOW);
    assert.equal(notes.guest.text, 'Open the window for Bijkeuken and Gastentoilet, 9 min');
    assert.equal(notes.guest.tone, 'urgent');
    assert.equal(notes.guest.short, 'Open the window for Bijkeuken and Gastentoilet');
    assert.equal(notes.guest.tiny, 'Open the window');
    // Nobody asks: no line.
    assert.equal(notes.other, undefined);
    assert.equal(roomNotesWithShort(data, 'nl', NOW).guest.text, 'Raam openzetten voor Bijkeuken en Gastentoilet, 9 min');
    // Better kept closed itself: the request still needs it.
    const warm = overview({ guest: advice({ state: 'keep_closed', shared }) });
    for (const room of warm.rooms) room.plan = { has_window: true, via_names: [] };
    assert.equal(roomNotesWithShort(warm, 'en', NOW).guest.text, 'Open the window for Bijkeuken and Gastentoilet, 9 min');
    // Paused on its own while the rooms behind it ask (only rooms that are
    // not paused ask): the request is on, so it still says so.
    const alone = overview({ guest: advice({ shared, snoozed_until: '2026-01-10T13:00:00Z' }) });
    for (const room of alone.rooms) room.plan = { has_window: true, via_names: [] };
    assert.equal(roomNotesWithShort(alone, 'en', NOW).guest.text, 'Open the window for Bijkeuken and Gastentoilet, 9 min');
    // Also when it would ask itself but was paused on its own.
    const asking = overview({ guest: advice({ state: 'air', recommended: false, minutes: 6, shared, snoozed_until: '2026-01-10T13:00:00Z' }) });
    for (const room of asking.rooms) room.plan = { has_window: true, via_names: [] };
    assert.equal(roomNotesWithShort(asking, 'en', NOW).guest.text, 'Open the window for Bijkeuken and Gastentoilet, 9 min');
    // More than one window at that room: the windows, in every language.
    const many = overview({ guest: advice({ shared }) });
    for (const room of many.rooms) room.plan = { has_window: true, via_names: [], route_windows: 2 };
    const manyNotes = roomNotesWithShort(many, 'en', NOW);
    assert.equal(manyNotes.guest.text, 'Open the windows for Bijkeuken and Gastentoilet, 9 min');
    assert.equal(manyNotes.guest.tiny, 'Open the windows');
    assert.equal(roomNotesWithShort(many, 'nl', NOW).guest.text, 'Ramen openzetten voor Bijkeuken en Gastentoilet, 9 min');
    assert.equal(roomNotesWithShort(many, 'fr', NOW).guest.text, 'Ouvrez les fenêtres pour Bijkeuken et Gastentoilet, 9 min');
    assert.equal(roomNotesWithShort(many, 'es', NOW).guest.text, 'Abre las ventanas para Bijkeuken y Gastentoilet, 9 min');
    // Paused together with that request, while it would keep closed itself:
    // off the plan, as its card says Paused.
    const held = overview({ guest: advice({ state: 'keep_closed', paused_request: true, snoozed_until: '2026-01-10T13:00:00Z' }) });
    for (const room of held.rooms) room.plan = { has_window: true, via_names: [] };
    assert.equal(roomNotesWithShort(held, 'en', NOW).guest, undefined);
    // Closing at the end of a brief airing is routine.
    const brief = airRoomNotes(overview({ a: advice({ state: 'close_window', close_reason: 'brief', airing: { elapsed_minutes: 7, planned_minutes: 6 } }) }), 'en', NOW);
    assert.deepEqual(brief, { a: { text: 'Time to close', tone: 'warn' } });
});
