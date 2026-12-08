import { LitElement, html, css, nothing, type TemplateResult } from 'lit';
import { property, state } from 'lit/decorators.js';
import { repeat } from 'lit/directives/repeat.js';
import { keyed } from 'lit/directives/keyed.js';
import type { HomeAssistant } from '../types';
import { panelLanguage, panelText } from '../utils/panel-translations';
import {
  airBadge,
  airCoolBlind,
  airDiagnosis,
  airEffect,
  airGone,
  airMouldNote,
  airHeadline,
  airPickerOpen,
  airQuoted,
  airRouteHint,
  airLimit,
  airLimitIcon,
  airList,
  airMoment,
  airPaused,
  airReason,
  airReplacedLabel,
  airReplacedPercent,
  airDoorRoute,
  airFirstOpenBox,
  airLinkedRoom,
  airRebase,
  airRoute,
  airViaChoices,
  airViaHelp,
  airWithoutLink,
  airShared,
  airWarmToo,
  airWindowIsNeeded,
  airWindowOwn,
  airSnoozed,
  airStanding,
  airUrgency,
  AIR_MAX_CONTACTS,
  AIR_MAX_PHONES,
  AIR_MAX_VIA_ROOMS,
  HUMIDITY_REQUEST_POINTS,
  type AirAdvice,
  type AirPhrase,
  type AirRouteRoom,
} from '../utils/air-advice-view';

interface AirRoomSettings {
  enabled: boolean;
  window_entities: string[];
  contact_mode?: 'auto' | 'chosen' | 'none';
  window_mode: 'auto' | 'window' | 'none';
  via_room_ids: string[];
  humidity_target: number | null;
}

interface AirPlan {
  area_m2: number | null;
  volume_m3: number | null;
  windows: number;
  /** Every window drawn there, fixed glazing included. */
  windows_drawn?: number;
  /** What its windows open, in m2. */
  opening_area_m2?: number;
  has_window: boolean;
  /** A window opens there when the room follows the plan: only such a room can air another. */
  auto_opens?: boolean;
  via: string[];
  via_names: string[];
  route_missing?: boolean;
  /** Windows are drawn there, but all of them as fixed glazing. */
  fixed_only?: boolean;
  route_windows?: number;
  route_doors?: number;
  route_source?: string;
  /** Rooms a door leads to in the floor plan: the likely ones to air through. */
  door_neighbours?: string[];
  area_contacts: string[];
}

interface AirRoom {
  room_id: string;
  room_name: string;
  settings: AirRoomSettings;
  advice: AirAdvice | null;
  plan: AirPlan;
}

interface AirHomeSettings {
  enabled: boolean;
  outdoor: { weather_entity: string | null; temperature_entity: string | null; humidity_entity: string | null };
  heating: { mode: 'auto' | 'on' | 'off' | 'entity'; below: number; entity: string | null };
  humidity_target: number;
  insulation: 'poor' | 'average' | 'good' | 'new';
  max_temperature_drop: number;
  notify: {
    enabled: boolean;
    targets: 'home' | 'all' | 'services';
    services: string[];
    quiet_start: string;
    quiet_end: string;
    cooldown_minutes: number;
    recommend: boolean;
    wider: boolean;
    enough: boolean;
    close: boolean;
  };
}

interface AirTestResult {
  sent: string[];
  failed: string[];
  reason: 'nobody_home' | 'no_phones' | null;
}

interface AirNamedEntity {
  entity_id: string;
  name: string;
}

interface AirOverview {
  /** After an action: the rooms it changed, by id. */
  changed?: string[];
  settings: AirHomeSettings;
  rooms: AirRoom[];
  outdoor: { temperature?: number | null; humidity?: number | null; weather_entity?: string | null };
  /** False when the last update of the advice failed: what is shown may be old. */
  available?: boolean;
  /** Phones the last message could not be sent to (administrators only). */
  failed_phones?: string[];
  options: {
    weather_entities: AirNamedEntity[];
    detected_weather_entity: string | null;
    notify_services: string[];
    phones_linked?: boolean;
    /** The name each phone has in the app, by notify service. */
    phone_names?: Record<string, string>;
    contacts: AirNamedEntity[];
  };
}

/** The control the keyboard is on, on a room card. */
interface FocusSpot {
  roomId: string;
  control: HTMLElement;
}

const REFRESH_MS = 20000;
// How long the card a phone message leads to is kept in view while the page above it still loads.
const LINK_SETTLE_MS = 4000;
const NOTICE_MS = 8000;
/** A notice that stays while the sensors still ask goes after ten minutes. */
const STAY_MS = 600000;
/** The icon of what a room whose window is needed says about itself. */
const OWN_ICON: Record<string, string> = {
  ok: 'mdi:check-circle-outline',
  air: 'mdi:bell-sleep-outline',
  air_briefly: 'mdi:bell-sleep-outline',
  keep_closed: 'mdi:window-closed-variant',
  wait: 'mdi:window-closed-variant',
};
const FOCUSABLE = 'button:not([disabled]), select:not([disabled]), input:not([disabled]), ha-switch, summary';
const SNOOZE_HOURS = [1, 2, 4, 8];
/** What a card says while another card of its request acts for it, by what runs there. */
const WAITING_FOR: Record<string, string> = {
  aired: 'Recording the airing from the card of {room}...',
  pause: 'Pausing reminders from the card of {room}...',
  resume: 'Turning reminders on again from the card of {room}...',
  own: 'Turning reminders on again for {room}...',
  end: 'Ending the airing from the card of {room}...',
};

/** The locale numbers are written in, by the number format of the user's profile. */
const numberLocale = (hass: HomeAssistant | undefined): string | string[] | undefined => {
  const locale = hass?.locale;
  switch (locale?.number_format) {
    case 'comma_decimal': return ['en-US', 'en'];
    case 'decimal_comma': return ['de', 'es', 'it'];
    case 'space_comma': return ['fr', 'sv', 'cs'];
    case 'system': return undefined;
    default: return locale?.language || hass?.language || 'en';
  }
};
const HEATING_DOMAINS = ['climate', 'switch', 'input_boolean', 'binary_sensor'];

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value));

/**
 * Air advice per room on the dashboard, with its settings.
 * Renders nothing until the first answer, so a home without rooms or an
 * older integration never shows an empty frame.
 */
export class AirAdviceSection extends LitElement {
  @property({ attribute: false }) public hass!: HomeAssistant;
  @state() private _overview: AirOverview | null = null;
  @state() private _error = '';
  /**
   * Turn on did not work: said with its button until it is pressed again or
   * the advice is on. The refresh that follows does not take it away, as
   * nobody has to have been looking just then.
   */
  @state() private _enableFailed = false;
  /**
   * A room whose advice was turned off while an action on its card ran:
   * said above the cards while its card is gone.
   */
  @state() private _gone: { id: string; name: string } | null = null;
  /** What an action that runs is doing, on the card it was pressed on. */
  @state() private _pending: Record<string, { kind: string; text: string; hours?: number }> = {};
  /** What is being sent right now, per room ('' for the whole section). */
  @state() private _busy: Record<string, boolean> = {};
  @state() private _snoozeRoom = '';
  @state() private _now = Date.now();
  @state() private _dialog = false;
  @state() private _home: AirHomeSettings | null = null;
  /** The settings as the dialog loaded them: a save changes only what differs. */
  private _base: { settings: AirHomeSettings; rooms: Record<string, AirRoomSettings> } | null = null;
  @state() private _rooms: Record<string, AirRoomSettings> = {};
  @state() private _saving = false;
  @state() private _dialogError = '';
  @state() private _confirmReset = '';
  /** The room whose learning is being forgotten right now. */
  @state() private _forgetting = '';
  @state() private _forgotten: string[] = [];
  /** Rooms Forget found nothing learned for. */
  @state() private _nothingLearned: string[] = [];
  /** A notice with a `state` stays while the room shows that state. */
  @state() private _notices: Record<string, { text: string; error?: boolean; info?: boolean; state?: string }> = {};
  @state() private _dirty = false;
  @state() private _confirmDiscard = false;
  @state() private _expandRoom = '';
  /** Rooms whose "aired through" list shows every room, not only the neighbours. */
  @state() private _allVia: string[] = [];
  // Per room, the rooms ticked under Aired through when the settings opened
  // or since: they stay listed until the settings close, also once unticked.
  private _viaKept: Record<string, string[]> = {};
  /** The room a phone message was tapped for, until its card was shown. */
  private _linked: string | null = null;
  /** Ends keeping that card in view. */
  private _linkSettled?: () => void;
  @state() private _testing = false;
  @state() private _testResult: { text: string; error?: boolean; info?: boolean; everyPhone?: boolean } | null = null;
  /** Said to a screen reader in the settings: that it is saving, and what Forget did. */
  @state() private _dialogStatus = '';
  /** The room whose Forget did not work, so the error shows next to it. */
  @state() private _forgetError = '';
  /** Cards whose mould chip shows what the risk means. */
  @state() private _mouldOpen: string[] = [];
  private _changedRooms = new Set<string>();
  /** The order of the cards as last shown, kept while someone works in the list. */
  private _order: string[] = [];
  private _focusInGrid = false;
  private _pointerInGrid = false;
  private _noticeTimers = new Map<string, number>();
  private _opener: HTMLElement | null = null;
  /** The room the settings were opened for, to return to when its button is gone. */
  private _openerRoom = '';
  /** Where the keyboard was when the dialog asked to discard the changes. */
  private _discardFrom: HTMLElement | null = null;
  private _timer?: number;
  private _unsupported = false;
  /** The load of the advice under way: who asks meanwhile waits for its answer. */
  private _loadRun: Promise<void> | null = null;
  /** First loads that failed: a new failure is read out again. */
  @state() private _failures = 0;
  // Try again was pressed and its answer is not in yet.
  @state() private _retrying = false;

