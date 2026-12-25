import { LitElement, html, css, nothing, type PropertyValues, type TemplateResult } from 'lit';
import { property, state } from 'lit/decorators.js';
import type { HomeAssistant } from '../types';
import { barHeights, bestUse, comingPeriods, expectedFrom, journalChanges, journalPower, planSteps, priceRange, type PlanPeriod } from '../utils/battery-plan';
import { panelText } from '../utils/panel-translations';

type ControlKind = 'switch' | 'number' | 'select';
type ExecutionMode = 'advice' | 'shadow' | 'automatic';

interface BatteryConfig {
  enabled?: boolean;
  automatic_control?: boolean;
  execution_mode?: ExecutionMode;
  control_kind?: ControlKind;
  control_entity?: string;
  control_invert?: boolean;
  charge_power?: number;
  max_discharge_power?: number;
  off_min?: number;
  charge_option?: string;
  idle_option?: string;
  discharge_option?: string;
  self_use_option?: string;
  follow_house?: boolean;
  allow_grid_discharge?: boolean;
  soc_sensor?: string;
  target_soc?: number;
  reserve_soc?: number;
  charge_hours?: number;
  capacity_kwh?: number;
  pv_forecast_sensor?: string;
  load_forecast_sensor?: string;
  charge_efficiency?: number;
  discharge_efficiency?: number;
  cycle_cost?: number;
  assumed_load_power?: number;
  grid_import_limit?: number;
  grid_export_limit?: number;
  minimum_confidence?: number;
  planning_hours?: number;
  grid_guard_enabled?: boolean;
  grid_power_sensor?: string;
  grid_safety_margin?: number;
  grid_data_max_age?: number;
  capacity_tariff_enabled?: boolean;
  capacity_tariff_top_n?: number;
  capacity_tariff_steps?: number[];
  capacity_tariff_target_kw?: number;
  learning_enabled?: boolean;
  learning_use_for_planning?: boolean;
}

interface BatteryPlan {
  status?: string;
  recommendation?: string;
  original_recommendation?: string;
  target_power_w?: number;
  forecast_hours?: number;
  expected_savings?: number;
  confidence?: number;
  reason?: string;
  timeline?: Array<Record<string, unknown>>;
  execution_mode?: ExecutionMode;
  requested_power_w?: number;
  guard_status?: string;
  guard?: Record<string, any>;
  capacity_limit_w?: number;
  capacity_tariff?: Record<string, any>;
  learning_summary?: string;
  learning?: Record<string, any>;
  load_source?: string;
  history_issue?: string | null;
  seen_charge_power?: number | null;
  available_actions?: string[];
  solar_source?: 'sensor' | 'account' | 'none';
  solar_sensor_issue?: 'no_hours' | 'no_tomorrow' | null;
  fuse_unknown?: boolean;
}

interface BatteryFollow {
  active?: boolean;
  status?: string;
  steering?: boolean;
  power_w?: number | null;
  paused_for_car?: boolean;
}

interface PlanResponse {
  plan: BatteryPlan;
  follow?: BatteryFollow;
  sensor_finding?: 'unsure' | 'sensor' | 'battery' | null;
  main_fuse?: { amps?: number; phases?: number | null };
}

// What a live state of the following battery means for the user.
const LIVE_NOTES: Record<string, string> = {
  checking: 'A short check: does plus make your battery charge and minus make it supply? It rests for about a minute, a few times after every start of Home Assistant. Until this is sure, it does no more than 1000 W.',
  unverified: 'It still has to be checked that plus makes your battery charge and minus makes it supply. Until then it does no more than 1000 W. This needs about a quarter of an hour in which your house is quiet. You do not have to do anything.',
  meter_unavailable: 'Your P1 meter gives no reading now, so your battery rests. It goes on by itself as soon as the meter measures again. Does this take more than a few minutes? Then check whether your P1 meter has power and wifi.',
  fuse_unavailable: 'Your main fuse cannot be watched now, so the battery stores no solar energy for a moment.',
  battery_unavailable: 'Your battery does not answer now. It goes on by itself as soon as the battery is back. Does this stay? Then check in Home Assistant whether your battery is still connected.',
  failed: 'Your battery did not accept the last command. It is tried again by itself. Does this stay? Then check in Home Assistant whether your battery is still connected.',
  reversed: 'Your battery seems to do the opposite of what is asked, so it is kept at 0 W.',
  opposite: 'Choose the right switch or the right modes under Settings, step 3, and press Save. Then your battery does everything the plan wants again.',
  recheck: 'Plus and minus of your battery are checked again as soon as it may follow your house. Until then your battery rests. You do not have to do anything.',
  charge_unknown: 'The level of your battery is unknown now, so it only stores solar energy that is left over. Does this stay? Then check the sensor with the battery level on the Sources tab.',
  paused_for_reserve: 'Your battery is down to the part you always want to keep. It rests until there is solar energy left over.',
};
// Faults that stay until somebody solves them.
const SELF_MADE = ['reversed', 'opposite'];
// Charging without a watch over the main fuse is a choice of the user.
const FUSE_UNKNOWN = 'Your P1 meter does not tell how busy your main fuse is. So your battery does not charge from the grid, and the plan does not count on it.';
const FUSE_ADVICE = 'Your P1 meter does not tell how busy your main fuse is. So the plan does not count on charging from the grid.';
const FUSE_CHOICE = 'You can allow it by turning off Check your grid connection live under Settings, More settings. But then nothing watches your main fuse.';
const FUSE_TARIFF_CHOICE = 'You can allow it by turning off both Check your grid connection live and Stay below a tariff tier under Settings, More settings. But then nothing watches your main fuse.';
// What the P1 meter found out about a battery and a sensor that disagree.
const SENSOR_NOTES: Record<string, string> = {
  unsure: 'Your battery and its power sensor contradict each other: one says charging, the other supplying. Your P1 meter finds out by itself which one is right. You only have to do something when this stays for more than a day. Then look in the app of your battery whether it does what the plan wants. Does it? Then turn on Read the sensor the other way around on the Sources tab. Does it do the opposite? Then check under Settings, step 3, how your battery is controlled.',
  unsure_alone: 'Your battery and its power sensor contradict each other: one says charging, the other supplying. Look in the app of your battery whether it does what the plan wants. Does it? Then turn on Read the sensor the other way around on the Sources tab. Does it do the opposite? Then check under Settings, step 3, how your battery is controlled.',
  sensor: 'The power sensor of your battery counts the other way around: it says supplying while your battery charges. Because of that the plan cannot learn how much your house uses.',
};
const UNIT_NOTE = 'This number is not in W or kW, so your battery cannot follow your house with it. It can only charge or supply at full power, or rest.';
const UNIT_NO_SALE_NOTE = 'Because selling is off, it hardly does anything: it only supplies when your house uses that full power.';
// Nothing is wrong in these states, so they get no warning sign.
const QUIET_NOTES = new Set(['checking', 'unverified', 'recheck', 'paused_for_reserve']);
// In these states the plan is not carried out, whatever it wants.
const FAULT_TITLES: Record<string, string> = {
  opposite: 'Your battery is not set up right',
  reversed: 'Your battery stands still',
  recheck: 'Your battery stands still',
  meter_unavailable: 'Your battery rests for a moment',
  battery_unavailable: 'Your battery does not answer',
  failed: 'Your battery did not take the last command',
};

// With these the battery stands still at 0 W.
const AT_REST = ['reversed', 'recheck', 'meter_unavailable'];

interface EnergyJournalEntry {
  id?: string;
  timestamp?: string;
  kind?: string;
  mode?: string;
  status?: string;
  action?: string;
  target_power_w?: number;
  actual_power_w?: number;
  reason?: string;
}
// What a line in the logbook is about: the plan, a command or the check of it.
const LOG_LABELS: Record<string, string> = {
  'execution.sent': 'Sent to your battery',
  'execution.would_apply': 'Would be sent',
  'execution.advice_only': 'Asked for, but not sent',
  'execution.failed': 'Did not work',
  'execution.unavailable': 'Stopped',
  'verification.following': 'Checked: correct',
  'verification.not_following': 'Checked: not correct',
  'verification.unavailable': 'Could not be checked',
};

const ACTION_TITLES: Record<string, string> = {
  self_use: 'Follow your house',
  store_solar: 'Only store solar energy',
  hold: 'Rest',
  charge: 'Charge from the grid',
  discharge: 'Supply at a fixed power',
};
// Every action in the plan has its own colour, icon and short explanation.
const ACTIONS: Record<string, { icon: string; help: string }> = {
  charge: { icon: 'mdi:battery-arrow-up-outline', help: 'Fills the battery with cheap electricity.' },
  self_use: { icon: 'mdi:home-battery-outline', help: 'Stores solar energy you have left and supplies your house.' },
  store_solar: { icon: 'mdi:solar-power-variant-outline', help: 'Stores solar energy you have left. Your house uses the grid, so the battery stays full for later.' },
  hold: { icon: 'mdi:battery-outline', help: 'Does nothing and keeps its energy.' },
  discharge: { icon: 'mdi:battery-arrow-down-outline', help: 'Supplies at a fixed power. What your house does not use goes to the grid.' },
};
// What each way of working means, in the order in which people try them.
const MODES: Array<{ id: ExecutionMode; icon: string; title: string; help: string; strip: string }> = [
  { id: 'advice', icon: 'mdi:eye-outline', title: 'Advice only', help: 'You see what is best. Your battery is not touched.', strip: 'You only get advice. Your battery is not controlled.' },
  { id: 'shadow', icon: 'mdi:clipboard-text-clock-outline', title: 'Practice run', help: 'The logbook also keeps every command that would be sent. Your battery is not touched.', strip: 'This is a practice run. The logbook shows what would be sent, but your battery is not controlled.' },
  { id: 'automatic', icon: 'mdi:auto-mode', title: 'Automatic', help: 'Your battery is controlled for you, day and night. Every command is first checked against your P1 meter.', strip: 'Your battery is controlled automatically.' },
];
// The ways in which batteries can be controlled from Home Assistant.
const CONTROLS: Array<{ id: ControlKind; icon: string; title: string; help: string; pick: string }> = [
  { id: 'select', icon: 'mdi:format-list-bulleted', title: 'A list of modes', help: 'For example Self-use, Charge and Standby. The easiest way, if your battery has it.', pick: 'Which list of modes?' },
  { id: 'number', icon: 'mdi:tune-vertical', title: 'A power you can set', help: 'One number: plus makes the battery charge, minus makes it supply.', pick: 'Which number?' },
  { id: 'switch', icon: 'mdi:toggle-switch-outline', title: 'A charge switch', help: 'It only turns charging from the grid on and off.', pick: 'Which switch?' },
];
// What batteries call their modes. A guess is only filled in, the user decides.
const MODE_NAMES: Array<[keyof BatteryConfig, RegExp]> = [
  ['charge_option', /(^|[^\p{L}])(charg(e|er|ing)|(op)?laden|carga|cargar)(?!\p{L})/iu],
  ['idle_option', /stand.?by|\bidle\b|\bhold\b|\brust\b|\bstop\b|bereitschaft|veille|reposo/i],
  ['discharge_option', /dis.?charg|ontla|entlad|d[ée]charg|descarg/i],
];
// Names batteries use for the mode in which they follow the house themselves.
const SELF_USE_NAME = /self.?(use|consum)|auto.?cons[uo]m|eigen.?(verbr|gebr)|zelf.?(verbr|gebr|cons)|zero.?(export|feed|grid|meter)|nul.?op/i;
// The numbers of the settings, as people fill them in. One without a fallback
// has to be filled in; the others are used when a field is left empty.
interface NumberField {
  label: string;
  min: number;
  max: number;
  step: number;
  fallback?: number;
  example?: number;
  help?: string;
  percent?: boolean;
}
const NUMBERS = {
  capacity_kwh: { label: 'How much fits in it? (kWh)', min: 0.5, max: 500, step: 0.1, example: 10, help: 'You find this in the app or the manual of your battery, as usable capacity.' },
  charge_power: { label: 'How fast does it charge? (W)', min: 100, max: 100000, step: 100, example: 3000, help: 'Fill in what your battery really takes. Your main fuse is checked against it.' },
  max_discharge_power: { label: 'How fast does it supply? (W)', min: 100, max: 100000, step: 100, example: 3000, help: 'You find both powers in the manual or the app of your battery.' },
  reserve_soc: { label: 'Always keep in the battery (%)', min: 0, max: 90, step: 1, fallback: 15, help: 'The plan never goes below this.' },
  target_soc: { label: 'Charge from the grid up to (%)', min: 10, max: 100, step: 1, fallback: 90, help: 'Your own solar energy may always fill the battery completely.' },
  grid_import_limit: { label: 'Take at most from the grid (W)', min: 0, max: 100000, step: 100, fallback: 0, help: '0 means no extra limit.' },
  grid_export_limit: { label: 'Send at most to the grid (W)', min: 0, max: 100000, step: 100, fallback: 0, help: '0 means no extra limit.' },
  grid_safety_margin: { label: 'Keep this much room free (W)', min: 0, max: 10000, step: 50, fallback: 250 },
  grid_data_max_age: { label: 'Oldest reading that still counts (seconds)', min: 15, max: 600, step: 5, fallback: 90, help: 'With an older reading the battery waits. While it follows your house, 45 seconds is always the maximum.' },
  capacity_tariff_top_n: { label: 'Highest hours that count', min: 1, max: 5, step: 1, fallback: 3 },
  capacity_tariff_target_kw: { label: 'Tier to stay below (kW)', min: 0.1, max: 250, step: 0.1, fallback: 5 },
  assumed_load_power: { label: 'Use of your house until that is known (W)', min: 0, max: 50000, step: 50, fallback: 0, help: 'Leave this at 0 to start with an average home.' },
  charge_efficiency: { label: 'Efficiency when charging (%)', min: 50, max: 100, step: 1, fallback: 95, help: '95 means that 5% is lost.', percent: true },
  discharge_efficiency: { label: 'Efficiency when supplying (%)', min: 50, max: 100, step: 1, fallback: 95, help: '95 means that 5% is lost.', percent: true },
  cycle_cost: { label: 'Wear of the battery (€ per kWh)', min: 0, max: 1, step: 0.005, fallback: 0.03, help: 'Small price differences are then not worth the wear.' },
  minimum_confidence: { label: 'How sure prices must be to buy or sell (%)', min: 0, max: 100, step: 5, fallback: 55, help: 'Below this, the battery only follows your house or rests.', percent: true },
  planning_hours: { label: 'Look ahead (hours)', min: 6, max: 48, step: 1, fallback: 36 },
} satisfies Partial<Record<keyof BatteryConfig, NumberField>>;
type NumberKey = keyof typeof NUMBERS;
const dom = (entityId: string): string => entityId.split('.')[0];
const BATT_ID = 'shs_batt';
const LEGACY_IDS = ['shs_batt_charge', 'shs_batt_discharge'];
const round = (value: number): number => Math.round(value * 1000) / 1000;
const numOr = (value: unknown, fallback: number): number =>
  typeof value === 'number' && Number.isFinite(value) ? value : fallback;

