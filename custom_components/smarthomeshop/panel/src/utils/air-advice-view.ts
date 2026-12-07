/**
 * Turns the air advice of a room into the sentences the panel shows.
 *
 * Every function returns an English source text with its variables, so the
 * panel translations decide the final wording.
 */

export interface AirAiring {
  started: string;
  source: 'window' | 'detected';
  elapsed_minutes: number;
  planned_minutes: number | null;
  remaining_minutes: number | null;
  /** Past the planned time, because the air is not fresh yet. */
  extended?: boolean;
  /** Past its time, and with who is in the room too little fresh air comes in through the window. */
  unreachable?: boolean;
  /**
   * The same of the window, also while the minutes are those until it
   * closes for the warmth: opening it wider is what helps.
   */
  open_wider?: boolean;
  /**
   * Past its time while the heating is on: the minutes still to go are those
   * until the window closes to keep the warmth in, before the air is fresh.
   */
  closes_first?: boolean;
  /**
   * No minutes, and the airing ends once nearly all of the air is
   * replaced: the share that is replaced says how far along it is.
   */
  settles?: boolean;
  /** Past its time and the air is not fresh yet, also once the window is to close. */
  unfinished?: boolean;
  /**
   * The air here is fresh; that of these rooms at the same window is not
   * when the heating season ends the airing.
   */
  unfinished_for?: string[];
  replaced: number | null;
  /** Measured by the CO2 sensor, or worked out from the time. */
  replaced_from?: 'co2' | 'time' | null;
  cooled: number | null;
  /** A reading the airing is judged by stopped coming: it ends on time alone. */
  unmeasured?: boolean;
  /** Ended by the clock: without the outdoor humidity, nothing says the room is dry. */
  timed?: boolean;
  /** Done here, but the shared window stays open for these rooms. */
  waiting_for?: string[];
  /**
   * Those of them that too little fresh air reaches while somebody is in:
   * opening this window wider is what helps them.
   */
  waiting_unreachable?: string[];
  /** Held open for another room after drying as far as the outdoor air allows. */
  humid?: boolean;
  /** Held open for another room while it is as warm outside as in this room. */
  not_cooler?: boolean;
  /**
   * Held open for the room at the window, which still loses warmth through
   * it, while it is warmer outside than in this room behind it.
   */
  warmer_outside?: boolean;
  /** The rooms at the window that it still cools, named while it is. */
  still_cools?: string[];
  /** Aired to cool the room: it ends on the temperature, not on fresh air. */
  cooling?: boolean;
  /** The temperature at which an airing to cool the room is done. */
  cool_to?: number | null;
  /**
   * Aired to cool the room, and the temperature is unknown now: its sensors
   * stopped, or changed during the airing (see sensors_changed).
   */
  cool_unknown?: boolean;
  /**
   * Aired to cool the room, and the outdoor temperature is unknown: nothing
   * tells whether it is still cooler outside. With cool_unknown, the airing
   * counted on it and the window is to check.
   */
  outdoor_unknown?: boolean;
  /** Readings whose sensors changed during this airing: not compared with its start. */
  sensors_changed?: string[];
  /** Advised briefly, and why: the planned time ends it. */
  brief?: 'humid' | 'hot' | 'dry' | null;
  /** What kept the time short: "temperature" or "maximum". */
  limited_by?: string | null;
}

/** The one plan for a window that rooms share: the same on every screen and on the phone. */
export interface AirShared {
  /** The time of the one request; none while a room at the window cools down. */
  minutes: number | null;
  /** Why the window closes then: "temperature" or "maximum". */
  limited_by: string | null;
  /** Another room at the window whose limit sets that time. */
  limit_room: string | null;
  /** Shorter than a room at the window needs. */
  cut?: boolean;
  /** The rooms aired through this room's window, or whose window airs this room. */
  rooms: string[];
  /** Every one of those rooms is aired to cool down. */
  rooms_cool?: boolean;
  /** The temperature they cool down to, while every one of them does. */
  cool_to?: number | null;
  /** The rooms the request asks for: Mark as aired and Pause count for all of them. */
  asked: string[];
  /** The room whose limit sets the time, by id. */
  limit_room_id?: string | null;
  /** A room at the window cools down, so the request has no time. */
  cooling: boolean;
}

export interface AirAdvice {
  state: string;
  need: number;
  recommended: boolean;
  reason: string | null;
  scores: Record<string, number>;
  blocked: string[];
  effect: 'dries' | 'neutral' | 'moistens' | null;
  outdoor_humidity_assumed: boolean;
  minutes: number | null;
  /** The plan of a window shared with other rooms. */
  shared?: AirShared | null;
  limited_by: string | null;
  surface_humidity: number | null;
  /** The same over the past day: the mould risk is judged on this. */
  surface_humidity_day?: number | null;
  /** Hours of readings behind the day average, at most 24. */
  day_hours?: number | null;
  mould_level: 'low' | 'raised' | 'high' | null;
  humidity_after: number | null;
  available: boolean;
  temperature: number | null;
  humidity: number | null;
  co2: number | null;
  co2_estimated: boolean;
  /** The CO2 sensor is quiet for a moment: this is its last reading. */
  co2_held?: boolean;
  /**
   * An estimate that stands still: whether the room is in use is not known.
   * Without its number (`co2` is null) while nothing else of the room reports.
   */
  co2_standing?: boolean;
  /**
   * A CO2 sensor linked to the room is quiet: the number is what it left,
   * or an estimate that moves with who is in the room.
   */
  co2_sensor_silent?: boolean;
  /** The number that stands is that sensor's last reading, untouched. */
  co2_last_reading?: boolean;
  outdoor_temperature: number | null;
  /** The temperature this room cools down to, while cooling is among what it asks for. */
  cool_to?: number | null;
  /** True or false from a window contact, null when none reports. */
  window_open?: boolean | null;
  /** Contacts of the room that Home Assistant no longer has. */
  missing_contacts?: string[];
  /** The names Home Assistant still knows for them (a disabled one keeps it). */
  missing_contact_names?: Record<string, string>;
  airing: AirAiring | null;
  close_reason: 'cooled' | 'long' | 'heat' | 'not_cooler' | 'limit' | 'brief' | 'humid' | null;
  /** A shared window closes for the sake of this other room. */
  close_from?: {
    room_name: string;
    cooled: number | null;
    limited_by?: string | null;
    brief?: 'humid' | 'hot' | 'dry' | null;
  } | null;
  /** Why the airing going on was started: cooling ends on the temperature. */
  airing_reason?: string | null;
  last_aired: string | null;
  next_airing: string | null;
  airings_today: number;
  minutes_today: number;
  snoozed_until: string | null;
  /** The other rooms Mark as aired, Pause and Resume on this card count for. */
  action_rooms?: string[];
  /** The same rooms by id. */
  action_room_ids?: string[];
  /** The other rooms whose airing Window is closed on this card also ends: aired through the same window. */
  closes_with?: string[];
  /** The same rooms by id. */
  closes_with_ids?: string[];
  /** Paused, and the pause holds back a request: of this room or of a room paused with it. */
  paused_request?: boolean;
  /** Minutes the room warms up after an airing that had to stop early. */
  warm_up_minutes?: number | null;
  /** The wait is for the rooms this room is aired through, named here. */
  warm_up_via?: boolean;
  warm_up_rooms?: string[];
  learned: boolean;
  model?: { exchange_samples?: number };
}

export interface AirRoute {
  has_window: boolean;
  via_names: string[];
  /** No window of its own and no room to air it through. */
  route_missing?: boolean;
  /** Windows are drawn there, but all of them as fixed glazing. */
  fixed_only?: boolean;
  /** Windows the advised time counts on: more than one means open them all. */
  route_windows?: number;
  /** Doors between the room and the window it is aired through. */
  route_doors?: number;
  /** "assumed" when the floor plan shows no window and no way to one. */
  route_source?: string;
}

export type AirTone = 'good' | 'warn' | 'urgent' | 'info' | 'active' | 'muted';

/**
 * How far above the highest comfortable humidity a room asks to be aired, in
 * percentage points: the humidity score reaches the action need there.
 */
export const HUMIDITY_REQUEST_POINTS = 8;
/** The most rooms, contacts and phones a save keeps, as the integration does. */
export const AIR_MAX_VIA_ROOMS = 6;
export const AIR_MAX_CONTACTS = 12;
export const AIR_MAX_PHONES = 12;
/** A room is aired through rooms at most this many doors away, as the integration does. */
export const AIR_MAX_DOORS_AWAY = 2;

/** What the route search reads of a room, with the choices as they stand. */
export interface AirRouteRoom {
  id: string;
  /** The rooms a door leads to in the floor plan. */
  doors: string[];
  /** The windows drawn there that open. */
  windows: number;
  /** Every window drawn there, fixed glazing included. */
  drawn: number;
  /** What its windows open, in m2, as the integration rounds it. */
  area: number;
  mode: 'auto' | 'window' | 'none';
  /** The rooms ticked to air it through. */
  via: string[];
}

/** How a room gets fresh air: a window of its own, or the rooms to air it through. */
export interface AirRouteFound {
  hasWindow: boolean;
  via: string[];
  doorsAway: number;
  /** The floor plan shows it, it is chosen by hand, or a window is taken for granted. */
  source: 'plan' | 'setting' | 'assumed';
  /** Neither a window of its own nor a room to air it through. */
  missing: boolean;
}

interface AirRouteReader {
  byId: Map<string, AirRouteRoom>;
  planShowsWindows: boolean;
  opens: (roomId: string) => boolean;
}

function airRouteReader(rooms: AirRouteRoom[]): AirRouteReader {
  const byId = new Map(rooms.map(room => [room.id, room]));
  // Fixed glazing counts as a window drawn: the plan says it does not open.
  const planShowsWindows = rooms.some(room => room.drawn > 0);
  const opens = (roomId: string): boolean => {
    const room = byId.get(roomId);
    if (!room) return false;
    if (room.mode !== 'auto') return room.mode === 'window';
    return room.windows > 0 || !planShowsWindows;
  };
  return { byId, planShowsWindows, opens };
}

