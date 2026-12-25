/** Turns the plan of the battery planner into what the battery card shows. */

export interface PlanPeriod {
  start: string;
  end: string;
  action: string;
  power_w?: number;
  target_soc?: number;
  consumer_price?: number;
  feed_in_price?: number;
  kind?: string;
}

export interface PlanStep {
  action: string;
  start: string;
  end: string;
  soc?: number;
}

export interface JournalLine {
  kind?: string;
  status?: string;
  action?: string;
  target_power_w?: number | null;
  reason?: string;
}

const HOUR = 3_600_000;
const time = (value: string): number => new Date(value).getTime();
const price = (period: PlanPeriod): number => Number(period.consumer_price) || 0;

/** The periods that are not over yet, up to a day ahead. */
export const comingPeriods = (timeline: unknown, now: number, hours = 24): PlanPeriod[] =>
  (Array.isArray(timeline) ? timeline as PlanPeriod[] : [])
    .filter(period => time(period.end) > now && time(period.start) <= now + (hours - 1) * HOUR);

/** The same thing hour after hour is one step for the reader. */
export const planSteps = (periods: PlanPeriod[]): PlanStep[] => {
  const steps: PlanStep[] = [];
  for (const { action, start, end, target_soc: soc } of periods) {
    const last = steps[steps.length - 1];
    if (last?.action === action) Object.assign(last, { end, soc });
    else steps.push({ action, start, end, soc });
  }
  return steps;
};

/** Prices that hardly differ are one price, like on a fixed contract. */
export const priceRange = (periods: PlanPeriod[]): { low: number; high: number; flat: boolean } => {
  const prices = periods.map(price);
  const low = Math.min(...prices);
  const high = Math.max(...prices);
  return { low, high, flat: !periods.length || high - low < 0.005 };
};

/** Bar heights in percent. The lowest price keeps a bar, also below zero. */
export const barHeights = (periods: PlanPeriod[]): number[] => {
  const { low, high, flat } = priceRange(periods);
  return periods.map(period => flat ? 60 : Math.round(20 + 80 * (price(period) - low) / (high - low)));
};

/** The dearest moment later on in which the battery really supplies. */
export const bestUse = (periods: PlanPeriod[]): PlanPeriod | undefined =>
  periods.slice(1)
    .filter(period => Number(period.power_w) < -50)
    .reduce<PlanPeriod | undefined>((best, period) => !best || price(period) > price(best) ? period : best, undefined);

/** The power of a line in the logbook. Only charging and supplying have one. */
export const journalPower = ({ action, target_power_w: power }: JournalLine): number =>
  action === 'charge' || action === 'discharge' ? Math.abs(Math.round(Number(power) || 0)) : 0;

/** Newest first, without the lines that only repeat what already stood there. */
export const journalChanges = <T extends JournalLine>(newestFirst: T[]): T[] => {
  const last = new Map<string | undefined, T>();
  return [...newestFirst].reverse().filter(line => {
    const before = last.get(line.kind);
    const power = journalPower(line);
    const same = before && before.status === line.status && before.action === line.action && before.reason === line.reason
      // The power moves along a little all day long.
      && Math.abs(power - journalPower(before)) <= Math.max(100, power * 0.1);
    if (!same) last.set(line.kind, line);
    return !same;
  }).reverse();
};

/** From when on the prices are only expected. */
export const expectedFrom = (periods: PlanPeriod[]): string | undefined =>
  periods.find(period => period.kind === 'predicted')?.start;