function plannerAutomation(alias: string) {
  return {
    alias,
    description: 'Created with the SmartHomeShop.io battery planner',
    mode: 'restart',
    trigger: [
      { platform: 'time_pattern', minutes: '/5' },
      { platform: 'homeassistant', event: 'start' },
    ],
    condition: [],
    action: [{ service: 'smarthomeshop.apply_battery_recommendation' }],
  };
}

export class EnergyBattery extends LitElement {
  @property({ attribute: false }) public hass!: HomeAssistant;
  @property() public deviceName = '';

  @state() private _pricesOk = false;
  @state() private _accountStatus = 'unconfigured';
  @state() private _loaded = false;
  @state() private _cfg: BatteryConfig = {};
  @state() private _plan: BatteryPlan = {};
  @state() private _follow: BatteryFollow = {};
  @state() private _modal = false;
  @state() private _busy = false;
  @state() private _error = '';
  @state() private _form: BatteryConfig = {};
  @state() private _sources: Record<string, any> = {};
  @state() private _journal: EnergyJournalEntry[] = [];
  @state() private _hour = -1;
  @state() private _allSteps = false;
  @state() private _sensorFinding = '';
  @state() private _mainFuse: NonNullable<PlanResponse['main_fuse']> = {};
  // What stands in the number fields, also while somebody is still typing.
  @state() private _typed: Record<string, string> = {};
  // The number field that has to be put right before saving.
  @state() private _wrong?: NumberKey;
  @state() private _repairError = '';
  private _opened = '';
  private _openedFrom?: HTMLElement;

  static styles = css`
    :host { display: block; --shs-primary: #4361ee; margin-top: 16px; }
    .card, .modal { --charge: #4361ee; --self_use: #1baf7a; --store_solar: #eda100; --discharge: #b03fc8; --hold: #9aa0aa; }
    .card.dark, .dark .modal { --charge: #5b7cfa; --self_use: #19b384; --store_solar: #c98a00; --discharge: #b84fd0; --hold: #7d838d; }
    .card { background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 12px; padding: 16px; }
    .card.unavailable { background: var(--secondary-background-color); border-style: dashed; }
    .card.unavailable .row-icon { background: color-mix(in srgb, var(--secondary-text-color) 12%, transparent); color: var(--secondary-text-color); }
    .card.unavailable .row-title { color: var(--secondary-text-color); }
    .requirement { display: inline-flex; align-items: center; gap: 5px; margin-top: 8px; color: var(--secondary-text-color); font-size: 11px; font-weight: 650; }
    .requirement ha-icon { --mdc-icon-size: 14px; }
    .row { display: flex; align-items: center; gap: 12px; }
    .row-icon { width: 44px; height: 44px; border-radius: 11px; display: flex; align-items: center; justify-content: center; flex-shrink: 0; --tone: var(--hold); background: color-mix(in srgb, var(--tone) 16%, transparent); color: var(--tone); }
    .row-icon ha-icon { --mdc-icon-size: 26px; }
    .row-main { flex: 1; min-width: 0; }
    .row-title { font-size: 14px; font-weight: 650; color: var(--primary-text-color); }
    .row-meta { font-size: 12px; color: var(--secondary-text-color); margin-top: 3px; line-height: 1.4; }
    .row-icon.charge, .step-icon.charge { --tone: var(--charge); }
    .row-icon.self_use, .step-icon.self_use { --tone: var(--self_use); }
    .row-icon.store_solar, .step-icon.store_solar { --tone: var(--store_solar); }
    .row-icon.discharge, .step-icon.discharge { --tone: var(--discharge); }
    .row-icon.fault { --tone: #b45309; }
    .dark .row-icon.fault { --tone: #f59e0b; }
    .btn { display: inline-flex; align-items: center; justify-content: center; gap: 6px; min-height: 40px; padding: 8px 14px; border: none; border-radius: 8px; background: var(--shs-primary); color: #fff; font-size: 13.5px; font-weight: 600; font-family: inherit; cursor: pointer; flex-shrink: 0; }
    .btn.ghost { background: transparent; border: 1px solid var(--divider-color); color: var(--primary-text-color); }
    .btn[disabled] { opacity: .6; cursor: default; }
    .btn ha-icon { --mdc-icon-size: 16px; }
    .link { border: 0; background: transparent; color: var(--primary-text-color); text-decoration: underline; text-underline-offset: 3px; font: inherit; font-size: 13px; font-weight: 600; cursor: pointer; padding: 8px 0; }
    .btn:focus-visible, .link:focus-visible, .chart:focus-visible, summary:focus-visible, .modal-x:focus-visible, .choice:focus-within { outline: 2px solid var(--shs-primary); outline-offset: 2px; }
    .help { font-size: 12.5px; color: var(--secondary-text-color); line-height: 1.45; }

    .mode { display: flex; align-items: center; gap: 10px; margin: -16px -16px 16px; padding: 10px 12px 10px 16px; border-bottom: 1px solid var(--divider-color); border-radius: 12px 12px 0 0; background: var(--secondary-background-color); font-size: 13px; line-height: 1.45; color: var(--secondary-text-color); }
    .mode ha-icon { --mdc-icon-size: 20px; flex-shrink: 0; }
    .mode-copy { flex: 1; min-width: 0; }
    .mode strong { color: var(--primary-text-color); margin-right: 4px; }
    .mode.automatic { background: color-mix(in srgb, var(--self_use) 12%, var(--card-background-color)); }
    .mode.fault { background: color-mix(in srgb, #f59e0b 18%, var(--card-background-color)); color: var(--primary-text-color); }
    .mode.fault > ha-icon { color: #b45309; }
    .dark .mode.fault > ha-icon { color: #f59e0b; }

    .now { display: flex; align-items: flex-start; gap: 14px; }
    .eyebrow { font-size: 12.5px; color: var(--secondary-text-color); }
    .now-title { font-size: 21px; font-weight: 700; line-height: 1.25; color: var(--primary-text-color); }
    .now-why { font-size: 14px; line-height: 1.5; color: var(--primary-text-color); margin-top: 5px; max-width: 68ch; }
    .now-live { display: inline-flex; align-items: center; gap: 4px; margin-top: 8px; font-size: 13px; font-weight: 600; color: var(--primary-text-color); }
    .now-live ha-icon { --mdc-icon-size: 16px; color: var(--secondary-text-color); }
    .level { margin-top: 16px; }
    .level-text { display: flex; align-items: baseline; gap: 8px; font-size: 13px; color: var(--secondary-text-color); }
    .level-text strong { font-size: 15px; color: var(--primary-text-color); }
    .level-bar { position: relative; height: 14px; margin: 6px 0; border-radius: 7px; background: color-mix(in srgb, var(--primary-text-color) 12%, transparent); }
    .level-fill { height: 100%; border-radius: 7px; background: var(--self_use); }
    .level-fill.low { background: var(--store_solar); }
    .level-reserve { position: absolute; top: -3px; bottom: -3px; width: 2px; background: var(--primary-text-color); }

    .notice { display: flex; align-items: center; gap: 10px; margin-top: 12px; padding: 11px 13px; border-radius: 10px; font-size: 13px; line-height: 1.5; color: var(--primary-text-color); background: color-mix(in srgb, var(--shs-primary) 9%, transparent); }
    .notice > div { flex: 1; min-width: 0; }
    .notice:has(.notice-buttons) { flex-wrap: wrap; align-items: flex-start; }
    .notice .notice-buttons { flex: 0 0 100%; box-sizing: border-box; display: flex; flex-wrap: wrap; gap: 8px; padding-left: 30px; }
    .notice > ha-icon { --mdc-icon-size: 20px; flex-shrink: 0; color: var(--shs-primary); }
    .notice.warn { background: rgba(245,158,11,.13); }
    .notice.warn > ha-icon { color: #b45309; }
    .dark .notice.warn > ha-icon { color: #f59e0b; }
    .dark .notice.info > ha-icon { color: #8fa5ff; }

    .plan { margin-top: 20px; padding-top: 18px; border-top: 1px solid var(--divider-color); }
    .plan-title { font-size: 16px; font-weight: 700; color: var(--primary-text-color); }
    .benefit { display: flex; align-items: center; gap: 8px; margin-top: 6px; font-size: 14px; line-height: 1.45; color: var(--primary-text-color); }
    .benefit ha-icon { --mdc-icon-size: 20px; color: var(--self_use); flex-shrink: 0; }
    .readout { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; min-height: 20px; margin-top: 16px; font-size: 13px; color: var(--secondary-text-color); }
    .readout strong { color: var(--primary-text-color); }
    .dot { display: inline-block; width: 10px; height: 10px; border-radius: 3px; background: var(--hold); flex-shrink: 0; }
    .dot.charge, .bar.charge { --bar: var(--charge); }
    .dot.self_use, .bar.self_use { --bar: var(--self_use); }
    .dot.store_solar, .bar.store_solar { --bar: var(--store_solar); }
    .dot.discharge, .bar.discharge { --bar: var(--discharge); }
    .dot { background: var(--bar, var(--hold)); }
    .chart { display: flex; align-items: stretch; height: 124px; margin: 8px 0 26px; border-radius: 6px; }
    .hour { position: relative; flex: 1 1 0; min-width: 0; display: flex; align-items: flex-end; padding: 0 1px; border-bottom: 1px solid var(--divider-color); cursor: pointer; }
    .hour.on { background: color-mix(in srgb, var(--primary-text-color) 9%, transparent); border-radius: 4px 4px 0 0; }
    .bar { width: 100%; max-width: 24px; margin: 0 auto; border-radius: 4px 4px 0 0; background: var(--bar, var(--hold)); }
    .bar.estimate { background: repeating-linear-gradient(135deg, var(--bar, var(--hold)) 0 4px, color-mix(in srgb, var(--bar, var(--hold)) 45%, transparent) 4px 7px); }
    .tick { position: absolute; top: calc(100% + 5px); left: 1px; font-size: 11.5px; white-space: nowrap; color: var(--secondary-text-color); }
    .legend { display: flex; flex-wrap: wrap; gap: 6px 14px; margin-bottom: 8px; font-size: 12.5px; color: var(--primary-text-color); }
    .legend span { display: inline-flex; align-items: center; gap: 6px; }
    .steps { list-style: none; margin: 16px 0 6px; padding: 0; }
    .steps li { display: flex; gap: 12px; padding: 10px 0; border-top: 1px solid var(--divider-color); }
    .step-icon { --tone: var(--hold); width: 34px; height: 34px; border-radius: 9px; display: flex; align-items: center; justify-content: center; flex-shrink: 0; background: color-mix(in srgb, var(--tone) 16%, transparent); color: var(--tone); }
    .step-icon ha-icon { --mdc-icon-size: 20px; }
    .step-time { font-size: 12.5px; color: var(--secondary-text-color); }
    .step-time::first-letter { text-transform: uppercase; }
    .step-title { font-size: 14px; font-weight: 650; color: var(--primary-text-color); margin: 1px 0 2px; }

    .more { margin-top: 18px; border-top: 1px solid var(--divider-color); }
    .more summary { padding: 14px 0 4px; font-size: 14px; font-weight: 650; color: var(--primary-text-color); cursor: pointer; }
    .more summary small { margin-left: 8px; font-size: 12.5px; font-weight: 400; color: var(--secondary-text-color); }
    .more dl { margin: 8px 0 0; }
    .more dl > div { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--divider-color); font-size: 13px; line-height: 1.45; }
    .more dt { color: var(--secondary-text-color); }
    .more dd { margin: 0; color: var(--primary-text-color); overflow-wrap: anywhere; }
    .journal { margin-top: 14px; }
    .journal-head { display: flex; align-items: center; justify-content: space-between; min-height: 36px; font-size: 13.5px; font-weight: 650; color: var(--primary-text-color); }
    .journal-row { display: flex; gap: 14px; padding: 8px 0; border-top: 1px solid var(--divider-color); font-size: 13px; color: var(--primary-text-color); }
    .journal-time { min-width: 68px; color: var(--secondary-text-color); }
    .journal-kind { font-size: 12.5px; color: var(--secondary-text-color); }
    .promises { list-style: none; margin: 16px 0; padding: 0; font-size: 13.5px; line-height: 1.5; color: var(--primary-text-color); }
    .promises li { display: flex; gap: 10px; padding: 5px 0; }
    .promises ha-icon { --mdc-icon-size: 20px; color: var(--self_use); flex-shrink: 0; }

    .modal-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,.55); display: flex; align-items: center; justify-content: center; z-index: 999; padding: 20px; }
    .modal { width: 100%; max-width: 640px; max-height: 92vh; display: flex; flex-direction: column; overflow: hidden; background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 16px; box-shadow: 0 20px 60px rgba(0,0,0,.4); }
    .modal:focus { outline: none; }
    .modal-head { display: flex; align-items: center; gap: 12px; padding: 14px 20px; border-bottom: 1px solid var(--divider-color); }
    .modal-title { font-size: 17px; font-weight: 700; color: var(--primary-text-color); }
    .modal-x { margin-left: auto; background: none; border: none; border-radius: 8px; color: var(--secondary-text-color); cursor: pointer; padding: 10px; display: flex; }
    .modal-body { padding: 20px; overflow-y: auto; }
    .section { display: flex; align-items: center; gap: 9px; font-size: 15.5px; font-weight: 700; color: var(--primary-text-color); margin: 28px 0 12px; }
    .section:first-child { margin-top: 0; }
    .section i { width: 24px; height: 24px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; font-style: normal; font-size: 12.5px; color: #fff; background: var(--shs-primary); }
    .group { font-size: 13.5px; font-weight: 700; color: var(--primary-text-color); margin: 22px 0 10px; }
    .help.lead { margin: -4px 0 12px; }
    .choices { display: grid; gap: 8px; margin-bottom: 14px; }
    .choice { display: flex; align-items: center; gap: 12px; padding: 12px 14px; border: 1px solid var(--divider-color); border-radius: 10px; cursor: pointer; color: var(--primary-text-color); }
    .choice.chosen { border-color: var(--shs-primary); box-shadow: inset 0 0 0 1px var(--shs-primary); background: color-mix(in srgb, var(--shs-primary) 8%, transparent); }
    .choice input { width: 18px; height: 18px; margin: 0; flex-shrink: 0; accent-color: var(--shs-primary); }
    .choice ha-icon { --mdc-icon-size: 22px; color: var(--secondary-text-color); flex-shrink: 0; }
    .choice strong { display: block; font-size: 14px; }
    .choice small { display: block; margin-top: 2px; font-size: 12.5px; line-height: 1.45; color: var(--secondary-text-color); }
    .field { margin-bottom: 14px; min-width: 0; }
    .field .help { margin-top: 5px; }
    label.f { display: block; font-size: 13px; font-weight: 600; color: var(--primary-text-color); margin: 0 0 6px; }
    .locked { padding: 10px 12px; border: 1px dashed var(--divider-color); border-radius: 8px; background: var(--secondary-background-color); color: var(--primary-text-color); font-size: 14px; }
    select, input[type='number'], input[type='text'] { width: 100%; box-sizing: border-box; min-height: 42px; padding: 9px 12px; border: 1px solid var(--divider-color); border-radius: 8px; background: var(--secondary-background-color); color: var(--primary-text-color); font-size: 15px; font-family: inherit; }
    ha-entity-picker { display: block; width: 100%; --mdc-theme-primary: var(--shs-primary); }
    select:focus, input[type='number']:focus, input[type='text']:focus { outline: none; border-color: var(--shs-primary); box-shadow: 0 0 0 1px var(--shs-primary); }
    .two { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 14px; }
    .three { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0 14px; }
    input[aria-invalid='true'], input[aria-invalid='true']:focus { border-color: #ef4444; box-shadow: 0 0 0 1px #ef4444; }
    .toggle-row { display: flex; align-items: center; gap: 12px; border: 1px solid var(--divider-color); border-radius: 10px; padding: 12px 14px; margin-bottom: 12px; }
    .toggle-copy { flex: 1; min-width: 0; }
    .toggle-title { color: var(--primary-text-color); font-size: 14px; font-weight: 650; margin-bottom: 2px; }
    .note, .warn { border-radius: 10px; padding: 11px 13px; margin-bottom: 14px; font-size: 13px; line-height: 1.5; color: var(--primary-text-color); background: color-mix(in srgb, var(--shs-primary) 9%, transparent); }
    .note a { color: var(--shs-primary); font-weight: 650; white-space: nowrap; }
    .warn { background: rgba(239,68,68,.12); }
    .modal-foot { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; padding: 14px 20px; border-top: 1px solid var(--divider-color); }
    .modal-foot .warn { flex-basis: 100%; box-sizing: border-box; margin: 0; }
    .modal-foot .right { display: flex; gap: 10px; }
    @media (max-width: 600px) {
      .modal-backdrop { align-items: flex-end; padding: 0; }
      .modal { max-height: 94vh; border-radius: 16px 16px 0 0; }
      .modal-body { padding: 16px; }
      .two, .three { grid-template-columns: 1fr; }
      .mode { flex-wrap: wrap; }
      .mode-copy { flex-basis: calc(100% - 40px); }
      .mode .btn { margin-left: 30px; }
      .row { align-items: flex-start; flex-wrap: wrap; }
      .now { gap: 12px; }
      .now-title { font-size: 19px; }
      .notice { flex-wrap: wrap; align-items: flex-start; }
      .notice > div:not(.notice-buttons) { flex-basis: calc(100% - 40px); }
      .more dl > div { grid-template-columns: 1fr; gap: 2px; }
    }
  `;