  static styles = css`
    :host { display: block; --shs-primary: #4361ee; }
    .section { margin-bottom: 32px; }
    .section-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 0 12px; }
    .section-title { font-size: 16px; font-weight: 600; color: var(--primary-text-color); margin: 0; }
    .section-title:focus { outline: none; }
    .section-title:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; border-radius: 4px; }
    .head-side { display: flex; align-items: center; gap: 8px; min-width: 0; }
    .outdoor {
      display: inline-flex; align-items: center; gap: 6px; min-width: 0;
      padding: 5px 11px; border-radius: 999px; border: 1px solid var(--divider-color);
      background: var(--card-background-color); color: var(--secondary-text-color);
      font: inherit; font-size: 12.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .outdoor ha-icon { --mdc-icon-size: 15px; flex: 0 0 auto; }
    .outdoor span { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
    .outdoor .narrow { display: none; }
    button.outdoor { cursor: pointer; }
    .outdoor.missing { color: #92400e; border-color: color-mix(in srgb, #f59e0b 45%, var(--divider-color)); background: color-mix(in srgb, #f59e0b 9%, var(--card-background-color)); }
    /* Its copy for a phone, see the rule at 480 px. */
    .outdoor.below { display: none; }
    .icon-btn {
      display: grid; place-items: center; width: 34px; height: 34px; flex: 0 0 34px;
      border: 1px solid var(--divider-color); border-radius: 10px;
      background: var(--card-background-color); color: var(--secondary-text-color); cursor: pointer;
    }
    .icon-btn:hover { color: var(--shs-primary); border-color: var(--shs-primary); }
    .icon-btn ha-icon { --mdc-icon-size: 18px; }
    button:focus-visible, select:focus-visible, input:focus-visible, summary:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; }

    .note {
      display: flex; align-items: center; gap: 12px; padding: 14px 16px;
      border: 1px solid var(--divider-color); border-radius: var(--ha-card-border-radius, 12px);
      background: var(--card-background-color); color: var(--secondary-text-color); font-size: 13px; line-height: 1.5;
    }
    .note ha-icon { --mdc-icon-size: 20px; color: var(--shs-primary); flex: 0 0 auto; }
    .note span { flex: 1; min-width: 0; }

    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px; }
    /* An empty status region keeps its place but adds no gap. */
    .room > div[role="status"]:empty { margin-top: -10px; }
    .room {
      display: flex; flex-direction: column; gap: 10px; padding: 16px;
      border: 1px solid var(--divider-color); border-radius: var(--ha-card-border-radius, 12px);
      background: var(--card-background-color); min-width: 0;
    }
    .room-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
    .room-name {
      margin: 0; min-width: 0; font-size: 14px; font-weight: 600; line-height: 1.4; color: var(--primary-text-color);
      display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere;
    }
    /* A long label wraps instead of pushing the room name off a narrow card. */
    .badge {
      flex: 0 1 auto; max-width: 62%; padding: 3px 10px; border-radius: 12px; font-size: 11.5px; font-weight: 600;
      line-height: 1.35; text-align: center; text-wrap: balance; overflow-wrap: break-word;
    }
    .badge.good { color: #166534; background: rgba(34, 197, 94, 0.14); }
    .badge.warn { color: #92400e; background: rgba(245, 158, 11, 0.16); }
    .badge.urgent { color: #b91c1c; background: rgba(239, 68, 68, 0.14); }
    .badge.info { color: #0369a1; background: rgba(14, 165, 233, 0.14); }
    .badge.active { color: color-mix(in srgb, var(--shs-primary) 78%, black); background: color-mix(in srgb, var(--shs-primary) 13%, transparent); }
    .badge.muted { color: color-mix(in srgb, var(--primary-text-color) 78%, transparent); background: var(--secondary-background-color); }
    :host([dark]) .badge.good { color: #4ade80; }
    :host([dark]) .badge.warn, :host([dark]) .chip.raised, :host([dark]) .outdoor.missing { color: #fbbf24; }
    :host([dark]) .badge.urgent, :host([dark]) .chip.high { color: #f87171; }
    :host([dark]) .badge.info { color: #38bdf8; }
    :host([dark]) .badge.active { color: #93a5fb; }
    .headline { margin: 0; font-size: 15px; font-weight: 600; line-height: 1.4; color: var(--primary-text-color); }
    .why { margin: 0; font-size: 13px; line-height: 1.5; color: var(--secondary-text-color); }
    .hint { display: flex; align-items: flex-start; gap: 7px; margin: 0; font-size: 12.5px; line-height: 1.5; color: var(--secondary-text-color); }
    .hint ha-icon { --mdc-icon-size: 15px; flex: 0 0 auto; margin-top: 2px; }
    .hint.dries ha-icon { color: #16a34a; }
    .hint.moistens ha-icon { color: #d97706; }
    .progress { height: 6px; border-radius: 999px; background: var(--secondary-background-color); overflow: hidden; }
    .progress > span { display: block; height: 100%; border-radius: 999px; background: var(--shs-primary); transition: width 0.6s ease; }
    .progress.good > span { background: #22c55e; }
    .progress.warn > span { background: #f59e0b; }
    .progress.urgent > span { background: #ef4444; }
    .progress.info > span { background: #0ea5e9; }
    .status { display: flex; align-items: flex-start; gap: 7px; margin: 0; padding: 8px 10px; border-radius: 9px; font-size: 12.5px; line-height: 1.45; color: var(--primary-text-color); background: color-mix(in srgb, var(--shs-primary) 9%, transparent); }
    .status ha-icon { --mdc-icon-size: 15px; flex: 0 0 auto; margin-top: 1px; color: var(--shs-primary); }
    /* The sentence keeps the text colour: red as small text on its own tint is too faint to read. */
    .status.error { background: color-mix(in srgb, var(--error-color, #ef4444) 10%, transparent); }
    .status.error ha-icon { color: var(--error-color, #ef4444); }
    .status.info { background: color-mix(in srgb, #0ea5e9 10%, transparent); }
    .status.warn { background: color-mix(in srgb, #f59e0b 12%, transparent); }
    .status.warn ha-icon { color: #d97706; }
    .status.info ha-icon { color: #0284c7; }
    .status.pending { color: var(--primary-text-color); background: color-mix(in srgb, var(--secondary-text-color) 8%, transparent); }
    .status .spinner { margin-top: 2px; }
    .room-name:focus { outline: none; }
    .room-name:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; border-radius: 4px; }
    /* Text that takes the focus so a screen reader reads it: a ring only
       for the keyboard, like the room names. */
    .forget-done:focus { outline: none; }
    .forget-done:focus-visible,
    [data-air-gone]:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; border-radius: 4px; }
    .status[data-air-gone] { margin-bottom: 12px; font-size: 13px; }
    .status[data-air-gone]:focus-visible { border-radius: 9px; }
    /* The link reads on with the sentence; its focus ring stays clear of the full stop before it. */
    .status[data-air-gone] .link { font-size: inherit; }
    .status[data-air-gone] .link:focus-visible { outline-offset: 0; }
    .note.stale { margin-bottom: 12px; color: var(--primary-text-color); border-color: color-mix(in srgb, #f59e0b 45%, var(--divider-color)); background: color-mix(in srgb, #f59e0b 8%, var(--card-background-color)); }
    .note.stale ha-icon { color: #d97706; }
    .failed-text { display: flex; align-items: center; gap: 12px; margin: 0; min-width: 0; }
    /* Turn on did not work: said on a line of its own under the sentence and its button. */
    .note.enable-failed { flex-wrap: wrap; }
    .note.enable-failed .status { flex: 1 1 100%; }
    .note.failed-note { flex-wrap: wrap; }
    .note.failed-note .failed-text { flex: 1 1 200px; }
    .note.failed-note .btn { margin-left: auto; }
    /* Where the browser can, the last line is not a word on its own. */
    .progress-label { margin: -4px 0 0; font-size: 12px; color: var(--secondary-text-color); text-wrap: pretty; }
    /* A label named in a sentence, such as "Aired enough", does not break in two. */
    .quoted { white-space: nowrap; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; }
    .chip {
      display: inline-flex; align-items: center; gap: 5px; padding: 4px 10px; border-radius: 999px;
      background: var(--secondary-background-color); color: var(--primary-text-color); font-size: 12px; white-space: nowrap;
    }
    .chip ha-icon { --mdc-icon-size: 14px; color: var(--secondary-text-color); }
    ha-entity-picker { display: block; width: 100%; --mdc-theme-primary: var(--shs-primary); }
    .route-now { margin-left: 4px; font-size: 11.5px; color: var(--secondary-text-color); }
    .chip ha-icon.co2 { --mdc-icon-size: 18px; margin: -2px -1px; }
    .chip small { font-size: 11px; color: var(--secondary-text-color); }
    .chip.raised { color: #92400e; background: rgba(245, 158, 11, 0.14); }
    .chip.high { color: #b91c1c; background: rgba(239, 68, 68, 0.13); }
    .chip.raised ha-icon, .chip.high ha-icon { color: inherit; }
    .facts { display: flex; flex-wrap: wrap; gap: 4px 14px; padding-top: 10px; border-top: 1px solid var(--divider-color); font-size: 12px; color: var(--secondary-text-color); }
    .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: auto; }
    /* Which other rooms the buttons below count for: sits with them at the bottom. */
    .scope { display: flex; align-items: flex-start; gap: 7px; margin: auto 0 0; font-size: 12.5px; line-height: 1.5; color: var(--secondary-text-color); }
    .scope ha-icon { --mdc-icon-size: 15px; flex: 0 0 auto; margin-top: 2px; }
    .scope + .actions { margin-top: 0; }
    .btn {
      display: inline-flex; align-items: center; gap: 6px; padding: 7px 12px; border-radius: 9px;
      border: 1px solid var(--divider-color); background: transparent; color: var(--primary-text-color);
      font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer;
    }
    .btn:hover { border-color: var(--shs-primary); color: var(--shs-primary); }
    .btn.primary { border-color: var(--shs-primary); background: var(--shs-primary); color: #fff; }
    .btn.primary:hover { background: color-mix(in srgb, var(--shs-primary) 88%, black); color: #fff; }
    .btn.danger:hover { border-color: var(--error-color, #ef4444); color: var(--error-color, #ef4444); }
    .btn:disabled, .btn[aria-disabled="true"] { opacity: 0.5; cursor: default; }
    /* Saving is the very thing to read on it, so it stays at full strength. */
    .btn.primary[aria-disabled="true"] { opacity: 1; }
    /* So is the button that was pressed: its spinner says it is working. */
    .btn[aria-disabled="true"]:has(.spinner) { opacity: 1; }
    .btn.primary[aria-disabled="true"]:hover { background: var(--shs-primary); }
    .spinner { flex: 0 0 auto; width: 12px; height: 12px; border: 2px solid currentColor; border-right-color: transparent; border-radius: 50%; animation: shs-air-spin 0.8s linear infinite; }
    @keyframes shs-air-spin { to { transform: rotate(360deg); } }
    .sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
    .chip-toggle { border: 0; font: inherit; font-size: 12px; cursor: pointer; }
    .chip-toggle:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; }
    .chip-toggle .more { --mdc-icon-size: 14px; margin-right: -3px; }
    .forget-error { margin: 8px 0 0; }
    .btn ha-icon { --mdc-icon-size: 15px; }
    .snooze-row { display: grid; gap: 6px; margin-top: auto; font-size: 12px; color: var(--secondary-text-color); container-type: inline-size; }
    .snooze-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .snooze-choices { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
    .snooze-choices .btn { justify-content: center; gap: 4px; padding: 6px 4px; text-align: center; }
    .snooze-choices .spinner { width: 10px; height: 10px; }
    /* Narrow, as on a phone: two by two, so a label keeps one line, also with the spinner. */
    @container (max-width: 360px) {
      .snooze-choices { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    .link { padding: 4px 2px; border: 0; background: transparent; color: var(--shs-primary); font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer; }
    .link:hover { text-decoration: underline; }
    .hint .own-on, .hint [data-contact-settings] { display: block; padding: 2px 0; text-align: start; }
    .link[aria-disabled="true"] { opacity: .55; cursor: progress; }
    :host([dark]) .link { color: #93a5fb; }
    .section-error { margin-bottom: 12px; }

    .backdrop { position: fixed; inset: 0; z-index: 20; display: grid; place-items: center; padding: 20px; background: rgba(15, 23, 42, 0.56); }
    .dialog:focus { outline: none; }
    .dialog {
      display: flex; flex-direction: column; width: min(100%, 620px); max-height: min(820px, 92vh);
      /* A phone browser with its toolbar showing: the height that is left. */
      max-height: min(820px, calc(100dvh - 40px));
      border: 1px solid var(--divider-color); border-radius: 16px; background: var(--card-background-color);
      color: var(--primary-text-color); box-shadow: 0 22px 64px rgba(0, 0, 0, 0.34);
    }
    .dialog-head { display: flex; align-items: flex-start; gap: 12px; padding: 18px 20px 15px; border-bottom: 1px solid var(--divider-color); }
    .dialog-head h2 { margin: 0; font-size: 16px; font-weight: 700; line-height: 1.3; }
    /* Under the title, in the part that scrolls: a phone keeps its height for the settings. */
    .dialog-intro { margin: 12px 0 0; font-size: 12.5px; line-height: 1.45; color: var(--secondary-text-color); }
    .dialog-head div { flex: 1; min-width: 0; }
    .dialog-close { display: grid; place-items: center; width: 36px; height: 36px; flex: 0 0 36px; margin: -6px -8px 0 0; padding: 0; border: 0; border-radius: 10px; background: transparent; color: var(--secondary-text-color); cursor: pointer; }
    .dialog-close:hover { background: var(--secondary-background-color); color: var(--primary-text-color); }
    .dialog-close[aria-disabled="true"] { opacity: 0.5; cursor: default; }
    .dialog-close[aria-disabled="true"]:hover { background: transparent; color: var(--secondary-text-color); }
    .dialog-body { flex: 1; overflow-y: auto; padding: 4px 20px 18px; }
    .dialog-foot { display: flex; align-items: center; justify-content: flex-end; gap: 10px; padding: 14px 20px; border-top: 1px solid var(--divider-color); }
    .dialog-foot .error { flex: 1; margin: 0; }
    .dialog-foot .discard { flex: 1; margin: 0; font-size: 13px; color: var(--primary-text-color); }
    .group { padding: 16px 0; border-bottom: 1px solid var(--divider-color); }
    .group:last-child { border-bottom: 0; padding-bottom: 0; }
    .group h3 { margin: 0 0 4px; font-size: 13.5px; font-weight: 700; }
    .group > p { margin: 0 0 12px; font-size: 12.5px; line-height: 1.5; color: var(--secondary-text-color); }
    .group > p.status { color: var(--primary-text-color); }
    /* Laid out like Home Assistant's own fields, so its entity picker fits in. */
    .field { display: grid; margin-top: 16px; min-width: 0; }
    .field > label, .field > span.label { margin: 0 0 8px; font-size: 14px; line-height: 1.4; color: var(--primary-text-color); }
    .field .help { display: block; margin: 4px 16px 0; font-size: 12px; line-height: 1.4; color: var(--secondary-text-color); }
    .field .help .line { display: block; }
    /* A group of tick boxes: its label, help and boxes line up on the left. */
    .field.choices > span.label { margin-bottom: 2px; }
    .field.choices > .help { margin: 0 0 6px; }
    .field.choices .checks { margin-top: 0; }
    .field .via-more { justify-self: start; }
    .field select, .field input[type="number"], .field input[type="time"] {
      width: 100%; min-height: 56px; box-sizing: border-box; margin: 0; padding: 0 16px;
      border: 0; border-bottom: 1px solid var(--ha-color-border-neutral-loud, var(--input-idle-line-color, var(--secondary-text-color)));
      border-radius: var(--ha-border-radius-sm, 4px) var(--ha-border-radius-sm, 4px) 0 0;
      background: var(--ha-color-form-background, var(--input-fill-color, var(--secondary-background-color)));
      color: var(--primary-text-color); font: inherit; font-size: 16px;
    }
    /* Its own arrow, set in from the edge as on the entity pickers. */
    .field select {
      appearance: none; -webkit-appearance: none; padding-right: 44px;
      background-image: linear-gradient(45deg, transparent 50%, var(--secondary-text-color) 50%), linear-gradient(135deg, var(--secondary-text-color) 50%, transparent 50%);
      background-position: right 22px center, right 17px center;
      background-size: 5px 5px; background-repeat: no-repeat;
    }
    /* High contrast drops background images: the browser's own arrow then. */
    @media (forced-colors: active) {
      .field select { appearance: auto; -webkit-appearance: auto; background-image: none; padding-right: 16px; }
      .progress { border: 1px solid CanvasText; }
      .progress > span { forced-color-adjust: none; background: Highlight; }
      /* Badges, chips and notices keep their outline; the mould chip looks like a button. */
      .badge, .chip, .status, .tag { border: 1px solid CanvasText; }
      .test-row .status.sending { border: none; }
      .chip-toggle { border: 1px solid ButtonText; }
    }
    /* A text field shows the focus on its line; a box keeps the ring, as it has no line. */
    .field select:focus-visible, .field input:not([type="checkbox"]):focus-visible { outline: none; border-bottom: 2px solid var(--shs-primary); }
    .test-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; margin-top: 16px; }
    .test-row .status { flex: 1 1 220px; margin: 0; }
    .test-row .status.sending { background: none; padding: 0; color: var(--secondary-text-color); }
    .status.failed-phones { margin-top: 16px; }
    .status.failed-phones:focus { outline: none; }
    .status.failed-phones:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; }
    .switch-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-top: 10px; font-size: 13px; }
    .switch-row small { display: block; margin-top: 2px; font-size: 11.5px; line-height: 1.4; color: var(--secondary-text-color); }
    .checks { display: grid; gap: 2px; margin-top: 10px; }
    .phones-help { display: block; margin: 6px 0 0; font-size: 12px; line-height: 1.4; color: #92400e; }
    :host([dark]) .phones-help { color: #fbbf24; }
    /* Nothing can change while the settings are being saved. */
    .dialog-body[inert] { opacity: .6; }
    .check { display: flex; align-items: center; gap: 10px; min-height: 32px; font-size: 13px; cursor: pointer; }
    .check input { width: 18px; height: 18px; flex: 0 0 auto; }
    .check input { accent-color: var(--shs-primary); margin: 0; }
    .check span { min-width: 0; overflow-wrap: anywhere; }
    .check input:disabled { cursor: not-allowed; }
    .check input:disabled + span { color: var(--secondary-text-color); }
    .check:has(input:disabled) { cursor: not-allowed; }
    .gone { margin-left: 4px; font-size: 11.5px; font-weight: 600; color: #92400e; }
    .gone-name { color: #92400e; }
    :host([dark]) .gone, :host([dark]) .gone-name { color: #fbbf24; }
    /* Above the boxes: under the help of a group, or under the field before it. */
    .limit { display: grid; margin: 8px 0 0; font-size: 12px; line-height: 1.4; color: var(--secondary-text-color); }
    /* The longest text, unseen, keeps the height of the line the same. */
    .limit > span { grid-area: 1 / 1; }
    .limit-room { visibility: hidden; }
    .field.choices > .limit { margin: 0 0 6px; }
    .limit:empty, .field.choices > .limit:empty { margin: 0; }
    .limit.full { color: #92400e; }
    :host([dark]) .limit.full { color: #fbbf24; }
    .sub { margin: 12px 0 0; font-size: 12px; font-weight: 600; color: var(--secondary-text-color); }
    .muted { font-size: 12px; line-height: 1.5; color: var(--secondary-text-color); }
    details.room-settings { margin-top: 8px; border: 1px solid var(--divider-color); border-radius: 10px; }
    details.room-settings summary { display: flex; align-items: center; gap: 8px; padding: 10px 12px; font-size: 13px; font-weight: 600; cursor: pointer; list-style: none; }
    details.room-settings summary::-webkit-details-marker { display: none; }
    /* Opened from a card or a refused save: the whole room stays in view. */
    details.room-settings summary { scroll-margin-top: 12px; }
    details.room-settings summary .muted { margin-left: auto; font-weight: 400; }
    .tag { flex: 0 0 auto; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; white-space: nowrap; }
    .tag.warn { color: #92400e; background: rgba(245, 158, 11, 0.16); }
    .tag.info { color: #0369a1; background: rgba(14, 165, 233, 0.14); }
    :host([dark]) .tag.warn { color: #fbbf24; }
    :host([dark]) .tag.info { color: #38bdf8; }
    summary .name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .via-more { margin-top: 4px; }
    details.room-settings[open] summary { border-bottom: 1px solid var(--divider-color); }
    details.room-settings summary ha-icon { --mdc-icon-size: 18px; transition: transform 0.15s ease; }
    details.room-settings[open] summary ha-icon { transform: rotate(90deg); }
    .room-body { padding: 4px 12px 14px; }

    @media (max-width: 760px) {
      .grid { grid-template-columns: 1fr; }
      .btn, .snooze-row .btn { min-height: 40px; }
      .room .actions .btn { flex: 1 1 auto; justify-content: center; }
      .link { min-height: 40px; }
      .check { min-height: 44px; }
      .chip-toggle { min-height: 30px; }
      .icon-btn, .dialog-close { width: 40px; height: 40px; flex-basis: 40px; }
      details.room-settings summary { flex-wrap: wrap; }
      details.room-settings summary .muted { flex-basis: 100%; margin-left: 26px; }
      /* A message or question above the buttons, over the full width: next
         to them it would be a column of a few words a line. */
      .dialog-foot { flex-wrap: wrap; }
      .dialog-foot .error, .dialog-foot .discard { flex-basis: 100%; }
      /* Read out, not shown: the same as .sr-only, at phone width only. */
      .outdoor .wide { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
      .outdoor .narrow { display: inline; }
    }
    @media (max-width: 480px) {
      /* Next to a long title there is no room for the outdoor reading, and
         none for the sentence that it is unknown: a number would be cut. It
         gets the line under the title, in full. That is its copy after the
         cog, so it is reached in the order it is shown. */
      .section-header:has(.outdoor) { display: grid; grid-template-columns: minmax(0, 1fr) auto; row-gap: 8px; }
      .head-side .outdoor { display: none; }
      .outdoor.below { display: inline-flex; grid-column: 1 / -1; justify-self: start; max-width: 100%; }
    }
    @media (prefers-reduced-motion: reduce) {
      .progress > span { transition: none; }
      .spinner { animation: none; border-right-color: currentColor; opacity: 0.6; }
    }
  `;

  connectedCallback(): void {
    super.connectedCallback();
    // Seen before the picker itself acts on it: whether its list was open.
    this.renderRoot?.addEventListener('keydown', this._keyCapture, true);
    void this._load();
    this._timer = window.setInterval(() => {
      this._now = Date.now();
      if (!document.hidden && !this._dialog) void this._load();
    }, REFRESH_MS);
    document.addEventListener('visibilitychange', this._onVisible);
    // Home Assistant says so when the address changes while the panel is open.
    window.addEventListener('location-changed', this._onLocation);
    this._onLocation();
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    this.renderRoot?.removeEventListener('keydown', this._keyCapture, true);
    if (this._timer) window.clearInterval(this._timer);
    this._timer = undefined;
    document.removeEventListener('visibilitychange', this._onVisible);
    window.removeEventListener('location-changed', this._onLocation);
    this._linkSettled?.();
    for (const timer of this._noticeTimers.values()) window.clearTimeout(timer);
    this._noticeTimers.clear();
  }

  /**
   * Back on the page, from another app or a phone that was locked: the
   * cards catch up at once instead of at the next refresh, so a card does
   * not ask to air a room that was aired from a phone message meanwhile.
   */
  private _onVisible = (): void => {
    if (document.hidden) return;
    this._now = Date.now();
    if (!this._dialog) void this._load();
  };

  /**
   * A phone message was tapped: the panel opens with the room in its
   * address (`?air=<room>`). The room is taken from the address once, so
   * coming back to the Dashboard later does not jump to it again.
   */
  private _onLocation = (): void => {
    const room = airLinkedRoom(window.location.search);
    if (room === null) return;
    this._linked = room;
    window.history.replaceState(window.history.state, '', `${window.location.pathname}${airWithoutLink(window.location.search)}${window.location.hash}`);
    void this._showLinked();
  };

  /**
   * Bring the card of the room a message was tapped for into view, with the
   * keyboard on its name. A room whose advice was turned off since gets the
   * line that says so; the section and its title when the room is gone.
   * While the settings are open the page behind them stays as it is: the
   * card is shown once they close.
   * The devices above may still be loading, so the card is put back in
   * view when the page grows, until it settles, the user scrolls or
   * presses something, or the card or the line is no longer shown.
   */
  private async _showLinked(): Promise<void> {
    if (this._linked === null || !this._overview || this._dialog) return;
    const roomId = this._linked;
    this._linked = null;
    await this.updateComplete;
    const heading = roomId ? this.renderRoot.querySelector<HTMLElement>(`[data-room-heading="${CSS.escape(roomId)}"]`) : null;
    let target = heading?.closest<HTMLElement>('[data-room-card]') ?? null;
    let focus = heading;
    const off = heading ? undefined : this._overview?.rooms.find(room => room.room_id === roomId && !room.settings.enabled);
    if (off && this._overview?.settings.enabled) {
      this._gone = { id: off.room_id, name: off.room_name };
      await this.updateComplete;
      target = focus = this.renderRoot.querySelector<HTMLElement>('[data-air-gone]');
    }
    target ??= this.renderRoot.querySelector<HTMLElement>('.section-header');
    focus ??= this.renderRoot.querySelector<HTMLElement>('h2.section-title');
    if (!target) return;
    // Only while it is still shown: a card or a line that went away in the
    // meantime takes up no room, and the page is not moved to where it was.
    const show = (): void => { if (target.offsetHeight) target.scrollIntoView({ block: 'center' }); };
    show();
    focus?.focus({ preventScroll: true });
    this._linkSettled?.();
    // A click counts too: a screen reader or voice control presses a button
    // without a pointer or a key event.
    const moves = ['wheel', 'touchstart', 'pointerdown', 'keydown', 'click'];
    const page = (this.getRootNode() as ShadowRoot).host ?? document.body;
    const observer = new ResizeObserver(show);
    const settled = (): void => {
      observer.disconnect();
      window.clearTimeout(timer);
      for (const move of moves) window.removeEventListener(move, settled, true);
      this._linkSettled = undefined;
    };
    const timer = window.setTimeout(settled, LINK_SETTLE_MS);
    for (const move of moves) window.addEventListener(move, settled, { capture: true, passive: true });
    observer.observe(page);
    this._linkSettled = settled;
  }

  protected willUpdate(): void {
    this.toggleAttribute('dark', Boolean(this.hass?.themes?.darkMode));
    // Turned on after all, here or elsewhere: nothing failed any more.
    if (this._enableFailed && this._overview?.settings.enabled) this._enableFailed = false;
  }

  private _t(source: string, variables: Record<string, string | number> = {}): string {
    return panelText(this.hass, source, variables);
  }

  private _p(phrase: AirPhrase | null): string {
    if (!phrase) return '';
    const [source, variables = {}] = phrase;
    const filled: Record<string, string | number> = {};
    // Names become a list; {time} is a moment, shown as a clock time.
    for (const [key, item] of Object.entries(variables)) {
      filled[key] = Array.isArray(item) ? this._list(item) : key === 'time' ? this._time(String(item)) : item;
    }
    return this._t(source, filled);
  }

  /** A sentence with each label it quotes kept on one line. */
  private _q(text: string): (TemplateResult | string)[] {
    return airQuoted(text).map(part => (part.label ? html`<span class="quoted">${part.text}</span>` : part.text));
  }

  /** Room names joined as the language the panel is shown in does: "Kitchen and Hall". */
  private _list(names: string[]): string {
    return airList(names, panelLanguage(this.hass));
  }

  /** After a label: French puts a space before the colon. */
  private _colon(): string {
    return panelLanguage(this.hass) === 'fr' ? ' : ' : ': ';
  }

  /** Numbers as the user's Home Assistant profile writes them. */
  private _number = (value: number, digits: number): string =>
    value.toLocaleString(numberLocale(this.hass), {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
      useGrouping: this.hass?.locale?.number_format !== 'none',
    });

  private _load(retry = false): Promise<void> {
    if (this._unsupported || !this.hass) return Promise.resolve();
    // Try again while the refresh behind it is under way: that answer counts
    // for the press, and only a press makes the button show it is busy.
    if (retry && !this._overview) this._retrying = true;
    // Asked while a load is under way: the answer on its way counts, and
    // the caller waits for it, so what it says next matches the cards.
    if (!this._loadRun) this._loadRun = this._fetch().finally(() => { this._loadRun = null; });
    return this._loadRun;
  }

