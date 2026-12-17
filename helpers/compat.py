"""Pure compatibility logic for Gemini 4 Neon through Surplus in Responses mode.

No framework imports: the extension passes in everything it needs, so the
stdlib unittest suite covers this module without Agent Zero loaded. Each fix is
a separate function so it can be dropped alone if the upstream drafts land.
"""

PREFERRED_EFFORT = 'xhigh'


def normalize_model_id(model_id):
    value = str(model_id or '').strip()
    if value.startswith('surplus/'):
        value = value[len('surplus/'):]
    return value


def is_match(provider, model_id, api_mode, compat_models, responses_aliases):
    if str(provider or '').strip() != 'surplus':
        return False
    if str(api_mode or '').strip().lower() not in responses_aliases:
        return False
    return normalize_model_id(model_id) in set(compat_models or [])


def force_tool_choice_auto(kwargs):
    # Forced 'required' yields empty {} calls on G4N (6/6 empty vs 6/6 correct).
    kwargs['tool_choice'] = 'auto'


def _tool_name(tool):
    if not isinstance(tool, dict):
        return ''
    name = tool.get('name')
    if not name and isinstance(tool.get('function'), dict):
        name = tool['function'].get('name')
    return str(name or '')


def trim_mcp_tools(tools, name_map, is_mcp):
    """Remove native MCP function tools in place; return how many were removed.

    In place matters: agent.py reads call_data['a0_responses_function_tools']
    back after the hook, so the same list object must carry the change.
    Names absent from the map are kept, since we cannot prove they are MCP.
    """
    if not tools:
        return 0
    name_map = name_map or {}
    keep = []
    for tool in tools:
        a0_name = name_map.get(_tool_name(tool))
        if a0_name and is_mcp(a0_name):
            continue
        keep.append(tool)
    removed = len(tools) - len(keep)
    if removed:
        tools[:] = keep
    return removed


def resolve_effort(model_id, efforts, catalog):
    """Return the effort level to send, or None to leave the request alone.

    Never returns a level the model does not advertise.
    """
    entry = (catalog or {}).get(normalize_model_id(model_id))
    if not entry:
        return None
    supported = list(entry.get('supported_efforts') or [])
    if not supported:
        return None
    default = entry.get('default_effort')
    efforts = efforts if isinstance(efforts, dict) else {}
    stored = efforts.get(normalize_model_id(model_id))
    if stored in supported:
        return stored
    if stored is None and PREFERRED_EFFORT in supported:
        return PREFERRED_EFFORT
    if default in supported:
        return default
    return None


def catalog_knows(model_id, catalog):
    """True when the catalog has an entry for this model (its efforts are known)."""
    return bool((catalog or {}).get(normalize_model_id(model_id)))


def _kept_tools(tools, name_map, is_mcp):
    """Pure: return the list trim_mcp_tools would keep, without mutating anything."""
    name_map = name_map or {}
    keep = []
    for tool in tools or []:
        a0_name = name_map.get(_tool_name(tool))
        if a0_name and is_mcp(a0_name):
            continue
        keep.append(tool)
    return keep


def apply_effort(kwargs, level):
    # The transport clamps reasoning_effort (xhigh -> high); extra_body reaches
    # the wire unclamped. Copy extra_body so a shared dict is never mutated.
    if not level:
        return
    kwargs.pop('reasoning_effort', None)
    # Non-dict values (e.g. reasoning: 'high') are replaced, never passed to dict(),
    # which would raise and make the hook skip every fix for this call.
    body = kwargs.get('extra_body')
    extra_body = dict(body) if isinstance(body, dict) else {}
    current = extra_body.get('reasoning')
    reasoning = dict(current) if isinstance(current, dict) else {}
    reasoning['effort'] = level
    extra_body['reasoning'] = reasoning
    kwargs['extra_body'] = extra_body


def _enriched_entry(entry, props, required):
    """Return a merged copy of one tool entry, or None when nothing changes."""
    import copy
    params = entry.get('parameters')
    if not isinstance(params, dict):
        return None
    existing = params.get('properties', {})
    current_req = params.get('required', [])
    if not isinstance(existing, dict) or not isinstance(current_req, list):
        return None
    merged = dict(existing)
    for name, prop in props.items():
        if name not in merged:
            merged[name] = copy.deepcopy(prop)
    new_req = list(current_req)
    for name in required or []:
        if name in merged and name not in new_req:
            new_req.append(name)
    if len(merged) == len(existing) and new_req == current_req:
        return None
    new_params = dict(params)
    new_params['properties'] = merged
    if new_req != current_req:
        new_params['required'] = new_req
    new_entry = dict(entry)
    new_entry['parameters'] = new_params
    return new_entry


def enrich_tool_schemas(tools, name_map, tool_properties, tool_required):
    """Fix 4: merge complete argument schemas into sparse native tool entries.

    Pure: never mutates `tools`, `name_map` or the property sets. Matches only
    native names that `name_map` resolves to an in-scope Agent Zero tool, so MCP
    and unknown tools are never touched. Merge-only: existing properties
    (including the policy action enum) win, `required` only grows, and only
    with declared names. Returns a new list, or None when nothing changes.
    """
    if not tools or not isinstance(name_map, dict):
        return None
    out, changed = [], False
    for entry in tools:
        new = None
        if isinstance(entry, dict):
            a0_name = name_map.get(entry.get('name'))
            if a0_name in tool_properties:
                new = _enriched_entry(entry, tool_properties[a0_name], tool_required.get(a0_name))
        if new is None:
            out.append(entry)
        else:
            out.append(new)
            changed = True
    return out if changed else None


