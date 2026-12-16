# Changelog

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