  private async _fetch(): Promise<void> {
    // The first load failed before: once it works, from Try again or from
    // the next refresh, that note and its button are gone.
    const recovering = !this._overview && Boolean(this._error);
    try {
      const overview = await this.hass.callWS<AirOverview>({ type: 'smarthomeshop/air' });
      const spot = this._focusSpot();
      // Try again was pressed, or the keyboard is on it: only then does the
      // keyboard move on. Advice that comes back by itself leaves the focus
      // and the scroll position of the page as they are.
      const onRetry = this._retrying || Boolean(this.shadowRoot?.activeElement?.hasAttribute('data-air-retry'));
      this._overview = overview;
      this._now = Date.now();
      this._error = '';
      this._pruneNotices();
      this._keepFocus(spot);
      // A tapped message is waiting for its card. Advice that only comes
      // back by itself, after the first load failed, leaves the page where
      // the user is by now, as it leaves the keyboard.
      if (recovering && !onRetry) this._linked = null;
      void this._showLinked();
      if (recovering && onRetry) {
        // Try again is gone with its note: the keyboard goes to the settings
        // button, or to the heading for those who cannot open the settings.
        void this.updateComplete.then(() => {
          if (this._focusLost()) (this.renderRoot.querySelector<HTMLElement>('[data-air-settings]') ?? this.renderRoot.querySelector<HTMLElement>('h2.section-title'))?.focus();
        });
      }
    } catch (error: any) {
      if (error?.code === 'unknown_command') this._unsupported = true;
      else if (this._overview) this._error = this._t('Could not refresh the air advice.');
      else if (this._retrying) {
        // Read out again, in words of its own.
        this._error = this._t('Still could not load the air advice.');
        this._failures += 1;
      } else if (!this._error) {
        // The refresh behind it that keeps failing changes nothing on
        // screen, so a screen reader does not hear it every 20 seconds.
        this._error = this._t('Could not load the air advice.');
      }
    } finally {
      this._retrying = false;
    }
  }

  private async _act(
    key: string,
    message: Record<string, unknown>,
    notice?: (overview: AirOverview) => string | { text: string; stay: boolean },
    others: string[] = [],
  ): Promise<void> {
    const roomId = typeof message.room_id === 'string' ? message.room_id : '';
    // One request at a time for the room and every room it counts for, so a
    // second card of the same request cannot record or pause it again;
    // other rooms stay usable meanwhile.
    const scope = roomId || key;
    const scopes = [scope, ...others.filter(other => other !== scope)];
    if (scopes.some(item => this._busy[item])) return;
    // What failed before is tried again, or left for something else.
    if (roomId && this._notices[roomId]?.error) this._clearNotice(roomId);
    if (!roomId) this._enableFailed = false;
    const spot = this._focusSpot();
    this._busy = { ...this._busy, ...Object.fromEntries(scopes.map(item => [item, true])) };
    this._gone = null;
    if (roomId) this._pending = { ...this._pending, [roomId]: this._pendingText(message, roomId) };
    const name = this._overview?.rooms.find(room => room.room_id === roomId)?.room_name ?? '';
    try {
      const overview = await this.hass.callWS<AirOverview>(message);
      this._overview = overview;
      this._now = Date.now();
      this._error = '';
      this._pruneNotices();
      if (notice && roomId) {
        const said = notice(overview);
        if (typeof said === 'string') this._notice(roomId, said);
        else this._notice(roomId, said.text, false, false, said.stay);
      }
      // The other rooms it counted for: a notice of an earlier action there
      // no longer holds, for example "paused" after Resume on this card.
      for (const other of others) this._clearNotice(other);
      if (roomId) this._goneCheck(roomId, name);
    } catch (error: any) {
      // Said once the card shows what is true now.
      let later: (() => void) | null = null;
      // Said on the card itself, where the button was pressed.
      if (roomId && error?.code === 'window_open') {
        this._notice(roomId, this._t('The window is still open. This airing is recorded automatically once it is closed.'), false, true);
      } else if (roomId && error?.code === 'airing_goes_on') {
        // A window contact reported this airing since the card was shown:
        // there was one, and it goes on.
        this._notice(roomId, this._t('A window contact now confirms this airing. It is still going on.'), false, true);
      } else if (roomId && error?.code === 'not_found' && message.type === 'smarthomeshop/air/end_airing') {
        // The airing on the card is over. When another began meanwhile, the
        // card shows that one after the refresh, and says so.
        const shown = typeof message.started === 'string' ? message.started : '';
        later = () => {
          const now = this._overview?.rooms.find(room => room.room_id === roomId)?.advice?.airing?.started;
          this._notice(roomId, now && shown && now !== shown
            ? this._t('That airing had already ended. The card now shows a newer airing.')
            : this._t('This airing has already ended.'), false, true);
        };
      } else if (roomId && error?.code === 'not_found'
        && (message.type === 'smarthomeshop/air/snooze' || message.type === 'smarthomeshop/air/mark_aired')) {
        // The advice of this room was switched off in the meantime.
        this._notice(roomId, this._t('Air advice was turned off for this room.'), false, true);
      } else if (roomId) this._notice(roomId, this._t('That did not work. Try again in a moment.'), true);
      // The one action without a card, Turn on: said with its button, where
      // the refresh below does not take it away.
      else this._enableFailed = true;
      // The card may show an old state now: fetch what is true.
      void this._load().then(() => {
        later?.();
        if (roomId) this._holdError(roomId);
        if (roomId) this._goneCheck(roomId, name);
      });
    } finally {
      const rest = { ...this._busy };
      for (const item of scopes) delete rest[item];
      this._busy = rest;
      if (roomId) {
        const { [roomId]: _done, ...waiting } = this._pending;
        this._pending = waiting;
      }
      if (this._snoozeRoom === roomId) this._snoozeRoom = '';
      this._keepFocus(spot);
    }
  }

  /**
   * The card of a room went away with its advice, turned off on another
   * screen: say so above the cards, and put the keyboard there when it was
   * on that card. With the advice of the home off, the section says that.
   */
  private _goneCheck(roomId: string, name: string): void {
    const overview = this._overview;
    if (!name || !overview?.settings.enabled || overview.rooms.some(room => room.room_id === roomId && room.settings.enabled)) return;
    this._gone = { id: roomId, name };
    void this.updateComplete.then(() => {
      if (this._focusLost()) this.renderRoot.querySelector<HTMLElement>('[data-air-gone]')?.focus();
    });
  }

  /** What an action says while it runs, naming the rooms it counts for. */
  private _pendingText(message: Record<string, unknown>, roomId: string): { kind: string; text: string; hours?: number } {
    const rooms = this._actionRooms(roomId);
    const say = (one: string, many: string) => rooms.length ? this._t(many, { rooms: this._list(rooms) }) : this._t(one);
    if (message.type === 'smarthomeshop/air/mark_aired') {
      return { kind: 'aired', text: say('Recording the airing...', 'Recording the airing for {rooms}...') };
    }
    if (message.type === 'smarthomeshop/air/snooze') {
      if (message.alone) {
        return { kind: 'own', text: this._t('Turning reminders on again for {rooms}...', { rooms: this._roomName(roomId) }) };
      }
      const hours = Number(message.hours);
      return hours > 0
        ? { kind: 'pause', hours, text: say('Pausing reminders...', 'Pausing reminders for {rooms}...') }
        : { kind: 'resume', text: say('Turning reminders on again...', 'Turning reminders on again for {rooms}...') };
    }
    if (message.type === 'smarthomeshop/air/end_airing') {
      if (message.aired === false) return { kind: 'notaired', text: this._t('Noting that there was no airing...') };
      // Window is closed names the rooms whose airings it ends with this one.
      const others = Array.isArray(message.room_ids) ? (message.room_ids as string[]).map(id => this._roomName(id)) : [];
      return others.length
        ? { kind: 'end', text: this._t('Ending the airing for {rooms}...', { rooms: this._list([this._roomName(roomId), ...others]) }) }
        : { kind: 'end', text: this._t('Ending the airing...') };
    }
    return { kind: 'other', text: this._t('Saving...') };
  }

  /** True when the keyboard is on nothing, for example because its button went away. */
  private _focusLost(): boolean {
    let active: Element | null = document.activeElement;
    while (active?.shadowRoot?.activeElement) active = active.shadowRoot.activeElement;
    return !active || active === document.body || active === this;
  }

  private _focusSpot(): FocusSpot | null {
    const active = this.shadowRoot?.activeElement;
    if (!(active instanceof HTMLElement)) return null;
    const card = active.closest<HTMLElement>('[data-room-card]');
    return card ? { roomId: card.dataset.roomCard || '', control: active } : null;
  }

  /**
   * After an update: when the control the keyboard was on went away or was
   * disabled, put the keyboard back on it, or else on the heading of its card.
   * When the keyboard moved somewhere else in the meantime, it stays there.
   */
  private _keepFocus(spot: FocusSpot | null): void {
    if (!spot) return;
    void this.updateComplete.then(() => {
      if (!this._focusLost()) return;
      const control = spot.control;
      const usable = control.isConnected && !(control as HTMLButtonElement).disabled && control.offsetParent !== null;
      (usable ? control : this.renderRoot.querySelector<HTMLElement>(`[data-room-heading="${CSS.escape(spot.roomId)}"]`))?.focus();
    });
  }

  /** Cards keep their place while the pointer or the keyboard is in the list. */
  private _holdOrder(focus: boolean | null, pointer: boolean | null): void {
    const before = this._focusInGrid || this._pointerInGrid;
    if (focus !== null) this._focusInGrid = focus;
    if (pointer !== null) this._pointerInGrid = pointer;
    if (before && !this._focusInGrid && !this._pointerInGrid) this.requestUpdate();
  }

  private _openSnooze(roomId: string): void {
    this._snoozeRoom = roomId;
    void this.updateComplete.then(() => this.renderRoot.querySelector<HTMLElement>('.snooze-choices .btn')?.focus());
  }

  private _closeSnooze(roomId: string): void {
    this._snoozeRoom = '';
    void this.updateComplete.then(() => this.renderRoot.querySelector<HTMLElement>(`[data-pause="${CSS.escape(roomId)}"]`)?.focus());
  }

  private _clearNotice(roomId: string): void {
    if (!this._notices[roomId]) return;
    window.clearTimeout(this._noticeTimers.get(roomId));
    this._noticeTimers.delete(roomId);
    const { [roomId]: _gone, ...rest } = this._notices;
    this._notices = rest;
  }

  /**
   * Say on the card what an action did, for a few seconds. With `stay`, for
   * as long as the room shows what it shows now. That an action failed is
   * not taken away after a few seconds: nobody has to have been looking at
   * the card just then. It goes with the next action on the card, or once
   * the card shows something else (see _holdError).
   */
  private _notice(roomId: string, text: string, error = false, info = false, stay = false): void {
    window.clearTimeout(this._noticeTimers.get(roomId));
    this._noticeTimers.delete(roomId);
    const state = stay ? this._shown(this._overview?.rooms.find(room => room.room_id === roomId)) : undefined;
    this._notices = { ...this._notices, [roomId]: { text, error, info, state } };
    if (error) return;
    this._noticeTimers.set(roomId, window.setTimeout(() => {
      const { [roomId]: _gone, ...rest } = this._notices;
      this._notices = rest;
      this._noticeTimers.delete(roomId);
    }, stay ? STAY_MS : NOTICE_MS));
  }

  /**
   * Keep a failed action said for as long as its card shows what it shows
   * once the card is up to date again, which is what the action was for.
   */
  private _holdError(roomId: string): void {
    const said = this._notices[roomId];
    if (!said?.error || said.state !== undefined) return;
    const room = this._overview?.rooms.find(item => item.room_id === roomId);
    this._notices = { ...this._notices, [roomId]: { ...said, state: this._shown(room) } };
  }

  /** A notice that stays is gone for good once its room shows something else. */
  private _pruneNotices(): void {
    const rooms = this._overview?.rooms ?? [];
    const stale = Object.entries(this._notices)
      .filter(([roomId, said]) => said.state !== undefined
        && this._shown(rooms.find(room => room.room_id === roomId)) !== said.state)
      .map(([roomId]) => roomId);
    if (!stale.length) return;
    const kept = { ...this._notices };
    for (const roomId of stale) {
      delete kept[roomId];
      window.clearTimeout(this._noticeTimers.get(roomId));
      this._noticeTimers.delete(roomId);
    }
    this._notices = kept;
  }

  /** What a room's card shows, for a notice that stays while it does. */
  private _shown(room: AirRoom | undefined): string {
    const advice = room?.advice;
    if (!room || !advice) return '';
    return airWindowIsNeeded(advice, room.plan) ? `${advice.state}:window` : advice.state;
  }

  /** This room and the other rooms its card actions count for, by name. */
  private _actionRooms(roomId: string): string[] {
    const room = this._overview?.rooms.find(item => item.room_id === roomId);
    const others = room?.advice?.action_rooms ?? [];
    return others.length && room ? [room.room_name, ...others] : [];
  }

  /** The other rooms its card actions count for, by id. */
  private _actionRoomIds(roomId: string): string[] {
    const room = this._overview?.rooms.find(item => item.room_id === roomId);
    if (room?.advice?.action_room_ids) return room.advice.action_room_ids;
    const names = new Set(this._actionRooms(roomId).slice(1));
    return (this._overview?.rooms ?? []).filter(item => item.room_id !== roomId && names.has(item.room_name)).map(item => item.room_id);
  }

  /**
   * The rooms an action changed, as the answer says, by name and this room
   * first; none when it was this room alone.
   */
  private _roomsDone(overview: AirOverview, roomId: string, asked: string[]): string[] {
    const ids = overview.changed ?? [roomId, ...asked];
    const ordered = [...ids.filter(id => id === roomId), ...ids.filter(id => id !== roomId)];
    if (ordered.length === 1 && ordered[0] === roomId) return [];
    return ordered
      .map(id => overview.rooms.find(room => room.room_id === id)?.room_name)
      .filter((name): name is string => Boolean(name));
  }

  private _markAired(roomId: string): void {
    const asked = this._actionRoomIds(roomId);
    // The rooms the card named go along: a room that joined the request
    // since is left alone, as the card did not say so.
    void this._act(`aired:${roomId}`, { type: 'smarthomeshop/air/mark_aired', room_id: roomId, room_ids: asked }, overview => {
      const room = overview.rooms.find(item => item.room_id === roomId);
      const asks = (item: AirRoom | undefined) => item?.advice?.state === 'air' || item?.advice?.state === 'air_briefly';
      // Only the rooms that were recorded: one with its window open is not.
      const rooms = this._roomsDone(overview, roomId, asked);
      // Which of them still ask, by room: named when not all of them do, so
      // a room that is fine itself does not seem to be told it is not.
      const done = overview.changed ?? [roomId, ...asked];
      const askers = done
        .map(id => overview.rooms.find(item => item.room_id === id))
        .filter((item): item is AirRoom => asks(item));
      const still = askers.map(item => item.room_name);
      // Still asked: by any room recorded, by this room, or by the rooms
      // behind its window.
      const asking = still.length > 0 || asks(room) || Boolean(room?.advice && airWindowIsNeeded(room.advice, room.plan));
      // Every room that still asks only wants to cool down: recording an
      // airing does not change the temperature, so say that, not fresh air.
      const warm = askers.length > 0 && askers.every(item => item.advice?.reason === 'cooling');
      const list = { rooms: this._list(rooms), room: still[0], asking: this._list(still) };
      const text = !rooms.length
        ? this._t(!asking ? 'Airing recorded.' : warm ? 'Airing recorded, but the room is still too warm.' : 'Airing recorded, but the sensors still ask for fresh air.')
        : !asking
          ? this._t('Airing recorded for {rooms}.', list)
          : still.length && still.length < rooms.length
            ? still.length === 1
              ? this._t(warm ? 'Airing recorded for {rooms}, but {room} is still too warm.' : 'Airing recorded for {rooms}, but {room} still needs fresh air.', list)
              : this._t(warm ? 'Airing recorded for {rooms}, but {asking} are still too warm.' : 'Airing recorded for {rooms}, but {asking} still need fresh air.', list)
            : this._t(warm ? 'Airing recorded for {rooms}, but they are still too warm.' : 'Airing recorded for {rooms}, but the sensors still ask for fresh air.', list);
      // While the sensors still ask, the notice stays until the card changes.
      return { text, stay: asking };
    }, asked);
  }

  /** The name of a room as its card shows it. */
  private _roomName(roomId: string): string {
    return this._overview?.rooms.find(room => room.room_id === roomId)?.room_name ?? '';
  }

  /** Turn on the reminders of a room whose window a request needs, of that room alone. */
  private _resumeOwn(roomId: string): void {
    const name = this._roomName(roomId);
    void this._act(
      `own:${roomId}`,
      { type: 'smarthomeshop/air/snooze', room_id: roomId, hours: 0, alone: true },
      () => name ? this._t('Reminders on again for {rooms}.', { rooms: name }) : this._t('Reminders on again.'),
    );
  }

  /** Pause, or with zero hours resume, the reminders of a room and the rooms paused or asked with it. */
  private _pause(roomId: string, hours: number): void {
    const asked = this._actionRoomIds(roomId);
    void this._act(`snooze:${roomId}`, { type: 'smarthomeshop/air/snooze', room_id: roomId, hours, room_ids: asked }, overview => {
      const rooms = this._roomsDone(overview, roomId, asked);
      if (hours > 0) {
        return rooms.length ? this._t('Reminders paused for {rooms}.', { rooms: this._list(rooms) }) : this._t('Reminders paused.');
      }
      return rooms.length ? this._t('Reminders on again for {rooms}.', { rooms: this._list(rooms) }) : this._t('Reminders on again.');
    }, asked).then(() => {
      if (hours <= 0) return;
      // Paused: the keyboard goes to Resume, the way back, unless it moved on.
      void this.updateComplete.then(() => {
        let active: Element | null = document.activeElement;
        while (active?.shadowRoot?.activeElement) active = active.shadowRoot.activeElement;
        const heading = this.renderRoot.querySelector(`[data-room-heading="${CSS.escape(roomId)}"]`);
        if (!this._focusLost() && active !== heading) return;
        this.renderRoot.querySelector<HTMLElement>(`[data-resume="${CSS.escape(roomId)}"]`)?.focus();
      });
    });
  }

  /**
   * Window is closed, or I did not air, for the airing the card shows: when
   * that one ended and another began meanwhile, the new one is left alone and
   * the card says the airing has already ended.
   */
  private _endAiring(roomId: string, aired: boolean, started?: string): void {
    // Window is closed also ends the airings its card named: of the room
    // whose window it is, or of the rooms aired only through this window. A
    // room that began airing through it since is left alone.
    const others = aired ? this._overview?.rooms.find(room => room.room_id === roomId)?.advice?.closes_with_ids ?? [] : [];
    void this._act(`end:${roomId}`, { type: 'smarthomeshop/air/end_airing', room_id: roomId, aired, ...(started ? { started } : {}), ...(aired ? { room_ids: others } : {}) },
      overview => {
        if (!aired) return this._t('Noted: this was not an airing.');
        const rooms = this._roomsDone(overview, roomId, others);
        return rooms.length ? this._t('Airing ended for {rooms}.', { rooms: this._list(rooms) }) : this._t('Airing ended.');
      }, others);
  }

