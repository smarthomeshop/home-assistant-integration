import test from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';
import { zoneCopy } from '../../../panel/src/utils/zone-copy.ts';

// Exercise the actual Lit sender in memory, without connecting to HA.
const bundle = await build({
    entryPoints: [new URL('../../../panel/src/pages/zones-page.ts', import.meta.url).pathname],
    platform: 'node', bundle: true, format: 'esm', write: false,
    tsconfig: new URL('../../../panel/tsconfig.json', import.meta.url).pathname,
});
const { ZonesPage } = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].text).toString('base64'));

const points = [{ x: 200, y: 200 }, { x: 700, y: 200 }, { x: 700, y: 500 }];
const makeZone = (name, type = 'detection') => ({ id: name, name, type, points: type === 'entry' ? points.slice(0, 2) : points });
const sensor = id => ({ id, deviceId: 'device-' + id, x: 1600, y: 0, rotation: 90, mountingMode: 'wall' });

function setup(model = 'ld2450', legacy = false, zones = [makeZone('Kitchen')], sensors = [sensor('a')]) {
    const calls = [];
    const room = { id: 'room', name: 'Room', zones, sensors,
        walls: [[0, 0], [3200, 0], [3200, 5100], [0, 5100]].map(([x1, y1]) => ({ x1, y1 })) };
    const services = { esphome: {} };
    for (const { id } of sensors) for (const action of ['polygon_zone', 'polygon_exclusion', 'entry_line']) {
        services.esphome[id + '_set_' + action] = {};
    }
    const page = Object.assign(new ZonesPage(), {
        hardwareOnly: true, rooms: [room], _selectedRoomId: room.id, _sensors: sensors, _zones: zones,
        _roomPoints: room.walls.map(w => ({ x: w.x1, y: w.y1 })), _mirrors: [],
        hardwareContext: { readOnly: false, zoneAudit: [{ id: room.id, zones: JSON.stringify(zones), blocked: false }] },
        hass: {
            language: 'nl', services, entities: {},
            states: new Proxy({}, { get: () => ({ state: '', attributes: {} }) }),
            callWS: async () => ({ rooms: [structuredClone(room)] }),
            callService: async (...args) => { calls.push(args); },
        },
        _findRadarDevice: id => ({ id, name: id, entityPrefix: id.slice(7), profile: { radarModel: model } }),
        _deviceEntity: (id, domain, [suffix]) => !legacy && domain === 'text' ? 'text.' + id + '_' + suffix : null,
        _hardwareModeMismatch: () => false, _ld2460InstallationReady: () => true,
    });
    return { page, calls };
}

for (const model of ['ld2450', 'ld2460', 'ld6002b']) for (const legacy of [false, true]) {
    test(model + (legacy ? ' service' : ' text') + ': preview and writes agree, including clears', async () => {
        const second = { ...makeZone('Dining'), radarSlots: [{ sensorId: 'a', slots: [3] }] };
        const { page, calls } = setup(model, legacy, [makeZone('Kitchen'), second, makeZone('Door', 'entry')]);
        const preview = page._zoneTransmission();
        assert.deepEqual(preview.issues, []);
        const slots = preview.targets[0].rows.filter(row => row.kind === 'detection');
        assert.deepEqual(slots.map(row => row.label), ['Kitchen', 'Wissen', 'Dining', 'Wissen']);
        await page._pushToESPHome();
        const writes = calls.filter(([, action, data]) => legacy
            ? action === 'a_set_polygon_zone' : data.entity_id.endsWith('polygon_zone_' + data.entity_id.at(-1)));
        assert.deepEqual(writes.map(([, , data]) => data.value ?? data.polygon), slots.map(row => row.value));
        assert.deepEqual(writes.map(([, , data]) => data.zone_id ?? Number(data.entity_id.at(-1))), [1, 2, 3, 4]);
        assert.equal(page._hardwareFeedback.status, 'success');
    });
}

