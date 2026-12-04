import test from 'node:test';
import assert from 'node:assert/strict';
import { daylightAt, daylights } from '../src/js/floor-planner-daylight.mjs';
import { furnitureAt, furnitureCatalog } from '../src/js/floor-planner-furniture.mjs';
import { coverageCells, coverageSummary, paintCoverageHeat } from '../src/js/floor-planner-heatmap.mjs';
import { blankPlan, validPlan } from '../src/js/floor-planner-model.mjs';
import { paintPerson } from '../src/js/floor-planner-person.mjs';
import { defaultSpaceCamera, paintSpace, projectSpace } from '../src/js/floor-planner-space.mjs';
import { noteLines, paintPlan } from '../src/js/floor-planner-drawing.mjs';
import { removeOrphanedSensorZones, removeZonesOwnedBySensor } from '../src/js/floor-planner-zones.mjs';

const room = { id: 'room', name: 'Living', x: 0, y: 0, width: 5, depth: 4, height: 2.6 };
const sensor = { id: 'sensor', model: 'ceilsense-v2', radar: 'ld2412', x: 2.5, y: 2, angle: 0 };
const plan = (extra = {}) => ({ ...blankPlan('Home'), version: 3, rooms: [room], sensors: [sensor], windows: [], mirrors: [], zones: [],
    furniture: ['sofa', 'fan', 'pet', 'radiator', 'heater'].map((kind, index) => ({ ...furnitureAt(kind, kind, { x: 1 + index * .8, y: 3 }), id: 'item-' + index })),
    ...extra });
const count = (markup, pattern) => (markup.match(pattern) ?? []).length;

test('a draft keeps every piece of furniture but drops textures, shadows and most detail', () => {
    const full = paintSpace(plan(), defaultSpaceCamera, null).markup;
    const draft = paintSpace(plan(), defaultSpaceCamera, null, { draft: true }).markup;
    for (const kind of ['sofa', 'fan', 'pet', 'radiator', 'heater']) assert.match(draft, new RegExp(`data-model="${kind}"`));
    assert.doesNotMatch(draft, /class="(fp-model-texture|fp-model-shadow|fp-interior-shadow)"/);
    assert.ok(count(draft, /<polygon/g) * 2 < count(full, /<polygon/g));
});

test('a room can carry one short note under its name, in 3D and on the flat plan', () => {
    const notes = new Map([['room', { text: 'Air now, 5 min <b>', tone: 'warn' }]]);
    const bare = paintSpace(plan({ furniture: [] }), defaultSpaceCamera, null).markup;
    assert.doesNotMatch(bare, /fp-space-room-note/);
    const noted = paintSpace(plan({ furniture: [] }), defaultSpaceCamera, null, { roomNotes: notes }).markup;
    // Its own line under the name, so it can stay readable when somebody stands in front of the name.
    assert.match(noted, /<text class="fp-space-room-label"[^>]*>Living<\/text><text class="fp-space-room-label fp-space-room-note" data-tone="warn"[^>]*dy="1.6em">Air now, 5 min &lt;b&gt;<\/text>/);
    // A room linked to Home Assistant is found by that id.
    const linked = plan({ furniture: [], rooms: [{ ...room, haRoom: 'ha-room' }] });
    assert.match(paintSpace(linked, defaultSpaceCamera, null, { roomNotes: new Map([['ha-room', { text: 'Airing' }]]) }).markup,
        /<text class="fp-space-room-label fp-space-room-note" data-tone=""[^>]*>Airing<\/text>/);
    assert.doesNotMatch(paintSpace(linked, defaultSpaceCamera, null, { roomNotes: notes }).markup, /fp-space-room-note/);
    // A room too narrow for its name still shows the note, in its middle, on as many lines as it needs.
    const narrow = plan({ furniture: [], rooms: [{ ...room, width: 1.4 }] });
    const small = paintSpace(narrow, defaultSpaceCamera, null, { roomNotes: notes }).markup;
    // It has no name label, so the note names the room on its first line.
    assert.doesNotMatch(small, /<text class="fp-space-room-label"[^>]*>Living</);
    assert.match(small, /<text class="fp-space-room-label fp-space-room-note" data-tone="warn"[^>]*><tspan [^>]*dy="-1.16em" class="fp-space-note-name">Living<\/tspan><tspan [^>]*dy="1.15em">Air now, 5 min<\/tspan><tspan [^>]*dy="1.15em">&lt;b&gt;<\/tspan><\/text>/);
    const short = paintSpace(narrow, defaultSpaceCamera, null, { roomNotes: new Map([['room', { text: 'Airing' }]]) }).markup;
    assert.match(short, /<text class="fp-space-room-label fp-space-room-note" data-tone=""[^>]*><tspan [^>]*dy="-0.58em" class="fp-space-note-name">Living<\/tspan><tspan [^>]*dy="1.15em">Airing<\/tspan><\/text>/);

    const number = new Intl.NumberFormat('en');
    assert.doesNotMatch(paintPlan(plan({ furniture: [] }), false, null, number), /fp-room-note/);
    assert.match(paintPlan(plan({ furniture: [] }), false, null, number, null, { roomNotes: notes }),
        /<text class="fp-room-note" data-tone="warn" y="[.\d]+">Air now, 5 min &lt;b&gt;<\/text>/);
    // On the flat plan a small room wraps the note instead of cutting it off.
    const bathroom = paintPlan(plan({ furniture: [], rooms: [{ ...room, width: 1.8 }] }), false, null, number, null,
        { roomNotes: new Map([['room', { text: 'Air via Slaapkamer, 3 min', tone: 'urgent' }]]) });
    assert.match(bathroom, /<text class="fp-room-note" data-tone="urgent" y="[.\d]+"><tspan x="0" dy="0">Air via<\/tspan><tspan x="0" dy="1.2em">Slaapkamer,<\/tspan><tspan x="0" dy="1.2em">3 min<\/tspan><\/text>/);
    // Shown larger on a small screen, the note wraps at that size and its label gets taller.
    const wide = { roomNotes: new Map([['room', { text: 'Cool enough, keep open for Keuken', tone: 'good' }]]) };
    const lines = markup => (markup.match(/<tspan x="0"/g) ?? []).length;
    const normal = paintPlan(plan({ furniture: [], rooms: [{ ...room, width: 3.4 }] }), false, null, number, null, wide);
    const larger = paintPlan(plan({ furniture: [], rooms: [{ ...room, width: 3.4 }] }), false, null, number, null, { ...wide, noteSize: .4 });
    assert.ok(lines(larger) > lines(normal));
    const height = markup => Number(markup.match(/<svg class="fp-room-label"[^>]*height="([.\d]+)"/)[1]);
    assert.ok(height(larger) > height(normal));
});