  private _timer?: number;
  private _ticks = 0;

  connectedCallback(): void {
    super.connectedCallback();
    this._load();
    this._timer = window.setInterval(() => this._tick(), 5000);
  }

  disconnectedCallback(): void {
    window.clearInterval(this._timer);
    this._timer = undefined;
    super.disconnectedCallback();
  }

  // A battery that follows the house changes all the time, so its live power is
  // read every few seconds. Everything else is refreshed once a minute.
  private _tick(): void {
    if (!this.hass || !this._loaded || this._busy || this._modal || document.hidden) return;
    this._ticks += 1;
    if (this._ticks % 12 === 0) void this._load();
    else if (this._follow.active) void this._loadPlan();
  }

  private _takePlan(response: PlanResponse): void {
    this._plan = response.plan || {};
    this._follow = response.follow || {};
    this._sensorFinding = response.sensor_finding || '';
    this._mainFuse = response.main_fuse || {};
  }

  private async _loadPlan(): Promise<void> {
    try {
      this._takePlan(await this.hass.callWS<PlanResponse>({ type: 'smarthomeshop/battery/plan' }));
    } catch { /* The next round tries again. */ }
  }

  private async _loadJournal(): Promise<void> {
    // Most of these lines repeat each other, and those are left out.
    const journal = await this.hass.callWS<{ entries: EnergyJournalEntry[] }>({ type: 'smarthomeshop/energy/journal', limit: 100 });
    this._journal = journal.entries || [];
  }

  // The window takes over the keyboard while it is open, and gives it back.
  protected updated(changed: PropertyValues): void {
    if (changed.has('_wrong') && this._wrong) {
      const field = this.renderRoot.querySelector(`#field-${this._wrong}`) as HTMLElement | null;
      // It may be under More settings.
      const more = field?.closest('details');
      if (more) more.open = true;
      field?.focus();
    }
    if (!changed.has('_modal')) return;
    if (this._modal) this._focusIn('.modal');
    else this._openedFrom?.focus();
  }

  private _focusIn(selector: string): void {
    (this.renderRoot.querySelector(selector) as HTMLElement | null)?.focus();
  }

  public refresh(): Promise<void> {
    return this._load();
  }

  private async _load(): Promise<void> {
    if (!this.hass) return;
    try {
      const [acc, battery] = await Promise.all([
        this.hass.callWS<{ status?: string }>({ type: 'smarthomeshop/account' }),
        this.hass.callWS<{ battery: BatteryConfig }>({ type: 'smarthomeshop/battery' }),
      ]);
      this._accountStatus = acc.status || 'unconfigured';
      this._pricesOk = this._accountStatus === 'ok';
      this._cfg = battery.battery || {};
      // A battery that is set up goes on without new prices, so its card stays.
      if (this._pricesOk || this._cfg.enabled) {
        const [sources, plan] = await Promise.all([
          this.hass.callWS<{ sources: Record<string, any> }>({ type: 'smarthomeshop/energy_sources' }),
          this.hass.callWS<PlanResponse>({ type: 'smarthomeshop/battery/plan' }),
          this._loadJournal(),
        ]);
        this._sources = sources.sources || {};
        this._takePlan(plan);
      }
    } catch (err) {
      console.error('energy-battery: load failed', err);
    }
    this._loaded = true;
  }

  private _openAccountSettings(): void {
    this.dispatchEvent(new CustomEvent('open-device-settings', {
      bubbles: true,
      composed: true,
    }));
  }

  private _accountMessage(): string {
    if (this._accountStatus === 'no_contract') {
      return 'Your API key works, but the selected location has no active energy contract, so there are no prices to plan against. Add or activate a contract in your SmartHomeShop account, or pick another location in Settings.';
    }
    if (['unauthorized', 'forbidden'].includes(this._accountStatus)) {
      return 'The saved SmartHomeShop.io API key is invalid or was revoked. Replace it to enable dynamic prices and battery planning.';
    }
    if (this._accountStatus === 'unconfigured') {
      return 'Enter your SmartHomeShop.io API key to enable dynamic prices, forecasts and home battery planning.';
    }
    return 'Dynamic price data is unavailable. Check the SmartHomeShop.io API key to enable home battery planning.';
  }

  // No contract is not a key problem, so the gate must not talk about keys.
  private _noContract(): boolean {
    return this._accountStatus === 'no_contract';
  }

  private _matchesEntity(
    entity: string | { entity_id?: string },
    domains: string[],
    kind?: 'battery' | 'energy' | 'power' | 'forecast',
  ): boolean {
    const entityId = typeof entity === 'string' ? entity : entity.entity_id || '';
    if (!domains.includes(dom(entityId))) return false;
    const state = this.hass.states[entityId];
    const deviceClass = String(state?.attributes?.device_class || '');
    const unit = String(state?.attributes?.unit_of_measurement || '');
    if (kind === 'battery') return deviceClass === 'battery' || unit === '%';
    if (kind === 'energy') return deviceClass === 'energy' || /^k?Wh$/i.test(unit);
    if (kind === 'power') return deviceClass === 'power' || /^(k|m)?W$/i.test(unit);
    if (kind === 'forecast') {
      return ['energy', 'power'].includes(deviceClass) || /^(k|m)?W(h)?$/i.test(unit);
    }
    return true;
  }

  private _selectOptions(entityId?: string): string[] {
    if (!entityId) return [];
    return (this.hass.states[entityId]?.attributes?.options as string[]) || [];
  }

  private _numberMin(entityId?: string): number {
    if (!entityId) return 0;
    const minimum = Number(this.hass.states[entityId]?.attributes?.min);
    return Number.isFinite(minimum) ? minimum : 0;
  }

  private _sourceCapacityKwh(): number | undefined {
    const entityId = this._sources?.battery_capacity_entity;
    if (entityId) {
      const state = this.hass.states?.[entityId];
      const value = Number(state?.state);
      const unit = String(state?.attributes?.unit_of_measurement || '').trim().toLowerCase();
      if (Number.isFinite(value) && value > 0) {
        if (unit === 'wh') return value / 1000;
        if (unit === 'kwh') return value;
        if (unit === 'mwh') return value * 1000;
      }
    }
    const fixed = Number(this._sources?.battery_capacity_kwh);
    return Number.isFinite(fixed) && fixed > 0 ? fixed : undefined;
  }

  private async _openModal(): Promise<void> {
    this._error = '';
    this._typed = {};
    this._wrong = undefined;
    this._openedFrom = (this.renderRoot as ShadowRoot).activeElement as HTMLElement | undefined;
    try {
      const response = await this.hass.callWS<{ sources: Record<string, any> }>({ type: 'smarthomeshop/energy_sources' });
      this._sources = response.sources || {};
    } catch { /* Keep the last source mapping. */ }
    const sources = this._sources || {};
    this._form = {
      enabled: true,
      automatic_control: false,
      execution_mode: 'advice',
      // The first choice is also the easiest; an older setup without one had a switch.
      control_kind: this._cfg.enabled ? 'switch' : 'select',
      target_soc: 90,
      reserve_soc: 15,
      capacity_kwh: this._sourceCapacityKwh(),
      soc_sensor: sources.battery_soc || undefined,
      pv_forecast_sensor: sources.pv_forecast || undefined,
      charge_efficiency: 0.95,
      discharge_efficiency: 0.95,
      cycle_cost: 0.03,
      assumed_load_power: 0,
      grid_import_limit: 0,
      grid_export_limit: 0,
      minimum_confidence: 0.55,
      planning_hours: 36,
      grid_guard_enabled: true,
      grid_safety_margin: 250,
      grid_data_max_age: 90,
      capacity_tariff_enabled: false,
      capacity_tariff_top_n: 3,
      capacity_tariff_steps: [2, 5, 10, 15, 20, 25, 50],
      capacity_tariff_target_kw: 5,
      learning_enabled: true,
      learning_use_for_planning: true,
      allow_grid_discharge: true,
      // An existing setup keeps its own way of working until this is turned on.
      follow_house: !this._cfg.enabled,
      ...this._cfg,
    };
    if (!this._form.execution_mode) {
      this._form.execution_mode = this._form.automatic_control ? 'automatic' : 'advice';
    }
    this._form.automatic_control = this._form.execution_mode === 'automatic';
    // The Solar & battery mapping is the single source of truth for these:
    // when mapped there, it overrides whatever was saved here before.
    if (sources.battery_soc) this._form.soc_sensor = sources.battery_soc;
    const sourceCapacity = this._sourceCapacityKwh();
    if (sourceCapacity != null) this._form.capacity_kwh = sourceCapacity;
    if (sources.pv_forecast) this._form.pv_forecast_sensor = sources.pv_forecast;
    this._opened = JSON.stringify(this._form);
    this._modal = true;
  }

