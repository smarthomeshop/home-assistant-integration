import { ceilingHeightAt, ceilingPitch, ceilingPosition } from './floor-planner-ceiling.mjs';
import { escapeText, noteLines, sensorMarkerAttributes } from './floor-planner-drawing.mjs';
import { daylightFor } from './floor-planner-daylight.mjs';
import { paintDevice } from './floor-planner-device-mesh.mjs';
import { devices, installationFor, roomForDevice, wallVector } from './floor-planner-model.mjs';
import { convexHull, polygonEdges, roomCorners, roomInteriorPoint, roomLineSpans } from './floor-planner-geometry.mjs';
import { cutawayWallHeight, floorSlabDepth, paintMaquette, spacePolygon as poly } from './floor-planner-maquette.mjs';
import { sensorMountHeight } from './floor-planner-radar.mjs';
import { floorStackHeight, paintStairFlight, paintStairOcclusion, paintStairOpening } from './floor-planner-stairs.mjs';

const coordinates = (x, y) => ({ x, y });

// Keep projection independent of the editor, storage and any live device bindings.
const baseTilt = Math.asin(.42 / .866);
// How wide a letter of a room label is drawn, as a share of its size: about
// half, measured in the browser. Whether a line fits on its floor is judged
// a little wider, so a line keeps clear of the walls.
const LETTER = .5;
const FIT_LETTER = LETTER * 1.12;
export const defaultSpaceCamera = { yaw: 0, tilt: baseTilt };

export function orbitSpaceCamera(camera, dx, dy) {
    return {
        yaw: (camera.yaw + dx * .012) % (Math.PI * 2),
        tilt: Math.max(.22, Math.min(1.23, camera.tilt - dy * .008)),
    };
}

export function projectSpace([x, y], height, { yaw, tilt }, rounded = true) {
    const cos = Math.cos(yaw), sin = Math.sin(yaw);
    const u = x * cos - y * sin, v = x * sin + y * cos;
    const floorDepth = .866 * Math.sin(tilt);
    const vertical = .88 * Math.cos(tilt) / Math.cos(baseTilt);
    const point = [(u - v) * .866, (u + v) * floorDepth - height * vertical];
    return rounded ? point.map(value => Number(value.toFixed(3))) : point;
}

export function unprojectFloor([x, y], { yaw, tilt }) {
    const depth = y / (.866 * Math.sin(tilt));
    const u = (x / .866 + depth) / 2, v = (depth - x / .866) / 2;
    const cos = Math.cos(yaw), sin = Math.sin(yaw);
    return [u * cos + v * sin, -u * sin + v * cos];
}

function towardCamera({ yaw, tilt }) {
    const cos = Math.cos(yaw), sin = Math.sin(yaw);
    const vertical = .88 * Math.cos(tilt) / Math.cos(baseTilt);
    return [(cos + sin) * vertical, (cos - sin) * vertical, 2 * .866 * Math.sin(tilt)];
}

const sensorRing = Array.from({ length: 32 }, (_, index) => {
    const angle = index * Math.PI * 2 / 32;
    return [Math.cos(angle), Math.sin(angle)];
});

function paintCeilingSensor(item, room, height, project, towardViewer) {
    const ceiling = room?.ceiling;
    const axis = ceiling?.direction ?? 'x+';
    const rise = ceiling?.type === 'gable' ? ceilingPosition(room, item) < .5 : axis.endsWith('+');
    const pitch = ceiling && item.levelMountRoom !== room.id ? ceilingPitch(room) * Math.PI / 180 : 0;
    const cosine = Math.cos(pitch), sine = Math.sin(pitch) * (rise ? 1 : -1);
    const alongX = axis.startsWith('x');
    const [slopeX, slopeY] = alongX ? [sine, 0] : [0, sine];
    const radius = .19, thickness = .06;
    const points = sensorRing.map(([u, v]) => [
        item.x + u * radius * (alongX ? cosine : 1),
        item.y + v * radius * (alongX ? 1 : cosine),
        height + radius * (u * slopeX + v * slopeY),
    ]);
    const back = points.map(([x, y, z]) => project([x, y], z));
    const front = points.map(([x, y, z]) => project([x + slopeX * thickness, y + slopeY * thickness], z - cosine * thickness));
    const [vx, vy, vz] = towardViewer;
    const visibleFace = -vx * slopeX - vy * slopeY + vz * cosine >= 0 ? back : front;
    return poly('polygon', convexHull([...back, ...front]), 'class="fp-space-puck side"')
        + poly('polygon', visibleFace, 'class="fp-space-puck face"');
}

