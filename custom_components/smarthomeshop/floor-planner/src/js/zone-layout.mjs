import { assignZoneSlots, zoneLimits } from '../../../panel/src/utils/zone-slots.ts';

export { zoneLimits };

// Editor ids change on import. The stable HA source id is the firmware
// assignment key, never the translated name or a device's entity prefix.
export const sourceKey = sensor => sensor.haSource ?? sensor.id;
export function zoneLayout(zones, sensors) {
    const linked = sensors.filter(sensor => sensor.haDevice);
    const entries = zones.map(item => ({
        item, type: item.type, parts: item.parts, radarSlots: item.radarSlots,
        sensorId: item.haReview === 'owner' ? '__missing__' : item.sensorId
            ? sourceKey(sensors.find(sensor => sensor.id === item.sensorId) ?? { id: '__missing__' }) : null,
    }));
    return assignZoneSlots(entries, linked.map(sourceKey));
}

export function pinZones(zones, sensors) {
    const { bindings, conflicts } = zoneLayout(zones, sensors);
    for (const [entry, pins] of bindings) {
        if (!conflicts.has(entry)) entry.item.radarSlots = pins;
    }
}

export function moveZoneSlot(zones, sensors, item, source, part, slot) {
    const { layouts } = zoneLayout(zones, sensors);
    const layout = layouts.find(candidate => candidate.sensorId === source);
    if (!layout || !Number.isInteger(slot) || slot < 1 || slot > zoneLimits[item.type]
        || !Number.isInteger(part) || !item.parts[part]) return false;
    const group = layout[item.type];
    const current = group.findIndex(entry => entry?.zone.item === item && entry.part === part);
    const other = group[slot - 1];
    if (other && (current < 0 || other.zone.item.haReview)) return false;
    pinZones(zones, sensors);
    const put = (zone, index, value) => {
        if (!Array.isArray(zone.radarSlots)) zone.radarSlots = [];
        let binding = zone.radarSlots.find(pin => pin?.sensorId === source);
        if (!binding) {
            binding = { sensorId: source, slots: [] };
            zone.radarSlots.push(binding);
        }
        binding.slots[index] = value;
    };
    if (other) put(other.zone.item, other.part, current + 1);
    put(item, part, slot);
    return true;
}