  private _friendly(entityId?: string): string {
    if (!entityId) return '';
    return (this.hass.states[entityId]?.attributes?.friendly_name as string) || entityId;
  }

  private _set<K extends keyof BatteryConfig>(key: K, value: BatteryConfig[K]): void {
    this._form = { ...this._form, [key]: value };
  }

  // Batteries name their own modes in many ways. Fill in the likely ones, so
  // the user only has to confirm them.
  private _suggestModes(): void {
    const options = this._selectOptions(this._form.control_entity);
    const form = { ...this._form };
    if (!form.self_use_option) {
      form.self_use_option = options.find(option => SELF_USE_NAME.test(option));
      // This field used to be shared with the idle mode.
      if (form.self_use_option && form.idle_option === form.self_use_option) form.idle_option = undefined;
    }
    for (const [key, name] of MODE_NAMES) {
      const found = options.filter(option => name.test(option) && option !== form.self_use_option);
      if (!form[key] && found.length === 1) Object.assign(form, { [key]: found[0] });
    }
    this._form = form;
  }

  private _actionTitle(action?: string): string {
    if (action === 'discharge' && this._plan.available_actions?.includes('self_use')) {
      return panelText(this.hass, 'Sell stored energy');
    }
    return panelText(this.hass, ACTION_TITLES[action || ''] || action || '-');
  }

  // What the battery does at this moment: measured, or else what was asked.
  private _nowText(): string {
    const measured = this._measuredPower();
    const power = measured ?? (this._follow.steering ? Math.round(numOr(this._follow.power_w, 0)) : null);
    if (power === null) return '';
    if (Math.abs(power) < 30) return panelText(this.hass, 'Rests now');
    return power > 0
      ? panelText(this.hass, 'Charges with {power} W now', { power })
      : panelText(this.hass, 'Supplies {power} W now', { power: -power });
  }

  // The sensor counts supplying as positive, the card counts charging.
  private _measuredPower(): number | null {
    const state = this.hass.states?.[this._sources?.battery_power];
    const value = Number(state?.state);
    if (!state || state.state === '' || !Number.isFinite(value)) return null;
    // Which of the two is wrong is not known yet.
    if (this._sensorFinding === 'unsure') return null;
    const watts = String(state.attributes?.unit_of_measurement || 'W').toLowerCase() === 'kw' ? value * 1000 : value;
    // A sensor that was caught counting the other way around is read that way.
    return Math.round(!!this._sources?.battery_invert !== (this._sensorFinding === 'sensor') ? watts : -watts);
  }

  // Why the plan is not carried out now, for a battery that is on automatic.
  private _fault(): string {
    const control = this._cfg.control_entity;
    if (this._mode() !== 'automatic' || !control) return '';
    if (['unavailable', undefined].includes(this.hass.states?.[control]?.state)) return 'battery_unavailable';
    const status = this._follow.status || '';
    if (FAULT_TITLES[status]) return status;
    // A list of modes or a switch. A power number has its own status for this.
    if (this._sensorFinding === 'battery') return 'opposite';
    // A command that keeps failing is written down again every ten minutes.
    const last = this._journal.find(entry => entry.kind === 'execution');
    const recent = Date.now() - new Date(last?.timestamp || 0).getTime() < 16 * 60_000;
    return !this._follow.active && last?.status === 'failed' && recent ? 'failed' : '';
  }

  private _level(): number | null {
    const value = Number(this.hass.states?.[this._cfg.soc_sensor || '']?.state || NaN);
    return Number.isFinite(value) ? Math.max(0, Math.min(100, Math.round(value))) : null;
  }

  private _format(value: string | Date, options: Intl.DateTimeFormatOptions, language = this.hass.language || 'en'): string {
    return new Intl.DateTimeFormat(language, { timeZone: this.hass.config?.time_zone || undefined, ...options }).format(new Date(value));
  }

  private _dayOf(value: string | Date): string {
    return this._format(value, {}, 'en-CA');
  }

  private _clock(value: string): string {
    const clock = (this.hass as { locale?: { time_format?: string } }).locale?.time_format;
    const cycle = clock === '24' ? 'h23' : clock === '12' ? 'h12' : undefined;
    const time = this._format(value, { hour: 'numeric', minute: '2-digit', hourCycle: cycle });
    // 7:00 AM, but 07:00.
    return /m\.?$/i.test(time) ? time : time.replace(/^\d\D/, '0$&');
  }

  // A time today, or with the day in front of it.
  private _moment(value: string): string {
    const time = this._clock(value);
    if (this._dayOf(value) === this._dayOf(new Date())) return time;
    return this._dayOf(value) === this._dayOf(new Date(Date.now() + 86_400_000))
      ? panelText(this.hass, 'tomorrow {time}', { time })
      : `${this._format(value, { weekday: 'short' })} ${time}`;
  }

  // An end on the same day, midnight included, does not need its day again.
  private _end(start: string, end: string): string {
    const last = new Date(new Date(end).getTime() - 1);
    if (this._dayOf(last) !== this._dayOf(start)) return this._moment(end);
    return this._dayOf(end) === this._dayOf(start) ? this._clock(end) : panelText(this.hass, 'midnight');
  }

  private _hourOf(value: string): number {
    return Number(this._format(value, { hour: 'numeric', hourCycle: 'h23' }, 'en-GB'));
  }

  // A battery that stands still because of a problem already does what this plan wants.
  private _restsAsPlanned(): boolean {
    return AT_REST.includes(this._fault()) && this._plan.recommendation === 'hold';
  }

  // Why this is the best thing to do now, with the prices of this moment.
  private _why(): string {
    const plan = this._plan;
    if (plan.status !== 'ready') return `${`${this._translatedReason(plan.reason || 'Waiting for the first complete plan')}.`.replace(/\.\.$/, '.')} ${this._meanwhile()}`.trim();
    if (this._fault() === 'opposite') return panelText(this.hass, 'It does the opposite of what is asked. So it does not charge from the grid now and does not sell.');
    if (this._restsAsPlanned()) return panelText(this.hass, 'The plan wants it to rest now, and that is what it does.');
    if (this._fault()) return panelText(this.hass, 'The plan wants: {action}. That is not possible at this moment.', { action: this._actionTitle(plan.recommendation || 'hold') });
    const [reason, limit] = String(plan.reason || '').split(' Safety guard: ');
    if (limit) {
      const wanted = plan.original_recommendation === 'charge'
        ? 'The battery would like to charge, but has to wait.'
        : 'The battery would like to supply, but has to wait.';
      const less = plan.recommendation === plan.original_recommendation;
      return `${panelText(this.hass, less ? 'The battery does this with less power.' : wanted)} ${this._translatedReason(limit)}.`;
    }
    const periods = comingPeriods(plan.timeline, Date.now());
    const [now] = periods;
    const { flat } = priceRange(periods);
    const later = bestUse(periods);
    // Too uncertain prices, and plans of before an update, tell their own reason.
    if (!now || now.action !== plan.recommendation || /uncertain/.test(reason)) return `${this._translatedReason(reason)}.`;
    const cost = { price: this._price(now.consumer_price), later: later ? this._price(later.consumer_price) : '', time: later ? this._moment(later.start) : '' };
    const dearer = later && !flat && numOr(later.consumer_price, 0) > numOr(now.consumer_price, 0);
    const sells = !!plan.available_actions?.includes('self_use');
    if (sells && later?.action === 'discharge' && ['charge', 'hold', 'store_solar'].includes(now.action)) {
      // What is sold later does not run the house.
      if (!(numOr(later.feed_in_price, 0) > numOr(now.action === 'charge' ? now.consumer_price : now.feed_in_price, 0))) return `${this._translatedReason(reason)}.`;
      const sale = { price: cost.price, later: this._price(later.feed_in_price), time: cost.time };
      return now.action === 'charge'
        ? panelText(this.hass, 'Electricity costs {price} per kWh now. Later on ({time}) you get {later} per kWh when the battery sells it.', sale)
        : panelText(this.hass, 'The battery keeps its energy. Later on ({time}) you get {later} per kWh when the battery sells it.', sale);
    }
    if (now.action === 'charge') {
      return dearer
        ? panelText(this.hass, 'Electricity costs {price} per kWh now and {later} later on ({time}). Then your house runs on the battery.', cost)
        : panelText(this.hass, 'Electricity is cheap now: {price} per kWh.', cost);
    }
    if (now.action === 'self_use') return panelText(this.hass, 'Solar energy you have left goes into the battery, and the battery supplies your house. So you use as little electricity from the grid as possible.');
    if (now.action === 'discharge') {
      if (sells) {
        return numOr(now.feed_in_price, 0) > 0
          ? panelText(this.hass, 'You get {price} per kWh now for what goes to the grid. That pays more than keeping the energy for later.', { price: this._price(now.feed_in_price) })
          : panelText(this.hass, 'Selling pays more now than keeping the energy for later.');
      }
      return panelText(this.hass, 'Electricity costs {price} per kWh now, so this is a good moment to use the battery.', cost);
    }
    if (dearer) {
      return now.action === 'store_solar'
        ? panelText(this.hass, 'Solar energy you have left goes into the battery. Your house uses the grid now, for {price} per kWh. The battery saves you more later on ({time}), when it costs {later}.', cost)
        : panelText(this.hass, 'The battery keeps its energy. Electricity costs {price} per kWh now and {later} later on ({time}). Then the battery saves you more.', cost);
    }
    return `${this._translatedReason(reason)}.`;
  }

  // Without a plan the battery still does something.
  private _meanwhile(): string {
    if (this._mode() !== 'automatic' || this._fault()) return '';
    const { control_kind: kind, self_use_option: ownMode } = this._cfg;
    if (kind === 'switch') return panelText(this.hass, 'Meanwhile your battery does what is set in its own app.');
    return panelText(this.hass, this._follow.active || (kind === 'select' && ownMode)
      ? 'Meanwhile your battery follows your house.'
      : 'Meanwhile your battery rests.');
  }

  private _price(value?: number): string {
    return this._money(numOr(value, 0));
  }

  private _money(value: number): string {
    return new Intl.NumberFormat(this.hass.language || 'en', { style: 'currency', currency: 'EUR' }).format(value);
  }

  private _invitesToFollow(automatic: boolean): boolean {
    if (automatic && this._cfg.control_kind === 'select') return !this._cfg.self_use_option;
    if (automatic && this._cfg.control_kind !== 'number') return false;
    // It cannot follow with such a number, and another note says so.
    if (automatic && this._unitBlocksFollowing(this._cfg)) return false;
    return !this._cfg.follow_house;
  }

  // A percentage or a current cannot be steered on the watts of the meter.
  private _unitBlocksFollowing(config: BatteryConfig): boolean {
    if (config.control_kind !== 'number') return false;
    const unit = this.hass.states?.[config.control_entity || '']?.attributes?.unit_of_measurement;
    return !!unit && !['w', 'kw'].includes(String(unit).trim().toLowerCase());
  }

  private _unitNote(config: BatteryConfig): string {
    const note = panelText(this.hass, UNIT_NOTE);
    return config.allow_grid_discharge === false ? `${note} ${panelText(this.hass, UNIT_NO_SALE_NOTE)}` : note;
  }

  // Why there are no new prices, for a battery that is already set up.
  private _priceNote(): string {
    if (this._pricesOk || this._accountStatus === 'connecting') return '';
    return this._accountStatus === 'error'
      ? 'The prices cannot be fetched now. The battery keeps using the last known prices. When those run out, it follows your house or rests.'
      : this._accountMessage();
  }

  private _setExecutionMode(mode: ExecutionMode): void {
    this._form = { ...this._form, execution_mode: mode, automatic_control: mode === 'automatic' };
  }

  private _setCapacitySteps(raw: string): void {
    const values = raw.split(',')
      .map(value => Number(value.trim()))
      .filter(value => Number.isFinite(value) && value > 0 && value <= 250);
    this._set('capacity_tariff_steps', [...new Set(values)].sort((a, b) => a - b));
  }

  private async _clearJournal(): Promise<void> {
    if (!this.hass.user?.is_admin) return;
    await this.hass.callWS({ type: 'smarthomeshop/energy/journal/clear' });
    this._journal = [];
  }

  private _journalTime(value?: string): string {
    if (!value || Number.isNaN(new Date(value).getTime())) return '-';
    const time = this._clock(value);
    return this._dayOf(value) === this._dayOf(new Date()) ? time : `${this._format(value, { weekday: 'short' })} ${time}`;
  }

  private _learningSummary(): string {
    if (!this._cfg.learning_enabled) {
      return panelText(this.hass, 'Learning is off. Turn it on under More settings, so the plan gets to know your house.');
    }
    const use = this._plan.learning?.use || {};
    if (Object.keys(use).length) {
      return panelText(this.hass, 'The plan uses what was measured in your own house.');
    }
    if (Number(this._plan.learning?.learned?.samples || 0) > 0) {
      return panelText(this.hass, 'Still learning. A few more days of measurements are needed.');
    }
    return panelText(this.hass, 'Learning starts with the first measurements.');
  }