function airNearestWindows(roomId: string, { byId, opens }: AirRouteReader): { via: string[]; doorsAway: number } {
  const seen = new Set([roomId]);
  let frontier = [roomId];
  for (let doorsAway = 1; doorsAway <= AIR_MAX_DOORS_AWAY; doorsAway += 1) {
    const reached = [...new Set(frontier.flatMap(current => byId.get(current)?.doors ?? []))]
      .filter(other => !seen.has(other) && byId.has(other))
      .sort();
    if (!reached.length) break;
    const withWindow = reached.filter(other => opens(other));
    if (withWindow.length) {
      // The largest opening first; equal ones stay in the order of their ids.
      withWindow.sort((left, right) => byId.get(right)!.area - byId.get(left)!.area);
      return { via: withWindow, doorsAway };
    }
    reached.forEach(other => seen.add(other));
    frontier = reached;
  }
  return { via: [], doorsAway: 0 };
}

/**
 * The rooms the doors of a room lead to with a window that opens, the
 * nearest ones only: what airs a room without such a window when no room is
 * ticked for it.
 */
export function airDoorRoute(roomId: string, rooms: AirRouteRoom[]): string[] {
  return airNearestWindows(roomId, airRouteReader(rooms)).via;
}

/**
 * How a room is aired with the choices as they stand: the rule of the
 * integration (`airing_routes` in air_geometry.py), so the settings can show
 * what a change does before it is saved. Both run the same cases, in
 * tests/fixtures/air_routes.json.
 */
export function airRoute(roomId: string, rooms: AirRouteRoom[]): AirRouteFound {
  const reader = airRouteReader(rooms);
  const route = (hasWindow: boolean, via: string[], doorsAway: number, source: AirRouteFound['source']): AirRouteFound =>
    ({ hasWindow, via, doorsAway, source, missing: !hasWindow && !via.length });
  const room = reader.byId.get(roomId);
  if (!room) return route(true, [], 0, 'assumed');
  if (room.mode === 'window') return route(true, [], 0, 'setting');
  // A room chosen to air through only helps when a window opens there.
  const chosen = room.via.filter(other => other !== roomId && reader.opens(other));
  if (chosen.length) return route(false, chosen, 1, 'setting');
  if (room.mode === 'none') {
    const { via, doorsAway } = airNearestWindows(roomId, reader);
    return route(false, via, doorsAway, 'setting');
  }
  if (room.windows > 0) return route(true, [], 0, 'plan');
  if (!reader.planShowsWindows) return route(true, [], 0, 'assumed');
  const { via, doorsAway } = airNearestWindows(roomId, reader);
  if (via.length) return route(false, via, doorsAway, 'plan');
  // Only windows that do not open, and no room to air it through: the plan
  // says so. Without any window drawn it is more likely an unfinished plan.
  return room.drawn > 0 ? route(false, [], 0, 'plan') : route(true, [], 0, 'assumed');
}

/**
 * The rooms offered under Aired through, in the order shown: `near` at
 * first, `all` on request. The rooms its doors would air it through come
 * first, in the order the help names them, then the rooms it is aired
 * through now, then the other rooms a door leads to and the rooms ticked
 * when the settings opened (`opened`), then the rest. So the whole list is
 * the short one with rooms added below it. Neither the order nor what is
 * listed follows the ticks made since, so a box stays where it is when it
 * is ticked or unticked: a room ticked when the settings opened or since
 * (`kept`) stays listed, also without a window that opens.
 */
export function airViaChoices(options: {
  roomId: string;
  rooms: { id: string; opens: boolean }[];
  /** The rooms a door leads to. */
  doors: string[];
  /** What its doors give with nothing ticked, from `airDoorRoute`. */
  doorRoute: string[];
  /** The rooms it is aired through as saved. */
  current: string[];
  /** The rooms ticked when the settings opened. */
  opened: string[];
  /** Those, and the rooms ticked since. */
  kept: string[];
}): { all: string[]; near: string[] } {
  const { roomId, rooms, doors, doorRoute, current, opened, kept } = options;
  const lead = [...doorRoute, ...current];
  const next = new Set([...doors, ...opened]);
  const rank = (id: string): number => (lead.indexOf(id) + 1) || lead.length + (next.has(id) ? 1 : 2);
  const listed = new Set(kept);
  const all = rooms
    .filter(other => other.id !== roomId && (other.opens || listed.has(other.id)))
    .map(other => other.id)
    .sort((left, right) => rank(left) - rank(right));
  // A door leads to the likely ones: those first, the rest on request.
  const close = new Set([...lead, ...next, ...kept]);
  return { all, near: all.filter(id => close.has(id)) };
}

/**
 * The box that takes the keyboard after Show all rooms: the first room it
 * added that can be ticked (`shown` rooms were listed before it), else the
 * first box that can be used at all. -1 when none can.
 */
export function airFirstOpenBox(disabled: boolean[], shown: number): number {
  const added = disabled.findIndex((off, index) => index >= shown && !off);
  return added >= 0 ? added : disabled.findIndex(off => !off);
}

/**
 * The room a phone message was tapped for: the messages open the panel with
 * `?air=<room>` in its address (`_tap_target` in air_runtime.py). Null
 * without one.
 */
export function airLinkedRoom(search: string): string | null {
  return new URLSearchParams(search).get('air');
}

/** The same address without it, so its card is shown once. */
export function airWithoutLink(search: string): string {
  const params = new URLSearchParams(search);
  params.delete('air');
  const rest = params.toString();
  return rest ? `?${rest}` : '';
}

/**
 * The help under Aired through: what a save does with the boxes as they
 * are. `route` is how the room is aired as the dialog stands and `blank`
 * the same with nothing ticked, both from `airRoute`; `names` are the rooms
 * of `blank.via`. With a ticked room that airs it, the help says what
 * leaving the boxes blank gives; else what airs it now. `doorsNow` is for a
 * room the doors air as saved, which a save leaves so.
 */
export function airViaHelp(
  route: AirRouteFound,
  blank: AirRouteFound,
  ticked: string[],
  names: string[],
  doorsNow = false,
): AirPhrase {
  // A ticked room only airs it when a window opens there.
  const chosen = ticked.some(id => route.via.includes(id));
  if (blank.via.length) {
    return !ticked.length && doorsNow
      ? ['Now aired through {rooms}, from the doors in the floor plan. Tick rooms to choose yourself.', { rooms: names }]
      : ['Leave blank to air it through {rooms}, from the doors in the floor plan.', { rooms: names }];
  }
  if (!blank.hasWindow) {
    return chosen
      ? ['If you leave this blank, nothing airs it: no room behind its doors has a window that opens.']
      : ['No room with a window that opens was found behind its doors. Choose the room it is aired through.'];
  }
  if (blank.source === 'assumed') {
    return chosen
      ? ['If you leave this blank, the advice assumes a window here.']
      : ['The advice assumes a window here. Tick a room with a window that opens to air it through.'];
  }
  return chosen
    ? ['Leave blank to use its own window from the floor plan.']
    : ['Its own window from the floor plan is used. Tick a room to air it through that room instead.'];
}

