import { LitElement, html, css, nothing, type TemplateResult } from 'lit';
import { property, state } from 'lit/decorators.js';
import type { HomeAssistant } from '../types';
import { panelText } from '../utils/panel-translations';
import {
  airBadge,
  airEffect,
  airHeadline,
  airLimit,
  airMoment,
  airPaused,
  airReason,
  airReplacedLabel,
  airReplacedPercent,
  airSnoozed,
  airUrgency,
  type AirAdvice,
  type AirPhrase,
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
  has_window: boolean;
  via: string[];
  via_names: string[];
  route_missing?: boolean;
  route_windows?: number;
  route_doors?: number;
  route_source?: string;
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
    enough: boolean;
    close: boolean;
  };
}

interface AirNamedEntity {
  entity_id: string;
  name: string;
}

interface AirOverview {
  settings: AirHomeSettings;
  rooms: AirRoom[];
  outdoor: { temperature?: number | null; humidity?: number | null; weather_entity?: string | null };
  /** False when the last update of the advice failed: what is shown may be old. */
  available?: boolean;
  options: {
    weather_entities: AirNamedEntity[];
    detected_weather_entity: string | null;
    notify_services: string[];
    phones_linked?: boolean;
    contacts: AirNamedEntity[];
  };
}

const REFRESH_MS = 20000;
const NOTICE_MS = 8000;
const FOCUSABLE = 'button:not([disabled]), select:not([disabled]), input:not([disabled]), ha-switch, summary';
const SNOOZE_HOURS = [1, 2, 4, 8];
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
  /** What is being sent right now, per room ('' for the whole section). */
  @state() private _busy: Record<string, boolean> = {};
  @state() private _snoozeRoom = '';
  @state() private _now = Date.now();
  @state() private _dialog = false;
  @state() private _home: AirHomeSettings | null = null;
  @state() private _rooms: Record<string, AirRoomSettings> = {};
  @state() private _saving = false;
  @state() private _dialogError = '';
  @state() private _confirmReset = '';
  @state() private _forgotten: string[] = [];
  @state() private _notices: Record<string, { text: string; error?: boolean }> = {};
  @state() private _dirty = false;
  @state() private _confirmDiscard = false;
  @state() private _expandRoom = '';
  private _changedRooms = new Set<string>();
  private _noticeTimers = new Map<string, number>();
  private _opener: HTMLElement | null = null;
  private _timer?: number;
  private _unsupported = false;
  private _loading = false;

  static styles = css`
    :host { display: block; --shs-primary: #4361ee; }
    .section { margin-bottom: 32px; }
    .section-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 0 12px; }
    .section-title { font-size: 16px; font-weight: 600; color: var(--primary-text-color); margin: 0; }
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
    .outdoor.missing { color: #b45309; border-color: color-mix(in srgb, #f59e0b 45%, var(--divider-color)); background: color-mix(in srgb, #f59e0b 9%, var(--card-background-color)); }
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
    .badge { flex: 0 0 auto; padding: 3px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 600; white-space: nowrap; }
    .badge.good { color: #15803d; background: rgba(34, 197, 94, 0.14); }
    .badge.warn { color: #b45309; background: rgba(245, 158, 11, 0.16); }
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
    .status { display: flex; align-items: flex-start; gap: 7px; margin: 0; padding: 8px 10px; border-radius: 9px; font-size: 12.5px; line-height: 1.45; color: var(--primary-text-color); background: color-mix(in srgb, var(--shs-primary) 9%, transparent); }
    .status ha-icon { --mdc-icon-size: 15px; flex: 0 0 auto; margin-top: 1px; color: var(--shs-primary); }
    .status.error { background: color-mix(in srgb, var(--error-color, #ef4444) 10%, transparent); }
    .status.error ha-icon { color: var(--error-color, #ef4444); }
    .room-name:focus { outline: none; }
    .room-name:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; border-radius: 4px; }
    .note.stale { margin-bottom: 12px; color: var(--primary-text-color); border-color: color-mix(in srgb, #f59e0b 45%, var(--divider-color)); background: color-mix(in srgb, #f59e0b 8%, var(--card-background-color)); }
    .note.stale ha-icon { color: #d97706; }
    .progress-label { margin: -4px 0 0; font-size: 12px; color: var(--secondary-text-color); }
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
    .chip.raised { color: #b45309; background: rgba(245, 158, 11, 0.14); }
    .chip.high { color: #b91c1c; background: rgba(239, 68, 68, 0.13); }
    .chip.raised ha-icon, .chip.high ha-icon { color: inherit; }
    .facts { display: flex; flex-wrap: wrap; gap: 4px 14px; padding-top: 10px; border-top: 1px solid var(--divider-color); font-size: 12px; color: var(--secondary-text-color); }
    .actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: auto; }
    .btn {
      display: inline-flex; align-items: center; gap: 6px; padding: 7px 12px; border-radius: 9px;
      border: 1px solid var(--divider-color); background: transparent; color: var(--primary-text-color);
      font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer;
    }
    .btn:hover { border-color: var(--shs-primary); color: var(--shs-primary); }
    .btn.primary { border-color: var(--shs-primary); background: var(--shs-primary); color: #fff; }
    .btn.primary:hover { background: color-mix(in srgb, var(--shs-primary) 88%, black); color: #fff; }
    .btn.danger:hover { border-color: var(--error-color, #ef4444); color: var(--error-color, #ef4444); }
    .btn:disabled { opacity: 0.5; cursor: default; }
    .btn ha-icon { --mdc-icon-size: 15px; }
    .snooze-row { display: grid; gap: 6px; margin-top: auto; font-size: 12px; color: var(--secondary-text-color); }
    .snooze-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .snooze-choices { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
    .snooze-choices .btn { justify-content: center; padding: 6px 4px; text-align: center; }
    .link { padding: 4px 2px; border: 0; background: transparent; color: var(--shs-primary); font: inherit; font-size: 12.5px; font-weight: 600; cursor: pointer; }
    .link:hover { text-decoration: underline; }
    .error { margin: 0 0 12px; color: var(--error-color, #ef4444); font-size: 12.5px; }

    .backdrop { position: fixed; inset: 0; z-index: 20; display: grid; place-items: center; padding: 20px; background: rgba(15, 23, 42, 0.56); }
    .dialog:focus { outline: none; }
    .dialog {
      display: flex; flex-direction: column; width: min(100%, 620px); max-height: min(820px, 92vh);
      border: 1px solid var(--divider-color); border-radius: 16px; background: var(--card-background-color);
      color: var(--primary-text-color); box-shadow: 0 22px 64px rgba(0, 0, 0, 0.34);
    }
    .dialog-head { display: flex; align-items: flex-start; gap: 12px; padding: 18px 20px 15px; border-bottom: 1px solid var(--divider-color); }
    .dialog-head h2 { margin: 0; font-size: 16px; font-weight: 700; line-height: 1.3; }
    .dialog-head p { margin: 3px 0 0; font-size: 12.5px; line-height: 1.45; color: var(--secondary-text-color); }
    .dialog-head div { flex: 1; min-width: 0; }
    .dialog-close { display: grid; place-items: center; width: 36px; height: 36px; flex: 0 0 36px; margin: -6px -8px 0 0; padding: 0; border: 0; border-radius: 10px; background: transparent; color: var(--secondary-text-color); cursor: pointer; }
    .dialog-close:hover { background: var(--secondary-background-color); color: var(--primary-text-color); }
    .dialog-body { flex: 1; overflow-y: auto; padding: 4px 20px 18px; }
    .dialog-foot { display: flex; align-items: center; justify-content: flex-end; gap: 10px; padding: 14px 20px; border-top: 1px solid var(--divider-color); }
    .dialog-foot .error { flex: 1; margin: 0; }
    .dialog-foot .discard { flex: 1; margin: 0; font-size: 13px; color: var(--primary-text-color); }
    .group { padding: 16px 0; border-bottom: 1px solid var(--divider-color); }
    .group:last-child { border-bottom: 0; padding-bottom: 0; }
    .group h3 { margin: 0 0 4px; font-size: 13.5px; font-weight: 700; }
    .group > p { margin: 0 0 12px; font-size: 12.5px; line-height: 1.5; color: var(--secondary-text-color); }
    .field { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); align-items: center; gap: 8px 14px; margin-top: 10px; }
    .field > label, .field > span.label { font-size: 13px; color: var(--primary-text-color); }
    .field small { display: block; margin-top: 2px; font-size: 11.5px; line-height: 1.4; color: var(--secondary-text-color); }
    .field select, .field input[type="number"], .field input[type="time"] {
      width: 100%; box-sizing: border-box; padding: 8px 10px; border: 1px solid var(--divider-color); border-radius: 8px;
      background: var(--secondary-background-color); color: var(--primary-text-color); font: inherit; font-size: 13px;
    }
    .switch-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-top: 10px; font-size: 13px; }
    .switch-row small { display: block; margin-top: 2px; font-size: 11.5px; line-height: 1.4; color: var(--secondary-text-color); }
    .checks { display: grid; gap: 6px; margin-top: 10px; }
    .check { display: flex; align-items: center; gap: 8px; font-size: 13px; cursor: pointer; }
    .check input { accent-color: var(--shs-primary); margin: 0; }
    .check span { min-width: 0; overflow-wrap: anywhere; }
    .sub { margin: 12px 0 0; font-size: 12px; font-weight: 600; color: var(--secondary-text-color); }
    .muted { font-size: 12px; line-height: 1.5; color: var(--secondary-text-color); }
    details.room-settings { margin-top: 8px; border: 1px solid var(--divider-color); border-radius: 10px; }
    details.room-settings summary { display: flex; align-items: center; gap: 8px; padding: 10px 12px; font-size: 13px; font-weight: 600; cursor: pointer; list-style: none; }
    details.room-settings summary::-webkit-details-marker { display: none; }
    details.room-settings summary .muted { margin-left: auto; font-weight: 400; }
    details.room-settings[open] summary { border-bottom: 1px solid var(--divider-color); }
    details.room-settings summary ha-icon { --mdc-icon-size: 18px; transition: transform 0.15s ease; }
    details.room-settings[open] summary ha-icon { transform: rotate(90deg); }
    .room-body { padding: 4px 12px 14px; }

    @media (max-width: 760px) {
      .grid { grid-template-columns: 1fr; }
      .btn, .snooze-row .btn { min-height: 40px; }
      .link { min-height: 40px; }
      .icon-btn, .dialog-close { width: 40px; height: 40px; flex-basis: 40px; }
      .field { grid-template-columns: 1fr; gap: 6px; }
      .outdoor .wide { display: none; }
      .outdoor .narrow { display: inline; }
    }
    @media (prefers-reduced-motion: reduce) { .progress > span { transition: none; } }
  `;

  connectedCallback(): void {
    super.connectedCallback();
    void this._load();
    this._timer = window.setInterval(() => {
      this._now = Date.now();
      if (!document.hidden && !this._dialog) void this._load();
    }, REFRESH_MS);
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    if (this._timer) window.clearInterval(this._timer);
    this._timer = undefined;
    for (const timer of this._noticeTimers.values()) window.clearTimeout(timer);
    this._noticeTimers.clear();
  }

  protected willUpdate(): void {
    this.toggleAttribute('dark', Boolean(this.hass?.themes?.darkMode));
  }

  private _t(source: string, variables: Record<string, string | number> = {}): string {
    return panelText(this.hass, source, variables);
  }

  private _p(phrase: AirPhrase | null): string {
    return phrase ? this._t(phrase[0], phrase[1]) : '';
  }

  private _number = (value: number, digits: number): string =>
    value.toLocaleString(this.hass?.language || 'en', {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });

  private async _load(): Promise<void> {
    if (this._unsupported || this._loading || !this.hass) return;
    this._loading = true;
    try {
      this._overview = await this.hass.callWS<AirOverview>({ type: 'smarthomeshop/air' });
      this._now = Date.now();
      this._error = '';
    } catch (error: any) {
      if (error?.code === 'unknown_command') this._unsupported = true;
      else this._error = this._overview
        ? this._t('Could not refresh the air advice.')
        : this._t('Could not load the air advice.');
    } finally {
      this._loading = false;
    }
  }

  private async _act(
    key: string,
    message: Record<string, unknown>,
    notice?: (overview: AirOverview) => string,
  ): Promise<void> {
    const roomId = typeof message.room_id === 'string' ? message.room_id : '';
    // One request per room at a time; other rooms stay usable meanwhile.
    const scope = roomId || key;
    if (this._busy[scope]) return;
    this._busy = { ...this._busy, [scope]: true };
    try {
      const overview = await this.hass.callWS<AirOverview>(message);
      this._overview = overview;
      this._now = Date.now();
      this._error = '';
      if (notice && roomId) this._notice(roomId, notice(overview));
    } catch {
      // Said on the card itself, where the button was pressed.
      if (roomId) this._notice(roomId, this._t('That did not work. Try again in a moment.'), true);
      else this._error = this._t('That did not work. Try again in a moment.');
    } finally {
      const { [scope]: _done, ...rest } = this._busy;
      this._busy = rest;
      if (this._snoozeRoom === roomId) this._snoozeRoom = '';
      // The pressed button may be gone now: keep the keyboard on this card.
      if (roomId) this._focusRoom(roomId);
    }
  }

  private _focusRoom(roomId: string): void {
    void this.updateComplete.then(() => {
      if (this.shadowRoot?.activeElement && this.shadowRoot.activeElement.isConnected) return;
      this.renderRoot.querySelector<HTMLElement>(`[data-room-heading="${CSS.escape(roomId)}"]`)?.focus();
    });
  }

  private _openSnooze(roomId: string): void {
    this._snoozeRoom = roomId;
    void this.updateComplete.then(() => this.renderRoot.querySelector<HTMLElement>('.snooze-choices .btn')?.focus());
  }

  private _closeSnooze(roomId: string): void {
    this._snoozeRoom = '';
    void this.updateComplete.then(() => this.renderRoot.querySelector<HTMLElement>(`[data-pause="${CSS.escape(roomId)}"]`)?.focus());
  }

  /** Say on the card what an action did, for a few seconds. */
  private _notice(roomId: string, text: string, error = false): void {
    window.clearTimeout(this._noticeTimers.get(roomId));
    this._notices = { ...this._notices, [roomId]: { text, error } };
    this._noticeTimers.set(roomId, window.setTimeout(() => {
      const { [roomId]: _gone, ...rest } = this._notices;
      this._notices = rest;
      this._noticeTimers.delete(roomId);
    }, NOTICE_MS));
  }

  private _markAired(roomId: string): void {
    void this._act(`aired:${roomId}`, { type: 'smarthomeshop/air/mark_aired', room_id: roomId }, overview => {
      const state = overview.rooms.find(room => room.room_id === roomId)?.advice?.state;
      return state === 'air' || state === 'air_briefly'
        ? this._t('Airing recorded, but the sensors still ask for fresh air.')
        : this._t('Airing recorded.');
    });
  }

  private _endAiring(roomId: string, aired: boolean): void {
    void this._act(`end:${roomId}`, { type: 'smarthomeshop/air/end_airing', room_id: roomId, aired },
      () => this._t(aired ? 'Airing ended.' : 'Noted: this was not an airing.'));
  }

  /** Open the settings; with a room, scrolled to that room and opened. */
  private _openSettings(roomId = ''): void {
    if (!this._overview) return;
    const active = this.shadowRoot?.activeElement;
    this._opener = active instanceof HTMLElement ? active : null;
    this._home = clone(this._overview.settings);
    this._rooms = Object.fromEntries(this._overview.rooms.map(room => [room.room_id, clone(room.settings)]));
    this._changedRooms = new Set();
    this._dialogError = '';
    this._confirmReset = '';
    this._confirmDiscard = false;
    this._dirty = false;
    this._forgotten = [];
    this._expandRoom = roomId;
    this._dialog = true;
    void this.updateComplete.then(() => {
      const room = roomId
        ? this.renderRoot.querySelector<HTMLElement>(`details[data-room="${CSS.escape(roomId)}"] summary`)
        : null;
      if (room) {
        room.scrollIntoView({ block: 'start' });
        room.focus();
      } else {
        this.renderRoot.querySelector<HTMLElement>('.dialog')?.focus();
      }
    });
  }

  /** Close the settings; changes that were not saved are only dropped after asking. */
  private _closeSettings(force = false): void {
    if (this._saving) return;
    if (this._dirty && !force) {
      this._confirmDiscard = true;
      void this.updateComplete.then(() => this.renderRoot.querySelector<HTMLElement>('.discard-keep')?.focus());
      return;
    }
    this._dialog = false;
    this._confirmDiscard = false;
    this._expandRoom = '';
    void this._load();
    this._restoreFocus();
  }

  private _restoreFocus(): void {
    const opener = this._opener;
    this._opener = null;
    void this.updateComplete.then(() => opener?.isConnected && opener.focus());
  }

  /** Escape closes the dialog and Tab stays inside it, as in any modal dialog. */
  private _dialogKeydown(event: KeyboardEvent): void {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      this._closeSettings();
      return;
    }
    if (event.key !== 'Tab') return;
    const dialog = event.currentTarget as HTMLElement;
    const items = [...dialog.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(item => item.offsetParent !== null);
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
    if (!this._home) return;
    this._home = { ...this._home, ...patch };
    this._dirty = true;
    this._confirmDiscard = false;
  }

  private _setRoom(roomId: string, patch: Partial<AirRoomSettings>): void {
    this._rooms = { ...this._rooms, [roomId]: { ...this._rooms[roomId], ...patch } };
    this._changedRooms.add(roomId);
    this._dirty = true;
    this._confirmDiscard = false;
  }

  private async _save(): Promise<void> {
    if (!this._home || this._saving) return;
    this._saving = true;
    this._dialogError = '';
    try {
      // One call, so a save keeps every change or none of them.
      this._overview = await this.hass.callWS<AirOverview>({
        type: 'smarthomeshop/air/settings',
        settings: this._home,
        rooms: Object.fromEntries([...this._changedRooms].map(roomId => [roomId, this._rooms[roomId]])),
      });
      this._dialog = false;
      this._dirty = false;
      this._expandRoom = '';
      this._restoreFocus();
    } catch {
      this._dialogError = this._t('Could not save the air advice settings.');
    } finally {
      this._saving = false;
    }
  }

  private async _turnOn(): Promise<void> {
    if (!this._overview) return;
    await this._act('enable', {
      type: 'smarthomeshop/air/settings',
      settings: { ...this._overview.settings, enabled: true },
    });
  }

  private async _forget(roomId: string): Promise<void> {
    try {
      await this.hass.callWS({ type: 'smarthomeshop/air/reset_learning', room_id: roomId });
      this._forgotten = [...this._forgotten, roomId];
    } catch {
      this._dialogError = this._t('That did not work. Try again in a moment.');
    } finally {
      this._confirmReset = '';
    }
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
            <span>${this._error}</span>
            <button class="btn" type="button" ?disabled=${this._loading} @click=${() => this._load()}>${this._t('Try again')}</button>
          </div>
        </section>
      ` : nothing;
    }
    const admin = Boolean(this.hass.user?.is_admin);
    const rooms = overview.rooms.filter(room => room.settings.enabled);
    return html`
      <section class="section" aria-label=${this._t('Air advice')}>
        <div class="section-header">
          <h2 class="section-title">${this._t('Air advice')}</h2>
          <div class="head-side">
            ${overview.settings.enabled && overview.rooms.length ? this._renderOutdoor(overview, admin) : nothing}
            ${admin ? html`
              <button class="icon-btn" type="button" aria-label=${this._t('Air advice settings')} title=${this._t('Air advice settings')} @click=${() => this._openSettings()}>
                <ha-icon icon="mdi:cog-outline"></ha-icon>
              </button>
            ` : nothing}
          </div>
        </div>
        ${this._error ? html`<p class="error" role="alert">${this._error}</p>` : nothing}
        ${overview.settings.enabled && overview.available === false && rooms.length ? html`
          <div class="note stale" role="status">
            <ha-icon icon="mdi:clock-alert-outline"></ha-icon>
            <span>${this._t('The air advice could not be updated just now. What you see may be out of date.')}</span>
          </div>
        ` : nothing}
        ${!overview.settings.enabled ? html`
          <div class="note">
            <ha-icon icon="mdi:window-open-variant"></ha-icon>
            <span>${this._t('Air advice is turned off.')}</span>
            ${admin
              ? html`<button class="btn" type="button" ?disabled=${Boolean(this._busy.enable)} @click=${() => this._turnOn()}>${this._t('Turn on')}</button>`
              : html`<span>${this._t('Ask an administrator to turn it on.')}</span>`}
          </div>
        ` : !overview.rooms.length ? html`
          <div class="note">
            <ha-icon icon="mdi:window-open-variant"></ha-icon>
            <span>${this._t('Draw your rooms in the floor plan and link a sensor to get air advice for every room.')}</span>
            <button class="btn" type="button" @click=${() => this.dispatchEvent(new CustomEvent('navigate', { detail: { page: 'zones' }, bubbles: true, composed: true }))}>${this._t('Open floor plan')}</button>
          </div>
        ` : !rooms.length ? html`
          <div class="note">
            <ha-icon icon="mdi:window-open-variant"></ha-icon>
            <span>${this._t('Air advice is turned off for every room.')}</span>
            ${admin ? html`<button class="btn" type="button" @click=${() => this._openSettings()}>${this._t('Open settings')}</button>` : nothing}
          </div>
        ` : html`<div class="grid">${this._sorted(rooms).map(room => this._renderRoom(room, overview, admin))}</div>`}
      </section>
      ${this._dialog ? this._renderDialog(overview) : nothing}
    `;
  }

  /** The rooms that ask for something first; otherwise the order of the floor plan. */
  private _sorted(rooms: AirRoom[]): AirRoom[] {
    return rooms
      .map((room, index) => ({ room, index, rank: airUrgency(room.advice, this._now) }))
      .sort((left, right) => left.rank - right.rank || left.index - right.index)
      .map(item => item.room);
  }

  private _renderOutdoor(overview: AirOverview, admin: boolean): TemplateResult {
    const { temperature, humidity } = overview.outdoor;
    if (temperature == null) {
      const label = this._t('No outdoor weather found');
      return admin
        ? html`<button class="outdoor missing" type="button" title=${this._t('Choose a weather source so the advice knows the outdoor air.')} @click=${() => this._openSettings()}><ha-icon icon="mdi:weather-cloudy-alert"></ha-icon><span>${label}</span></button>`
        : html`<span class="outdoor missing"><ha-icon icon="mdi:weather-cloudy-alert"></ha-icon><span>${label}</span></span>`;
    }
    const degrees = this._number(temperature, 1);
    const text = humidity == null
      ? this._t('Outside {temperature} °C', { temperature: degrees })
      : this._t('Outside {temperature} °C, {humidity}% humidity', {
        temperature: degrees,
        humidity: Math.round(humidity),
      });
    // A phone has no room for the words, the numbers say enough next to the icon.
    const short = humidity == null ? `${degrees} °C` : `${degrees} °C, ${Math.round(humidity)}%`;
    return html`<span class="outdoor" title=${text}><ha-icon icon="mdi:weather-partly-cloudy"></ha-icon><span class="wide">${text}</span><span class="narrow" data-i18n-ignore>${short}</span></span>`;
  }

  private _renderRoom(room: AirRoom, overview: AirOverview, admin: boolean): TemplateResult {
    const advice = room.advice;
    const badge = airBadge(advice, this._now);
    const snoozed = Boolean(advice && airSnoozed(advice, this._now));
    // Paused while nothing is asked for: still said, and can be ended.
    const paused = Boolean(advice && airPaused(advice, this._now));
    const airing = advice?.airing || null;
    const percent = airReplacedPercent(advice);
    const reason = this._p(airReason(advice, this._number));
    const effect = advice?.available && (advice.scores.humidity || advice.scores.mould || advice.effect === 'moistens')
      ? airEffect(advice, room.plan)
      : null;
    const limit = this._p(airLimit(advice, overview.settings.max_temperature_drop, this._number));
    const lastAired = airMoment(advice?.last_aired, this._now);
    const next = !airing && advice?.next_airing && Date.parse(advice.next_airing) - this._now > 60000
      ? airMoment(advice.next_airing, this._now)
      : null;
    const samples = Number(advice?.model?.exchange_samples) || 0;
    const through = !room.plan.has_window && room.plan.via_names.length ? room.plan.via_names.join(', ') : '';
    const progressLabel = percent == null ? '' : this._p(airReplacedLabel(percent, Boolean(airing?.unmeasured)));
    // No window in the floor plan and no way to one: the advice guesses one.
    const assumed = room.plan.route_source === 'assumed' && !airing;
    const notice = this._notices[room.room_id];
    // A window contact that stopped reporting cannot say the window closed.
    const contactSilent = airing?.source === 'window' && advice?.window_open == null;
    return html`
      <article class="room" aria-labelledby="air-room-${room.room_id}">
        <div class="room-head">
          <h3 class="room-name" id="air-room-${room.room_id}" data-room-heading=${room.room_id} tabindex="-1" title=${room.room_name} data-i18n-ignore>${room.room_name}</h3>
          <span class="badge ${badge.tone}">${this._t(badge.label)}</span>
        </div>
        <p class="headline">${snoozed && advice?.snoozed_until
          ? this._t('Reminders to air are paused until {time}.', { time: this._time(advice.snoozed_until) })
          : this._p(airHeadline(advice, room.plan, admin))}</p>
        ${contactSilent ? html`<p class="hint"><ha-icon icon="mdi:lan-disconnect"></ha-icon><span>${this._t('The window contact is not reporting. Say so here when the window is closed.')}</span></p>` : nothing}
        ${assumed ? html`<p class="hint"><ha-icon icon="mdi:floor-plan"></ha-icon><span>${admin
          ? this._t('The floor plan shows no window here, so the advice assumes one. Change this in the settings if the room has none.')
          : this._t('The floor plan shows no window here, so the advice assumes one.')}</span></p>` : nothing}
        ${airing && percent != null ? html`
          <div class="progress ${badge.tone}" role="progressbar" aria-label=${this._t('Airing progress')} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${percent} aria-valuetext=${progressLabel}><span style="width: ${percent}%"></span></div>
          <p class="progress-label" aria-hidden="true">${progressLabel}</p>
        ` : nothing}
        ${reason ? html`<p class="why">${reason}</p>` : nothing}
        ${effect ? html`
          <p class="hint ${advice?.effect || ''}">
            <ha-icon icon=${advice?.effect === 'dries' ? 'mdi:water-minus-outline' : advice?.effect === 'moistens' ? 'mdi:water-plus-outline' : 'mdi:water-outline'}></ha-icon>
            <span>${this._p(effect)}${advice?.outdoor_humidity_assumed && advice.effect === 'dries' ? ` ${this._t('Outdoor humidity is unknown, so this is an estimate.')}` : ''}</span>
          </p>
        ` : nothing}
        ${limit ? html`<p class="hint"><ha-icon icon="mdi:thermometer-chevron-down"></ha-icon><span>${limit}</span></p>` : nothing}
        ${advice?.available ? html`
          <div class="chips">
            ${advice.co2 != null ? html`<span class="chip"><ha-icon class="co2" icon="mdi:molecule-co2"></ha-icon>${advice.co2} ppm${advice.co2_estimated ? html` <small>${this._t('estimated')}</small>` : nothing}</span>` : nothing}
            ${advice.temperature != null ? html`<span class="chip"><ha-icon icon="mdi:thermometer"></ha-icon>${this._number(advice.temperature, 1)} °C</span>` : nothing}
            ${advice.humidity != null ? html`<span class="chip"><ha-icon icon="mdi:water-percent"></ha-icon>${Math.round(advice.humidity)}%</span>` : nothing}
            ${advice.mould_level === 'high' || advice.mould_level === 'raised' ? html`<span class="chip ${advice.mould_level}" title=${this._t('Estimated from the humidity in the room over the past day and how cold the walls get. Mould grows where a wall stays damp for days.')}><ha-icon icon="mdi:wall"></ha-icon>${this._t(advice.mould_level === 'high' ? 'Mould risk high' : 'Mould risk raised')}</span>` : nothing}
          </div>
        ` : nothing}
        <div class="facts">
          <span>${lastAired ? this._t('Last aired {when}', { when: this._p(lastAired) }) : this._t('Not aired yet')}</span>
          ${next ? html`<span>${this._t('Next airing {when}', { when: this._p(next) })}</span>` : nothing}
          ${paused && !snoozed && advice?.snoozed_until ? html`<span>${this._t('Reminders paused until {time}', { time: this._time(advice.snoozed_until) })}</span>` : nothing}
          ${advice && advice.airings_today > 0 ? html`<span>${advice.minutes_today >= 1
            ? this._t(advice.airings_today === 1 ? 'Aired once today, {minutes} min' : 'Aired {count} times today, {minutes} min', { count: advice.airings_today, minutes: advice.minutes_today })
            : this._t(advice.airings_today === 1 ? 'Aired once today' : 'Aired {count} times today', { count: advice.airings_today })}</span>` : nothing}
          ${through ? html`<span>${this._t('Aired through')}: <span data-i18n-ignore>${through}</span></span>` : nothing}
          <span>${advice?.learned
            ? samples === 1 ? this._t('Learned from 1 airing') : this._t('Learned from {count} airings', { count: samples })
            : this._t('Still learning this room')}</span>
        </div>
        <div role="status" aria-live="polite">${notice ? html`<p class="status ${notice.error ? 'error' : ''}"><ha-icon icon=${notice.error ? 'mdi:alert-circle-outline' : 'mdi:check-circle-outline'}></ha-icon><span>${notice.text}</span></p>` : nothing}</div>
        ${advice ? this._renderActions(room, advice, paused, admin, contactSilent) : nothing}
      </article>
    `;
  }

  private _renderActions(
    room: AirRoom,
    advice: AirAdvice,
    paused: boolean,
    admin: boolean,
    contactSilent: boolean,
  ): TemplateResult {
    const id = room.room_id;
    const heading = `air-room-${id}`;
    const busy = Boolean(this._busy[id]);
    if (this._snoozeRoom === id) {
      return html`
        <div class="snooze-row" role="group" aria-labelledby="air-pause-${id} ${heading}" @keydown=${(event: KeyboardEvent) => {
          if (event.key !== 'Escape') return;
          event.preventDefault();
          this._closeSnooze(id);
        }}>
          <div class="snooze-head">
            <span id="air-pause-${id}">${this._t('Pause reminders for')}</span>
            <button class="link" type="button" @click=${() => this._closeSnooze(id)}>${this._t('Cancel')}</button>
          </div>
          <div class="snooze-choices">
            ${SNOOZE_HOURS.map(hours => html`
              <button class="btn" type="button" ?disabled=${busy} @click=${() => this._act(`snooze:${id}`, { type: 'smarthomeshop/air/snooze', room_id: id, hours })}>${this._t(hours === 1 ? '{count} hour' : '{count} hours', { count: hours })}</button>
            `)}
          </div>
        </div>
      `;
    }
    // An airing recognised from the readings can be corrected; a window contact
    // knows best, unless it stopped reporting.
    const detected = advice.airing?.source === 'detected';
    return html`
      <div class="actions">
        ${detected || contactSilent ? html`
          <button class="btn" type="button" aria-describedby=${heading} ?disabled=${busy} @click=${() => this._endAiring(id, true)}>
            <ha-icon icon="mdi:window-closed-variant"></ha-icon>${this._t('Window is closed')}
          </button>
          ${detected ? html`
            <button class="btn" type="button" aria-describedby=${heading} ?disabled=${busy} @click=${() => this._endAiring(id, false)}>
              <ha-icon icon="mdi:close"></ha-icon>${this._t('I did not air')}
            </button>
          ` : nothing}
        ` : advice.airing ? nothing : html`
          <button class="btn" type="button" aria-describedby=${heading} ?disabled=${busy} @click=${() => this._markAired(id)}>
            <ha-icon icon="mdi:check"></ha-icon>${this._t('Mark as aired')}
          </button>
        `}
        ${admin && room.plan.route_missing && !advice.airing ? html`
          <button class="btn" type="button" aria-describedby=${heading} @click=${() => this._openSettings(id)}>
            <ha-icon icon="mdi:door-open"></ha-icon>${this._t('Choose a room')}
          </button>
        ` : nothing}
        ${paused ? html`
          <button class="btn" type="button" aria-describedby=${heading} ?disabled=${busy} @click=${() => this._act(`snooze:${id}`, { type: 'smarthomeshop/air/snooze', room_id: id, hours: 0 })}>
            <ha-icon icon="mdi:play"></ha-icon>${this._t('Resume')}
          </button>
        ` : advice.recommended ? html`
          <button class="btn" type="button" data-pause=${id} aria-describedby=${heading} ?disabled=${busy} @click=${() => this._openSnooze(id)}>
            <ha-icon icon="mdi:bell-sleep-outline"></ha-icon>${this._t('Pause reminders')}
          </button>
        ` : nothing}
      </div>
    `;
  }

  private _renderDialog(overview: AirOverview): TemplateResult | typeof nothing {
    const home = this._home;
    if (!home) return nothing;
    const options = overview.options;
    const detected = options.weather_entities.find(entity => entity.entity_id === options.detected_weather_entity);
    const value = (event: Event): string => (event.currentTarget as HTMLInputElement | HTMLSelectElement).value;
    const checked = (event: Event): boolean => (event.currentTarget as HTMLInputElement).checked;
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
      help = '',
    ): TemplateResult => html`
      <div class="field">
        <span class="label">${label}${help ? html`<small>${help}</small>` : nothing}</span>
        <select aria-label=${label} @change=${(event: Event) => change(value(event) || null)}>
          <option value="" ?selected=${!current}>${empty}</option>
          ${current && !choices.some(choice => choice.entity_id === current) ? html`<option value=${current} selected data-i18n-ignore>${current}</option>` : nothing}
          ${choices.map(choice => html`<option value=${choice.entity_id} ?selected=${choice.entity_id === current} data-i18n-ignore>${choice.name}</option>`)}
        </select>
      </div>
    `;
    // Long lists get Home Assistant's own picker, with search.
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
        <span class="label">${label}${help ? html`<small>${help}</small>` : nothing}</span>
        <ha-entity-picker
          .hass=${this.hass}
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
        <section class="dialog" role="dialog" aria-modal="true" aria-labelledby="air-settings-title" tabindex="-1" @click=${(event: Event) => event.stopPropagation()} @keydown=${(event: KeyboardEvent) => this._dialogKeydown(event)}>
          <div class="dialog-head">
            <div>
              <h2 id="air-settings-title">${this._t('Air advice settings')}</h2>
              <p>${this._t('Advice on when and how long to air each room, from the sensors in the room and the air outside.')}</p>
            </div>
            <button class="dialog-close" type="button" aria-label=${this._t('Close')} @click=${() => this._closeSettings()}><ha-icon icon="mdi:close"></ha-icon></button>
          </div>
          <div class="dialog-body">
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
              )}
              ${entityPicker(
                this._t('Outdoor temperature sensor'),
                home.outdoor.temperature_entity,
                ['sensor'],
                'temperature',
                this._t('From the weather'),
                entityId => this._setHome({ outdoor: { ...home.outdoor, temperature_entity: entityId } }),
                this._t('Your own outdoor sensor is more accurate than the weather. Leave empty to use the weather.'),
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
              <p>${this._t('While you heat, airing is kept short so the room does not cool down.')}</p>
              <div class="field">
                <span class="label">${this._t('Heating')}</span>
                <select aria-label=${this._t('Heating')} @change=${(event: Event) => this._setHome({ heating: { ...home.heating, mode: value(event) as AirHomeSettings['heating']['mode'] } })}>
                  <option value="auto" ?selected=${home.heating.mode === 'auto'}>${this._t('Automatic, by outdoor temperature')}</option>
                  <option value="entity" ?selected=${home.heating.mode === 'entity'}>${this._t('Follow a thermostat or switch')}</option>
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
                this._t('A thermostat in heat mode counts while it heats or while it is cold outside.'),
              ) : nothing}
              ${home.heating.mode === 'auto' || home.heating.mode === 'entity' ? html`
                <div class="field">
                  <label for="air-heating-below">${this._t('Heating when colder than (°C)')}<small>${this._t('Average outdoor temperature of the past day.')} ${this._t('From {min} to {max}.', { min: 5, max: 25 })}</small></label>
                  <input id="air-heating-below" type="number" min="5" max="25" step="0.5" .value=${String(home.heating.below)} @change=${(event: Event) => this._setHome({ heating: { ...home.heating, below: number(event, home.heating.below) } })}>
                </div>
              ` : nothing}
            </div>

            <div class="group">
              <h3>${this._t('Comfort')}</h3>
              <div class="field">
                <label for="air-humidity-target">${this._t('Highest comfortable humidity (%)')}<small>${this._t('From {min} to {max}.', { min: 40, max: 75 })}</small></label>
                <input id="air-humidity-target" type="number" min="40" max="75" step="1" .value=${String(home.humidity_target)} @change=${(event: Event) => this._setHome({ humidity_target: number(event, home.humidity_target) })}>
              </div>
              <div class="field">
                <span class="label">${this._t('Insulation of the home')}<small>${this._t('Tells how cold the walls get, for the mould risk.')}</small></span>
                <select aria-label=${this._t('Insulation of the home')} @change=${(event: Event) => this._setHome({ insulation: value(event) as AirHomeSettings['insulation'] })}>
                  <option value="poor" ?selected=${home.insulation === 'poor'}>${this._t('Poor, older home')}</option>
                  <option value="average" ?selected=${home.insulation === 'average'}>${this._t('Average')}</option>
                  <option value="good" ?selected=${home.insulation === 'good'}>${this._t('Well insulated')}</option>
                  <option value="new" ?selected=${home.insulation === 'new'}>${this._t('New build')}</option>
                </select>
              </div>
              <div class="field">
                <label for="air-max-drop">${this._t('Maximum cooling while airing (°C)')}<small>${this._t('One airing stops before the room is this much colder.')} ${this._t('From {min} to {max}.', { min: this._number(0.5, 1), max: 6 })}</small></label>
                <input id="air-max-drop" type="number" min="0.5" max="6" step="0.5" .value=${String(home.max_temperature_drop)} @change=${(event: Event) => this._setHome({ max_temperature_drop: number(event, home.max_temperature_drop) })}>
              </div>
            </div>

            <div class="group">
              <h3>${this._t('Notifications')}</h3>
              <p>${this._t('A message on your phone when a room needs air, when it is aired enough and when the window should close.')}</p>
              <div class="switch-row">
                <span>${this._t('Send notifications')}</span>
                <ha-switch aria-label=${this._t('Send notifications')} .checked=${home.notify.enabled} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, enabled: checked(event) } })}></ha-switch>
              </div>
              ${home.notify.enabled ? html`
                ${options.notify_services.length ? nothing : html`<p class="muted">${this._t('No phones with the Home Assistant app were found yet.')}</p>`}
                <div class="field">
                  <span class="label">${this._t('Send to')}</span>
                  <select aria-label=${this._t('Send to')} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, targets: value(event) as AirHomeSettings['notify']['targets'] } })}>
                    <option value="home" ?selected=${home.notify.targets === 'home'}>${this._t('People who are at home')}</option>
                    <option value="all" ?selected=${home.notify.targets === 'all'}>${this._t('Every phone')}</option>
                    <option value="services" ?selected=${home.notify.targets === 'services'}>${this._t('Chosen phones')}</option>
                  </select>
                </div>
                ${home.notify.targets === 'home' && options.notify_services.length && options.phones_linked === false
                  ? html`<p class="muted">${this._t('No phone is linked to a person in Home Assistant yet, so every phone gets the messages for now.')}</p>`
                  : nothing}
                ${home.notify.targets === 'services' ? html`
                  <div class="checks">
                    ${options.notify_services.map(service => html`
                      <label class="check">
                        <input type="checkbox" .checked=${home.notify.services.includes(service)} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, services: checked(event) ? [...home.notify.services, service] : home.notify.services.filter(item => item !== service) } })}>
                        <span data-i18n-ignore>${service.replace(/^mobile_app_/, '').replace(/_/g, ' ')}</span>
                      </label>
                    `)}
                  </div>
                ` : nothing}
                <div class="checks">
                  <label class="check"><input type="checkbox" .checked=${home.notify.recommend} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, recommend: checked(event) } })}><span>${this._t('Time to air')}</span></label>
                  <label class="check"><input type="checkbox" .checked=${home.notify.enough} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, enough: checked(event) } })}><span>${this._t('Aired enough')}</span></label>
                  <label class="check"><input type="checkbox" .checked=${home.notify.close} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, close: checked(event) } })}><span>${this._t('Close the window')}</span></label>
                </div>
                <div class="field">
                  <label for="air-quiet-start">${this._t('Quiet from')}</label>
                  <input id="air-quiet-start" type="time" .value=${home.notify.quiet_start} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, quiet_start: value(event) || home.notify.quiet_start } })}>
                </div>
                <div class="field">
                  <label for="air-quiet-end">${this._t('Quiet until')}</label>
                  <input id="air-quiet-end" type="time" .value=${home.notify.quiet_end} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, quiet_end: value(event) || home.notify.quiet_end } })}>
                </div>
                <div class="field">
                  <label for="air-cooldown">${this._t('Minutes between reminders to air a room')}<small>${this._t('From {min} to {max}.', { min: 15, max: 720 })}</small></label>
                  <input id="air-cooldown" type="number" min="15" max="720" step="15" .value=${String(home.notify.cooldown_minutes)} @change=${(event: Event) => this._setHome({ notify: { ...home.notify, cooldown_minutes: number(event, home.notify.cooldown_minutes) } })}>
                </div>
              ` : nothing}
            </div>

            ${overview.rooms.length ? html`
              <div class="group">
                <h3>${this._t('Per room')}</h3>
                <p>${this._t('Windows and doors come from the floor plan. Change a room here when the plan does not tell the whole story.')}</p>
                ${overview.rooms.map(room => this._renderRoomSettings(room, overview, value, checked))}
              </div>
            ` : nothing}
          </div>
          <div class="dialog-foot">
            ${this._confirmDiscard ? html`
              <p class="discard" role="alert">${this._t('Discard your changes?')}</p>
              <button class="btn discard-keep" type="button" @click=${() => { this._confirmDiscard = false; }}>${this._t('Keep editing')}</button>
              <button class="btn danger" type="button" @click=${() => this._closeSettings(true)}>${this._t('Discard')}</button>
            ` : html`
              ${this._dialogError ? html`<p class="error" role="alert">${this._dialogError}</p>` : nothing}
              <button class="btn" type="button" ?disabled=${this._saving} @click=${() => this._closeSettings(true)}>${this._t('Cancel')}</button>
              <button class="btn primary" type="button" ?disabled=${this._saving} @click=${() => this._save()}>${this._saving ? this._t('Saving...') : this._t('Save')}</button>
            `}
          </div>
        </section>
      </div>
    `;
  }

  private _renderRoomSettings(
    room: AirRoom,
    overview: AirOverview,
    value: (event: Event) => string,
    checked: (event: Event) => boolean,
  ): TemplateResult {
    const id = room.room_id;
    const settings = this._rooms[id];
    if (!settings) return html``;
    // Only a room with a window that opens can air another room, as the
    // settings stand now, unsaved changes included.
    const opens = (other: AirRoom): boolean => {
      const mode = this._rooms[other.room_id]?.window_mode ?? other.settings.window_mode;
      return mode === 'window' || (mode === 'auto' && other.plan.has_window);
    };
    // The rooms it is aired through now come first and say so.
    const current = new Set(room.plan.via);
    const others = overview.rooms
      .filter(other => other.room_id !== id && (opens(other) || settings.via_room_ids.includes(other.room_id)))
      .sort((left, right) => Number(current.has(right.room_id)) - Number(current.has(left.room_id)));
    // The contacts in the room's own area come first.
    const own = new Set(room.plan.area_contacts);
    const contacts = [...overview.options.contacts].sort((left, right) =>
      Number(own.has(right.entity_id)) - Number(own.has(left.entity_id)));
    const windowless = settings.window_mode === 'none' || (settings.window_mode === 'auto' && !room.plan.has_window);
    const contactMode = settings.contact_mode ?? (settings.window_entities.length ? 'chosen' : 'auto');
    const names = new Map(overview.options.contacts.map(contact => [contact.entity_id, contact.name]));
    const areaNames = room.plan.area_contacts.map(entityId => names.get(entityId) || entityId);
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
          <span data-i18n-ignore>${room.room_name}</span>
          <span class="muted">${settings.enabled ? facts : this._t('Advice off')}</span>
        </summary>
        <div class="room-body">
          <div class="switch-row">
            <span>${this._t('Give advice for this room')}</span>
            <ha-switch aria-label=${this._t('Give advice for this room')} .checked=${settings.enabled} @change=${(event: Event) => this._setRoom(id, { enabled: checked(event) })}></ha-switch>
          </div>
          <div class="field">
            <span class="label">${this._t('Window')}<small>${this._t('Opening windows in the floor plan: {count}', { count: room.plan.windows })}</small></span>
            <select aria-label=${this._t('Window')} @change=${(event: Event) => this._setRoom(id, { window_mode: value(event) as AirRoomSettings['window_mode'] })}>
              <option value="auto" ?selected=${settings.window_mode === 'auto'}>${this._t('Automatic, from the floor plan')}</option>
              <option value="window" ?selected=${settings.window_mode === 'window'}>${this._t('Has a window that opens')}</option>
              <option value="none" ?selected=${settings.window_mode === 'none'}>${this._t('No window that opens')}</option>
            </select>
          </div>
          ${windowless && others.length ? html`
            <p class="sub">${this._t('Aired through')}</p>
            <p class="muted">${room.plan.route_missing && !settings.via_room_ids.length
              ? this._t('No room with an opening window was found behind its doors. Choose the room it is aired through.')
              : !settings.via_room_ids.length && room.plan.via_names.length
                ? this._t('Now aired through {rooms}, from the doors in the floor plan. Tick rooms to choose yourself.', { rooms: room.plan.via_names.join(', ') })
                : this._t('Leave blank to follow the doors in the floor plan.')}</p>
            <div class="checks">
              ${others.map(other => html`
                <label class="check">
                  <input type="checkbox" .checked=${settings.via_room_ids.includes(other.room_id)} @change=${(event: Event) => this._setRoom(id, { via_room_ids: toggle(settings.via_room_ids, other.room_id, checked(event)) })}>
                  <span><span data-i18n-ignore>${other.room_name}</span>${current.has(other.room_id) && !settings.via_room_ids.length ? html`<span class="route-now">${this._t('used now')}</span>` : nothing}</span>
                </label>
              `)}
            </div>
          ` : nothing}
          <div class="field">
            <span class="label">${this._t('Window contacts')}<small>${this._t('Without a contact the airing is recognised from the measurements.')}</small></span>
            <select aria-label=${this._t('Window contacts')} @change=${(event: Event) => this._setRoom(id, { contact_mode: value(event) as AirRoomSettings['contact_mode'] })}>
              <option value="auto" ?selected=${contactMode === 'auto'}>${this._t('Automatic, from the Home Assistant area')}</option>
              <option value="chosen" ?selected=${contactMode === 'chosen'}>${this._t('Choose contacts')}</option>
              <option value="none" ?selected=${contactMode === 'none'}>${this._t('No contacts')}</option>
            </select>
          </div>
          ${contactMode === 'auto' ? html`
            <p class="muted">${areaNames.length
              ? html`${this._t('Used now')}: <span data-i18n-ignore>${areaNames.join(', ')}</span>`
              : this._t('No window contact was found in the Home Assistant area of this room.')}</p>
          ` : nothing}
          ${contactMode === 'chosen' && !contacts.length ? html`<p class="muted">${this._t('No window or door contacts were found in Home Assistant, so the airing is recognised from the measurements.')}</p>` : nothing}
          ${contactMode === 'chosen' && contacts.length ? html`
            <div class="checks">
              ${contacts.map(contact => html`
                <label class="check">
                  <input type="checkbox" .checked=${settings.window_entities.includes(contact.entity_id)} @change=${(event: Event) => this._setRoom(id, { window_entities: toggle(settings.window_entities, contact.entity_id, checked(event)) })}>
                  <span data-i18n-ignore>${contact.name}</span>
                </label>
              `)}
            </div>
          ` : nothing}
          <div class="field">
            <label for="air-room-target-${id}">${this._t('Highest comfortable humidity (%)')}<small>${this._t('Leave blank to use the home setting.')} ${this._t('From {min} to {max}.', { min: 40, max: 75 })}</small></label>
            <input id="air-room-target-${id}" type="number" min="40" max="75" step="1" placeholder=${String(this._home?.humidity_target ?? '')} .value=${settings.humidity_target == null ? '' : String(settings.humidity_target)} @change=${(event: Event) => {
              const input = event.currentTarget as HTMLInputElement;
              const raw = input.value.trim();
              const parsed = Number(raw);
              // Blank follows the home setting; anything else stays in range.
              const target = raw && Number.isFinite(parsed) ? Math.min(75, Math.max(40, parsed)) : null;
              input.value = target == null ? '' : String(target);
              this._setRoom(id, { humidity_target: target });
            }}>
          </div>
          <div class="actions" style="margin-top: 14px">
            ${this._forgotten.includes(id) ? html`<span class="muted">${this._t('This room starts learning again.')}</span>` : this._confirmReset === id ? html`
              <span class="muted">${this._t('Forget how fast this room airs and cools down? This happens right away, even if you do not save.')}</span>
              <button class="btn danger" type="button" @click=${() => this._forget(id)}>${this._t('Forget')}</button>
              <button class="btn" type="button" @click=${() => { this._confirmReset = ''; }}>${this._t('Cancel')}</button>
            ` : html`
              <button class="btn" type="button" @click=${() => { this._confirmReset = id; }}>${this._t('Forget what this room learned')}</button>
            `}
          </div>
        </div>
      </details>
    `;
  }
}

if (!customElements.get('shs-air-advice')) {
  customElements.define('shs-air-advice', AirAdviceSection);
}