  /**
   * Open the settings; with a room, scrolled to that room and opened; with
   * `phones`, at the line naming the phones a message could not be sent to.
   */
  private _openSettings(roomId = '', at: '' | 'phones' = ''): void {
    if (!this._overview) return;
    const active = this.shadowRoot?.activeElement;
    this._opener = active instanceof HTMLElement ? active : null;
    this._openerRoom = roomId;
    this._discardFrom = null;
    this._dialogStatus = '';
    this._forgetError = '';
    this._home = clone(this._overview.settings);
    this._rooms = Object.fromEntries(this._overview.rooms.map(room => [room.room_id, clone(room.settings)]));
    this._base = { settings: clone(this._home), rooms: clone(this._rooms) };
    this._changedRooms = new Set();
    this._dialogError = '';
    this._confirmReset = '';
    this._confirmDiscard = false;
    this._dirty = false;
    this._forgotten = [];
    this._nothingLearned = [];
    this._expandRoom = roomId;
    this._allVia = [];
    this._viaKept = Object.fromEntries(this._overview.rooms.map(room => [room.room_id, [...room.settings.via_room_ids]]));
    this._testResult = null;
    this._dialog = true;
    void this.updateComplete.then(() => {
      const room = roomId
        ? this.renderRoot.querySelector<HTMLElement>(`details[data-room="${CSS.escape(roomId)}"] summary`)
        : null;
      const phones = at === 'phones' ? this.renderRoot.querySelector<HTMLElement>('.failed-phones') : null;
      if (room) {
        room.scrollIntoView({ block: 'start' });
        room.focus({ preventScroll: true });
        // Again once the dialog has laid itself out, so its top is not cut off.
        requestAnimationFrame(() => room.scrollIntoView({ block: 'start' }));
      } else if (phones) {
        // The line and the test button under it, in view; a screen reader
        // reads the line.
        phones.scrollIntoView({ block: 'center' });
        phones.focus({ preventScroll: true });
        requestAnimationFrame(() => phones.scrollIntoView({ block: 'center' }));
      } else {
        this.renderRoot.querySelector<HTMLElement>('.dialog')?.focus();
      }
    });
  }

  /** Close the settings; changes that were not saved are only dropped after asking. */
  private _closeSettings(force = false): void {
    if (this._saving) return;
    if (this._dirty && !force) {
      if (!this._confirmDiscard) {
        // Keep editing brings the keyboard back here.
        const active = this.shadowRoot?.activeElement;
        this._discardFrom = active instanceof HTMLElement ? active : null;
      }
      this._confirmDiscard = true;
      void this.updateComplete.then(() => this.renderRoot.querySelector<HTMLElement>('.discard-keep')?.focus());
      return;
    }
    this._dialog = false;
    this._confirmDiscard = false;
    this._discardFrom = null;
    this._expandRoom = '';
    this._restoreFocus();
    // The reload can take the button the keyboard went back to (Check the
    // phones, once the phone works again): then to the settings button.
    void this._load().then(() => this.updateComplete).then(() => {
      if (!this._dialog && this._focusLost()) this.renderRoot.querySelector<HTMLElement>('[data-air-settings]')?.focus();
    });
  }

  /** Back to the settings: the keyboard returns to where it was, or else to Cancel. */
  private _keepEditing(): void {
    const from = this._discardFrom;
    this._discardFrom = null;
    this._confirmDiscard = false;
    void this.updateComplete.then(() => {
      const usable = from?.isConnected && from.offsetParent !== null;
      (usable ? from : this.renderRoot.querySelector<HTMLElement>('.dialog-cancel'))?.focus();
    });
  }

  /**
   * After the settings close, the keyboard goes back to the button that
   * opened them. A button that is gone, such as Choose a room once the room
   * has a way to air it, gives way to the heading of its room, or else to the
   * settings button.
   */
  private _restoreFocus(): void {
    const opener = this._opener;
    const roomId = this._openerRoom;
    this._opener = null;
    this._openerRoom = '';
    void this.updateComplete.then(() => {
      if (opener?.isConnected && opener.offsetParent !== null) {
        opener.focus();
        return;
      }
      const heading = roomId ? this.renderRoot.querySelector<HTMLElement>(`[data-room-heading="${CSS.escape(roomId)}"]`) : null;
      (heading || this.renderRoot.querySelector<HTMLElement>('[data-air-settings]'))?.focus();
    });
  }

  /** Escape pressed in an entity picker while its list was open. */
  private _escapeInOpenPicker = false;

  private readonly _keyCapture = (event: Event): void => {
    if ((event as KeyboardEvent).key === 'Escape') this._escapeInOpenPicker = this._pickerOpen(event);
  };

  /** Whether an event comes from an entity picker whose list is open. */
  private _pickerOpen(event: Event): boolean {
    return airPickerOpen(event.composedPath());
  }

  /** Escape closes the dialog and Tab stays inside it, as in any modal dialog. */
  private _dialogKeydown(event: KeyboardEvent): void {
    // Escape in an entity picker with its list open closes the list, not the
    // whole dialog; from a closed picker it closes the dialog, as anywhere.
    // Whether the list was open is seen before the picker closes it.
    if (event.key === 'Escape' && (this._escapeInOpenPicker || this._pickerOpen(event) || event.defaultPrevented)) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      this._closeSettings();
      return;
    }
    if (event.key !== 'Tab') return;
    const dialog = event.currentTarget as HTMLElement;
    const items = [...dialog.querySelectorAll<HTMLElement>(FOCUSABLE)]
      .filter(item => item.offsetParent !== null && !item.closest('[inert]'));
    if (!items.length) return;
    const active = this.shadowRoot?.activeElement;
    const first = items[0];
    const last = items[items.length - 1];
    if (event.shiftKey && (active === first || active === dialog)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  }

  private _setHome(patch: Partial<AirHomeSettings>): void {
    // The settings being saved are the ones sent: nothing changes meanwhile.
    if (!this._home || this._saving) return;
    this._home = { ...this._home, ...patch };
    this._dirty = true;
    this._confirmDiscard = false;
    this._dialogError = '';
  }

  private _setRoom(roomId: string, patch: Partial<AirRoomSettings>): void {
    if (this._saving) return;
    this._rooms = { ...this._rooms, [roomId]: { ...this._rooms[roomId], ...patch } };
    this._changedRooms.add(roomId);
    this._dirty = true;
    this._confirmDiscard = false;
    this._dialogError = '';
  }

  /**
   * Show every room under Aired through. The button goes with that, so the
   * keyboard moves to the first room it added: `shown` rooms were listed.
   * With as many rooms ticked as can be, the added boxes cannot be ticked
   * and do not take the keyboard: then it goes to the first box that does.
   */
  private _showAllVia(roomId: string, shown: number): void {
    this._allVia = [...this._allVia, roomId];
    void this.updateComplete.then(() => {
      const boxes = [...this.renderRoot.querySelectorAll<HTMLInputElement>(`details[data-room="${CSS.escape(roomId)}"] [data-via-checks] input`)];
      const next = airFirstOpenBox(boxes.map(box => box.disabled), shown);
      (boxes[next] ?? this.renderRoot.querySelector<HTMLElement>('.dialog'))?.focus();
    });
  }

  /**
   * Tick or untick a room under Aired through. A room ticked here stays
   * listed until the settings close, and so does the whole list when it was
   * shown in full: a box does not move or go away under the pointer.
   */
  private _setVia(roomId: string, otherId: string, on: boolean, all: boolean): void {
    if (this._saving) return;
    const kept = this._viaKept[roomId] ?? [];
    if (on && !kept.includes(otherId)) this._viaKept = { ...this._viaKept, [roomId]: [...kept, otherId] };
    if (all && !this._allVia.includes(roomId)) this._allVia = [...this._allVia, roomId];
    const ticked = this._rooms[roomId].via_room_ids.filter(entry => entry !== otherId);
    this._setRoom(roomId, { via_room_ids: on ? [...ticked, otherId] : ticked });
  }

  /**
   * A room back to a window of its own is no longer aired through another
   * room: the room chosen for that goes too, or it would still win over the
   * window from the floor plan once saved.
   */
  private _setWindowMode(room: AirRoom, mode: AirRoomSettings['window_mode']): void {
    const own = mode === 'window' || (mode === 'auto' && room.plan.windows > 0);
    this._setRoom(room.room_id, own ? { window_mode: mode, via_room_ids: [] } : { window_mode: mode });
  }

  /** The floor plan, where rooms are drawn and sensors linked to them. */
  private _openPlan(): void {
    this.dispatchEvent(new CustomEvent('navigate', { detail: { page: 'zones' }, bubbles: true, composed: true }));
  }

  /** How many boxes of a group can be ticked, and what to do once they are. */
  private _limitText(max: number, full: boolean): string {
    const most = this._t('You can tick up to {max}.', { max });
    return full ? `${most} ${this._t('Untick one to tick another.')}` : most;
  }

  /**
   * The line above the boxes of a group with a limit, so it is in view
   * however long the list is. Only for a list longer than what can be
   * ticked: with fewer boxes the limit never stops a tick. The line keeps
   * the room its longest text takes, so the boxes under it stay where they
   * are when the group fills up. What it says is a polite live region, so a
   * group that fills up is announced.
   */
  private _limitLine(id: string, max: number, capped: boolean, full: boolean): TemplateResult {
    if (!capped) return html`<small class="limit" id=${id} role="status"></small>`;
    return html`<small class="limit${full ? ' full' : ''}"><span class="limit-room" aria-hidden="true">${this._limitText(max, true)}</span><span id=${id} role="status">${this._limitText(max, full)}</span></small>`;
  }

  /**
   * Rooms ticked to air a room through that have no window that opens, as
   * "room>ticked" pairs, for the settings `pick` gives per room.
   */
  private _closedPairs(pick: (room: AirRoom) => AirRoomSettings): string[] {
    const rooms = this._overview?.rooms ?? [];
    const opens = (room: AirRoom): boolean => this._opens(room, pick(room).window_mode);
    return rooms.filter(room => !opens(room)).flatMap(room => pick(room).via_room_ids
      .filter(otherId => {
        const other = rooms.find(item => item.room_id === otherId);
        return other !== undefined && other !== room && !opens(other);
      })
      .map(otherId => `${room.room_id}>${otherId}`));
  }

  /**
   * The first room aired through a room without a window that opens, as the
   * settings stand now. As the integration does, only one ticked or changed
   * in this dialog holds a save; one from before stays marked.
   */
  private _closedRoute(onlyNew = true): AirRoom | undefined {
    const before = new Set(onlyNew ? this._closedPairs(room => this._base?.rooms[room.room_id] ?? room.settings) : []);
    const pair = this._closedPairs(room => this._rooms[room.room_id] ?? room.settings).find(item => !before.has(item));
    const roomId = pair?.split('>')[0];
    return this._overview?.rooms.find(room => room.room_id === roomId);
  }

  /** Open a room in the settings and bring its settings into view; the focus stays. */
  private _showRoom(roomId: string): void {
    this._expandRoom = roomId;
    void this.updateComplete.then(() => requestAnimationFrame(() => {
      const details = this.renderRoot.querySelector<HTMLDetailsElement>(`details[data-room="${CSS.escape(roomId)}"]`);
      if (!details) return;
      // Also when it was opened before and closed by hand since.
      details.open = true;
      details.querySelector('summary')?.scrollIntoView({ block: 'start' });
    }));
  }

  /**
   * Another dialog saved in the meantime: the settings nobody changed here
   * follow what is stored now, and what was changed here stays. Tells
   * whether the stored settings could be read.
   */
  private async _catchUp(): Promise<boolean> {
    if (!this._home || !this._base) return false;
    let stored: AirOverview;
    try {
      stored = await this.hass.callWS<AirOverview>({ type: 'smarthomeshop/air' });
    } catch {
      return false;
    }
    const home = airRebase(this._home, this._base.settings, stored.settings);
    const rooms: Record<string, AirRoomSettings> = {};
    const base: Record<string, AirRoomSettings> = {};
    const kept: Record<string, string[]> = {};
    for (const room of stored.rooms) {
      const id = room.room_id;
      const next = this._rooms[id] && this._base.rooms[id]
        ? airRebase(this._rooms[id], this._base.rooms[id], room.settings)
        : { local: clone(room.settings), base: clone(room.settings) };
      rooms[id] = next.local;
      base[id] = next.base;
      // A room ticked there meanwhile stays listed here as well.
      kept[id] = [...new Set([...(this._viaKept[id] ?? []), ...next.local.via_room_ids])];
    }
    this._overview = stored;
    this._home = home.local;
    this._rooms = rooms;
    this._base = { settings: home.base, rooms: base };
    this._viaKept = kept;
    // A room removed meanwhile has nothing left to save.
    this._changedRooms = new Set([...this._changedRooms].filter(id => rooms[id]));
    return true;
  }

  private async _save(): Promise<void> {
    if (!this._home || this._saving) return;
    const closed = this._closedRoute();
    if (closed) {
      // Cleared first, so the same message is announced again.
      this._dialogError = '';
      await this.updateComplete;
      this._dialogError = this._t('{room} is aired through a room without a window that opens. Untick that room or set a window that opens there, and save again.', { room: closed.room_name });
      this._showRoom(closed.room_id);
      return;
    }
    this._saving = true;
    this._dialogError = '';
    this._dialogStatus = this._t('Saving...');
    // Save can still be reached while saving, so the keyboard and a screen
    // reader stay on it and hear that it is saving. When the keyboard was in
    // a field, which cannot be used while saving, it moves to Save.
    void this.updateComplete.then(() => {
      if (this._saving && this._focusLost()) this.renderRoot.querySelector<HTMLElement>('.dialog-foot .btn.primary')?.focus();
    });
    try {
      // One call, so a save keeps every change or none of them. With the
      // settings as they were loaded, only what was changed here is saved.
      const changed = [...this._changedRooms];
      this._overview = await this.hass.callWS<AirOverview>({
        type: 'smarthomeshop/air/settings',
        settings: this._home,
        rooms: Object.fromEntries(changed.map(roomId => [roomId, this._rooms[roomId]])),
        ...(this._base ? {
          base: {
            settings: this._base.settings,
            rooms: Object.fromEntries(changed.filter(roomId => this._base?.rooms[roomId]).map(roomId => [roomId, this._base!.rooms[roomId]])),
          },
        } : {}),
      });
      this._dialog = false;
      this._dirty = false;
      this._expandRoom = '';
      // A room turned on again here no longer needs that line.
      this._gone = null;
      this._restoreFocus();
      // A message tapped while the settings were open now shows its card.
      void this._showLinked();
    } catch (error) {
      this._dialogStatus = '';
      // Refused: nothing is saved, so nothing is dropped. The room it is
      // about opens, to change it there.
      const refused = error as { code?: string; rooms?: { room_id?: string }[] } | null;
      const code = refused?.code;
      // A route this dialog itself holds back never reaches the integration,
      // so this one comes from a save somewhere else in the meantime. The
      // settings catch up first, and the room it is about shows why.
      const caughtUp = code === 'via_closed' && await this._catchUp();
      const over = code === 'too_many' ? Object.keys(this._rooms).find(roomId =>
        this._rooms[roomId].via_room_ids.length > AIR_MAX_VIA_ROOMS
        || this._rooms[roomId].window_entities.length > AIR_MAX_CONTACTS) : undefined;
      const overName = this._overview?.rooms.find(room => room.room_id === over)?.room_name;
      const told = code === 'via_closed' ? this._overview?.rooms.find(room => room.room_id === refused?.rooms?.[0]?.room_id) : undefined;
      const closed = code === 'via_closed' ? told ?? this._closedRoute() ?? this._closedRoute(false) : undefined;
      const viaClosed = closed
        ? this._t('{room} is aired through a room without a window that opens. Untick that room or set a window that opens there, and save again.', { room: closed.room_name })
        : this._t('A room is aired through a room without a window that opens. Untick that room or set a window that opens there, and save again.');
      this._dialogError = code === 'too_many'
        ? overName
          ? this._t('{room}: more rooms or contacts are ticked than can be kept. Untick some and save again.', { room: overName })
          : this._t('More rooms, contacts or phones are ticked than can be kept. Untick some and save again.')
        : code === 'via_closed'
          ? caughtUp
            ? `${this._t('The settings were changed in another window or on another device in the meantime. They are shown as they are now, with your changes kept.')} ${viaClosed}`
            : viaClosed
          : this._t('Could not save the air advice settings.');
      const show = over ?? closed?.room_id;
      if (show) this._showRoom(show);
      // Keep the keyboard on Save, to try again.
      void this.updateComplete.then(() => {
        if (this._focusLost()) this.renderRoot.querySelector<HTMLElement>('.dialog-foot .btn.primary')?.focus();
      });
    } finally {
      this._saving = false;
    }
  }

  /** The name of a phone as the app calls it, else from its notify service. */
  private _phone(service: string): string {
    return this._overview?.options.phone_names?.[service] || service.replace(/^mobile_app_/, '').replace(/_/g, ' ');
  }

  /**
   * Send a test message with the notification settings as they are on screen.
   * With targets, this one test goes there and the setting stays as it is.
   */
  private async _sendTest(targets?: AirHomeSettings['notify']['targets']): Promise<void> {
    if (!this._home || this._testing) return;
    this._testing = true;
    this._testResult = null;
    // Send to every phone instead goes with the old result: the keyboard
    // stays on Send a test message, which shows that it is busy.
    void this.updateComplete.then(() => {
      if (this._focusLost()) this.renderRoot.querySelector<HTMLElement>('.test-send')?.focus();
    });
    const phone = (service: string): string => this._phone(service);
    try {
      const notify = targets ? { ...this._home.notify, targets } : this._home.notify;
      const result = await this.hass.callWS<AirTestResult>({ type: 'smarthomeshop/air/test_notify', notify });
      const sent = result.sent.length ? this._list(result.sent.map(phone)) : '';
      const failed = result.failed.length ? this._list(result.failed.map(phone)) : '';
      if (result.reason === 'nobody_home') {
        this._testResult = { text: this._t('Nobody is at home right now, so no phone gets a message.'), info: true, everyPhone: true };
      } else if (result.reason === 'no_phones') {
        this._testResult = { text: this._t('There is no phone to send to. Choose a phone first.'), error: true };
      } else if (failed && sent) {
        this._testResult = { text: this._t('Test message sent to {phones}. It could not be sent to {failed}.', { phones: sent, failed }), error: true };
      } else if (failed) {
        this._testResult = { text: this._t('The test message could not be sent to {failed}.', { failed }), error: true };
      } else {
        this._testResult = { text: this._t('Test message sent to {phones}.', { phones: sent }) };
      }
    } catch {
      this._testResult = { text: this._t('That did not work. Try again in a moment.'), error: true };
    } finally {
      this._testing = false;
      // The pressed button is gone: back to Send a test message.
      void this.updateComplete.then(() => {
        if (this._focusLost()) this.renderRoot.querySelector<HTMLElement>('.test-send')?.focus();
      });
    }
  }

  private async _turnOn(): Promise<void> {
    if (!this._overview) return;
    await this._act('enable', {
      type: 'smarthomeshop/air/settings',
      settings: { ...this._overview.settings, enabled: true },
      base: { settings: this._overview.settings },
    });
    // Turned on, the note and its button are gone: the keyboard goes to the
    // settings button.
    void this.updateComplete.then(() => {
      if (this._focusLost()) this.renderRoot.querySelector<HTMLElement>('[data-air-settings]')?.focus();
    });
  }