function airPlain(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function airSame(left: unknown, right: unknown): boolean {
  if (Array.isArray(left) && Array.isArray(right)) {
    return left.length === right.length && left.every((item, index) => airSame(item, right[index]));
  }
  if (airPlain(left) && airPlain(right)) {
    const keys = new Set([...Object.keys(left), ...Object.keys(right)]);
    return [...keys].every(key => airSame(left[key], right[key]));
  }
  return left === right;
}

/**
 * Catch open settings up with what is stored now, after a save from another
 * dialog: a setting left as it was loaded follows the stored value, one
 * changed here stays, with what it was loaded as, so the next save still
 * changes only that. Nested settings go field by field and a list as a
 * whole, like the merge of a save (`_merged` in air_websocket.py).
 */
export function airRebase<T>(local: T, base: T, stored: T): { local: T; base: T } {
  if (airPlain(local) && airPlain(base) && airPlain(stored)) {
    const nextLocal: Record<string, unknown> = {};
    const nextBase: Record<string, unknown> = {};
    for (const key of new Set([...Object.keys(stored), ...Object.keys(local)])) {
      const next = key in stored
        ? airRebase(local[key], base[key], stored[key])
        : { local: local[key], base: base[key] };
      if (next.local !== undefined) nextLocal[key] = next.local;
      if (next.base !== undefined) nextBase[key] = next.base;
    }
    return { local: nextLocal as T, base: nextBase as T };
  }
  if (!airSame(local, base)) return { local, base };
  const copy = (): T => (stored === undefined ? stored : JSON.parse(JSON.stringify(stored)));
  return { local: copy(), base: copy() };
}

/**
 * Ticked items that are no longer offered (a contact, phone or room that is
 * gone), each once: listed after the others, so they can be unticked.
 */
export const airGone = (
  saved: readonly string[] | undefined,
  ticked: readonly string[],
  offered: Iterable<string>,
): string[] => {
  const present = new Set(offered);
  return [...new Set([...(saved ?? []), ...ticked])].filter(item => !present.has(item));
};
/** A source text and its variables; a list of room names is joined in the language shown. */
export type AirPhrase = [source: string, variables?: Record<string, string | number | string[]>];

/** Room names as a list: "Kitchen and Hall", "Keuken en Hal". */
export const airList = (names: string[], language = 'en'): string => {
  const format = (Intl as unknown as {
    ListFormat?: new (locale: string, options: { type: string }) => { format(items: string[]): string };
  }).ListFormat;
  if (!format || names.length < 2) return names.join(', ');
  try {
    // British English, as the rest of the wording: "A, B and C".
    return new format(/^en(-|$)/i.test(language) ? 'en-GB' : language, { type: 'conjunction' }).format(names);
  } catch {
    return names.join(', ');
  }
};

const ADVISING = ['air', 'air_briefly'];
const EXPLAINED = [...ADVISING, 'wait', 'keep_closed', 'warming_up'];

/** Tell whether reminders for a room are paused right now, whatever it needs. */
export const airPaused = (advice: AirAdvice, now: number): boolean => {
  if (!advice.snoozed_until) return false;
  const until = Date.parse(advice.snoozed_until);
  return Number.isFinite(until) && until > now;
};

/** Tell whether a pause is holding back a request to air right now. */
export const airSnoozed = (advice: AirAdvice, now: number, route: AirRoute | null = null): boolean =>
  // A hint for once it is cooler outside sends no reminders, so a pause
  // holds nothing back there. A room that does not ask itself is paused
  // with the request it was paused with, such as the room whose window that
  // request needs. A request that needs this room's window now is on,
  // whatever the pause of this room itself.
  !windowAsked(advice, route) && airPaused(advice, now)
  && (ADVISING.includes(advice.state) && !airWhenCooler(advice)
    || Boolean(advice.paused_request) && NOT_ASKING.includes(advice.state));

/** The order of the cards: what asks for something first. */
const URGENCY = ['close_window', 'aired_enough', 'air', 'air_briefly', 'airing', 'warming_up', 'wait', 'keep_closed', 'ok'];

/**
 * How urgent a room is, lower first. A paused request waits its turn, and a
 * hint for once it is cooler outside asks nothing yet, so it comes after the
 * rooms that do.
 */
export const airUrgency = (advice: AirAdvice | null, now: number, route: AirRoute | null = null): number => {
  // Its window is needed now: next to the rooms that ask for it.
  if (advice && airWindowIsNeeded(advice, route)) return URGENCY.indexOf('air');
  if (!advice || !advice.available && !advice.airing) return URGENCY.length;
  if (airWhenCooler(advice)) return URGENCY.indexOf('airing') + 0.25;
  if (airSnoozed(advice, now, route)) return URGENCY.indexOf('airing') + 0.5;
  const index = URGENCY.indexOf(advice.state);
  if (index < 0) return URGENCY.length;
  // Within one state the colour decides: red, then amber, then the rest, so
  // a routine Time to close never stands above a Close the window.
  const tone = airBadge(advice, now, route).tone;
  return index + (tone === 'urgent' ? 0 : tone === 'warn' ? 0.05 : 0.1);
};

/** Asked to cool the room, but nothing says it is cooler outside yet. */
export const airWhenCooler = (advice: AirAdvice | null): boolean =>
  Boolean(advice && advice.state === 'air' && advice.reason === 'cooling'
    && advice.minutes == null && advice.outdoor_temperature == null);

/**
 * The time a room is aired for: the one plan of a window it shares with other
 * rooms, else its own. None to cool down, while it is cooler outside.
 */
export const airPlannedMinutes = (advice: AirAdvice): number | null => {
  const shared = advice.shared;
  return shared && (shared.minutes != null || shared.cooling) ? shared.minutes : advice.minutes;
};

/** A brief airing that a shared window keeps open longer, for a room behind it. */
const raised = (advice: AirAdvice): boolean => {
  if (advice.minutes == null) return false;
  const minutes = airPlannedMinutes(advice);
  return minutes == null || minutes > advice.minutes;
};

/**
 * What a room that asks for nothing is judged on. The air as a whole is only
 * called fine when both its CO2 and its humidity are judged: an estimate
 * that stands still is no verdict on the CO2, and a humidity is not judged
 * without a temperature. The integration gives a room advice only when one
 * of the two is judged.
 */
export const airJudgedOn = (advice: AirAdvice): 'air' | 'co2' | 'humidity' => {
  const co2 = advice.co2 != null && !advice.co2_standing;
  const humidity = advice.humidity != null && advice.temperature != null;
  if (!co2) return 'humidity';
  return humidity ? 'air' : 'co2';
};

/**
 * Some readings, but none the advice can go on: only a temperature, a
 * humidity without the temperature it needs, or an estimate that stands
 * still with nothing next to it that is judged.
 */
export const airTooFewReadings = (advice: AirAdvice | null): boolean =>
  Boolean(advice && !advice.available && !advice.airing
    && (advice.temperature != null || advice.humidity != null || advice.co2 != null));

/**
 * A room without advice whose estimate waits for a sensor, and of which
 * nothing more can be said than that. A room that still reports something
 * while its CO2 sensor is what is quiet says what it reports, like any room
 * with too few readings, and names that sensor under it.
 */
export const airWaitsForSensor = (advice: AirAdvice | null): boolean =>
  Boolean(advice?.co2_standing && !(advice.co2_sensor_silent && airTooFewReadings(advice)));

const FINE_BADGE = { air: 'Air is fine', co2: 'CO2 is fine', humidity: 'Humidity is fine' } as const;
const FINE_HEADLINE = {
  air: 'No need to air right now.',
  co2: 'No need to air for its CO2 right now.',
  humidity: 'No need to air for its humidity right now.',
} as const;
const FINE_OWN = {
  air: 'The air in this room itself is fine.',
  co2: 'The CO2 in this room itself is fine.',
  humidity: 'The humidity in this room itself is fine.',
} as const;

/**
 * One label and one colour per state, the same on every screen: the Live
 * Home notes use the same tones.
 */
export const airBadge = (advice: AirAdvice | null, now: number, route: AirRoute | null = null): { label: string; tone: AirTone } => {
  // Fine itself, but the request of the rooms behind it needs its window.
  if (advice && airWindowIsNeeded(advice, route)) return { label: 'Window needed', tone: 'urgent' };
  if (!advice || !advice.available && !advice.airing) {
    return { label: airTooFewReadings(advice) ? 'Not enough measurements' : 'No measurements', tone: 'muted' };
  }
  if (airSnoozed(advice, now, route)) return { label: 'Paused', tone: 'muted' };
  switch (advice.state) {
    case 'air':
      // To cool down while the outdoor temperature is unknown: only once it is cooler.
      return airWhenCooler(advice)
        ? { label: 'Air when cooler outside', tone: 'info' }
        : { label: 'Air now', tone: 'urgent' };
    case 'air_briefly':
      return raised(advice) ? { label: 'Air now', tone: 'urgent' } : { label: 'Air briefly', tone: 'warn' };
    case 'wait':
      return { label: 'Wait before airing', tone: 'info' };
    case 'keep_closed':
      return { label: 'Keep windows closed', tone: 'info' };
    case 'airing':
      return { label: 'Airing', tone: 'active' };
    case 'aired_enough':
      // Cooling without a temperature: nothing says whether it is cool yet.
      if (advice.airing?.cool_unknown) return { label: 'Check the window', tone: 'warn' };
      // The clock ended it, so nothing says the air is fresh: a sensor went
      // quiet, or the outdoor humidity is unknown.
      if (advice.airing?.unmeasured || advice.airing?.timed) return { label: 'Airing time is over', tone: 'info' };
      return advice.airing?.cooling
        ? { label: 'Cool enough', tone: 'good' }
        : { label: 'Aired enough', tone: 'good' };
    case 'warming_up':
      // Waiting for the room it is aired through: this room is not warming up.
      return advice.warm_up_via
        ? { label: 'Wait before airing', tone: 'info' }
        : { label: 'Warming up after airing', tone: 'info' };
    case 'close_window':
      // Closing as the advice planned it is routine; a room that cools
      // down, or a window that was left open, is not.
      return airRoutineClose(advice)
        ? { label: 'Time to close', tone: 'warn' }
        : { label: 'Close the window', tone: 'urgent' };
    case 'ok':
      // Judged on one of the two only: the badge says which.
      return { label: FINE_BADGE[airJudgedOn(advice)], tone: 'good' };
    default:
      return { label: 'No measurements', tone: 'muted' };
  }
};

/**
 * Whether the window closes as the advice planned it: the planned time or
 * its limit is reached, or the outdoor air no longer dries the room. Also
 * when the heating season ends an airing that ran past its time before the
 * air is fresh, in this room or in a room at the same window: the card
 * counted down to that, so it is no window that was left open.
 */
export const airRoutineClose = (advice: AirAdvice): boolean => {
  const reason = advice.close_reason;
  if (reason === 'limit' || reason === 'brief' || reason === 'humid') return true;
  return reason === 'long' && Boolean(advice.airing?.unfinished || advice.airing?.unfinished_for?.length);
};

/** Which sentence asks to open the windows: one or all of them, one door or more. */
const OPEN_VIA: Record<string, string> = {
  'one,one': 'Open a window in {rooms} for about {minutes} minutes and keep the door open.',
  'one,many': 'Open a window in {rooms} for about {minutes} minutes and keep the doors open.',
  'many,one': 'Open the windows in {rooms} for about {minutes} minutes and keep the door open.',
  'many,many': 'Open the windows in {rooms} for about {minutes} minutes and keep the doors open.',
};
/** The same for a single minute, which frost can ask for. */
const OPEN_VIA_ONE: Record<string, string> = {
  'one,one': 'Open a window in {rooms} for about 1 minute and keep the door open.',
  'one,many': 'Open a window in {rooms} for about 1 minute and keep the doors open.',
  'many,one': 'Open the windows in {rooms} for about 1 minute and keep the door open.',
  'many,many': 'Open the windows in {rooms} for about 1 minute and keep the doors open.',
};

/** To cool down through another room: once it is known to help, or for when it does. */
const COOL_VIA: Record<string, [now: string, later: string]> = {
  'one,one': ['Open a window in {rooms} and keep the door open for as long as it stays cooler outside.', 'Open a window in {rooms} and keep the door open once it is cooler outside than inside.'],
  'one,many': ['Open a window in {rooms} and keep the doors open for as long as it stays cooler outside.', 'Open a window in {rooms} and keep the doors open once it is cooler outside than inside.'],
  'many,one': ['Open the windows in {rooms} and keep the door open for as long as it stays cooler outside.', 'Open the windows in {rooms} and keep the door open once it is cooler outside than inside.'],
  'many,many': ['Open the windows in {rooms} and keep the doors open for as long as it stays cooler outside.', 'Open the windows in {rooms} and keep the doors open once it is cooler outside than inside.'],
};

/** The same once it helps, with the temperature this room goes down to. */
const COOL_VIA_UNTIL: Record<string, string> = {
  'one,one': 'Open a window in {rooms} and keep the door open for as long as it stays cooler outside, until this room is down to {target}.',
  'one,many': 'Open a window in {rooms} and keep the doors open for as long as it stays cooler outside, until this room is down to {target}.',
  'many,one': 'Open the windows in {rooms} and keep the door open for as long as it stays cooler outside, until this room is down to {target}.',
  'many,many': 'Open the windows in {rooms} and keep the doors open for as long as it stays cooler outside, until this room is down to {target}.',
};

/**
 * The sentences that ask to close: for one window or all of them, in the room
 * itself or in the room it is aired through.
 */
const CLOSE: Record<string, Record<'one' | 'many', [own: string, via: string]>> = {
  enough: {
    one: ['The air is refreshed. You can close the window.', 'The air is refreshed. You can close the window in {rooms}.'],
    many: ['The air is refreshed. You can close the windows.', 'The air is refreshed. You can close the windows in {rooms}.'],
  },
  unmeasured: {
    one: ['The planned airing time is over. You can close the window.', 'The planned airing time is over. You can close the window in {rooms}.'],
    many: ['The planned airing time is over. You can close the windows.', 'The planned airing time is over. You can close the windows in {rooms}.'],
  },
  cool: {
    one: ['The room is cool enough. You can close the window.', 'The room is cool enough. You can close the window in {rooms}.'],
    many: ['The room is cool enough. You can close the windows.', 'The room is cool enough. You can close the windows in {rooms}.'],
  },
  cool_unknown: {
    one: ['The temperature is unknown now. Close the window once the room feels cool enough.', 'The temperature is unknown now. Close the window in {rooms} once this room feels cool enough.'],
    many: ['The temperature is unknown now. Close the windows once the room feels cool enough.', 'The temperature is unknown now. Close the windows in {rooms} once this room feels cool enough.'],
  },
  outdoor_unknown: {
    one: ['The outdoor temperature is unknown. Close the window once the air coming in no longer feels cooler.', 'The outdoor temperature is unknown. Close the window in {rooms} once the air coming in no longer feels cooler.'],
    many: ['The outdoor temperature is unknown. Close the windows once the air coming in no longer feels cooler.', 'The outdoor temperature is unknown. Close the windows in {rooms} once the air coming in no longer feels cooler.'],
  },
  cooled: {
    one: ['The room has cooled down. Close the window to keep the warmth in.', 'The room has cooled down. Close the window in {rooms} to keep the warmth in.'],
    many: ['The room has cooled down. Close the windows to keep the warmth in.', 'The room has cooled down. Close the windows in {rooms} to keep the warmth in.'],
  },
  cooled_from: {
    one: ['{other} has cooled down. Close the window to keep the warmth in.', '{other} has cooled down. Close the window in {rooms} to keep the warmth in.'],
    many: ['{other} has cooled down. Close the windows to keep the warmth in.', '{other} has cooled down. Close the windows in {rooms} to keep the warmth in.'],
  },
  heat: {
    one: ['It is warmer outside than inside now. Close the window to keep the heat out.', 'It is warmer outside than inside now. Close the window in {rooms} to keep the heat out.'],
    many: ['It is warmer outside than inside now. Close the windows to keep the heat out.', 'It is warmer outside than inside now. Close the windows in {rooms} to keep the heat out.'],
  },
  heat_from: {
    one: ['It is warmer outside than in {other} now. Close the window to keep the heat out.', 'It is warmer outside than in {other} now. Close the window in {rooms} to keep the heat out.'],
    many: ['It is warmer outside than in {other} now. Close the windows to keep the heat out.', 'It is warmer outside than in {other} now. Close the windows in {rooms} to keep the heat out.'],
  },
  not_cooler: {
    one: ['It is no longer cooler outside than inside. Close the window before the heat comes in.', 'It is no longer cooler outside than inside. Close the window in {rooms} before the heat comes in.'],
    many: ['It is no longer cooler outside than inside. Close the windows before the heat comes in.', 'It is no longer cooler outside than inside. Close the windows in {rooms} before the heat comes in.'],
  },
  limit: {
    one: ['Close the window now so the room stays warm. Air again a little later.', 'Close the window in {rooms} now so the room stays warm. Air again a little later.'],
    many: ['Close the windows now so the room stays warm. Air again a little later.', 'Close the windows in {rooms} now so the room stays warm. Air again a little later.'],
  },
  maximum: {
    one: ['This airing has reached the maximum of {minutes} minutes. Close the window now to keep the warmth in. Air again a little later.', 'This airing has reached the maximum of {minutes} minutes. Close the window in {rooms} now to keep the warmth in. Air again a little later.'],
    many: ['This airing has reached the maximum of {minutes} minutes. Close the windows now to keep the warmth in. Air again a little later.', 'This airing has reached the maximum of {minutes} minutes. Close the windows in {rooms} now to keep the warmth in. Air again a little later.'],
  },
  brief: {
    one: ['The planned time is over. Close the window now.', 'The planned time is over. Close the window in {rooms} now.'],
    many: ['The planned time is over. Close the windows now.', 'The planned time is over. Close the windows in {rooms} now.'],
  },
  limit_from: {
    one: ['Close the window now so {other} stays warm. Air again a little later.', 'Close the window in {rooms} now so {other} stays warm. Air again a little later.'],
    many: ['Close the windows now so {other} stays warm. Air again a little later.', 'Close the windows in {rooms} now so {other} stays warm. Air again a little later.'],
  },
  humid: {
    one: ['The room is now about as humid as the air outside, so airing longer does not dry it. Close the window.', 'The room is now about as humid as the air outside, so airing longer does not dry it. Close the window in {rooms}.'],
    many: ['The room is now about as humid as the air outside, so airing longer does not dry it. Close the windows.', 'The room is now about as humid as the air outside, so airing longer does not dry it. Close the windows in {rooms}.'],
  },
  long: {
    one: ['The window has been open for a long time. Close it to keep the warmth in.', 'The window in {rooms} has been open for a long time. Close it to keep the warmth in.'],
    many: ['The windows have been open for a long time. Close them to keep the warmth in.', 'The windows in {rooms} have been open for a long time. Close them to keep the warmth in.'],
  },
  unfinished: {
    one: ['The air is not fresh yet, but close the window now to keep the warmth in. Air again a little later.', 'The air is not fresh yet, but close the window in {rooms} now to keep the warmth in. Air again a little later.'],
    many: ['The air is not fresh yet, but close the windows now to keep the warmth in. Air again a little later.', 'The air is not fresh yet, but close the windows in {rooms} now to keep the warmth in. Air again a little later.'],
  },
  unfinished_for: {
    one: ['The air in {other} is not fresh yet, but close the window now to keep the warmth in. Air again a little later.', 'The air in {other} is not fresh yet, but close the window in {rooms} now to keep the warmth in. Air again a little later.'],
    many: ['The air in {other} is not fresh yet, but close the windows now to keep the warmth in. Air again a little later.', 'The air in {other} is not fresh yet, but close the windows in {rooms} now to keep the warmth in. Air again a little later.'],
  },
  // The rooms that are not fresh are the ones the window is in: named once.
  unfinished_there: {
    one: ['The air in {rooms} is not fresh yet, but close the window there now to keep the warmth in. Air again a little later.', 'The air in {rooms} is not fresh yet, but close the window there now to keep the warmth in. Air again a little later.'],
    many: ['The air in {rooms} is not fresh yet, but close the windows there now to keep the warmth in. Air again a little later.', 'The air in {rooms} is not fresh yet, but close the windows there now to keep the warmth in. Air again a little later.'],
  },
};

/** The longest the advice airs a room, in minutes, as the integration has it. */
export const AIR_MAX_MINUTES = 30;

const closing = (key: string, windows: 'one' | 'many', via: string[], other: string | string[] = '', planned: number | null = null): AirPhrase => {
  const [own, through] = CLOSE[key][windows];
  const variables: Record<string, string | string[] | number> = {};
  if (via.length) variables.rooms = via;
  if (other.length) variables.other = other;
  // An airing ended by the maximum was planned at exactly that time.
  if (key === 'maximum') variables.minutes = planned ?? AIR_MAX_MINUTES;
  return Object.keys(variables).length ? [via.length ? through : own, variables] : [own];
};

/** Why the window should close; a shared window may close for another room. */
const closeKey = (advice: AirAdvice): { key: string; other: string | string[] } => {
  const reason = advice.close_reason && advice.close_reason in CLOSE ? advice.close_reason : 'long';
  const other = advice.close_from?.room_name || '';
  // The longest airing time ended it, not the cooling of a room.
  const limitedBy = other ? advice.close_from?.limited_by : advice.airing?.limited_by;
  if (reason === 'limit' && limitedBy === 'maximum') return { key: 'maximum', other: '' };
  // Closed for another room: the card names it, as the readings of this
  // room need not show what the window closes for.
  if (other && (reason === 'cooled' || reason === 'limit' || reason === 'heat')) return { key: `${reason}_from`, other };
  // The heating season ends an airing that ran past its time before the
  // air is fresh, as the card said it would: no window that was forgotten,
  // and the room airs again later.
  if (reason === 'long' && advice.airing?.unfinished) return { key: 'unfinished', other: '' };
  // The air of this room is fresh, that of a room at the same window is
  // not: the card says which room is to be aired again, as the one message
  // of the window does.
  const behind = advice.airing?.unfinished_for ?? [];
  if (reason === 'long' && behind.length) return { key: 'unfinished_for', other: behind };
  return { key: reason, other: '' };
};

/** Whether two lists name the same rooms, in whatever order. */
const airSameNames = (left: string | string[], right: string[]): boolean => {
  const names = Array.isArray(left) ? left : [left];
  return names.length === right.length && names.every(name => right.includes(name)) && right.every(name => names.includes(name));
};

/** What an airing in progress has done so far. */
const airingHeadline = (airing: AirAiring, number: AirNumber): AirPhrase => {
  const elapsed = Math.round(airing.elapsed_minutes);
  const planned = airing.planned_minutes;
  if (airing.waiting_for?.length) {
    const rooms = airing.waiting_for;
    // Too little fresh air reaches a room behind the window while
    // somebody is in there, as the card of that room says: nothing says
    // when "a little longer" would end, so the card says for how long it
    // is, and what helps.
    // This room is where the window is: it is the one that can open it
    // wider, so its card asks for that.
    const stuck = airing.waiting_unreachable?.length ? airing.waiting_unreachable : null;
    // The heating is on and the window closes for the warmth before the
    // air of a room behind it is fresh. The card of that room counts down
    // to it, and so does this one, whose window it is: the minutes, and
    // what follows them.
    const remaining = airing.remaining_minutes;
    if (airing.closes_first && remaining) {
      if (stuck) {
        return remaining === 1
          ? ['Open the window wider for {rooms} if you can, and close it in about 1 minute to keep the warmth in.', { rooms: stuck }]
          : ['Open the window wider for {rooms} if you can, and close it in about {remaining} minutes to keep the warmth in.', { rooms: stuck, remaining }];
      }
      return remaining === 1
        ? ['Keep the window open about 1 more minute for {rooms}, then close it to keep the warmth in.', { rooms }]
        : ['Keep the window open about {remaining} more minutes for {rooms}, then close it to keep the warmth in.', { rooms, remaining }];
    }
    // Only what is known about this room: warmer outside than in here, by
    // the clock, as dry or as cool as it gets, cool, or fresh.
    if (airing.cool_unknown && airing.outdoor_unknown) {
      return stuck
        ? ['The outdoor temperature is unknown. Open the window wider for {rooms} if you can, and keep it open while somebody is in there.', { rooms: stuck }]
        : ['The outdoor temperature is unknown. Keep the window open a little longer for {rooms}.', { rooms }];
    }
    if (airing.cool_unknown) {
      return stuck
        ? ['The temperature here is unknown now. Open the window wider for {rooms} if you can, and keep it open while somebody is in there.', { rooms: stuck }]
        : ['The temperature here is unknown now. Keep the window open a little longer for {rooms}.', { rooms }];
    }
    // Why a window stays open while it is warmer outside: it still cools
    // the room it is in. Another room behind it may wait for it as well.
    if (airing.warmer_outside) return ['It is warmer outside than in this room now, but the window still cools {rooms}. Keep it open while it does.', { rooms: airing.still_cools?.length ? airing.still_cools : rooms }];
    if (airing.unmeasured || airing.timed) {
      return stuck
        ? ['The planned time is over here. Open the window wider for {rooms} if you can, and keep it open while somebody is in there.', { rooms: stuck }]
        : ['The planned time is over here. Keep the window open a little longer for {rooms}.', { rooms }];
    }
    if (airing.humid) {
      return stuck
        ? ['This room will not get any drier now. Open the window wider for {rooms} if you can, and keep it open while somebody is in there.', { rooms: stuck }]
        : ['This room will not get any drier now. Keep the window open a little longer for {rooms}.', { rooms }];
    }
    if (airing.not_cooler) {
      return stuck
        ? ['This room will not get any cooler now. Open the window wider for {rooms} if you can, and keep it open while somebody is in there.', { rooms: stuck }]
        : ['This room will not get any cooler now. Keep the window open a little longer for {rooms}.', { rooms }];
    }
    if (airing.cooling) {
      return stuck
        ? ['This room is cool enough. Open the window wider for {rooms} if you can, and keep it open while somebody is in there.', { rooms: stuck }]
        : ['This room is cool enough. Keep the window open a little longer for {rooms}.', { rooms }];
    }
    return stuck
      ? ['The air here is fresh. Open the window wider for {rooms} if you can, and keep it open while somebody is in there.', { rooms: stuck }]
      : ['The air here is fresh. Keep the window open a little longer for {rooms}.', { rooms }];
  }
  // Cooling, and the temperature went quiet while the air is not fresh yet:
  // the CO2 decides, and the card says so.
  if (airing.cool_unknown) {
    return elapsed === 1
      ? ['Window open for 1 minute. The temperature is unknown now, so the CO2 decides when it is done.']
      : ['Window open for {elapsed} minutes. The temperature is unknown now, so the CO2 decides when it is done.', { elapsed }];
  }
  if (airing.extended) {
    const remaining = airing.remaining_minutes;
    // The heating is on and the window closes for the warmth before the
    // air is fresh: the minutes are those until then, and the card says
    // what follows them.
    if (airing.closes_first && remaining) {
      // Too little fresh air comes in with who is in the room: opening
      // the window wider is what helps in the minutes that are left.
      if (airing.open_wider) {
        return remaining === 1
          ? ['Window open for {elapsed} minutes. The air is not fresh yet: open the window wider if you can, and close it in about 1 minute to keep the warmth in. Air again a little later.', { elapsed }]
          : ['Window open for {elapsed} minutes. The air is not fresh yet: open the window wider if you can, and close it in about {remaining} minutes to keep the warmth in. Air again a little later.', { elapsed, remaining }];
      }
      return remaining === 1
        ? ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open about 1 more minute, then close it to keep the warmth in. Air again a little later.', { elapsed }]
        : ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open about {remaining} more minutes, then close it to keep the warmth in. Air again a little later.', { elapsed, remaining }];
    }
    // With who is in the room too little fresh air comes in through this
    // window to count the minutes it still needs: say what helps, and what
    // to do when the window opens no wider. Closing it is not it. The
    // sentence does not say how the airing ends: that may be with the air
    // fresh, once the window has replaced nearly all of it.
    if (airing.unreachable) return ['Window open for {elapsed} minutes. With somebody in the room, too little fresh air comes in this way. Open the window wider if you can, or else keep it open.', { elapsed }];
    if (!remaining) return ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open a little longer.', { elapsed }];
    return remaining === 1
      ? ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open about 1 more minute.', { elapsed }]
      : ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open about {remaining} more minutes.', { elapsed, remaining }];
  }
  // Aired to cool down: no time and no share of the air tells when it is
  // done. It ends when the room is cool or when it is no longer cooler
  // outside, whichever comes first, and the card names both: with more than
  // that temperature outside the room cannot get down to it. Without an
  // outdoor temperature the line under it says when to close instead.
  if (airing.cooling && !airing.outdoor_unknown) {
    if (airing.cool_to != null) {
      // The temperature it goes down to, so the reading on the card shows
      // how far along it is. Its unit stays on the line of its number.
      const target = `${number(airing.cool_to, Number.isInteger(airing.cool_to) ? 0 : 1)}\u00a0°C`;
      if (elapsed < 1) return ['The window was just opened. Keep it open while it stays cooler outside, until the room is down to {target}.', { target }];
      return elapsed === 1
        ? ['Window open for 1 minute. Keep it open while it stays cooler outside, until the room is down to {target}.', { target }]
        : ['Window open for {elapsed} minutes. Keep it open while it stays cooler outside, until the room is down to {target}.', { elapsed, target }];
    }
    if (elapsed < 1) return ['The window was just opened. Keep it open while it stays cooler outside, until the room is cool enough.'];
    return elapsed === 1
      ? ['Window open for 1 minute. Keep it open while it stays cooler outside, until the room is cool enough.']
      : ['Window open for {elapsed} minutes. Keep it open while it stays cooler outside, until the room is cool enough.', { elapsed }];
  }
  if (elapsed < 1) {
    if (!planned) return ['The window was just opened.'];
    return planned === 1
      ? ['The window was just opened. Keep it open for about 1 minute.']
      : ['The window was just opened. Keep it open for about {planned} minutes.', { planned }];
  }
  if (planned && planned > 1) return ['Window open for {elapsed} of about {planned} minutes.', { elapsed, planned }];
  return elapsed === 1 ? ['Window open for 1 minute.'] : ['Window open for {elapsed} minutes.', { elapsed }];
};

/**
 * Under the headline of a room without advice: what is missing, and who can
 * see to it. Nothing while its window is needed for other rooms, as the
 * headline then asks for that: only a quiet CO2 sensor is still named, as
 * its last number is on the card.
 */
export const airDiagnosis = (
  advice: AirAdvice | null,
  route: AirRoute | null,
  admin = true,
): { icon: string; text: AirPhrase } | null => {
  if (advice && (advice.available || advice.airing)) return null;
  // Its estimate waits for a sensor that is quiet: no other sensor is asked for.
  const standing = airWaitsForSensor(advice);
  const damp = Boolean(!standing && advice && advice.humidity != null && advice.temperature == null);
  // Its CO2 sensor is linked and quiet, and the number on the card is what
  // that sensor left: said so, and nothing is asked to be linked.
  const silent = Boolean(!standing && !damp && advice?.co2_sensor_silent);
  if (airWindowIsNeeded(advice, route) && !silent) return null;
  const icon = damp ? 'mdi:thermometer-off' : 'mdi:access-point-network-off';
  if (silent) {
    return { icon, text: [admin
      ? 'The SmartHomeShop sensors of this room are not reporting CO2 readings. Check them in Home Assistant.'
      : 'The SmartHomeShop sensors of this room are not reporting CO2 readings. An administrator can check them.'] };
  }
  if (!admin) return { icon, text: ['An administrator can check its sensors.'] };
  if (standing) return { icon, text: ['Check the SmartHomeShop sensors of this room in Home Assistant.'] };
  if (damp) {
    return { icon, text: ['The humidity can only be judged together with the temperature. Check the SmartHomeShop sensors of this room in Home Assistant.'] };
  }
  if (airTooFewReadings(advice)) {
    return { icon, text: ['Air advice also needs CO2 or humidity. Check that a SmartHomeShop sensor that measures one of them is linked to this room and online.'] };
  }
  return { icon, text: ['Check that a SmartHomeShop sensor with CO2 or humidity is linked to this room and online.'] };
};

/**
 * Under the headline of a room without a window or a room to air it
 * through. Asking: how to air it now. Not asking, or without measurements:
 * for an administrator, why Choose a room or Open floor plan is on its card.
 * `choosable` is false when no other room has a window that opens, so there
 * is nothing to choose yet.
 */
export const airRouteHint = (advice: AirAdvice | null, route: AirRoute | null, admin = true, choosable = true): AirPhrase | null => {
  if (!advice || !route?.route_missing || advice.airing) return null;
  // Its windows are drawn, but as windows that do not open: what to change.
  // Only if one of them really opens is the drawing to change; otherwise
  // the room is aired through another room, as a room without a window is.
  if (route.fixed_only) {
    if (advice.state === 'air' || advice.state === 'air_briefly') {
      if (!admin) return ['Leave its door open. If one of its windows does open, ask an administrator to change that.'];
      return [choosable
        ? 'Leave its door open. If one of its windows does open, set Window to "A window that opens" in its settings, or change its type in the floor plan. If none opens, choose in the settings which room it is aired through.'
        : 'Leave its door open. If one of its windows does open, set Window to "A window that opens" in its settings, or change its type in the floor plan. If none opens, it needs a room next to it with a window that opens.'];
    }
    if (!admin) return null;
    return [choosable
      ? 'Its windows are drawn as "Fixed window". If one of them does open, or you want to air it through another room, see its settings.'
      : 'Its windows are drawn as "Fixed window". If one of them does open, set Window to "A window that opens" in its settings.'];
  }
  if (advice.state === 'air' || advice.state === 'air_briefly') {
    if (admin) {
      return [choosable
        ? 'Leave its door open, or choose in the settings which room it is aired through.'
        : 'Leave its door open, or draw a window in the floor plan, here or in a room next to it.'];
    }
    return [choosable
      ? 'Leave its door open, or ask an administrator to choose which room it is aired through.'
      : 'Leave its door open, or ask an administrator to add a window in the floor plan.'];
  }
  if (!admin) return null;
  return [choosable
    ? 'This room has no window and no room to air it through yet. Choose one in the settings.'
    : 'This room has no window and no room to air it through yet. Draw a window in the floor plan, here or in a room next to it.'];
};

/**
 * The one sentence that says what to do. `admin` is false for somebody who
 * cannot open the settings, who is then pointed to somebody who can.
 */
export const airHeadline = (
  advice: AirAdvice | null,
  route: AirRoute | null,
  admin = true,
  choosable = true,
  number: AirNumber = plainNumber,
): AirPhrase => {
  // Its window is needed for the rooms aired through it: that is what to do.
  const needed = airWindowNeeded(advice, route);
  if (needed) return needed;
  // What the room reports. What is missing, and who can see to it, follows
  // under it (airDiagnosis).
  if (advice && airTooFewReadings(advice)) {
    // An estimate that stands still, and nothing next to it that is judged.
    if (airWaitsForSensor(advice)) return ['Whether this room is in use is not known now, so its air is not judged.'];
    return advice.humidity != null && advice.temperature == null
      ? ['This room reports its humidity but not its temperature.']
      : ['This room reports only its temperature.'];
  }
  if (!advice || !advice.available && !advice.airing) return ['No measurements from this room right now.'];
  const via = route && !route.has_window && route.via_names.length ? route.via_names : [];
  // The advised time counts on every window that opens, so ask for all of them.
  const windows = (route?.route_windows ?? 1) > 1 ? 'many' : 'one';
  const doors = route && (route.via_names.length > 1 || (route.route_doors ?? 1) > 1) ? 'many' : 'one';
  switch (advice.state) {
    case 'air':
    case 'air_briefly':
      // How it can be aired follows under it (airRouteHint).
      if (route?.route_missing) return [route.fixed_only ? 'This room needs fresh air, but its windows are drawn as "Fixed window".' : 'This room needs fresh air but has no window.'];
      {
        // Rooms that share a window say the time of its one request.
        const minutes = airPlannedMinutes(advice);
        if (minutes == null) {
          // To cool the room. The sentence has both ends of that airing,
          // as its message has: it lasts while it is cooler outside, which
          // on a mild day ends it before the room is down to its
          // temperature. Without an outdoor temperature, say when it helps.
          const known = advice.outdoor_temperature != null;
          const many = windows === 'many';
          // Where this room goes down to, when it is this room that cools:
          // the request then says when it is done before the window opens,
          // as its message does. Its unit stays on the line of its number.
          const target = known && advice.cool_to != null
            ? `${number(advice.cool_to, Number.isInteger(advice.cool_to) ? 0 : 1)}\u00a0°C`
            : null;
          if (via.length && target) return [COOL_VIA_UNTIL[`${windows},${doors}`], { rooms: via, target }];
          if (via.length) return [COOL_VIA[`${windows},${doors}`][known ? 0 : 1], { rooms: via }];
          if (target) return [many ? 'Open the windows for as long as it stays cooler outside, until the room is down to {target}.' : 'Open a window for as long as it stays cooler outside, until the room is down to {target}.', { target }];
          if (known) return [many ? 'Open the windows for as long as it stays cooler outside.' : 'Open a window for as long as it stays cooler outside.'];
          return [many ? 'Open the windows once it is cooler outside than inside.' : 'Open a window once it is cooler outside than inside.'];
        }
        if (minutes === 1) {
          if (via.length) return [OPEN_VIA_ONE[`${windows},${doors}`], { rooms: via }];
          return windows === 'many' ? ['Open the windows for about 1 minute.'] : ['Open a window for about 1 minute.'];
        }
        if (via.length) return [OPEN_VIA[`${windows},${doors}`], { rooms: via, minutes }];
        return windows === 'many'
          ? ['Open the windows for about {minutes} minutes.', { minutes }]
          : ['Open a window for about {minutes} minutes.', { minutes }];
      }
    case 'wait':
      // The reason is in the sentence itself, so no second line repeats it.
      // Without the outdoor humidity it is a maybe, not a no.
      if (advice.outdoor_humidity_assumed) return ['Outdoor humidity is unknown, so airing may not dry this room now. Heating it a little or a dehumidifier helps more.'];
      if (advice.effect === 'moistens') return ['The outdoor air is more humid, so airing will not dry this room now. Heating it a little or a dehumidifier helps more.'];
      if (advice.effect === 'neutral') return ['The outdoor air is about as humid as inside, so airing will not dry this room now. Heating it a little or a dehumidifier helps more.'];
      return ['Airing does not dry this room right now. Heating it a little or a dehumidifier helps more.'];
    case 'keep_closed':
      return advice.outdoor_temperature != null && advice.temperature != null && advice.outdoor_temperature <= advice.temperature
        ? ['Keep the windows closed: the outdoor air is not cool enough to help yet.']
        : ['Keep the windows closed while it is warmer outside.'];
    case 'airing':
      return advice.airing ? airingHeadline(advice.airing, number) : ['The window is open.'];
    case 'aired_enough':
      // The room's own temperature is known: it is the outdoor one that went.
      if (advice.airing?.cool_unknown) return closing(advice.airing.outdoor_unknown ? 'outdoor_unknown' : 'cool_unknown', windows, via);
      if (advice.airing?.unmeasured || advice.airing?.timed) return closing('unmeasured', windows, via);
      return closing(advice.airing?.cooling ? 'cool' : 'enough', windows, via);
    case 'warming_up': {
      const minutes = advice.warm_up_minutes;
      const waitFor = advice.warm_up_via && advice.warm_up_rooms?.length ? advice.warm_up_rooms : [];
      if (waitFor.length) {
        // This room is aired through those rooms, so they warm up first.
        if (!minutes) return ['Wait for {rooms} to warm up after airing. Air this room a little later.', { rooms: waitFor }];
        return minutes === 1
          ? ['Wait for {rooms} to warm up after airing. Air this room in about 1 minute.', { rooms: waitFor }]
          : ['Wait for {rooms} to warm up after airing. Air this room in about {minutes} minutes.', { rooms: waitFor, minutes }];
      }
      if (!minutes) return ['The room is warming up after airing. Air again a little later.'];
      return minutes === 1
        ? ['The room is warming up after airing. Air again in about 1 minute.']
        : ['The room is warming up after airing. Air again in about {minutes} minutes.', { minutes }];
    }
    case 'close_window': {
      const { key, other } = closeKey(advice);
      // The rooms whose air is not fresh are the very rooms the window is
      // in: the card names them once, and says "there" for the window.
      if (key === 'unfinished_for' && via.length && airSameNames(other, via)) return closing('unfinished_there', windows, via);
      return closing(key, windows, via, other, advice.airing?.planned_minutes ?? null);
    }
    case 'ok':
      // Judged on one of the two only: the sentence says which.
      return [FINE_HEADLINE[airJudgedOn(advice)]];
    default:
      return ['No measurements from this room right now.'];
  }
};

/**
 * Under the headline of an airing to cool down that never had an outdoor
 * temperature: when to close the window, as nothing else will say it. One
 * that had it and lost it asks to check the window instead (airHeadline).
 */
export const airCoolBlind = (advice: AirAdvice | null, route: AirRoute | null): AirPhrase | null => {
  const airing = advice?.airing;
  if (!advice || advice.state !== 'airing' || !airing?.outdoor_unknown || airing.cool_unknown || airing.waiting_for?.length) return null;
  const via = route && !route.has_window && route.via_names.length ? route.via_names : [];
  return closing('outdoor_unknown', (route?.route_windows ?? 1) > 1 ? 'many' : 'one', via);
};

export type AirNumber = (value: number, digits: number) => string;

const plainNumber: AirNumber = (value, digits) => value.toFixed(digits);

/**
 * On the card of a room whose CO2 is not a reading of now: why, and who can
 * see to it. A room with a CO2 sensor is told that this sensor is quiet,
 * whether the number stands still or is estimated on from who is in the
 * room; a room without one, that nobody knows whether it is in use. A room
 * without advice says so in its headline instead, and a room that is being
 * aired in its progress line.
 */
export const airStanding = (advice: AirAdvice | null, admin = true): AirPhrase | null => {
  // No number on the card, or no advice: nothing to explain here.
  if (!advice || advice.co2 == null || !advice.available) return null;
  if (!advice.co2_standing) {
    // An estimate that moves is what a room without a CO2 sensor has too:
    // only a sensor that is linked and quiet is named.
    if (!advice.co2_sensor_silent || advice.airing) return null;
    // The reason above this line already says that the CO2 is estimated
    // (airReason): the line then only names the sensor.
    if (advice.reason === 'co2' && airReason(advice)) {
      return [admin
        ? 'The SmartHomeShop sensors of this room are not reporting CO2 readings. Check them in Home Assistant.'
        : 'The SmartHomeShop sensors of this room are not reporting CO2 readings. An administrator can check them.'];
    }
    return [admin
      ? 'The SmartHomeShop sensors of this room are not reporting CO2 readings, so the CO2 is estimated. Check them in Home Assistant.'
      : 'The SmartHomeShop sensors of this room are not reporting CO2 readings, so the CO2 is estimated. An administrator can check them.'];
  }
  // Only a quiet CO2 sensor has a last reading that stands.
  if (advice.co2_last_reading) {
    return [admin
      ? 'The SmartHomeShop sensors of this room are not reporting CO2 readings, so the last reading is kept. Check them in Home Assistant.'
      : 'The SmartHomeShop sensors of this room are not reporting CO2 readings, so the last reading is kept. An administrator can check them.'];
  }
  if (advice.co2_sensor_silent) {
    // Aired, or estimated on from that reading while the room was in use.
    return [admin
      ? 'The SmartHomeShop sensors of this room are not reporting CO2 readings, so the CO2 estimate stays where it is. Check them in Home Assistant.'
      : 'The SmartHomeShop sensors of this room are not reporting CO2 readings, so the CO2 estimate stays where it is. An administrator can check them.'];
  }
  return [admin
    ? 'Whether this room is in use is not known now, so its CO2 estimate stays where it is. Check the SmartHomeShop sensors of this room in Home Assistant.'
    : 'Whether this room is in use is not known now, so its CO2 estimate stays where it is. An administrator can check its sensors.'];
};

/** Why the room asks for fresh air, or why airing has to wait. */
export const airReason = (advice: AirAdvice | null, number: AirNumber = plainNumber): AirPhrase | null => {
  if (!advice || !advice.reason || !EXPLAINED.includes(advice.state)) return null;
  switch (advice.reason) {
    case 'co2':
      if (advice.co2 == null) return null;
      // Held for a few minutes while the sensor is quiet: a reading, not a guess.
      if (advice.co2_held) return ['CO2 was {value} ppm at the last reading.', { value: advice.co2 }];
      // Nobody knows whether the room is in use: no empty room, so the
      // estimate does not fall and the room goes on asking. Why it stands
      // still is said under it (airStanding). The last reading of a sensor
      // that went quiet is called that for as long as nothing moved it.
      if (advice.co2_estimated && advice.co2_standing) {
        return advice.co2_last_reading
          ? ['CO2 was {value} ppm at the last reading.', { value: advice.co2 }]
          : ['CO2 was last estimated at {value} ppm.', { value: advice.co2 }];
      }
      return advice.co2_estimated
        ? ['CO2 is estimated at {value} ppm from how long the room is in use.', { value: advice.co2 }]
        : ['CO2 is {value} ppm.', { value: advice.co2 }];
    case 'humidity':
      return advice.humidity == null ? null : ['Humidity is {value}%.', { value: Math.round(advice.humidity) }];
    case 'mould': {
      // The risk is judged on the day average, so the sentence names that number.
      const surface = advice.surface_humidity_day ?? advice.surface_humidity;
      if (surface == null) return null;
      // A home followed for less than a day says how many hours it knows.
      const hours = advice.day_hours;
      return hours != null && hours < 24
        ? ['Over the past {hours} hours the estimated humidity near the coldest wall was about {value}%. If it stays that high, mould can grow.', { hours, value: Math.round(surface) }]
        : ['Over the past day the estimated humidity near the coldest wall was about {value}%. If it stays that high, mould can grow.', { value: Math.round(surface) }];
    }
    case 'cooling':
      if (advice.temperature == null) return null;
      if (advice.outdoor_temperature == null) {
        return ['It is {indoor} °C inside. The outdoor temperature is unknown.', { indoor: number(advice.temperature, 1) }];
      }
      return ['It is {indoor} °C inside and {outdoor} °C outside.', {
        indoor: number(advice.temperature, 1),
        outdoor: number(advice.outdoor_temperature, 1),
      }];
    default:
      return null;
  }
};

/**
 * How warm a room is that asks for another reason and cools down as well:
 * its airing has no time and ends on its temperature, so the card names it
 * next to the reason, as the message of the room does.
 */
export const airWarmToo = (advice: AirAdvice | null, number: AirNumber = plainNumber): AirPhrase | null =>
  advice && ADVISING.includes(advice.state) && advice.reason && advice.reason !== 'cooling' && advice.cool_to != null
    ? airReason({ ...advice, reason: 'cooling' }, number)
    : null;

/**
 * What opening a window does to the humidity of the room. A room without a
 * way to air it gets no line: there is no airing to speak of.
 */
export const airEffect = (advice: AirAdvice | null, route: AirRoute | null = null): AirPhrase | null => {
  // A wait, and a close or hold because the room is as dry as it gets, say
  // why in their headline already.
  if (!advice || !advice.effect || advice.state === 'wait' || route?.route_missing) return null;
  if (advice.state === 'close_window' && advice.close_reason === 'humid' || advice.airing?.humid) return null;
  if (advice.effect !== 'dries' && advice.outdoor_humidity_assumed) {
    // Not measured: the advice cannot promise either way.
    return ['Outdoor humidity is unknown, so it is not certain that airing dries this room.'];
  }
  if (advice.effect === 'moistens') return ['The outdoor air is more humid, so airing will not dry this room.'];
  if (advice.effect === 'neutral') return ['The outdoor air is about as humid as inside, so airing does not change the humidity.'];
  // The number is for this room's own time: a window shared with another
  // room stays open for a different time, so give none.
  const shared = airPlannedMinutes(advice) !== advice.minutes;
  if (advice.humidity_after == null || shared) return ['The outdoor air is drier, so airing dries this room.'];
  // Under way: the number would be for a whole new airing, so give none.
  if (advice.airing) return ['The outdoor air is drier, so this airing dries the room.'];
  const value = Math.round(advice.humidity_after);
  // Asked for: say what this airing does.
  if (ADVISING.includes(advice.state)) {
    return ['The outdoor air is drier: after this airing the humidity is about {value}% once the room is warm again.', { value }];
  }
  // Nothing is asked for: say what an airing would do.
  return advice.minutes && advice.minutes > 1
    ? ['The outdoor air is drier: an airing of about {minutes} minutes would bring the humidity to about {value}%.', { minutes: advice.minutes, value }]
    : ['The outdoor air is drier, so airing dries this room.'];
};

/**
 * Why a high mould risk asks for nothing: it follows the damp hours of the
 * past day, while the room is dry enough now.
 */
export const airMouldNote = (advice: AirAdvice | null): AirPhrase | null =>
  advice && advice.state === 'ok' && advice.mould_level === 'high'
    ? ['The mould risk comes from damp hours earlier, mostly of the past day. The room is dry enough now.']
    : null;

/**
 * On the card of a room with a window that other rooms are aired through,
 * also when only they ask: keep their doors open too, as the one request on
 * the phone says.
 */
export const airShared = (advice: AirAdvice | null, route: AirRoute | null, number: AirNumber = plainNumber): AirPhrase | null => {
  const rooms = advice?.shared?.rooms;
  // The rooms whose door to keep open too: aired through this room's window,
  // or for a room without a window, aired through the same window.
  if (!advice || !route || !(ADVISING.includes(advice.state) || windowAsked(advice, route)) || !rooms?.length) return null;
  const many = rooms.length > 1;
  if (advice.shared?.rooms_cool) {
    // Until when, in the words of the message of this request: the airing
    // has no time, and it is those rooms that tell when it is done.
    const cool = advice.shared.cool_to;
    if (cool != null) {
      const target = `${number(cool, Number.isInteger(cool) ? 0 : 1)}\u00a0°C`;
      return many
        ? ['Keep the doors to {rooms} open too, until it is down to {target} there.', { rooms, target }]
        : ['Keep the door to {rooms} open too, until it is down to {target} there.', { rooms, target }];
    }
    return many
      ? ['Keep the doors to {rooms} open too, so they cool down as well.', { rooms }]
      : ['Keep the door to {rooms} open too, so it cools down as well.', { rooms }];
  }
  return many
    ? ['Keep the doors to {rooms} open too, so they are aired as well.', { rooms }]
    : ['Keep the door to {rooms} open too, so it is aired as well.', { rooms }];
};

/** The states of a room that does not ask for air itself. */
const NOT_ASKING = ['ok', 'unknown', 'keep_closed', 'wait'];

/**
 * A room with a window that does not ask for air itself, while a request
 * needs its window for the rooms aired through it.
 */
const windowAsked = (advice: AirAdvice | null, route: AirRoute | null): boolean =>
  Boolean(advice && route?.has_window && !advice.airing
    && (NOT_ASKING.includes(advice.state) || pausedAlone(advice))
    && advice.shared?.rooms?.length && advice.shared.asked?.length);

/** It would ask itself, but its own reminders are paused: it does not ask in a request. */
const pausedAlone = (advice: AirAdvice): boolean =>
  ADVISING.includes(advice.state) && Boolean(advice.snoozed_until) && !advice.recommended;

/**
 * Its window is needed now. Only rooms that are not paused ask in a request,
 * so the request is on, also when this room itself was paused on its own.
 * A request paused as a whole asks nothing, and is not shared.
 */
export const airWindowIsNeeded = (advice: AirAdvice | null, route: AirRoute | null): boolean =>
  windowAsked(advice, route);

/** The headline of that room: open its window for the rooms behind it. */
export const airWindowNeeded = (advice: AirAdvice | null, route: AirRoute | null): AirPhrase | null => {
  if (!advice?.shared || !airWindowIsNeeded(advice, route)) return null;
  const { rooms, minutes } = advice.shared;
  const many = (route?.route_windows ?? 1) > 1;
  if (advice.shared.rooms_cool) {
    return [many ? 'Open the windows here to cool {rooms}, for as long as it stays cooler outside.' : 'Open the window here to cool {rooms}, for as long as it stays cooler outside.', { rooms }];
  }
  if (minutes == null) return [many ? 'Open the windows here to air {rooms}.' : 'Open the window here to air {rooms}.', { rooms }];
  if (minutes === 1) return [many ? 'Open the windows here for about 1 minute to air {rooms}.' : 'Open the window here for about 1 minute to air {rooms}.', { rooms }];
  return [many ? 'Open the windows here for about {minutes} minutes to air {rooms}.' : 'Open the window here for about {minutes} minutes to air {rooms}.', { rooms, minutes }];
};

/** What a room whose window is needed lacks to judge its own air, as its own headline says it. */
const airOwnTooFew = (advice: AirAdvice): AirPhrase => {
  if (airWaitsForSensor(advice)) {
    return ['Whether this room itself is in use is not known now, so its air is not judged.'];
  }
  if (advice.humidity != null && advice.temperature == null) {
    return ['This room itself reports its humidity but not its temperature, so its air is not judged.'];
  }
  // A number that its quiet CO2 sensor left is no reading of now: that
  // sensor is named under it (airDiagnosis).
  if (advice.temperature != null && advice.humidity == null && (advice.co2 == null || advice.co2_sensor_silent)) {
    return ['This room itself reports only its temperature, so its air is not judged.'];
  }
  return ['This room itself has too few measurements to judge its air.'];
};

/** What that room says about itself, under the headline. */
export const airWindowOwn = (advice: AirAdvice | null, route: AirRoute | null): AirPhrase | null => {
  if (!advice || !airWindowIsNeeded(advice, route)) return null;
  const many = (route?.route_windows ?? 1) > 1;
  switch (advice.state) {
    case 'ok':
      // Too little measured to judge its air: said so, not called fine.
      if (!advice.available) return airOwnTooFew(advice);
      // Judged on one of the two only: said so.
      return [FINE_OWN[airJudgedOn(advice)]];
    case 'air':
    case 'air_briefly':
      // Paused on its own: the request of the rooms behind it is on. Until
      // when, as the facts line of a paused card would say.
      return advice.snoozed_until
        ? ['This room needs fresh air too. Its own reminders are paused until {time}.', { time: advice.snoozed_until }]
        : ['This room needs fresh air too.'];
    case 'keep_closed':
      // Why, as its own headline would say: warmer outside, or cooler but
      // not by enough to help.
      if (advice.outdoor_temperature != null && advice.temperature != null && advice.outdoor_temperature <= advice.temperature) {
        return [many
          ? 'Afterwards, close the windows again: the outdoor air is not cool enough to help yet.'
          : 'Afterwards, close the window again: the outdoor air is not cool enough to help yet.'];
      }
      return [many ? 'Afterwards, close the windows again: it is warmer outside.' : 'Afterwards, close the window again: it is warmer outside.'];
    case 'wait':
      // Without the outdoor humidity it is a maybe, as in its own headline.
      if (advice.outdoor_humidity_assumed) {
        return [many
          ? 'Afterwards, close the windows again: the outdoor air may not dry this room now.'
          : 'Afterwards, close the window again: the outdoor air may not dry this room now.'];
      }
      return [many
        ? 'Afterwards, close the windows again: the outdoor air would not dry this room now.'
        : 'Afterwards, close the window again: the outdoor air would not dry this room now.'];
    default:
      return airTooFewReadings(advice) ? airOwnTooFew(advice) : ['This room itself has no readings right now.'];
  }
};

/** Kept short to keep the warmth in: of this room, or of another room at its window. */
const keptWarm = (maxDrop: number, number: AirNumber, room: string | null): AirPhrase => {
  const degrees = number(maxDrop, Number.isInteger(maxDrop) ? 0 : 1);
  if (room) {
    return maxDrop === 1
      ? ['Kept short so {room} does not cool down more than 1 degree.', { room }]
      : ['Kept short so {room} does not cool down more than {degrees} degrees.', { room, degrees }];
  }
  return maxDrop === 1
    ? ['Kept short so the room does not cool down more than 1 degree.']
    : ['Kept short so the room does not cool down more than {degrees} degrees.', { degrees }];
};

/** Why the advised time is shorter than a full air change. */
export const airLimit = (
  advice: AirAdvice | null,
  maxDrop: number,
  number: AirNumber = plainNumber,
): AirPhrase | null => {
  if (advice?.state === 'close_window' && advice.close_reason === 'brief') {
    // Closed at the end of a brief airing: why it was brief.
    const other = advice.close_from?.room_name;
    const brief = other ? advice.close_from?.brief : advice.airing?.brief;
    if (brief === 'dry' && other) return ['Kept short because the air in {room} is already dry.', { room: other }];
    if (brief === 'dry') return ['Kept short because the air is already dry.'];
    if (brief === 'hot') return ['Kept short because it is warmer outside.'];
    return ['Kept short because the outdoor air is more humid.'];
  }
  if (!advice || !ADVISING.includes(advice.state)) return null;
  const shared = advice.shared;
  if (shared && airPlannedMinutes(advice) !== advice.minutes) {
    // The one plan of a shared window sets the time. It is kept short only
    // when longer would cool a room at that window too far, named when that
    // is another room; kept open longer for a room behind it, it is not.
    return shared.cut && shared.limited_by === 'temperature' ? keptWarm(maxDrop, number, shared.limit_room) : null;
  }
  if (advice.limited_by === 'temperature') return keptWarm(maxDrop, number, null);
  if (advice.limited_by === 'dry_air') return ['Kept short because the air is already dry.'];
  if (advice.state === 'air_briefly') {
    if (advice.effect === 'moistens') return ['Kept short because the outdoor air is more humid.'];
    if (advice.outdoor_temperature != null && advice.temperature != null && advice.outdoor_temperature > advice.temperature) {
      return ['Kept short because it is warmer outside.'];
    }
  }
  return null;
};

/** The icon of the line that says why an airing is kept short. */
export const airLimitIcon = (limit: AirPhrase | null): string => {
  const key = limit?.[0] ?? '';
  if (key.includes('humid') || key.includes('already dry')) return 'mdi:water-percent';
  if (key.includes('warmer outside')) return 'mdi:thermometer-high';
  return 'mdi:thermometer-chevron-down';
};

/** How long ago or how far ahead a moment is. */
export const airMoment = (iso: string | null | undefined, now: number): AirPhrase | null => {
  if (!iso) return null;
  const moment = Date.parse(iso);
  if (!Number.isFinite(moment)) return null;
  const minutes = Math.round((moment - now) / 60000);
  const distance = Math.abs(minutes);
  if (distance < 1) return moment <= now ? ['just now'] : ['now'];
  if (distance < 60) {
    return minutes < 0 ? ['{count} min ago', { count: distance }] : ['in {count} min', { count: distance }];
  }
  const hours = Math.round(distance / 60);
  if (hours < 24) {
    if (minutes > 0) return [hours === 1 ? 'in {count} hour' : 'in {count} hours', { count: hours }];
    return [hours === 1 ? '{count} hour ago' : '{count} hours ago', { count: hours }];
  }
  const days = Math.round(hours / 24);
  if (minutes > 0) return [days === 1 ? 'in {count} day' : 'in {count} days', { count: days }];
  return [days === 1 ? '{count} day ago' : '{count} days ago', { count: days }];
};

type PathItem = {
  localName?: string;
  getAttribute?: (name: string) => string | null;
  hasAttribute?: (name: string) => boolean;
  opened?: unknown;
};

/**
 * Whether a key comes from an entity picker whose list is open, from the
 * event's composed path. From where the key was pressed out to the picker,
 * an open list says so with aria-expanded, or as an opened or open popup.
 * Elements outside the picker (an open room section) do not count.
 */
export const airPickerOpen = (path: readonly unknown[]): boolean => {
  const items = path as (PathItem | null | undefined)[];
  const at = items.findIndex(item => item?.localName === 'ha-entity-picker' || item?.localName === 'ha-generic-picker');
  if (at < 0) return false;
  return items.slice(0, at + 1).some(item => typeof item?.getAttribute === 'function' && (
    item.getAttribute('aria-expanded') === 'true'
    || Boolean(item.hasAttribute?.('opened'))
    || Boolean(item.hasAttribute?.('open'))
    || item.opened === true));
};

/**
 * The line under the progress bar of an airing. `settles` is for a card
 * without minutes whose airing is expected to end once nearly all of the
 * air is replaced: the line then says where the bar ends if the window
 * and who is in the room stay as they are, as nothing else on the card
 * does. It is what the readings predict, and says so: more people or a
 * window that is closed part of the way leave the air less fresh, and
 * the airing goes on. It names the state the card shows at that end.
 */
export const airReplacedLabel = (percent: number, unmeasured = false, from: string | null = null, changed = false, settles = false): AirPhrase => {
  // A sensor went quiet: the share is worked out from the time instead,
  // unless the CO2 sensor still measures it. A sensor that stopped or came
  // back during the airing (`changed`) is not compared with the start, but
  // that is no sensor gone quiet: the time is simply the basis then.
  if (unmeasured && from !== 'co2' && !changed) return ['About {percent}% of the air is replaced, estimated from the time because a sensor stopped reporting.', { percent }];
  // Without a CO2 reading to show it, the share comes from the time.
  if (from === 'time' || (unmeasured && from !== 'co2')) {
    return percent >= 95
      ? ['Nearly all of the air is replaced, estimated from how long the window has been open.']
      : ['About {percent}% of the air is replaced, estimated from how long the window has been open.', { percent }];
  }
  if (percent >= 95) return ['Nearly all of the air is replaced.'];
  return settles
    ? ['About {percent}% of the air is replaced. "Aired enough" follows at about 95% if the CO2 is low enough by then.', { percent }]
    : ['About {percent}% of the air is replaced.', { percent }];
};

/**
 * Split a sentence at the labels it quotes, so that each can be kept on
 * one line: a name such as "Aired enough" that breaks in two reads as two
 * things. A label is what stands between two straight quotes, with the
 * mark that follows it.
 */
export const airQuoted = (text: string): { text: string; label: boolean }[] =>
  text
    .split(/("[^"]+"[.,;:!?]?)/)
    .filter(Boolean)
    .map(part => ({ text: part, label: part.startsWith('"') }));

/**
 * Share of the air that an airing has replaced, as a whole percentage.
 * None for an airing to cool down: the temperature of the room ends it, so
 * a bar of replaced air would read as nearly done. It is shown again when
 * that temperature stopped reporting and the CO2 decides instead. None as
 * well once the card says that too little fresh air comes in, unless the
 * airing ends once nearly all of the air is replaced (`settles`): it then
 * ends on the share the bar shows. And none on a card whose sentence is
 * about other rooms, one that says to close for their air or counts down
 * to where the window closes for them: the bar is that of this room.
 */
export const airReplacedPercent = (advice: AirAdvice | null): number | null => {
  const airing = advice?.airing;
  const replaced = airing?.replaced;
  if (replaced == null || !Number.isFinite(replaced)) return null;
  if (airing?.cooling && !(airing.cool_unknown && !airing.outdoor_unknown)) return null;
  // Too little fresh air comes in with who is in the room: a bar that
  // goes on filling up under that sentence would say the opposite. Not
  // where the airing is done once nearly all of the air is replaced
  // (`settles`): there the bar is the only thing that says how far it is.
  if (airing?.unreachable && !airing.settles) return null;
  // The air here is fresh and the card says that of other rooms is not:
  // a full bar under their names would read as theirs.
  if (advice?.state === 'close_window' && airing?.unfinished_for?.length) return null;
  // The window stays open for other rooms and the card counts down to
  // where it closes for the warmth: that sentence names them and says
  // nothing of this room, so a bar under it would read as theirs too.
  if (airing?.waiting_for?.length && airing.closes_first && airing.remaining_minutes) return null;
  return Math.max(0, Math.min(100, Math.round(replaced * 100)));
};