  // The main fuse is checked against more than the user filled in.
  private _seenPowerNote(): string {
    const seen = Math.round(numOr(this._plan.seen_charge_power, 0));
    const set = Math.round(numOr(this._cfg.charge_power, 0));
    // A few watts more is normal and nothing to look into.
    return this._cfg.grid_guard_enabled !== false && seen > set + Math.max(100, set * 0.05)
      ? panelText(this.hass, 'Your battery charged with {power} W, but {set} W is filled in. To be safe, there now has to be room for {power} W on your main fuse. Fill in the right power under Settings, or check the power sensor of your battery on the Sources tab.', { power: seen, set })
      : '';
  }

  // The plan needs the sun per hour. One number for a whole day says nothing
  // about the night.
  private _solarNote(): string {
    const { solar_source: source, solar_sensor_issue: issue } = this._plan;
    if (issue === 'no_tomorrow') {
      return panelText(this.hass, 'Your solar forecast sensor gives no values for tomorrow, so the plan does not know how much sun is coming then. Choose a sensor that also knows tomorrow, or add your solar panels to your SmartHomeShop.io account.');
    }
    if (issue) {
      return panelText(this.hass, source === 'account'
        ? 'Your solar forecast sensor gives no value per hour. So the plan uses the solar forecast of your SmartHomeShop.io account instead. You can leave the sensor empty.'
        : 'Your solar forecast sensor gives no value per hour, so the plan cannot use it. Choose another one, for example Solar forecast remaining today of SmartHomeShop.io.');
    }
    return source === 'none' && this._sources?.solar_power
      ? panelText(this.hass, 'The plan does not know how much sun is coming. Choose a solar forecast on the Sources tab. With solar panels this makes the plan a lot better.')
      : '';
  }

  // Why the planner cannot use the weeks Home Assistant already has on record.
  private _historyNote(): string {
    if (this._plan.history_issue === 'car_without_sensor') {
      return panelText(this.hass, 'The plan does not know yet how much your house uses, because your car charges without being measured. Choose the power sensor of your car under Smart EV.');
    }
    if (this._plan.history_issue === 'battery_without_sensor') {
      return panelText(this.hass, 'The plan cannot learn how much your house uses, because the power of your battery is not measured. Choose its power sensor on the Sources tab.');
    }
    if (this._plan.history_issue === 'solar_without_sensor') {
      return panelText(this.hass, 'The plan does not know yet how much your house uses, because there is solar energy that is not measured. Choose your solar sensor on the Sources tab. No solar panels? Then turn on Read the sensor the other way around there, at the power of your battery.');
    }
    if (this._plan.history_issue === 'missing_statistics') {
      return panelText(this.hass, 'The plan learns how much your house uses from now on, because Home Assistant has no history of your P1 meter, solar panels, battery or car.');
    }
    if (this._plan.load_source === 'typical' && this._cfg.learning_enabled && !this._cfg.learning_use_for_planning) {
      return panelText(this.hass, 'The plan still assumes an average home. Turn on Use what was learned in the plan under Settings, More settings.');
    }
    return this._plan.load_source === 'typical'
      ? panelText(this.hass, 'The plan still assumes an average home. It gets better by itself as it learns how much your house uses.')
      : '';
  }

  private _translatedReason(value: string): string {
    return value
      .split(' Safety guard: ')
      .map(half => half.split('; ').map(part => panelText(this.hass, part)).join('; '))
      .join('. ');
  }

  private async _deleteAutomation(): Promise<void> {
    for (const id of [BATT_ID, ...LEGACY_IDS]) {
      try { await this.hass.callApi('DELETE', `config/automation/config/${id}`); } catch { /* Automation does not exist. */ }
    }
  }

  // The planner automation is the only caller of the apply service, so the
  // battery must be parked idle before that automation is deleted or pointed
  // at another entity: a grid-charge switch left on (or a select left on the
  // charge option, or a signed power number left at +charge) would otherwise
  // keep charging from the grid with nothing left to stop it. The service
  // reads the STORED config, so this must run before the new config is saved.
  private async _stopBatteryControl(): Promise<void> {
    const current = this._cfg;
    const automatic = current.execution_mode === 'automatic' || current.automatic_control;
    if (!current.enabled || !automatic || !current.control_entity) return;
    try {
      // A mode select goes back to self-use, so the battery does not stand
      // still for good after the planner is gone.
      const action = current.control_kind === 'select' && current.self_use_option ? 'self_use' : 'hold';
      await this.hass.callService('smarthomeshop', 'apply_battery_recommendation', { action });
    } catch (err) {
      // The battery may already be idle or unavailable; that must not block
      // removing the planner.
      console.error('energy-battery: could not park the battery', err);
    }
  }

  // Battery automations created from the old device-page card would fight the
  // planner over the same control entity; surface them so they can be removed.
  private _legacyDeviceAutomations(): Array<{ entityId: string; name: string; configId: string }> {
    const out: Array<{ entityId: string; name: string; configId: string }> = [];
    for (const [entityId, st] of Object.entries(this.hass.states || {})) {
      if (!entityId.startsWith('automation.')) continue;
      const configId = st.attributes?.id as string | undefined;
      if (configId && configId.includes('_battery_charge_cheap_hold_peak_')) {
        out.push({ entityId, name: (st.attributes?.friendly_name as string) || entityId, configId });
      }
    }
    return out;
  }

  private async _removeLegacyAutomation(configId: string): Promise<void> {
    if (!this.hass.user?.is_admin) return;
    try {
      await this.hass.callApi('DELETE', `config/automation/config/${configId}`);
      this.requestUpdate();
    } catch (err) { console.error('energy-battery: legacy cleanup failed', err); }
  }

  // The number fields that count for these settings.
  private _numbersIn(form: BatteryConfig): NumberKey[] {
    return (Object.keys(NUMBERS) as NumberKey[]).filter(key =>
      key.startsWith('capacity_tariff') ? form.capacity_tariff_enabled
        : key.startsWith('grid_') ? form.grid_guard_enabled !== false
          : true);
  }

  // What still has to be filled in or put right, in the order of the window.
  private _wrongInput(form: BatteryConfig): string {
    this._wrong = undefined;
    if (!form.soc_sensor) return panelText(this.hass, 'Choose the sensor with the level of your battery.');
    if (!(numOr(form.capacity_kwh, 0) > 0) && this._sources?.battery_capacity_entity) {
      return panelText(this.hass, 'The sensor that tells how much fits in your battery gives no reading now. Fill in a fixed number on the Sources tab.');
    }
    for (const key of this._numbersIn(form)) {
      const field: NumberField = NUMBERS[key];
      const value = form[key];
      this._wrong = key;
      if (value == null) {
        return panelText(this.hass, key === 'capacity_kwh'
          ? 'Fill in how much fits in your battery.'
          : 'Fill in how fast your battery charges and supplies.');
      }
      const shown = round(value * (field.percent ? 100 : 1));
      if (shown < 100 && (key === 'charge_power' || key === 'max_discharge_power')) {
        return panelText(this.hass, 'Fill in the power in watts, not in kilowatts: 5 kW is 5000.');
      }
      if (!(shown >= field.min && shown <= field.max)) {
        return panelText(this.hass, '{field}: fill in a number from {min} to {max}.', { field: panelText(this.hass, field.label), min: field.min, max: field.max });
      }
    }
    this._wrong = undefined;
    if (form.reserve_soc! >= form.target_soc!) {
      this._wrong = 'reserve_soc';
      return panelText(this.hass, 'What always stays in the battery must be less than the level up to which it charges from the grid.');
    }
    if (form.execution_mode !== 'automatic') return '';
    if (!form.control_entity) return panelText(this.hass, 'Choose what controls your battery. You find that at step 3.');
    if (form.control_kind === 'number' && this._numberMin(form.control_entity) > 0) {
      return panelText(this.hass, 'This number cannot be set to 0, so the battery could never rest. Choose another way to control it.');
    }
    // Without self-use or discharging, charged energy would never be used.
    if (form.control_kind === 'select' && (!form.charge_option
      || !(form.self_use_option || (form.idle_option && form.discharge_option)))) {
      return panelText(this.hass, 'Choose the modes for charging and for following your house. Has your battery no mode that follows your house? Then choose the modes for resting and for supplying.');
    }
    return '';
  }

  // Why the settings were not accepted, in words that say what to do.
  private _saveError(err: any): string {
    const message = String(err?.message || err?.body?.message || '');
    if (err?.code === 'control_conflict') {
      return panelText(this.hass, /EV/.test(message)
        ? 'Smart EV already uses this to control your car. Choose something else at step 3, or change it under Smart EV.'
        : 'Smart Loads already uses this to control an appliance. Choose something else at step 3, or change it under Smart Loads.');
    }
    return `${panelText(this.hass, 'Saving did not work. Try it again.')} ${message}`.trim();
  }

  private async _save(): Promise<void> {
    if (this._busy) return;
    if (!this.hass.user?.is_admin) { this._error = panelText(this.hass, 'Administrator required.'); return; }
    const form: BatteryConfig = {
      ...this._form,
      enabled: true,
      automatic_control: this._form.execution_mode === 'automatic',
    };
    for (const [key, field] of Object.entries(NUMBERS) as Array<[NumberKey, NumberField]>) {
      // An empty field means its usual value, and so does one nobody sees.
      const seen = this._numbersIn(form).includes(key);
      if (field.fallback !== undefined && (form[key] == null || (!seen && Number.isNaN(form[key])))) {
        form[key] = field.fallback / (field.percent ? 100 : 1);
      }
    }
    this._error = this._wrongInput(form);
    if (this._error) return;

    this._busy = true;
    const automation = () => this.hass.callApi('POST', `config/automation/config/${BATT_ID}`, plannerAutomation(`${this.deviceName || 'Battery'} - Smart battery plan`));
    try {
      if (form.control_kind === 'number') form.off_min = this._numberMin(form.control_entity);
      else form.off_min = 0;
      const previous = this._cfg;
      if (previous.control_entity !== form.control_entity
        || previous.control_kind !== form.control_kind
        || form.execution_mode !== 'automatic') {
        await this._stopBatteryControl();
      }
      if (form.execution_mode === 'automatic') {
        await automation();
        for (const id of LEGACY_IDS) {
          try { await this.hass.callApi('DELETE', `config/automation/config/${id}`); } catch { /* none */ }
        }
      } else {
        await this._deleteAutomation();
      }
      const saved = await this.hass.callWS<{ battery: BatteryConfig }>({ type: 'smarthomeshop/battery/set', config: form });
      this._cfg = saved.battery || form;
      // A practice run writes down the same commands, so it needs the same
      // automation. It starts after saving, when nothing can be sent any more.
      if (form.execution_mode === 'shadow') await automation();
      await this._loadPlan();
      await this._loadJournal();
      this._modal = false;
    } catch (err) {
      console.error('energy-battery: save failed', err);
      this._error = this._saveError(err);
    }
    this._busy = false;
  }

  // One press on a button in a note: change it, and read everything again.
  private async _repair(change: () => Promise<unknown>): Promise<void> {
    if (this._busy || !this.hass.user?.is_admin) return;
    this._busy = true;
    this._repairError = '';
    try {
      await change();
      await this._load();
    } catch (err) {
      console.error('energy-battery: repair failed', err);
      this._repairError = panelText(this.hass, 'That did not work. Try it again.');
    }
    this._busy = false;
  }

  // Saving also starts a new check, even when nothing was changed.
  private _checkAgain(turnAround: boolean): Promise<void> {
    const invert = !!this._cfg.control_invert !== turnAround;
    return this._repair(() => this.hass.callWS({ type: 'smarthomeshop/battery/set', config: { ...this._cfg, control_invert: invert } }));
  }

  private _turnSensorAround(): Promise<void> {
    return this._repair(() => this.hass.callWS({ type: 'smarthomeshop/energy_sources/set', config: { battery_invert: !this._sources?.battery_invert } }));
  }

  private async _remove(): Promise<void> {
    if (!this.hass.user?.is_admin
      || !window.confirm(panelText(this.hass, 'Remove the settings and the plan of your battery?'))) return;
    try {
      await this._stopBatteryControl();
      await this.hass.callWS({ type: 'smarthomeshop/battery/set', config: {} });
      await this._deleteAutomation();
      this._cfg = {};
      this._plan = {};
      this._follow = {};
      this._modal = false;
    } catch (err) {
      console.error('energy-battery: remove failed', err);
      this._error = panelText(this.hass, 'Removing did not work. Try it again.');
    }
  }

  private _missingEntities(): string[] {
    const used = [this._cfg.control_entity, this._cfg.soc_sensor, this._cfg.pv_forecast_sensor, this._cfg.load_forecast_sensor];
    return used.filter((entityId): entityId is string => !!entityId
      && (['unavailable', undefined].includes(this.hass.states[entityId]?.state)
        // Many batteries never tell what was set last, and can be set anyway.
        || (entityId !== this._cfg.control_entity && this.hass.states[entityId]?.state === 'unknown')));
  }

  private _planTitle(): string {
    const fault = this._fault();
    if (fault) return panelText(this.hass, FAULT_TITLES[fault]);
    if (this._plan.status !== 'ready') return panelText(this.hass, 'There is no plan now');
    return this._actionTitle(this._plan.recommendation || 'hold');
  }