test('a note in a small room wraps as wide as the floor is on screen, not at its narrowest wall', () => {
    const bathroom = { ...room, name: 'Badkamer', width: 1.8, depth: 2.6 };
    const text = "N'assèche plus, fermez la fenêtre";
    const notes = new Map([['room', { text, tone: 'warn' }]]);
    const rows = size => [...paintSpace(plan({ furniture: [], rooms: [bathroom] }), defaultSpaceCamera, null, { roomNotes: notes, noteSize: size })
        .markup.matchAll(/<tspan [^>]*>([^<]*)<\/tspan>/g)].map(([, line]) => line.replace(/&#39;/g, "'"));
    assert.deepEqual(rows(.243), ['Badkamer', "N'assèche plus,", 'fermez la fenêtre']);
    // Shown larger on a small card it takes more lines, but fewer than at the width of its narrowest wall.
    assert.deepEqual(rows(.4), ['Badkamer', "N'assèche", 'plus, fermez', 'la fenêtre']);
    assert.equal(noteLines(text, 1.8 * 1.1, .4).length, 5);
    // Turned any way, every line stays on the floor around the middle of the room.
    for (const yaw of [0, .4, .8, 1.2, 1.6, 2.4]) {
        const camera = { ...defaultSpaceCamera, yaw };
        const corners = [[0, 0], [1.8, 0], [1.8, 2.6], [0, 2.6]].map(point => projectSpace(point, 0, camera));
        const [x, y] = projectSpace([.9, 1.3], 0, camera);
        const crossings = corners.map((a, index) => [a, corners[(index + 1) % 4]])
            .filter(([a, b]) => a[1] !== b[1] && (a[1] - y) * (b[1] - y) <= 0)
            .map(([a, b]) => a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]));
        const floor = 2 * Math.min(x - Math.max(...crossings.filter(c => c <= x)), Math.min(...crossings.filter(c => c > x)) - x);
        const lines = [...paintSpace(plan({ furniture: [], rooms: [bathroom] }), camera, null, { roomNotes: notes, noteSize: .4 })
            .markup.matchAll(/<tspan [^>]*>([^<]*)<\/tspan>/g)].slice(1).map(([, line]) => line.replace(/&#39;/g, "'"));
        assert.ok(lines.length <= 5, `${yaw}: ${lines}`);
        assert.ok(lines.every(line => line.length * .4 * .56 <= Math.max(floor, 1.8 * 1.1)), `${yaw}: ${lines} on ${floor}`);
    }
});

test('a room note wraps on words and keeps a number with its unit', () => {
    assert.deepEqual(noteLines('Air now, 6 min', 4, .17), ['Air now, 6 min']);
    assert.deepEqual(noteLines('Airing, 4 of 9 min', 1.2, .17), ['Airing, 4 of', '9 min']);
    assert.deepEqual(noteLines('', 2, .17), []);
});

test('walls can stand up, follow the camera or stay down', () => {
    const tallest = wallMode => {
        // The same wall faces, projected: a taller wall reaches higher up the screen.
        const { markup } = paintSpace(plan({ furniture: [] }), defaultSpaceCamera, null, { wallMode });
        return Math.min(...[...markup.matchAll(/class="fp-space-wall[^"]*"[^>]*?>\s*<polygon points="([^"]+)"/g)]
            .flatMap(([, points]) => points.split(' ').map(point => Number(point.split(',')[1]))));
    };
    assert.ok(tallest('up') < tallest('cutaway'));
    assert.ok(tallest('cutaway') < tallest('down'));
});

test('daylight follows the clock and colours the model', () => {
    assert.deepEqual(daylights, ['studio', 'morning', 'midday', 'evening', 'night']);
    const at = hour => daylightAt(new Date(2026, 5, 1, hour, 0));
    assert.deepEqual([3, 8, 13, 19, 23].map(at), ['night', 'morning', 'midday', 'evening', 'night']);
    const night = paintSpace(plan(), defaultSpaceCamera, null, { daylight: 'night' }).markup;
    const studio = paintSpace(plan(), defaultSpaceCamera, null).markup;
    assert.match(night, /data-daylight="night"/);
    assert.notEqual(night.match(/--fp-shadow:\d+%/g).join(), studio.match(/--fp-shadow:\d+%/g).join());
});

test('rooms can carry a floor finish and a wall colour', () => {
    const finished = plan({ rooms: [{ ...room, floorFinish: 'carpet', wallColor: 'sage' }] });
    assert.ok(validPlan(finished));
    assert.ok(!validPlan(plan({ rooms: [{ ...room, floorFinish: 'lava' }] })));
    assert.ok(!validPlan(plan({ rooms: [{ ...room, wallColor: 'neon' }] })));
    const { markup } = paintSpace(finished, defaultSpaceCamera, null);
    assert.match(markup, /class="fp-space-floor[^"]*" data-item="room" data-floor="carpet"/);
    assert.match(markup, /data-wall="sage"/);
    // Only wood and tiles get a texture layer; a plain finish must not turn black.
    assert.doesNotMatch(markup, /fp-model-texture" data-floor="carpet"/);
});

test('movement and heat sources are part of the catalogue', () => {
    for (const kind of ['fan', 'pet', 'radiator', 'heater']) assert.equal(furnitureCatalog[kind].category, 'motion');
    assert.ok(validPlan(plan()));
});

test('the coverage map finds dead zones and counts overlapping radars', () => {
    const covered = coverageCells(plan({ furniture: [] }));
    assert.ok(covered.length > 200);
    assert.ok(covered.some(cell => cell.seen >= 1));
    const empty = coverageCells(plan({ sensors: [], furniture: [] }));
    assert.ok(empty.every(cell => cell.seen === 0));
    assert.deepEqual(coverageSummary(empty), { none: 100, one: 0, many: 0 });
    const markup = paintCoverageHeat(empty);
    assert.equal(count(markup, /<path/g), 1);
    assert.match(markup, /data-seen="none"/);
});

test('a person can carry a status diamond in 3D', () => {
    const person = { x: 1, y: 1, pose: 'standing', heading: 0 };
    assert.match(paintPerson({ ...person, plumbob: 'none' }, defaultSpaceCamera), /class="fp-plumbob" data-status="none"/);
    assert.doesNotMatch(paintPerson(person, defaultSpaceCamera), /fp-plumbob/);
    assert.doesNotMatch(paintPerson({ ...person, plumbob: 'clear' }), /fp-plumbob/);
});

test('mirror reflection settings are optional and range checked', () => {
    const mirror = { id: 'mirror', roomId: 'room', x: 0, y: 1, angle: 90, width: .6, height: 1.2, base: .4 };
    assert.ok(validPlan(plan({ mirrors: [mirror] })));
    assert.ok(validPlan(plan({ mirrors: [{ ...mirror, protectionEnabled: true, reflectionDepthM: 1.5 }] })));
    assert.ok(!validPlan(plan({ mirrors: [{ ...mirror, protectionEnabled: 'yes' }] })));
    assert.ok(!validPlan(plan({ mirrors: [{ ...mirror, reflectionDepthM: 9 }] })));
});

test('zones that belong to a removed radar go with it, also in the older spelling', () => {
    const zones = [{ id: 'shared' }, { id: 'own', sensorId: 'a' }, { id: 'legacy', sensor_id: 'a' }, { id: 'other', sensorId: 'b' }];
    assert.deepEqual(removeZonesOwnedBySensor(zones, 'a').map(zone => zone.id), ['shared', 'other']);
    assert.deepEqual(removeOrphanedSensorZones(zones, new Set(['b'])).map(zone => zone.id), ['shared', 'other']);
});
