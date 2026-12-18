# Neon Intelligence plugin

## Purpose

- Make Gemini 4 Neon (G4N) work in Agent Zero Responses mode when served through Surplus Intelligence, without core edits.
- Show a Surplus credit, spend, savings and cache visor covering every model used through Surplus.

## Ownership

- Everything in this plugin directory (`neon_intelligence/`), which is also the root of the public repo.
- Two independent capabilities, each with its own toggle:

  | Capability | Toggle | Depends on |
  | --- | --- | --- |
  | Compatibility fixes (tool choice, MCP trimming, per-model effort, native schema enrichment) | `compat_enabled` | `surplus_intelligence` provider |
  | Visor | `visor_enabled` | `API_KEY_SURPLUS` only |

- Not owned here:

  | Concern | Owner |
  | --- | --- |
  | `surplus` provider and routing | the third-party `surplus_intelligence` plugin |
  | Presets | Agent Zero's model configuration (`_model_config`) |
  | Key values | the Agent Zero `.env` file or the settings pane |
  | Seller inclusion and exclusion | the Surplus admin dashboard, per API key |

## Local Contracts

- Never ship `conf/model_providers.yaml` or any `surplus` provider entry. Provider files merge by id and would overwrite `surplus_intelligence`.
- Never edit `surplus_intelligence` or core files. If `surplus_intelligence` is missing or disabled, show a visible warning.
- The compat hook acts only on provider `surplus`, a model in `compat_models`, and the Responses transport. Every other request stays byte-identical. Kwargs edits must be idempotent and must copy nested dicts (`extra_body`, `reasoning`) before writing, so shared preset data is never mutated.
- Effort: the first level the model advertises in `/v1/models` `supported_efforts` wins, in this order: top-level `reasoning_effort` (composer `/effort`), the preset's `extra_body.reasoning.effort`, the plugin `efforts` map (a default, not an override), then `xhigh` if advertised or the model's `default_effort`. The winner is sent as `extra_body.reasoning.effort` with `reasoning_effort` removed. Never send an unadvertised level; when nothing resolves and the catalog knows the model, remove both effort fields. When the catalog is unknown, leave effort untouched. `helpers/compat.py` `resolve_effort_for_request` owns this order; `tests/test_effort_precedence.py` covers it.
- The `applied` log line prints once per model and effort level and names the source (composer, preset, plugin default, model default).
- Schema enrichment: property sets live in `helpers/schemas.py`, keyed by Agent Zero tool name, for `text_editor`, `parallel`, `response`, `browser`, `scheduler` and `office_artifact`. Every property must map to an argument the tool's source actually reads (`tests/test_schemas.py` checks this against the real tool files). Merge only: never supply or change `action` or its enum, never add a tool the policy removed, never touch MCP or unmatched tools, and add to `required` only names declared after the merge (`text_editor`: `action`, `path`; `response`: `text`). Compute the result fully before mutating the call, and return no change when nothing is missing, so complete upstream schemas make this a no-op.
- The model list is derived from `GET /v1/models` with `API_KEY_SURPLUS`, which Surplus filters per key. Never hard-code it.
- No seller setting: routing stays unpinned; sellers are managed in the Surplus dashboard.
- Visor: `visor_enabled is True` is checked server-side before any network call, so off means zero Surplus requests. GET only, no redirects followed, reads capped at 2 MB. `null` displays as n/a, never as zero. Upstream error strings are never echoed. A failed poll never overwrites stored history.
- Alpine: put `x-create`/`x-destroy` on the always-mounted container. Gate visibility on data, never fetching.
- Visor details: expanded by default. The header disclosure shows or hides range spend, cache savings, and the per-model table or 90d note. Persist only the boolean in browser-local storage; unavailable storage must not prevent toggling. This is display-only and must not fetch, reschedule polling, or change the selected range.
- The plugin reads `API_KEY_SURPLUS` only. It never reads any Surplus admin key and never writes key material into any file.
- `config.json` and `data/` are per-installation state and are never committed (see `.gitignore`).

## Work Guidance

- Visor layout: logic lives in pure, injectable helpers; `api/visor.py` is a thin shell that adds only framework plumbing and the in-memory cache floor. Surplus calls in API handlers run off the event loop.

  | File | Role |
  | --- | --- |
  | `helpers/buyer_client.py` | GET `/v1/buyer/me` and `/v1/buyer/overview?range=`; allowlisted https host; outcomes ok / refused / unreachable |
  | `helpers/visor_math.py` | micro-USD to dollars, runway, hit rate, per-model rows; malformed input becomes `None`, never 0 |
  | `helpers/visor_state.py` | Decision table: `ok`, `low`, `no_key`, `auth`, `stale`, `no_dependency`; fixed messages only |
  | `helpers/visor_store.py` | Atomic last-known snapshot per range in `data/visor_state.json`; only successes are written |
  | `helpers/visor_service.py` | Gate, thresholds (red < green or defaults $100/$25), range, intervals, cache-floor check, response contract |
  | `api/visor.py` | `/api/plugins/neon_intelligence/visor`; `force` is accepted but the cache floor still applies |
  | `extensions/webui/sidebar-top-wrapper-start/neon-visor.html`, `webui/visor-store.js` | Sidebar card and Alpine store `neonVisor` |
  | `webui/assets/surplus-logo.png` | White alpha mask tinted by CSS (`#4ad80d`, `#ffb300`, `#ef5350`, muted grey) |

- Surplus facts the visor depends on (verified live): every money field is micro-USD, including the `*_usdc` strings in `buyer/me`; the balance is `credit_balance_usdc`; `prompt_tokens` includes cache reads, so hit rate is `reads / max(prompt, reads + writes)`; `kpis.cache_hit_pct` is unreliable, so `prompt_cache_hit_pct` is the Surplus comparison figure; 90d returns no per-model rows.
- Every store method the card uses must have a rendering caller, and every `config.*` key bound in `webui/config.html` must exist in `default_config.yaml`.
- The settings pane is opened from **Plugins › Custom › Config**. A preselection is unsaved until Save writes `config.json`; the pane shows a notice while that is true.

## Verification

```bash
# Unit tests: stdlib unittest, no network. Run from the Agent Zero root with the
# framework Python (in Docker: /opt/venv-a0/bin/python). Expect: OK (186 tests).
# test_properties_match_tool_source must run, not skip, before a release: it finds
# Agent Zero via NEON_A0_ROOT, the install location, or /a0. A copy of the plugin
# must keep the directory name neon_intelligence (test_manifest checks it).
python -m unittest discover -s usr/plugins/neon_intelligence/tests -t usr/plugins/neon_intelligence
# JS syntax, from the plugin directory
node --check webui/visor-store.js
node --check webui/neon-settings-store.js
# Visor preference and polling regression, from the plugin directory
node --experimental-vm-modules --test tests/visor-details.test.mjs
```

- Visor in the browser: with the visor on, the card renders under the sidebar header; the range buttons, refresh icon and settings icon work; the balance matches the Surplus dashboard. With it off, the card is absent and the backend makes no Surplus calls.
- Visor disclosure in the browser: check keyboard focus and activation, both saved states after reload, and 7d/30d/90d range changes while collapsed. The summary and all header controls stay visible; 90d shows its note in place of the table only when expanded.
- Settings pane: every `neonSettings.*` member used in `webui/config.html` must exist in the store.

## Child DOX Index

No children.