test('invalid, unreviewed, orphaned, conflicting or overflowing zones stop every radar before the first write', async () => {
    const bad = { ...makeZone('Bad'), sensorId: 'b' };
    const pin = { sensorId: 'b', slots: [1] };
    for (const zones of [
        [{ ...bad, points: [...points, { x: 0, y: 5150 }] }],
        [{ ...bad, sensorId: 'gone' }],
        [{ ...bad, parts: [points, []] }],
        [{ ...bad, radarSlots: [pin] }, { ...bad, radarSlots: [pin] }],
        Array.from({ length: 5 }, (_, i) => ({ ...bad, name: String(i) })),
    ]) {
        const { page, calls } = setup('ld2450', false, zones, [sensor('a'), sensor('b')]);
        await page._pushToESPHome();
        assert.equal(page._hardwareFeedback.status, 'warning');
        assert.equal(calls.length, 0);
    }
});

test('a stale drawing, room change or missing endpoint on the second radar prevents partial deployment', async () => {
    for (const change of [
        page => { page.hardwareContext.zoneAudit[0].blocked = true; },
        page => { page.hardwareContext.zoneAudit = []; },
        page => { page.hass.callWS = async () => ({ rooms: [{ ...page.rooms[0], zones: [] }] }); },
        page => { page.hass.callWS = async () => { throw new Error('offline'); }; },
        page => { const resolve = page._deviceEntity; page._deviceEntity = (...args) =>
            resolve(...args) === 'text.device-b_polygon_zone_3' ? null : resolve(...args); },
    ]) {
        const { page, calls } = setup('ld2460', false, [makeZone('Kitchen')], [sensor('a'), sensor('b')]);
        change(page);
        await page._pushToESPHome();
        assert.equal(page._hardwareFeedback.status, 'warning');
        assert.equal(calls.length, 0);
    }
});

test('shared, owned, multipart and automatic mirror exclusions use independent slots per radar', () => {
    const shared = { ...makeZone('Shared'), parts: [points, points.map(p => ({ ...p, x: p.x + 800 }))] };
    const manual = { ...makeZone('Exclude', 'exclusion'), sensorId: 'b', radarSlots: [{ sensorId: 'b', slots: [2] }] };
    const { page } = setup('ld6002b', false, [shared, manual, makeZone('Door', 'entry'), makeZone('Noise', 'interference')],
        [sensor('a'), sensor('b')]);
    page._mirrors = [{ id: 'm', wallIndex: 2, position: 0.5, width: 900, protectionEnabled: true, reflectionDepthMm: 1500 }];
    const { targets: [first, second], issues } = page._zoneTransmission();
    assert.deepEqual(issues, []);
    const labels = (target, kind) => target.rows.filter(row => row.kind === kind).map(row => row.label);
    assert.deepEqual(labels(first, 'detection'), ['Shared · Deel 1', 'Shared · Deel 2', 'Wissen', 'Wissen']);
    assert.deepEqual(labels(first, 'entry'), ['Door', 'Wissen']);
    assert.deepEqual(labels(second, 'entry'), ['Wissen', 'Wissen']);
    assert.deepEqual(labels(second, 'interference'), ['Noise', 'Wissen']);
    assert.deepEqual(labels(first, 'exclusion'), ['Spiegelfilter 1', 'Wissen']);
    assert.deepEqual(labels(second, 'exclusion'), ['Spiegelfilter 1', 'Exclude']);
});

test('all supported locales cover the same labels and formatting placeholders', () => {
    for (const locale of ['nl-NL', 'de-DE', 'fr-FR', 'es-ES', 'en-GB']) {
        const labels = zoneCopy(locale);
        assert.deepEqual(Object.keys(labels), Object.keys(zoneCopy('en')));
        assert.ok(Object.values(labels).every(text => text.length > 0));
        assert.match(labels.snap, /\{mm\}/);
    }
    assert.equal(new Set(['nl', 'de', 'fr', 'es', 'en'].map(key => zoneCopy(key).blocked)).size, 5);
});
