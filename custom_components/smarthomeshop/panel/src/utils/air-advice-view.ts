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
  replaced: number | null;
  cooled: number | null;
  /** A reading the airing is judged by stopped coming: it ends on time alone. */
  unmeasured?: boolean;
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
  limited_by: string | null;
  surface_humidity: number | null;
  mould_level: 'low' | 'raised' | 'high' | null;
  humidity_after: number | null;
  available: boolean;
  temperature: number | null;
  humidity: number | null;
  co2: number | null;
  co2_estimated: boolean;
  outdoor_temperature: number | null;
  /** True or false from a window contact, null when none reports. */
  window_open?: boolean | null;
  airing: AirAiring | null;
  close_reason: 'cooled' | 'long' | 'heat' | 'limit' | null;
  last_aired: string | null;
  next_airing: string | null;
  airings_today: number;
  minutes_today: number;
  snoozed_until: string | null;
  learned: boolean;
  model?: { exchange_samples?: number };
}

export interface AirRoute {
  has_window: boolean;
  via_names: string[];
  /** No window of its own and no room to air it through. */
  route_missing?: boolean;
  /** Windows the advised time counts on: more than one means open them all. */
  route_windows?: number;
  /** Doors between the room and the window it is aired through. */
  route_doors?: number;
}

export type AirTone = 'good' | 'warn' | 'urgent' | 'info' | 'active' | 'muted';
export type AirPhrase = [source: string, variables?: Record<string, string | number>];

const ADVISING = ['air', 'air_briefly'];
const EXPLAINED = [...ADVISING, 'wait', 'keep_closed'];

/** Tell whether the advice of a room is paused right now. */
export const airSnoozed = (advice: AirAdvice, now: number): boolean => {
  if (!advice.snoozed_until || !ADVISING.includes(advice.state)) return false;
  const until = Date.parse(advice.snoozed_until);
  return Number.isFinite(until) && until > now;
};

/**
 * One label and one colour per state, the same on every screen: the Live
 * Home notes use the same tones.
 */
export const airBadge = (advice: AirAdvice | null, now: number): { label: string; tone: AirTone } => {
  if (!advice || !advice.available && !advice.airing) return { label: 'No measurements', tone: 'muted' };
  if (airSnoozed(advice, now)) return { label: 'Paused', tone: 'muted' };
  switch (advice.state) {
    case 'air':
      return { label: 'Air now', tone: 'urgent' };
    case 'air_briefly':
      return { label: 'Air briefly', tone: 'warn' };
    case 'wait':
      return { label: 'Wait before airing', tone: 'info' };
    case 'keep_closed':
      return { label: 'Keep windows closed', tone: 'info' };
    case 'airing':
      return { label: 'Airing', tone: 'active' };
    case 'aired_enough':
      return { label: 'Aired enough', tone: 'good' };
    case 'close_window':
      // Closing at the planned limit is routine; a room that cools down is not.
      return advice.close_reason === 'limit'
        ? { label: 'Time to close', tone: 'warn' }
        : { label: 'Close the window', tone: 'urgent' };
    case 'ok':
      return { label: 'Air is fine', tone: 'good' };
    default:
      return { label: 'No measurements', tone: 'muted' };
  }
};

const joinNames = (names: string[]): string => names.join(', ');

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
  cooled: {
    one: ['The room is cooling down. Close the window.', 'The room is cooling down. Close the window in {rooms}.'],
    many: ['The room is cooling down. Close the windows.', 'The room is cooling down. Close the windows in {rooms}.'],
  },
  heat: {
    one: ['It is getting warmer outside. Close the window.', 'It is getting warmer outside. Close the window in {rooms}.'],
    many: ['It is getting warmer outside. Close the windows.', 'It is getting warmer outside. Close the windows in {rooms}.'],
  },
  limit: {
    one: ['Close the window now so the room stays warm. Air again a little later.', 'Close the window in {rooms} now so the room stays warm. Air again a little later.'],
    many: ['Close the windows now so the room stays warm. Air again a little later.', 'Close the windows in {rooms} now so the room stays warm. Air again a little later.'],
  },
  long: {
    one: ['The window has been open long enough. Close it.', 'The window in {rooms} has been open long enough. Close it.'],
    many: ['The windows have been open long enough. Close them.', 'The windows in {rooms} have been open long enough. Close them.'],
  },
};

