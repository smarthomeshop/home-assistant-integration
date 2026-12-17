import test from 'node:test';
import assert from 'node:assert/strict';
import { projectFromRooms, withHomeAssistantRegistryLinks } from '../../src/ha/ha-rooms.js';
import { saveChanges } from '../../src/ha/ha-save.js';
import { validProject } from '../../src/js/floor-planner-building.mjs';
import { paintZone } from '../../src/js/floor-planner-drawing.mjs';
import { proposeZoneRepair, validStoredZone } from '../../src/js/zone-geometry.mjs';
import { moveZoneSlot, zoneLayout } from '../../src/js/zone-layout.mjs';

const polygon = (id, x, y, right, bottom) => ({
    id, name: String(id), type: 'detection',
    points: [{ x, y }, { x: right, y }, { x: right, y: bottom }, { x, y: bottom }],
});
const corners = [[0, 0], [3200, 0], [3200, 5100], [0, 5100]];
const room = {
    id: 'room', name: 'Room', house: { x: 0, y: 0, floor: 0, rotationDeg: 0 }, ceilingHeightMm: 2600,
    walls: corners.map(([x1, y1], i) => ({ x1, y1, x2: corners[(i + 1) % 4][0], y2: corners[(i + 1) % 4][1] })),
    sensors: [{ id: 'source', deviceId: 'radar', x: 1600, y: 0, rotation: 90, heightMm: 1800, mountingMode: 'wall' }],
    zones: [
        polygon(0, 0, 4400, 700, 5150),
        { ...polygon('old2', 2600, 3760, 3570, 4540), points: [
            { x: 2600, y: 3760 }, { x: 3270, y: 3760 }, { x: 3570, y: 4540 }, { x: 2600, y: 4540 },
        ] },
        polygon('Kueche', 300, 1000, 1300, 2000), polygon('Esstisch', 1700, 2400, 2900, 3800),
    ],
};
const planOf = project => project.floors[0].plan;
const numbers = plan => zoneLayout(plan.zones, plan.sensors).layouts[0].detection.map(part => part?.zone.item.name ?? null);

test('#12: opening old rooms and cached projects reveals skipped records without changing the saved data', () => {
    const initial = structuredClone(room);
    const project = projectFromRooms([room], []);
    const plan = planOf(project);
    assert.deepEqual(plan.zones.map(z => z.haReview), ['geometry', 'geometry', undefined, undefined]);
    assert.match(paintZone(plan.zones[1], p => p, false), /needs-review/);
    assert.ok(validProject(project));
    assert.deepEqual(saveChanges(structuredClone(project), project, [room]).changes, []);
    plan.zones.splice(0, 2);
    const loaded = withHomeAssistantRegistryLinks(project, [room]);
    assert.deepEqual(numbers(planOf(loaded)), ['0', 'old2', 'Kueche', 'Esstisch']);
    assert.equal(planOf(loaded).zones.filter(z => z.haReview).length, 2);
    assert.deepEqual(room, initial);
    const rename = structuredClone(loaded);
    planOf(rename).zones[2].name = 'Kitchen';
    const delta = saveChanges(rename, loaded, [room]).changes[0];
    assert.deepEqual(delta.zones.slice(0, 2), room.zones.slice(0, 2));
});

test('only an explicitly accepted small correction changes a stored polygon', () => {
    const project = projectFromRooms([room], []);
    const edited = structuredClone(project);
    const { rooms: [floor], zones } = planOf(edited);
    const repair = proposeZoneRepair(floor, zones[0]);
    assert.equal(repair.mm, 50);
    assert.equal(proposeZoneRepair(floor, zones[1]), null);
    assert.equal(zones[0].parts[0][2][1], 5.15);
    zones[0].parts = repair.parts;
    delete zones[0].haReview;
    const saved = saveChanges(edited, project, [room]).changes[0];
    assert.equal(saved.zones[0].id, 0);
    assert.equal(saved.zones[0].points[2].y, 5100);
    assert.deepEqual(saved.zones[1], room.zones[1]);
    assert.ok(validStoredZone(room.walls.map(w => ({ x: w.x1, y: w.y1 })), saved.zones[0]));
});

test('delete, reload and explicitly move Kueche and Esstisch without automatic renumbering', () => {
    const project = projectFromRooms([room], []);
    const edited = structuredClone(project);
    planOf(edited).zones.splice(0, 2);
    const cleaned = { ...room, ...saveChanges(edited, project, [room]).changes[0] };
    assert.deepEqual(cleaned.zones.map(z => z.name), ['Kueche', 'Esstisch']);
    const reload = projectFromRooms([cleaned], []);
    assert.deepEqual(numbers(planOf(reload)), [null, null, 'Kueche', 'Esstisch']);
    const reassigned = structuredClone(reload);
    const { zones, sensors } = planOf(reassigned);
    assert.ok(moveZoneSlot(zones, sensors, zones[0], 'source', 0, 1));
    assert.ok(moveZoneSlot(zones, sensors, zones[1], 'source', 0, 2));
    const record = { ...cleaned, ...saveChanges(reassigned, reload, [cleaned]).changes[0] };
    const restored = withHomeAssistantRegistryLinks(reassigned, [record]);
    assert.deepEqual(numbers(planOf(restored)), ['Kueche', 'Esstisch', null, null]);
    assert.equal(planOf(restored).zones.some(z => z.haReview), false);
    assert.deepEqual(saveChanges(structuredClone(restored), restored, [record]).changes, []);
});

test('orphaned legacy owners and incomplete records cannot turn into shared active zones', () => {
    const source = { ...room, zones: [
        { ...room.zones[2], sensor_id: 'gone' }, { ...room.zones[3], parts: [[]] },
    ] };
    const project = projectFromRooms([source], []);
    const { zones } = planOf(project);
    assert.deepEqual(zones.map(z => z.haReview), ['owner', 'record']);
    assert.ok(validProject(project));
    assert.ok(!zones[0].radarSlots);
    const edited = structuredClone(project);
    planOf(edited).zones.pop();
    assert.deepEqual(saveChanges(edited, project, [source]).changes[0].zones, [source.zones[0]]);
});

test('a valid zone missing only from a cached project also requires review', () => {
    const source = { ...room, zones: room.zones.slice(2) };
    const cache = projectFromRooms([source], []);
    planOf(cache).zones.shift();
    const result = withHomeAssistantRegistryLinks(cache, [source]);
    assert.deepEqual(planOf(result).zones.map(z => z.haReview), ['hidden', undefined]);
});

test('an entry line across a concave opening is invalid despite both ends being inside', () => {
    const outline = [[0, 0], [3000, 0], [3000, 1000], [1000, 1000], [1000, 3000], [0, 3000]]
        .map(([x, y]) => ({ x, y }));
    assert.equal(validStoredZone(outline, { type: 'entry', points: [{ x: 2500, y: 500 }, { x: 500, y: 2500 }] }), false);
});
