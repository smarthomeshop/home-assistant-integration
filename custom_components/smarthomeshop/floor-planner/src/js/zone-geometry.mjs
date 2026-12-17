import { edgePosition, outlineBounds, polygonEdges, roomContains, roomContainsLine, roomCorners } from './floor-planner-geometry.mjs';

// Both the editor and hardware preflight use metres, including the minimum
// area and segment tests. In a concave room, checking vertices alone is unsafe.
export function validZonePart(room, type, part) {
    return Array.isArray(part) && part.length >= 2 && part.length <= 64
        && part.every(p => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite)
            && roomContains(room, { x: p[0], y: p[1] }))
        && (type === 'entry' ? part.length === 2 && Math.hypot(part[1][0] - part[0][0], part[1][1] - part[0][1]) >= .1
            : Boolean(outlineBounds(part, { minSpan: .1, minArea: .025 })))
        && part.every(([x, y], i) => {
            if (type === 'entry' && i === 1) return true;
            const [endX, endY] = part[(i + 1) % part.length];
            return !room.outline || roomContainsLine(room, { x, y }, { x: endX, y: endY });
        });
}

// No rounding on load. This is only a proposal, never applied without consent.
export function proposeZoneRepair(room, zone) {
    if (zone.haReview !== 'geometry') return null;
    const edges = polygonEdges(roomCorners(room));
    let maximum = 0;
    const parts = zone.parts.map(part => part.map(([x, y]) => {
        if (roomContains(room, { x, y })) return [x, y];
        const distance = p => Math.hypot(x - p.x, y - p.y);
        const point = edges.map(([a, b]) => edgePosition(a, b, { x, y })).sort((a, b) => distance(a) - distance(b))[0];
        maximum = Math.max(maximum, distance(point));
        return [point.x, point.y];
    }));
    return maximum > 0 && maximum <= .0500001 && parts.every(part => validZonePart(room, zone.type, part))
        ? { parts, mm: Math.round(maximum * 1000) } : null;
}

// "points" is a legacy alias of the first part, not an extra firmware slot.
// Reject disagreeing records rather than dropping a polygon silently.
export function storedParts(zone) {
    const parts = Array.isArray(zone.parts) && zone.parts.length ? zone.parts : [zone.points];
    if (parts.length > 12 || parts.some(part => !Array.isArray(part) || !part.length || part.length > 64
        || !part.every(p => Number.isFinite(p?.x) && Number.isFinite(p?.y)))) return null;
    if (zone.points?.length && (zone.points.length !== parts[0].length
        || !parts[0].every(({ x, y }, i) => x === zone.points[i]?.x && y === zone.points[i]?.y))) return null;
    return parts;
}

export function validStoredZone(outline, zone) {
    const room = outlineBounds(outline.map(p => [p.x / 1000, p.y / 1000]), { maxCorners: 100 });
    const parts = storedParts(zone);
    return Boolean(room && ['detection', 'entry', 'exclusion', 'interference'].includes(zone.type)
        && (zone.type !== 'entry' || (parts?.length === 1 && (!zone.inDirection || ['left', 'right'].includes(zone.inDirection))))
        && parts?.every(part => validZonePart(room, zone.type, part.map(p => [p.x / 1000, p.y / 1000]))));
}
