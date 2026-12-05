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
    // A room too narrow for its name still shows the note, in its middle.
    const narrow = plan({ furniture: [], rooms: [{ ...room, width: 1.4 }] });
    const small = paintSpace(narrow, defaultSpaceCamera, null, { roomNotes: notes }).markup;
    assert.doesNotMatch(small, /<text class="fp-space-room-label"[^>]*>Living</);
    // Too narrow for the name and this note together, it shows the note alone, centred on its letters,
    // the way it shows no name without a note.
    assert.match(small, /<text class="fp-space-room-label fp-space-room-note" data-tone="warn"[^>]*><tspan [^>]*dy="-0.23em">Air now,<\/tspan><tspan [^>]*dy="1.15em">5 min &lt;b&gt;<\/tspan><\/text>/);
    // A shorter note names the room on its first line.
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
    // A note that would be cut off at the foot of a small room shows its short form instead.
    const long = { text: "N'assèche plus, fermez la fenêtre dans Slaapkamer", short: "N'assèche plus", tone: 'warn' };
    const cut = paintPlan(plan({ furniture: [], rooms: [{ ...room, name: 'Badkamer', width: 1.8, depth: 2.6 }] }), false, null, number, null, { roomNotes: new Map([['room', long]]), noteSize: .4 });
    assert.deepEqual([...cut.matchAll(/<tspan x="0"[^>]*>([^<]*)<\/tspan>/g)].map(([, line]) => line.replace(/&#39;/g, "'")), ["N'assèche", 'plus']);
    // With room enough, the whole line is kept.
    const roomy = paintPlan(plan({ furniture: [], rooms: [{ ...room, name: 'Werkkamer', width: 3.4, depth: 4 }] }), false, null, number, null, { roomNotes: new Map([['room', long]]) });
    assert.match(roomy, /fermez/);
});

test('every line of a note in a small room stays on the floor where it sits', () => {
    const bathroom = { ...room, name: 'Badkamer', width: 1.8, depth: 2.6 };
    const text = "N'assèche plus, fermez la fenêtre";
    // How wide the floor is on screen along the line through a point, as twice the distance to its nearest side.
    const floorWidth = (camera, x, y) => {
        const corners = [[0, 0], [1.8, 0], [1.8, 2.6], [0, 2.6]].map(point => projectSpace(point, 0, camera));
        const crossings = corners.map((a, index) => [a, corners[(index + 1) % 4]])
            .filter(([a, b]) => a[1] !== b[1] && (a[1] - y) * (b[1] - y) <= 0)
            .map(([a, b]) => a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]));
        const left = crossings.filter(c => c <= x), right = crossings.filter(c => c > x);
        return left.length && right.length ? 2 * Math.min(x - Math.max(...left), Math.min(...right) - x) : 0;
    };
    // The lines of the note with where each one sits: the baseline follows the dy of every line.
    const layout = (size, camera, note) => {
        const markup = paintSpace(plan({ furniture: [], rooms: [bathroom] }), camera, null, { roomNotes: new Map([['room', { tone: 'warn', ...note }]]), noteSize: size }).markup;
        const [, x, y, dy, body] = markup.match(/<text class="fp-space-room-label fp-space-room-note"[^>]*x="([-.\d]+)" y="([-.\d]+)"(?: dy="([-.\d]+)em")?>(.*?)<\/text>/);
        // One line alone carries its offset on the text itself.
        if (dy) return { x: Number(x), rows: [{ line: body.replace(/&#39;/g, "'"), baseline: Number(y) + Number(dy) * size, name: false }] };
        let baseline = Number(y);
        const rows = [...body.matchAll(/<tspan [^>]*dy="([-.\d]+)em"( class="fp-space-note-name")?>([^<]*)<\/tspan>/g)].map(([, dy, name, line]) => {
            baseline += Number(dy) * size;
            return { line: line.replace(/&#39;/g, "'"), baseline, name: Boolean(name) };
        });
        return { x: Number(x), rows };
    };
    // The usual size, seen from the front: the name, then the whole line on two lines.
    assert.deepEqual(layout(.243, { ...defaultSpaceCamera, yaw: .4 }, { text }).rows.map(row => row.line), ['Badkamer', "N'assèche plus,", 'fermez la fenêtre']);
    for (const size of [.243, .4]) {
        for (const yaw of [0, .4, .8, 1.2, 1.6, 2.4]) {
            const camera = { ...defaultSpaceCamera, yaw };
            for (const note of [{ text }, { text, short: "N'assèche plus" }]) {
                const { x, rows } = layout(size, camera, note);
                // Named on its first line, or, when the name and the note do not fit together, the note alone.
                const alone = !rows[0].name;
                if (!alone) assert.equal(rows[0].line, 'Badkamer');
                const lines = rows.filter(row => !row.name);
                // Without a short form it wraps, but never into a word a line.
                if (!note.short && !alone) {
                    assert.ok(lines.length <= 4, `${size} ${yaw}: ${lines.map(row => row.line)}`);
                    continue;
                }
                // Every line fits the floor at the top of its letters and at its baseline (only a
                // single word under the name may not), on three lines at most. A note alone runs
                // past it by about a letter on each side at most, on two lines at most.
                for (const { line, baseline } of lines) {
                    const room = .9 * Math.min(floorWidth(camera, x, baseline), floorWidth(camera, x, baseline - .7 * size));
                    assert.ok(line.length * size * .56 <= room + (alone ? 1.12 * size : 0) + 1e-9 || (!alone && !line.includes(' ')), `${size} ${yaw}: ${line} on ${room}`);
                }
                if (alone) assert.ok(lines.length <= 2, `${size} ${yaw}: ${lines.map(row => row.line)}`);
                assert.ok(lines.length <= 3, `${size} ${yaw}: ${lines.map(row => row.line)}`);
            }
        }
    }
    // Shown larger on a small card it says only what to do, and keeps the rest for the card and the dashboard.
    assert.deepEqual(layout(.4, defaultSpaceCamera, { text, short: "N'assèche plus" }).rows.map(row => row.line), ['Badkamer', "N'assèche", 'plus']);
    assert.equal(noteLines(text, 1.8 * 1.1, .4).length, 5);
});

test('a note that does not fit under the name of a big room moves to its middle, named on its first line', () => {
    const bedroom = { ...room, name: 'Slaapkamer', width: 4.5, depth: 4 };
    const note = { text: 'Aérez quand il fera plus frais', tone: 'info' };
    const rows = size => {
        const markup = paintSpace(plan({ furniture: [], rooms: [bedroom] }), defaultSpaceCamera, null, { roomNotes: new Map([['room', note]]), noteSize: size }).markup;
        // The name is no longer a label of its own: it is the first line of the note.
        assert.doesNotMatch(markup, /<text class="fp-space-room-label" [^>]*>Slaapkamer<\/text>/);
        return [...markup.matchAll(/<tspan [^>]*>([^<]*)<\/tspan>/g)].map(([, line]) => line);
    };
    // Under the name the floor narrows toward the front corner; in the middle the line fits whole.
    assert.deepEqual(rows(.243), ['Slaapkamer', 'Aérez quand il fera plus frais']);
    // Shown larger, two lines instead of a narrow column of one word a line.
    // The two lines even out: no short last line.
    assert.deepEqual(rows(.4), ['Slaapkamer', 'Aérez quand il', 'fera plus frais']);
    // The short form is only for a note that fits nowhere whole: this one fits whole in the middle.
    Object.assign(note, { short: 'Aérez' });
    assert.deepEqual(rows(.243), ['Slaapkamer', 'Aérez quand il fera plus frais']);
    // A short note keeps its place under the name.
    assert.match(paintSpace(plan({ furniture: [], rooms: [bedroom] }), defaultSpaceCamera, null, { roomNotes: new Map([['room', { text: 'Time is up' }]]), noteSize: .243 }).markup,
        /<text class="fp-space-room-label" [^>]*>Slaapkamer<\/text><text class="fp-space-room-label fp-space-room-note" [^>]*dy="1.6em">Time is up<\/text>/);
});

test('the note of a small room steps down to its short form where it would run into the label next door', () => {
    const bathroom = { ...room, id: 'bath', name: 'Badkamer', x: 4.5, width: 1.8, depth: 2.6 };
    const study = { ...room, id: 'study', name: 'Werkkamer', x: 6.3, width: 3.4, depth: 4 };
    const notes = new Map([
        ['bath', { text: 'Aérez par Slaapkamer, 9 min', short: 'Aérez par Slaapkamer', tiny: 'Aérez maintenant', tone: 'urgent' }],
        ['study', { text: 'Il est temps de fermer', tone: 'warn' }],
    ]);
    const rows = rooms => {
        const markup = paintSpace(plan({ furniture: [], sensors: [], rooms }), defaultSpaceCamera, null, { roomNotes: notes, noteSize: .4 }).markup;
        return [...markup.matchAll(/<text class="fp-space-room-label[^"]*"[^>]*>(.*?)<\/text>/g)]
            .map(([, inner]) => [...inner.matchAll(/<tspan [^>]*>([^<]*)<\/tspan>/g)].map(([, line]) => line).join(' '));
    };
    // Alone, the bathroom shows its whole note.
    assert.deepEqual(rows([bathroom]), ['Badkamer Aérez par Slaapkamer, 9 min']);
    // Next to the study its lines would run into the study's name, so it steps
    // down until they do not; the bigger room keeps its whole note.
    assert.deepEqual(rows([bathroom, study]), ['Badkamer Aérez maintenant', 'Werkkamer Il est temps de fermer']);
});

test('a note with no shorter form moves along its room, clear of the label next door', () => {
    const bathroom = { ...room, id: 'bath', name: 'Badkamer', x: 4.5, width: 1.8, depth: 2.6 };
    const study = { ...room, id: 'study', name: 'Werkkamer', x: 6.3, width: 3.4, depth: 4 };
    const notes = new Map([['bath', { text: 'Aérez maintenant', tone: 'urgent' }], ['study', { text: 'Il est temps de fermer', tone: 'warn' }]]);
    const spot = rooms => {
        const markup = paintSpace(plan({ furniture: [], sensors: [], rooms }), defaultSpaceCamera, null, { roomNotes: notes, noteSize: .45 }).markup;
        const [, x, y, inner] = markup.match(/<text class="fp-space-room-label fp-space-room-note"[^>]*x="([^"]*)" y="([^"]*)"[^>]*>(.*?)<\/text>/);
        return { x: +x, y: +y, text: inner.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim() };
    };
    const alone = spot([bathroom]);
    const beside = spot([bathroom, study]);
    // The same words, named, a little further toward the back of the room.
    assert.equal(beside.text, alone.text);
    assert.equal(beside.text, 'Badkamer Aérez maintenant');
    assert.ok(beside.y < alone.y - .2, `${beside.y} vs ${alone.y}`);
});

test('a note without its room name keeps room from the label next door', () => {
    for (const [width, depth, size] of [[1.4, 2, .45], [1.2, 1.8, .45], [1.6, 2.2, .45], [1.4, 1.6, .5]]) {
        const bathroom = { ...room, id: 'bath', name: 'Badkamer', x: 4.5, width, depth };
        const study = { ...room, id: 'study', name: 'Werkkamer', x: 4.5 + width, width: 3.4, depth: 4 };
        const notes = new Map([['bath', { text: 'Il est temps de fermer', tone: 'warn' }], ['study', { text: 'Fermez les fenêtres', tone: 'warn' }]]);
        const markup = paintSpace(plan({ furniture: [], sensors: [], rooms: [bathroom, study] }), defaultSpaceCamera, null, { roomNotes: notes, noteSize: size }).markup;
        // The first and last baseline of each label, in note sizes.
        const [note, label] = [...markup.matchAll(/<text class="fp-space-room-label fp-space-room-note"[^>]*y="([^"]*)"[^>]*>(.*?)<\/text>/g)].map(([, y, inner]) => {
            const rows = [...inner.matchAll(/<tspan[^>]*dy="([^"]*)em"[^>]*>([^<]*)<\/tspan>/g)];
            const first = +y / size + Number(rows[0][1]);
            return { first, last: first + (rows.length - 1) * 1.15, rows: rows.map(row => row[2]) };
        });
        // Too small for its name: the note alone, on its tinted floor.
        assert.deepEqual(note.rows, ['Il est temps', 'de fermer']);
        assert.match(markup, /class="fp-space-note-floor"/);
        assert.equal(label.rows[0], 'Werkkamer');
        // More than a line apart, so "de fermer" is not read with "Werkkamer".
        assert.ok(label.first - note.last >= 1.4, `${width}x${depth}: ${(label.first - note.last).toFixed(2)}`);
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


test('a note too long for even its short form in the smallest room says only the action', () => {
    const toilet = { ...room, name: 'Badkamer', width: 1.8, depth: 2.6 };
    const note = { text: 'Trocknet nicht mehr, für Slaapkamer offen lassen', short: 'Für Slaapkamer offen lassen', tiny: 'Offen lassen', tone: 'active' };
    const shown = size => [...paintSpace(plan({ furniture: [], rooms: [toilet] }), defaultSpaceCamera, null, { roomNotes: new Map([['room', note]]), noteSize: size }).markup
        .matchAll(/<tspan [^>]*>([^<]*)<\/tspan>/g)].map(([, line]) => line);
    // In 3D, shown larger on a small screen: the name, then the action on one line.
    assert.deepEqual(shown(.3), ['Badkamer', 'Offen lassen']);
    // Larger still, the action alone in the middle of the room, not a column of words.
    assert.deepEqual(shown(.4), ['Offen', 'lassen']);
    // Without its name, the floor of the room takes the colour of the note, so
    // the note reads as this room's; with the name, the floor stays as it is.
    const markup = size => paintSpace(plan({ furniture: [], rooms: [toilet] }), defaultSpaceCamera, null, { roomNotes: new Map([['room', note]]), noteSize: size }).markup;
    assert.match(markup(.4), /<polygon points="[^"]+" class="fp-space-note-floor" data-tone="active"\/>/);
    assert.doesNotMatch(markup(.3), /fp-space-note-floor/);
    // The tint lies on the floor, under the walls, so it never crosses a wall.
    assert.ok(markup(.4).indexOf('fp-space-note-floor') < markup(.4).indexOf('class="fp-space-wall'));
    // At the usual size the short form still fits, with what it is for.
    assert.deepEqual(shown(.243), ['Badkamer', 'Für Slaapkamer', 'offen lassen']);
    // On the flat plan as well, rather than a column of single words.
    const flat = paintPlan(plan({ furniture: [], rooms: [toilet] }), false, null, new Intl.NumberFormat('de'), null, { roomNotes: new Map([['room', note]]), noteSize: .4 });
    assert.deepEqual([...flat.matchAll(/<tspan x="0"[^>]*>([^<]*)<\/tspan>/g)].map(([, line]) => line), ['Offen', 'lassen']);
    // With room enough the whole line stays.
    const roomy = paintSpace(plan({ furniture: [], rooms: [{ ...toilet, width: 4.5, depth: 4 }] }), defaultSpaceCamera, null, { roomNotes: new Map([['room', note]]), noteSize: .243 }).markup;
    assert.match(roomy, /Trocknet nicht mehr/);
});