// The piece of wall behind a recessed sensor, for where the wall in front of
// the camera is cut low and the sensor would hang in the air.
function paintWallSupport(item, height, project, wallTop) {
    const top = .23, bottom = wallTop - height;
    if (bottom >= top) return '';
    const { x, y } = wallVector(item.angle);
    return poly('polygon', [[-.32, bottom], [.32, bottom], [.32, top], [-.32, top]]
        .map(([side, up]) => project([item.x - y * side, item.y + x * side], height + up)), 'class="fp-wall-mount-support" fill="#bdb9ac"');
}

export function paintSpace(plan, camera, selected, {
    sensorHeight = sensorMountHeight, decorations = true, interactiveSensors = false, staircase = null, upperStair = false, coverage = null, sceneId, showWallMount = false,
    draft = false, wallMode, daylight = 'studio', roomNotes = null, noteSize = .243,
} = {}) {
    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
    const include = ([x, y]) => {
        left = Math.min(left, x);
        top = Math.min(top, y);
        right = Math.max(right, x);
        bottom = Math.max(bottom, y);
    };
    const project = (position, height = 0) => {
        const point = projectSpace(position, height, camera);
        include(point);
        return point;
    };
    // How wide the floor of a room is on screen along the line through a
    // point, counted as twice the distance to its nearest side so text centred
    // there stays on the floor.
    const floorWidthAt = (room, [x, y]) => {
        const corners = roomCorners(room).map(point => projectSpace(point, 0, camera));
        let left = -Infinity, right = Infinity;
        corners.forEach((a, index) => {
            const b = corners[(index + 1) % corners.length];
            if (a[1] === b[1] || (a[1] - y) * (b[1] - y) > 0) return;
            const crossing = a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]);
            if (crossing <= x) left = Math.max(left, crossing);
            else right = Math.min(right, crossing);
        });
        return Number.isFinite(left) && Number.isFinite(right) ? 2 * Math.min(x - left, right - x) : 0;
    };
    // A host can hang one short line under the name of a room: { text, tone }.
    // It is its own text, so a room too small for its name still shows it and
    // it stays readable when a person walks behind the name.
    // The floors tinted under a note without its room name, drawn with the
    // floors so the walls in front of them cover them.
    const tints = [];
    const entries = plan.rooms.map(room => {
        const note = roomNotes?.get(room.haRoom ?? room.id);
        const big = Math.min(room.width, room.depth) >= 2;
        if (!big && !note?.text) return null;
        // The name of a big room sits a little toward its front; a small room,
        // or a note that needs the room, sits around its middle. A label in the
        // way of the label next door may move toward the back or the front.
        const place = (named, along = null) => {
            const label = roomInteriorPoint(room, { x: room.x + room.width / 2, y: room.y + room.depth * (along ?? (named ? .68 : .5)) });
            return project([label.x, label.y]);
        };
        const nameLabel = ([x, y]) => `<text class="fp-space-room-label" x="${x}" y="${y}">${escapeText(room.name.length > 19 ? room.name.slice(0, 18) + '...' : room.name)}</text>`;
        if (!note?.text) return { room, nameLabel, spot: place(true), layout: null };
        // How a note sits: under the name label, or around the middle of the
        // room with the name as its first line, so the note cannot be read as
        // being about the room next door.
        const arrange = (named, text, bare = false, along = null) => {
            const [x, y] = place(named, along);
            const title = named || bare || !room.name ? '' : room.name.length > 14 ? room.name.slice(0, 13) + '...' : room.name;
            // Where the first row sits, in lines below the point: a note alone
            // is centred on its letters, so it uses the widest part of the
            // floor.
            const first = count => named ? 1.6 : -((title ? 1 : 0) + count - 1) * .58 + (bare ? .35 : 0);
            // Where the baseline of each note line sits on screen.
            const baselines = count => Array.from({ length: count }, (_, index) => y + (first(count) + (index + (title ? 1 : 0)) * 1.15) * noteSize);
            // How far a line runs past the floor under it, measured from the
            // top of its capitals to its baseline: a room seen at an angle is
            // wider around its middle than its narrowest wall, and narrower
            // toward its corners. Zero or less fits.
            const past = (line, baseline) => line.length * noteSize * FIT_LETTER
                - .9 * Math.min(floorWidthAt(room, [x, baseline - .7 * noteSize]), floorWidthAt(room, [x, baseline]));
            const spill = lines => Math.max(...baselines(lines.length).map((baseline, index) => past(lines[index], baseline)), 0);
            // A long note wraps onto more lines at the size it is shown at. Of
            // every way to wrap it, the one that spills least, and of those the
            // one with the fewest lines. A note alone stays a line or two
            // across the middle of the room, never a column of single words.
            // Once it fits, the narrowest wrap on as many lines evens the lines
            // out, so no word is left alone on the last one.
            const fit = text => {
                let best = null;
                for (let chars = Math.max(8, String(text).length); chars >= 8; chars--) {
                    const lines = noteLines(text, (chars + .5) * noteSize * FIT_LETTER, noteSize);
                    if (bare && lines.length > 2) break;
                    const over = spill(lines);
                    if (best && best.over <= 0) {
                        if (lines.length > best.lines.length || over > 0) break;
                        best = { lines, over };
                        continue;
                    }
                    if (!best || over < best.over - 1e-6) best = { lines, over };
                }
                return best;
            };
            const { lines, over } = fit(text);
            // The name above the note sits where the floor narrows toward the
            // back corner; past it, it runs onto the room behind.
            const nameOver = title ? Math.max(past(title, y + first(lines.length) * noteSize), 0) : 0;
            return { named, bare, x, y, title, lines, over, nameOver, rows: lines.length + (title ? 1 : 0), first: +first(lines.length).toFixed(2) };
        };
        // Under the name the floor narrows toward the front corner of the
        // room, so a big room may also hold the note around its middle, where
        // it is widest. The whole note on the fewest lines that fit wins, under
        // the name when that is as good. When it fits nowhere on three lines,
        // the note says only what to do; the card and the dashboard say the
        // rest. A room too small for its name and the note together, like a
        // toilet on a small card, shows the note alone in its middle, the way
        // it shows no name without a note. When nothing fits, the layout that
        // spills least is used; a note alone only when it runs past the floor
        // by about a letter on each side at most, so it reads as a line across
        // the middle of the room rather than a column of single words.
        const spots = big ? [true, false] : [false];
        const forms = [note.text, note.short, note.tiny].filter(Boolean);
        // The layout from one form of the note on: the whole note, its short
        // form, or the action alone. One step further, a small room shows its
        // shortest form alone, its floor tinted, as a room too small for its
        // name does.
        const choose = (from, along = null) => {
            const bareOnly = from >= forms.length;
            const texts = forms.slice(Math.min(from, forms.length - 1));
            const candidates = bareOnly ? texts.map(text => [arrange(false, text, true, along)]) : [...texts.map(text => spots.map(named => arrange(named, text, false, along))),
                ...(big ? [] : texts.map(text => [arrange(false, text, true, along)]))];
            // The name may run past the floor by about a letter on each side, as a note alone may.
            const fits = candidate => candidate.over <= 1e-6 && candidate.nameOver <= 1.12 * noteSize && candidate.lines.length <= 3;
            const fewest = list => list.reduce((best, candidate) => candidate.lines.length < best.lines.length ? candidate : best);
            const fitting = candidates.map(list => list.filter(fits)).find(list => list.length);
            const usable = candidates.flat().filter(candidate => !candidate.bare || candidate.over <= 1.12 * noteSize);
            return fitting ? fewest(fitting) : (usable.length ? usable : candidates.flat()).reduce((best, candidate) =>
                candidate.over < best.over - 1e-6 || (Math.abs(candidate.over - best.over) <= 1e-6 && candidate.rows < best.rows) ? candidate : best);
        };
        return { room, note, nameLabel, choose, form: 0, forms: forms.length, small: !big, along: null, moved: false, layout: choose(0) };
    });
    // Labels of rooms next to each other must not run into each other on
    // screen. Where two do, the note of the smaller room steps down to its
    // short form, then to the action alone. When it has no shorter form, it
    // moves toward the back or the front of its room, onto the floor, clear
    // of the other labels, or else the label of the bigger room moves. Only
    // then a small room shows its note without its name, and the bigger room
    // steps down.
    // Room names are a little larger than notes on a big screen.
    const nameSize = Math.max(noteSize, .27);
    // The letters as drawn, from the top of an accent to the bottom of a
    // comma, with a little room around them.
    const box = (x, rows, top, bottom, size) => {
        const half = rows * size * LETTER / 2 + .08 * size;
        return { left: x - half, right: x + half, top: top - .15 * size, bottom: bottom + .15 * size };
    };
    // `spaced`: with the extra room a note without its name keeps.
    const bounds = (entry, spaced = true) => {
        const name = Math.min(entry.room.name.length, 21);
        if (!entry.layout) {
            const [x, y] = entry.spot;
            return box(x, name, y - .85 * nameSize, y + .2 * nameSize, nameSize);
        }
        const { named, x, y, title, lines, first } = entry.layout;
        const rows = title ? [title, ...lines] : lines;
        const baselines = rows.map((_, index) => y + (first + index * 1.15) * noteSize);
        const widest = Math.max(...rows.map(line => line.length));
        const note = box(x, widest, Math.min(...baselines) - .85 * noteSize, Math.max(...baselines) + .2 * noteSize, noteSize);
        if (entry.layout.bare && spaced) {
            // Without its name only the floor tint says whose note it is, so it
            // keeps more room from the labels next door where it can.
            const gap = .4 * noteSize;
            return { left: note.left - gap, right: note.right + gap, top: note.top - gap, bottom: note.bottom + gap };
        }
        if (!named) return note;
        const label = box(x, name, y - .85 * nameSize, y + .2 * nameSize, nameSize);
        return { left: Math.min(note.left, label.left), right: Math.max(note.right, label.right), top: label.top, bottom: note.bottom };
    };
    const overlap = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
    const shownLabels = entries.filter(Boolean);
    const clear = (entry, spaced = true) => shownLabels.every(other => other === entry || !overlap(bounds(entry, spaced), bounds(other, spaced)));
    const stepDown = entry => {
        if (!entry.layout || entry.form >= entry.forms - 1) return false;
        entry.form += 1;
        entry.layout = entry.choose(entry.form, entry.along);
        return true;
    };
    const bareDown = entry => {
        if (!entry.layout || !entry.small || entry.form >= entry.forms) return false;
        entry.form = entry.forms;
        // Back to the middle of its floor, where a note alone belongs; from
        // there it may move once more.
        entry.along = null;
        entry.layout = entry.choose(entry.form);
        entry.moved = false;
        return true;
    };
    // Once per form: the first place along its room that runs no further
    // past its floor and is clear of every other label, with the extra room
    // around a note without its name if one has it, else without. Only too
    // close, not touching: only a place with that extra room helps.
    const move = (entry, spacedOnly = false) => {
        if (!entry.layout || entry.moved) return false;
        entry.moved = true;
        const before = entry.layout;
        const slack = .02 * noteSize;
        for (const spaced of spacedOnly ? [true] : [true, false]) {
            for (const along of [.35, .65, .22, .78]) {
                entry.layout = entry.choose(entry.form, along);
                // Running past the floor by no more than a sliver more.
                if (entry.layout.over <= before.over + slack && entry.layout.nameOver <= before.nameOver + slack && clear(entry, spaced)) {
                    entry.along = along;
                    return true;
                }
            }
        }
        entry.layout = before;
        return false;
    };
    for (let round = 0; round < 8; round++) {
        let changed = false;
        shownLabels.forEach((one, index) => shownLabels.slice(index + 1).forEach(other => {
            if (!overlap(bounds(one), bounds(other))) return;
            const [small, large] = [one, other].sort((a, b) => a.room.width * a.room.depth - b.room.width * b.room.depth);
            if (!overlap(bounds(one, false), bounds(other, false))) {
                // Clear, but a note without its name sits close to the label
                // next door: it moves away if it can, nothing steps down.
                if (move(small, true) || move(large, true)) changed = true;
                return;
            }
            // A note that dropped its name is smaller: the bigger room's label
            // may move once more to give it room.
            const bared = () => bareDown(small) && !(large.moved = false);
            if (stepDown(small) || move(small) || move(large) || bared() || move(small)
                || stepDown(large) || bareDown(large) || move(large)) changed = true;
        }));
        if (!changed) break;
    }
    const labels = entries.map(entry => {
        if (!entry) return '';
        if (!entry.layout) return entry.nameLabel(entry.spot);
        const { room, note, nameLabel } = entry;
        const { named, bare, x, y, title, lines, first } = entry.layout;
        const name = named ? nameLabel([x, y]) : '';
        const tone = escapeText(note.tone ?? '');
        // A note without the name of its room tints the floor of that room in
        // its colour, so it is not read as the note of the room next door.
        if (bare) {
            tints.push(poly('polygon', roomCorners(room).map(point => projectSpace(point, 0, camera).map(value => +value.toFixed(3))),
                `class="fp-space-note-floor" data-tone="${tone}"`));
        }
        if (lines.length === 1 && !title) {
            return name + `<text class="fp-space-room-label fp-space-room-note" data-tone="${tone}" x="${x}" y="${y}" dy="${first}em">${escapeText(lines[0])}</text>`;
        }
        const rows = title ? [title, ...lines] : lines;
        return name + `<text class="fp-space-room-label fp-space-room-note" data-tone="${tone}" x="${x}" y="${y}">${rows.map((line, index) =>
            `<tspan x="${x}" dy="${index ? '1.15em' : `${first}em`}"${title && !index ? ' class="fp-space-note-name"' : ''}>${escapeText(line)}</tspan>`).join('')}</text>`;
    });
    const selectedRoom = plan.rooms.find(room => room.id === selected);
    const floorOverlay = coverage?.floorOverlay ?? (decorations ? '<g id="fp-wall-coverage-space" pointer-events="none"></g>' : '');
    const direction = towardCamera(camera);
    const light = daylightFor(daylight);
    const model = paintMaquette(plan, project, normal => projectSpace(normal, 0, { ...camera, tilt: baseTilt })[1],
        direction, selected, floorOverlay + tints.join(''), sceneId, { draft, wallMode, daylight });

    const ceilings = plan.rooms.filter(room => room.ceiling || room === selectedRoom).map(room => {
        const outline = roomCorners(room);
        const ceilingPoint = point => project(point, ceilingHeightAt(room, coordinates(...point)));
        const ridge = room.ceiling?.type === 'gable';
        const alongX = room.ceiling?.direction.startsWith('x');
        const ridgeEnds = alongX ? [[room.x + room.width / 2, room.y], [room.x + room.width / 2, room.y + room.depth]]
            : [[room.x, room.y + room.depth / 2], [room.x + room.width, room.y + room.depth / 2]];
        const [first, last] = ridgeEnds;
        const axis = alongX ? 0 : 1;
        const path = ridge ? polygonEdges(outline).flatMap(([a, b]) => {
            const t = (first[axis] - a[axis]) / (b[axis] - a[axis]);
            return t > 0 && t < 1 ? [a, a.map((value, i) => value + (b[i] - value) * t)] : [a];
        }) : outline;
        const ridges = ridge ? roomLineSpans(room, coordinates(...first), coordinates(...last)).map(span =>
            span.map(t => first.map((value, i) => value + (last[i] - value) * t))) : [];
        const dropLines = [outline[0], outline[Math.floor(outline.length / 2)], ...ridges.flat()];
        return `<g class="fp-space-ceiling${room === selectedRoom ? ' selected' : ''}">
            ${poly('polygon', path.map(ceilingPoint))}
            ${ridges.map(line => poly('polyline', line.map(ceilingPoint))).join('')}
            ${dropLines.map(point =>
                poly('polyline', [project(point), ceilingPoint(point)])).join('')}
        </g>`;
    });

    const markers = plan.sensors.map((item, index) => {
        const { mount } = devices[item.model];
        const room = roomForDevice(plan.rooms, item);
        const position = [item.x, item.y];
        const [x, y] = project(position);
        const height = sensorHeight(item, room);
        const [, top] = project(position, height);
        const badgeX = height ? x + .48 : x;
        if (height) include([badgeX, top]);
        // A wall device is drawn as the device itself, on its bracket or standing on what is below it.
        const device = mount === 'wall' && height
            ? paintDevice(item, height, { project, towardCamera: direction, sun: light.sun, dim: light.dim, furniture: plan.furniture ?? [], fine: !draft }) : '';
        const standsFree = device && installationFor(item) === 'freestanding';
        // A page that shows one recessed sensor can ask for the wall it sits in.
        const facing = showWallMount && item.model === 'wallsense' && room ? wallVector(item.angle) : null;
        const support = facing ? paintWallSupport(item, height, project,
            cutawayWallHeight(room, projectSpace([facing.x, facing.y], 0, { ...camera, tilt: baseTilt })[1])) : '';
        return `<g class="fp-space-marker ${mount}${item.id === selected ? ' selected' : ''}" data-item="${item.id}" ${interactiveSensors ? sensorMarkerAttributes(item, index) : ''}>
            ${height ? `${standsFree || facing ? '' : `<line x1="${x}" x2="${x}" y1="${y}" y2="${top}"/><ellipse class="fp-space-anchor" cx="${x}" cy="${y}" rx=".13" ry=".075"/>`}
                ${mount === 'ceiling' ? paintCeilingSensor(item, room, height, project, direction) : support + device}` : ''}
            <circle cx="${badgeX}" cy="${top}" r=".29"/><text x="${badgeX}" y="${top}">${String(index + 1).padStart(2, '0')}</text>
            ${interactiveSensors ? `<circle class="fp-sensor-focus" cx="${badgeX}" cy="${top}" r=".37"/>` : ''}
        </g>`;
    });
    const stairs = staircase ? (upperStair ? paintStairOpening(staircase, project) : paintStairFlight(staircase, project, 0, 2.7, direction)) : '';
    if (!Number.isFinite(left)) return null;

    const width = Math.max(2, right - left);
    const height = Math.max(2, bottom - top);
    const padding = Math.max(.85, Math.max(width, height) * .075);
    const view = { x: left - padding, y: top - padding, width: width + 2 * padding, height: height + 2 * padding };
    return {
        viewBox: Object.values(view).join(' '),
        hasFurniture: model.hasFurniture,
        markup: `${decorations ? spaceGrid(camera, view) : ''}<g class="fp-daylight" data-daylight="${daylight}">${model.markup}
            ${stairs}
            ${ceilings.join('')}</g>${coverage?.beamOverlay ?? (decorations ? '<g id="fp-cone-space" pointer-events="none"></g>' : '')}
            ${labels.join('')}${markers.join('')}`,
    };
}

