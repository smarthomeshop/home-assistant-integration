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

export const airBadge = (advice: AirAdvice | null, now: number): { label: string; tone: AirTone } => {
  if (!advice || !advice.available && !advice.airing) return { label: 'No measurements', tone: 'muted' };
  if (airSnoozed(advice, now)) return { label: 'Paused', tone: 'muted' };
  switch (advice.state) {
    case 'air':
      return { label: 'Air now', tone: advice.need >= 85 ? 'urgent' : 'warn' };
    case 'air_briefly':
      return { label: 'Air briefly', tone: 'warn' };
    case 'wait':
      return { label: 'Wait with airing', tone: 'info' };
    case 'keep_closed':
      return { label: 'Keep closed', tone: 'info' };
    case 'airing':
      return { label: 'Airing', tone: 'active' };
    case 'aired_enough':
      return { label: 'Aired enough', tone: 'good' };
    case 'close_window':
      return { label: 'Close the window', tone: advice.close_reason === 'limit' ? 'warn' : 'urgent' };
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

/** The one sentence that says what to do. */
export const airHeadline = (advice: AirAdvice | null, route: AirRoute | null): AirPhrase => {
  if (!advice) return ['Waiting for measurements from this room.'];
  const via = route && !route.has_window && route.via_names.length ? joinNames(route.via_names) : '';
  // The advised time counts on every window that opens, so ask for all of them.
  const windows = (route?.route_windows ?? 1) > 1 ? 'many' : 'one';
  const doors = route && (route.via_names.length > 1 || (route.route_doors ?? 1) > 1) ? 'many' : 'one';
  switch (advice.state) {
    case 'air':
    case 'air_briefly':
      if (route?.route_missing) {
        return ['This room needs fresh air but has no window. Leave its door open, or choose in the settings which room it is aired through.'];
      }
      if (advice.minutes == null) {
        return via
          ? ['Open a window in {rooms} and keep the door open to let cooler air in.', { rooms: via }]
          : ['Open the windows to let cooler air in.'];
      }
      if (via) return [OPEN_VIA[`${windows},${doors}`], { rooms: via, minutes: advice.minutes }];
      return windows === 'many'
        ? ['Open the windows for about {minutes} minutes.', { minutes: advice.minutes }]
        : ['Open a window for about {minutes} minutes.', { minutes: advice.minutes }];
    case 'wait':
      return ['Airing does not help right now.'];
    case 'keep_closed':
      return advice.outdoor_temperature != null && advice.temperature != null && advice.outdoor_temperature <= advice.temperature
        ? ['Keep the windows closed: the outdoor air is not cool enough to help yet.']
        : ['Keep the windows closed while it is warmer outside.'];
    case 'airing': {
      const airing = advice.airing;
      if (!airing) return ['The window is open.'];
      const elapsed = Math.round(airing.elapsed_minutes);
      if (airing.extended) {
        return airing.remaining_minutes
          ? ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open about {remaining} more minutes.', { elapsed, remaining: airing.remaining_minutes }]
          : ['Window open for {elapsed} minutes. The air is not fresh yet: keep it open a little longer.', { elapsed }];
      }
      return airing.planned_minutes
        ? ['Window open for {elapsed} of about {planned} minutes.', { elapsed, planned: airing.planned_minutes }]
        : ['Window open for {elapsed} minutes.', { elapsed }];
    }
    case 'aired_enough':
      return ['The air is refreshed. You can close the window.'];
    case 'close_window':
      if (advice.close_reason === 'cooled') return ['The room is cooling down. Close the window.'];
      if (advice.close_reason === 'heat') return ['It is getting warmer outside. Close the window.'];
      if (advice.close_reason === 'limit') return ['Close the window now so the room stays warm. Air again a little later.'];
      return ['The window has been open long enough. Close it.'];
    case 'ok':
      return ['No need to air right now.'];
    default:
      return ['Waiting for measurements from this room.'];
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

/** What opening a window does to the humidity of the room. */
export const airEffect = (advice: AirAdvice | null): AirPhrase | null => {
  if (!advice || !advice.effect) return null;
  if (advice.effect === 'moistens') return ['The outdoor air is more humid, so airing will not dry this room.'];
  if (advice.effect === 'neutral') return ['The outdoor air is about as humid as inside, so airing does not change the humidity.'];
  return advice.humidity_after == null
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
    if (minutes > 0) return ['in {count} h', { count: hours }];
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
