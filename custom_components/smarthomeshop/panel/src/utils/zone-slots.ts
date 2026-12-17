/** Slot numbers are part of the automation API. A sparse slot clears that
 * exact firmware entity, never shifts subsequent zones down. */
export const zoneLimits = { detection: 4, exclusion: 2, entry: 2, interference: 2 } as const;
export type SlotKind = keyof typeof zoneLimits;
export type SlotBinding = { sensorId: string; slots: number[] };
interface SlotZone {
  type: SlotKind;
  sensorId?: string | null;
  parts?: unknown[][];
  radarSlots?: SlotBinding[];
}

export function assignZoneSlots<T extends SlotZone>(zones: T[], sensorIds: string[]) {
  const conflicts = new Set<T>();
  const bindings = new Map<T, SlotBinding[]>();
  type Part = { zone: T; part: number };
  const layouts = sensorIds.map(sensorId => {
    const slots = (type: SlotKind): (Part | null)[] => Array(zoneLimits[type]).fill(null);
    const layout = { detection: slots('detection'), exclusion: slots('exclusion'),
      entry: slots('entry'), interference: slots('interference') };
    const pending: Part[] = [];
    for (const zone of zones) {
      // Unowned entry lines must only count once.
      if (zone.sensorId ? zone.sensorId !== sensorId : zone.type === 'entry' && sensorId !== sensorIds[0]) continue;
      const pins = Array.isArray(zone.radarSlots) ? zone.radarSlots.filter(pin => pin?.sensorId === sensorId) : [];
      if (pins.length > 1 || (pins.length && !Array.isArray(pins[0].slots))) conflicts.add(zone);
      const group = layout[zone.type];
      const count = Math.max(1, zone.parts?.length ?? 0);
      for (let part = 0; part < count; part++) {
        const requested = pins[0]?.slots?.[part];
        if (requested === undefined) pending.push({ zone, part });
        else if (!Number.isInteger(requested) || requested < 1 || requested > group.length || group[requested - 1]) {
          conflicts.add(zone);
        } else group[requested - 1] = { zone, part };
      }
    }
    // Reserve all explicit assignments before filling free slots in legacy order.
    for (const item of pending) {
      const group = layout[item.zone.type];
      const index = group.indexOf(null);
      if (index < 0) conflicts.add(item.zone);
      else group[index] = item;
    }
    for (const group of Object.values(layout)) group.forEach((item, index) => {
      if (!item) return;
      const own = bindings.get(item.zone) ?? [];
      let pin = own.find(binding => binding.sensorId === sensorId);
      if (!pin) {
        pin = { sensorId, slots: [] };
        own.push(pin);
        bindings.set(item.zone, own);
      }
      pin.slots[item.part] = index + 1;
    });
    return { sensorId, ...layout };
  });
  return { layouts, bindings, conflicts };
}
