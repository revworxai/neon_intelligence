/**
 * Alpine store for the Neon Intelligence (Surplus) visor.
 *
 * Polls /api/plugins/neon_intelligence/visor and renders an already-decided view
 * model. State, colour and message are decided server-side (helpers/visor_state.py,
 * unit-tested); this file only formats numbers. Unknown values render as "n/a",
 * never as a confident $0.
 *
 * Lifecycle: the sidebar card's always-mounted wrapper calls onOpen() via x-create
 * and cleanup() via x-destroy, so a hidden widget never keeps polling.
 */

import { createStore } from "/js/AlpineStore.js";
import * as api from "/js/api.js";

const PLUGIN_NAME = "neon_intelligence";
const ENDPOINT = `plugins/${PLUGIN_NAME}/visor`;
const DETAILS_PREFERENCE = `${PLUGIN_NAME}.visor.detailsExpanded`;

// Client-side floor, defence in depth; the backend already clamps the interval.
const MIN_INTERVAL_MS = 30000;
const DEFAULT_INTERVAL_MS = 300000;

function num(value) {
  if (value === null || value === undefined || value === "" || typeof value === "boolean") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function money(value) {
  const n = num(value);
  if (n === null) return "n/a";
  const sign = n < 0 ? "-" : "";
  return `${sign}$${Math.abs(n).toFixed(2)}`;
}

function percent(value) {
  const n = num(value);
  return n === null ? "n/a" : `${n.toFixed(1)}%`;
}

export const store = createStore("neonVisor", {
  loading: false,
  loaded: false,
  // Last good response. Kept across failed fetches; flagged stale instead.
  response: null,
  stale: false,
  // Range chosen in the card; null means use the backend's default_range.
  selectedRange: null,
  detailsExpanded: true,
  pollTimer: null,
  refreshIntervalMs: DEFAULT_INTERVAL_MS,

  init() {
    try {
      this.detailsExpanded = globalThis.localStorage.getItem(DETAILS_PREFERENCE) !== 'false';
    } catch {
      // Keep the default if browser storage is unavailable.
    }
  },

  toggleDetails() {
    this.detailsExpanded = !this.detailsExpanded;
    try {
      globalThis.localStorage.setItem(DETAILS_PREFERENCE, String(this.detailsExpanded));
    } catch {
      // The current page still uses the new state.
    }
  },

  onOpen() {
    this.refresh();
  },

  cleanup() {
    this.clearPoll();
  },

  clearPoll() {
    if (this.pollTimer) {
      globalThis.clearTimeout(this.pollTimer);
      this.pollTimer = null;
    }
  },

  schedulePoll() {
    this.clearPoll();
    this.pollTimer = globalThis.setTimeout(() => this.refresh(), this.refreshIntervalMs);
  },

  /**
   * Poll the backend. `force` is sent for the refresh icon, but the server's cache
   * floor still applies, so clicks never multiply Surplus requests.
   */
  async refresh({ force = false } = {}) {
    if (this.loading) return;
    this.loading = true;
    try {
      const payload = { force };
      if (this.selectedRange) payload.range = this.selectedRange;
      const result = await api.callJsonApi(ENDPOINT, payload);
      if (result && typeof result === "object" && result.ok) {
        this.response = result;
        this.loaded = true;
        this.stale = Boolean(result.stale);
        const seconds = num(result.refresh_seconds);
        this.refreshIntervalMs = seconds && seconds > 0
          ? Math.max(MIN_INTERVAL_MS, seconds * 1000)
          : DEFAULT_INTERVAL_MS;
      } else {
        this.stale = true;
      }
    } catch {
      // Swallowed on purpose: the error can carry the request URL.
      this.stale = true;
    } finally {
      this.loading = false;
      // Disabled visor: stop asking. Re-enabling in settings remounts the card.
      if (this.response && this.response.enabled === false) {
        this.clearPoll();
      } else {
        this.schedulePoll();
      }
    }
  },

  selectRange(range) {
    if (!this.ranges().includes(range) || range === this.currentRange()) return;
    this.selectedRange = range;
    this.refresh();
  },

  // ----- view model -----

  summary() {
    return this.response?.data?.summary || {};
  },

  /** green | yellow | red | unknown; tints the logo and the bar. */
  colourClass() {
    return this.response?.colour || "unknown";
  },

  message() {
    return this.response?.message || "";
  },

  ranges() {
    const r = this.response?.ranges;
    return Array.isArray(r) && r.length ? r : ["7d", "30d", "90d"];
  },

  currentRange() {
    return this.selectedRange || this.response?.range || "7d";
  },

  balanceLabel() {
    if (!this.loaded) return this.loading ? "..." : "n/a";
    return money(this.response?.data?.balance_usd);
  },

  /** Days of credit at the current daily pace; "n/a" when pace is unknown. */
  runwayLabel() {
    if (!this.loaded) return this.loading ? "..." : "n/a";
    const days = num(this.summary().runway_days);
    if (days === null || days < 0) return "n/a";
    if (days < 1) return `${Math.max(1, Math.round(days * 24))}h`;
    if (days < 10) return `${days.toFixed(1)}d`;
    return `${Math.round(days)}d`;
  },

  /** Balance as a share of the green threshold; null when unknown (never a confident 0%). */
  balancePercent() {
    const usd = num(this.response?.data?.balance_usd);
    const green = num(this.response?.thresholds?.green);
    if (usd === null || green === null || green <= 0) return null;
    return Math.max(0, Math.min(100, (usd / green) * 100));
  },

  /** Bar fill width; an unknown balance draws an empty bar. */
  balanceBarWidth() {
    return this.balancePercent() ?? 0;
  },

  /** Screen-reader text for the bar; says n/a instead of 0% when unknown. */
  balanceAria() {
    const pct = this.balancePercent();
    const share = pct === null ? "n/a" : `${pct.toFixed(0)}%`;
    return `balance ${this.balanceLabel()}, ${share} of the healthy threshold`;
  },

  paceLabel() {
    const pace = num(this.summary().pace_usd_per_day);
    return pace === null ? "n/a" : `${money(pace)}/day`;
  },

  spendLabel() {
    return money(this.summary().spend_usd);
  },

  /** Our token hit rate (writes count as misses). */
  hitRateLabel() {
    return percent(this.summary().hit_rate);
  },

  /** Surplus's own prompt_cache_hit_pct, shown for comparison. */
  surplusHitLabel() {
    return percent(this.summary().surplus_hit_pct);
  },

  /** Surplus-reported savings vs direct pricing, with the percentage. */
  savedLabel() {
    const usd = money(this.summary().saved_usd);
    const pct = num(this.summary().savings_pct);
    return pct === null ? usd : `${usd} (${pct.toFixed(0)}%)`;
  },

  cacheSavedLabel() {
    return money(this.summary().cache_saved_usd);
  },

  /** Per-model rows for 7d/30d; empty at 90d, where perModelNote() explains why. */
  modelRows() {
    const rows = this.response?.data?.rows;
    if (!Array.isArray(rows)) return [];
    return rows.map((r) => ({
      model: r.model,
      cost: money(r.cost_usd),
      saved: money(r.saved_usd),
      hit: percent(r.hit_rate),
      requests: num(r.requests) === null ? "n/a" : String(r.requests),
    }));
  },

  perModelNote() {
    return this.response?.per_model_note || "";
  },

  showStaleMark() {
    return this.stale && this.loaded;
  },

  asOfLabel() {
    const asOf = num(this.response?.as_of);
    if (asOf === null || asOf <= 0) return "never";
    const seconds = Math.max(0, Math.floor(Date.now() / 1000 - asOf));
    if (seconds < 60) return "just now";
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
    if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
    return `${Math.floor(seconds / 86400)}d ago`;
  },

  tooltip() {
    const parts = [this.message()].filter(Boolean);
    parts.push(`Surplus cache hit ${this.surplusHitLabel()}`);
    if (this.showStaleMark()) parts.push(`last reading ${this.asOfLabel()}`);
    return parts.join(" - ");
  },

  async openSettings() {
    const { store: settings } = await import("/components/plugins/plugin-settings-store.js");
    await settings.openConfig(PLUGIN_NAME);
  },
});