  /** Ask before forgetting; the keyboard goes to Cancel, the safe choice. */
  private _startReset(roomId: string): void {
    this._confirmReset = roomId;
    this._forgetError = '';
    void this.updateComplete.then(() => this.renderRoot.querySelector<HTMLElement>(`details[data-room="${CSS.escape(roomId)}"] .forget-cancel`)?.focus());
  }

  /** Not forgotten after all: back to the button that asked. */
  private _cancelReset(roomId: string): void {
    this._confirmReset = '';
    void this.updateComplete.then(() => this.renderRoot.querySelector<HTMLElement>(`details[data-room="${CSS.escape(roomId)}"] .forget-start`)?.focus());
  }

  private async _forget(roomId: string): Promise<void> {
    if (this._forgetting) return;
    this._forgetting = roomId;
    this._forgetError = '';
    // The pressed Forget stays usable to the keyboard while it waits, so
    // focus stays in the dialog, and a screen reader hears what happens.
    this._dialogStatus = this._t('Forgetting what {room} learned. Wait a moment.', { room: this._roomName(roomId) });
    let done = false;
    try {
      await this.hass.callWS({ type: 'smarthomeshop/air/reset_learning', room_id: roomId });
      this._forgotten = [...this._forgotten, roomId];
      done = true;
    } catch (error: any) {
      if (error?.code === 'not_found') {
        // Never followed: nothing to forget, said where the button was.
        this._forgotten = [...this._forgotten, roomId];
        this._nothingLearned = [...this._nothingLearned, roomId];
        done = true;
      } else {
        // Said next to the room it was about, by the button to try again.
        this._forgetError = roomId;
      }
    } finally {
      this._forgetting = '';
      this._confirmReset = '';
      this._dialogStatus = '';
      // The pressed button is gone: to the line that says it worked, which is
      // read out then, or back to the button to try again.
      const room = `details[data-room="${CSS.escape(roomId)}"]`;
      void this.updateComplete.then(() => {
        if (this._focusLost()) this.renderRoot.querySelector<HTMLElement>(done ? `${room} .forget-done` : `${room} .forget-start`)?.focus();
      });
    }
  }

  /**
   * Whether a window opens there, by the rule of the integration: set so in
   * the settings, or drawn in the floor plan when the room follows it. Only
   * such a room can air another one.
   */
  private _opens(room: AirRoom, mode = this._rooms[room.room_id]?.window_mode ?? room.settings.window_mode): boolean {
    if (mode !== 'auto') return mode === 'window';
    return room.plan.auto_opens ?? (room.settings.window_mode === 'auto' ? room.plan.has_window : room.plan.windows > 0);
  }

  /**
   * A room without a way to air it, when no other room has a window that
   * opens and none is ticked: there is no room to choose, the floor plan is
   * where to go. As saved, so the dashboard does not follow the dialog.
   */
  private _nothingToChoose(room: AirRoom, overview: AirOverview): boolean {
    return Boolean(room.plan.route_missing) && !room.settings.via_room_ids.length
      && !overview.rooms.some(other => other.room_id !== room.room_id && this._opens(other, other.settings.window_mode));
  }

  /**
   * The names of the phones the last message could not be sent to. A phone
   * unticked under Chosen phones gets no message, a test neither: not named.
   */
  private _failedPhones(failed: string[] | undefined, notify: AirHomeSettings['notify']): string[] {
    return (failed ?? [])
      .filter(service => notify.targets !== 'services' || notify.services.includes(service))
      .map(service => this._phone(service));
  }

  /**
   * The rooms as the route search reads them, with the choices of the dialog,
   * unsaved ones included: the settings work out how each room is aired the
   * way the integration will once they are saved.
   */
  private _routeRooms(overview: AirOverview): AirRouteRoom[] {
    return overview.rooms.map(room => {
      const settings = this._rooms[room.room_id] ?? room.settings;
      return {
        id: room.room_id,
        doors: room.plan.door_neighbours ?? [],
        windows: room.plan.windows,
        drawn: room.plan.windows_drawn ?? (room.plan.fixed_only ? 1 : room.plan.windows),
        area: room.plan.opening_area_m2 ?? 0,
        mode: settings.window_mode,
        via: settings.via_room_ids,
      };
    });
  }

  private _toggleMould(roomId: string): void {
    this._mouldOpen = this._mouldOpen.includes(roomId)
      ? this._mouldOpen.filter(item => item !== roomId)
      : [...this._mouldOpen, roomId];
  }

  /** A clock time, in 12 or 24 hours as chosen in the Home Assistant profile. */
  private _time(iso: string): string {
    const format = (this.hass as unknown as { locale?: { time_format?: string } })?.locale?.time_format;
    const hour12 = format === '12' ? true : format === '24' ? false : undefined;
    return new Date(iso).toLocaleTimeString(this.hass?.language || 'en', {
      hour: '2-digit',
      minute: '2-digit',
      ...(hour12 === undefined ? {} : { hour12 }),
    });
  }

  protected render() {
    const overview = this._overview;
    if (!overview) {
      // Nothing yet: stay out of sight, unless asking for the advice failed.
      return this._error ? html`
        <section class="section" aria-label=${this._t('Air advice')}>
          <div class="section-header"><h2 class="section-title">${this._t('Air advice')}</h2></div>
          <div class="note stale" role="alert">
            <ha-icon icon="mdi:alert-circle-outline"></ha-icon>
            ${keyed(this._failures, html`<span>${this._error}</span>`)}
            <button class="btn" type="button" data-air-retry aria-disabled=${this._retrying ? 'true' : 'false'} @click=${() => !this._retrying && this._load(true)}>${this._retrying ? html`<span class="spinner" aria-hidden="true"></span>` : nothing}${this._t('Try again')}</button>
          </div>
        </section>
      ` : nothing;
    }
    const admin = Boolean(this.hass.user?.is_admin);
    const rooms = overview.rooms.filter(room => room.settings.enabled);
    // Phones the last message could not be sent to, said where everybody
    // looks first; in a live region, so it is also heard when it appears.
    const failedPhones = this._failedPhones(overview.failed_phones, overview.settings.notify);
    // The note and its live region stay in place, so it is heard when it
    // appears; the region holds the sentence, not the button.
    const failedShown = Boolean(overview.settings.enabled && rooms.length && failedPhones.length);
    // Said while that room is still off, wherever it was turned on again.
    // Its live region stays in place and holds the sentence, not the link.
    const off = this._gone;
    const gone = off && !rooms.some(room => room.room_id === off.id) ? off : null;
    // Still in the floor plan, so its advice can be turned on again.
    const goneKnown = Boolean(gone && overview.rooms.some(room => room.room_id === gone.id));
    const outdoorShown = overview.settings.enabled && overview.rooms.length > 0;
    return html`
      <section class="section" aria-label=${this._t('Air advice')}>
        <div class="section-header">
          <h2 class="section-title" tabindex="-1">${this._t('Air advice')}</h2>
          <div class="head-side">
            ${outdoorShown ? this._renderOutdoor(overview, admin) : nothing}
            ${admin ? html`
              <button class="icon-btn" type="button" data-air-settings aria-label=${this._t('Air advice settings')} title=${this._t('Air advice settings')} @click=${() => this._openSettings()}>
                <ha-icon icon="mdi:cog-outline"></ha-icon>
              </button>
            ` : nothing}
          </div>
          ${outdoorShown ? this._renderOutdoor(overview, admin, true) : nothing}
        </div>
        ${this._error ? html`<p class="status error section-error" role="alert"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>${this._error}</span></p>` : nothing}
        <div class=${gone ? 'status info' : 'gone-slot'} tabindex=${gone ? '-1' : nothing} ?data-air-gone=${Boolean(gone)}>
          ${gone ? html`<ha-icon icon="mdi:information-outline"></ha-icon>` : nothing}
          <span><span role="status">${gone ? `${this._t('Air advice was turned off for {room}.', { room: gone.name })}${!admin && goneKnown ? ` ${this._t('Ask an administrator to turn it on.')}` : ''}` : nothing}</span>${gone && admin && goneKnown ? html` <button class="link" type="button" data-gone-settings @click=${() => this._openSettings(gone.id)}>${this._t('Open the room settings')}</button>` : nothing}</span>
        </div>
        <div role="status">${overview.settings.enabled && overview.available === false && rooms.length ? html`
          <div class="note stale">
            <ha-icon icon="mdi:clock-alert-outline"></ha-icon>
            <span>${this._t('The air advice could not be updated just now. What you see may be out of date.')}</span>
          </div>
        ` : nothing}</div>
        ${admin ? html`
          <div class=${failedShown ? 'note stale failed-note' : 'failed-slot'} ?data-failed-note=${failedShown}>
            <p class="failed-text" role="status">${failedShown ? html`<ha-icon icon="mdi:cellphone-off"></ha-icon><span>${this._t('The last message to {phones} could not be sent.', { phones: this._list(failedPhones) })}</span>` : nothing}</p>
            ${failedShown ? html`<button class="btn" type="button" @click=${() => this._openSettings('', 'phones')}>${this._t('Check the phones')}</button>` : nothing}
          </div>` : nothing}
        ${!overview.settings.enabled ? html`
          <div class=${this._enableFailed ? 'note enable-failed' : 'note'}>
            <ha-icon icon="mdi:window-open-variant"></ha-icon>
            <span>${this._t('Air advice is turned off.')}${admin ? nothing : html` ${this._t('Ask an administrator to turn it on.')}`}</span>
            ${admin
              ? html`<button class="btn" type="button" aria-disabled=${this._busy.enable ? 'true' : 'false'} @click=${() => !this._busy.enable && this._turnOn()}>${this._busy.enable ? html`<span class="spinner" aria-hidden="true"></span>` : nothing}${this._t('Turn on')}</button>`
              : nothing}
            ${this._enableFailed ? html`<p class="status error" role="alert" data-enable-failed><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>${this._t('That did not work. Try again in a moment.')}</span></p>` : nothing}
          </div>
        ` : !overview.rooms.length ? html`
          <div class="note">
            <ha-icon icon="mdi:window-open-variant"></ha-icon>
            ${admin ? html`
              <span>${this._t('Draw your rooms in the floor plan and link a SmartHomeShop sensor to get air advice for every room.')}</span>
              <button class="btn" type="button" @click=${() => this._openPlan()}>${this._t('Open floor plan')}</button>
            ` : html`<span>${this._t('Air advice starts once an administrator draws the rooms in the floor plan and links a SmartHomeShop sensor.')}</span>`}
          </div>
        ` : !rooms.length ? html`
          <div class="note">
            <ha-icon icon="mdi:window-open-variant"></ha-icon>
            <span>${this._t('Air advice is turned off for every room.')}${admin ? nothing : html` ${this._t('Ask an administrator to turn it on.')}`}</span>
            ${admin
              ? html`<button class="btn" type="button" @click=${() => this._openSettings()}>${this._t('Open settings')}</button>`
              : nothing}
          </div>
        ` : html`<div
          class="grid"
          @focusin=${() => this._holdOrder(true, null)}
          @focusout=${(event: FocusEvent) => {
            const grid = event.currentTarget as HTMLElement;
            if (!grid.contains(event.relatedTarget as Node | null)) this._holdOrder(false, null);
          }}
          @pointerenter=${() => this._holdOrder(null, true)}
          @pointerleave=${() => this._holdOrder(null, false)}
        >${repeat(this._sorted(rooms), room => room.room_id, room => this._renderRoom(room, overview, admin))}</div>`}
      </section>
      ${this._dialog ? this._renderDialog(overview) : nothing}
    `;
  }

  /** The rooms that ask for something first; otherwise the order of the floor plan. */
  private _sorted(rooms: AirRoom[]): AirRoom[] {
    const ranked = rooms
      .map((room, index) => ({ room, index, rank: airUrgency(room.advice, this._now, room.plan) }))
      .sort((left, right) => left.rank - right.rank || left.index - right.index)
      .map(item => item.room);
    if (!(this._focusInGrid || this._pointerInGrid) || !this._order.length) {
      this._order = ranked.map(room => room.room_id);
      return ranked;
    }
    // Someone is working in the list: no card moves away under the pointer
    // or the keyboard. A new room joins at the end; the order follows later.
    const place = new Map(this._order.map((roomId, index) => [roomId, index]));
    const at = (room: AirRoom): number => place.get(room.room_id) ?? this._order.length + ranked.indexOf(room);
    return [...ranked].sort((left, right) => at(left) - at(right));
  }

  /**
   * The outdoor reading in the header. `below` is the same once more, after
   * the cog: a phone shows that one on a line under the title and hides the
   * one next to it, so the keyboard and a screen reader meet it where it is
   * shown, and a long title does not cut a number short.
   */
  private _renderOutdoor(overview: AirOverview, admin: boolean, below = false): TemplateResult {
    const { temperature, humidity } = overview.outdoor;
    if (temperature == null) {
      // A weather source may be there and give no temperature the advice can
      // use, so this says what is missing, not that nothing was found.
      const label = this._t('Outdoor temperature is unknown');
      const kind = below ? 'outdoor missing below' : 'outdoor missing';
      return admin
        ? html`<button class=${kind} type="button" title=${this._t('Check the weather source and the outdoor temperature sensor in the settings, so the advice knows the outdoor air.')} @click=${() => this._openSettings()}><ha-icon icon="mdi:weather-cloudy-alert"></ha-icon><span>${label}</span></button>`
        : html`<span class=${kind}><ha-icon icon="mdi:weather-cloudy-alert"></ha-icon><span>${label}</span></span>`;
    }
    const degrees = this._number(temperature, 1);
    const text = humidity == null
      ? this._t('Outside {temperature} °C', { temperature: degrees })
      : this._t('Outside {temperature} °C, {humidity}% humidity', {
        temperature: degrees,
        humidity: Math.round(humidity),
      });
    // On its own line there is room for the words.
    if (below) return html`<span class="outdoor below"><ha-icon icon="mdi:weather-partly-cloudy"></ha-icon><span>${text}</span></span>`;
    // Next to the title on a narrow screen the numbers say enough.
    const short = humidity == null ? `${degrees} °C` : `${degrees} °C, ${Math.round(humidity)}%`;
    return html`<span class="outdoor" title=${text}><ha-icon icon="mdi:weather-partly-cloudy"></ha-icon><span class="wide">${text}</span><span class="narrow" aria-hidden="true" data-i18n-ignore>${short}</span></span>`;
  }