  // Everything the user has to know or do, the most important first.
  private _notices(automatic: boolean): Array<{ tone: 'warn' | 'info'; icon: string; text: string; action?: TemplateResult }> {
    const admin = !!this.hass.user?.is_admin;
    const list: ReturnType<EnergyBattery['_notices']> = [];
    const add = (tone: 'warn' | 'info', icon: string, text: string, action?: TemplateResult) => {
      if (text) list.push({ tone, icon, text, action });
    };
    for (const legacy of this._legacyDeviceAutomations()) {
      add('warn', 'mdi:alert-outline', panelText(this.hass, 'An older automation also controls your battery: {name}. Remove it, otherwise the two work against each other.', { name: legacy.name }), admin
        ? html`<button class="btn ghost" @click=${() => this._removeLegacyAutomation(legacy.configId)}>${panelText(this.hass, 'Remove')}</button>` : undefined);
    }
    if (!this._cfg.enabled) return list;
    const missing = this._missingEntities();
    if (this._repairError) add('warn', 'mdi:alert-outline', this._repairError);
    if (missing.length) add('warn', 'mdi:alert-outline', panelText(this.hass, 'No reading now: {names}. This is used again as soon as it is back. Does it no longer exist? Then choose another one under Settings.', { names: missing.map(id => this._friendly(id)).join(', ') }));
    const status = this._fault() || this._follow.status;
    // The note above already names a control that does not answer.
    const told = status === 'battery_unavailable' && missing.includes(this._cfg.control_entity || '');
    if (status && LIVE_NOTES[status] && !told) {
      const quiet = QUIET_NOTES.has(status);
      // Something has to show whether it is solved: the meter or the sensor.
      const canCheck = !!this._cfg.follow_house || !!this._sources?.battery_power;
      const solve = !['reversed', 'opposite'].includes(status) ? '' : !admin
        ? 'Ask an administrator of Home Assistant to solve this.'
        : status === 'opposite' ? '' : canCheck
          ? 'Press Control the battery the other way around. After that it is checked again by itself. Did you already change this in the app of your battery? Then press Check again.'
          : 'Press Control the battery the other way around. Did you already change this in the app of your battery? Then turn on Follow your house under Settings, so your P1 meter can check it again.';
      add(quiet ? 'info' : 'warn', quiet ? 'mdi:information-outline' : 'mdi:alert-outline', `${panelText(this.hass, LIVE_NOTES[status])} ${solve && panelText(this.hass, solve)}`.trim(), status === 'reversed' && admin ? html`<div class="notice-buttons">
        <button class="btn" ?disabled=${this._busy} @click=${() => this._checkAgain(true)}><ha-icon icon="mdi:swap-vertical"></ha-icon>${panelText(this.hass, 'Control the battery the other way around')}</button>
        ${canCheck ? html`<button class="btn ghost" ?disabled=${this._busy} @click=${() => this._checkAgain(false)}>${panelText(this.hass, 'Check again')}</button>` : nothing}
      </div>` : status === 'opposite' && admin
        ? html`<button class="btn" @click=${this._openModal}><ha-icon icon="mdi:cog-outline"></ha-icon>${panelText(this.hass, 'Settings')}</button>` : undefined);
    }
    if (this._plan.fuse_unknown || status === 'fuse_unknown') {
      const choice = this._cfg.capacity_tariff_enabled ? FUSE_TARIFF_CHOICE : FUSE_CHOICE;
      add('info', 'mdi:information-outline', `${panelText(this.hass, automatic ? FUSE_UNKNOWN : FUSE_ADVICE)} ${panelText(this.hass, choice)}`);
    }
    const alone = this._sensorFinding === 'unsure' && !this._plan.guard?.grid_entity_id;
    const finding = automatic || this._sensorFinding === 'sensor' ? SENSOR_NOTES[alone ? 'unsure_alone' : this._sensorFinding] : '';
    if (finding) {
      const wait = this._sensorFinding === 'unsure';
      add(wait ? 'info' : 'warn', wait ? 'mdi:information-outline' : 'mdi:alert-outline', panelText(this.hass, finding), admin && this._sensorFinding === 'sensor'
        ? html`<div class="notice-buttons"><button class="btn" ?disabled=${this._busy} @click=${this._turnSensorAround}><ha-icon icon="mdi:swap-vertical"></ha-icon>${panelText(this.hass, 'Read the sensor the other way around')}</button></div>` : undefined);
    }
    // Without a P1 kit there is no main fuse to watch, unless there is a limit.
    const guard = this._plan.guard;
    if (automatic && guard && status !== 'fuse_unknown' && this._cfg.grid_guard_enabled !== false && !guard.fuse_entity_id && !(numOr(this._cfg.grid_import_limit, 0) > 0)) {
      add('warn', 'mdi:flash-alert-outline', panelText(this.hass, 'Nothing watches your main fuse, because your meter does not tell how busy it is. Go to Settings, More settings, and fill in a number of watts at Take at most from the grid. For a main fuse of 25 A that is 5750, for 35 A it is 8050. Your battery stays below that.'));
    }
    if (this._follow.active && this._follow.paused_for_car) add('info', 'mdi:car-electric-outline', panelText(this.hass, 'Your car is charging. The battery is not used for it.'));
    if (this._priceNote()) {
      add('warn', 'mdi:alert-outline', panelText(this.hass, this._priceNote()), admin && this._accountStatus !== 'error'
        ? html`<button class="btn ghost" @click=${this._openAccountSettings}>${panelText(this.hass, 'Open settings')}</button>` : undefined);
    }
    if (automatic && this._unitBlocksFollowing(this._cfg)) add('warn', 'mdi:alert-outline', this._unitNote(this._cfg));
    add('info', 'mdi:flash-alert-outline', this._seenPowerNote());
    add('info', 'mdi:solar-power-variant-outline', this._solarNote());
    add('info', 'mdi:lightbulb-on-outline', this._historyNote());
    if (this._invitesToFollow(automatic)) add('info', 'mdi:lightbulb-on-outline', panelText(this.hass, 'Your battery can now also follow your house: store solar energy and supply what you use. Turn that on under Settings.'));
    return list;
  }

  // Typing only changes the field itself, so nothing jumps while it is half done.
  private _type(key: NumberKey, input: HTMLInputElement): void {
    const field: NumberField = NUMBERS[key];
    const unfinished = !!input.validity?.badInput;
    if (this._wrong === key) {
      this._wrong = undefined;
      this._error = '';
    }
    if (!unfinished) this._typed = { ...this._typed, [key]: input.value };
    this._set(key, unfinished ? NaN : input.value.trim() === '' ? undefined : Number(input.value) / (field.percent ? 100 : 1));
  }

  private _renderNumber(key: NumberKey) {
    const field: NumberField = NUMBERS[key];
    const { label, min, max, step, help, fallback, example } = field;
    // People think in 95%, the planner calculates with 0.95.
    const saved = this._form[key];
    const value = this._typed[key] ?? (saved == null ? '' : String(round(saved * (field.percent ? 100 : 1))));
    const id = `field-${key}`;
    return html`<div class="field">
      <label class="f" for=${id}>${panelText(this.hass, label)}</label>
      <input id=${id} type="number" min=${min} max=${max} step=${step} .value=${value} aria-invalid=${this._wrong === key}
        placeholder=${panelText(this.hass, 'For example {value}', { value: example ?? fallback ?? min })}
        @input=${(event: Event) => this._type(key, event.target as HTMLInputElement)} />
      ${help ? html`<div class="help">${panelText(this.hass, help)}</div>` : nothing}
    </div>`;
  }

  private _renderCapacityField() {
    const entityId = this._sources?.battery_capacity_entity;
    const fixed = Number(this._sources?.battery_capacity_kwh);
    const configured = Boolean(entityId) || (Number.isFinite(fixed) && fixed > 0);
    if (!configured) {
      return this._renderNumber('capacity_kwh');
    }
    const capacity = this._sourceCapacityKwh();
    return html`
      <div class="field">
        <label class="f">${panelText(this.hass, 'How much fits in it? (kWh)')}</label>
        <div class="locked">${capacity != null ? `${capacity.toFixed(2).replace(/\.?0+$/, '')} kWh` : panelText(this.hass, 'No reading now')}</div>
        <div class="help">${panelText(this.hass, 'Comes from the Sources tab. You can change it there.')}</div>
      </div>
    `;
  }

  private _renderPicker(key: keyof BatteryConfig, label: string, domains: string[], kind: 'battery' | 'power' | 'forecast' | undefined, help = '') {
    return html`<div class="field" role="group" aria-label=${panelText(this.hass, label)}>
      <label class="f">${panelText(this.hass, label)}</label>
      <ha-entity-picker
        .hass=${this.hass}
        .value=${(this._form[key] as string | undefined) || ''}
        .includeDomains=${domains}
        .entityFilter=${(entity: string | { entity_id?: string }) => this._matchesEntity(entity, domains, kind)}
        .allowCustomEntity=${false}
        @value-changed=${(event: CustomEvent<{ value?: string }>) => this._set(key, (event.detail?.value || undefined) as never)}
      ></ha-entity-picker>
      ${help ? html`<div class="help">${panelText(this.hass, help)}</div>` : nothing}
    </div>`;
  }

  private _renderToggle(key: keyof BatteryConfig, title: string, help: string, checked: boolean) {
    return html`<div class="toggle-row">
      <div class="toggle-copy">
        <div class="toggle-title">${panelText(this.hass, title)}</div>
        <div class="help">${panelText(this.hass, help)}</div>
      </div>
      <ha-switch aria-label=${panelText(this.hass, title)} .checked=${checked} @change=${(event: Event) => this._set(key, (event.target as HTMLInputElement).checked as never)}></ha-switch>
    </div>`;
  }

  // Large choices with an explanation, so nobody has to know the words.
  private _renderChoices<T extends string>(name: string, label: string, choices: Array<{ id: T; icon: string; title: string; help: string }>, chosen: T | undefined, choose: (id: T) => void) {
    return html`<div class="choices" role="radiogroup" aria-label=${panelText(this.hass, label)}>
      ${choices.map(choice => html`
        <label class="choice ${choice.id === chosen ? 'chosen' : ''}">
          <input type="radio" name=${name} .checked=${choice.id === chosen} @change=${() => choose(choice.id)} />
          <ha-icon icon=${choice.icon}></ha-icon>
          <span><strong>${panelText(this.hass, choice.title)}</strong><small>${panelText(this.hass, choice.help)}</small></span>
        </label>`)}
    </div>`;
  }

  private _setControl(kind: ControlKind | undefined, entity?: string): void {
    this._form = {
      ...this._form,
      control_kind: kind,
      control_entity: entity,
      // Another number may count the other way.
      control_invert: false,
      self_use_option: undefined,
      charge_option: undefined,
      idle_option: undefined,
      discharge_option: undefined,
    };
    if (kind === 'select') this._suggestModes();
  }

  private _renderControl() {
    const form = this._form;
    const kind = form.control_kind || 'switch';
    const domains = kind === 'switch' ? ['switch', 'input_boolean'] : kind === 'number' ? ['number'] : ['select'];
    const options = this._selectOptions(form.control_entity);
    const label = CONTROLS.find(control => control.id === kind)!.pick;
    return html`
      <div class="section"><i>3</i>${panelText(this.hass, 'How can your battery be controlled?')}</div>
      <div class="help lead">${panelText(this.hass, 'Look at your battery in Home Assistant under Settings, Devices. Choose what you find there.')}</div>
      ${this._renderChoices('control', 'How can your battery be controlled?', CONTROLS, kind, id => this._setControl(id))}
      <div class="field" role="group" aria-label=${panelText(this.hass, label)}>
        <label class="f">${panelText(this.hass, label)}</label>
        <ha-entity-picker
          .hass=${this.hass}
          .value=${form.control_entity || ''}
          .includeDomains=${domains}
          .entityFilter=${(entity: string | { entity_id?: string }) => this._matchesEntity(entity, domains)}
          .allowCustomEntity=${false}
          @value-changed=${(event: CustomEvent<{ value?: string }>) => {
            if ((event.detail?.value || '') === (form.control_entity || '')) return;
            this._setControl(kind, event.detail?.value || undefined);
          }}
        ></ha-entity-picker>
      </div>
      ${kind === 'number' && this._numberMin(form.control_entity) > 0 ? html`<div class="warn">${panelText(this.hass, 'This number cannot be set to 0, so the battery could never rest. Choose another way to control it.')}</div>` : nothing}
      ${kind === 'number' && this._unitBlocksFollowing(form) ? html`<div class="warn">${this._unitNote(form)}</div>` : nothing}
      ${kind === 'number' && this._oneWayNote(form) ? html`<div class="warn">${this._oneWayNote(form)}</div>` : nothing}
      ${kind === 'number' && form.control_entity ? this._renderToggle('control_invert', 'Control the battery the other way around', 'For a battery that charges with minus and supplies with plus. Not sure? Leave this off. With Follow your house, or with a power sensor of your battery, this is checked by itself and you see it on the card.', !!form.control_invert) : nothing}
      ${kind === 'switch' ? html`<div class="note">${panelText(this.hass, 'While the switch is off, your battery does what is set in its own app. Choose self-use there, so it follows your house whenever it is not charging.')}</div>` : nothing}
      ${kind === 'select' && form.control_entity ? html`
        <div class="help lead">${panelText(this.hass, 'Which mode does what? We filled in what we recognised. Please check it.')}</div>
        <div class="two">
          ${([
            ['self_use_option', 'Follow your house', 'Often called self-use or self-consumption.'],
            ['charge_option', 'Charge from the grid', 'The mode in which the battery always charges.'],
            ['idle_option', 'Rest (optional)', 'Keeps energy for later, and keeps the battery from emptying into your car.'],
            ['discharge_option', 'Supply at a fixed power (optional)', 'Only needed for selling, or if your battery has no mode that follows your house.'],
          ] as const).map(([key, title, help]) => html`<div class="field">
            <label class="f" for=${`mode-${key}`}>${panelText(this.hass, title)}</label>
            <select id=${`mode-${key}`} @change=${(event: Event) => this._set(key, (event.target as HTMLSelectElement).value || undefined)}>
              <option value="" ?selected=${!form[key]}>${panelText(this.hass, 'Not chosen')}</option>
              ${options.map(option => html`<option value=${option} ?selected=${option === form[key]}>${option}</option>`)}
            </select>
            <div class="help">${panelText(this.hass, help)}</div>
          </div>`)}
        </div>` : nothing}`;
  }