const closing = (key: string, windows: 'one' | 'many', via: string): AirPhrase => {
  const [own, through] = CLOSE[key][windows];
  return via ? [through, { rooms: via }] : [own];
};

/** What an airing in progress has done so far. */
const airingHeadline = (airing: AirAiring): AirPhrase => {
  const elapsed = Math.round(airing.elapsed_minutes);
  const planned = airing.planned_minutes;
  if (airing.extended) {
    const remaining = airing.remaining_minutes;
    if (!remaining) return ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open a little longer.', { elapsed }];
    return remaining === 1
      ? ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open about 1 more minute.', { elapsed }]
      : ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open about {remaining} more minutes.', { elapsed, remaining }];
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
 * The one sentence that says what to do. `admin` is false for somebody who
 * cannot open the settings, who is then pointed to somebody who can.
 */
export const airHeadline = (advice: AirAdvice | null, route: AirRoute | null, admin = true): AirPhrase => {
  if (!advice || !advice.available && !advice.airing) {
    return ['No measurements from this room. Check that a sensor with CO2 or humidity is linked to it and online.'];
  }
  const via = route && !route.has_window && route.via_names.length ? joinNames(route.via_names) : '';
  // The advised time counts on every window that opens, so ask for all of them.
  const windows = (route?.route_windows ?? 1) > 1 ? 'many' : 'one';
  const doors = route && (route.via_names.length > 1 || (route.route_doors ?? 1) > 1) ? 'many' : 'one';
  switch (advice.state) {
    case 'air':
    case 'air_briefly':
      if (route?.route_missing) {
        return admin
          ? ['This room needs fresh air but has no window. Leave its door open, or choose in the settings which room it is aired through.']
          : ['This room needs fresh air but has no window. Leave its door open, or ask an administrator to choose which room it is aired through.'];
      }
      if (advice.minutes == null) {
        return via
          ? ['Open a window in {rooms} and keep the door open to let cooler air in.', { rooms: via }]
          : ['Open the windows to let cooler air in.'];
      }
      if (advice.minutes === 1) {
        if (via) return [OPEN_VIA_ONE[`${windows},${doors}`], { rooms: via }];
        return windows === 'many' ? ['Open the windows for about 1 minute.'] : ['Open a window for about 1 minute.'];
      }
      if (via) return [OPEN_VIA[`${windows},${doors}`], { rooms: via, minutes: advice.minutes }];
      return windows === 'many'
        ? ['Open the windows for about {minutes} minutes.', { minutes: advice.minutes }]
        : ['Open a window for about {minutes} minutes.', { minutes: advice.minutes }];
    case 'wait':
      return ['Airing does not dry this room right now. Heating it a little or a dehumidifier helps more.'];
    case 'keep_closed':
      return advice.outdoor_temperature != null && advice.temperature != null && advice.outdoor_temperature <= advice.temperature
        ? ['Keep the windows closed: the outdoor air is not cool enough to help yet.']
        : ['Keep the windows closed while it is warmer outside.'];
    case 'airing':
      return advice.airing ? airingHeadline(advice.airing) : ['The window is open.'];
    case 'aired_enough':
      return closing(advice.airing?.unmeasured ? 'unmeasured' : 'enough', windows, via);
    case 'close_window':
      return closing(advice.close_reason && advice.close_reason in CLOSE ? advice.close_reason : 'long', windows, via);
    case 'ok':
      return ['No need to air right now.'];
    default:
      return ['No measurements from this room. Check that a sensor with CO2 or humidity is linked to it and online.'];
  }
};

export type AirNumber = (value: number, digits: number) => string;

const plainNumber: AirNumber = (value, digits) => value.toFixed(digits);

/** Why the room asks for fresh air, or why airing has to wait. */
export const airReason = (advice: AirAdvice | null, number: AirNumber = plainNumber): AirPhrase | null => {
  if (!advice || !advice.reason || !EXPLAINED.includes(advice.state)) return null;
  switch (advice.reason) {
    case 'co2':
      if (advice.co2 == null) return null;
      return advice.co2_estimated
        ? ['CO2 is estimated at {value} ppm from how long the room is in use.', { value: advice.co2 }]
        : ['CO2 is {value} ppm.', { value: advice.co2 }];
    case 'humidity':
      return advice.humidity == null ? null : ['Humidity is {value}%.', { value: Math.round(advice.humidity) }];
    case 'mould':
      return advice.surface_humidity == null
        ? null
        : ['Humidity at the coldest wall is probably about {value}%. If it stays that high, mould can grow.', { value: Math.round(advice.surface_humidity) }];
    case 'cooling':
      if (advice.temperature == null || advice.outdoor_temperature == null) return null;
      return ['It is {indoor} °C inside and {outdoor} °C outside.', {
        indoor: number(advice.temperature, 1),
        outdoor: number(advice.outdoor_temperature, 1),
      }];
    default:
      return null;
  }
};

/**
 * What opening a window does to the humidity of the room. A room without a
 * way to air it gets no number: there is no airing to put it on.
 */
export const airEffect = (advice: AirAdvice | null, route: AirRoute | null = null): AirPhrase | null => {
  if (!advice || !advice.effect) return null;
  if (advice.effect === 'moistens') return ['The outdoor air is more humid, so airing will not dry this room.'];
  if (advice.effect === 'neutral') return ['The outdoor air is about as humid as inside, so airing does not change the humidity.'];
  return advice.humidity_after == null || route?.route_missing
    ? ['The outdoor air is drier, so airing dries this room.']
    : ['The outdoor air is drier: after this airing the humidity is about {value}% once the room is warm again.', { value: Math.round(advice.humidity_after) }];
};

/** Why the advised time is shorter than a full air change. */
export const airLimit = (
  advice: AirAdvice | null,
  maxDrop: number,
  number: AirNumber = plainNumber,
): AirPhrase | null => {
  if (!advice || !ADVISING.includes(advice.state)) return null;
  if (advice.limited_by === 'temperature') {
    if (maxDrop === 1) return ['Kept short so the room does not cool down more than 1 degree.'];
    return ['Kept short so the room does not cool down more than {degrees} degrees.', {
      degrees: number(maxDrop, Number.isInteger(maxDrop) ? 0 : 1),
    }];
  }
  if (advice.limited_by === 'dry_air') return ['Kept short because the air is already dry.'];
  return null;
};

/** How long ago or how far ahead a moment is. */
export const airMoment = (iso: string | null | undefined, now: number): AirPhrase | null => {
  if (!iso) return null;
  const moment = Date.parse(iso);
  if (!Number.isFinite(moment)) return null;
  const minutes = Math.round((moment - now) / 60000);
  const distance = Math.abs(minutes);
  if (distance < 1) return ['now'];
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

/** The line under the progress bar of an airing. */
export const airReplacedLabel = (percent: number): AirPhrase =>
  percent >= 95 ? ['Nearly all of the air is replaced.'] : ['About {percent}% of the air is replaced.', { percent }];

/** Share of the air that an airing has replaced, as a whole percentage. */
export const airReplacedPercent = (advice: AirAdvice | null): number | null => {
  const replaced = advice?.airing?.replaced;
  if (replaced == null || !Number.isFinite(replaced)) return null;
  return Math.max(0, Math.min(100, Math.round(replaced * 100)));
};