function spaceGrid(camera, view) {
    const gridMatrix = [...projectSpace([1, 0], 0, camera), ...projectSpace([0, 1], 0, camera), 0, 0].join(' ');
    return `<defs>
        <filter id="fp-model-shadow" x="-20%" y="-25%" width="145%" height="155%"><feGaussianBlur stdDeviation=".30"/></filter>
        <filter id="fp-contact-shadow" x="-20%" y="-25%" width="140%" height="150%"><feGaussianBlur stdDeviation=".058"/></filter>
        <filter id="fp-cast-shadow" x="-20%" y="-25%" width="140%" height="150%"><feGaussianBlur stdDeviation=".115"/></filter>
        <pattern id="fp-space-grid" width="1" height="1" patternUnits="userSpaceOnUse"
            patternTransform="matrix(${gridMatrix})">
            <path d="M0 1V0H1" fill="none" stroke="#465563" stroke-width=".75" vector-effect="non-scaling-stroke"/>
        </pattern>
        <pattern id="fp-floor-boards" width="2.64" height=".81" patternUnits="userSpaceOnUse" patternTransform="matrix(${gridMatrix})">
            <path d="M0 .27H2.64V.54H0zM0 .54H.87v.27H0zM1.68 0H2.64V.27H1.68z" fill="#fff8e9" opacity=".13"/>
            <path d="M0 0H2.64M0 .27H2.64M0 .54H2.64M.54 0v.27M1.68 0v.27M.22 .27v.27M1.42 .27v.27M2.4 .27v.27M.87 .54v.27M2 .54v.27" fill="none" stroke="#665440" stroke-opacity=".23" stroke-width=".013"/>
            <path d="M.14 .083q.25 -.023 .32 .004m.31 .076q.35 .03 .68 .001m.32 -.042q.37 -.023 .75 0M.49 .386q.27 -.025 .72 0m.44 .05q.21 .026 .50 0M.14 .649q.22 .016 .55 -.002m.36 .047q.36 -.031 .76 0m.29 -.073q.21 .016 .38 0" fill="none" stroke="#785d42" stroke-opacity=".2" stroke-width=".012"/>
        </pattern>
        <pattern id="fp-floor-tiles" width=".64" height=".64" patternUnits="userSpaceOnUse" patternTransform="matrix(${gridMatrix})">
            <rect x=".018" y=".018" width=".604" height=".604" fill="#fff8ec" opacity=".18"/>
            <path d="M0 0H.64M0 0V.64" fill="none" stroke="#82786d" stroke-opacity=".33" stroke-width=".018"/>
        </pattern>
        </defs><rect x="${view.x}" y="${view.y}" width="${view.width}" height="${view.height}" fill="url(#fp-space-grid)" opacity=".18"/>`;
}

