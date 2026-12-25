// Generated from floor-planner/src by floor-planner/build.mjs. Edit the source, then rebuild.

// src/ha/host.js
import { StatefulWholeHomeFusion, applyAuthoritativeRuntimeTracking, runtimeSnapshotIsAuthoritative } from "./fusion.js?v=e2198d0ff601";
import { FloorPlanValidationError as FloorPlanValidationError2, floorPlanValidationMessage } from "./safety.js?v=cdebd65a21d6";

// src/js/floor-planner-geometry.mjs
var epsilon = 1e-7;
var maxRoomCorners = 64;
var rectangle = (room) => [
  [room.x, room.y],
  [room.x + room.width, room.y],
  [room.x + room.width, room.y + room.depth],
  [room.x, room.y + room.depth]
];
var roomCorners = (room) => room.outline?.map(([x, y]) => [x + room.x, y + room.y]) ?? rectangle(room);
var polygonEdges = (points) => points.map((point2, index) => [point2, points[(index + 1) % points.length]]);
var cross = (ax, ay, bx, by) => ax * by - ay * bx;
var signedArea = (points) => polygonEdges(points).reduce((area, [[ax, ay], [bx, by]]) => area + ax * by - ay * bx, 0) / 2;
var samePoint = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]) < epsilon;
var onSegment = ([x, y], [ax, ay], [bx, by]) => Math.abs(cross(bx - ax, by - ay, x - ax, y - ay)) < epsilon && x >= Math.min(ax, bx) - epsilon && x <= Math.max(ax, bx) + epsilon && y >= Math.min(ay, by) - epsilon && y <= Math.max(ay, by) + epsilon;
function polygonContains(vertices, x, y, includeEdge = true) {
  let inside = false;
  for (let i = 0, j = vertices.length - 1; i < vertices.length; j = i++) {
    const a = vertices[j], b = vertices[i];
    if (onSegment([x, y], a, b)) return includeEdge;
    if (a[1] > y !== b[1] > y && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) inside = !inside;
  }
  return inside;
}
function roomContains(room, point2, includeEdge = true) {
  const x = point2.x - room.x, y = point2.y - room.y;
  if (!room.outline) return includeEdge ? point2.x >= room.x && point2.y >= room.y && point2.x <= room.x + room.width && point2.y <= room.y + room.depth : x > epsilon && y > epsilon && x < room.width - epsilon && y < room.depth - epsilon;
  if (x < -epsilon || y < -epsilon || x > room.width + epsilon || y > room.depth + epsilon) return false;
  return polygonContains(room.outline, x, y, includeEdge);
}
function crossing(a, b, c, d) {
  const [dx, dy] = [b[0] - a[0], b[1] - a[1]], [ex, ey] = [d[0] - c[0], d[1] - c[1]];
  const determinant = cross(dx, dy, ex, ey);
  if (Math.abs(determinant) < epsilon) return null;
  const [x, y] = [c[0] - a[0], c[1] - a[1]];
  const t = cross(x, y, ex, ey) / determinant, u = cross(x, y, dx, dy) / determinant;
  return t >= -epsilon && t <= 1 + epsilon && u >= -epsilon && u <= 1 + epsilon ? Math.max(0, Math.min(1, t)) : null;
}
function outlineBounds(points, { maxCorners = maxRoomCorners, minSpan = 0.5, maxSpan = 60, minArea = 0.1 } = {}) {
  if (points.length < 3 || points.length > maxCorners || points.some((point2) => !Array.isArray(point2) || point2.length !== 2 || !point2.every(Number.isFinite))) return null;
  const xs = points.map(([x2]) => x2), ys = points.map(([, y2]) => y2);
  const x = Math.min(...xs), y = Math.min(...ys);
  const width = Math.max(...xs) - x, depth = Math.max(...ys) - y;
  const area = signedArea(points);
  if (width < minSpan || depth < minSpan || width > maxSpan || depth > maxSpan || Math.abs(area) < minArea) return null;
  const edges = polygonEdges(points);
  for (let i = 0; i < edges.length; i++) {
    const [a, b] = edges[i];
    if (samePoint(a, b)) return null;
    const c = edges[(i + 1) % edges.length][1];
    if (onSegment(c, a, b) || onSegment(a, b, c)) return null;
    for (let j = i + 2; j < edges.length; j++) {
      if (i === 0 && j === edges.length - 1) continue;
      const [c2, d] = edges[j];
      if (crossing(a, b, c2, d) !== null || onSegment(a, c2, d) || onSegment(b, c2, d) || onSegment(c2, a, b) || onSegment(d, a, b)) return null;
    }
  }
  const outline = (area > 0 ? points : [points[0], ...points.slice(1).reverse()]).map(([px, py]) => [px - x, py - y]);
  return { x, y, width, depth, outline };
}
function validRoomOutline(room) {
  if (!Array.isArray(room.outline)) return false;
  const bounds = outlineBounds(room.outline);
  return Boolean(bounds && Math.abs(bounds.x) < epsilon && Math.abs(bounds.y) < epsilon && Math.abs(bounds.width - room.width) < epsilon && Math.abs(bounds.depth - room.depth) < epsilon && signedArea(room.outline) > 0);
}
function roomLineSpans(room, from, to, includeEdge = true) {
  const a = [from.x, from.y], b = [to.x, to.y];
  const cuts = [0, 1];
  for (const [c, d] of polygonEdges(roomCorners(room))) {
    const t = crossing(a, b, c, d);
    if (t !== null) cuts.push(t);
  }
  cuts.sort((a2, b2) => a2 - b2);
  const spans = [];
  for (let i = 1; i < cuts.length; i++) {
    const start = cuts[i - 1], end = cuts[i];
    if (end - start < epsilon) continue;
    const middle = (start + end) / 2;
    if (roomContains(room, { x: a[0] + (b[0] - a[0]) * middle, y: a[1] + (b[1] - a[1]) * middle }, includeEdge)) {
      if (spans.length && start - spans.at(-1)[1] < epsilon) spans.at(-1)[1] = end;
      else spans.push([start, end]);
    }
  }
  return spans;
}
var roomContainsLine = (room, from, to) => {
  const spans = roomLineSpans(room, from, to);
  return spans[0]?.[0] < epsilon && spans[0][1] > 1 - epsilon;
};
function edgePosition([ax, ay], [bx, by], point2) {
  const dx = bx - ax, dy = by - ay;
  const length = Math.hypot(dx, dy);
  const along = Math.max(0, Math.min(length, ((point2.x - ax) * dx + (point2.y - ay) * dy) / length));
  const angle2 = Math.atan2(dy, dx) * 180 / Math.PI;
  return {
    x: ax + dx * along / length,
    y: ay + dy * along / length,
    along,
    length,
    facing: (angle2 + 540) % 360,
    angle: (angle2 + 360) % 360,
    a: [ax, ay],
    b: [bx, by]
  };
}

// src/js/zone-geometry.mjs
function validZonePart(room, type, part) {
  return Array.isArray(part) && part.length >= 2 && part.length <= 64 && part.every((p) => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite) && roomContains(room, { x: p[0], y: p[1] })) && (type === "entry" ? part.length === 2 && Math.hypot(part[1][0] - part[0][0], part[1][1] - part[0][1]) >= 0.1 : Boolean(outlineBounds(part, { minSpan: 0.1, minArea: 0.025 }))) && part.every(([x, y], i) => {
    if (type === "entry" && i === 1) return true;
    const [endX, endY] = part[(i + 1) % part.length];
    return !room.outline || roomContainsLine(room, { x, y }, { x: endX, y: endY });
  });
}
function storedParts(zone) {
  const parts = Array.isArray(zone.parts) && zone.parts.length ? zone.parts : [zone.points];
  if (parts.length > 12 || parts.some((part) => !Array.isArray(part) || !part.length || part.length > 64 || !part.every((p) => Number.isFinite(p?.x) && Number.isFinite(p?.y)))) return null;
  if (zone.points?.length && (zone.points.length !== parts[0].length || !parts[0].every(({ x, y }, i) => x === zone.points[i]?.x && y === zone.points[i]?.y))) return null;
  return parts;
}