  // A number that stops at 0 can only be used in one direction.
  private _oneWayNote(form: BatteryConfig): string {
    const { min, max } = this.hass.states?.[form.control_entity || '']?.attributes || {};
    if (min == null || max == null || Number(min) > 0) return '';
    const [plus, minus] = [Number(max) > 0, Number(min) < 0];
    if (plus && minus) return '';
    return panelText(this.hass, plus !== !!form.control_invert
      ? 'With this number your battery can only charge, not supply, because it cannot go below 0. Look for a number that can.'
      : 'With this number your battery can only supply, not charge. Look for a number that goes both above and below 0.');
  }

  // The size the P1 kit calculates with. Nobody checks a default by himself.
  private _fuseSize(): string {
    const { amps, phases } = this._mainFuse;
    return amps ? `${phases ? `${phases} x ` : ''}${amps} A` : '';
  }

  // What the battery is allowed to do, as far as its control can do that.
  private _renderPermissions(number: number) {
    const form = this._form;
    const kind = form.control_kind || 'switch';
    const automatic = form.execution_mode === 'automatic';
    const rows = [
      automatic && kind === 'number' && !this._unitBlocksFollowing(form)
        ? html`${this._renderToggle('follow_house', 'Follow your house', 'Stores solar energy you have left and supplies what your house uses. The power changes every few seconds.', !!form.follow_house)}
          ${!form.follow_house ? html`<div class="note">${panelText(this.hass, 'With this off, your battery only charges and supplies at a fixed power. With solar panels or a fixed contract you then save a lot less.')}</div>` : html`<div class="note">${panelText(this.hass, 'Good to know: check that your battery is made for frequent changes, because some store every new value in memory that wears out. And if Home Assistant suddenly stops, the battery keeps its last power until it is told otherwise.')}</div>`}`
        : nothing,
      !automatic
        ? this._renderToggle('follow_house', 'Also advise to follow your house', 'The plan may then also advise to follow your house, or to only store solar energy. That gives a better plan. Do you use the advice in automations you made yourself? Then read in the manual which two values are new.', !!form.follow_house)
        : nothing,
      automatic && (kind === 'switch' || (kind === 'select' && !form.self_use_option))
        ? nothing
        : automatic && kind === 'select' && !form.discharge_option
        ? html`<div class="note">${panelText(this.hass, 'Your battery does not sell to the grid. Do you want that? Then choose the mode for supplying at a fixed power at step 3.')}</div>`
        : this._renderToggle('allow_grid_discharge', 'Sell to the grid when that pays', 'When this is off, your battery only supplies your own house.', form.allow_grid_discharge !== false),
    ].filter(row => row !== nothing);
    return rows.length ? html`
      <div class="section"><i>${number}</i>${panelText(this.hass, automatic ? 'What may your battery do?' : 'What may the plan use?')}</div>
      ${rows}` : nothing;
  }

  private _renderMore() {
    const form = this._form;
    const guard = form.grid_guard_enabled !== false;
    return html`
      <details class="more">
        <summary>${panelText(this.hass, 'More settings')}<small>${panelText(this.hass, 'These are fine for most homes.')}</small></summary>

        <div class="group">${panelText(this.hass, 'Your grid connection')}</div>
        ${this._renderToggle('grid_guard_enabled', 'Check your grid connection live', 'Looks at your P1 meter just before every command. The battery gets less power, or waits, when your main fuse is too busy.', guard)}
        ${guard ? html`
          <div class="two">
            ${this._renderNumber('grid_import_limit')}
            ${this._renderNumber('grid_export_limit')}
          </div>
          <div class="two">
            ${this._renderNumber('grid_safety_margin')}
            ${this._renderNumber('grid_data_max_age')}
          </div>
          ${this._renderPicker('grid_power_sensor', 'Another sensor for your grid power (optional)', ['sensor'], 'power', 'Leave this empty to use your P1 meter. Taking from the grid must be positive.')}
        ` : nothing}

        <div class="group">${panelText(this.hass, 'Capacity tariff')}</div>
        ${this._renderToggle('capacity_tariff_enabled', 'Stay below a tariff tier', 'Only for contracts in which you pay for your highest hours, such as in Norway. The battery then charges with less power.', !!form.capacity_tariff_enabled)}
        ${form.capacity_tariff_enabled ? html`
          <div class="three">
            ${this._renderNumber('capacity_tariff_top_n')}
            ${this._renderNumber('capacity_tariff_target_kw')}
            <div class="field">
              <label class="f" for="tariff-tiers">${panelText(this.hass, 'All tiers (kW)')}</label>
              <input id="tariff-tiers" type="text" .value=${(form.capacity_tariff_steps || []).join(', ')} @change=${(event: Event) => this._setCapacitySteps((event.target as HTMLInputElement).value)} />
              <div class="help">${panelText(this.hass, 'The limits of your grid operator, with commas in between.')}</div>
            </div>
          </div>` : nothing}

        <div class="group">${panelText(this.hass, 'Your own use')}</div>
        ${this._renderToggle('learning_enabled', 'Learn how much your house uses', 'Keeps a measurement every 15 minutes. It stays in your own Home Assistant.', !!form.learning_enabled)}
        ${form.learning_enabled ? this._renderToggle('learning_use_for_planning', 'Use what was learned in the plan', 'The powers and limits you filled in always stay the maximum.', !!form.learning_use_for_planning) : nothing}
        <div class="two">
          ${this._renderNumber('assumed_load_power')}
          ${this._renderPicker('load_forecast_sensor', 'Forecast of your use (optional)', ['sensor'], 'forecast')}
        </div>
        ${this._sources?.pv_forecast ? html`
          <div class="field"><label class="f">${panelText(this.hass, 'Solar forecast (optional)')}</label>
            <div class="locked">${this._friendly(this._sources.pv_forecast)}</div>
            <div class="help">${panelText(this.hass, 'Comes from the Sources tab. You can change it there.')}</div></div>`
          : this._renderPicker('pv_forecast_sensor', 'Solar forecast (optional)', ['sensor'], 'forecast', 'Only a sensor with a value per hour helps, for example Solar forecast remaining today of SmartHomeShop.io.')}

        <div class="group">${panelText(this.hass, 'The calculation')}</div>
        <div class="two">
          ${this._renderNumber('charge_efficiency')}
          ${this._renderNumber('discharge_efficiency')}
        </div>
        <div class="two">
          ${this._renderNumber('cycle_cost')}
          ${this._renderNumber('minimum_confidence')}
        </div>
        ${this._renderNumber('planning_hours')}
      </details>`;
  }

  private _closeModal(): void {
    this._modal = false;
    this._error = '';
  }

  // A click next to the window or Escape must not throw away what was filled in.
  private _dismissModal(): void {
    if (JSON.stringify(this._form) === this._opened) this._closeModal();
  }

  private _renderModal() {
    if (!this._modal) return nothing;
    const form = this._form;
    const automatic = form.execution_mode === 'automatic';
    return html`
      <div class="modal-backdrop ${(this.hass as { themes?: { darkMode?: boolean } }).themes?.darkMode ? 'dark' : ''}" @click=${this._dismissModal} @keydown=${(event: KeyboardEvent) => { if (event.key === 'Escape') this._dismissModal(); }}>
        <span tabindex="0" @focus=${() => this._focusIn('.right .btn:last-child')}></span>
        <div class="modal" role="dialog" tabindex="-1" aria-modal="true" aria-labelledby="battery-dialog-title" @click=${(event: Event) => event.stopPropagation()}>
          <div class="modal-head">
            <div class="row-icon self_use"><ha-icon icon="mdi:home-battery-outline"></ha-icon></div>
            <div class="modal-title" id="battery-dialog-title">${panelText(this.hass, 'Home battery settings')}</div>
            <button class="modal-x" title=${panelText(this.hass, 'Close')} aria-label=${panelText(this.hass, 'Close')} @click=${this._closeModal}><ha-icon icon="mdi:close"></ha-icon></button>
          </div>
          <div class="modal-body">
            <div class="section"><i>1</i>${panelText(this.hass, 'How do you want to use this?')}</div>
            ${this._renderChoices('mode', 'How do you want to use this?', MODES, form.execution_mode, id => this._setExecutionMode(id))}

            <div class="section"><i>2</i>${panelText(this.hass, 'Your battery')}</div>
            <div class="two">
              ${this._sources?.battery_soc ? html`
                <div class="field">
                  <label class="f">${panelText(this.hass, 'Sensor with the battery level (%)')}</label>
                  <div class="locked">${this._friendly(this._sources.battery_soc)}</div>
                  <div class="help">${panelText(this.hass, 'Comes from the Sources tab. You can change it there.')}</div>
                </div>` : this._renderPicker('soc_sensor', 'Sensor with the battery level (%)', ['sensor'], 'battery')}
              ${this._renderCapacityField()}
            </div>
            <div class="two">
              ${this._renderNumber('charge_power')}
              ${this._renderNumber('max_discharge_power')}
            </div>
            ${this._fuseSize() && form.grid_guard_enabled !== false ? html`<div class="note">${panelText(this.hass, 'Your main fuse: {size}. Your battery stays below it. Is this not what your meter cupboard says? Then first change it in Home Assistant: go to Settings, Devices and services, SmartHomeShop.io, and press the gear at your P1 meter. The field is called Main fuse per phase.', { size: this._fuseSize() })}
              <a href="/config/integrations/integration/smarthomeshop" target="_blank" rel="noopener">${panelText(this.hass, 'Open that page')}</a></div>` : nothing}
            <div class="two">
              ${this._renderNumber('reserve_soc')}
              ${this._renderNumber('target_soc')}
            </div>
            ${this._sources?.battery_power ? nothing : html`<div class="note">${panelText(this.hass, 'Tip: also choose the power sensor of your battery on the Sources tab. Then the plan knows what your house uses, and your main fuse is watched better.')}</div>`}

            ${automatic ? this._renderControl() : nothing}
            ${this._renderPermissions(automatic ? 4 : 3)}
            ${this._renderMore()}
          </div>
          <div class="modal-foot">
            ${this._error ? html`<div class="warn" role="alert">${this._error}</div>` : nothing}
            ${this._cfg.enabled ? html`<button class="btn ghost" @click=${this._remove}>${panelText(this.hass, 'Remove')}</button>` : html`<span></span>`}
            <div class="right">
              <button class="btn ghost" @click=${this._closeModal}>${panelText(this.hass, 'Cancel')}</button>
              <button class="btn" ?disabled=${this._busy} @click=${this._save}><ha-icon icon="mdi:check"></ha-icon>${panelText(this.hass, this._busy ? 'Saving...' : 'Save')}</button>
            </div>
          </div>
        </div>
        <span tabindex="0" @focus=${() => this._focusIn('.modal-x')}></span>
      </div>`;
  }

  private _mode(): ExecutionMode {
    return this._cfg.execution_mode || (this._cfg.automatic_control ? 'automatic' : 'advice');
  }

  // First of all: does this only advise, or does it control the battery?
  private _renderMode() {
    const mode = MODES.find(item => item.id === this._mode()) || MODES[0];
    const fault = this._fault();
    return html`
      <div class="mode ${fault ? 'fault' : mode.id}">
        <ha-icon icon=${fault ? 'mdi:alert-outline' : mode.icon}></ha-icon>
        <div class="mode-copy"><strong>${panelText(this.hass, mode.title)}</strong> <span>${panelText(this.hass, fault === 'opposite' ? 'Your battery is only partly used now. Below you see why.' : fault ? 'Your battery is not controlled at this moment. Below you see why.' : mode.strip)}</span></div>
        ${this.hass.user?.is_admin ? html`<button class="btn ghost" @click=${this._openModal}><ha-icon icon="mdi:cog-outline"></ha-icon>${panelText(this.hass, 'Settings')}</button>` : nothing}
      </div>`;
  }

  private _renderNow() {
    const ready = this._plan.status === 'ready';
    const fault = this._fault();
    const action = fault ? 'fault' : ready ? this._plan.recommendation || 'hold' : '';
    const live = this._nowText();
    return html`
      <div class="now">
        <div class="row-icon ${action}"><ha-icon icon=${fault ? 'mdi:battery-alert-variant-outline' : ACTIONS[action]?.icon || 'mdi:home-battery-outline'}></ha-icon></div>
        <div class="row-main">
          <div class="eyebrow">${panelText(this.hass, fault ? 'At this moment' : this._mode() === 'automatic' ? 'The plan for now' : 'Best thing to do now')}</div>
          <div class="now-title">${this._planTitle()}</div>
          <div class="now-why">${this._why()}</div>
          ${live ? html`<div class="now-live"><ha-icon icon="mdi:flash-outline"></ha-icon>${live}</div>` : nothing}
        </div>
      </div>
      ${this._renderLevel()}`;
  }

