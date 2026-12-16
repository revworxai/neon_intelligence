"""Native argument schemas merged into sparse Responses tool entries (fix 4).

Agent Zero only declares full schemas for tools listed in
`helpers/responses_tools.BUNDLED_TOOL_PARAMETERS`; the rest go out with an
`action`-only or empty schema. Gemini 4 Neon then drops undeclared arguments
on content-heavy calls. These sets are derived from each tool's implementation
(see tests/test_schemas.py), never from prompt text.

`action` is deliberately absent: tool policy owns its enum.
Ambiguously typed arguments (for example `office_artifact` `cells`/`rows`)
are left out rather than declared with a wrong type.
"""

_S = {'type': 'string'}
_I = {'type': 'integer'}
_N = {'type': 'number'}
_B = {'type': 'boolean'}
_O = {'type': 'object'}


def _arr(items):
    return {'type': 'array', 'items': dict(items)}


TOOL_PROPERTIES = {
    'text_editor': {
        'path': {'type': 'string', 'description': 'Absolute file path'},
        'line_from': _I,
        'line_to': _I,
        'content': {'type': 'string', 'description': 'Full file content for write'},
        'old_text': _S,
        'new_text': _S,
        'patch_text': _S,
        'edits': _arr({
            'type': 'object',
            'properties': {'from': _I, 'to': _I, 'content': _S},
        }),
        'open_in_canvas': _B,
    },
    'parallel': {
        'tool_calls': _arr({
            'type': 'object',
            'properties': {'tool_name': _S, 'tool_args': _O},
            'required': ['tool_name', 'tool_args'],
        }),
        'job_ids': _arr(_S),
        'wait': _B,
        'timeout': _N,
    },
    'browser': {
        'browser_id': _I,
        'url': _S,
        'ref': _S,
        'target_ref': _S,
        'text': _S,
        'selector': _S,
        'selectors': _arr(_S),
        'script': _S,
        'modifiers': _arr(_S),
        'keys': _arr(_S),
        'key': _S,
        'include_content': _B,
        'focus_popup': _B,
        'event_type': _S,
        'x': _N,
        'y': _N,
        'to_x': _N,
        'to_y': _N,
        'offset_x': _N,
        'offset_y': _N,
        'target_offset_x': _N,
        'target_offset_y': _N,
        'delta_x': _N,
        'delta_y': _N,
        'button': _S,
        'quality': _I,
        'full_page': _B,
        'path': _S,
        'paths': _arr(_S),
        'value': _S,
        'values': _arr(_S),
        'checked': _B,
        'width': _I,
        'height': _I,
        'calls': _arr(_O),
        'clipboard_action': _S,
    },
    'scheduler': {
        'name': _S,
        'uuid': _S,
        'system_prompt': _S,
        'prompt': _S,
        'attachments': _arr(_S),
        'schedule': _O,
        'timezone': _S,
        'plan': _arr(_S),
        'dedicated_context': _B,
        # `state` is omitted: a list in list_tasks, one string in update_task.
        'type': _arr(_S),
        'next_run_within': _I,
        'next_run_after': _I,
    },
    'office_artifact': {
        'kind': _S,
        'title': _S,
        'format': _S,
        'content': _S,
        'path': _S,
        'file_id': _S,
        'version_id': _S,
        'operation': _S,
        'find': _S,
        'replace': _S,
        'sheet': _S,
        'chart': _O,
        'max_chars': _I,
        'open_in_canvas': _B,
        'open_in_desktop': _B,
        'target_format': _S,
    },
    'response': {
        'text': {'type': 'string', 'minLength': 1},
    },
}

TOOL_REQUIRED = {
    'text_editor': ['action', 'path'],
    'response': ['text'],
}