// ../panel/src/utils/zone-slots.ts
var zoneLimits = { detection: 4, exclusion: 2, entry: 2, interference: 2 };
function assignZoneSlots(zones, sensorIds) {
  const conflicts = /* @__PURE__ */ new Set();
  const bindings = /* @__PURE__ */ new Map();
  const layouts = sensorIds.map((sensorId) => {
    const slots2 = (type) => Array(zoneLimits[type]).fill(null);
    const layout = {
      detection: slots2("detection"),
      exclusion: slots2("exclusion"),
      entry: slots2("entry"),
      interference: slots2("interference")
    };
    const pending = [];
    for (const zone of zones) {
      if (zone.sensorId ? zone.sensorId !== sensorId : zone.type === "entry" && sensorId !== sensorIds[0]) continue;
      const pins = Array.isArray(zone.radarSlots) ? zone.radarSlots.filter((pin) => pin?.sensorId === sensorId) : [];
      if (pins.length > 1 || pins.length && !Array.isArray(pins[0].slots)) conflicts.add(zone);
      const group = layout[zone.type];
      const count = Math.max(1, zone.parts?.length ?? 0);
      for (let part = 0; part < count; part++) {
        const requested = pins[0]?.slots?.[part];
        if (requested === void 0) pending.push({ zone, part });
        else if (!Number.isInteger(requested) || requested < 1 || requested > group.length || group[requested - 1]) {
          conflicts.add(zone);
        } else group[requested - 1] = { zone, part };
      }
    }
    for (const item of pending) {
      const group = layout[item.zone.type];
      const index = group.indexOf(null);
      if (index < 0) conflicts.add(item.zone);
      else group[index] = item;
    }
    for (const group of Object.values(layout)) group.forEach((item, index) => {
      if (!item) return;
      const own = bindings.get(item.zone) ?? [];
      let pin = own.find((binding) => binding.sensorId === sensorId);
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

// src/js/zone-layout.mjs
var sourceKey = (sensor) => sensor.haSource ?? sensor.id;
function zoneLayout(zones, sensors) {
  const linked = sensors.filter((sensor) => sensor.haDevice);
  const entries2 = zones.map((item) => ({
    item,
    type: item.type,
    parts: item.parts,
    radarSlots: item.radarSlots,
    sensorId: item.haReview === "owner" ? "__missing__" : item.sensorId ? sourceKey(sensors.find((sensor) => sensor.id === item.sensorId) ?? { id: "__missing__" }) : null
  }));
  return assignZoneSlots(entries2, linked.map(sourceKey));
}
function pinZones(zones, sensors) {
  const { bindings, conflicts } = zoneLayout(zones, sensors);
  for (const [entry, pins] of bindings) {
    if (!conflicts.has(entry)) entry.item.radarSlots = pins;
  }
}

// src/js/floor-planner-furniture.mjs
var entries = {
  living: {
    sofa: [2.25, 0.9, 0.85, "textile", "sofa"],
    corner: [2.8, 1.65, 0.85, "textile", "corner"],
    armchair: [0.85, 0.85, 0.85, "textile", "sofa"],
    coffee: [1.15, 0.6, 0.43, "wood", "table"],
    rug: [2.5, 1.7, 0.02, "ignore", "solid"],
    tv: [1.2, 0.12, 0.68, "mixed", "solid", 0.8],
    plant: [0.55, 0.55, 1.25, "mixed", "solid"]
  },
  work: {
    dining: [1.8, 0.85, 0.76, "wood", "table"],
    chair: [0.48, 0.52, 0.86, "wood", "chair"],
    desk: [1.45, 0.7, 0.76, "wood", "table"],
    island: [1.8, 0.9, 0.92, "wood", "solid"],
    fridge: [0.62, 0.67, 1.85, "metal", "solid"],
    washer: [0.6, 0.65, 0.85, "metal", "solid"]
  },
  sleep: {
    bed: [1.65, 2.1, 0.62, "textile", "bed"],
    nightstand: [0.43, 0.42, 0.52, "wood", "solid"],
    cabinet: [1.25, 0.42, 1.05, "wood", "solid"],
    wardrobe: [1.8, 0.62, 2.25, "wood", "solid"],
    shelves: [1.1, 0.35, 1.85, "wood", "shelves"],
    bath: [1.7, 0.76, 0.56, "stone", "bath"]
  },
  // Things a radar notices: a turning fan or a pet can look like a person,
  // and warm air from a heater moves the air the radar sees.
  motion: {
    fan: [0.42, 0.32, 1.15, "plastic", "solid"],
    pet: [0.8, 0.38, 0.42, "textile", "solid"],
    radiator: [1, 0.1, 0.6, "metal", "solid", 0.12],
    heater: [0.42, 0.26, 0.62, "metal", "solid"]
  },
  divide: {
    screen: [1.5, 0.08, 1.8, "wood", "solid"],
    glass: [1.25, 0.024, 2, "glass", "solid"],
    curtain: [1.8, 0.06, 2.25, "textile", "solid", 0.04],
    custom: [1, 0.5, 1, "mixed", "solid"]
  }
};
var furnitureCatalog = Object.fromEntries(Object.entries(entries).flatMap(([category, models]) => Object.entries(models).map(([kind, [width, depth, height, material, shape, base = 0]]) => [kind, { category, width, depth, height, material, shape, base }])));
var furnitureCategories = Object.keys(entries);
var furnitureMaterials = ["wood", "textile", "metal", "glass", "stone", "plastic", "mixed", "ignore"];
var maxFurniture = 160;
var shapeParts = {
  solid: [[0, 0, 1, 1, 0, 1, "body"]],
  sofa: [
    [0, 0, 1, 1, 0, 0.42, "body"],
    [0.09, 0.19, 0.82, 0.74, 0.42, 0.15, "seat"],
    [0, 0, 1, 0.18, 0.42, 0.58, "body"],
    [0, 0.18, 0.09, 0.82, 0.42, 0.32, "body"],
    [0.91, 0.18, 0.09, 0.82, 0.42, 0.32, "body"]
  ],
  corner: [
    [0, 0, 1, 0.56, 0, 0.42, "body"],
    [0, 0.56, 0.32, 0.44, 0, 0.42, "body"],
    [0.05, 0.12, 0.9, 0.4, 0.42, 0.15, "seat"],
    [0.05, 0.52, 0.24, 0.43, 0.42, 0.15, "seat"],
    [0, 0, 1, 0.12, 0.42, 0.58, "body"]
  ],
  table: [
    [0, 0, 1, 1, 0.89, 0.11, "top"],
    ...[0.08, 0.85].flatMap((x) => [0.08, 0.85].map((y) => [x, y, 0.07, 0.07, 0, 0.89, "frame"]))
  ],
  chair: [
    [0.04, 0.05, 0.92, 0.9, 0.47, 0.09, "seat"],
    [0.06, 0, 0.88, 0.11, 0.56, 0.44, "body"],
    ...[0.1, 0.82].flatMap((x) => [0.1, 0.82].map((y) => [x, y, 0.08, 0.08, 0, 0.47, "frame"]))
  ],
  bed: [
    [0, 0, 1, 1, 0, 0.57, "body"],
    [0.02, 0.02, 0.96, 0.96, 0.57, 0.2, "seat"],
    [0.04, 0.29, 0.92, 0.68, 0.77, 0.07, "duvet"],
    [0.08, 0.06, 0.36, 0.18, 0.77, 0.09, "pillow"],
    [0.56, 0.06, 0.36, 0.18, 0.77, 0.09, "pillow"],
    [0, 0, 1, 0.06, 0.57, 0.43, "body"]
  ],
  shelves: [
    [0, 0, 0.07, 1, 0, 1, "frame"],
    [0.93, 0, 0.07, 1, 0, 1, "frame"],
    ...[0, 0.28, 0.56, 0.79, 0.96].map((z) => [0.07, 0, 0.86, 1, z, 0.04, "top"])
  ],
  bath: [
    [0, 0, 1, 1, 0, 0.22, "body"],
    [0, 0, 0.08, 1, 0.22, 0.78, "body"],
    [0.92, 0, 0.08, 1, 0.22, 0.78, "body"],
    [0.08, 0, 0.84, 0.09, 0.22, 0.78, "body"],
    [0.08, 0.91, 0.84, 0.09, 0.22, 0.78, "body"]
  ]
};

// src/js/ceilsense-room-model.mjs
var mountingRanges = { ld2412: [2, 3], ld2460: [2, 3], ld6002b: [2, 3] };
var plannerRadars = [...Object.keys(mountingRanges), "combined"];
var slots = [0.5, 0.25, 0.75, 1 / 6, 5 / 6];

// src/js/floor-planner-ceiling.mjs
var ceilingHeightLimits = [1, 12];
var ceilingDirections = ["x+", "x-", "y+", "y-"];
var isHeight = (height) => Number.isFinite(height) && height >= ceilingHeightLimits[0] && height <= ceilingHeightLimits[1];
function validCeiling(room) {
  if (!isHeight(room.height)) return false;
  if (room.ceiling == null) return true;
  const { type, high, direction } = room.ceiling;
  return (type === "slope" || type === "gable") && isHeight(high) && high > room.height && ceilingDirections.includes(direction) && (type !== "gable" || direction.endsWith("+"));
}
var activeCeiling = (room) => validCeiling(room) ? room.ceiling : null;
function ceilingPosition(room, point2) {
  const alongX = activeCeiling(room)?.direction.startsWith("x");
  const position = alongX ? (point2.x - room.x) / room.width : (point2.y - room.y) / room.depth;
  return Math.max(0, Math.min(1, position));
}
function ceilingHeightAt(room, point2) {
  const ceiling = activeCeiling(room);
  if (!ceiling) return room.height;
  const position = ceilingPosition(room, point2);
  const { type, direction, high } = ceiling;
  const proportion = type === "gable" ? 1 - Math.abs(2 * position - 1) : direction.endsWith("+") ? position : 1 - position;
  return Number((room.height + (high - room.height) * proportion).toFixed(6));
}

// src/js/floor-planner-underlay.mjs
var bound = (value, min, max) => Number.isFinite(value) && value >= min && value <= max;
var maxImageData = 32e4;
var wholeImage = Object.freeze({ x: 0, y: 0, width: 1, height: 1 });
function validUnderlay(image) {
  return image && typeof image.data === "string" && image.data.length <= maxImageData && /^data:image\/jpeg;base64,[a-z\d+/]+={0,2}$/i.test(image.data) && bound(image.ratio, 0.04, 25) && bound(image.width, 0.5, 220) && bound(image.x, -250, 250) && bound(image.y, -250, 250) && bound(image.opacity, 10, 85) && (image.roomTransparency === void 0 || bound(image.roomTransparency, 0, 100));
}

// src/js/floor-planner-model.mjs
var devices = {
  "ceilsense-mini": { name: "CeilSense Mini", image: "/images/ceilsense/final/mini-iso.webp", mount: "ceiling", defaultRadar: "ld2412", coming: true },
  "ceilsense-v2": { name: "CeilSense V2", image: "/images/ceilsense/final/v2-iso.webp", mount: "ceiling", defaultRadar: "ld2412" },
  "ceilsense-pro": { name: "CeilSense Pro", image: "/images/ceilsense/final/pro-iso.webp", mount: "ceiling", defaultRadar: "ld2412", coming: true },
  ceilsense: { name: "CeilSense V1", mount: "ceiling" },
  ultimatesensor: { name: "UltimateSensor", mount: "wall" },
  "ultimatesensor-mini": { name: "UltimateSensor Mini", mount: "wall" },
  "ultimatesensor-v2": { name: "UltimateSensor V2", image: "/assets/ultimatesensor-v2-white-hero.webp", mount: "wall", defaultRadar: "ld2450" },
  "ultimatesensor-mini-v2": { name: "UltimateSensor Mini V2", image: "/assets/ultimatesensor-mini-v2-white-hero.webp", mount: "wall", defaultRadar: "ld2450" },
  wallsense: { name: "WallSense", image: "/images/wallsense/hero-2026-09-22-512.webp", mount: "wall", defaultRadar: "ld2450", coming: true }
};
var sensorTilt = { min: -30, max: 75 };
var sensorPan = 85;
function installationsFor(model) {
  if (model === "wallsense") return ["wall-recessed"];
  if (devices[model]?.mount === "ceiling") return ["ceilsense-mini", "ceilsense-pro"].includes(model) ? ["ceiling-recessed", "ceiling-surface"] : ["ceiling-recessed"];
  return ["ultimatesensor-v2", "ultimatesensor-mini-v2"].includes(model) ? ["freestanding", "wall-bracket"] : ["freestanding"];
}
function radarsFor(model) {
  const device = devices[model];
  if (!device.defaultRadar) return ["none"];
  if (model === "wallsense") return ["ld2450"];
  if (device.mount === "wall") return ["ld2450", "ld2460"];
  return model === "ceilsense-v2" ? ["none", ...plannerRadars] : plannerRadars.filter((radar) => radar !== "combined");
}
function validSensorRadar(item) {
  if (!item.haDevice) return radarsFor(item.model).includes(item.radar);
  return item.radar === "none" || (devices[item.model].mount === "wall" ? ["ld2450", "ld2460"].includes(item.radar) : plannerRadars.includes(item.radar));
}
var contains = roomContains;
function wallVector(angle2) {
  const radians = angle2 * Math.PI / 180;
  return { x: Math.sin(radians), y: -Math.cos(radians) };
}
function roomForDevice(rooms, item) {
  const facing = wallVector(item.angle);
  const point2 = devices[item.model].mount === "wall" ? { x: item.x + facing.x * 0.08, y: item.y + facing.y * 0.08 } : item;
  return rooms.find((room) => contains(room, point2));
}
var numberBetween = (value, min, max) => Number.isFinite(value) && value >= min && value <= max;
var validRoomDimensions = (room) => numberBetween(room.width, 0.5, 60) && numberBetween(room.depth, 0.5, 60) && validCeiling(room);
var point = (value) => value && numberBetween(value.x, -100, 100) && numberBetween(value.y, -100, 100);
var angle = (value) => Number.isFinite(value) && value >= 0 && value < 360;
var validName = (value) => typeof value === "string" && value.trim().length > 0 && value.length <= 48;
var validMirrorProtection = (item) => (item.protectionEnabled === void 0 || typeof item.protectionEnabled === "boolean") && (item.reflectionDepthM === void 0 || numberBetween(item.reflectionDepthM, 0.25, 6));
var list = (value, check, maximum = 80) => Array.isArray(value) && value.length <= maximum && value.every((item) => item && typeof item.id === "string" && /^[a-z\d-]{1,48}$/i.test(item.id) && check(item));
var floorFinishes = ["boards", "tiles", "carpet", "concrete", "plain"];
var wallColors = ["white", "sand", "sage", "blue", "clay", "grey"];
var validFinish = (room) => (room.floorFinish === void 0 || floorFinishes.includes(room.floorFinish)) && (room.wallColor === void 0 || wallColors.includes(room.wallColor));
function validPlan(plan) {
  if (!plan || ![1, 2, 3].includes(plan.version) || !validName(plan.name)) return false;
  if (plan.underlay !== void 0 && !validUnderlay(plan.underlay)) return false;
  if (!list(plan.rooms, (item) => point(item) && validName(item.name) && validRoomDimensions(item) && validFinish(item) && (item.useSampleName === void 0 || typeof item.useSampleName === "boolean") && (item.outline === void 0 || plan.version >= 2 && validRoomOutline(item)) && (item.obstacles === void 0 || typeof item.obstacles === "boolean") && (item.priority == null || numberBetween(item.priority.x, 0.05, 0.95) && numberBetween(item.priority.y, 0.05, 0.95)))) return false;
  if (!list(plan.walls, (item) => point(item) && point({ x: item.endX, y: item.endY }) && (item.x !== item.endX || item.y !== item.endY))) return false;
  if (!list(plan.doors, (item) => point(item) && angle(item.angle) && numberBetween(item.width, 0.5, 2) && (item.closed === void 0 || typeof item.closed === "boolean"))) return false;
  if (!list(plan.sensors, (item) => point(item) && angle(item.angle) && Object.hasOwn(devices, item.model) && validSensorRadar(item) && (item.installation === void 0 || installationsFor(item.model).includes(item.installation)) && (item.climate === void 0 || item.model === "ceilsense-v2" && typeof item.climate === "boolean") && (item.mountHeight === void 0 || devices[item.model].mount === "wall" && numberBetween(item.mountHeight, 0.15, 6)) && (item.tilt === void 0 || devices[item.model].mount === "wall" && numberBetween(item.tilt, sensorTilt.min, sensorTilt.max)) && (item.pan === void 0 || devices[item.model].mount === "wall" && numberBetween(item.pan, -sensorPan, sensorPan)) && (item.levelMountRoom == null || plan.rooms.some((room) => room.id === item.levelMountRoom && room.ceiling)))) return false;
  if (plan.furniture !== void 0 && !list(plan.furniture, (item) => point(item) && angle(item.angle) && validName(item.name) && Object.hasOwn(furnitureCatalog, item.kind) && furnitureMaterials.includes(item.material) && numberBetween(item.width, 0.02, 12) && numberBetween(item.depth, 0.02, 12) && numberBetween(item.height, 0.01, 6) && numberBetween(item.base, 0, 6), maxFurniture)) return false;
  const roomIds = new Set(plan.rooms.map((room) => room.id));
  for (const key of ["windows", "mirrors"]) {
    if (plan[key] !== void 0 && (plan.version !== 3 || !list(plan[key], (item) => point(item) && angle(item.angle) && roomIds.has(item.roomId) && numberBetween(item.width, 0.1, 8) && numberBetween(item.height, 0.1, 6) && numberBetween(item.base, 0, 6) && (key !== "mirrors" || validMirrorProtection(item))))) return false;
  }
  const sensorIds = new Set(plan.sensors.map((sensor) => sensor.id));
  if (plan.zones !== void 0 && (plan.version !== 3 || !list(plan.zones, (zone) => {
    if (!roomIds.has(zone.roomId) || !validName(zone.name) || !zoneTypes.includes(zone.type) || zone.direction !== void 0 && !["left", "right"].includes(zone.direction) || zone.sensorId != null && !sensorIds.has(zone.sensorId) || !Array.isArray(zone.parts) || zone.parts.length > 12) return false;
    if (zone.haReview) return ["owner", "geometry", "record", "hidden"].includes(zone.haReview) && Number.isInteger(zone.haIndex) && zone.haIndex >= 0 && Boolean(zone.haRoom) && zone.parts.every((part) => Array.isArray(part) && part.length >= 2 && part.length <= 64 && part.every((p) => Array.isArray(p) && p.length === 2 && point({ x: p[0], y: p[1] })));
    const room = plan.rooms.find((room2) => room2.id === zone.roomId);
    return zone.parts.length > 0 && zone.parts.every((part) => validZonePart(room, zone.type, part));
  }))) return false;
  const items = ["rooms", "walls", "doors", "sensors", "furniture", "windows", "mirrors", "zones"].flatMap((key) => plan[key] ?? []);
  return new Set(items.map((item) => item.id)).size === items.length;
}
var zoneTypes = ["detection", "exclusion", "entry", "interference"];
function blankPlan(name) {
  return { version: 1, name, rooms: [], walls: [], doors: [], sensors: [] };
}
var sampleRoomLayout = [
  ["living", 0, 0, 6.5, 4.5],
  ["kitchen", 6.5, 0, 4, 4.5],
  ["office", 0, 4.5, 4, 3.5],
  ["hall", 4, 4.5, 3, 3.5],
  ["bedroom", 7, 4.5, 3.5, 3.5]
];
var upperRoomLayout = [
  ["main-bedroom", 0, 0, 5, 4.5],
  ["child-bedroom", 5, 0, 5.5, 4.5],
  ["bathroom", 0, 4.5, 4, 3.5],
  ["landing", 4, 4.5, 3, 3.5],
  ["study", 7, 4.5, 3.5, 3.5]
];
var sampleRoomIds = new Set([...sampleRoomLayout, ...upperRoomLayout].map(([id]) => id));

// src/js/floor-planner-stairs.mjs
function validStaircase(staircase, floors) {
  if (!staircase || !Number.isFinite(staircase.width) || staircase.width < 0.6 || staircase.width > 2.4) return false;
  const lower = floors.find((floor) => floor.id === staircase.lower);
  const upper = floors.find((floor) => floor.id === staircase.upper);
  if (!lower || upper?.level !== lower.level + 1) return false;
  const { bottom, top } = staircase;
  if (![bottom, top].every((point2) => point2 && [point2.x, point2.y].every((value) => Number.isFinite(value) && Math.abs(value) <= 100))) return false;
  const run = Math.hypot(top.x - bottom.x, top.y - bottom.y);
  return run >= 1 && run <= 8;
}
var steps = 13;
var stairSteps = steps + 2;

// src/js/floor-planner-building.mjs
var buildingFormat = "smarthomeshop-building";
var maxFloors = 12;
var validProject = (value) => validPlan(value) || validBuilding(value);
function validBuilding(value) {
  if (value?.format !== buildingFormat || value.version !== 1 || typeof value.name !== "string" || !value.name.trim() || value.name.length > 48 || !Array.isArray(value.floors) || !value.floors.length || value.floors.length > maxFloors) return false;
  const ids = /* @__PURE__ */ new Set(), levels = /* @__PURE__ */ new Set();
  for (const floor of value.floors) {
    if (!floor || typeof floor.id !== "string" || !/^[a-z\d-]{1,48}$/i.test(floor.id) || ids.has(floor.id) || !Number.isInteger(floor.level) || floor.level < -5 || floor.level > 20 || levels.has(floor.level) || !(floor.name === null || typeof floor.name === "string" && floor.name.trim() && floor.name.length <= 32) || !validPlan(floor.plan)) return false;
    ids.add(floor.id);
    levels.add(floor.level);
  }
  return ids.has(value.activeFloor) && (value.staircase === void 0 || validStaircase(value.staircase, value.floors));
}
function roomContents(plan, room) {
  const edgeRoom = (door) => {
    const angle2 = door.angle * Math.PI / 180;
    const middle = { x: door.x + Math.cos(angle2) * door.width / 2, y: door.y + Math.sin(angle2) * door.width / 2 };
    return plan.rooms.find((candidate) => contains(candidate, middle) || polygonEdges(roomCorners(candidate)).some(([a, b]) => {
      const onWall = edgePosition(a, b, middle);
      return Math.hypot(onWall.x - middle.x, onWall.y - middle.y) < 0.02;
    }))?.id;
  };
  return {
    rooms: [room],
    walls: plan.walls.filter((item) => plan.rooms.find((candidate) => contains(candidate, item) && contains(candidate, { x: item.endX, y: item.endY }))?.id === room.id),
    doors: plan.doors.filter((item) => (item.roomId ?? edgeRoom(item)) === room.id),
    sensors: plan.sensors.filter((item) => roomForDevice(plan.rooms, item)?.id === room.id),
    furniture: (plan.furniture ?? []).filter((item) => plan.rooms.find((candidate) => contains(candidate, item))?.id === room.id),
    ...Object.fromEntries(["windows", "mirrors", "zones"].map((key) => [key, (plan[key] ?? []).filter((item) => item.roomId === room.id)]))
  };
}

// src/ha/ha-rooms.js
import { zoneOwnerIsAvailable } from "./safety.js?v=cdebd65a21d6";

// ../panel/src/utils/radar-coordinates.ts
var normalizeRadarCoordinate = (rawState, coordinateScaleToMm) => {
  if (rawState === null || rawState === void 0) return null;
  const state = String(rawState).trim().toLowerCase();
  if (!state || ["unknown", "unavailable", "none", "null", "nan"].includes(state)) return null;
  const raw = Number.parseFloat(state);
  if (!Number.isFinite(raw) || !Number.isFinite(coordinateScaleToMm) || coordinateScaleToMm <= 0) return null;
  const value = raw * coordinateScaleToMm;
  return Number.isFinite(value) ? value : null;
};
var projectRadarTargetToRoom = (target, placement, projection) => {
  const rotation = (placement.rotation - 90) * Math.PI / 180;
  switch (projection) {
    case "floor_xy":
    case "forward_xy":
      return {
        x: placement.x + target.y * Math.cos(rotation) - target.x * Math.sin(rotation),
        y: placement.y + target.y * Math.sin(rotation) + target.x * Math.cos(rotation)
      };
  }
};

// ../panel/src/utils/reflection-protection.ts
var OUTSIDE_ROOM_SUPPRESSION_MARGIN_MM = 350;
var pointInPolygon = (point2, polygon) => {
  if (polygon.length < 3) return false;
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const a = polygon[i];
    const b = polygon[j];
    const crosses = a.y > point2.y !== b.y > point2.y && point2.x < (b.x - a.x) * (point2.y - a.y) / (b.y - a.y) + a.x;
    if (crosses) inside = !inside;
  }
  return inside;
};
var distanceToPolygonBoundary = (point2, polygon) => {
  if (polygon.length < 2) return Number.POSITIVE_INFINITY;
  let minimum = Number.POSITIVE_INFINITY;
  for (let index = 0; index < polygon.length; index += 1) {
    const start = polygon[index];
    const end = polygon[(index + 1) % polygon.length];
    const dx = end.x - start.x;
    const dy = end.y - start.y;
    const lengthSquared = dx * dx + dy * dy;
    const fraction = lengthSquared > 0 ? Math.max(0, Math.min(
      1,
      ((point2.x - start.x) * dx + (point2.y - start.y) * dy) / lengthSquared
    )) : 0;
    minimum = Math.min(minimum, Math.hypot(
      point2.x - (start.x + fraction * dx),
      point2.y - (start.y + fraction * dy)
    ));
  }
  return minimum;
};
var safelyOutsideRoom = (point2, polygon, marginMm = OUTSIDE_ROOM_SUPPRESSION_MARGIN_MM) => polygon.length >= 3 && !pointInPolygon(point2, polygon) && distanceToPolygonBoundary(point2, polygon) >= marginMm;

// ../panel/src/utils/whole-home.ts
var DEFAULT_ROOM_SIZE = 4e3;
var ROOM_GAP = 700;
var finite = (value, fallback = 0) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
};
var roomPolygon = (room) => (Array.isArray(room.walls) ? room.walls : []).filter((wall) => typeof wall === "object" && wall !== null).map((wall) => ({ x: finite(wall.x1), y: finite(wall.y1) })).filter((point2) => Number.isFinite(point2.x) && Number.isFinite(point2.y));
var safeSuppressionRoomPolygon = (room) => {
  const walls = Array.isArray(room.walls) ? room.walls : [];
  if (walls.length < 3) return [];
  const segments = walls.map((wall) => ({
    start: { x: Number(wall?.x1), y: Number(wall?.y1) },
    end: { x: Number(wall?.x2), y: Number(wall?.y2) }
  }));
  if (segments.some((segment) => ![segment.start.x, segment.start.y, segment.end.x, segment.end.y].every(Number.isFinite) || Math.hypot(segment.end.x - segment.start.x, segment.end.y - segment.start.y) <= 1e-3)) return [];
  if (segments.some((segment, index) => {
    const next = segments[(index + 1) % segments.length];
    return Math.hypot(segment.end.x - next.start.x, segment.end.y - next.start.y) > 1e-3;
  })) return [];
  const points = segments.map((segment) => segment.start);
  if (points.some((point2, index) => points.slice(index + 1).some((other) => Math.hypot(point2.x - other.x, point2.y - other.y) <= 1e-3))) return [];
  const areaTwice = points.reduce((sum, point2, index) => {
    const next = points[(index + 1) % points.length];
    return sum + point2.x * next.y - next.x * point2.y;
  }, 0);
  if (Math.abs(areaTwice) <= 1e-3) return [];
  const cross2 = (a, b, c) => (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
  const onSegment2 = (a, b, point2) => Math.abs(cross2(a, b, point2)) <= 1e-6 && point2.x >= Math.min(a.x, b.x) - 1e-6 && point2.x <= Math.max(a.x, b.x) + 1e-6 && point2.y >= Math.min(a.y, b.y) - 1e-6 && point2.y <= Math.max(a.y, b.y) + 1e-6;
  const intersectsOrTouches = (a, b) => {
    const a1 = cross2(a.start, a.end, b.start);
    const a2 = cross2(a.start, a.end, b.end);
    const b1 = cross2(b.start, b.end, a.start);
    const b2 = cross2(b.start, b.end, a.end);
    return a1 * a2 < 0 && b1 * b2 < 0 || onSegment2(a.start, a.end, b.start) || onSegment2(a.start, a.end, b.end) || onSegment2(b.start, b.end, a.start) || onSegment2(b.start, b.end, a.end);
  };
  for (let first = 0; first < segments.length; first += 1) {
    for (let second = first + 1; second < segments.length; second += 1) {
      if (second === first + 1 || first === 0 && second === segments.length - 1) continue;
      const a = segments[first];
      const b = segments[second];
      if (intersectsOrTouches(a, b)) return [];
    }
  }
  if (segments.some((segment, index) => {
    const next = segments[(index + 1) % segments.length];
    return onSegment2(segment.start, segment.end, next.end) && Math.hypot(next.end.x - segment.end.x, next.end.y - segment.end.y) > 1e-3;
  })) return [];
  return points;
};
var boundsForPoints = (points) => {
  if (!points.length) {
    return {
      minX: -DEFAULT_ROOM_SIZE / 2,
      minY: -DEFAULT_ROOM_SIZE / 2,
      maxX: DEFAULT_ROOM_SIZE / 2,
      maxY: DEFAULT_ROOM_SIZE / 2,
      width: DEFAULT_ROOM_SIZE,
      height: DEFAULT_ROOM_SIZE
    };
  }
  const xs = points.map((point2) => point2.x);
  const ys = points.map((point2) => point2.y);
  const minX = Math.min(...xs);
  const minY = Math.min(...ys);
  const maxX = Math.max(...xs);
  const maxY = Math.max(...ys);
  return {
    minX,
    minY,
    maxX,
    maxY,
    width: Math.max(100, maxX - minX),
    height: Math.max(100, maxY - minY)
  };
};
var roomBounds = (room) => boundsForPoints(roomPolygon(room));
var normaliseQuarterTurn = (value) => {
  const turns = (Math.round(finite(value) / 90) % 4 + 4) % 4;
  return turns * 90;
};
var normaliseHousePlacement = (placement) => ({
  x: finite(placement?.x),
  y: finite(placement?.y),
  floor: Math.max(-5, Math.min(20, Math.round(finite(placement?.floor)))),
  rotationDeg: normaliseQuarterTurn(placement?.rotationDeg),
  visible: placement?.visible !== false
});
var transformHomePoint = (point2, placement) => {
  const radians = placement.rotationDeg * Math.PI / 180;
  const cos = Math.cos(radians);
  const sin = Math.sin(radians);
  return {
    x: placement.x + point2.x * cos - point2.y * sin,
    y: placement.y + point2.x * sin + point2.y * cos
  };
};
var inverseTransformHomePoint = (point2, placement) => {
  const radians = -placement.rotationDeg * Math.PI / 180;
  const dx = point2.x - placement.x;
  const dy = point2.y - placement.y;
  return {
    x: dx * Math.cos(radians) - dy * Math.sin(radians),
    y: dx * Math.sin(radians) + dy * Math.cos(radians)
  };
};
var autoArrangeRooms = (rooms) => {
  const byFloor = /* @__PURE__ */ new Map();
  rooms.forEach((room) => {
    const floor = normaliseHousePlacement(room.house).floor;
    const group = byFloor.get(floor) || [];
    group.push(room);
    byFloor.set(floor, group);
  });
  const arranged = /* @__PURE__ */ new Map();
  for (const [floor, floorRooms] of byFloor) {
    const totalArea = floorRooms.reduce((sum, room) => {
      const bounds = roomBounds(room);
      return sum + bounds.width * bounds.height;
    }, 0);
    const targetRowWidth = Math.max(6e3, Math.sqrt(totalArea) * 1.65);
    let cursorX = 0;
    let cursorY = 0;
    let rowHeight = 0;
    floorRooms.forEach((room) => {
      const bounds = roomBounds(room);
      if (cursorX > 0 && cursorX + bounds.width > targetRowWidth) {
        cursorX = 0;
        cursorY += rowHeight + ROOM_GAP;
        rowHeight = 0;
      }
      const placement = {
        x: cursorX - bounds.minX,
        y: cursorY - bounds.minY,
        floor,
        rotationDeg: 0,
        visible: room.house?.visible !== false
      };
      arranged.set(room.id, { ...room, house: placement });
      cursorX += bounds.width + ROOM_GAP;
      rowHeight = Math.max(rowHeight, bounds.height);
    });
  }
  return rooms.map((room) => arranged.get(room.id) || { ...room, house: normaliseHousePlacement(room.house) });
};
var EntityReportReceiptTracker = class {
  constructor() {
    this.receipts = /* @__PURE__ */ new Map();
  }
  state(entityId, value, nowMs = Date.now(), serverNowMs = nowMs) {
    if (!value) return void 0;
    const timestamp = value.last_reported || value.last_updated || "";
    const reportedAtMs = Date.parse(timestamp);
    const serverReferenceMs = Number.isFinite(serverNowMs) ? serverNowMs : nowMs;
    const validityLimitMs = Math.max(nowMs, serverReferenceMs);
    if (!Number.isFinite(reportedAtMs) || reportedAtMs > validityLimitMs || reportedAtMs > serverReferenceMs + 1e4) {
      return { ...value, received_at_ms: Number.NaN };
    }
    const normalizedReceivedAt = nowMs - Math.max(0, serverReferenceMs - reportedAtMs);
    const signature = `${timestamp}|${value.state}`;
    const existing = this.receipts.get(entityId);
    if (!existing || existing.signature !== signature) {
      this.receipts.set(entityId, { signature, receivedAtMs: normalizedReceivedAt });
      return { ...value, received_at_ms: normalizedReceivedAt };
    }
    return { ...value, received_at_ms: existing.receivedAtMs };
  }
  clear() {
    this.receipts.clear();
  }
};
var latestReportTimestamp = (values, fallback = Date.now()) => {
  const timestamps = values.map((value) => Date.parse(value.last_reported || value.last_updated || "")).filter(Number.isFinite);
  return timestamps.length ? Math.max(...timestamps) : fallback;
};
var latestIndependentReportTimestamp = (states, excludedEntityIds, fallback = Date.now()) => latestReportTimestamp(
  Object.entries(states).filter(([entityId]) => !excludedEntityIds.has(entityId)).map(([, state]) => state),
  fallback
);
var pointInPolygon2 = (point2, polygon) => {
  let inside = false;
  for (let current = 0, previous = polygon.length - 1; current < polygon.length; previous = current++) {
    const a = polygon[current];
    const b = polygon[previous];
    const intersects = a.y > point2.y !== b.y > point2.y && point2.x < (b.x - a.x) * (point2.y - a.y) / (b.y - a.y || Number.EPSILON) + a.x;
    if (intersects) inside = !inside;
  }
  return inside;
};
var polygonInteriorPoint = (polygon) => {
  const bounds = boundsForPoints(polygon);
  const center = { x: (bounds.minX + bounds.maxX) / 2, y: (bounds.minY + bounds.maxY) / 2 };
  if (polygon.length < 3 || pointInPolygon2(center, polygon)) return center;
  let best = null;
  let bestDistance = Number.POSITIVE_INFINITY;
  const yLevels = [...new Set(polygon.map((point2) => point2.y))].sort((a, b) => a - b);
  for (let level = 0; level < yLevels.length - 1; level += 1) {
    if (yLevels[level + 1] - yLevels[level] < 1e-3) continue;
    const y = (yLevels[level] + yLevels[level + 1]) / 2;
    const intersections = [];
    for (let index = 0; index < polygon.length; index += 1) {
      const a = polygon[index];
      const b = polygon[(index + 1) % polygon.length];
      if (a.y > y === b.y > y) continue;
      intersections.push(a.x + (y - a.y) * (b.x - a.x) / (b.y - a.y));
    }
    intersections.sort((a, b) => a - b);
    for (let index = 0; index + 1 < intersections.length; index += 2) {
      const candidate = { x: (intersections[index] + intersections[index + 1]) / 2, y };
      const distance2 = Math.hypot(candidate.x - center.x, candidate.y - center.y);
      if (distance2 < bestDistance) {
        best = candidate;
        bestDistance = distance2;
      }
    }
  }
  return best || polygon[0] || center;
};
var roomInteriorPoint = (room) => polygonInteriorPoint(roomPolygon(room));

// ../panel/src/utils/furniture-catalog.ts
var FURNITURE_CATALOG = [
  { id: "bed-single", label: "Single Bed", category: "bedroom", icon: "mdi:bed", defaultWidth: 900, defaultDepth: 2e3, defaultHeight: 500 },
  { id: "bed-double", label: "Double Bed", category: "bedroom", icon: "mdi:bed-double", defaultWidth: 1400, defaultDepth: 2e3, defaultHeight: 500 },
  { id: "bed-king", label: "King Bed", category: "bedroom", icon: "mdi:bed-king", defaultWidth: 1800, defaultDepth: 2e3, defaultHeight: 500 },
  { id: "nightstand", label: "Nightstand", category: "bedroom", icon: "mdi:table-furniture", defaultWidth: 450, defaultDepth: 450, defaultHeight: 500 },
  { id: "wardrobe", label: "Wardrobe", category: "bedroom", icon: "mdi:wardrobe", defaultWidth: 1200, defaultDepth: 600, defaultHeight: 2e3 },
  { id: "sofa-2seat", label: "2-Seat Sofa", category: "living-room", icon: "mdi:sofa", defaultWidth: 1600, defaultDepth: 900, defaultHeight: 800 },
  { id: "sofa-3seat", label: "3-Seat Sofa", category: "living-room", icon: "mdi:sofa", defaultWidth: 2200, defaultDepth: 900, defaultHeight: 800 },
  { id: "armchair", label: "Armchair", category: "living-room", icon: "mdi:seat", defaultWidth: 900, defaultDepth: 900, defaultHeight: 800 },
  { id: "coffee-table", label: "Coffee Table", category: "living-room", icon: "mdi:table", defaultWidth: 1200, defaultDepth: 600, defaultHeight: 400 },
  { id: "tv-stand", label: "TV Stand", category: "living-room", icon: "mdi:television", defaultWidth: 1600, defaultDepth: 450, defaultHeight: 500 },
  { id: "bookshelf", label: "Bookshelf", category: "living-room", icon: "mdi:bookshelf", defaultWidth: 800, defaultDepth: 300, defaultHeight: 1800 },
  { id: "desk", label: "Desk", category: "office", icon: "mdi:desk", defaultWidth: 1400, defaultDepth: 700, defaultHeight: 750 },
  { id: "office-chair", label: "Office Chair", category: "office", icon: "mdi:seat", defaultWidth: 600, defaultDepth: 600, defaultHeight: 1100 },
  { id: "dining-table-4", label: "Dining Table (4)", category: "dining", icon: "mdi:table-chair", defaultWidth: 1200, defaultDepth: 800, defaultHeight: 750 },
  { id: "dining-table-6", label: "Dining Table (6)", category: "dining", icon: "mdi:table-chair", defaultWidth: 1800, defaultDepth: 900, defaultHeight: 750 },
  { id: "dining-chair", label: "Dining Chair", category: "dining", icon: "mdi:chair-rolling", defaultWidth: 450, defaultDepth: 500, defaultHeight: 900 }
];
function getFurnitureById(id) {
  return FURNITURE_CATALOG.find((f) => f.id === id);
}

// src/ha/ha-rooms.js
var defaultProjectName = "My home";
var finite2 = (value) => typeof value === "number" && Number.isFinite(value);
var finitePoint = (value) => value && finite2(value.x) && finite2(value.y);
var metres = (millimetres2) => Number((millimetres2 / 1e3).toFixed(7));
var degrees = (value) => (value % 360 + 360) % 360;
var safeName = (value, fallback) => String(value || fallback).trim().slice(0, 48) || fallback;
var frameMetres = (value) => Math.round(value * 1e3) / 1e6;
var furnitureAliases = {
  table: "dining",
  "coffee-table": "coffee",
  "tv-stand": "cabinet",
  bookshelf: "shelves",
  "office-chair": "chair",
  "dining-chair": "chair"
};
function plannerFurnitureKind(type) {
  if (Object.hasOwn(furnitureCatalog, type)) return type;
  if (typeof type !== "string") return "custom";
  if (type.startsWith("bed-")) return "bed";
  if (type.startsWith("sofa-")) return "sofa";
  if (type.startsWith("dining-table-")) return "dining";
  return furnitureAliases[type] ?? "custom";
}
var roomGap = 700;
var maxRowWidth = 8e4;
function roomsInHouse(rooms) {
  const placed = /* @__PURE__ */ new Map();
  rooms.filter((room) => room.house).forEach((room) => placed.set(room.id, { ...room, house: normaliseHousePlacement(room.house) }));
  const floors = new Set(rooms.map((room) => normaliseHousePlacement(room.house).floor));
  for (const floor of floors) {
    const missing = rooms.filter((room) => !room.house && normaliseHousePlacement(room.house).floor === floor);
    if (!missing.length) continue;
    const existing = [...placed.values()].filter((room) => room.house.floor === floor);
    if (!existing.length) {
      autoArrangeRooms(missing).forEach((room) => placed.set(room.id, room));
      continue;
    }
    const bounds = existing.map((room) => boundsForPoints(roomPolygon(room).map((point2) => transformHomePoint(point2, room.house))));
    const startX = Math.max(...bounds.map((box) => box.maxX)) + roomGap;
    let x = startX;
    let y = Math.min(...bounds.map((box) => box.minY));
    let rowHeight = 0;
    for (const room of missing) {
      const box = roomBounds(room);
      if (x > startX && x + box.width > maxRowWidth) {
        x = startX;
        y += rowHeight + roomGap;
        rowHeight = 0;
      }
      const house = normaliseHousePlacement({ x: x - box.minX, y: y - box.minY, floor, rotationDeg: 0, visible: true });
      placed.set(room.id, { ...room, house });
      x += box.width + roomGap;
      rowHeight = Math.max(rowHeight, box.height);
    }
  }
  return rooms.map((room) => placed.get(room.id) || { ...room, house: normaliseHousePlacement(room.house) });
}
function roomViews(rooms, profiles = []) {
  const profileByDevice = new Map(profiles.map(({ device_id: id, profile }) => [id, profile]));
  const placed = roomsInHouse(rooms);
  const floors = [...new Set(placed.map((room) => room.house.floor))].sort((a, b) => a - b);
  const views = placed.map((room, index) => {
    const id = "ha-room-" + index;
    const toPlan = (point2) => {
      const home = transformHomePoint(point2, room.house);
      return { x: metres(home.x), y: metres(home.y) };
    };
    const outline = outlineBounds(roomPolygon(room).map((point2) => {
      const { x, y } = toPlan(point2);
      return [x, y];
    }), { maxCorners: 100, minSpan: 0.01, maxSpan: Infinity, minArea: 1e-4 });
    const height = finite2(room.ceilingHeightMm) ? metres(room.ceilingHeightMm) : 2.45;
    const floor = outline ? { id, name: room.name, ...outline, height } : null;
    const opening = (item) => {
      const wall = room.walls?.[item.wallIndex];
      if (!wall || !finite2(item.position) || !finite2(item.width)) return null;
      const start = { x: wall.x1, y: wall.y1 }, end = { x: wall.x2, y: wall.y2 };
      if (!finitePoint(start) || !finitePoint(end)) return null;
      const from = toPlan(start), to = toPlan(end);
      const dx = to.x - from.x, dy = to.y - from.y, length = Math.hypot(dx, dy);
      if (!length || item.width <= 0) return null;
      const width = Math.min(length, metres(item.width));
      const along = Math.max(0, Math.min(length - width, item.position * length - width / 2));
      return {
        roomId: id,
        x: from.x + dx / length * along,
        y: from.y + dy / length * along,
        width,
        angle: degrees(Math.atan2(dy, dx) * 180 / Math.PI),
        height: item.height > 0 ? metres(item.height) : null
      };
    };
    const doors = (room.doors ?? []).flatMap((door, index2) => {
      const placedDoor = opening(door);
      return placedDoor ? [{ ...placedDoor, id: id + "-door-" + index2 }] : [];
    });
    const openings = (items, kind, base, height2, extras = () => ({})) => (items ?? []).flatMap((item, index2) => {
      const placedItem = opening(item);
      return placedItem ? [{ ...placedItem, id: id + "-" + kind + "-" + index2, base, height: placedItem.height ?? height2, ...extras(item) }] : [];
    });
    const windows = openings(room.windows, "window", 1.15, 1.1);
    const mirrors = openings(room.mirrors, "mirror", 0.3, 1.8, (mirror) => ({
      protectionEnabled: mirror.protectionEnabled === true,
      reflectionDepthM: finite2(mirror.reflectionDepthMm) ? Math.max(0.25, Math.min(6, mirror.reflectionDepthMm / 1e3)) : 2
    }));
    const furniture = (room.furniture ?? []).flatMap((item, index2) => {
      if (!finitePoint(item)) return [];
      const type = item.typeId ?? item.type;
      const kind = plannerFurnitureKind(type);
      const model = furnitureCatalog[kind];
      const designer = getFurnitureById(type);
      return [{
        id: id + "-furniture-" + index2,
        ...toPlan(item),
        kind,
        material: model.material,
        width: item.width > 0 ? metres(item.width) : model.width,
        // The Room Designer calls the depth of a piece its height on the floor plan.
        depth: item.height > 0 ? metres(item.height) : item.depth > 0 ? metres(item.depth) : model.depth,
        height: designer ? metres(designer.defaultHeight) : model.height,
        base: model.base,
        angle: degrees((item.rotationDeg ?? item.rotation ?? 0) + room.house.rotationDeg)
      }];
    });
    const sources = room.sensors?.length ? room.sensors : room.sensor ? [room.sensor] : [];
    const sensors = sources.flatMap((source, index2) => {
      const position = { x: finite2(source.x_m) ? source.x_m * 1e3 : source.x, y: finite2(source.y_m) ? source.y_m * 1e3 : source.y };
      if (!finitePoint(position)) return [];
      const deviceId = source.deviceId ?? source.device_id ?? null;
      const profile = profileByDevice.get(deviceId);
      const mount = source.mountingMode ?? profile?.mounting_mode;
      const product = profile?.detected_product;
      const model = Object.hasOwn(devices, product) && devices[product].mount === mount ? product : mount === "ceiling" ? "ceilsense" : "ultimatesensor";
      return [{
        id: id + "-sensor-" + index2,
        ...toPlan(position),
        model,
        angle: degrees((source.orientation_deg ?? source.rotation ?? 0) + room.house.rotationDeg),
        radar: "none",
        savedHeight: finite2(source.height_m) ? source.height_m : finite2(source.heightMm) ? metres(source.heightMm) : null,
        ...mount === "wall" && finite2(source.tilt_deg) && source.tilt_deg >= sensorTilt.min && source.tilt_deg <= sensorTilt.max && source.tilt_deg !== 0 ? { tilt: source.tilt_deg } : {},
        sourceId: source.id,
        deviceId,
        source
      }];
    });
    const zones = (room.zones ?? []).map((zone) => {
      const parts = storedParts(zone);
      return { zone, parts: parts?.map((part) => part.map(toPlan)) ?? [] };
    });
    const calibration = room.calibration;
    const calibrationOutline = calibration?.enabled && Array.isArray(calibration.corners) && calibration.corners.length === 4 && calibration.corners.every(finitePoint) ? calibration.corners.map(toPlan) : [];
    return { id, room, floor, doors, windows, mirrors, furniture, sensors, sources, zones, calibration, calibrationOutline };
  });
  return { rooms: placed, floors, views };
}
var normalisedProduct = (value) => String(value ?? "").toLowerCase().replace(/[^a-z0-9]+/g, "");
var radarProducts = /* @__PURE__ */ new Set(["ceilsense", "wallsense", "ultimatesensor", "ultimatesensormini"]);
var modelsByLength = Object.keys(devices).sort((a, b) => b.length - a.length);
function homeAssistantRegistry(areas = [], floors = []) {
  const safe = (value, fallback = "") => typeof value === "string" && value.trim() ? value.trim() : fallback;
  const normalizedFloors = (Array.isArray(floors) ? floors : []).flatMap((floor) => {
    const id = safe(floor?.floor_id ?? floor?.id);
    const name = safe(floor?.name);
    return id && name ? [{ id, name, level: Number.isInteger(floor?.level) ? floor.level : null }] : [];
  });
  const floorIds = new Set(normalizedFloors.map((floor) => floor.id));
  const normalizedAreas = (Array.isArray(areas) ? areas : []).flatMap((area) => {
    const id = safe(area?.area_id ?? area?.id);
    const name = safe(area?.name);
    const rawFloor = safe(area?.floor_id ?? area?.floorId);
    return id && name ? [{
      id,
      name,
      // Keep the area-to-floor relation when the floor registry is not
      // available yet. If it is available, reject dangling floor ids.
      floorId: rawFloor && (!floorIds.size || floorIds.has(rawFloor)) ? rawFloor : null
    }] : [];
  });
  return {
    areas: normalizedAreas.sort((a, b) => a.name.localeCompare(b.name)),
    floors: normalizedFloors.sort((a, b) => (a.level ?? 0) - (b.level ?? 0) || a.name.localeCompare(b.name))
  };
}
function plannerDevices(profiles, haDevices, areas = []) {
  const deviceById = new Map(haDevices.map((device) => [device.id, device]));
  const areaById = new Map(areas.map((area) => [area.id, area]));
  const profileById = new Map(profiles.map((entry) => [entry.device_id, entry]));
  const ids = /* @__PURE__ */ new Set([
    ...profileById.keys(),
    ...haDevices.filter((device) => radarProducts.has(normalisedProduct(device.product_type))).map((device) => device.id)
  ]);
  return [...ids].flatMap((id) => {
    const device = deviceById.get(id);
    const entry = profileById.get(id);
    const profile = entry?.profile;
    if (device?.hidden) return [];
    const product = normalisedProduct(device?.product_type ?? profile?.detected_product);
    const modelName = normalisedProduct(device?.model ?? entry?.model);
    const mount = profile?.mounting_mode ?? (product === "ceilsense" ? "ceiling" : "wall");
    const model = modelsByLength.find((name) => modelName.startsWith(normalisedProduct(name)) && devices[name].mount === mount) ?? modelsByLength.find((name) => normalisedProduct(name) === product && devices[name].mount === mount) ?? (mount === "ceiling" ? "ceilsense" : "ultimatesensor");
    const radarModel = profile?.radar_model?.toLowerCase();
    const radar = (mount === "ceiling" ? ["ld2412", "ld2460", "ld6002b", "combined"] : ["ld2450", "ld2460"]).includes(radarModel) ? radarModel : "none";
    const height = profile?.installation_height_m ?? profile?.mounting_height_mm / 1e3;
    const areaId = device?.area_id || null;
    return [{
      id,
      name: device?.name || entry?.name || id,
      model,
      mount,
      radar,
      product: device?.model || device?.product_name || entry?.model || "",
      radarModel: radarModel === "unknown" ? null : radarModel,
      areaId,
      floorId: areaById.get(areaId)?.floorId ?? null,
      mountHeight: mount === "wall" && height >= 0.15 && height <= 6 ? height : void 0,
      // The downward angle the LD2460 firmware was given is where a new placement starts.
      tilt: mount === "wall" && profile?.installation_angle_deg > 0 && profile.installation_angle_deg <= sensorTilt.max ? profile.installation_angle_deg : void 0,
      online: device?.online,
      aliases: [entry?.entity_prefix, ...entry?.aliases ?? []].filter(Boolean)
    }];
  }).sort((a, b) => a.name.localeCompare(b.name));
}
var findPlannerDevice = (devices2, id) => id ? devices2.find((device) => device.id === id) ?? devices2.find((device) => device.aliases.includes(id)) : void 0;
var emptyFloorPlan = () => ({ ...blankPlan(defaultProjectName), version: 3, furniture: [], zones: [], windows: [], mirrors: [] });
function projectFromRooms(rooms, profiles, devices2 = []) {
  const layout = roomViews(rooms, profiles);
  const skippedRooms = [];
  const floors = (layout.floors.length ? layout.floors : [0]).map((level) => ({
    id: `floor-${level < 0 ? "b" + -level : level}`,
    level,
    name: null,
    plan: emptyFloorPlan()
  }));
  for (const view of layout.views) {
    if (!view.floor) {
      skippedRooms.push(view.room?.name || view.room?.id || "Room");
      continue;
    }
    const { room, id } = view;
    const { floor: level, x, y, rotationDeg, visible } = room.house;
    const plan = floors.find((floor) => floor.level === level).plan;
    const lengths = Object.fromEntries(["rooms", "doors", "windows", "mirrors", "furniture", "sensors", "zones"].map((key) => [key, plan[key].length]));
    try {
      plan.rooms.push({
        ...view.floor,
        name: safeName(room.name, "Room"),
        haRoom: room.id,
        ...room.haAreaId ? { haAreaId: room.haAreaId } : {},
        ...room.haFloorId ? { haFloorId: room.haFloorId } : {},
        haFrame: { x: frameMetres(x), y: frameMetres(y), angle: rotationDeg, visible }
      });
      for (const key of ["doors", "windows", "mirrors"]) for (const item of view[key]) {
        const index = Number(item.id.split("-").at(-1));
        const record = room[key]?.[index];
        if (!record) continue;
        const { height, angle: angle2, width } = item;
        if (key === "doors" && (width < 0.5 || width > 2) || key !== "doors" && (width < 0.1 || width > 8 || height < 0.1 || height > 6)) continue;
        const inward = key === "doors" && record.openDirection === "inward";
        const radians = angle2 * Math.PI / 180;
        plan[key].push({
          ...item,
          haIndex: index,
          haRecord: record.id,
          haRoom: room.id,
          ...key === "doors" && record.closed === true ? { closed: true } : {},
          angle: degrees(angle2 + (inward ? 180 : 0)),
          x: item.x + (inward ? Math.cos(radians) * width : 0),
          y: item.y + (inward ? Math.sin(radians) * width : 0)
        });
      }
      for (const item of view.furniture) {
        const index = Number(item.id.split("-").at(-1));
        plan.furniture.push({
          ...item,
          name: safeName(room.furniture[index]?.name, "Furniture"),
          haIndex: index,
          haRecord: room.furniture[index]?.id,
          haRoom: room.id
        });
      }
      for (const sensor of view.sensors) {
        const device = findPlannerDevice(devices2, sensor.deviceId);
        const sameMount = device?.mount === devices[sensor.model].mount;
        const model = sameMount ? device.model : sensor.model;
        const radar = sameMount ? device.radar : "none";
        const { savedHeight, sourceId: sourceId2, deviceId, source, ...item } = sensor;
        const bracket = source.installation === "wall-bracket" && installationsFor(model).includes("wall-bracket");
        const pan = bracket && finite2(source.pan_deg) && source.pan_deg !== 0 && Math.abs(source.pan_deg) <= sensorPan ? { pan: source.pan_deg } : {};
        plan.sensors.push({
          ...item,
          model,
          ...bracket ? { installation: "wall-bracket", ...pan } : {},
          radar: deviceId || radarsFor(model).includes(radar) ? radar : radarsFor(model)[0],
          haSource: sourceId2,
          haRoom: room.id,
          haDevice: deviceId,
          ...devices[sensor.model].mount === "wall" && savedHeight >= 0.15 && savedHeight <= 6 ? { mountHeight: savedHeight } : {}
        });
      }
      reconcileRoomZones(plan, plan.rooms.at(-1), view, false);
      if (!validProject(plan)) throw new Error("unsafe room");
    } catch {
      for (const [key, length] of Object.entries(lengths)) plan[key].length = length;
      skippedRooms.push(room.name || room.id || "Room");
    }
  }
  const project = {
    format: buildingFormat,
    version: 1,
    name: defaultProjectName,
    floors,
    activeFloor: (floors.find((floor) => floor.level === 0) ?? floors[0]).id
  };
  if (!validProject(project)) throw new Error("A room exceeds the safe editor limits. Nothing was changed.");
  if (skippedRooms.length) Object.defineProperty(project, "skippedRooms", { value: skippedRooms, enumerable: false });
  return project;
}
function reconcileRoomZones(plan, room, view, cached) {
  if (!view.zones.length) return;
  const sensors = haRoomContents(plan, room).sensors;
  const roomSources2 = new Set(sensors.map((sensor) => sensor.haSource ?? sensor.id));
  const present = (plan.zones ?? []).filter((item) => item.roomId === room.id);
  const used = /* @__PURE__ */ new Set();
  const ids = new Set((plan.zones ?? []).map((item) => item.id));
  const ordered = view.zones.map(({ zone, parts }, index) => {
    const match = present.find((item2) => !used.has(item2) && (item2.haRecord != null && zone.id != null ? item2.haRecord === zone.id : item2.haIndex === index));
    if (match) used.add(match);
    let id = match?.id ?? view.id + "-zone-" + index;
    while (!match && ids.has(id)) id += "-x";
    ids.add(id);
    const owner = zone.sensorId || zone.sensor_id || null;
    const sensor = sensors.find((item2) => (item2.haSource ?? item2.id) === owner);
    const type = zoneTypes.includes(zone.type) ? zone.type : "detection";
    const drawable = parts.filter((part) => part.length >= 2 && part.every((p) => Math.abs(p.x) <= 100 && Math.abs(p.y) <= 100)).map((part) => part.map((p) => [p.x, p.y]));
    const item = {
      id,
      roomId: room.id,
      haRoom: view.room.id,
      haIndex: index,
      haRecord: zone.id,
      name: safeName(zone.name, "Zone"),
      type,
      sensorId: sensor?.id ?? null,
      parts: drawable,
      ...zone.radarSlots ? { radarSlots: structuredClone(zone.radarSlots) } : {},
      ...type === "entry" ? { direction: zone.inDirection === "right" ? "right" : "left" } : {}
    };
    if (zone.type !== type || !drawable.length || drawable.length !== parts.length || type === "entry" && (parts.length !== 1 || zone.inDirection && !["left", "right"].includes(zone.inDirection))) item.haReview = "record";
    else if (!zoneOwnerIsAvailable(owner, roomSources2)) item.haReview = "owner";
    else if (!drawable.every((part) => validZonePart(room, type, part))) item.haReview = "geometry";
    else if (cached && (!match || match.haReview || match.type !== type || (match.sensorId ?? null) !== item.sensorId || match.parts.length !== drawable.length || match.parts.some((part, i) => part.length !== drawable[i].length || part.some(([x, y], j) => Math.hypot(x - drawable[i][j][0], y - drawable[i][j][1]) > 1e-5)))) item.haReview = "hidden";
    else if (match) item.parts = match.parts;
    return item;
  });
  pinZones(ordered, sensors);
  plan.version = 3;
  plan.zones = [...(plan.zones ?? []).filter((item) => !used.has(item)), ...ordered];
}
function withHomeAssistantRegistryLinks(project, rooms) {
  const links = new Map(rooms.map((room) => [room.id, room]));
  const views = new Map(roomViews(rooms).views.map((view) => [view.room.id, view]));
  const update = (plan) => {
    const result = { ...plan, rooms: plan.rooms.map((room) => {
      const record = links.get(room.haRoom ?? room.id);
      const { haAreaId: _oldArea, haFloorId: _oldFloor, ...plain } = room;
      return record ? {
        ...plain,
        ...record.haAreaId ? { haAreaId: record.haAreaId } : {},
        ...record.haFloorId ? { haFloorId: record.haFloorId } : {}
      } : plain;
    }) };
    for (const room of result.rooms) {
      const view = views.get(room.haRoom ?? room.id);
      if (view) reconcileRoomZones(result, room, view, true);
    }
    return result;
  };
  return project.floors ? { ...project, floors: project.floors.map((floor) => ({ ...floor, plan: update(floor.plan) })) } : update(project);
}
function haRoomContents(plan, room) {
  const contents = roomContents(plan, room);
  const owner = (item, fallback) => {
    const home = plan.rooms.find((candidate) => item.haRoom && candidate.haRoom === item.haRoom);
    return home && contains(home, item) ? home : fallback();
  };
  contents.sensors = plan.sensors.filter((sensor) => owner(sensor, () => roomForDevice(plan.rooms, sensor))?.id === room.id);
  contents.furniture = (plan.furniture ?? []).filter((item) => owner(item, () => plan.rooms.find((candidate) => contains(candidate, item)))?.id === room.id);
  return contents;
}
function withoutHiddenRooms(project) {
  const floors = project.floors?.map((floor) => {
    const hidden = new Set(floor.plan.rooms.filter((room) => room.haFrame?.visible === false).flatMap((room) => Object.values(haRoomContents(floor.plan, room)).flat().map((item) => item.id)));
    if (!hidden.size) return floor;
    return { ...floor, plan: Object.fromEntries(Object.entries(floor.plan).map(([key, value]) => [key, Array.isArray(value) ? value.filter((item) => !hidden.has(item.id)) : value])) };
  });
  if (!floors) return project;
  const visible = { ...project, floors };
  if (visible.staircase && !validProject(visible)) delete visible.staircase;
  return visible;
}

// src/ha/ha-save.js
import { FloorPlanValidationError, zoneOwnerIsAvailable as zoneOwnerIsAvailable2 } from "./safety.js?v=cdebd65a21d6";

// src/js/wall-radar-profiles.mjs
var derate = 0.8;
var wallPresence = { half: 75, pitch: 75, range: 9 * derate };
var wallMotion = { half: 51, pitch: 46, range: 12 * derate };
var wallTrackers = {
  ld2450: { half: 60, pitch: 35, range: 6 * derate, still: 6 * derate, max: 3, maxStill: 3 },
  ld2460: { half: 60, pitch: 45, range: 6 * derate, still: 5 * derate, max: 5, maxStill: 3 }
};

// src/js/floor-planner-radar.mjs
var degree = Math.PI / 180;
var wallMountHeight = 1.4;
function sensorMountHeight(item, room) {
  return devices[item.model].mount === "wall" ? item.mountHeight ?? wallMountHeight : room ? ceilingHeightAt(room, item) : 0;
}

// src/ha/ha-save.js
var same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
var degrees2 = (value) => (value % 360 + 360) % 360;
var millimetres = (metres3) => Math.round(metres3 * 1e6) / 1e3;
var metres2 = (millimetres2) => Math.round(millimetres2 * 1e3) / 1e6;
var distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
var wallTolerance = 25;
var projectFloors = (project) => project.floors ?? [{ id: "ground", level: 0, plan: project }];
var sourceId = (sensor) => sensor.haSource ?? sensor.id;
var projectRooms = (project) => projectFloors(project).flatMap(({ level, plan }) => plan.rooms.map((room) => ({ id: room.haRoom ?? room.id, level, room, items: haRoomContents(plan, room) })));
function deviceRooms(entries2) {
  const rooms = /* @__PURE__ */ new Map();
  for (const { id, items } of entries2) {
    for (const sensor of items.sensors) {
      if (sensor.haDevice) rooms.set(sensor.haDevice, [...rooms.get(sensor.haDevice) ?? [], id]);
    }
  }
  return rooms;
}
function housePlacement(room, level) {
  const frame = room.haFrame ?? { x: room.x, y: room.y, angle: 0, visible: true };
  return { x: millimetres(frame.x), y: millimetres(frame.y), rotationDeg: frame.angle, floor: level, visible: frame.visible };
}
function wallOpening(item, record, walls, toRoom, height, roomName) {
  const radians = item.angle * Math.PI / 180;
  const middle = toRoom({ x: item.x + Math.cos(radians) * item.width / 2, y: item.y + Math.sin(radians) * item.width / 2 });
  const wall = walls.map(({ x1: x12, y1: y12, x2: x22, y2: y22 }, index) => ({ index, ...edgePosition([x12, y12], [x22, y22], middle) })).sort((a, b) => distance(a, middle) - distance(b, middle))[0];
  if (!wall || distance(wall, middle) > wallTolerance) throw new FloorPlanValidationError("opening_off_wall", { room: roomName });
  const { x1, y1, x2, y2 } = walls[wall.index];
  const start = toRoom(item);
  const inward = (middle.x - start.x) * (x2 - x1) + (middle.y - start.y) * (y2 - y1) < 0;
  const { closed: _, ...kept } = record ?? {};
  return {
    ...kept,
    id: record?.id ?? item.id,
    wallIndex: wall.index,
    position: wall.along / wall.length,
    width: millimetres(item.width),
    height: height ?? record?.height ?? 2100,
    ...Object.hasOwn(item, "protectionEnabled") ? {
      protectionEnabled: item.protectionEnabled === true,
      reflectionDepthMm: Math.round(Math.max(0.25, Math.min(6, Number(item.reflectionDepthM) || 2)) * 1e3)
    } : {},
    // A door is open unless it is kept closed; a closed door stops the radars.
    ...height === void 0 ? { openDirection: inward ? "inward" : "outward", ...item.closed ? { closed: true } : {} } : {}
  };
}
function saveChanges(project, saved, haRooms) {
  if (!validProject(project)) throw new FloorPlanValidationError("invalid_project");
  const before = new Map(projectRooms(saved).map((entry) => [entry.id, entry]));
  const entries2 = projectRooms(project);
  const ids = new Set(entries2.map((entry) => entry.id));
  const stored = new Map(haRooms.map((room) => [room.id, room]));
  if (ids.size !== entries2.length) throw new FloorPlanValidationError("duplicate_room");
  const sensors = entries2.flatMap((entry) => entry.items.sensors);
  if (projectFloors(project).flatMap((floor) => floor.plan.sensors).length !== sensors.length) {
    throw new FloorPlanValidationError("sensor_outside_room");
  }
  const earlier = deviceRooms([...before.values()]);
  for (const [device, rooms] of deviceRooms(entries2)) {
    const known = earlier.get(device) ?? [];
    if (rooms.length > 1 && (new Set(rooms).size !== rooms.length || rooms.some((room) => !known.includes(room)))) {
      throw new FloorPlanValidationError("duplicate_device");
    }
  }
  return {
    changes: entries2.flatMap((entry) => roomChange(entry, before.get(entry.id), stored)),
    removed: haRooms.filter((room) => before.has(room.id) && !ids.has(room.id)).map((room) => room.id)
  };
}
function roomChange({ id, room, level, items }, previous, stored) {
  pinZones(items.zones, items.sensors);
  if (previous && previous.level === level && same(previous.items, items)) return [];
  const record = stored.get(id);
  const house = housePlacement(room, level);
  const toRoom = ({ x, y }) => {
    const point2 = inverseTransformHomePoint({ x: millimetres(x), y: millimetres(y) }, house);
    return { x: Math.round(point2.x * 1e3) / 1e3, y: Math.round(point2.y * 1e3) / 1e3 };
  };
  const outline = polygonEdges(roomCorners(room)).map(([from, to]) => {
    const start = toRoom({ x: from[0], y: from[1] }), end = toRoom({ x: to[0], y: to[1] });
    return { x1: start.x, y1: start.y, x2: end.x, y2: end.y };
  });
  const storedWalls = record?.walls ?? [];
  const near = (ax, ay, bx, by) => Math.hypot(ax - bx, ay - by) < 0.01;
  const wallsKept = storedWalls.length === outline.length && storedWalls.every((wall) => outline.some((edge) => near(wall.x1, wall.y1, edge.x1, edge.y1) && near(wall.x2, wall.y2, edge.x2, edge.y2) || near(wall.x1, wall.y1, edge.x2, edge.y2) && near(wall.x2, wall.y2, edge.x1, edge.y1)));
  const walls = wallsKept ? storedWalls : outline;
  const change = {
    id,
    name: record && previous?.room.name === room.name ? record.name : room.name,
    house,
    // Null is deliberate: it lets the backend clear an earlier link.
    haAreaId: room.haAreaId ?? null,
    haFloorId: room.haFloorId ?? null
  };
  if (!wallsKept) change.walls = walls;
  if (previous?.room.height !== room.height) change.ceilingHeightMm = millimetres(room.height);
  for (const key of ["doors", "windows", "mirrors", "furniture", "zones"]) {
    if (wallsKept && same(previous?.items[key], items[key])) continue;
    const records = record?.[key] ?? [];
    const recordIndex = (item) => item.haRecord != null && records[item.haIndex]?.id !== item.haRecord ? records.findIndex((candidate) => candidate.id === item.haRecord) : item.haIndex;
    const shown = new Set((previous?.items[key] ?? []).map(recordIndex));
    const kept = records.filter((_, index) => !shown.has(index));
    if (key === "zones" && kept.length) throw new FloorPlanValidationError("invalid_project");
    if (!wallsKept && ["doors", "windows", "mirrors"].includes(key) && kept.length) {
      throw new FloorPlanValidationError("wall_opening");
    }
    change[key] = [...kept, ...items[key].map((item, index) => {
      const original = item.haRoom === id ? records[recordIndex(item)] : null;
      const unchanged = wallsKept && original && same(previous?.items[key].find((candidate) => candidate.id === item.id), item);
      item.haRoom = id;
      item.haIndex = kept.length + index;
      item.haRecord = original?.id ?? item.id;
      if (key === "zones" && item.haReview) {
        if (!original) throw new FloorPlanValidationError("invalid_project");
        item.haRecord = original.id;
        return original;
      }
      if (unchanged) return key === "zones" ? { ...original, id: item.haRecord, radarSlots: item.radarSlots } : original.id ? original : { ...original, id: item.haRecord };
      if (key === "furniture") {
        const { x, y } = toRoom(item);
        return {
          ...original,
          id: original?.id ?? item.id,
          name: item.name,
          typeId: original?.typeId ?? item.kind,
          x,
          y,
          width: millimetres(item.width),
          height: millimetres(item.depth),
          rotationDeg: degrees2(item.angle - house.rotationDeg)
        };
      }
      if (key === "zones") {
        const parts = item.parts.map((part) => part.map(([x, y]) => toRoom({ x, y })));
        const owner = items.sensors.find((sensor) => sensor.id === item.sensorId);
        const { sensor_id: _legacyOwner, ...zone } = original ?? {};
        if (!zoneOwnerIsAvailable2(item.sensorId, new Set(items.sensors.map((sensor) => sensor.id)))) {
          throw new FloorPlanValidationError("zone_owner_outside_room", { room: room.name });
        }
        return {
          ...zone,
          id: original?.id ?? item.id,
          name: item.name,
          type: item.type,
          points: parts[0],
          parts,
          sensorId: owner ? sourceId(owner) : null,
          radarSlots: item.radarSlots,
          ...item.type === "entry" ? { inDirection: item.direction ?? "right" } : {}
        };
      }
      return wallOpening(item, original, walls, toRoom, key === "doors" ? void 0 : millimetres(item.height), room.name);
    })];
  }
  if (!same(previous?.items.sensors, items.sensors) || previous?.room.height !== room.height) {
    const shown = new Set((previous?.items.sensors ?? []).map(sourceId));
    const kept = (record?.sensors ?? []).filter((source) => !shown.has(source.id));
    change.sensors = [...kept, ...items.sensors.map((sensor) => {
      const source = stored.get(sensor.haRoom)?.sensors?.find((candidate) => candidate.id === sensor.haSource);
      if (source && record?.calibration?.enabled && record.calibration.sensorId === source.id && (source.deviceId ?? source.device_id ?? null) !== (sensor.haDevice ?? null)) {
        throw new FloorPlanValidationError("calibration_device", { room: record.name });
      }
      const { x, y } = toRoom(sensor);
      const rotation = degrees2(sensor.angle - house.rotationDeg);
      const mount = devices[sensor.model].mount;
      const height = sensor.mountHeight ?? (mount === "ceiling" && previous?.room.height === room.height ? source?.height_m : null) ?? sensorMountHeight(sensor, room);
      const { device_id: _legacyDevice, tilt_deg: _tilt, installation: _installation, pan_deg: _pan, ...rest } = source ?? {};
      return {
        ...rest,
        id: sourceId(sensor),
        deviceId: sensor.haDevice ?? null,
        x,
        y,
        rotation,
        mountingMode: mount,
        x_m: metres2(x),
        y_m: metres2(y),
        orientation_deg: rotation,
        heightMm: millimetres(height),
        height_m: height,
        // How far a wall sensor is tilted down, when it is.
        ...mount === "wall" && sensor.tilt ? { tilt_deg: sensor.tilt } : {},
        // On its wall bracket, and how far it is turned on it from straight out of the wall.
        ...mount === "wall" && sensor.installation === "wall-bracket" ? { installation: "wall-bracket", ...sensor.pan ? { pan_deg: sensor.pan } : {} } : {}
      };
    })];
    if (record?.calibration?.enabled && record.calibration.sensorId && !change.sensors.some((source) => source.id === record.calibration.sensorId)) {
      throw new FloorPlanValidationError("calibration_sensor", { room: record.name });
    }
  }
  room.haRoom = id;
  room.haFrame ??= { x: room.x, y: room.y, angle: 0, visible: true };
  for (const sensor of items.sensors) {
    sensor.haRoom = id;
    sensor.haSource = sourceId(sensor);
  }
  return [change];
}

// src/ha/ha-live.js
import { hasUnknownVisiblePeopleCount } from "./safety.js?v=cdebd65a21d6";
var invalidStates = /* @__PURE__ */ new Set(["", "unknown", "unavailable", "none", "null", "nan"]);
var finite3 = (value, fallback = 0) => {
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
};
var isObject = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
var radarProfiles = (devices2) => (Array.isArray(devices2) ? devices2 : []).filter((device) => isObject(device) && isObject(device.profile)).map((device) => ({
  ...device,
  aliases: Array.isArray(device.aliases) ? device.aliases.filter((alias) => typeof alias === "string") : [],
  targets: Array.isArray(device.targets) ? device.targets.filter(isObject) : []
}));
var radarEntityIds = (profiles) => new Set(profiles.flatMap((device) => [
  device.profile.tracking_presence_entity_id,
  device.profile.tracking_target_count_entity_id,
  device.profile.reported_installation_mode_entity_id,
  ...device.profile.supplementary_presence_sensors ?? [],
  ...device.targets.flatMap((target) => [target.x_entity_id, target.y_entity_id, target.z_entity_id, target.presence_entity_id])
].filter(Boolean)));
var roomSources = (room) => {
  const sources = Array.isArray(room.sensors) ? room.sensors : [];
  if (sources.length) return sources.filter((source) => typeof source === "object" && source !== null);
  return room.sensor ? [room.sensor] : [];
};
var profileForSource = (profiles, deviceId) => profiles.find((profile) => profile.device_id === deviceId || profile.entity_prefix === deviceId || profile.aliases.includes(deviceId));
var stateText = (value) => String(typeof value === "object" && value !== null ? value.state || "" : value || "");
var isOn = (value) => stateText(value).toLowerCase() === "on";
var validState = (value) => !invalidStates.has(stateText(value).trim().toLowerCase());
function isFresh(value, freshnessSeconds, now) {
  if (typeof value !== "object" || value === null) return true;
  if (Object.hasOwn(value, "received_at_ms")) {
    const receivedAt = Number(value.received_at_ms);
    return Number.isFinite(receivedAt) && receivedAt <= now && now - receivedAt <= freshnessSeconds * 1e3;
  }
  if (!value.last_reported) return true;
  const reportedAt = Date.parse(value.last_reported);
  return !Number.isFinite(reportedAt) || reportedAt > now ? false : now - reportedAt <= freshnessSeconds * 1e3;
}
function notFromFuture(value, now) {
  if (!validState(value)) return false;
  if (typeof value !== "object" || value === null) return true;
  if (Object.hasOwn(value, "received_at_ms")) {
    const receivedAt = Number(value.received_at_ms);
    return Number.isFinite(receivedAt) && receivedAt <= now;
  }
  const timestamp = value.last_reported || value.last_updated;
  if (!timestamp) return true;
  const reportedAt = Date.parse(timestamp);
  return Number.isFinite(reportedAt) && reportedAt <= now;
}
function insidePolygon(point2, polygon) {
  let inside = false;
  for (let current = 0, previous = polygon.length - 1; current < polygon.length; previous = current++) {
    const a = polygon[current], b = polygon[previous];
    if (a.y > point2.y !== b.y > point2.y && point2.x < (b.x - a.x) * (point2.y - a.y) / (b.y - a.y || Number.EPSILON) + a.x) inside = !inside;
  }
  return inside;
}
var excludedByZone = (room, point2, sourceId2) => (Array.isArray(room.zones) ? room.zones : []).filter((zone) => typeof zone === "object" && zone !== null && zone.type === "exclusion" && (!(zone.sensorId || zone.sensor_id) || (zone.sensorId || zone.sensor_id) === sourceId2)).some((zone) => [Array.isArray(zone.points) ? zone.points : [], ...Array.isArray(zone.parts) ? zone.parts : []].some((part) => Array.isArray(part) && part.length >= 3 && insidePolygon(point2, part)));
var emptyStatus = () => ({ linked: 0, live: 0, unavailable: 0, positioning: 0, positive: 0, negative: 0, unknown: 0 });
function conflictingRoomIds(rooms, profiles) {
  const roomsByDevice = /* @__PURE__ */ new Map();
  for (const room of rooms) {
    for (const source of roomSources(room)) {
      if (!source.deviceId) continue;
      const deviceId = profileForSource(profiles, source.deviceId)?.device_id || source.deviceId;
      const roomIds = roomsByDevice.get(deviceId) || /* @__PURE__ */ new Set();
      roomIds.add(room.id);
      roomsByDevice.set(deviceId, roomIds);
    }
  }
  const conflicting = /* @__PURE__ */ new Set();
  for (const roomIds of roomsByDevice.values()) {
    if (roomIds.size > 1) roomIds.forEach((roomId) => conflicting.add(roomId));
  }
  return conflicting;
}
function collectLivePresence(rooms, profiles, getState, now = Date.now(), runtimeByRoom = {}, runtimeAvailable = true) {
  const people = [];
  let linkedSensors = 0, liveSensors = 0, unavailableSensors = 0;
  const statusByRoom = /* @__PURE__ */ new Map();
  const incompletePositioning = /* @__PURE__ */ new Set();
  const incompletePresence = /* @__PURE__ */ new Set();
  const ambiguousSupplementary = /* @__PURE__ */ new Set();
  const suppressionExplained = /* @__PURE__ */ new Set();
  const unsafeClearEvidence = /* @__PURE__ */ new Set();
  const conflicting = conflictingRoomIds(rooms, profiles);
  for (const room of rooms) {
    const sources = roomSources(room);
    const freshnessSeconds = Math.max(1, Math.min(15, finite3(room.aggregation?.tracking?.observation_freshness_ms, 5e3) / 1e3));
    const selectedSources = new Set(room.aggregation?.presence?.source_ids || []);
    for (const [offset, source] of sources.entries()) {
      if (!source.deviceId) continue;
      const status = statusByRoom.get(room.id) || emptyStatus();
      const selected = !selectedSources.size || Boolean(source.id && selectedSources.has(source.id));
      const device = profileForSource(profiles, source.deviceId);
      if (!device) {
        unavailableSensors += 1;
        status.unavailable += 1;
        if (selected) status.unknown += 1;
        statusByRoom.set(room.id, status);
        continue;
      }
      linkedSensors += 1;
      status.linked += 1;
      statusByRoom.set(room.id, status);
      const { profile, targets } = device;
      const read = (entityId) => {
        if (!entityId) return void 0;
        const value = getState(entityId);
        return notFromFuture(value, now) ? value : void 0;
      };
      const presenceEntity = profile.tracking_presence_entity_id;
      const presence = read(presenceEntity);
      const supplementary = (profile.supplementary_presence_sensors || []).map((entityId) => read(entityId));
      const presenceComplete = [...presenceEntity ? [presence] : [], ...supplementary].every(validState);
      const scale = profile.coordinate_scale_to_mm || 1;
      const evidence = targets.map((target) => {
        const rawX = read(target.x_entity_id);
        const rawY = read(target.y_entity_id);
        const targetPresence = read(target.presence_entity_id);
        const reportedX = normalizeRadarCoordinate(stateText(rawX), scale);
        const reportedY = normalizeRadarCoordinate(stateText(rawY), scale);
        const fresh = isFresh(rawX, freshnessSeconds, now) && isFresh(rawY, freshnessSeconds, now);
        return {
          target,
          targetPresence: isFresh(targetPresence, freshnessSeconds, now) ? targetPresence : void 0,
          targetPresenceAvailable: targetPresence,
          coordinatesAvailable: validState(rawX) && validState(rawY),
          x: fresh ? reportedX : null,
          y: fresh ? reportedY : null,
          reportedX,
          reportedY,
          observedAtMs: fresh ? Math.max(Number(rawX?.received_at_ms) || 0, Number(rawY?.received_at_ms) || 0) || now : null,
          staleCoordinates: !fresh && reportedX !== null && reportedY !== null
        };
      });
      const modeEntity = profile.reported_installation_mode_entity_id;
      const reportedMode = stateText(read(modeEntity)).trim().toLowerCase();
      const hardwareMode = modeEntity ? reportedMode === "side" || reportedMode === "top" ? reportedMode : null : profile.current_hardware_mode;
      const placementTrusted = ["x", "y", "x_m", "y_m", "rotation", "orientation_deg"].every((field) => !(field in source) || source[field] == null || Number.isFinite(Number(source[field])));
      const geometryTrusted = placementTrusted && !(["ld2460", "ld6002b"].includes(profile.radar_model) && ["side", "top"].includes(profile.required_installation_mode) && hardwareMode !== profile.required_installation_mode);
      const hasCoordinates = evidence.some((item) => item.x !== null && item.y !== null);
      if (!geometryTrusted) incompletePositioning.add(room.id);
      if ((presenceEntity ? validState(presence) : false) || supplementary.some(validState) || hasCoordinates) {
        liveSensors += 1;
        status.live += 1;
        if (hasCoordinates && profile.positioning_available !== false) status.positioning += 1;
      } else {
        unavailableSensors += 1;
        status.unavailable += 1;
      }
      const targetsComplete = evidence.every((item) => {
        if (!item.target.presence_entity_id) return item.x !== null && item.y !== null;
        if (!validState(item.targetPresence)) return false;
        return item.x !== null && item.y !== null ? (item.x !== 0 || item.y !== 0) === isOn(item.targetPresence) : !isOn(item.targetPresence);
      });
      if (profile.positioning_available !== false && targets.length && !targetsComplete) incompletePositioning.add(room.id);
      const found = [];
      let suppressed = 0;
      let unpositioned = false;
      for (const { target, targetPresence, x, y, reportedX, reportedY, observedAtMs, staleCoordinates } of evidence) {
        const targetOn = Boolean(target.presence_entity_id && isOn(targetPresence));
        if (x === null || y === null) {
          if (!target.presence_entity_id && staleCoordinates && reportedX === 0 && reportedY === 0) continue;
          const staleSomewhere = staleCoordinates && (reportedX !== 0 || reportedY !== 0);
          if (targetOn || !target.presence_entity_id && staleSomewhere && (isOn(presence) || !presenceEntity)) unpositioned = true;
          continue;
        }
        if (x === 0 && y === 0) {
          if (targetOn) unpositioned = true;
          continue;
        }
        if (!geometryTrusted) {
          unpositioned = true;
          continue;
        }
        const local = projectRadarTargetToRoom(
          { x, y },
          { x: finite3(source.x), y: finite3(source.y), rotation: finite3(source.rotation) },
          profile.coordinate_projection
        );
        if (safelyOutsideRoom(local, safeSuppressionRoomPolygon(room)) || excludedByZone(room, local, source.id)) {
          suppressed += 1;
          continue;
        }
        const point2 = transformHomePoint(local, room.house);
        found.push({
          id: `${room.id}:${device.device_id}:${target.index}`,
          roomId: room.id,
          roomName: room.name,
          x: point2.x,
          y: point2.y,
          floor: room.house.floor,
          approximate: false,
          sourceDeviceId: device.device_id,
          observedAtMs
        });
      }
      const countEntity = profile.tracking_target_count_entity_id;
      const countState = read(countEntity);
      const parsedCount = Number(stateText(countState));
      const count = validState(countState) && isFresh(countState, freshnessSeconds, now) && Number.isInteger(parsedCount) && parsedCount >= 0 ? parsedCount : null;
      if (countEntity && count === null) incompletePositioning.add(room.id);
      if (count !== null && count !== found.length + suppressed) incompletePositioning.add(room.id);
      if (count !== null && count > found.length + suppressed) unpositioned = true;
      const explicitOn = evidence.filter((item) => Boolean(item.target.presence_entity_id) && isOn(item.targetPresence)).length;
      const explicitComplete = evidence.length > 0 && evidence.every((item) => Boolean(item.target.presence_entity_id) && validState(item.targetPresence));
      const countExplains = count !== null && count > 0 && suppressed === count && found.length === 0 && !unpositioned;
      const explicitExplains = explicitComplete && explicitOn > 0 && suppressed === explicitOn && found.length === 0 && !unpositioned;
      const explained = countEntity ? countExplains : explicitExplains;
      const supplementaryOn = supplementary.some(isOn);
      if (!presenceComplete) incompletePresence.add(room.id);
      if (supplementaryOn && found.length > 0) ambiguousSupplementary.add(room.id);
      if (unpositioned || !found.length && (supplementaryOn || !explained && isOn(presence))) {
        const centre = transformHomePoint(roomInteriorPoint(room), room.house);
        found.push({
          id: `${room.id}:${device.device_id}:${unpositioned ? "unpositioned" : `room-${offset}`}`,
          roomId: room.id,
          roomName: room.name,
          x: centre.x,
          y: centre.y,
          floor: room.house.floor,
          approximate: true,
          sourceDeviceId: device.device_id
        });
      }
      if (selected) {
        const targetContract = evidence.every((item) => item.coordinatesAvailable && (!item.target.presence_entity_id || validState(item.targetPresenceAvailable)));
        const countContract = !countEntity || validState(countState) && Number.isInteger(parsedCount) && parsedCount >= 0;
        if (!presenceComplete || !targetContract || !countContract || !geometryTrusted) unsafeClearEvidence.add(room.id);
        if (explained) suppressionExplained.add(room.id);
        const inputs = explained ? supplementary : [presence, ...supplementary];
        const clearProven = presenceComplete && (!countEntity || count !== null) && targetsComplete;
        if (found.length || inputs.some(isOn)) status.positive += 1;
        else if (clearProven && (explained && inputs.length === 0 || inputs.length > 0 && inputs.every((value) => validState(value) && !isOn(value)))) status.negative += 1;
        else status.unknown += 1;
      }
      if (room.house.visible !== false) people.push(...found);
    }
  }
  const runtimeExplained = (room, status, presence) => {
    const selected = status ? status.positive + status.negative + status.unknown : 0;
    return suppressionExplained.has(room.id) && !runtimeAvailable && selected > 0 && status?.positive === 0 && status?.unknown === 0 && status?.negative === selected && presence?.status !== "clearing";
  };
  const shown = people.filter((person) => !conflicting.has(person.roomId));
  for (const room of rooms) {
    const presence = runtimeByRoom[room.id]?.presence;
    if (room.house.visible === false || conflicting.has(room.id) || presence?.occupied !== true || runtimeExplained(room, statusByRoom.get(room.id), presence) || shown.some((person) => person.roomId === room.id)) continue;
    const centre = transformHomePoint(roomInteriorPoint(room), room.house);
    shown.push({
      id: `${room.id}:runtime-hold`,
      roomId: room.id,
      roomName: room.name,
      x: centre.x,
      y: centre.y,
      floor: room.house.floor,
      approximate: true,
      sourceDeviceId: "runtime"
    });
  }
  const states = rooms.map((room) => {
    const roomPeople = shown.filter((person) => person.roomId === room.id);
    const status = statusByRoom.get(room.id) || emptyStatus();
    const selected = status.positive + status.negative + status.unknown;
    const occupied = status.positive > 0;
    const presenceKnown = occupied || selected > 0 && status.negative === selected;
    const sensorCount = roomSources(room).filter((source) => source.deviceId).length;
    const approximate = roomPeople.some((person) => person.approximate);
    const evidenceComplete = sensorCount > 0 && status.linked === sensorCount && status.unavailable === 0 && status.positioning === sensorCount && !incompletePositioning.has(room.id) && !incompletePresence.has(room.id) && !ambiguousSupplementary.has(room.id) && !approximate;
    const presence = runtimeByRoom[room.id]?.presence;
    const runtimeKnown = runtimeAvailable && typeof presence?.occupied === "boolean";
    const cachedRuntimeKnown = typeof presence?.occupied === "boolean";
    const localClearSafe = !unsafeClearEvidence.has(room.id) && sensorCount > 0 && status.linked === sensorCount && !ambiguousSupplementary.has(room.id);
    return {
      roomId: room.id,
      roomName: room.name,
      floor: room.house.floor,
      people: roomPeople.filter((person) => !person.approximate).length,
      // One radar with complete evidence is the only exact count.
      peopleCountKnown: runtimeKnown && !conflicting.has(room.id) && sensorCount === 1 && evidenceComplete,
      trackingEvidenceComplete: evidenceComplete,
      approximate,
      occupied: conflicting.has(room.id) ? false : cachedRuntimeKnown && presence?.occupied === true && !runtimeExplained(room, status, presence) || occupied,
      available: conflicting.has(room.id) ? false : presence ? runtimeKnown && (occupied || localClearSafe) : runtimeAvailable && presenceKnown && (occupied || !incompletePositioning.has(room.id)) && !incompletePresence.has(room.id),
      visible: room.house.visible !== false,
      sensorCount,
      linkedSensorCount: status.linked,
      liveSensorCount: status.live,
      unavailableSensorCount: status.unavailable,
      positioningSensorCount: status.positioning
    };
  });
  return { people: shown, rooms: states, linkedSensors, liveSensors, unavailableSensors };
}
function withFusedRooms(rooms, people, fusedRoomIds) {
  for (const room of rooms) {
    if (!fusedRoomIds.has(room.roomId)) continue;
    room.people = people.filter((person) => person.roomId === room.roomId && !person.approximate).length;
    room.approximate = people.some((person) => person.roomId === room.roomId && person.approximate);
    room.peopleCountKnown = false;
  }
  return rooms;
}
function liveTracks(previous, people, houses, now) {
  const tracks = /* @__PURE__ */ new Map();
  for (const person of people) {
    const last = previous.get(person.id);
    const x = person.x / 1e3, y = person.y / 1e3;
    const dx = x - (last?.x ?? x), dy = y - (last?.y ?? y);
    const distance2 = Math.hypot(dx, dy);
    const moved = last?.floor === person.floor && distance2 >= 0.05;
    tracks.set(person.id, {
      x,
      y,
      floor: person.floor,
      roomId: person.roomId,
      house: houses.get(person.roomId),
      // An approximate marker only says "somewhere in this room". It never gets a seated or fallen pose.
      pose: "standing",
      approximate: person.approximate,
      heading: moved ? Math.atan2(dx, -dy) * 180 / Math.PI : last?.heading ?? 0,
      stride: (last?.stride ?? 0) + (moved ? distance2 : 0),
      movedAt: moved ? now : last?.movedAt ?? 0
    });
  }
  return tracks;
}
var livePeople = (tracks, now) => [...tracks.values()].map(({ movedAt, ...person }) => ({ ...person, moving: now - movedAt < 800 }));
function detectionSummary(copy, people, rooms) {
  const exact = people.filter((person) => !person.approximate);
  const approximate = rooms.filter((room) => room.occupied && room.approximate).map((room) => room.roomName);
  const unknown = rooms.filter((room) => !room.available).map((room) => room.roomName);
  const countKnown = !hasUnknownVisiblePeopleCount(rooms, people);
  let summary = exact.length ? `${copy.livePositions} · ${countKnown ? exact.length : copy.countUnknown}` : approximate.length ? `${copy.occupiedWithoutPosition} · ${approximate.join(", ")}` : unknown.length ? `${copy.sensorStatusUnknown} · ${unknown.join(", ")}` : copy.noExactPositions;
  if (unknown.length && exact.length) summary += ` · ${copy.sensorStatusUnknown}: ${unknown.join(", ")}`;
  return summary;
}

// src/ha/host-copy.js
var labelOrder = [
  "saveFloorPlan",
  "saved",
  "unsaved",
  "saving",
  "loading",
  "noExactPositions",
  "livePositions",
  "noDevice",
  "currentDevice",
  "linkedDevice",
  "radarSettings",
  "save",
  "savedCalibration",
  "points",
  "floorPlan",
  "openFailed",
  "saveFailed",
  "occupiedWithoutPosition",
  "countUnknown",
  "sensorStatusUnknown",
  "changedElsewhere",
  "checkBeforeSaving",
  "skippedRooms"
];
var pageCopy = {
  nl: {
    saveFloorPlan: "Plattegrond opslaan",
    saved: "Opgeslagen in Home Assistant",
    unsaved: "Wijzigingen die nog niet zijn opgeslagen",
    saving: "Bezig met opslaan...",
    loading: "Plattegrond laden...",
    noExactPositions: "Geen exacte live posities",
    livePositions: "Live posities",
    noDevice: "Geen apparaat gekoppeld",
    currentDevice: "Huidig gekoppeld apparaat",
    linkedDevice: "Gekoppeld HA-apparaat",
    radarSettings: "Radarinstellingen",
    save: "Opslaan",
    savedCalibration: "Opgeslagen kalibratie",
    points: "punten",
    floorPlan: "Plattegrond",
    openFailed: "De plattegrond kon niet worden geopend.",
    saveFailed: "De plattegrond kon niet worden opgeslagen.",
    occupiedWithoutPosition: "Bezet zonder exacte positie",
    countUnknown: "Exact aantal personen onbekend",
    sensorStatusUnknown: "Sensorstatus onbekend",
    changedElsewhere: "De plattegrond is elders gewijzigd. Herlaad voordat je opnieuw opslaat.",
    checkBeforeSaving: "Controleer de kamers, sensoren en zones voordat je opslaat.",
    skippedRooms: "{count} ongeldige ruimte(s) zijn veilig overgeslagen. De originele gegevens zijn niet gewijzigd.",
    airNotes: "Luchtadvies per kamer"
  },
  en: {
    saveFloorPlan: "Save floor plan",
    saved: "Saved in Home Assistant",
    unsaved: "Unsaved changes",
    saving: "Saving...",
    loading: "Loading floor plan...",
    noExactPositions: "No exact live positions",
    livePositions: "Live positions",
    noDevice: "No device linked",
    currentDevice: "Currently linked device",
    linkedDevice: "Linked HA device",
    radarSettings: "Radar settings",
    save: "Save",
    savedCalibration: "Saved calibration",
    points: "points",
    floorPlan: "Floor plan",
    openFailed: "The floor plan could not be opened.",
    saveFailed: "The floor plan could not be saved.",
    occupiedWithoutPosition: "Occupied without an exact position",
    countUnknown: "Exact people count unknown",
    sensorStatusUnknown: "Sensor status unknown",
    changedElsewhere: "The floor plan changed elsewhere. Reload before saving again.",
    checkBeforeSaving: "Check the rooms, sensors and zones before saving.",
    skippedRooms: "{count} invalid room(s) were safely skipped. Their original data was not changed.",
    airNotes: "Air advice per room"
  },
  de: {
    saveFloorPlan: "Grundriss speichern",
    saved: "In Home Assistant gespeichert",
    unsaved: "Nicht gespeicherte Änderungen",
    saving: "Wird gespeichert...",
    loading: "Grundriss wird geladen...",
    noExactPositions: "Keine exakten Live-Positionen",
    livePositions: "Live-Positionen",
    noDevice: "Kein Gerät verknüpft",
    currentDevice: "Aktuell verknüpftes Gerät",
    linkedDevice: "Verknüpftes HA-Gerät",
    radarSettings: "Radareinstellungen",
    save: "Speichern",
    savedCalibration: "Gespeicherte Kalibrierung",
    points: "Punkte",
    floorPlan: "Grundriss",
    openFailed: "Der Grundriss konnte nicht geöffnet werden.",
    saveFailed: "Der Grundriss konnte nicht gespeichert werden.",
    occupiedWithoutPosition: "Belegt ohne genaue Position",
    countUnknown: "Genaue Personenzahl unbekannt",
    sensorStatusUnknown: "Sensorstatus unbekannt",
    changedElsewhere: "Der Grundriss wurde an anderer Stelle geändert. Laden Sie ihn vor dem erneuten Speichern neu.",
    checkBeforeSaving: "Prüfen Sie Räume, Sensoren und Zonen vor dem Speichern.",
    skippedRooms: "{count} ungültige Räume wurden sicher übersprungen. Die Originaldaten wurden nicht geändert.",
    airNotes: "Lüftungsempfehlung pro Raum"
  },
  fr: {
    saveFloorPlan: "Enregistrer le plan",
    saved: "Enregistré dans Home Assistant",
    unsaved: "Modifications non enregistrées",
    saving: "Enregistrement...",
    loading: "Chargement du plan...",
    noExactPositions: "Aucune position exacte en direct",
    livePositions: "Positions en direct",
    noDevice: "Aucun appareil associé",
    currentDevice: "Appareil actuellement associé",
    linkedDevice: "Appareil HA associé",
    radarSettings: "Réglages du radar",
    save: "Enregistrer",
    savedCalibration: "Étalonnage enregistré",
    points: "points",
    floorPlan: "Plan",
    openFailed: "Impossible d'ouvrir le plan.",
    saveFailed: "Impossible d'enregistrer le plan.",
    occupiedWithoutPosition: "Occupé sans position exacte",
    countUnknown: "Nombre exact de personnes inconnu",
    sensorStatusUnknown: "État du capteur inconnu",
    changedElsewhere: "Le plan a été modifié ailleurs. Rechargez-le avant de l'enregistrer à nouveau.",
    checkBeforeSaving: "Vérifiez les pièces, les capteurs et les zones avant l'enregistrement.",
    skippedRooms: "{count} pièce(s) invalide(s) ont été ignorées en toute sécurité. Les données d'origine n'ont pas été modifiées.",
    airNotes: "Conseil d'aération par pièce"
  },
  es: {
    saveFloorPlan: "Guardar plano",
    saved: "Guardado en Home Assistant",
    unsaved: "Cambios sin guardar",
    saving: "Guardando...",
    loading: "Cargando plano...",
    noExactPositions: "Sin posiciones exactas en directo",
    livePositions: "Posiciones en directo",
    noDevice: "Ningún dispositivo vinculado",
    currentDevice: "Dispositivo vinculado actualmente",
    linkedDevice: "Dispositivo de HA vinculado",
    radarSettings: "Ajustes del radar",
    save: "Guardar",
    savedCalibration: "Calibración guardada",
    points: "puntos",
    floorPlan: "Plano",
    openFailed: "No se pudo abrir el plano.",
    saveFailed: "No se pudo guardar el plano.",
    occupiedWithoutPosition: "Ocupado sin posición exacta",
    countUnknown: "Número exacto de personas desconocido",
    sensorStatusUnknown: "Estado del sensor desconocido",
    changedElsewhere: "El plano se modificó en otro lugar. Vuelve a cargarlo antes de guardarlo de nuevo.",
    checkBeforeSaving: "Comprueba las habitaciones, los sensores y las zonas antes de guardar.",
    skippedRooms: "Se omitieron de forma segura {count} habitaciones no válidas. Sus datos originales no se modificaron.",
    airNotes: "Consejo de ventilación por habitación"
  }
};
var pageText = (language) => pageCopy[language] ?? pageCopy.en;
var editorLabels = (text) => labelOrder.map((name) => text[name]);
var pickerCopy = {
  nl: {
    title: "Sensor uit Home Assistant toevoegen",
    prompt: "Kies je apparaat en plaats het op de kaart.",
    search: "Zoek op apparaatnaam",
    free: "Beschikbaar om te plaatsen",
    placed: "Al op de plattegrond",
    allPlaced: "Al je sensoren staan op de plattegrond.",
    empty: "Geen geschikte sensoren gevonden. Voeg een sensor toe in Home Assistant via ESPHome.",
    noResults: "Geen apparaten gevonden voor deze zoekopdracht.",
    offline: "Offline",
    unknown: "Radar onbekend",
    missing: "Gekoppeld apparaat niet gevonden",
    unlinked: "Geen apparaat gekoppeld",
    choose: "Kies een apparaat",
    invalid: "Kies een beschikbare sensor uit Home Assistant.",
    error: "Apparaten konden niet worden geladen. Open het menu opnieuw om het nog eens te proberen.",
    inside: "Kies een plek binnen een kamer.",
    importNote: "De plattegrond is geladen. Plaats je eigen sensoren via Sensor.",
    savedPositions: "Opgeslagen sensorposities",
    homeAssistantLink: "Home Assistant-koppeling",
    homeAssistantLinkNote: "Koppel deze getekende ruimte aan de echte verdieping en ruimte in Home Assistant. Dit verplaatst de tekening niet.",
    homeAssistantFloor: "Home Assistant-verdieping",
    homeAssistantArea: "Home Assistant-ruimte",
    notLinked: "Niet gekoppeld",
    missingArea: "Niet meer beschikbaar ({id})",
    areaAlreadyLinked: "al aan een andere ruimte gekoppeld",
    showingArea: "Sensoren uit {area}",
    showAll: "Alle sensoren tonen",
    showAreaOnly: "Alleen deze ruimte",
    noAreaDevices: "In deze Home Assistant-ruimte zijn geen geschikte sensoren gevonden.",
    wrongArea: "Deze sensor hoort bij een andere Home Assistant-ruimte. Kies een sensor uit {area} of toon alle sensoren.",
    vacuumAction: "Kaart van robotstofzuiger gebruiken",
    vacuumTitle: "Kies een kaart",
    vacuumIntro: "Deze afbeeldingen in Home Assistant tonen de kaart van een robotstofzuiger. Kies die van deze verdieping.",
    vacuumLoading: "De kaart wordt opgehaald uit Home Assistant...",
    vacuumRooms: "Kamers van de kaart van je robotstofzuiger: {count}. Controleer ze en voeg je sensoren toe.",
    vacuumNone: "Er is geen kaart van een robotstofzuiger gevonden in Home Assistant. Een robot met een kaart toont die als afbeelding of camera.",
    vacuumError: "De kaart kon niet worden geladen. Controleer of de robot online is en probeer het opnieuw.",
    automationTitle: "Licht volgt aanwezigheid",
    automationNote: "Laat Home Assistant het licht in deze kamer schakelen als er iemand is.",
    automationAction: "Automatisering instellen",
    automationIntro: "Het licht van {area} gaat aan als er iemand in {room} is, en uit als de kamer een tijdje leeg is. Het is een gewone Home Assistant-automatisering die je later kunt aanpassen.",
    automationLights: "Lampen in {area}: {lights}",
    automationMinutes: "Licht uit na zoveel minuten zonder iemand",
    automationDark: "Alleen aanzetten als het buiten donker is",
    automationCreate: "Automatisering maken",
    automationUpdate: "Automatisering bijwerken",
    automationRemove: "Automatisering verwijderen",
    automationSaved: "De automatisering is klaar en staat aan.",
    automationRemoved: "De automatisering is verwijderd.",
    automationOpen: "Openen in Home Assistant",
    automationNeedsSave: "Sla eerst de plattegrond op. Daarna heeft Home Assistant een aanwezigheidsentiteit voor deze kamer.",
    automationNeedsArea: "Koppel deze kamer eerst aan een Home Assistant-ruimte. De automatisering schakelt de lampen van die ruimte.",
    automationNoLights: "Er zijn geen lampen gevonden in {area}. Geef je lampen die ruimte in Home Assistant en probeer het opnieuw.",
    automationError: "Home Assistant kon de automatisering niet opslaan. Probeer het zo opnieuw.",
    automationName: "{room}: licht volgt aanwezigheid",
    automationDescription: "Gemaakt op de SmartHomeShop-plattegrond. Schakelt de lampen van {area} op de aanwezigheid in {room}."
  },
  en: {
    title: "Add a Home Assistant sensor",
    prompt: "Choose your device and place it on the map.",
    search: "Search by device name",
    free: "Available to place",
    placed: "Already on the floor plan",
    allPlaced: "All your sensors are on the floor plan.",
    empty: "No compatible sensors found. Add a sensor to Home Assistant through ESPHome.",
    noResults: "No devices match your search.",
    offline: "Offline",
    unknown: "Radar unknown",
    missing: "Linked device not found",
    unlinked: "No device linked",
    choose: "Choose a device",
    invalid: "Choose an available Home Assistant sensor.",
    error: "Devices could not be loaded. Reopen this menu to try again.",
    inside: "Choose a position inside a room.",
    importNote: "The floor plan is loaded. Place your own devices via Sensor.",
    savedPositions: "Saved sensor positions",
    homeAssistantLink: "Home Assistant link",
    homeAssistantLinkNote: "Link this drawn room to its real Home Assistant floor and area. This does not move the drawing.",
    homeAssistantFloor: "Home Assistant floor",
    homeAssistantArea: "Home Assistant area",
    notLinked: "Not linked",
    missingArea: "No longer available ({id})",
    areaAlreadyLinked: "already linked to another room",
    showingArea: "Sensors from {area}",
    showAll: "Show all sensors",
    showAreaOnly: "Only this area",
    noAreaDevices: "No compatible sensors were found in this Home Assistant area.",
    wrongArea: "This sensor belongs to another Home Assistant area. Choose a sensor from {area} or show all sensors.",
    vacuumAction: "Use robot vacuum map",
    vacuumTitle: "Choose a map",
    vacuumIntro: "These pictures in Home Assistant show the map of a robot vacuum. Pick the one of this floor.",
    vacuumLoading: "Getting the map from Home Assistant...",
    vacuumRooms: "Rooms from your robot vacuum map: {count}. Check them and add your sensors.",
    vacuumNone: "No robot vacuum map was found in Home Assistant. A robot with a map shows it as an image or camera entity.",
    vacuumError: "The map could not be loaded. Check that the robot is online and try again.",
    automationTitle: "Lights follow presence",
    automationNote: "Let Home Assistant switch the lights of this room when somebody is there.",
    automationAction: "Set up automation",
    automationIntro: "The lights of {area} go on when somebody is in {room}, and off when the room has been empty for a while. It is a normal Home Assistant automation that you can change later.",
    automationLights: "Lights in {area}: {lights}",
    automationMinutes: "Lights off after this many minutes without anybody",
    automationDark: "Only switch on when it is dark outside",
    automationCreate: "Create automation",
    automationUpdate: "Update automation",
    automationRemove: "Remove automation",
    automationSaved: "The automation is ready and switched on.",
    automationRemoved: "The automation is removed.",
    automationOpen: "Open it in Home Assistant",
    automationNeedsSave: "Save the floor plan first. After that Home Assistant has a presence entity for this room.",
    automationNeedsArea: "Link this room to a Home Assistant area first. The automation switches the lights of that area.",
    automationNoLights: "No lights were found in {area}. Give your lights that area in Home Assistant and try again.",
    automationError: "Home Assistant could not save the automation. Try again in a moment.",
    automationName: "{room}: lights follow presence",
    automationDescription: "Made on the SmartHomeShop floor plan. Switches the lights of {area} by the presence in {room}."
  },
  de: {
    title: "Home-Assistant-Sensor hinzufügen",
    prompt: "Wählen Sie Ihr Gerät und platzieren Sie es auf der Karte.",
    search: "Nach Gerätenamen suchen",
    free: "Zum Platzieren verfügbar",
    placed: "Bereits im Grundriss",
    allPlaced: "Alle Sensoren befinden sich im Grundriss.",
    empty: "Keine kompatiblen Sensoren gefunden. Fügen Sie über ESPHome einen Sensor zu Home Assistant hinzu.",
    noResults: "Keine Geräte für diese Suche gefunden.",
    offline: "Offline",
    unknown: "Radar unbekannt",
    missing: "Verknüpftes Gerät nicht gefunden",
    unlinked: "Kein Gerät verknüpft",
    choose: "Gerät auswählen",
    invalid: "Wählen Sie einen verfügbaren Home-Assistant-Sensor.",
    error: "Geräte konnten nicht geladen werden. Öffnen Sie dieses Menü erneut, um es noch einmal zu versuchen.",
    inside: "Wählen Sie eine Position innerhalb eines Raums.",
    importNote: "Der Grundriss wurde geladen. Platzieren Sie Ihre eigenen Geräte über Sensor.",
    savedPositions: "Gespeicherte Sensorpositionen",
    homeAssistantLink: "Home-Assistant-Verknüpfung",
    homeAssistantLinkNote: "Verknüpfen Sie diesen gezeichneten Raum mit der tatsächlichen Etage und dem Bereich in Home Assistant. Die Zeichnung wird dabei nicht verschoben.",
    homeAssistantFloor: "Home-Assistant-Etage",
    homeAssistantArea: "Home-Assistant-Bereich",
    notLinked: "Nicht verknüpft",
    missingArea: "Nicht mehr verfügbar ({id})",
    areaAlreadyLinked: "bereits mit einem anderen Raum verknüpft",
    showingArea: "Sensoren aus {area}",
    showAll: "Alle Sensoren anzeigen",
    showAreaOnly: "Nur dieser Bereich",
    noAreaDevices: "In diesem Home-Assistant-Bereich wurden keine kompatiblen Sensoren gefunden.",
    wrongArea: "Dieser Sensor gehört zu einem anderen Home-Assistant-Bereich. Wählen Sie einen Sensor aus {area} oder zeigen Sie alle Sensoren an.",
    vacuumAction: "Karte des Saugroboters verwenden",
    vacuumTitle: "Karte auswählen",
    vacuumIntro: "Diese Bilder in Home Assistant zeigen die Karte eines Saugroboters. Wählen Sie die Karte dieses Stockwerks.",
    vacuumLoading: "Die Karte wird aus Home Assistant geladen...",
    vacuumRooms: "Räume aus der Karte Ihres Saugroboters: {count}. Prüfen Sie sie und fügen Sie Ihre Sensoren hinzu.",
    vacuumNone: "In Home Assistant wurde keine Karte eines Saugroboters gefunden. Ein Roboter mit Karte zeigt sie als Bild oder Kamera.",
    vacuumError: "Die Karte konnte nicht geladen werden. Prüfen Sie, ob der Roboter online ist, und versuchen Sie es erneut.",
    automationTitle: "Licht folgt der Anwesenheit",
    automationNote: "Lassen Sie Home Assistant das Licht in diesem Raum schalten, wenn jemand da ist.",
    automationAction: "Automatisierung einrichten",
    automationIntro: "Das Licht von {area} geht an, wenn jemand in {room} ist, und aus, wenn der Raum eine Weile leer war. Es ist eine normale Home-Assistant-Automatisierung, die Sie später ändern können.",
    automationLights: "Lichter in {area}: {lights}",
    automationMinutes: "Licht aus nach so vielen Minuten ohne Person",
    automationDark: "Nur einschalten, wenn es draußen dunkel ist",
    automationCreate: "Automatisierung erstellen",
    automationUpdate: "Automatisierung aktualisieren",
    automationRemove: "Automatisierung entfernen",
    automationSaved: "Die Automatisierung ist fertig und eingeschaltet.",
    automationRemoved: "Die Automatisierung wurde entfernt.",
    automationOpen: "In Home Assistant öffnen",
    automationNeedsSave: "Speichern Sie zuerst den Grundriss. Danach hat Home Assistant eine Anwesenheitsentität für diesen Raum.",
    automationNeedsArea: "Verknüpfen Sie diesen Raum zuerst mit einem Home-Assistant-Bereich. Die Automatisierung schaltet die Lichter dieses Bereichs.",
    automationNoLights: "In {area} wurden keine Lichter gefunden. Weisen Sie Ihren Lichtern diesen Bereich in Home Assistant zu und versuchen Sie es erneut.",
    automationError: "Home Assistant konnte die Automatisierung nicht speichern. Versuchen Sie es gleich noch einmal.",
    automationName: "{room}: Licht folgt der Anwesenheit",
    automationDescription: "Erstellt im SmartHomeShop-Grundriss. Schaltet die Lichter von {area} nach der Anwesenheit in {room}."
  },
  fr: {
    title: "Ajouter un capteur Home Assistant",
    prompt: "Choisissez votre appareil et placez-le sur la carte.",
    search: "Rechercher par nom d'appareil",
    free: "Disponible à placer",
    placed: "Déjà sur le plan",
    allPlaced: "Tous vos capteurs figurent sur le plan.",
    empty: "Aucun capteur compatible trouvé. Ajoutez un capteur à Home Assistant via ESPHome.",
    noResults: "Aucun appareil ne correspond à votre recherche.",
    offline: "Hors ligne",
    unknown: "Radar inconnu",
    missing: "Appareil associé introuvable",
    unlinked: "Aucun appareil associé",
    choose: "Choisir un appareil",
    invalid: "Choisissez un capteur Home Assistant disponible.",
    error: "Impossible de charger les appareils. Rouvrez ce menu pour réessayer.",
    inside: "Choisissez une position à l'intérieur d'une pièce.",
    importNote: "Le plan est chargé. Placez vos propres appareils via Capteur.",
    savedPositions: "Positions enregistrées des capteurs",
    homeAssistantLink: "Association Home Assistant",
    homeAssistantLinkNote: "Associez cette pièce dessinée à son étage et à sa zone réels dans Home Assistant. Cela ne déplace pas le dessin.",
    homeAssistantFloor: "Étage Home Assistant",
    homeAssistantArea: "Zone Home Assistant",
    notLinked: "Non associé",
    missingArea: "Plus disponible ({id})",
    areaAlreadyLinked: "déjà associée à une autre pièce",
    showingArea: "Capteurs de {area}",
    showAll: "Afficher tous les capteurs",
    showAreaOnly: "Uniquement cette zone",
    noAreaDevices: "Aucun capteur compatible trouvé dans cette zone Home Assistant.",
    wrongArea: "Ce capteur appartient à une autre zone Home Assistant. Choisissez un capteur de {area} ou affichez tous les capteurs.",
    vacuumAction: "Utiliser la carte du robot aspirateur",
    vacuumTitle: "Choisir une carte",
    vacuumIntro: "Ces images dans Home Assistant montrent la carte d'un robot aspirateur. Choisis celle de cet étage.",
    vacuumLoading: "Récupération de la carte depuis Home Assistant...",
    vacuumRooms: "Pièces de la carte de ton robot aspirateur : {count}. Vérifie-les et ajoute tes capteurs.",
    vacuumNone: "Aucune carte de robot aspirateur n'a été trouvée dans Home Assistant. Un robot avec une carte l'affiche comme image ou caméra.",
    vacuumError: "La carte n'a pas pu être chargée. Vérifie que le robot est en ligne et réessaie.",
    automationTitle: "La lumière suit la présence",
    automationNote: "Laisse Home Assistant commander la lumière de cette pièce quand quelqu'un s'y trouve.",
    automationAction: "Configurer l'automatisation",
    automationIntro: "Les lumières de {area} s'allument quand quelqu'un est dans {room}, et s'éteignent quand la pièce est restée vide un moment. C'est une automatisation Home Assistant normale que tu peux modifier plus tard.",
    automationLights: "Lumières dans {area} : {lights}",
    automationMinutes: "Lumière éteinte après ce nombre de minutes sans personne",
    automationDark: "Allumer seulement quand il fait nuit dehors",
    automationCreate: "Créer l'automatisation",
    automationUpdate: "Mettre à jour l'automatisation",
    automationRemove: "Supprimer l'automatisation",
    automationSaved: "L'automatisation est prête et activée.",
    automationRemoved: "L'automatisation est supprimée.",
    automationOpen: "Ouvrir dans Home Assistant",
    automationNeedsSave: "Enregistre d'abord le plan. Home Assistant aura ensuite une entité de présence pour cette pièce.",
    automationNeedsArea: "Relie d'abord cette pièce à une zone Home Assistant. L'automatisation commande les lumières de cette zone.",
    automationNoLights: "Aucune lumière n'a été trouvée dans {area}. Attribue cette zone à tes lumières dans Home Assistant et réessaie.",
    automationError: "Home Assistant n'a pas pu enregistrer l'automatisation. Réessaie dans un instant.",
    automationName: "{room} : la lumière suit la présence",
    automationDescription: "Créée sur le plan SmartHomeShop. Commande les lumières de {area} selon la présence dans {room}."
  },
  es: {
    title: "Añadir un sensor de Home Assistant",
    prompt: "Elige tu dispositivo y colócalo en el mapa.",
    search: "Buscar por nombre del dispositivo",
    free: "Disponible para colocar",
    placed: "Ya está en el plano",
    allPlaced: "Todos tus sensores están en el plano.",
    empty: "No se encontraron sensores compatibles. Añade un sensor a Home Assistant mediante ESPHome.",
    noResults: "Ningún dispositivo coincide con tu búsqueda.",
    offline: "Sin conexión",
    unknown: "Radar desconocido",
    missing: "No se encontró el dispositivo vinculado",
    unlinked: "Ningún dispositivo vinculado",
    choose: "Elegir un dispositivo",
    invalid: "Elige un sensor de Home Assistant disponible.",
    error: "No se pudieron cargar los dispositivos. Vuelve a abrir este menú para intentarlo de nuevo.",
    inside: "Elige una posición dentro de una habitación.",
    importNote: "El plano está cargado. Coloca tus propios dispositivos mediante Sensor.",
    savedPositions: "Posiciones guardadas de los sensores",
    homeAssistantLink: "Vínculo con Home Assistant",
    homeAssistantLinkNote: "Vincula esta habitación dibujada con su planta y zona reales de Home Assistant. Esto no mueve el dibujo.",
    homeAssistantFloor: "Planta de Home Assistant",
    homeAssistantArea: "Zona de Home Assistant",
    notLinked: "Sin vincular",
    missingArea: "Ya no está disponible ({id})",
    areaAlreadyLinked: "ya vinculada a otra habitación",
    showingArea: "Sensores de {area}",
    showAll: "Mostrar todos los sensores",
    showAreaOnly: "Solo esta zona",
    noAreaDevices: "No se encontraron sensores compatibles en esta zona de Home Assistant.",
    wrongArea: "Este sensor pertenece a otra zona de Home Assistant. Elige un sensor de {area} o muestra todos los sensores.",
    vacuumAction: "Usar el mapa del robot aspirador",
    vacuumTitle: "Elige un mapa",
    vacuumIntro: "Estas imágenes de Home Assistant muestran el mapa de un robot aspirador. Elige el de esta planta.",
    vacuumLoading: "Obteniendo el mapa de Home Assistant...",
    vacuumRooms: "Habitaciones del mapa de tu robot aspirador: {count}. Compruébalas y añade tus sensores.",
    vacuumNone: "No se encontró ningún mapa de robot aspirador en Home Assistant. Un robot con mapa lo muestra como imagen o cámara.",
    vacuumError: "No se pudo cargar el mapa. Comprueba que el robot está en línea e inténtalo de nuevo.",
    automationTitle: "La luz sigue la presencia",
    automationNote: "Deja que Home Assistant controle la luz de esta habitación cuando haya alguien.",
    automationAction: "Configurar automatización",
    automationIntro: "Las luces de {area} se encienden cuando hay alguien en {room} y se apagan cuando la habitación lleva un rato vacía. Es una automatización normal de Home Assistant que puedes cambiar después.",
    automationLights: "Luces en {area}: {lights}",
    automationMinutes: "Luz apagada tras estos minutos sin nadie",
    automationDark: "Encender solo cuando fuera esté oscuro",
    automationCreate: "Crear automatización",
    automationUpdate: "Actualizar automatización",
    automationRemove: "Eliminar automatización",
    automationSaved: "La automatización está lista y activada.",
    automationRemoved: "La automatización se ha eliminado.",
    automationOpen: "Abrir en Home Assistant",
    automationNeedsSave: "Guarda primero el plano. Después Home Assistant tendrá una entidad de presencia para esta habitación.",
    automationNeedsArea: "Vincula primero esta habitación a una zona de Home Assistant. La automatización controla las luces de esa zona.",
    automationNoLights: "No se encontraron luces en {area}. Asigna esa zona a tus luces en Home Assistant e inténtalo de nuevo.",
    automationError: "Home Assistant no pudo guardar la automatización. Inténtalo de nuevo en un momento.",
    automationName: "{room}: la luz sigue la presencia",
    automationDescription: "Creada en el plano de SmartHomeShop. Controla las luces de {area} según la presencia en {room}."
  }
};
var coverageEstimateCopy = {
  nl: "Geschat bereik buiten de referentiehoogte",
  en: "Estimated coverage outside the reference height",
  de: "Geschätzte Abdeckung außerhalb der Referenzhöhe",
  es: "Cobertura estimada fuera de la altura de referencia",
  fr: "Couverture estimée hors hauteur de référence"
};

// src/ha/ha-vacuum.js
var mapWords = /(^|_)(map|maps|karte|kaart|carte|mapa)(_|$)/;
var hasRobotVacuum = (hass) => Object.keys(hass?.states ?? {}).some((id) => id.startsWith("vacuum."));
function vacuumMaps(hass) {
  const states = hass?.states ?? {};
  const registry = hass?.entities ?? {};
  const robots = new Set(Object.values(registry).filter((entity) => entity?.entity_id?.startsWith("vacuum.") && entity.device_id).map((entity) => entity.device_id));
  if (!robots.size && !hasRobotVacuum(hass)) return [];
  return Object.keys(states).filter((id) => {
    if (!/^(image|camera)\./.test(id)) return false;
    const state = states[id];
    if (state?.state === "unavailable" || !mapPath(state)) return false;
    const device = registry[id]?.device_id;
    return device && robots.has(device) || mapWords.test(id.slice(id.indexOf(".") + 1));
  }).map((id) => ({ id, name: String(states[id].attributes.friendly_name || id) })).sort((one, two) => one.name.localeCompare(two.name));
}
var mapPath = (state) => {
  const path = state?.attributes?.entity_picture;
  return typeof path === "string" && /^\/api\/(image|camera)_proxy\//.test(path) ? path : null;
};
async function loadVacuumMap(hass, id, get = (...request) => fetch(...request)) {
  const path = mapPath(hass?.states?.[id]);
  if (!path) throw new Error("No map picture");
  const response = await get(typeof hass.hassUrl === "function" ? hass.hassUrl(path) : path, { credentials: "same-origin" });
  if (!response.ok) throw new Error("No map picture");
  return response.blob();
}

// src/ha/ha-automation.js
var automationMinutes = { least: 1, most: 120, usual: 3 };
var presenceLightsId = (roomId) => "smarthomeshop_presence_lights_" + String(roomId).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
function roomPresenceEntity(hass, roomId) {
  if (!roomId) return null;
  const device = Object.values(hass?.devices ?? {}).find((candidate) => (candidate?.identifiers ?? []).some((identifier) => identifier?.[0] === "smarthomeshop" && identifier[1] === `room:${roomId}`));
  if (!device) return null;
  const sensors = Object.values(hass.entities ?? {}).filter((entity) => entity?.device_id === device.id && entity.entity_id?.startsWith("binary_sensor."));
  return (sensors.find((entity) => entity.translation_key === "room_occupancy") ?? sensors[0])?.entity_id ?? null;
}
function areaLights(hass, areaId) {
  if (!areaId) return [];
  return Object.values(hass?.entities ?? {}).filter((entity) => entity?.entity_id?.startsWith("light.") && !entity.hidden && (entity.area_id ?? hass.devices?.[entity.device_id]?.area_id) === areaId).map((entity) => ({ id: entity.entity_id, name: String(hass.states?.[entity.entity_id]?.attributes?.friendly_name ?? entity.entity_id) })).sort((one, two) => one.name.localeCompare(two.name));
}
var wholeMinutes = (value) => Math.min(automationMinutes.most, Math.max(automationMinutes.least, Math.round(Number(value)) || automationMinutes.usual));
function presenceLightsConfig({ presence, areaId, minutes, onlyDark, alias, description }) {
  const target = { area_id: areaId };
  const dark = { condition: "state", entity_id: "sun.sun", state: "below_horizon" };
  return {
    alias,
    description,
    mode: "single",
    triggers: [
      { trigger: "state", entity_id: presence, to: "on", id: "present" },
      { trigger: "state", entity_id: presence, to: "off", for: { minutes: wholeMinutes(minutes) }, id: "empty" },
      ...onlyDark ? [{ trigger: "state", entity_id: "sun.sun", to: "below_horizon", id: "dusk" }] : []
    ],
    conditions: [],
    actions: [{ choose: [
      {
        conditions: [{ condition: "trigger", id: "present" }, ...onlyDark ? [dark] : []],
        sequence: [{ action: "light.turn_on", target }]
      },
      ...onlyDark ? [{
        conditions: [{ condition: "trigger", id: "dusk" }, { condition: "state", entity_id: presence, state: "on" }],
        sequence: [{ action: "light.turn_on", target }]
      }] : [],
      { conditions: [{ condition: "trigger", id: "empty" }], sequence: [{ action: "light.turn_off", target }] }
    ] }]
  };
}
function presenceLightsOptions(config) {
  const triggers = [config?.triggers ?? config?.trigger ?? []].flat();
  const empty = triggers.find((trigger) => trigger?.id === "empty");
  return { minutes: wholeMinutes(empty?.for?.minutes), onlyDark: triggers.some((trigger) => trigger?.id === "dusk") };
}
var address = (id) => `config/automation/config/${id}`;
async function presenceLightsState(hass, room) {
  const id = presenceLightsId(room.haRoom ?? room.id);
  const presence = roomPresenceEntity(hass, room.haRoom);
  let saved = null;
  if (presence) {
    try {
      saved = presenceLightsOptions(await hass.callApi("GET", address(id)));
    } catch (error) {
      if (error?.status_code !== 404) throw error;
    }
  }
  const areaId = room.haAreaId ?? null;
  return {
    id,
    presence,
    areaId,
    areaName: areaId ? String(hass.areas?.[areaId]?.name ?? areaId) : "",
    lights: areaLights(hass, areaId),
    sun: Boolean(hass.states?.["sun.sun"]),
    saved
  };
}
async function savePresenceLights(hass, room, { minutes, onlyDark }, texts) {
  const state = await presenceLightsState(hass, room);
  if (!state.presence || !state.areaId) throw new Error("Room not ready");
  const fill2 = (text) => String(text ?? "").replaceAll("{room}", room.name).replaceAll("{area}", state.areaName);
  await hass.callApi("POST", address(state.id), presenceLightsConfig({
    presence: state.presence,
    areaId: state.areaId,
    minutes,
    onlyDark: Boolean(onlyDark) && state.sun,
    alias: fill2(texts.automationName),
    description: fill2(texts.automationDescription)
  }));
  return state.id;
}
var removePresenceLights = (hass, room) => hass.callApi("DELETE", address(presenceLightsId(room.haRoom ?? room.id)));

// src/ha/ha-air.js
var airCopy = {
  nl: {
    humid: "Droogt niet meer, raam dichtdoen",
    humidMany: "Droogt niet meer, ramen dichtdoen",
    humidVia: "Droogt niet meer, raam in {rooms} dichtdoen",
    humidViaMany: "Droogt niet meer, ramen in {rooms} dichtdoen",
    air: "Nu luchten, {minutes} min",
    airOpen: "Nu luchten",
    brief: "Kort luchten, {minutes} min",
    via: "Luchten via {rooms}, {minutes} min",
    viaOpen: "Luchten via {rooms}",
    noWindow: "Frisse lucht nodig, deur open laten",
    more: "Nog niet fris, raam open laten",
    wider: "Te weinig frisse lucht, raam verder openzetten",
    widerShort: "Raam verder openzetten",
    heldWider: "Raam verder openzetten voor {rooms}",
    airing: "Aan het luchten, {elapsed} van {planned} min",
    airingOpen: "Aan het luchten, {elapsed} min",
    enough: "Genoeg gelucht",
    close: "Raam dichtdoen",
    keepClosed: "Ramen dicht houden",
    enoughVia: "Genoeg gelucht, raam in {rooms} dichtdoen",
    closeVia: "Raam in {rooms} dichtdoen",
    timeToClose: "Tijd om dicht te doen",
    timeToCloseVia: "Tijd om het raam in {rooms} dicht te doen",
    closeMany: "Ramen dichtdoen",
    closeViaMany: "Ramen in {rooms} dichtdoen",
    enoughViaMany: "Genoeg gelucht, ramen in {rooms} dichtdoen",
    timeToCloseViaMany: "Tijd om de ramen in {rooms} dicht te doen",
    timeUp: "Luchttijd is om",
    timeUpVia: "Luchttijd is om, raam in {rooms} dichtdoen",
    timeUpViaMany: "Luchttijd is om, ramen in {rooms} dichtdoen",
    held: "Fris, open laten voor {rooms}",
    wait: "Luchten droogt nu niet",
    waitUnknown: "Luchten droogt nu misschien niet",
    later: "Luchten zodra het buiten koeler is",
    laterVia: "Via {rooms} luchten zodra het buiten koeler is",
    heldTime: "Luchttijd is om, open laten voor {rooms}",
    heldCool: "Koel genoeg, open laten voor {rooms}",
    cool: "Koel genoeg",
    coolVia: "Koel genoeg, raam in {rooms} dichtdoen",
    coolViaMany: "Koel genoeg, ramen in {rooms} dichtdoen",
    warm: "Warmt op, over {minutes} min weer luchten",
    warmOpen: "Warmt op na het luchten",
    heldHumid: "Droogt niet verder, open laten voor {rooms}",
    heldWarm: "Koelt niet verder af, open laten voor {rooms}",
    heldHeat: "Buiten warmer, open laten voor {rooms}",
    briefOpen: "Kort luchten",
    keepIt: "Raam open laten",
    airingNow: "Aan het luchten",
    keepFor: "Open laten voor {rooms}",
    enoughOwn: "Genoeg gelucht, raam dichtdoen",
    enoughOwnMany: "Genoeg gelucht, ramen dichtdoen",
    coolOwn: "Koel genoeg, raam dichtdoen",
    coolOwnMany: "Koel genoeg, ramen dichtdoen",
    timeUpOwn: "Luchttijd is om, raam dichtdoen",
    timeUpOwnMany: "Luchttijd is om, ramen dichtdoen",
    airLater: "Later luchten",
    keepShut: "Dicht laten",
    warmVia: "Wacht tot {rooms} weer warm is",
    warmViaMany: "Wacht tot {rooms} weer warm zijn",
    checkOwn: "Temperatuur onbekend, controleer het raam",
    checkOwnMany: "Temperatuur onbekend, controleer de ramen",
    checkVia: "Temperatuur onbekend, controleer het raam in {rooms}",
    checkViaMany: "Temperatuur onbekend, controleer de ramen in {rooms}",
    heldCheck: "Temperatuur hier onbekend, open laten voor {rooms}",
    check: "Controleer het raam",
    closeCool: "Dicht als het koel is",
    checkMany: "Controleer de ramen",
    checkIn: "Controleer het raam in {rooms}",
    checkInMany: "Controleer de ramen in {rooms}",
    doorOpen: "Deur open laten",
    airIn: "Over {minutes} min luchten",
    openFor: "Raam openzetten voor {rooms}, {minutes} min",
    openForOpen: "Raam openzetten voor {rooms}",
    openWindow: "Raam openzetten",
    openForMany: "Ramen openzetten voor {rooms}, {minutes} min",
    openForOpenMany: "Ramen openzetten voor {rooms}",
    openWindows: "Ramen openzetten"
  },
  en: {
    humid: "No longer drying, close the window",
    humidMany: "No longer drying, close the windows",
    humidVia: "No longer drying, close the window in {rooms}",
    humidViaMany: "No longer drying, close the windows in {rooms}",
    air: "Air now, {minutes} min",
    airOpen: "Air now",
    brief: "Air briefly, {minutes} min",
    via: "Air via {rooms}, {minutes} min",
    viaOpen: "Air via {rooms}",
    noWindow: "Needs fresh air, leave the door open",
    more: "Not fresh yet, keep it open",
    wider: "Too little fresh air, open it wider",
    widerShort: "Open it wider",
    heldWider: "Open it wider for {rooms}",
    airing: "Airing, {elapsed} of {planned} min",
    airingOpen: "Airing, {elapsed} min",
    enough: "Aired enough",
    close: "Close the window",
    keepClosed: "Keep windows closed",
    enoughVia: "Aired enough, close the window in {rooms}",
    closeVia: "Close the window in {rooms}",
    timeToClose: "Time to close",
    timeToCloseVia: "Time to close the window in {rooms}",
    closeMany: "Close the windows",
    closeViaMany: "Close the windows in {rooms}",
    enoughViaMany: "Aired enough, close the windows in {rooms}",
    timeToCloseViaMany: "Time to close the windows in {rooms}",
    timeUp: "Airing time is over",
    timeUpVia: "Airing time is over, close the window in {rooms}",
    timeUpViaMany: "Airing time is over, close the windows in {rooms}",
    held: "Fresh, keep open for {rooms}",
    wait: "Airing will not dry it now",
    waitUnknown: "Airing may not dry it now",
    later: "Air when cooler outside",
    laterVia: "Air via {rooms} when cooler outside",
    heldTime: "Airing time is over here, keep open for {rooms}",
    heldCool: "Cool enough, keep open for {rooms}",
    cool: "Cool enough",
    coolVia: "Cool enough, close the window in {rooms}",
    coolViaMany: "Cool enough, close the windows in {rooms}",
    warm: "Warming up, air again in {minutes} min",
    warmOpen: "Warming up after airing",
    heldHumid: "No longer drying, keep open for {rooms}",
    heldWarm: "No longer cooling, keep open for {rooms}",
    heldHeat: "Warmer outside, keep open for {rooms}",
    briefOpen: "Air briefly",
    keepIt: "Keep it open",
    airingNow: "Airing",
    keepFor: "Keep open for {rooms}",
    enoughOwn: "Aired enough, close the window",
    enoughOwnMany: "Aired enough, close the windows",
    coolOwn: "Cool enough, close the window",
    coolOwnMany: "Cool enough, close the windows",
    timeUpOwn: "Airing time is over, close the window",
    timeUpOwnMany: "Airing time is over, close the windows",
    airLater: "Air later",
    keepShut: "Keep closed",
    warmVia: "Wait for {rooms} to warm up",
    warmViaMany: "Wait for {rooms} to warm up",
    checkOwn: "Temperature unknown, check the window",
    checkOwnMany: "Temperature unknown, check the windows",
    checkVia: "Temperature unknown, check the window in {rooms}",
    checkViaMany: "Temperature unknown, check the windows in {rooms}",
    heldCheck: "Temperature unknown here, keep open for {rooms}",
    check: "Check the window",
    closeCool: "Close when cool",
    checkMany: "Check the windows",
    checkIn: "Check the window in {rooms}",
    checkInMany: "Check the windows in {rooms}",
    doorOpen: "Leave the door open",
    airIn: "Air in {minutes} min",
    openFor: "Open the window for {rooms}, {minutes} min",
    openForOpen: "Open the window for {rooms}",
    openWindow: "Open the window",
    openForMany: "Open the windows for {rooms}, {minutes} min",
    openForOpenMany: "Open the windows for {rooms}",
    openWindows: "Open the windows"
  },
  de: {
    humid: "Trocknet nicht mehr, Fenster schließen",
    humidMany: "Trocknet nicht mehr, Fenster schließen",
    humidVia: "Trocknet nicht mehr, Fenster in {rooms} schließen",
    humidViaMany: "Trocknet nicht mehr, Fenster in {rooms} schließen",
    air: "Jetzt lüften, {minutes} Min.",
    airOpen: "Jetzt lüften",
    brief: "Kurz lüften, {minutes} Min.",
    via: "Über {rooms} lüften, {minutes} Min.",
    viaOpen: "Über {rooms} lüften",
    noWindow: "Braucht frische Luft, Tür offen lassen",
    more: "Noch nicht frisch, offen lassen",
    wider: "Zu wenig frische Luft, weiter öffnen",
    widerShort: "Weiter öffnen",
    heldWider: "Für {rooms} weiter öffnen",
    airing: "Wird gelüftet, {elapsed} von {planned} Min.",
    airingOpen: "Wird gelüftet, {elapsed} Min.",
    enough: "Genug gelüftet",
    close: "Fenster schließen",
    keepClosed: "Fenster geschlossen halten",
    enoughVia: "Genug gelüftet, Fenster in {rooms} schließen",
    closeVia: "Fenster in {rooms} schließen",
    timeToClose: "Zeit zum Schließen",
    timeToCloseVia: "Zeit, das Fenster in {rooms} zu schließen",
    closeMany: "Fenster schließen",
    closeViaMany: "Fenster in {rooms} schließen",
    enoughViaMany: "Genug gelüftet, Fenster in {rooms} schließen",
    timeToCloseViaMany: "Zeit, die Fenster in {rooms} zu schließen",
    timeUp: "Lüftungszeit ist um",
    timeUpVia: "Lüftungszeit ist um, Fenster in {rooms} schließen",
    timeUpViaMany: "Lüftungszeit ist um, Fenster in {rooms} schließen",
    held: "Frisch, für {rooms} offen lassen",
    wait: "Lüften trocknet gerade nicht",
    waitUnknown: "Lüften trocknet gerade vielleicht nicht",
    later: "Lüften, wenn es draußen kühler ist",
    laterVia: "Über {rooms} lüften, wenn es draußen kühler ist",
    heldTime: "Lüftungszeit ist um, für {rooms} offen lassen",
    heldCool: "Kühl genug, für {rooms} offen lassen",
    cool: "Kühl genug",
    coolVia: "Kühl genug, Fenster in {rooms} schließen",
    coolViaMany: "Kühl genug, Fenster in {rooms} schließen",
    warm: "Wärmt auf, in {minutes} Min. wieder lüften",
    warmOpen: "Wärmt nach dem Lüften auf",
    heldHumid: "Trocknet nicht mehr, für {rooms} offen lassen",
    heldWarm: "Kühlt nicht mehr ab, für {rooms} offen lassen",
    heldHeat: "Draußen wärmer, für {rooms} offen lassen",
    briefOpen: "Kurz lüften",
    keepIt: "Offen lassen",
    airingNow: "Wird gelüftet",
    keepFor: "Für {rooms} offen lassen",
    enoughOwn: "Genug gelüftet, Fenster schließen",
    enoughOwnMany: "Genug gelüftet, Fenster schließen",
    coolOwn: "Kühl genug, Fenster schließen",
    coolOwnMany: "Kühl genug, Fenster schließen",
    timeUpOwn: "Lüftungszeit ist um, Fenster schließen",
    timeUpOwnMany: "Lüftungszeit ist um, Fenster schließen",
    airLater: "Später lüften",
    keepShut: "Geschlossen lassen",
    warmVia: "Warten, bis {rooms} wieder warm ist",
    warmViaMany: "Warten, bis {rooms} wieder warm sind",
    checkOwn: "Temperatur unbekannt, Fenster prüfen",
    checkOwnMany: "Temperatur unbekannt, Fenster prüfen",
    checkVia: "Temperatur unbekannt, Fenster in {rooms} prüfen",
    checkViaMany: "Temperatur unbekannt, Fenster in {rooms} prüfen",
    heldCheck: "Temperatur hier unbekannt, für {rooms} offen lassen",
    check: "Fenster prüfen",
    closeCool: "Schließen, wenn kühl",
    checkMany: "Fenster prüfen",
    checkIn: "Fenster in {rooms} prüfen",
    checkInMany: "Fenster in {rooms} prüfen",
    doorOpen: "Tür offen lassen",
    airIn: "In {minutes} Min. lüften",
    openFor: "Fenster öffnen für {rooms}, {minutes} Min.",
    openForOpen: "Fenster öffnen für {rooms}",
    openWindow: "Fenster öffnen",
    openForMany: "Fenster öffnen für {rooms}, {minutes} Min.",
    openForOpenMany: "Fenster öffnen für {rooms}",
    openWindows: "Fenster öffnen"
  },
  fr: {
    humid: "N'assèche plus, fermez la fenêtre",
    humidMany: "N'assèche plus, fermez les fenêtres",
    humidVia: "N'assèche plus, fermez la fenêtre dans {rooms}",
    humidViaMany: "N'assèche plus, fermez les fenêtres dans {rooms}",
    air: "Aérez maintenant, {minutes} min",
    airOpen: "Aérez maintenant",
    brief: "Aérez brièvement, {minutes} min",
    via: "Aérez par {rooms}, {minutes} min",
    viaOpen: "Aérez par {rooms}",
    noWindow: "Besoin d'air frais, laissez la porte ouverte",
    more: "Pas encore frais, laissez ouvert",
    wider: "Trop peu d'air frais, ouvrez davantage",
    widerShort: "Ouvrez davantage",
    heldWider: "Ouvrez davantage pour {rooms}",
    airing: "Aération, {elapsed} sur {planned} min",
    airingOpen: "Aération, {elapsed} min",
    enough: "Assez aéré",
    close: "Fermez la fenêtre",
    keepClosed: "Gardez les fenêtres fermées",
    enoughVia: "Assez aéré, fermez la fenêtre dans {rooms}",
    closeVia: "Fermez la fenêtre dans {rooms}",
    timeToClose: "Il est temps de fermer",
    timeToCloseVia: "Il est temps de fermer la fenêtre dans {rooms}",
    closeMany: "Fermez les fenêtres",
    closeViaMany: "Fermez les fenêtres dans {rooms}",
    enoughViaMany: "Assez aéré, fermez les fenêtres dans {rooms}",
    timeToCloseViaMany: "Il est temps de fermer les fenêtres dans {rooms}",
    timeUp: "Temps d'aération écoulé",
    timeUpVia: "Temps d'aération écoulé, fermez la fenêtre dans {rooms}",
    timeUpViaMany: "Temps d'aération écoulé, fermez les fenêtres dans {rooms}",
    held: "Frais, laissez ouvert pour {rooms}",
    wait: "Aérer ne sèche pas maintenant",
    waitUnknown: "Aérer ne sèche peut-être pas maintenant",
    later: "Aérez quand il fera plus frais",
    laterVia: "Aérez par {rooms} quand il fera plus frais",
    heldTime: "Temps d'aération écoulé, laissez ouvert pour {rooms}",
    heldCool: "Assez frais, laissez ouvert pour {rooms}",
    cool: "Assez frais",
    coolVia: "Assez frais, fermez la fenêtre dans {rooms}",
    coolViaMany: "Assez frais, fermez les fenêtres dans {rooms}",
    warm: "Se réchauffe, aérez de nouveau dans {minutes} min",
    warmOpen: "Se réchauffe après l'aération",
    heldHumid: "N'assèche plus, laissez ouvert pour {rooms}",
    heldWarm: "Ne rafraîchit plus, laissez ouvert pour {rooms}",
    heldHeat: "Plus chaud dehors, laissez ouvert pour {rooms}",
    briefOpen: "Aérez brièvement",
    keepIt: "Laissez ouvert",
    airingNow: "Aération",
    keepFor: "Laissez ouvert pour {rooms}",
    enoughOwn: "Assez aéré, fermez la fenêtre",
    enoughOwnMany: "Assez aéré, fermez les fenêtres",
    coolOwn: "Assez frais, fermez la fenêtre",
    coolOwnMany: "Assez frais, fermez les fenêtres",
    timeUpOwn: "Temps d'aération écoulé, fermez la fenêtre",
    timeUpOwnMany: "Temps d'aération écoulé, fermez les fenêtres",
    airLater: "Aérez plus tard",
    keepShut: "N'ouvrez pas",
    warmVia: "Attendez que {rooms} se réchauffe",
    warmViaMany: "Attendez que {rooms} se réchauffent",
    checkOwn: "Température inconnue, vérifiez la fenêtre",
    checkOwnMany: "Température inconnue, vérifiez les fenêtres",
    checkVia: "Température inconnue, vérifiez la fenêtre dans {rooms}",
    checkViaMany: "Température inconnue, vérifiez les fenêtres dans {rooms}",
    heldCheck: "Température inconnue ici, laissez ouvert pour {rooms}",
    check: "Vérifiez la fenêtre",
    closeCool: "Fermez quand il fait frais",
    checkMany: "Vérifiez les fenêtres",
    checkIn: "Vérifiez la fenêtre dans {rooms}",
    checkInMany: "Vérifiez les fenêtres dans {rooms}",
    doorOpen: "Laissez la porte ouverte",
    airIn: "Aérez dans {minutes} min",
    openFor: "Ouvrez la fenêtre pour {rooms}, {minutes} min",
    openForOpen: "Ouvrez la fenêtre pour {rooms}",
    openWindow: "Ouvrez la fenêtre",
    openForMany: "Ouvrez les fenêtres pour {rooms}, {minutes} min",
    openForOpenMany: "Ouvrez les fenêtres pour {rooms}",
    openWindows: "Ouvrez les fenêtres"
  },
  es: {
    humid: "Ya no seca, cierra la ventana",
    humidMany: "Ya no seca, cierra las ventanas",
    humidVia: "Ya no seca, cierra la ventana en {rooms}",
    humidViaMany: "Ya no seca, cierra las ventanas en {rooms}",
    air: "Ventila ahora, {minutes} min",
    airOpen: "Ventila ahora",
    brief: "Ventila brevemente, {minutes} min",
    via: "Ventila por {rooms}, {minutes} min",
    viaOpen: "Ventila por {rooms}",
    noWindow: "Necesita aire fresco, deja la puerta abierta",
    more: "Aún no está fresco, déjala abierta",
    wider: "Entra poco aire fresco, ábrela más",
    widerShort: "Ábrela más",
    heldWider: "Ábrela más para {rooms}",
    airing: "Ventilando, {elapsed} de {planned} min",
    airingOpen: "Ventilando, {elapsed} min",
    enough: "Ya está ventilado",
    close: "Cierra la ventana",
    keepClosed: "Mantén las ventanas cerradas",
    enoughVia: "Ya está ventilado, cierra la ventana en {rooms}",
    closeVia: "Cierra la ventana en {rooms}",
    timeToClose: "Hora de cerrar",
    timeToCloseVia: "Hora de cerrar la ventana en {rooms}",
    closeMany: "Cierra las ventanas",
    closeViaMany: "Cierra las ventanas en {rooms}",
    enoughViaMany: "Ya está ventilado, cierra las ventanas en {rooms}",
    timeToCloseViaMany: "Hora de cerrar las ventanas en {rooms}",
    timeUp: "Tiempo de ventilación cumplido",
    timeUpVia: "Tiempo de ventilación cumplido, cierra la ventana en {rooms}",
    timeUpViaMany: "Tiempo de ventilación cumplido, cierra las ventanas en {rooms}",
    held: "Fresco, déjala abierta para {rooms}",
    wait: "Ventilar no seca ahora",
    waitUnknown: "Puede que ventilar no seque ahora",
    later: "Ventila cuando haga más fresco",
    laterVia: "Ventila por {rooms} cuando haga más fresco",
    heldTime: "Tiempo de ventilación cumplido, déjala abierta para {rooms}",
    heldCool: "Ya está fresco, déjala abierta para {rooms}",
    cool: "Ya está fresco",
    coolVia: "Ya está fresco, cierra la ventana en {rooms}",
    coolViaMany: "Ya está fresco, cierra las ventanas en {rooms}",
    warm: "Calentándose, ventila de nuevo en {minutes} min",
    warmOpen: "Calentándose tras ventilar",
    heldHumid: "Ya no seca, déjala abierta para {rooms}",
    heldWarm: "Ya no refresca, déjala abierta para {rooms}",
    heldHeat: "Más calor fuera, déjala abierta para {rooms}",
    briefOpen: "Ventila brevemente",
    keepIt: "Déjala abierta",
    airingNow: "Ventilando",
    keepFor: "Déjala abierta para {rooms}",
    enoughOwn: "Ya está ventilado, cierra la ventana",
    enoughOwnMany: "Ya está ventilado, cierra las ventanas",
    coolOwn: "Ya está fresco, cierra la ventana",
    coolOwnMany: "Ya está fresco, cierra las ventanas",
    timeUpOwn: "Tiempo de ventilación cumplido, cierra la ventana",
    timeUpOwnMany: "Tiempo de ventilación cumplido, cierra las ventanas",
    airLater: "Ventila más tarde",
    keepShut: "No abras",
    warmVia: "Espera a que {rooms} se caliente",
    warmViaMany: "Espera a que {rooms} se calienten",
    checkOwn: "Temperatura desconocida, revisa la ventana",
    checkOwnMany: "Temperatura desconocida, revisa las ventanas",
    checkVia: "Temperatura desconocida, revisa la ventana en {rooms}",
    checkViaMany: "Temperatura desconocida, revisa las ventanas en {rooms}",
    heldCheck: "Temperatura desconocida aquí, déjala abierta para {rooms}",
    check: "Revisa la ventana",
    closeCool: "Cierra cuando esté fresco",
    checkMany: "Revisa las ventanas",
    checkIn: "Revisa la ventana en {rooms}",
    checkInMany: "Revisa las ventanas en {rooms}",
    doorOpen: "Deja la puerta abierta",
    airIn: "Ventila en {minutes} min",
    openFor: "Abre la ventana para {rooms}, {minutes} min",
    openForOpen: "Abre la ventana para {rooms}",
    openWindow: "Abre la ventana",
    openForMany: "Abre las ventanas para {rooms}, {minutes} min",
    openForOpenMany: "Abre las ventanas para {rooms}",
    openWindows: "Abre las ventanas"
  }
};
var airLanguage = (language) => {
  const base = String(language ?? "").split("-")[0].toLowerCase();
  return airCopy[base] ? base : "en";
};
var airText = (language) => airCopy[airLanguage(language)];
var fill = (text, values) => text.replace(/\{(\w+)\}/g, (match, key) => values[key] ?? match);
var airList = (names, language) => {
  if (names.length < 2 || typeof Intl.ListFormat !== "function") return names.join(", ");
  try {
    const locale = String(language || "en");
    return new Intl.ListFormat(/^en(-|$)/i.test(locale) ? "en-GB" : locale, { type: "conjunction" }).format(names);
  } catch {
    return names.join(", ");
  }
};
var plannedMinutes = (advice) => {
  const shared = advice.shared;
  return shared && (shared.minutes != null || shared.cooling) ? shared.minutes : advice.minutes;
};
var shortOf = {
  air: "airOpen",
  brief: "briefOpen",
  via: "viaOpen",
  more: "keepIt",
  wider: "widerShort",
  airing: "airingNow",
  airingOpen: "airingNow",
  warm: "airIn",
  warmOpen: "airLater",
  wait: "airLater",
  waitUnknown: "airLater",
  later: "airLater",
  laterVia: "later",
  keepClosed: "keepShut",
  noWindow: "doorOpen",
  openFor: "openForOpen",
  openForOpen: "openWindow",
  openForMany: "openForOpenMany",
  openForOpenMany: "openWindows",
  enoughOwn: "close",
  coolOwn: "close",
  timeUpOwn: "close",
  enoughOwnMany: "closeMany",
  coolOwnMany: "closeMany",
  timeUpOwnMany: "closeMany",
  held: "keepFor",
  heldTime: "keepFor",
  heldCool: "keepFor",
  heldHumid: "keepFor",
  heldWarm: "keepFor",
  heldHeat: "keepFor",
  heldCheck: "keepFor",
  heldWider: "widerShort",
  humid: "close",
  humidMany: "closeMany",
  checkOwn: "check",
  checkOwnMany: "checkMany",
  checkVia: "checkIn",
  checkViaMany: "checkInMany",
  enoughVia: "closeVia",
  timeToCloseVia: "closeVia",
  timeUpVia: "closeVia",
  coolVia: "closeVia",
  humidVia: "closeVia",
  enoughViaMany: "closeViaMany",
  timeToCloseViaMany: "closeViaMany",
  timeUpViaMany: "closeViaMany",
  coolViaMany: "closeViaMany",
  humidViaMany: "closeViaMany"
};
var tinyOf = {
  openFor: "openWindow",
  openForMany: "openWindows",
  via: "airOpen",
  viaOpen: "airOpen",
  laterVia: "airLater",
  held: "keepIt",
  heldTime: "keepIt",
  heldCool: "keepIt",
  heldHumid: "keepIt",
  heldWarm: "keepIt",
  heldHeat: "keepIt",
  heldCheck: "keepIt",
  keepFor: "keepIt",
  checkVia: "closeCool",
  checkViaMany: "closeCool",
  closeVia: "timeToClose",
  enoughVia: "timeToClose",
  timeToCloseVia: "timeToClose",
  timeUpVia: "timeToClose",
  coolVia: "timeToClose",
  humidVia: "timeToClose",
  closeViaMany: "timeToClose",
  enoughViaMany: "timeToClose",
  timeToCloseViaMany: "timeToClose",
  timeUpViaMany: "timeToClose",
  coolViaMany: "timeToClose",
  humidViaMany: "timeToClose"
};
function roomNote(advice, plan, text, now, list2) {
  if (!advice) return null;
  const airing = advice.airing;
  const rooms = !plan?.has_window && plan?.via_names?.length ? list2(plan.via_names) : "";
  const many = (plan?.route_windows ?? 1) > 1 ? "Many" : "";
  const note = (key, tone, values = {}, shortKey = shortOf[key]) => {
    const form = (name) => name ? fill(text[name], values) : "";
    const result = { text: fill(text[key], values), tone };
    const short = form(shortKey);
    if (short && short.length < result.text.length) result.short = short;
    const tiny = form(tinyOf[key]);
    if (tiny && tiny.length < (result.short ?? result.text).length) result.tiny = tiny;
    return result;
  };
  const closeNote = (own, through, tone) => rooms ? note(through + many, tone, { rooms }) : note(own, tone);
  const shared = advice.shared;
  const pausedAlone = ["air", "air_briefly"].includes(advice.state) && Boolean(advice.snoozed_until) && !advice.recommended;
  if (plan?.has_window && !airing && (["ok", "unknown", "keep_closed", "wait"].includes(advice.state) || pausedAlone) && shared?.rooms?.length && shared.asked?.length) {
    const names = list2(shared.rooms);
    return shared.minutes == null ? note(`openForOpen${many}`, "urgent", { rooms: names }) : note(`openFor${many}`, "urgent", { rooms: names, minutes: shared.minutes });
  }
  if (["keep_closed", "wait"].includes(advice.state) && advice.paused_request && Date.parse(advice.snoozed_until ?? "") > now) return null;
  switch (advice.state) {
    case "air":
    case "air_briefly": {
      const later = advice.state === "air" && advice.reason === "cooling" && advice.minutes == null && advice.outdoor_temperature == null;
      if (later && !plan?.route_missing) return rooms ? note("laterVia", "info", { rooms }) : note("later", "info");
      if (Date.parse(advice.snoozed_until ?? "") > now) return null;
      if (!advice.recommended) return null;
      const minutes = plannedMinutes(advice);
      const raised = advice.minutes != null && (minutes == null || minutes > advice.minutes);
      const brief = advice.state === "air_briefly" && !raised;
      const tone = brief ? "warn" : "urgent";
      if (plan?.route_missing) return note("noWindow", tone);
      if (rooms) return note(minutes == null ? "viaOpen" : "via", tone, { rooms, minutes });
      if (minutes == null) return note("airOpen", tone);
      return note(brief ? "brief" : "air", tone, { minutes });
    }
    case "airing": {
      const elapsed = Math.round(airing?.elapsed_minutes ?? 0);
      if (airing?.waiting_for?.length) {
        const stuck = airing.waiting_unreachable ?? [];
        if (stuck.length && (airing.cool_unknown || !airing.warmer_outside)) return note("heldWider", "active", { rooms: list2(stuck) });
        const check = airing.outdoor_unknown ? "keepFor" : "heldCheck";
        const held = airing.cool_unknown ? check : airing.warmer_outside ? "heldHeat" : airing.unmeasured || airing.timed ? "heldTime" : airing.humid ? "heldHumid" : airing.not_cooler ? "heldWarm" : airing.cooling ? "heldCool" : "held";
        return note(held, "active", { rooms: list2(airing.waiting_for) });
      }
      if (airing?.extended && (airing.unreachable || airing.open_wider)) return note("wider", "active");
      if (airing?.extended) return note("more", "active");
      return airing?.planned_minutes ? note("airing", "active", { elapsed, planned: airing.planned_minutes }) : note("airingOpen", "active", { elapsed });
    }
    case "aired_enough":
      if (airing?.cool_unknown && airing.outdoor_unknown) return closeNote(many ? "checkMany" : "check", "checkIn", "warn");
      if (airing?.cool_unknown) return closeNote(many ? "checkOwnMany" : "checkOwn", "checkVia", "warn");
      if (airing?.unmeasured || airing?.timed) return closeNote(many ? "timeUpOwnMany" : "timeUpOwn", "timeUpVia", "info");
      if (airing?.cooling) return closeNote(many ? "coolOwnMany" : "coolOwn", "coolVia", "good");
      return closeNote(many ? "enoughOwnMany" : "enoughOwn", "enoughVia", "good");
    case "close_window":
      if (advice.close_reason === "limit" || advice.close_reason === "brief") return closeNote("timeToClose", "timeToCloseVia", "warn");
      if (advice.close_reason === "long" && (airing?.unfinished || airing?.unfinished_for?.length)) return closeNote("timeToClose", "timeToCloseVia", "warn");
      if (advice.close_reason === "humid") return closeNote(many ? "humidMany" : "humid", "humidVia", "warn");
      return closeNote(many ? "closeMany" : "close", "closeVia", "urgent");
    case "keep_closed":
      return note("keepClosed", "info");
    case "wait":
      return note(advice.outdoor_humidity_assumed ? "waitUnknown" : "wait", "info");
    case "warming_up":
      if (advice.warm_up_via && advice.warm_up_rooms?.length) {
        const minutes = advice.warm_up_minutes;
        return note(advice.warm_up_rooms.length > 1 ? "warmViaMany" : "warmVia", "info", { rooms: list2(advice.warm_up_rooms), minutes }, minutes ? "airIn" : "airLater");
      }
      return advice.warm_up_minutes ? note("warm", "info", { minutes: advice.warm_up_minutes }) : note("warmOpen", "info");
    default:
      return null;
  }
}
function airNotesSpoken(rooms, notes) {
  if (!notes) return [];
  return (rooms ?? []).flatMap((room) => {
    const text = notes[room.haRoom ?? room.id]?.text;
    return text ? [room.name ? `${room.name}: ${text}` : text] : [];
  });
}
function airRoomNotes(overview, language, now = Date.now()) {
  if (!overview?.settings?.enabled || overview.available === false) return {};
  const text = airText(language);
  const list2 = (names) => airList(names, airLanguage(language));
  const notes = {};
  for (const room of overview.rooms ?? []) {
    if (room.settings?.enabled === false) continue;
    const note = roomNote(room.advice, room.plan, text, now, list2);
    if (note) notes[room.room_id] = note;
  }
  return notes;
}

// src/ha/host.js
var same2 = (a, b) => JSON.stringify(a) === JSON.stringify(b);
var withoutActiveFloor = ({ activeFloor, ...project }) => project;
var editorLanguages = ["nl", "en", "de", "fr", "es"];
var runtimeTimeout = 2500;
var airInterval = 3e4;
var template = `<style>
    :host { display:flex; flex:1; flex-direction:column; min-width:0; min-height:0; }
    .fp-ha-actions { padding:10px 14px; color:var(--secondary-text-color,#526178); }
    .fp-ha-actions p { margin:0; font-size:13px; }
    .fp-ha-actions p[data-error] { color:var(--error-color,#aa2b25); }
    .fp-ha-actions button, .fp-ha-actions .detections { display:none; }
    iframe { display:block; border:0; width:100%; flex:1; min-height:0; background:var(--primary-background-color,#f4f6f8); }
    [hidden] { display:none; }
    .fp-visually-hidden { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip-path:inset(50%); white-space:nowrap; }
</style><div class="fp-ha-actions"><div class="fp-ha-status"><p class="detections" role="status"></p><p class="save-status" role="status"></p></div>
    <ul class="fp-visually-hidden air-notes" hidden></ul>
    <button class="secondary" type="button"><svg aria-hidden="true" viewBox="0 0 20 20"><circle cx="10" cy="10" r="7"/><circle cx="10" cy="10" r="3.5"/><path d="m10 10 5-5"/></svg><span></span></button>
    <button class="save" type="button"><svg aria-hidden="true" viewBox="0 0 20 20"><path d="M4 3h10l3 3v11H3V3zm2 0v5h7V3m-7 14v-5h8v5"/></svg><span></span></button>
</div>`;
var FloorPlannerPage = class extends HTMLElement {
  #hass;
  #mode = "edit";
  // The smarthomeshop/floor_plan answer: project, rooms, revisions, version.
  #floorPlan;
  // The project as last loaded or saved, and the editor's current one.
  #saved;
  #current;
  // What the editor gave connect(): applySaved, setMode, setPeople, ...
  #editor;
  #actions;
  #saveButton;
  #radarButton;
  #saveStatus;
  #detections;
  #notesList;
  #frame;
  // The language the editor in the frame was opened in.
  #frameLanguage;
  #loading = false;
  #saving = false;
  #runtime;
  #profiles = [];
  #devices = [];
  #areas = [];
  #floors = [];
  #devicesRequest;
  #devicesFailed = false;
  #receipts = new EntityReportReceiptTracker();
  #refreshTimer;
  #liveFrame;
  #sentPeople;
  #tracks = /* @__PURE__ */ new Map();
  #fusion = new StatefulWholeHomeFusion();
  #runtimeRequest = 0;
  #runtimePending = false;
  #runtimeReceivedAt = 0;
  #air;
  #airRequestedAt = 0;
  #sentNotes;
  #text = pageText("nl");
  get isDirty() {
    return Boolean(this.#current && !same2(withoutActiveFloor(this.#current), withoutActiveFloor(this.#saved)));
  }
  focusRadarButton() {
    this.#radarButton?.focus({ preventScroll: true });
  }
  // The radar tools saved a calibration for one room. Take it over only when
  // it was made on the revision this page has, so nothing newer is lost.
  // Without revisions there is no telling, so the page keeps what it has.
  applyRadarCalibration({ room, previousRevision } = {}) {
    const revisions = this.#floorPlan?.revisions;
    if (!room || !revisions || typeof revisions !== "object" || !Object.hasOwn(revisions, room.id) || (revisions[room.id] ?? null) !== (previousRevision ?? null)) return;
    this.#floorPlan.rooms = this.#floorPlan.rooms.map((candidate) => candidate.id === room.id ? room : candidate);
    revisions[room.id] = room.updated_at ?? null;
    this.#editor?.devicesChanged?.();
    this.#refreshRuntime();
  }
  set hass(hass) {
    this.#hass = hass;
    if (!this.isConnected) return;
    this.#followLanguage();
    const editorRoot = this.#frame?.contentDocument?.documentElement;
    const theme = this.#theme();
    if (editorRoot && editorRoot.dataset.haTheme !== theme) editorRoot.dataset.haTheme = theme;
    if (!this.#floorPlan) this.#load();
    if (this.#editor && !this.#liveFrame) {
      this.#liveFrame = requestAnimationFrame(() => {
        this.#liveFrame = null;
        this.#renderLive();
      });
    }
  }
  set mode(mode) {
    if (this.#mode === mode) return;
    this.#mode = mode;
    if (this.#editor) {
      this.#editor.applySaved(this.#shownProject());
      this.#editor.setMode(mode);
    }
    this.#sentPeople = void 0;
    this.#renderStatus();
    if (this.#editor) this.#refreshRuntime();
    this.#airRequestedAt = 0;
    this.#refreshAir();
  }
  connectedCallback() {
    for (const name of ["hass", "mode"]) {
      if (!Object.hasOwn(this, name)) continue;
      const value = this[name];
      delete this[name];
      if (name === "hass") this.#hass = value;
      else this.#mode = value;
    }
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.innerHTML = template;
      this.#actions = this.shadowRoot.querySelector(".fp-ha-actions");
      this.#saveButton = this.shadowRoot.querySelector(".save");
      this.#radarButton = this.shadowRoot.querySelector(".secondary");
      this.#saveStatus = this.shadowRoot.querySelector(".save-status");
      this.#detections = this.shadowRoot.querySelector(".detections");
      this.#notesList = this.shadowRoot.querySelector(".air-notes");
      this.#saveButton.addEventListener("click", () => void this.#save());
      this.#radarButton.setAttribute("aria-haspopup", "dialog");
      this.#radarButton.addEventListener("click", () => this.dispatchEvent(new CustomEvent("open-radar-tools", {
        bubbles: true,
        composed: true,
        detail: {
          ...this.#editor?.radarContext?.(),
          readOnly: this.isDirty,
          zoneAudit: this.#zoneAudit()
        }
      })));
    }
    this.#applyText();
    this.#renderStatus();
    if (this.#frame) this.#followLanguage();
    if (this.#editor) {
      this.#editor.applySaved(this.#shownProject());
      this.#editor.setMode(this.#mode);
      this.#refreshRuntime();
    }
    if (this.#hass) this.#load();
    clearInterval(this.#refreshTimer);
    this.#refreshTimer = setInterval(() => {
      if (!this.#editor || document.hidden) return;
      this.#refreshRuntime();
      this.#refreshAir();
    }, 1e3);
  }
  disconnectedCallback() {
    clearInterval(this.#refreshTimer);
    this.#refreshTimer = void 0;
    this.#runtimeRequest += 1;
    this.#runtimePending = false;
    this.#runtimeReceivedAt = 0;
    if (this.#liveFrame != null) cancelAnimationFrame(this.#liveFrame);
    this.#liveFrame = null;
  }
  #language() {
    return this.#hass?.language?.split("-")[0];
  }
  // Live mode shows the saved project without the rooms Live Home hides,
  // edit mode the editor's own project, or the saved one before it has any.
  #shownProject() {
    return this.#mode === "live" ? withoutHiddenRooms(this.#saved) : this.#current ?? this.#saved;
  }
  #applyText() {
    this.#text = pageText(this.#language());
    for (const [button, name, text] of [
      [this.#saveButton, this.#text.saveFloorPlan, this.#text.save],
      [this.#radarButton, this.#text.radarSettings]
    ]) {
      button.setAttribute("aria-label", name);
      button.title = name;
      button.querySelector("span").textContent = text ?? name;
    }
    if (this.#frame) this.#frame.title = this.#text.floorPlan;
  }
  // The editor's pages and labels come in one language each. When Home
  // Assistant switches language the editor opens again in the new one, with
  // the project as it is, unsaved changes included. Never during a save: the
  // next state update tries again.
  #followLanguage() {
    if (!this.#frame || this.#saving || this.#language() === this.#frameLanguage) return;
    this.#applyText();
    this.#openEditor();
    this.#renderStatus();
  }
  #openEditor() {
    const language = this.#language();
    const frame = document.createElement("iframe");
    frame.title = this.#text.floorPlan;
    frame.floorPlannerHost = this.#editorAdapter(language, frame);
    const page = new URL(`./${editorLanguages.includes(language) ? language : "en"}.html`, import.meta.url);
    page.search = new URL(import.meta.url).search;
    frame.src = page.href;
    if (this.#frame) {
      this.shadowRoot.insertBefore(this.#actions, this.#frame);
      this.#frame.replaceWith(frame);
    } else this.shadowRoot.append(frame);
    this.#frame = frame;
    this.#frameLanguage = language;
    this.#editor = void 0;
    this.#sentPeople = void 0;
  }
  #theme() {
    return this.#hass?.themes?.darkMode ?? matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  // Once per page: the floor plan and the radars, then the editor.
  async #load() {
    if (this.#floorPlan || this.#loading) return;
    this.#loading = true;
    try {
      const [floorPlan] = await Promise.all([this.#hass.callWS({ type: "smarthomeshop/floor_plan" }), this.#loadDevices()]);
      if (!this.isConnected) return;
      this.#saved = validProject(floorPlan.project) ? withHomeAssistantRegistryLinks(floorPlan.project, floorPlan.rooms) : projectFromRooms(floorPlan.rooms, this.#profiles, this.#devices);
      this.#floorPlan = floorPlan;
      if (this.#saved.skippedRooms?.length) this.#showError(this.#skippedRooms(this.#saved.skippedRooms.length));
      if (Number(floorPlan.recovery?.count) > 0) this.#showError(this.#skippedRooms(floorPlan.recovery.count));
      this.#applyText();
      this.#openEditor();
    } catch {
      this.#showError(this.#text.openFailed);
    } finally {
      this.#loading = false;
    }
  }
  #zoneAudit() {
    const plans = this.#saved?.floors?.map((floor) => floor.plan) ?? [this.#saved];
    return (this.#floorPlan?.rooms ?? []).map((record) => {
      const plan = plans.find((plan2) => plan2?.rooms.some((room2) => (room2.haRoom ?? room2.id) === record.id));
      const room = plan?.rooms.find((room2) => (room2.haRoom ?? room2.id) === record.id);
      const visible = (plan?.zones ?? []).filter((zone) => zone.roomId === room?.id);
      const stored = record.zones ?? [];
      return {
        id: record.id,
        zones: JSON.stringify(stored),
        blocked: !room || visible.length !== stored.length || visible.some((zone) => zone.haReview)
      };
    });
  }
  #skippedRooms(count) {
    return this.#text.skippedRooms.replace("{count}", String(count));
  }
  // What the editor in the iframe sees of Home Assistant. An editor that was
  // replaced (see #followLanguage) is no longer listened to.
  #editorAdapter(language, frame) {
    const page = this;
    return {
      get project() {
        return structuredClone(page.#shownProject());
      },
      theme: () => this.#theme(),
      mountActions: (parent) => parent.append(this.#actions),
      labels: editorLabels(this.#text),
      picker: pickerCopy[language] ?? pickerCopy.en,
      coverageEstimate: coverageEstimateCopy[language] ?? coverageEstimateCopy.en,
      devices: () => this.#devices,
      areas: () => this.#areas,
      floors: () => this.#floors,
      device: (id) => findPlannerDevice(this.#devices, id),
      deviceError: () => this.#devicesFailed,
      refreshDevices: () => this.#loadDevices(),
      asset: (path) => `/smarthomeshop_panel/floor-planner${path}`,
      // Rooms found on an uploaded floor plan, through the linked
      // SmartHomeShop account. Only administrators edit the plan.
      recognise: this.#hass?.user?.is_admin ? async (image) => {
        const answer = await this.#hass.callWS({ type: "smarthomeshop/floor_plan/recognise", image });
        if (answer?.error) throw Object.assign(new Error(answer.error.message), { code: answer.error.code, quota: answer.quota });
        return answer;
      } : void 0,
      // Lights that follow who is in a room: an automation, which only
      // administrators can make.
      presenceLights: this.#hass?.user?.is_admin ? {
        state: (room) => presenceLightsState(this.#hass, room),
        save: (room, options) => savePresenceLights(this.#hass, room, options, pickerCopy[language] ?? pickerCopy.en),
        remove: (room) => removePresenceLights(this.#hass, room)
      } : void 0,
      // The maps robot vacuums drew, and the picture of one of them.
      robotVacuum: () => hasRobotVacuum(this.#hass),
      vacuumMaps: () => vacuumMaps(this.#hass),
      vacuumMap: (id) => loadVacuumMap(this.#hass, id),
      calibrationLabel: (roomId) => {
        const calibration = this.#floorPlan.rooms.find((room) => room.id === roomId)?.calibration;
        return calibration?.enabled ? `${this.#text.savedCalibration} · ${calibration.corners?.length ?? 0} ${this.#text.points}` : "";
      },
      update: (project) => {
        if (frame !== this.#frame || this.#mode === "live") return;
        const copy = structuredClone(project);
        if (!this.#editor && !this.isDirty) this.#saved = copy;
        this.#current = copy;
        this.#renderStatus();
      },
      connect: (editor) => {
        if (frame !== this.#frame) return;
        this.#editor = editor;
        this.#sentNotes = void 0;
        this.#airRequestedAt = 0;
        if (this.#mode === "live") editor.applySaved(withoutHiddenRooms(this.#saved));
        editor.setMode(this.#mode);
        this.#renderStatus();
        this.#refreshRuntime();
      }
    };
  }
  // Radar profiles, Home Assistant devices and the area/floor registries,
  // one request at a time. Registry failures never hide otherwise usable
  // devices; they only postpone the optional room link controls.
  #loadDevices() {
    this.#devicesRequest ??= Promise.allSettled([
      this.#hass.callWS({ type: "smarthomeshop/radar/profiles" }),
      this.#hass.callWS({ type: "smarthomeshop/devices" }),
      this.#hass.callWS({ type: "config/area_registry/list" }),
      this.#hass.callWS({ type: "config/floor_registry/list" })
    ]).then(([profiles, devices2, areas, floors]) => {
      if (profiles.status === "fulfilled") this.#profiles = radarProfiles(profiles.value?.devices);
      this.#devicesFailed = profiles.status === "rejected" && devices2.status === "rejected";
      if (this.#devicesFailed) return;
      const values = (value) => Array.isArray(value) ? value : Object.values(value ?? {});
      const registry = homeAssistantRegistry(
        areas.status === "fulfilled" ? areas.value : values(this.#hass?.areas),
        floors.status === "fulfilled" ? floors.value : values(this.#hass?.floors)
      );
      const hidden = (devices2.status === "fulfilled" ? devices2.value?.hidden_devices ?? [] : []).map((device) => ({ ...device, hidden: true }));
      const discovered = devices2.status === "fulfilled" ? devices2.value?.devices ?? [] : [];
      const withAreas = [...discovered, ...hidden].map((device) => ({
        ...device,
        area_id: device.area_id ?? this.#hass?.devices?.[device.id]?.area_id ?? null
      }));
      const found = plannerDevices(this.#profiles, withAreas, registry.areas);
      const changed = !same2(this.#devices, found) || !same2(this.#areas, registry.areas) || !same2(this.#floors, registry.floors);
      this.#devices = found;
      this.#areas = registry.areas;
      this.#floors = registry.floors;
      if (changed) this.#editor?.devicesChanged?.();
      this.#renderLive();
    }).finally(() => {
      this.#devicesRequest = null;
    });
    return this.#devicesRequest;
  }
  #renderStatus() {
    if (!this.#saveStatus) return;
    this.#saveButton.hidden = this.#mode === "live" || !this.#hass?.user?.is_admin;
    this.#saveButton.disabled = !this.isDirty || this.#saving;
    this.#radarButton.hidden = this.#saveButton.hidden;
    this.#radarButton.disabled = !this.#editor || this.#saving;
    if (this.#saveStatus.hasAttribute("data-error")) return;
    const status = this.#saving ? this.#text.saving : !this.#editor ? this.#text.loading : this.isDirty ? this.#text.unsaved : this.#mode === "live" ? "" : this.#text.saved;
    this.#saveStatus.hidden = !status;
    if (this.#saveStatus.textContent !== status) this.#saveStatus.textContent = status;
  }
  #showError(message) {
    this.#saveStatus.hidden = false;
    this.#saveStatus.setAttribute("data-error", "");
    this.#saveStatus.textContent = message;
  }
  async #save() {
    if (this.#saving || !this.isDirty || this.#mode !== "edit") return;
    const project = structuredClone(this.#current);
    this.#saveStatus.removeAttribute("data-error");
    this.#saving = true;
    this.#frame.inert = true;
    this.#renderStatus();
    try {
      const { changes, removed } = saveChanges(project, this.#saved, this.#floorPlan.rooms);
      const saved = await this.#hass.callWS({
        type: "smarthomeshop/floor_plan/save",
        project,
        changes,
        removed,
        revisions: this.#floorPlan.revisions,
        version: this.#floorPlan.version
      });
      this.#floorPlan = saved;
      this.#current = this.#saved = saved.project;
      this.#editor.applySaved(saved.project);
    } catch (error) {
      this.#showError(error?.code === "conflict" ? this.#text.changedElsewhere : error?.code === "invalid_format" ? this.#text.checkBeforeSaving : error instanceof FloorPlanValidationError2 ? floorPlanValidationMessage(error, this.#hass?.language) : this.#text.saveFailed);
    } finally {
      this.#saving = false;
      this.#frame.inert = false;
      this.#renderStatus();
    }
  }
  // The integration's room runtime decides occupancy where it can. Only one
  // request runs at a time; an answer that arrives late or after the page
  // went away is dropped, and so is the fusion state built on the old one.
  async #refreshRuntime() {
    if (!this.#floorPlan) return;
    if (this.#runtimePending) {
      this.#renderLive();
      return;
    }
    const request = ++this.#runtimeRequest;
    const requestedAt = Date.now();
    this.#runtimePending = true;
    try {
      const snapshot = await this.#hass.callWS({ type: "smarthomeshop/rooms/runtime" });
      if (request !== this.#runtimeRequest) return;
      if (Date.now() - requestedAt > runtimeTimeout) {
        this.#runtimeReceivedAt = 0;
        this.#fusion.reset();
        return;
      }
      this.#runtime = snapshot;
      this.#runtimeReceivedAt = Date.now();
    } catch {
      if (request !== this.#runtimeRequest) return;
      this.#runtimeReceivedAt = 0;
      this.#fusion.reset();
    } finally {
      if (request === this.#runtimeRequest) this.#runtimePending = false;
    }
    this.#renderLive();
  }
  // Live Home shows the air advice in the room itself; the editing view
  // keeps the plan clean. An integration without air advice shows nothing.
  async #refreshAir() {
    if (!this.#editor?.setRoomNotes || !this.#hass) return;
    if (this.#mode !== "live") {
      this.#sendRoomNotes({});
      return;
    }
    const now = Date.now();
    if (now - this.#airRequestedAt < airInterval) return;
    this.#airRequestedAt = now;
    try {
      this.#air = await this.#hass.callWS({ type: "smarthomeshop/air" });
    } catch {
      this.#air = void 0;
    }
    if (this.#mode === "live") this.#sendRoomNotes(airRoomNotes(this.#air, this.#language()));
  }
  #sendRoomNotes(notes) {
    if (same2(this.#sentNotes, notes)) return;
    this.#sentNotes = notes;
    this.#editor.setRoomNotes(notes);
    this.#renderNotesList(notes);
  }
  // The notes drawn into the plan, as a list a screen reader can read: one
  // line per room shown, with its name.
  #renderNotesList(notes) {
    const list2 = this.#notesList;
    if (!list2) return;
    const project = this.#saved ? withoutHiddenRooms(this.#saved) : null;
    const rooms = project ? (project.floors?.map((floor) => floor.plan) ?? [project]).flatMap((plan) => plan?.rooms ?? []) : [];
    const lines = airNotesSpoken(rooms, notes);
    list2.hidden = !lines.length;
    list2.setAttribute("aria-label", this.#text.airNotes);
    list2.replaceChildren(...lines.map((line) => Object.assign(list2.ownerDocument.createElement("li"), { textContent: line })));
  }
  // The people on the plan and the detection line under it.
  #renderLive() {
    if (!this.#floorPlan || !this.#editor) return;
    const states = this.#hass.states ?? {};
    const now = Date.now();
    const serverNow = latestIndependentReportTimestamp(states, radarEntityIds(this.#profiles), now);
    const runtimeRooms = this.#runtime?.rooms ?? {};
    const authoritative = runtimeSnapshotIsAuthoritative(this.#runtime, this.#runtimeReceivedAt, now);
    const rooms = roomsInHouse(applyAuthoritativeRuntimeTracking(this.#floorPlan.rooms, runtimeRooms, authoritative));
    const houses = new Map(rooms.map((room) => [room.id, room.house]));
    const presence = collectLivePresence(
      rooms,
      this.#profiles,
      (entityId) => this.#receipts.state(entityId, states[entityId], now, serverNow),
      now,
      runtimeRooms,
      authoritative && this.#runtime?.available === true
    );
    const fusion = this.#fusion.apply(presence.people, rooms, this.#profiles, now);
    const roomStates = withFusedRooms(presence.rooms, fusion.people, fusion.fusedRoomIds);
    this.#tracks = liveTracks(this.#tracks, fusion.people, houses, now);
    const people = livePeople(this.#tracks, now);
    if (!same2(this.#sentPeople, people)) {
      this.#editor.setPeople(people);
      this.#sentPeople = people;
    }
    const summary = detectionSummary(this.#text, people, roomStates);
    if (this.#detections.textContent !== summary) this.#detections.textContent = summary;
  }
};
if (!customElements.get("shs-floor-planner-page")) customElements.define("shs-floor-planner-page", FloorPlannerPage);