  private _renderLevel() {
    const level = this._level();
    if (level === null) return nothing;
    const reserve = Math.max(0, Math.min(100, numOr(this._cfg.reserve_soc, 15)));
    const capacity = numOr(this._cfg.capacity_kwh, 0);
    const energy = new Intl.NumberFormat(this.hass.language || 'en', { maximumFractionDigits: 1 }).format(capacity * level / 100);
    return html`
      <div class="level">
        <div class="level-text">
          <strong>${panelText(this.hass, '{level}% full', { level })}</strong>
          ${capacity > 0 ? html`<span>${panelText(this.hass, 'about {energy} kWh', { energy })}</span>` : nothing}
        </div>
        <div class="level-bar" role="img" aria-label=${panelText(this.hass, '{level}% full', { level })}>
          <div class="level-fill ${level <= reserve ? 'low' : ''}" style="width:${level}%"></div>
          ${reserve > 0 ? html`<div class="level-reserve" style="left:${reserve}%"></div>` : nothing}
        </div>
        ${reserve > 0 ? html`<div class="help">${panelText(this.hass, 'The line marks the {reserve}% that always stays in the battery.', { reserve })}</div>` : nothing}
      </div>`;
  }

  private _renderNotices() {
    return this._notices(this._mode() === 'automatic').map(notice => html`
      <div class="notice ${notice.tone}" role=${notice.tone === 'warn' ? 'alert' : 'note'}>
        <ha-icon icon=${notice.icon}></ha-icon><div>${notice.text}</div>${notice.action || nothing}
      </div>`);
  }

  private _benefit(): string {
    const hours = Math.round(numOr(this._plan.forecast_hours, 0));
    const value = numOr(this._plan.expected_savings, 0);
    if (!hours) return '';
    if (value < 0.05) return panelText(this.hass, 'There is little to gain in the coming {hours} hours.', { hours });
    // Advice alone saves nothing yet.
    return panelText(this.hass, this._mode() === 'automatic'
      ? 'Saves you about {value} in the coming {hours} hours, compared with not using the battery.'
      : 'Could save you about {value} in the coming {hours} hours, compared with not using the battery.', { value: this._money(value), hours });
  }

  // One line of text for the hour that is pointed at, or else for this hour.
  private _hourText(period: PlanPeriod): string {
    return panelText(this.hass, '{start} to {end}: {price} per kWh', {
      start: this._moment(period.start), end: this._end(period.start, period.end), price: this._price(period.consumer_price),
    });
  }

  private _onChartKey(event: KeyboardEvent, count: number): void {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    this._hour = Math.max(0, Math.min(count - 1, Math.max(0, this._hour) + step));
  }

  private _renderPlan() {
    const periods = comingPeriods(this._plan.timeline, Date.now());
    if (this._plan.status !== 'ready' || periods.length < 2) return nothing;
    const { low, high, flat } = priceRange(periods);
    const heights = barHeights(periods);
    const shown = periods[this._hour] || periods[0];
    const steps = planSteps(periods);
    const visible = this._allSteps ? steps : steps.slice(0, 4);
    const present = Object.keys(ACTIONS).filter(action => periods.some(period => period.action === action));
    const estimated = expectedFrom(periods);
    const moment = (price: number) => this._moment(periods.find(period => numOr(period.consumer_price, 0) === price)!.start);
    // The plan wants something that cannot be done at this moment.
    const fault = this._fault();
    const waits = (!!fault && fault !== 'opposite' && !this._restsAsPlanned()) || this._plan.recommendation !== periods[0].action;
    const unsolved = SELF_MADE.includes(fault);
    // Wrong modes only stop what the plan asks of the grid.
    const stopped = (action: string) => (fault === 'reversed' && action !== 'hold') || (fault === 'opposite' && ['charge', 'discharge'].includes(action));
    const benefit = fault ? '' : this._benefit();
    const hours = Math.round(numOr(this._plan.forecast_hours, 0));
    return html`
      <div class="plan">
        <div class="plan-title">${panelText(this.hass, 'The coming hours')}</div>
        ${benefit ? html`<div class="benefit"><ha-icon icon="mdi:piggy-bank-outline"></ha-icon><span>${benefit}</span></div>` : nothing}
        ${/* Bars that are all the same tell nothing. */ flat ? nothing : html`<div class="readout" aria-live="polite">
          <span class="dot ${shown.action}"></span><strong>${this._actionTitle(shown.action)}</strong><span>${this._hourText(shown)}</span>
        </div>
        <div class="chart" tabindex="0" role="group"
          aria-label=${panelText(this.hass, 'Electricity price per hour. Use the arrow keys to walk through the hours.')}
          @keydown=${(event: KeyboardEvent) => this._onChartKey(event, periods.length)}
          @pointerleave=${() => { this._hour = -1; }} @blur=${() => { this._hour = -1; }}>
          ${periods.map((period, index) => html`
            <div class="hour ${index === Math.max(0, this._hour) ? 'on' : ''}"
              @pointerenter=${() => { this._hour = index; }} @click=${() => { this._hour = index; }}>
              <div class="bar ${period.action} ${period.kind === 'predicted' ? 'estimate' : ''}" style="height:${heights[index]}%"></div>
              <span class="tick">${index === 0 ? panelText(this.hass, 'Now') : index > 2 && index < periods.length - 2 && this._hourOf(period.start) % 6 === 0 ? this._clock(period.start) : ''}</span>
            </div>`)}
        </div>
        ${present.length > 1 ? html`<div class="legend">${present.map(action => html`<span><i class="dot ${action}"></i>${this._actionTitle(action)}</span>`)}</div>` : nothing}`}
        <div class="help">${flat
          ? panelText(this.hass, 'Your price is the same all day: {price} per kWh.', { price: this._price(high) })
          : panelText(this.hass, 'The higher the bar, the higher the price. Lowest: {low} ({lowTime}). Highest: {high} ({highTime}).', { low: this._price(low), lowTime: moment(low), high: this._price(high), highTime: moment(high) })}
          ${estimated && !flat ? panelText(this.hass, 'Striped bars are an estimate, because those prices are not known yet.') : ''}</div>
        <ol class="steps">
          ${visible.map((step, index) => html`
            <li>
              <span class="step-icon ${step.action}"><ha-icon icon=${ACTIONS[step.action]?.icon || 'mdi:battery-outline'}></ha-icon></span>
              <div>
                <div class="step-time">${index === 0
                  ? panelText(this.hass, 'Now until {end}', { end: this._end(step.start, step.end) })
                  : panelText(this.hass, '{start} until {end}', { start: this._moment(step.start), end: this._end(step.start, step.end) })}</div>
                <div class="step-title">${this._actionTitle(step.action)}</div>
                <div class="help">${panelText(this.hass, stopped(step.action) ? 'This only happens once the problem above is solved.' : index === 0 && waits ? 'Waits now, and starts as soon as that is possible.' : ACTIONS[step.action]?.help || '')} ${step.soc != null && !unsolved ? panelText(this.hass, 'About {level}% full afterwards.', { level: Math.round(step.soc) }) : ''}</div>
              </div>
            </li>`)}
        </ol>
        ${steps.length > 4 ? html`<button class="link" @click=${() => { this._allSteps = !this._allSteps; }}>${this._allSteps ? panelText(this.hass, 'Show less') : panelText(this.hass, 'Show {count} more', { count: steps.length - 4 })}</button>` : nothing}
        <div class="help">${hours > periods.length
          ? panelText(this.hass, 'You see the first {shown} hours here. The plan looks {hours} hours ahead and is made again every few minutes, so it can still change.', { shown: periods.length, hours })
          : panelText(this.hass, 'The plan is made again every few minutes, so it can still change.')}</div>
      </div>`;
  }

  private _renderDetails() {
    const guard = this._plan.guard || {};
    const room = guard.fuse_headroom_w == null ? NaN : Number(guard.fuse_headroom_w);
    const peak = Number(this._plan.capacity_tariff?.limit_w || 0);
    const rows: Array<[string, string]> = [
      ['Check of your grid connection', this._translatedReason(guard.reason || 'Waiting for the first reading of your P1 meter')],
      ...(this._fuseSize() ? [['Your main fuse', this._fuseSize()] as [string, string]] : []),
      ...(Number.isFinite(room) ? [['Room left on your main fuse', `${Math.round(room)} W`] as [string, string]] : []),
      ...(peak ? [['Highest grid power to stay in your tariff tier', `${Math.round(peak)} W`] as [string, string]] : []),
      ...(this._plan.status === 'ready' ? [['How sure the prices are', `${Math.round(numOr(this._plan.confidence, 0) * 100)}%`] as [string, string]] : []),
      ['Your own use', this._learningSummary()],
    ];
    return html`
      <details class="more">
        <summary>${panelText(this.hass, 'Details and logbook')}</summary>
        <dl>${rows.map(([label, value]) => html`<div><dt>${panelText(this.hass, label)}</dt><dd>${value}</dd></div>`)}</dl>
        <div class="journal">
          <div class="journal-head">
            <span>${panelText(this.hass, 'Logbook')}</span>
            ${this.hass.user?.is_admin && this._journal.length ? html`<button class="link" @click=${this._clearJournal}>${panelText(this.hass, 'Clear logbook')}</button>` : nothing}
          </div>
          ${this._journal.length ? journalChanges(this._journal).slice(0, 12).map(entry => html`
            <div class="journal-row">
              <span class="journal-time">${this._journalTime(entry.timestamp)}</span>
              <div><div class="journal-kind">${panelText(this.hass, LOG_LABELS[`${entry.kind}.${entry.status}`] || 'Plan')}</div>
                <strong>${entry.action ? this._actionTitle(entry.action) : panelText(this.hass, entry.status || '-')}${journalPower(entry) ? `, ${journalPower(entry)} W` : ''}</strong>
                <div class="help">${this._translatedReason(entry.reason || entry.status || '-')}</div></div>
            </div>`) : html`<div class="journal-row"><div class="help">${panelText(this.hass, 'Nothing here yet. The first plan appears within a few minutes.')}</div></div>`}
        </div>
      </details>`;
  }

  protected render() {
    if (!this._loaded) return nothing;
    if (!this._pricesOk && !this._cfg.enabled) {
      return html`
        <div class="card unavailable">
          <div class="row">
            <div class="row-icon"><ha-icon icon=${this._noContract() ? 'mdi:file-document-alert-outline' : 'mdi:account-key-outline'}></ha-icon></div>
            <div class="row-main">
              <div class="row-title">${this._noContract() ? 'Energy contract required' : 'SmartHomeShop.io API key required'}</div>
              <div class="row-meta">${this._accountMessage()}${!this.hass.user?.is_admin && !this._noContract() ? ' Ask a Home Assistant administrator to add or replace the key.' : ''}</div>
              <div class="requirement"><ha-icon icon="mdi:lock-outline"></ha-icon>Battery planner unavailable until ${this._noContract() ? 'a contract is active' : 'connected'}</div>
            </div>
            ${this.hass.user?.is_admin ? html`
              <button class="btn ghost" @click=${this._openAccountSettings}>
                <ha-icon icon=${this._noContract() ? 'mdi:cog-outline' : 'mdi:key-outline'}></ha-icon>
                ${this._noContract() ? 'Open settings' : ['unauthorized', 'forbidden'].includes(this._accountStatus) ? 'Replace API key' : 'Enter API key'}
              </button>
            ` : nothing}
          </div>
        </div>
      `;
    }
    const dark = (this.hass as { themes?: { darkMode?: boolean } }).themes?.darkMode ? 'dark' : '';
    if (!this._cfg.enabled) {
      return html`
        <div class="card ${dark}">
          <div class="now">
            <div class="row-icon self_use"><ha-icon icon="mdi:home-battery-outline"></ha-icon></div>
            <div class="row-main">
              <div class="now-title">${panelText(this.hass, 'Get more out of your home battery')}</div>
              <div class="now-why">${panelText(this.hass, 'Every hour you see what is best for your battery: store solar energy, charge when electricity is cheap, or supply your house when it is expensive.')}</div>
            </div>
          </div>
          <ul class="promises">
            <li><ha-icon icon="mdi:eye-outline"></ha-icon>${panelText(this.hass, 'It starts with advice only. Your battery is not touched until you choose that yourself.')}</li>
            <li><ha-icon icon="mdi:shield-check-outline"></ha-icon>${panelText(this.hass, 'On automatic, your P1 meter keeps an eye on your main fuse.')}</li>
            <li><ha-icon icon="mdi:timer-outline"></ha-icon>${panelText(this.hass, 'You need the level sensor of your battery, how much fits in it and how fast it charges.')}</li>
          </ul>
          ${this.hass.user?.is_admin
            ? html`<button class="btn" @click=${this._openModal}><ha-icon icon="mdi:plus"></ha-icon>${panelText(this.hass, 'Set up')}</button>`
            : html`<div class="help">${panelText(this.hass, 'Ask an administrator of Home Assistant to set this up.')}</div>`}
          ${this._renderNotices()}
        </div>
        ${this._renderModal()}`;
    }
    return html`
      <div class="card ${dark}">
        ${this._renderMode()}
        ${this._renderNow()}
        ${this._renderNotices()}
        ${this._renderPlan()}
        ${this._renderDetails()}
      </div>
      ${this._renderModal()}
    `;
  }
}

if (!customElements.get('shs-energy-battery')) {
  customElements.define('shs-energy-battery', EnergyBattery);
}

declare global {
  interface HTMLElementTagNameMap {
    'shs-energy-battery': EnergyBattery;
  }
}