  private _renderRoom(room: AirRoom, overview: AirOverview, admin: boolean): TemplateResult {
    const advice = room.advice;
    const badge = airBadge(advice, this._now, room.plan);
    const snoozed = Boolean(advice && airSnoozed(advice, this._now, room.plan));
    // A request needs its window now: the card is about that request, also
    // when this room itself was paused on its own.
    const needed = Boolean(advice && airWindowIsNeeded(advice, room.plan));
    // Paused while nothing is asked for: still said, and can be ended.
    const paused = Boolean(advice && airPaused(advice, this._now)) && !needed;
    const airing = advice?.airing || null;
    const percent = airReplacedPercent(advice);
    // A room that cools down as well says how warm it is next to its reason.
    const reason = [airReason(advice, this._number), airWarmToo(advice, this._number)].map(phrase => this._p(phrase)).filter(Boolean).join(' ');
    const mouldNote = this._p(airMouldNote(advice));
    // A room that is dry enough now is not told what airing would dry.
    // Paused: what an airing would do or why it is short is not asked now.
    const effect = !snoozed && !mouldNote && advice?.available && (advice.scores.humidity || advice.scores.mould || advice.effect === 'moistens')
      ? airEffect(advice, room.plan)
      : null;
    const limitPhrase = airLimit(advice, overview.settings.max_temperature_drop, this._number);
    const limit = this._p(limitPhrase);
    const shared = this._p(airShared(advice, room.plan, this._number));
    // Its window is needed for the rooms behind it: how this room is itself.
    const own = snoozed ? '' : this._p(airWindowOwn(advice, room.plan));
    // Paused on its own while a request needs its window: its own reminders
    // can be turned on from that line, without the request's buttons.
    const ownPaused = needed && Boolean(advice?.snoozed_until) && (advice?.state === 'air' || advice?.state === 'air_briefly');
    const ownBusy = [room.room_id, ...(advice?.action_room_ids ?? []), ...(advice?.closes_with_ids ?? [])].some(item => this._busy[item]);
    const mould = advice?.mould_level === 'high' || advice?.mould_level === 'raised' ? advice.mould_level : '';
    const mouldOpen = Boolean(mould) && this._mouldOpen.includes(room.room_id);
    const lastAired = airMoment(advice?.last_aired, this._now);
    // Not while its window is needed now: the card asks to open it.
    const next = !airing && !needed && advice?.next_airing && Date.parse(advice.next_airing) - this._now > 60000
      ? airMoment(advice.next_airing, this._now)
      : null;
    const samples = Number(advice?.model?.exchange_samples) || 0;
    const through = !room.plan.has_window && room.plan.via_names.length ? this._list(room.plan.via_names) : '';
    const progressLabel = percent == null ? '' : this._p(airReplacedLabel(percent, Boolean(airing?.unmeasured), airing?.replaced_from ?? null, Boolean(airing?.sensors_changed?.length), Boolean(airing?.settles)));
    // No window in the floor plan and no way to one: the advice guesses one.
    const assumed = room.plan.route_source === 'assumed' && !airing;
    const said = this._notices[room.room_id];
    // A notice that stays is gone once the room shows something else.
    const notice = said && (said.state === undefined || said.state === this._shown(room)) ? said : undefined;
    // An action runs from this card: said while it runs.
    const pending = this._pending[room.room_id];
    // Or from another card of its request, which acts for this room too:
    // said here as well, so its buttons do not seem to wait for nothing.
    const actingFor = pending ? undefined : [...(advice?.action_room_ids ?? []), ...(advice?.closes_with_ids ?? [])].find(other => this._pending[other]);
    const actingName = actingFor ? overview.rooms.find(item => item.room_id === actingFor)?.room_name ?? '' : '';
    // What runs there, said from this card.
    const actingText = WAITING_FOR[actingFor ? this._pending[actingFor]?.kind ?? '' : ''] ?? 'Waiting for the card of {room}...';
    // A window contact that stopped reporting cannot say the window closed.
    const contactSilent = airing?.source === 'window' && advice?.window_open == null;
    // Recognised from the readings: said, so a room where nothing was opened
    // knows which button corrects it.
    const recognised = airing?.source === 'detected';
    // Contacts it follows that Home Assistant no longer has: until they are
    // unticked the window cannot count as closed.
    const missing = advice?.missing_contacts ?? [];
    // No advice: what is missing, and who can see to it. On a room whose
    // window is needed it follows what the room says about itself.
    const diagnosis = airDiagnosis(advice, room.plan, admin);
    const diagnosisLine = diagnosis
      ? html`<p class="hint" data-diagnosis><ha-icon icon=${diagnosis.icon}></ha-icon><span>${this._p(diagnosis.text)}</span></p>`
      : nothing;
    const unmeasured = !advice || !advice.available && !advice.airing;
    // CO2 alone gives advice, but the humidity is not judged without a temperature.
    const noWarmth = Boolean(!unmeasured && advice?.humidity != null && advice.temperature == null);
    const nothingToChoose = this._nothingToChoose(room, overview);
    // Without a way to air it: how, or for an administrator why the button
    // under it is there.
    const routeHint = airRouteHint(advice, room.plan, admin, !nothingToChoose);
    // Cooling down with no outdoor temperature at all: when to close.
    const coolBlind = airCoolBlind(advice, room.plan);
    // Its CO2 is not a reading of now, an estimate that stands still or one
    // that moves while its CO2 sensor is quiet: why, and who can see to it.
    const standing = this._p(airStanding(advice, admin));
    // On a room whose window is needed, the pointer to its sensors is the
    // second sentence of what the room says about itself: one thought under
    // one icon, not two lines with the same icon.
    const ownPointer = needed && own && diagnosis ? this._p(diagnosis.text) : '';
    return html`
      <article class="room" aria-labelledby="air-room-${room.room_id}" data-room-card=${room.room_id}>
        <div class="room-head">
          <h3 class="room-name" id="air-room-${room.room_id}" data-room-heading=${room.room_id} tabindex="-1" title=${room.room_name} data-i18n-ignore>${room.room_name}</h3>
          <span class="badge ${badge.tone}">${this._t(badge.label)}</span>
        </div>
        <p class="headline">${snoozed && advice?.snoozed_until
          ? this._t('Reminders to air are paused until {time}.', { time: this._time(advice.snoozed_until) })
          : this._p(airHeadline(advice, room.plan, admin, !nothingToChoose, this._number))}</p>
        ${needed ? nothing : diagnosisLine}
        ${routeHint ? html`<p class="hint" data-route-hint><ha-icon icon="mdi:door-open"></ha-icon><span>${this._p(routeHint)}</span></p>` : nothing}
        ${shared && !snoozed ? html`<p class="hint"><ha-icon icon="mdi:door-open"></ha-icon><span>${shared}</span></p>` : nothing}
        ${own ? html`<p class="hint"><ha-icon icon=${advice && !advice.available && !advice.airing ? 'mdi:access-point-network-off' : OWN_ICON[advice?.state ?? ''] ?? 'mdi:help-circle-outline'}></ha-icon><span>${own}${ownPointer ? html` <span data-diagnosis>${ownPointer}</span>` : nothing}${ownPaused ? html`
          <button class="link own-on" type="button" data-own-on aria-describedby="air-room-${room.room_id}" aria-disabled=${ownBusy ? 'true' : 'false'} @click=${() => !ownBusy && this._resumeOwn(room.room_id)}>${this._t('Turn its own reminders on')}</button>` : nothing}</span></p>` : nothing}
        ${needed && !ownPointer ? diagnosisLine : nothing}
        ${recognised ? html`<p class="hint" data-recognised><ha-icon icon="mdi:chart-line"></ha-icon><span>${this._q(this._t('Airing recognised from the measurements, not from a window contact. No window open? Tap "I did not air".'))}</span></p>` : nothing}
        ${contactSilent ? html`<p class="hint"><ha-icon icon="mdi:lan-disconnect"></ha-icon><span>${this._t('The window contact is not reporting. Say so here when the window is closed.')}</span></p>` : nothing}
        ${coolBlind ? html`<p class="hint" data-cool-blind><ha-icon icon="mdi:weather-cloudy-alert"></ha-icon><span>${this._p(coolBlind)}</span></p>` : nothing}
        ${admin && airing?.cool_unknown && !airing.outdoor_unknown ? html`<p class="hint"><ha-icon icon="mdi:thermometer-off"></ha-icon><span>${airing.sensors_changed?.includes('temperature')
          ? this._t('One of this room\'s temperature sensors stopped or started reporting during this airing, so the temperature is left out until the airing ends.')
          : this._t('No temperature comes from the SmartHomeShop sensors of this room. Check them in Home Assistant.')}</span></p>`
          : noWarmth ? html`<p class="hint"><ha-icon icon="mdi:thermometer-off"></ha-icon><span>${admin
            ? this._t('No temperature comes from the SmartHomeShop sensors of this room, so its humidity is not judged. Check them in Home Assistant.')
            : this._t('Its humidity is not judged without a temperature. An administrator can check its sensors.')}</span></p>` : nothing}
        ${assumed ? html`<p class="hint"><ha-icon icon="mdi:floor-plan"></ha-icon><span>${admin
          ? this._t('The floor plan shows no window here, so the advice assumes one. Change this in the settings if the room has none.')
          : this._t('The floor plan shows no window here, so the advice assumes one.')}</span></p>` : nothing}
        ${airing && percent != null ? html`
          <div class="progress ${badge.tone}" role="progressbar" aria-label=${this._t('Airing progress')} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${percent} aria-valuetext=${progressLabel}><span style="width: ${percent}%"></span></div>
          <p class="progress-label" aria-hidden="true">${this._q(progressLabel)}</p>
        ` : nothing}
        ${reason ? html`<p class="why">${reason}</p>` : nothing}
        ${standing ? html`<p class="hint" data-standing><ha-icon icon="mdi:access-point-network-off"></ha-icon><span>${standing}</span></p>` : nothing}
        ${effect ? html`
          <p class="hint ${advice?.effect || ''}">
            <ha-icon icon=${advice?.effect === 'dries' ? 'mdi:water-minus-outline' : advice?.effect === 'moistens' ? 'mdi:water-plus-outline' : 'mdi:water-outline'}></ha-icon>
            <span>${this._p(effect)}${advice?.outdoor_humidity_assumed && advice.effect === 'dries' ? ` ${this._t('Outdoor humidity is unknown, so this is an estimate.')}` : ''}</span>
          </p>
        ` : nothing}
        ${limit && !snoozed ? html`<p class="hint"><ha-icon icon=${airLimitIcon(limitPhrase)}></ha-icon><span>${limit}</span></p>` : nothing}
        ${mouldNote ? html`<p class="hint"><ha-icon icon="mdi:wall"></ha-icon><span>${mouldNote}</span></p>` : nothing}
        ${missing.length ? html`<p class="hint"><ha-icon icon="mdi:link-variant-off"></ha-icon><span>${this._t(missing.length === 1
          ? 'A window contact of this room is no longer available in Home Assistant: {contacts}. Until it is unticked, the window cannot count as closed.'
          : 'Window contacts of this room are no longer available in Home Assistant: {contacts}. Until they are unticked, the window cannot count as closed.', { contacts: this._list(missing.map(entity => advice?.missing_contact_names?.[entity] || entity)) })} ${admin
          ? html`<button class="link" type="button" data-contact-settings aria-describedby="air-room-${room.room_id}" @click=${() => this._openSettings(room.room_id)}>${this._t('Open the room settings')}</button>`
          : this._t(missing.length === 1 ? 'An administrator can untick it in the settings.' : 'An administrator can untick them in the settings.')}</span></p>` : nothing}
        ${advice && (advice.available || advice.co2 != null || advice.temperature != null || advice.humidity != null) ? html`
          <div class="chips">
            ${advice.co2 != null ? html`<span class="chip"><ha-icon class="co2" icon="mdi:molecule-co2" aria-hidden="true"></ha-icon><span class="sr-only">${this._t('CO2')} </span>${advice.co2} ppm${advice.co2_estimated && !advice.co2_held ? html` <small>${this._t(advice.co2_standing ? (advice.co2_last_reading ? 'last reading' : 'last estimate') : 'estimated')}</small>` : nothing}</span>` : nothing}
            ${advice.temperature != null ? html`<span class="chip"><ha-icon icon="mdi:thermometer" aria-hidden="true"></ha-icon><span class="sr-only">${this._t('Temperature')} </span>${this._number(advice.temperature, 1)} °C</span>` : nothing}
            ${advice.humidity != null ? html`<span class="chip"><ha-icon icon="mdi:water-percent" aria-hidden="true"></ha-icon><span class="sr-only">${this._t('Humidity')} </span>${Math.round(advice.humidity)}%</span>` : nothing}
            ${mould ? html`
              <button class="chip chip-toggle ${mould}" type="button" aria-expanded=${mouldOpen ? 'true' : 'false'} aria-controls=${mouldOpen ? `air-mould-${room.room_id}` : nothing} @click=${() => this._toggleMould(room.room_id)}>
                <ha-icon icon="mdi:wall"></ha-icon>${this._t(mould === 'high' ? 'Mould risk high' : 'Mould risk raised')}<ha-icon class="more" icon=${mouldOpen ? 'mdi:chevron-up' : 'mdi:chevron-down'}></ha-icon>
              </button>
            ` : nothing}
          </div>
          ${mouldOpen ? html`<p class="hint" id="air-mould-${room.room_id}"><ha-icon icon="mdi:wall"></ha-icon><span>${advice.day_hours != null && advice.day_hours < 24
            ? this._t('Estimated from the humidity in the room over the past {hours} hours and how cold the walls get. Mould grows where a wall stays damp for days.', { hours: Math.max(1, Math.round(advice.day_hours)) })
            : this._t('Estimated from the humidity in the room over the past day and how cold the walls get. Mould grows where a wall stays damp for days.')} ${this._t('To lower the risk, air when the advice asks for it and keep the room warm.')}</span></p>` : nothing}
        ` : nothing}
        <div class="facts">
          <span>${lastAired ? this._t('Last aired {when}', { when: this._p(lastAired) }) : this._t('Not aired yet')}</span>
          ${next ? html`<span>${this._t('Next airing {when}', { when: this._p(next) })}</span>` : nothing}
          ${paused && !snoozed && advice?.snoozed_until ? html`<span>${this._t('Reminders paused until {time}', { time: this._time(advice.snoozed_until) })}</span>` : nothing}
          ${advice && advice.airings_today > 0 ? html`<span>${advice.minutes_today >= 1
            ? this._t(advice.airings_today === 1 ? 'Aired once today, {minutes} min' : 'Aired {count} times today, {minutes} min', { count: advice.airings_today, minutes: advice.minutes_today })
            : this._t(advice.airings_today === 1 ? 'Aired once today' : 'Aired {count} times today', { count: advice.airings_today })}</span>` : nothing}
          ${through ? html`<span>${this._t('Aired through')}${this._colon()}<span data-i18n-ignore>${through}</span></span>` : nothing}
          ${advice?.learned
            ? html`<span>${samples === 1 ? this._t('Learned from 1 airing') : this._t('Learned from {count} airings', { count: samples })}</span>`
            : unmeasured ? nothing : html`<span>${this._t('Still learning this room')}</span>`}
        </div>
        ${actingName ? html`<p class="status pending"><span class="spinner" aria-hidden="true"></span><span>${this._t(actingText, { room: actingName })}</span></p>` : nothing}
        <div role="status" aria-live="polite">${pending
          ? html`<p class="status pending"><span class="spinner" aria-hidden="true"></span><span>${pending.text}</span></p>`
          : notice ? html`<p class="status ${notice.error ? 'error' : notice.info ? 'info' : ''}"><ha-icon icon=${notice.error ? 'mdi:alert-circle-outline' : notice.info ? 'mdi:information-outline' : 'mdi:check-circle-outline'}></ha-icon><span>${notice.text}</span></p>` : nothing}</div>
        ${advice ? this._renderActions(room, advice, paused, admin, contactSilent, nothingToChoose) : nothing}
      </article>
    `;
  }

  private _renderActions(
    room: AirRoom,
    advice: AirAdvice,
    paused: boolean,
    admin: boolean,
    contactSilent: boolean,
    nothingToChoose = false,
  ): TemplateResult | typeof nothing {
    const id = room.room_id;
    const heading = `air-room-${id}`;
    // Waits while an action runs for this room or for a room its buttons also
    // count for, as that action may record, pause or end it already.
    const busy = [id, ...(advice.action_room_ids ?? []), ...(advice.closes_with_ids ?? [])].some(item => this._busy[item]);
    // Not disabled: the keyboard stays on a button while it waits, and a
    // press does nothing until the answer is in.
    const wait = busy ? 'true' : 'false';
    // Mark as aired, Pause and Resume also count for the other rooms of the
    // request, or for the rooms paused with this one: said with the buttons.
    const others = advice.action_rooms ?? [];
    const scope = `air-scope-${id}`;
    const line = (text: string, values: Record<string, string | number>) =>
      html`<p class="scope" id=${scope}><ha-icon icon="mdi:link-variant"></ha-icon><span>${this._t(text, values)}</span></p>`;
    const rooms = this._list(others);
    if (this._snoozeRoom === id) {
      // An action pressed on another card only makes the hours wait: closing
      // this row changes nothing on the server.
      const pausing = this._pending[id]?.kind === 'pause';
      return html`
        <div class="snooze-row" role="group" aria-labelledby="air-pause-${id} ${heading}" aria-describedby=${others.length ? scope : nothing} @keydown=${(event: KeyboardEvent) => {
          if (event.key !== 'Escape') return;
          event.preventDefault();
          // The pause chosen here cannot be called back: the row stays until it is done.
          if (!pausing) this._closeSnooze(id);
        }}>
          <div class="snooze-head">
            <span id="air-pause-${id}">${this._t('Pause reminders for')}</span>
            <button class="link" type="button" aria-disabled=${pausing ? 'true' : 'false'} @click=${() => !pausing && this._closeSnooze(id)}>${this._t('Cancel')}</button>
          </div>
          ${others.length ? line('These buttons also count for {rooms}.', { rooms }) : nothing}
          <div class="snooze-choices" aria-busy=${busy ? 'true' : 'false'}>
            ${SNOOZE_HOURS.map(hours => html`
              <button class="btn" type="button" aria-disabled=${wait} @click=${() => !busy && this._pause(id, hours)}>${this._pending[id]?.kind === 'pause' && this._pending[id]?.hours === hours ? html`<span class="spinner" aria-hidden="true"></span>` : nothing}${this._t(hours === 1 ? '{count} hour' : '{count} hours', { count: hours })}</button>
            `)}
          </div>
        </div>
      `;
    }
    // An airing recognised from the readings can be corrected; a window contact
    // knows best, unless it stopped reporting.
    const detected = advice.airing?.source === 'detected';
    // Fine itself, but its window is needed for the rooms behind it: it can
    // record and pause that request too.
    const needed = airWindowIsNeeded(advice, room.plan);
    // The buttons of the row. I did not air and Choose a room are for this
    // room alone; Window is closed also ends the airings of the rooms aired
    // through the same window, and the others count for the rooms named.
    const ending = detected || contactSilent;
    const closing = ending ? advice.closes_with ?? [] : [];
    // Paused with the request it holds, it records that request like the
    // other rooms of it.
    const mark = !ending && !advice.airing && (needed || Boolean(advice.paused_request && paused)
      || advice.available && !['wait', 'keep_closed', 'warming_up'].includes(advice.state));
    // With no room to choose, a window is drawn in the floor plan instead.
    // Windows drawn as fixed glazing: its settings can say a window opens
    // there, also when there is no room to choose.
    const fixedOnly = Boolean(room.plan.fixed_only);
    const choose = Boolean(admin && room.plan.route_missing && !advice.airing && (!nothingToChoose || fixedOnly));
    // No advice: the sensors of a room are linked in the floor plan. A
    // humidity without its temperature is a sensor to check, not to link,
    // and so is the sensor a number that stands still waits for.
    const plan = admin && !advice.airing && (Boolean(room.plan.route_missing) && nothingToChoose
      || !advice.available && !needed && advice.humidity == null && !advice.co2_standing);
    const pause = !paused && (advice.recommended || needed) && !room.plan.route_missing;
    const scoped = [mark ? 'Mark as aired' : '', paused ? 'Resume' : '', pause ? 'Pause reminders' : ''].filter(Boolean);
    const count = (ending ? (detected ? 2 : 1) : 0) + (choose ? 1 : 0) + (plan ? 1 : 0) + scoped.length;
    const told = others.length > 0 && scoped.length > 0;
    // Said for every button of the row, or naming the buttons it is for.
    const named = scoped.map(label => `"${this._t(label)}"`);
    const scopeLine = !told ? nothing : scoped.length === count
      ? line(count === 1 ? 'This button also counts for {rooms}.' : 'These buttons also count for {rooms}.', { rooms })
      : named.length === 1
        ? line('{button} also counts for {rooms}.', { button: named[0], rooms })
        : line('{buttons} also count for {rooms}.', { buttons: this._list(named), rooms });
    const described = told ? `${heading} ${scope}` : heading;
    // Window is closed ends the airing of the rooms that window airs too:
    // said with the button, as for the buttons of a request.
    const closeScope = `air-close-scope-${id}`;
    const closeLine = closing.length
      ? html`<p class="scope" id=${closeScope}><ha-icon icon="mdi:link-variant"></ha-icon><span>${this._t('{button} also counts for {rooms}.', { button: `"${this._t('Window is closed')}"`, rooms: this._list(closing) })}</span></p>`
      : nothing;
    const buttons: TemplateResult[] = [];
    if (ending) {
      buttons.push(html`
        <button class="btn" type="button" aria-describedby=${closing.length ? `${heading} ${closeScope}` : heading} aria-disabled=${wait} @click=${() => !busy && this._endAiring(id, true, advice.airing?.started)}>
          ${this._pending[id]?.kind === 'end' ? html`<span class="spinner" aria-hidden="true"></span>` : html`<ha-icon icon="mdi:window-closed-variant"></ha-icon>`}${this._t('Window is closed')}
        </button>
      `);
      if (detected) {
        buttons.push(html`
          <button class="btn" type="button" aria-describedby=${heading} aria-disabled=${wait} @click=${() => !busy && this._endAiring(id, false, advice.airing?.started)}>
            ${this._pending[id]?.kind === 'notaired' ? html`<span class="spinner" aria-hidden="true"></span>` : html`<ha-icon icon="mdi:close"></ha-icon>`}${this._t('I did not air')}
          </button>
        `);
      }
    } else if (mark) {
      // A room without measurements has nothing to record an airing against,
      // and a room that should stay closed or warm up first is not asked to
      // air, unless the rooms behind it need its window.
      buttons.push(html`
        <button class="btn" type="button" aria-describedby=${described} aria-disabled=${wait} @click=${() => !busy && this._markAired(id)}>
          ${this._pending[id]?.kind === 'aired' ? html`<span class="spinner" aria-hidden="true"></span>` : html`<ha-icon icon="mdi:check"></ha-icon>`}${this._t('Mark as aired')}
        </button>
      `);
    }
    if (choose) {
      buttons.push(html`
        <button class="btn" type="button" aria-describedby=${heading} @click=${() => this._openSettings(id)}>
          <ha-icon icon=${fixedOnly ? 'mdi:cog-outline' : 'mdi:door-open'}></ha-icon>${this._t(fixedOnly ? 'Open the room settings' : 'Choose a room')}
        </button>
      `);
    }
    if (plan) {
      buttons.push(html`
        <button class="btn" type="button" data-open-plan aria-describedby=${heading} @click=${() => this._openPlan()}>
          <ha-icon icon="mdi:floor-plan"></ha-icon>${this._t('Open floor plan')}
        </button>
      `);
    }
    if (paused) {
      buttons.push(html`
        <button class="btn" type="button" data-resume=${id} aria-describedby=${described} aria-disabled=${wait} @click=${() => !busy && this._pause(id, 0)}>
          ${this._pending[id]?.kind === 'resume' ? html`<span class="spinner" aria-hidden="true"></span>` : html`<ha-icon icon="mdi:play"></ha-icon>`}${this._t('Resume')}
        </button>
      `);
    } else if (pause) {
      // A room with no way to air it gets no reminders to pause.
      buttons.push(html`
        <button class="btn" type="button" data-pause=${id} aria-describedby=${described} aria-disabled=${wait} @click=${() => !busy && this._openSnooze(id)}>
          <ha-icon icon="mdi:bell-sleep-outline"></ha-icon>${this._t('Pause reminders')}
        </button>
      `);
    }
    if (!buttons.length) return nothing;
    return html`
      ${scopeLine}
      ${closeLine}
      <div class="actions" aria-busy=${busy ? 'true' : 'false'}>${buttons}</div>
    `;
  }

