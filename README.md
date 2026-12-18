# Neon Intelligence

Makes **Gemini 4 Neon** work reliably in Agent Zero's **Responses mode** when served through
[Surplus Intelligence](https://surplusintelligence.ai), and adds a **Surplus visor** to the
sidebar showing credits, runway, spend, savings and cache hit rate for every model you use
through Surplus.

Two independent parts, each with its own toggle:

| Part | Toggle | Needs |
| --- | --- | --- |
| Compatibility fixes | `compat_enabled` (default on) | the `surplus_intelligence` plugin |
| Visor | `visor_enabled` (default on) | `API_KEY_SURPLUS` |

## Requirements

- Agent Zero with the current plugin system and the `chat_model_call_before` extension point.
- The **`surplus_intelligence`** plugin, installed and enabled. It registers the `surplus`
  provider and handles routing. This plugin never ships or edits a `surplus` provider entry.
  If it is missing or disabled, the settings pane shows a warning.
- A Surplus inference key, set in the native provider key field or in `/a0/usr/.env`:

```env
API_KEY_SURPLUS=your-surplus-inference-key
```

This plugin reads only `API_KEY_SURPLUS`. It never reads any admin key and never writes key
material to its own files.

## Install

1. Copy this directory to `/a0/usr/plugins/neon_intelligence/`.
2. Restart Agent Zero.
3. Enable **Neon Intelligence** in Plugins.
4. Open **Plugins › Custom › Config** for Neon Intelligence, check the model list, and click
   **Save**. Until you save, no models are selected and the compatibility fixes do nothing.
   If the pane preselects `gemini-4-neon` for you, it shows a notice until you save.

## Compatibility fixes

The fixes act only when **all three** are true:

- the call uses provider `surplus`,
- the model is ticked in settings (`compat_models`),
- the chat model runs in Responses mode (`a0_api_mode: responses`).

Every other request is left untouched. On a matching call the plugin:

| Fix | Why |
| --- | --- |
| Sets `tool_choice: auto` | A forced tool choice made G4N return empty or malformed tool calls |
| Removes native MCP tools from the Responses tool list | Agent Zero sends every MCP tool natively in Responses mode; with many MCP servers the request can exceed the model's limit and fail. Only tools Agent Zero identifies as MCP are removed; unknown tools are kept. Calling MCP tools from a matched G4N chat has not been tested yet |
| Sends effort as `extra_body.reasoning.effort` and removes `reasoning_effort` | Otherwise the effort can be clamped below what you chose |
| Fills in missing argument properties for `text_editor`, `parallel`, `response`, `browser`, `scheduler` and `office_artifact` (since v0.2.0) | Agent Zero sends these tools with stub schemas that declare only `action`, or nothing for `response`. When G4N had to put file content into undeclared fields, it often returned calls carrying only `action`, and then repeated them. With the fields declared, this stopped |

Schema enrichment only adds properties that are missing. It keeps each tool's `action` list exactly as Agent Zero's tool policy built it, never adds a tool the policy removed, and marks only `action` and `path` (for `text_editor`) and `text` (for `response`) as required. If a future Agent Zero release ships complete schemas for these tools, this fix changes nothing.

The edits are idempotent, and any error in the hook passes the call through unchanged.

### Effort per model

Each ticked model has its own effort setting. The model list comes live from Surplus
`GET /v1/models` for your key, so it only shows models your key can use.

Since v0.2.1 this setting is a default. The plugin sends the first level the model
advertises, in this order:

| Order | Source |
| --- | --- |
| 1 | The composer `/effort` setting (top-level `reasoning_effort`) |
| 2 | The preset's `extra_body.reasoning.effort` |
| 3 | The per-model effort in this settings pane |
| 4 | `xhigh` if the model advertises it, otherwise the model's own default effort |

- A level the model does not advertise is never sent; the next source is used instead.
- Set a preset's level in `extra_body.reasoning.effort`, not top-level `reasoning_effort`, which is treated as a composer setting.

Example preset for G4N at `high` (chat model):

```yaml
provider: surplus
name: gemini-4-neon
kwargs:
  a0_api_mode: responses   # required: the plugin acts only in Responses mode
  extra_body:
    reasoning:
      effort: high         # optional; omit to use the plugin default
```

## Visor

A card in the sidebar, styled like the MixRoute visor:

| Row | Meaning |
| --- | --- |
| Credits | Remaining Surplus balance, coloured by your thresholds |
| Runway, Pace | Days of credit left at the current daily spend |
| Cache hit | Cache reads as a share of prompt tokens |
| Saved vs direct | Savings against direct provider list price |
| Spend, Cache saved | Totals for the selected range |
| Model table | Cost, savings and cache hit per model (7d and 30d) |

- **Show / Hide details:** use the chevron beside Refresh to toggle the Spend / Cache saved
  row and the per-model table (or the 90d note). Credits, runway, pace, range controls,
  cache hit and savings vs direct stay visible. Details start expanded and your browser
  remembers your choice. Toggling does not trigger a refresh or change polling.
- **Range buttons:** 7d (default), 30d, 90d. Surplus returns no per-model rows for 90d, so
  that view shows totals and a note.
- **Colours:** green at or above the green threshold, yellow between, red below the red
  threshold. Defaults are $100 and $25; red must be below green, otherwise the defaults apply
  and the settings pane warns you.
- **Icons:** refresh forces a poll (the server still waits at least `cache_seconds` between
  upstream calls); the settings icon opens the plugin settings.
- **Off means off:** with the visor disabled, the card is hidden and the backend makes no
  Surplus requests at all.

The visor only makes read-only `GET` requests to Surplus. The last good snapshot per range is
kept in `data/visor_state.json` (gitignored); a failed poll never overwrites it.

## Settings

| Key | Default | Meaning |
| --- | --- | --- |
| `compat_enabled` | `true` | Turn the compatibility fixes on or off |
| `compat_models` | `[]` | Models the fixes apply to |
| `efforts` | `{}` | Per-model default effort, for example `gemini-4-neon: xhigh`; a preset or composer level wins |
| `visor_enabled` | `true` | Show the visor |
| `threshold_green_usd` | `100` | Green at or above this balance |
| `threshold_red_usd` | `25` | Red below this balance |
| `default_range` | `7d` | `7d`, `30d` or `90d` |
| `refresh_interval_seconds` | `300` | How often the card polls |
| `cache_seconds` | `45` | Minimum time between upstream calls |

## Sellers

This plugin has no seller setting. Seller inclusion and exclusion is configured per API key
in the Surplus admin dashboard. A 96-run probe found no reason to pin a seller from Agent
Zero, and a pin fails whenever that seller has no live offer.

## Tests

```bash
cd /a0 && /opt/venv-a0/bin/python -m unittest discover \
  -s /a0/usr/plugins/neon_intelligence/tests -t /a0/usr/plugins/neon_intelligence
node --check /a0/usr/plugins/neon_intelligence/webui/visor-store.js
node --check /a0/usr/plugins/neon_intelligence/webui/neon-settings-store.js
node --experimental-vm-modules --test /a0/usr/plugins/neon_intelligence/tests/visor-details.test.mjs
```

The unit tests use stubs and make no network calls.

## Uninstall

Disable or remove the plugin in Plugins. Your presets, the `surplus_intelligence` plugin and
your Surplus key are left as they are.

## License

MIT. See [LICENSE](LICENSE).