export function paintBuilding(floors, camera, separation = 1, staircase = null, paintCoverage = null, {
    selected = null, sensorHeight, paintForeground, draft = false, wallMode, daylight = 'studio', roomNotes = null, noteSize,
} = {}) {
    const levels = [...floors].sort((a, b) => a.level - b.level);
    const base = levels[0]?.level ?? 0;
    const scenes = levels.flatMap(floor => {
        const upperStair = staircase?.upper === floor.id;
        const scene = paintSpace(floor.plan, camera, selected, {
            decorations: false, staircase: upperStair ? staircase : null, upperStair, coverage: paintCoverage?.(floor, camera), sensorHeight, sceneId: floor.id, draft, wallMode, daylight, roomNotes, noteSize,
        });
        if (!scene) return [];
        const [x, y, width, height] = scene.viewBox.split(' ').map(Number);
        const [, offset] = projectSpace([0, 0], floorStackHeight(floor.level, base, separation), camera);
        return [{ floor, scene, x, y, width, height, offset }];
    });
    if (!scenes.length) return null;
    const x = Math.min(...scenes.map(scene => scene.x)) - .35;
    const y = Math.min(...scenes.map(scene => scene.y + scene.offset));
    const width = Math.max(...scenes.map(scene => scene.x + scene.width)) - x;
    const labels = scenes.map(scene => ({ floor:scene.floor, x:scene.x + .13, y:scene.y + scene.offset + 1.68 }))
        .sort((a, b) => a.y - b.y);
    for (let index = 1; index < labels.length; index++) {
        labels[index].y = Math.max(labels[index].y, labels[index - 1].y + .44);
    }
    const height = Math.max(labels.at(-1).y + .35, ...scenes.map(scene => scene.y + scene.offset + scene.height)) - y;
    const lower = scenes.find(({ floor }) => floor.id === staircase?.lower);
    const upper = scenes.find(({ floor }) => floor.id === staircase?.upper);
    const bounds = { x, y, width, height };
    let stairs = '';
    if (lower && upper) {
        const project = (point, height) => projectSpace(point, height, camera);
        const stairBase = floorStackHeight(lower.floor.level, base, separation);
        const rise = floorStackHeight(upper.floor.level, lower.floor.level, separation);
        const occlusion = paintStairOcclusion(staircase, upper.floor.plan.rooms, project, stairBase + rise, floorSlabDepth, bounds);
        stairs = paintStairFlight(staircase, project, stairBase, rise, towardCamera(camera), occlusion);
    }
    return {
        viewBox: [x, y, width, height].join(' '),
        hasFurniture: scenes.some(({ scene }) => scene.hasFurniture),
        markup: spaceGrid(camera, bounds) + scenes.map(({ floor, scene, offset }) =>
            `<g data-building-floor="${floor.id}" transform="translate(0 ${offset})">${scene.markup}${paintForeground?.(floor) ?? ''}</g>`).join('') + stairs
            + labels.map(({ floor, x, y }) =>
                `<text class="fp-building-label" data-floor-label="${floor.id}" x="${x}" y="${y}">${escapeText(floor.label)}</text>`).join(''),
    };
}