  private _renderDialog(overview: AirOverview): TemplateResult | typeof nothing {
    const home = this._home;
    if (!home) return nothing;
    const options = overview.options;
    // Who gets the messages when that is not what the choice suggests.
    const sendHelp = !options.notify_services.length
      ? this._t('No phones with the Home Assistant app were found yet.')
      : home.notify.targets === 'home' && options.phones_linked === false
        ? this._t('No phone is linked to a person in Home Assistant yet, so every phone gets the messages for now.')
        : '';
    // Ticked phones that are gone stay listed until they are unticked.
    const gonePhones = airGone(this._base?.settings.notify.services, home.notify.services, options.notify_services);
    // More phones than are kept: said, and the rest cannot be ticked once full.
    const phonesCapped = options.notify_services.length + gonePhones.length > AIR_MAX_PHONES;
    const phonesFull = home.notify.services.length >= AIR_MAX_PHONES;
    // Chosen phones, but none of them ticked: every message would go nowhere.
    const noPhone = home.notify.targets === 'services' && options.notify_services.length > 0
      && !home.notify.services.some(service => options.notify_services.includes(service));
    // No kind of message ticked: none would be sent at all.
    const noKind = !home.notify.recommend && !home.notify.wider && !home.notify.enough && !home.notify.close;
    const detected = options.weather_entities.find(entity => entity.entity_id === options.detected_weather_entity);
    // A chosen weather source that is gone: what is used until another is chosen.
    const weatherGone = Boolean(home.outdoor.weather_entity)
      && !options.weather_entities.some(entity => entity.entity_id === home.outdoor.weather_entity);
    const usedWeather = overview.outdoor?.weather_entity;
    const usedName = options.weather_entities.find(entity => entity.entity_id === usedWeather)?.name;
    const weatherHelp = !weatherGone
      ? ''
      : usedName && usedWeather !== home.outdoor.weather_entity
        ? this._t('This weather source is no longer available. Until you choose another, {name} is used.', { name: usedName })
        : this._t('This weather source is no longer available. Choose another so the advice knows the outdoor air.');
    // Phones the last message could not be sent to, as the dialog stands; a
    // test says more.
    const failedPhones = this._failedPhones(overview.failed_phones, home.notify);
    const value = (event: Event): string => (event.currentTarget as HTMLInputElement | HTMLSelectElement).value;
    const checked = (event: Event): boolean => (event.currentTarget as HTMLInputElement).checked;
    // The rooms as the dialog stands, to work out how each one is aired.
    const routeRooms = this._routeRooms(overview);
    // A blank or unreadable field keeps the value it had; a value out of
    // range is set to the nearest allowed one, visibly in the field.
    const number = (event: Event, fallback: number): number => {
      const input = event.currentTarget as HTMLInputElement;
      const raw = input.value.trim();
      const parsed = Number(raw);
      let result = raw && Number.isFinite(parsed) ? parsed : fallback;
      const min = Number(input.min);
      const max = Number(input.max);
      if (input.min !== '' && result < min) result = min;
      if (input.max !== '' && result > max) result = max;
      input.value = String(result);
      return result;
    };
    const entitySelect = (
      label: string,
      current: string | null,
      choices: { entity_id: string; name: string }[],
      empty: string,
      change: (entityId: string | null) => void,
      id: string,
      help = '',
    ): TemplateResult => html`
      <div class="field">
        <label for=${id}>${label}</label>
        <select id=${id} aria-describedby=${help ? `${id}-help` : nothing} @change=${(event: Event) => change(value(event) || null)}>
          <option value="" ?selected=${!current}>${empty}</option>
          ${current && !choices.some(choice => choice.entity_id === current) ? html`<option value=${current} selected>${`${current} (${this._t('no longer available')})`}</option>` : nothing}
          ${choices.map(choice => html`<option value=${choice.entity_id} ?selected=${choice.entity_id === current} data-i18n-ignore>${choice.name}</option>`)}
        </select>
        ${help ? html`<small class="help" id="${id}-help">${help}</small>` : nothing}
      </div>
    `;
    // Long lists get Home Assistant's own picker, with search. It shows its
    // own label and help, and names the field after the label.
    const entityPicker = (
      label: string,
      current: string | null,
      domains: string[],
      deviceClass: string | null,
      empty: string,
      change: (entityId: string | null) => void,
      help = '',
    ): TemplateResult => html`
      <div class="field">
        <ha-entity-picker
          .hass=${this.hass}
          .label=${label}
          .helper=${help || undefined}
          .value=${current || ''}
          .includeDomains=${domains}
          .includeDeviceClasses=${deviceClass ? [deviceClass] : undefined}
          .placeholder=${empty}
          .allowCustomEntity=${false}
          @value-changed=${(event: CustomEvent<{ value?: string }>) => change(event.detail?.value || null)}
        ></ha-entity-picker>
      </div>
    `;
    return html`
      <div class="backdrop" @click=${() => this._closeSettings()}>
        <section class="dialog" role="dialog" aria-modal="true" aria-labelledby="air-settings-title" aria-describedby="air-settings-intro" tabindex="-1" @click=${(event: Event) => event.stopPropagation()} @keydown=${(event: KeyboardEvent) => this._dialogKeydown(event)}>
          <div class="dialog-head">
            <div>
              <h2 id="air-settings-title">${this._t('Air advice settings')}</h2>
            </div>
            <button class="dialog-close" type="button" aria-label=${this._t('Close')} aria-disabled=${this._saving ? 'true' : 'false'} @click=${() => this._closeSettings()}><ha-icon icon="mdi:close"></ha-icon></button>
          </div>
          <div class="sr-only" role="status" aria-live="polite">${this._dialogStatus}</div>
          <div class="dialog-body" ?inert=${this._saving}>
            <p class="dialog-intro" id="air-settings-intro">${this._t('Advice on when and how long to air each room, from the sensors in the room and the air outside.')}</p>
            <div class="group">
              <div class="switch-row">
                <span>${this._t('Give air advice')}</span>
                <ha-switch aria-label=${this._t('Give air advice')} .checked=${home.enabled} @change=${(event: Event) => this._setHome({ enabled: checked(event) })}></ha-switch>
              </div>
            </div>

            <div class="group">
              <h3>${this._t('Outdoor air')}</h3>
              <p>${this._t('The advice compares the air in the room with the air outside.')}</p>
              ${entitySelect(
                this._t('Weather'),
                home.outdoor.weather_entity,
                options.weather_entities,
                detected ? `${this._t('Automatic')} (${detected.name})` : this._t('Automatic'),
                entityId => this._setHome({ outdoor: { ...home.outdoor, weather_entity: entityId } }),
                'air-weather',
                weatherHelp,
              )}
              ${entityPicker(
                this._t('Outdoor temperature sensor'),
                home.outdoor.temperature_entity,
                ['sensor'],
                'temperature',
                this._t('From the weather'),
                entityId => this._setHome({ outdoor: { ...home.outdoor, temperature_entity: entityId } }),
                this._t('Choose your outdoor sensor for local readings. Leave empty to use the weather.'),
              )}
              ${entityPicker(
                this._t('Outdoor humidity sensor'),
                home.outdoor.humidity_entity,
                ['sensor'],
                'humidity',
                this._t('From the weather'),
                entityId => this._setHome({ outdoor: { ...home.outdoor, humidity_entity: entityId } }),
                this._t('Leave empty to use the weather.'),
              )}
            </div>

            <div class="group">
              <h3>${this._t('Heating season')}</h3>
              <p>${this._t('In the heating season, airing is kept short so the room does not cool down too much.')}</p>
              <div class="field">
                <label for="air-heating">${this._t('Heating')}</label>
                <select id="air-heating" @change=${(event: Event) => this._setHome({ heating: { ...home.heating, mode: value(event) as AirHomeSettings['heating']['mode'] } })}>
                  <option value="auto" ?selected=${home.heating.mode === 'auto'}>${this._t('By outdoor temperature')}</option>
                  <option value="entity" ?selected=${home.heating.mode === 'entity'}>${this._t('By a thermostat or switch')}</option>
                  <option value="on" ?selected=${home.heating.mode === 'on'}>${this._t('Always heating')}</option>
                  <option value="off" ?selected=${home.heating.mode === 'off'}>${this._t('Never heating')}</option>
                </select>
              </div>
              ${home.heating.mode === 'entity' ? entityPicker(
                this._t('Thermostat or switch'),
                home.heating.entity,
                HEATING_DOMAINS,
                null,
                this._t('Choose'),
                entityId => this._setHome({ heating: { ...home.heating, entity: entityId } }),
                `${this._t('A thermostat in a mode that can heat, such as heat or auto, counts while it heats or while it is cold outside.')} ${this._t('Without one, or while it is unavailable, the outdoor temperature below decides.')}`,
              ) : nothing}
              ${home.heating.mode === 'auto' || home.heating.mode === 'entity' ? html`
                <div class="field">
                  <label for="air-heating-below">${this._t('Heating when colder than (°C)')}</label>
                  <input id="air-heating-below" type="number" min="5" max="25" step="0.5" aria-describedby="air-heating-below-help" .value=${String(home.heating.below)} @change=${(event: Event) => this._setHome({ heating: { ...home.heating, below: number(event, home.heating.below) } })}>
                  <small class="help" id="air-heating-below-help">${this._t('Average outdoor temperature of the past day.')} ${this._t('From {min} to {max}.', { min: 5, max: 25 })}</small>
                </div>
              ` : nothing}
            </div>

            <div class="group">
              <h3>${this._t('Comfort')}</h3>
              <p>${this._t('A room asks for fresh air from 1200 ppm CO2, and an airing aims for about 650 ppm.')}</p>
              <div class="field">
                <label for="air-humidity-target">${this._t('Highest comfortable humidity (%)')}</label>
                <input id="air-humidity-target" type="number" min="40" max="75" step="1" aria-describedby="air-humidity-target-help" .value=${String(home.humidity_target)} @change=${(event: Event) => this._setHome({ humidity_target: number(event, home.humidity_target) })}>
                <small class="help" id="air-humidity-target-help">${this._t('The room asks to be aired from about {value}%.', { value: home.humidity_target + HUMIDITY_REQUEST_POINTS })} ${this._t('60 suits most homes.')} ${this._t('From {min} to {max}.', { min: 40, max: 75 })}</small>
              </div>
              <div class="field">
                <label for="air-insulation">${this._t('Insulation of the home')}</label>
                <select id="air-insulation" aria-describedby="air-insulation-help" @change=${(event: Event) => this._setHome({ insulation: value(event) as AirHomeSettings['insulation'] })}>
                  <option value="poor" ?selected=${home.insulation === 'poor'}>${this._t('Poor, older home')}</option>
                  <option value="average" ?selected=${home.insulation === 'average'}>${this._t('Average')}</option>
                  <option value="good" ?selected=${home.insulation === 'good'}>${this._t('Well insulated')}</option>
                  <option value="new" ?selected=${home.insulation === 'new'}>${this._t('New build')}</option>
                </select>
                <small class="help" id="air-insulation-help">${this._t('Tells how cold the walls get, for the mould risk.')}</small>
              </div>
              <div class="field">
                <label for="air-max-drop">${this._t('Maximum cooling while airing (°C)')}</label>
                <input id="air-max-drop" type="number" min="0.5" max="6" step="0.5" aria-describedby="air-max-drop-help" .value=${String(home.max_temperature_drop)} @change=${(event: Event) => this._setHome({ max_temperature_drop: number(event, home.max_temperature_drop) })}>
                <small class="help" id="air-max-drop-help">${this._t('During the heating season, the advice asks to close the window once the room has cooled about this much.')} ${this._t('From {min} to {max}.', { min: this._number(0.5, 1), max: 6 })}</small>
              </div>
            </div>

            <div class="group">
              <h3>${this._t('Notifications')}</h3>
              <p>${this._t('A message on your phone when a room needs air, when its window should be opened wider, when it is aired enough and when the window should close.')}</p>
              <div class="switch-row">
                <span>${this._t('Send notifications')}</span>
                <ha-switch aria-label=${this._t('Send notifications')} .checked=${home.notify.enabled} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, enabled: checked(event) } })}></ha-switch>
              </div>
              ${home.notify.enabled ? html`
                <div class="field">
                  <label for="air-send-to">${this._t('Send to')}</label>
                  <select id="air-send-to" aria-describedby=${sendHelp ? 'air-send-to-help' : nothing} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, targets: value(event) as AirHomeSettings['notify']['targets'] } })}>
                    <option value="home" ?selected=${home.notify.targets === 'home'}>${this._t('People who are at home')}</option>
                    <option value="all" ?selected=${home.notify.targets === 'all'}>${this._t('Every phone')}</option>
                    <option value="services" ?selected=${home.notify.targets === 'services'}>${this._t('Chosen phones')}</option>
                  </select>
                  ${sendHelp ? html`<small class="help" id="air-send-to-help">${sendHelp}</small>` : nothing}
                </div>
                ${home.notify.targets === 'services' ? html`
                  ${this._limitLine('air-phones-limit', AIR_MAX_PHONES, phonesCapped, phonesFull)}
                  <div class="checks" role="group" aria-label=${this._t('Chosen phones')} aria-describedby=${[noPhone ? 'air-phones-help' : '', phonesCapped ? 'air-phones-limit' : ''].filter(Boolean).join(' ') || nothing}>
                    ${[...options.notify_services, ...gonePhones].map(service => html`
                      <label class="check">
                        <input type="checkbox" .checked=${home.notify.services.includes(service)} ?disabled=${phonesFull && !home.notify.services.includes(service)} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, services: checked(event) ? [...home.notify.services, service] : home.notify.services.filter(item => item !== service) } })}>
                        <span><span data-i18n-ignore>${this._phone(service)}</span>${gonePhones.includes(service) ? html` <span class="gone">${this._t('No longer available')}</span>` : nothing}</span>
                      </label>
                    `)}
                  </div>
                  ${noPhone ? html`<small class="phones-help" id="air-phones-help">${this._t('Tick at least one phone, or no messages are sent.')}</small>` : nothing}
                ` : nothing}
                <div class="field choices" role="group" aria-labelledby="air-notify-kinds" aria-describedby=${noKind ? 'air-notify-kinds-none air-notify-kinds-help' : 'air-notify-kinds-help'}>
                  <span class="label" id="air-notify-kinds">${this._t('Send a message for')}</span>
                  <div class="checks">
                    <label class="check"><input type="checkbox" .checked=${home.notify.recommend} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, recommend: checked(event) } })}><span>${this._t('Time to air')}</span></label>
                    <label class="check"><input type="checkbox" .checked=${home.notify.wider} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, wider: checked(event) } })}><span>${this._t('Open the window wider')}</span></label>
                    <label class="check"><input type="checkbox" .checked=${home.notify.enough} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, enough: checked(event) } })}><span>${this._t('Aired enough')}</span></label>
                    <label class="check"><input type="checkbox" .checked=${home.notify.close} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, close: checked(event) } })}><span>${this._t('Close the window')}</span></label>
                  </div>
                  ${noKind ? html`<small class="phones-help" id="air-notify-kinds-none">${this._t('Tick at least one, or no messages are sent.')}</small>` : nothing}
                  <small class="help" id="air-notify-kinds-help">${this._q(this._t('"Aired enough" also covers "Cool enough", "Airing time is over" and "Check the window". "Close the window" also covers "Time to close the window".'))}</small>
                </div>
                <div class="field">
                  <label for="air-quiet-start">${this._t('Quiet from')}</label>
                  <input id="air-quiet-start" type="time" aria-describedby="air-quiet-help" .value=${home.notify.quiet_start} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, quiet_start: value(event) || home.notify.quiet_start } })}>
                </div>
                <div class="field">
                  <label for="air-quiet-end">${this._t('Quiet until')}</label>
                  <input id="air-quiet-end" type="time" aria-describedby="air-quiet-help" .value=${home.notify.quiet_end} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, quiet_end: value(event) || home.notify.quiet_end } })}>
                  <small class="help" id="air-quiet-help">${this._q(this._t('Messages wait until these hours end. "Aired enough" and "Close the window" still come when the window was opened less than an hour ago. "Open the window wider" always waits.'))} ${this._t('Set both to the same time to get messages at any hour.')}</small>
                </div>
                <div class="field">
                  <label for="air-cooldown">${this._t('Minutes between reminders to air a room')}</label>
                  <input id="air-cooldown" type="number" min="15" max="720" step="15" aria-describedby="air-cooldown-help" .value=${String(home.notify.cooldown_minutes)} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, cooldown_minutes: number(event, home.notify.cooldown_minutes) } })}>
                  <small class="help" id="air-cooldown-help">${this._t('From {min} to {max}.', { min: 15, max: 720 })} ${this._t('A reminder can come sooner when another room starts to need the same window.')}</small>
                </div>
                ${failedPhones.length && !this._testResult ? html`
                  <p class="status warn failed-phones" tabindex="-1"><ha-icon icon="mdi:cellphone-off"></ha-icon><span>${this._t('The last message to {phones} could not be sent.', { phones: this._list(failedPhones) })} ${this._t('Send a test message to check.')}${home.notify.targets === 'services' ? html` ${this._t('If a phone keeps failing, untick it under Chosen phones.')}` : nothing}</span></p>
                ` : nothing}
                <div class="test-row">
                  <button class="btn test-send" type="button" aria-disabled=${this._testing ? 'true' : 'false'} @click=${() => !this._testing && this._sendTest()}>
                    ${this._testing ? html`<span class="spinner" aria-hidden="true"></span>` : html`<ha-icon icon="mdi:cellphone-message"></ha-icon>`}${this._t('Send a test message')}
                  </button>
                  <div role="status" aria-live="polite">${this._testing ? html`<p class="status sending">${this._t('Sending...')}</p>` : this._testResult ? html`<p class="status ${this._testResult.error ? 'error' : this._testResult.info ? 'info' : ''}"><ha-icon icon=${this._testResult.error ? 'mdi:alert-circle-outline' : this._testResult.info ? 'mdi:information-outline' : 'mdi:check-circle-outline'}></ha-icon><span>${this._testResult.text}</span></p>` : nothing}</div>
                  ${this._testResult?.everyPhone ? html`
                    <button class="btn" type="button" aria-disabled=${this._testing ? 'true' : 'false'} @click=${() => !this._testing && this._sendTest('all')}>
                      <ha-icon icon="mdi:cellphone-message"></ha-icon>${this._t('Send to every phone instead')}
                    </button>
                  ` : nothing}
                </div>
              ` : nothing}
            </div>

            ${overview.rooms.length ? html`
              <div class="group">
                <h3>${this._t('Per room')}</h3>
                <p>${this._t('Windows and doors come from the floor plan. Change a room here when the plan does not tell the whole story.')}</p>
                ${overview.rooms.map(room => this._renderRoomSettings(room, overview, routeRooms, value, checked))}
              </div>
            ` : nothing}
          </div>
          <div class="dialog-foot">
            ${this._confirmDiscard ? html`
              <p class="discard" role="alert">${this._t('Discard your changes?')}</p>
              <button class="btn discard-keep" type="button" @click=${() => this._keepEditing()}>${this._t('Keep editing')}</button>
              <button class="btn danger" type="button" @click=${() => this._closeSettings(true)}>${this._t('Discard')}</button>
            ` : html`
              ${this._dialogError ? html`<p class="status error" role="alert"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>${this._dialogError}</span></p>` : nothing}
              <button class="btn dialog-cancel" type="button" ?disabled=${this._saving} @click=${() => this._closeSettings()}>${this._t('Cancel')}</button>
              <button class="btn primary" type="button" aria-disabled=${this._saving ? 'true' : 'false'} @click=${() => this._save()}>${this._saving ? html`<span class="spinner" aria-hidden="true"></span>${this._t('Saving...')}` : this._t('Save')}</button>
            `}
          </div>
        </section>
      </div>
    `;
  }

  private _renderRoomSettings(
    room: AirRoom,
    overview: AirOverview,
    routeRooms: AirRouteRoom[],
    value: (event: Event) => string,
    checked: (event: Event) => boolean,
  ): TemplateResult {
    const id = room.room_id;
    const settings = this._rooms[id];
    if (!settings) return html``;
    // Another room forgets what it learned: one at a time, and it says which.
    const elsewhere = Boolean(this._forgetting) && this._forgetting !== id;
    // Only a room with a window that opens can air another room, as the
    // settings stand now, unsaved changes included.
    const opens = (other: AirRoom): boolean => this._opens(other);
    // How it is aired as the dialog stands, by the rule of the integration:
    // what a save makes of it, also of a change in another room.
    const route = airRoute(id, routeRooms);
    const ticked = settings.via_room_ids.length > 0;
    // What a save gives once nothing is ticked here, as the dialog stands.
    const blank = ticked
      ? airRoute(id, routeRooms.map(other => (other.id === id ? { ...other, via: [] } : other)))
      : route;
    // What its doors give, whatever its own window: the rooms listed first.
    const doorIds = airDoorRoute(id, routeRooms);
    const current = new Set(room.plan.via);
    // Ticked when the settings opened or since: listed until they close.
    const kept = new Set([...(this._viaKept[id] ?? []), ...settings.via_room_ids]);
    const named = (ids: string[]): AirRoom[] =>
      ids.map(otherId => overview.rooms.find(other => other.room_id === otherId)).filter((other): other is AirRoom => Boolean(other));
    // Ticked rooms and contacts that are gone stay listed until they are unticked.
    const saved = this._base?.rooms[id];
    // The rooms to tick, in an order that does not follow the ticks made
    // since the settings opened.
    const choices = airViaChoices({
      roomId: id,
      rooms: overview.rooms.map(other => ({ id: other.room_id, opens: opens(other) })),
      doors: room.plan.door_neighbours ?? [],
      doorRoute: doorIds,
      current: room.plan.via,
      opened: saved?.via_room_ids ?? [],
      kept: [...kept],
    });
    const candidates = named(choices.all);
    const near = named(choices.near);
    const showAll = this._allVia.includes(id) || !near.length;
    const others = showAll ? candidates : near;
    const hidden = candidates.length - others.length;
    const goneVia = airGone(saved?.via_room_ids, settings.via_room_ids, overview.rooms.map(other => other.room_id));
    // More rooms than are kept: said, and the rest cannot be ticked once full.
    const viaCapped = candidates.length + goneVia.length > AIR_MAX_VIA_ROOMS;
    // Ticked, but without a window that opens: it cannot air this room.
    const closedVia = candidates.filter(other => settings.via_room_ids.includes(other.room_id) && !opens(other));
    const viaFull = settings.via_room_ids.length >= AIR_MAX_VIA_ROOMS;
    // The contacts in the room's own area come first.
    const own = new Set(room.plan.area_contacts);
    const contacts = [...overview.options.contacts].sort((left, right) =>
      Number(own.has(right.entity_id)) - Number(own.has(left.entity_id)));
    const windowless = !route.hasWindow;
    // The boxes also stay for a room that gets a window of its own as the
    // dialog stands: one aired through another room as saved, and one with a
    // room ticked when the settings opened or since, also when that room has
    // no window that opens now. Unticking its last room does not take the
    // boxes away, and such a tick is not kept out of sight. Not with Window
    // set to a window that opens: that wins over any tick.
    const viaField = windowless || (settings.window_mode !== 'window'
      && (kept.size > 0 || (route.source === 'assumed' && !room.plan.has_window)));
    const goneContacts = airGone(saved?.window_entities, settings.window_entities, overview.options.contacts.map(contact => contact.entity_id));
    // More contacts than are kept: said, and the rest cannot be ticked once full.
    const contactsCapped = contacts.length + goneContacts.length > AIR_MAX_CONTACTS;
    const contactsFull = settings.window_entities.length >= AIR_MAX_CONTACTS;
    const contactMode = settings.contact_mode ?? (settings.window_entities.length ? 'chosen' : 'auto');
    const names = new Map(overview.options.contacts.map(contact => [contact.entity_id, contact.name]));
    const areaNames = room.plan.area_contacts.map(entityId => names.get(entityId) || entityId);
    // The contacts that count for this room as the settings stand now: its
    // own, and for a room without a window those of the rooms it is aired
    // through.
    const counted = (other: AirRoom): string[] => {
      const chosen = this._rooms[other.room_id] ?? other.settings;
      const mode = chosen.contact_mode ?? (chosen.window_entities.length ? 'chosen' : 'auto');
      if (mode === 'none') return [];
      return mode === 'chosen' ? chosen.window_entities : other.plan.area_contacts;
    };
    const ownCount = counted(room).length;
    // A room ticked under "Aired through" wins over the doors in the plan,
    // when a window opens there. Without one, the doors decide: also for a
    // room that has a window now and is set to No window that opens, or
    // whose ticks are taken away.
    const viaRooms = named(route.via);
    // The doors are what airs it now, as saved, and a save leaves it so.
    const doorsNow = !room.plan.has_window && !room.settings.via_room_ids.length && doorIds.length > 0 && room.plan.via.join() === doorIds.join();
    // What a save does with the boxes as they are.
    const viaHelp = this._p(airViaHelp(route, blank, settings.via_room_ids, named(blank.via).map(other => other.room_name), doorsNow));
    // No window and no room with one to air it through, as the dialog stands:
    // neither its contacts nor its readings start an airing.
    const noWay = route.missing;
    // A window taken for granted while it follows the floor plan, as the
    // dialog stands: gone once Window is set here.
    const assumed = route.source === 'assumed';
    // What airs it now and still does with the dialog as it stands.
    const usedNow = (other: AirRoom): boolean => !ticked && current.has(other.room_id) && route.via.includes(other.room_id);
    const viaWith = viaRooms.filter(other => counted(other).length);
    const viaNames = viaWith.flatMap(other => counted(other).map(entityId =>
      (other.advice?.missing_contacts ?? []).includes(entityId)
        ? `${names.get(entityId) || other.advice?.missing_contact_names?.[entityId] || entityId} (${this._t('no longer available')})`
        : names.get(entityId) || entityId));
    const facts = [
      room.plan.area_m2 != null ? `${this._number(room.plan.area_m2, Number.isInteger(room.plan.area_m2) ? 0 : 1)} m\u00b2` : '',
      room.plan.volume_m3 != null ? `${this._number(room.plan.volume_m3, 0)} m\u00b3` : '',
    ].filter(Boolean).join(', ');
    const toggle = (list: string[], item: string, on: boolean): string[] =>
      on ? [...list.filter(entry => entry !== item), item] : list.filter(entry => entry !== item);
    return html`
      <details class="room-settings" data-room=${id} ?open=${this._expandRoom === id}>
        <summary>
          <ha-icon icon="mdi:chevron-right"></ha-icon>
          <span class="name" data-i18n-ignore>${room.room_name}</span>
          ${settings.enabled && noWay ? html`<span class="tag warn">${this._t('No way to air it')}</span>` : nothing}
          ${settings.enabled && assumed ? html`<span class="tag info">${this._t('Window assumed')}</span>` : nothing}
          ${settings.enabled && contactMode === 'chosen' && goneContacts.some(entity => settings.window_entities.includes(entity)) ? html`<span class="tag warn">${this._t('Contact gone')}</span>` : nothing}
          ${settings.enabled && viaField && goneVia.some(other => settings.via_room_ids.includes(other)) ? html`<span class="tag warn">${this._t('Room gone')}</span>` : nothing}
          <span class="muted">${settings.enabled ? facts : this._t('Advice off')}</span>
        </summary>
        <div class="room-body">
          <div class="switch-row">
            <span>${this._t('Give advice for this room')}</span>
            <ha-switch aria-label=${this._t('Give advice for this room')} .checked=${settings.enabled} @change=${(event: Event) => this._setRoom(id, { enabled: checked(event) })}></ha-switch>
          </div>
          <div class="field">
            <label for="air-window-${id}">${this._t('Window')}</label>
            <select id="air-window-${id}" aria-describedby="air-window-${id}-help" @change=${(event: Event) => this._setWindowMode(room, value(event) as AirRoomSettings['window_mode'])}>
              <option value="auto" ?selected=${settings.window_mode === 'auto'}>${this._t('From the floor plan')}</option>
              <option value="window" ?selected=${settings.window_mode === 'window'}>${this._t('A window that opens')}</option>
              <option value="none" ?selected=${settings.window_mode === 'none'}>${this._t('No window that opens')}</option>
            </select>
            <small class="help" id="air-window-${id}-help">${room.plan.fixed_only && settings.window_mode === 'auto'
              ? this._q(this._t('Its windows are drawn as "Fixed window". If one of them does open, choose "A window that opens" here, or change its type in the floor plan.'))
              : settings.window_mode === 'auto'
                ? this._t('Windows that open in the floor plan: {count}', { count: room.plan.windows })
                : this._t('Windows that open in the floor plan: {count}. This choice is used instead.', { count: room.plan.windows })}</small>
          </div>
          ${viaField && (others.length || goneVia.length) ? html`
            <div class="field choices" role="group" aria-labelledby="air-via-${id}-label" aria-describedby="air-via-${id}-help${closedVia.length ? ` air-via-${id}-closed` : ''}${viaCapped ? ` air-via-${id}-limit` : ''}">
              <span class="label" id="air-via-${id}-label">${this._t('Aired through')}</span>
              <small class="help" id="air-via-${id}-help">${viaHelp}</small>
              ${this._limitLine(`air-via-${id}-limit`, AIR_MAX_VIA_ROOMS, viaCapped, viaFull)}
              <div class="checks" data-via-checks>
                ${repeat(others, other => other.room_id, other => html`
                  <label class="check">
                    <input type="checkbox" .checked=${settings.via_room_ids.includes(other.room_id)} ?disabled=${viaFull && !settings.via_room_ids.includes(other.room_id)} @change=${(event: Event) => this._setVia(id, other.room_id, checked(event), showAll)}>
                    <span><span data-i18n-ignore>${other.room_name}</span>${usedNow(other) ? html` <span class="route-now">${this._t('used now')}</span>` : nothing}${!opens(other) ? html` <span class="gone">${this._t('No window that opens')}</span>` : nothing}</span>
                  </label>
                `)}
                ${repeat(goneVia, other => other, (other, index) => html`
                  <label class="check">
                    <input type="checkbox" .checked=${settings.via_room_ids.includes(other)} ?disabled=${viaFull && !settings.via_room_ids.includes(other)} @change=${(event: Event) => this._setVia(id, other, checked(event), showAll)}>
                    <span class="gone-name">${goneVia.length > 1 ? this._t('Removed room {number}', { number: index + 1 }) : this._t('Removed room')}</span>
                  </label>
                `)}
              </div>
              ${closedVia.length ? html`<small class="phones-help" id="air-via-${id}-closed">${this._t('A ticked room has no window that opens, so it cannot air this room. Untick it, or set a window that opens there.')}</small>` : nothing}
              ${hidden > 0 ? html`
                <button class="link via-more" type="button" @click=${() => this._showAllVia(id, others.length)}>${this._t('Show all rooms ({count} more)', { count: hidden })}</button>
              ` : nothing}
            </div>
          ` : nothing}
          ${viaField && !others.length && !goneVia.length ? html`
            <div class="field choices" data-via-empty>
              <span class="label">${this._t('Aired through')}</span>
              <small class="phones-help">${this._q(this._t('No other room has a window that opens yet, so there is nothing to choose. Draw one in the floor plan, or set Window to "A window that opens" for a room next to it.'))}</small>
            </div>
          ` : nothing}
          <div class="field">
            <label for="air-contacts-${id}">${this._t('Window contacts')}</label>
            <select id="air-contacts-${id}" aria-describedby="air-contacts-${id}-help" @change=${(event: Event) => this._setRoom(id, { contact_mode: value(event) as AirRoomSettings['contact_mode'] })}>
              <option value="auto" ?selected=${contactMode === 'auto'}>${this._t('From the room\'s area')}</option>
              <option value="chosen" ?selected=${contactMode === 'chosen'}>${this._t('Choose contacts')}</option>
              <option value="none" ?selected=${contactMode === 'none'}>${this._t(windowless ? 'No contacts of its own' : 'No contacts')}</option>
            </select>
            <small class="help" id="air-contacts-${id}-help">
              ${contactMode === 'auto' && !noWay ? html`<span class="line">${areaNames.length
                ? html`${this._t('Used now')}${this._colon()}<span data-i18n-ignore>${areaNames.join(', ')}</span>`
                : this._t('No window contact was found in the Home Assistant area of this room.')}</span>` : nothing}
              ${viaNames.length ? html`<span class="line">${this._t('Also used, from {rooms}', { rooms: this._list(viaWith.map(other => other.room_name)) })}${this._colon()}<span data-i18n-ignore>${this._list(viaNames)}</span></span>` : nothing}
              ${noWay
                ? html`<span class="line">${this._q(this._t('Until this room has a window that opens or a room to air it through, an airing only counts when you tap "Mark as aired" on its card.'))}</span>`
                : contactMode === 'chosen' && !contacts.length
                ? html`<span class="line">${this._t('No window or door contacts were found in Home Assistant, so the airing is recognised from the measurements.')}</span>`
                : !ownCount && !viaNames.length
                  ? html`<span class="line">${this._t('Without a contact the airing is recognised from the measurements.')}</span>`
                  : nothing}
            </small>
          </div>
          ${contactMode === 'chosen' && (contacts.length || goneContacts.length) ? html`
            ${this._limitLine(`air-contacts-${id}-limit`, AIR_MAX_CONTACTS, contactsCapped, contactsFull)}
            <div class="checks" role="group" aria-label=${this._t('Chosen contacts')} aria-describedby=${contactsCapped ? `air-contacts-${id}-limit` : nothing}>
              ${contacts.map(contact => html`
                <label class="check">
                  <input type="checkbox" .checked=${settings.window_entities.includes(contact.entity_id)} ?disabled=${contactsFull && !settings.window_entities.includes(contact.entity_id)} @change=${(event: Event) => this._setRoom(id, { window_entities: toggle(settings.window_entities, contact.entity_id, checked(event)) })}>
                  <span data-i18n-ignore>${contact.name}</span>
                </label>
              `)}
              ${goneContacts.map(entity => html`
                <label class="check">
                  <input type="checkbox" .checked=${settings.window_entities.includes(entity)} ?disabled=${contactsFull && !settings.window_entities.includes(entity)} @change=${(event: Event) => this._setRoom(id, { window_entities: toggle(settings.window_entities, entity, checked(event)) })}>
                  <span><span data-i18n-ignore>${room.advice?.missing_contact_names?.[entity] || entity}</span> <span class="gone">${this._t('No longer available')}</span></span>
                </label>
              `)}
            </div>
          ` : nothing}
          <div class="field">
            <label for="air-room-target-${id}">${this._t('Highest comfortable humidity (%)')}</label>
            <input id="air-room-target-${id}" type="number" min="40" max="75" step="1" aria-describedby="air-room-target-${id}-help" placeholder=${String(this._home?.humidity_target ?? '')} .value=${settings.humidity_target == null ? '' : String(settings.humidity_target)} @change=${(event: Event) => {
              const input = event.currentTarget as HTMLInputElement;
              const raw = input.value.trim();
              const parsed = Number(raw);
              // Blank follows the home setting; anything else stays in range.
              const target = raw && Number.isFinite(parsed) ? Math.min(75, Math.max(40, parsed)) : null;
              input.value = target == null ? '' : String(target);
              this._setRoom(id, { humidity_target: target });
            }}>
            <small class="help" id="air-room-target-${id}-help">${this._t('The room asks to be aired from about {value}%.', { value: (settings.humidity_target ?? this._home?.humidity_target ?? 60) + HUMIDITY_REQUEST_POINTS })} ${this._t('Leave blank to use the home setting.')} ${this._t('From {min} to {max}.', { min: 40, max: 75 })}</small>
          </div>
          <div class="actions" style="margin-top: 14px">
            ${this._forgotten.includes(id) ? html`<span class="muted forget-done" tabindex="-1">${this._nothingLearned.includes(id)
              ? this._t('Nothing learned for this room yet.')
              : this._t('This room starts learning again.')}</span>` : this._confirmReset === id ? html`
              <span class="muted" id="air-forget-${id}">${this._t('Forget how fast this room airs and cools down, and how fast CO2 and moisture build up in it? This happens right away, even if you do not save.')}</span>
              <button class="btn danger" type="button" aria-describedby="air-forget-${id}${elsewhere ? ` air-forget-busy-${id}` : ''}" aria-disabled=${this._forgetting === id ? 'true' : 'false'} ?disabled=${elsewhere} @click=${() => this._forget(id)}>${this._forgetting === id ? html`<span class="spinner" aria-hidden="true"></span>${this._t('Forgetting...')}` : this._t('Forget')}</button>
              <button class="btn forget-cancel" type="button" aria-describedby="air-forget-${id}" ?disabled=${this._forgetting === id} @click=${() => this._cancelReset(id)}>${this._t('Cancel')}</button>
            ` : html`
              <button class="btn forget-start" type="button" aria-describedby=${elsewhere ? `air-forget-busy-${id}` : nothing} ?disabled=${Boolean(this._forgetting)} @click=${() => this._startReset(id)}>${this._t('Forget what this room learned')}</button>
            `}
          </div>
          ${elsewhere && !this._forgotten.includes(id) ? html`<p class="muted forget-busy" id="air-forget-busy-${id}">${this._t('Forgetting what {room} learned. Wait a moment.', { room: this._roomName(this._forgetting) })}</p>` : nothing}
          ${this._forgetError === id ? html`<p class="status error forget-error" role="alert"><ha-icon icon="mdi:alert-circle-outline"></ha-icon><span>${this._t('That did not work. Try again in a moment.')}</span></p>` : nothing}
        </div>
      </details>
    `;
  }
}

if (!customElements.get('shs-air-advice')) {
  customElements.define('shs-air-advice', AirAdviceSection);
}
