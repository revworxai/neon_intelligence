# Changelog

## 0.3.0

### Added

- **Collapsible Surplus visor details.** Use the chevron next to Refresh to hide or show spend and cache savings for the selected range, plus the per-model Cost / Saved / Hit table (or the 90-day note). The summary and range controls stay visible.
- Details start expanded and the browser remembers your choice. Collapsing does not trigger a refresh or change polling. The whole-visor switch and Gemini 4 Neon compatibility fixes are unchanged.

### Verified

- 186 Python tests and four JavaScript regression tests passed. The live WebUI check covered keyboard operation, both saved states after reload, and the 7d, 30d, and 90d views.

## 0.2.1

### Changed

- **The requested effort now wins.** On matched Gemini 4 Neon calls the plugin sends the first level the model advertises, in this order: the composer `/effort` setting (top-level `reasoning_effort`), the preset's `extra_body.reasoning.effort`, the plugin's per-model effort, then `xhigh` or the model default. In 0.2.0 the plugin's per-model value always replaced the preset's level, so presets can now run Neon at different levels, for example `high` and `xhigh`.
- The per-model effort in the settings pane is now a default, used only when neither the preset nor the composer asks for an advertised level.
- When no advertised level resolves, both effort fields are removed (0.2.0 removed only `reasoning_effort`).
- The log line now prints once per model and effort level, and names where the level came from.
- Upgrade note: a preset that sets top-level `reasoning_effort` is now treated as a composer setting, sent when the model advertises that level and logged as `composer`. Set preset levels in `extra_body.reasoning.effort`.

### Fixed

- A non-object `extra_body` or `extra_body.reasoning` value no longer makes the hook skip every fix for that call.
- When no advertised level resolves, a non-object `extra_body.reasoning` value is now removed too, so an unadvertised level is never sent.

### Verified

- 186 unit tests (172 in 0.2.0).

## 0.2.0

### Added

- **Complete native tool schemas (compatibility fix 4).** On matched Gemini 4 Neon calls, the plugin fills in the missing argument properties for `text_editor`, `parallel`, `response`, `browser`, `scheduler` and `office_artifact`. Agent Zero sends these tools in Responses mode with stub schemas that declare only `action`, or nothing for `response`. In long build sessions G4N then often returned file-writing calls carrying only `action` and repeated them until the repeat guard stopped the run.
  - Merge only: existing properties and each tool's `action` list are kept, tools removed by the tool policy are never added, and MCP and unmatched tools are untouched.
  - `required` gains only `action` and `path` for `text_editor`, and `text` for `response`.
  - Every declared property maps to an argument the tool's source actually reads; a test checks this against the real tool files. It finds Agent Zero through `NEON_A0_ROOT`, the install location or `/a0`, so it runs from a copy of the plugin too.
  - Arguments whose type differs between actions are left undeclared, for example `scheduler` `state` (a list when listing tasks, a single value when updating one) and `office_artifact` `cells`, `rows` and `slides`.
  - If Agent Zero later ships complete schemas for these tools, this fix changes nothing.
- About 800 extra input tokens per turn, mostly served from cache after the first turn.

### Verified

- Replay of a real failing turn: 5 of 12 runs lost their arguments with the stub schemas, 0 of 12 with complete schemas.
- Full plugin build on Gemini 4 Neon through Surplus Intelligence: 785 calls, including 109 from subordinate agents and 133 file writes or patches, with no argument-loss calls and no repeat-guard stops.
- 172 unit tests (139 in 0.1.0).

## 0.1.0

- First release: `tool_choice: auto`, native MCP tool trimming and per-model reasoning effort for Gemini 4 Neon in Responses mode through Surplus Intelligence, plus the Surplus credit, savings and cache visor.