def _requested_levels(kwargs):
    """Pure: (level, source) pairs the request asks for, highest precedence first.

    Top-level reasoning_effort is what the composer /effort control writes; the
    preset's own level lives in extra_body.reasoning.effort. Non-strings are ignored.
    """
    out = []
    top = kwargs.get('reasoning_effort')
    if isinstance(top, str) and top.strip():
        out.append((top.strip().lower(), 'composer'))
    body = kwargs.get('extra_body')
    reasoning = body.get('reasoning') if isinstance(body, dict) else None
    preset = reasoning.get('effort') if isinstance(reasoning, dict) else None
    if isinstance(preset, str) and preset.strip():
        out.append((preset.strip().lower(), 'preset'))
    return out


def resolve_effort_for_request(model_id, efforts, catalog, kwargs):
    """v0.2.1: return (level, source); the first advertised level wins.

    Order: composer, preset, plugin efforts map, then xhigh or the catalog
    default. Returns (None, None) when the catalog does not list efforts.
    """
    entry = (catalog or {}).get(normalize_model_id(model_id))
    if not entry:
        return None, None
    supported = list(entry.get('supported_efforts') or [])
    if not supported:
        return None, None
    for level, source in _requested_levels(kwargs):
        if level in supported:
            return level, source
    efforts = efforts if isinstance(efforts, dict) else {}
    if efforts.get(normalize_model_id(model_id)) in supported:
        return efforts[normalize_model_id(model_id)], 'plugin default'
    level = resolve_effort(model_id, efforts, catalog)
    return level, ('model default' if level else None)


def remove_effort(kwargs):
    """Drop both effort fields; copy extra_body first and drop emptied containers."""
    kwargs.pop('reasoning_effort', None)
    body = kwargs.get('extra_body')
    if not isinstance(body, dict) or 'reasoning' not in body:
        return
    reasoning = body['reasoning']
    if isinstance(reasoning, dict) and 'effort' not in reasoning:
        return
    body = dict(body)
    # A non-dict reasoning value (e.g. 'high') may carry an unadvertised level: drop it.
    reasoning = {k: v for k, v in reasoning.items() if k != 'effort'} if isinstance(reasoning, dict) else {}
    if reasoning:
        body['reasoning'] = reasoning
    else:
        body.pop('reasoning')
    if body:
        kwargs['extra_body'] = body
    else:
        kwargs.pop('extra_body')


def apply_to_call(call_data, config, catalog, name_map, is_mcp, responses_aliases,
                  tool_properties=None, tool_required=None):
    """Apply all fixes to one chat_model_call_before payload.

    Returns a summary dict when the call matched, or None when it was left
    untouched. The gate is strict (`is True`) so a malformed config value never
    turns the fixes on. Passing `tool_properties` enables fix 4 (schema
    enrichment) on the post-trim tool list; omitting it keeps v0.1.0 behaviour.
    """
    config = config or {}
    if config.get('compat_enabled') is not True:
        return None
    model = call_data.get('model')
    kwargs = getattr(model, 'kwargs', None)
    if not isinstance(kwargs, dict):
        return None
    conf = getattr(model, 'a0_model_conf', None)
    provider = getattr(conf, 'provider', '')
    model_id = getattr(conf, 'name', '')
    if not is_match(provider, model_id, kwargs.get('a0_api_mode'), config.get('compat_models'), responses_aliases):
        return None
    # Compute everything first: an exception here leaves the call untouched.
    tools = call_data.get('a0_responses_function_tools')
    keep = _kept_tools(tools, name_map, is_mcp)
    level, source = resolve_effort_for_request(model_id, config.get('efforts'), catalog, kwargs)
    # Q1: the catalog knows this model but no advertised level resolves, so any
    # requested level (top-level reasoning_effort or extra_body.reasoning.effort)
    # is unadvertised; remove both fields and never send them.
    drop_preset_effort = level is None and catalog_knows(model_id, catalog)
    # Fix 4 is computed on the post-trim list, still before any mutation.
    enriched = None
    if tool_properties is not None and tools:
        enriched = enrich_tool_schemas(keep, name_map, tool_properties, tool_required or {})
    enriched_count = sum(1 for a, b in zip(keep, enriched) if a is not b) if enriched else 0
    # Then mutate. None of the steps below can raise on a dict and a list.
    force_tool_choice_auto(kwargs)
    removed = 0
    if tools:
        removed = len(tools) - len(keep)
        final = enriched if enriched is not None else keep
        if removed or enriched is not None:
            tools[:] = final  # in place: agent.py reads the same list object back
    if level:
        apply_effort(kwargs, level)
    elif drop_preset_effort:
        remove_effort(kwargs)
    summary = {'model': normalize_model_id(model_id), 'removed_tools': removed, 'effort': level,
               'effort_source': source}
    if tool_properties is not None:
        summary['enriched_tools'] = enriched_count
    return summary
