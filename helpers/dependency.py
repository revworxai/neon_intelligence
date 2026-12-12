"""Check that the third-party surplus_intelligence plugin is installed and enabled.

Neon never ships a `surplus` provider; without surplus_intelligence the compat
fixes are inert and the user must be told. Lookups are injected so the check is
unit-testable without the framework; check_framework() wires the real ones.
"""

DEPENDENCY = 'surplus_intelligence'

STATE_OK = 'ok'
STATE_MISSING = 'missing'
STATE_DISABLED = 'disabled'
STATE_UNKNOWN = 'unknown'

MESSAGES = {
    STATE_OK: '',
    STATE_MISSING: 'The Surplus Intelligence plugin is not installed. Install it to use the surplus provider; the compatibility fixes do nothing without it.',
    STATE_DISABLED: 'The Surplus Intelligence plugin is installed but disabled. Enable it to use the surplus provider; the compatibility fixes do nothing without it.',
    STATE_UNKNOWN: 'Could not check whether the Surplus Intelligence plugin is enabled.',
}


def check(find_dir, enabled):
    try:
        if not find_dir(DEPENDENCY):
            return STATE_MISSING
        return STATE_OK if DEPENDENCY in list(enabled() or []) else STATE_DISABLED
    except Exception:
        return STATE_UNKNOWN


def message(state):
    return MESSAGES.get(state, MESSAGES[STATE_UNKNOWN])


def check_framework():
    from helpers import plugins

    return check(plugins.find_plugin_dir, lambda: plugins.get_enabled_plugins(None))
