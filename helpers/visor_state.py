"""Display-state decision table for the Neon Intelligence visor.

One pure function plus a colour classifier. No network, no config, no clock:
`now` is passed in, so every branch is unit-testable.

States (spec Part B): ok, low (below the red threshold), no_key, auth (refused and
never succeeded), stale (unreachable or refused after a success; last known shown),
no_dependency. Messages come only from MESSAGES; upstream text is never echoed.
A failed poll never replaces last-known data: callers persist only ok results.
"""

STATE_OK = 'ok'
STATE_LOW = 'low'
STATE_NO_KEY = 'no_key'
STATE_AUTH = 'auth'
STATE_STALE = 'stale'
STATE_NO_DEPENDENCY = 'no_dependency'

COLOUR_GREEN = 'green'
COLOUR_YELLOW = 'yellow'
COLOUR_RED = 'red'

MESSAGES = {
    STATE_OK: 'credit OK',
    STATE_LOW: 'credit low \u2014 top up',
    STATE_NO_KEY: 'no Surplus API key configured',
    STATE_AUTH: 'Surplus refused the key \u2014 check API_KEY_SURPLUS',
    STATE_STALE: 'Surplus unreachable \u2014 showing last known',
    'stale_empty': 'Surplus unreachable \u2014 no data yet',
    STATE_NO_DEPENDENCY: 'surplus_intelligence plugin missing or disabled',
}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def classify(balance, green, red):
    """green at or above `green`, yellow from `red` up to `green`, red below `red`."""
    balance = _number(balance)
    if balance is None:
        return None
    if balance >= green:
        return COLOUR_GREEN
    if balance >= red:
        return COLOUR_YELLOW
    return COLOUR_RED


def _balance_of(data):
    return data.get('balance_usd') if isinstance(data, dict) else None


def _valid_last(last):
    """Return (data, as_of) from a stored snapshot, or (None, None)."""
    if not isinstance(last, dict):
        return None, None
    data, as_of = last.get('data'), _number(last.get('as_of'))
    if not isinstance(data, dict) or as_of is None:
        return None, None
    return data, as_of


def _result(state, colour, message, data, as_of, stale):
    return {'state': state, 'colour': colour, 'message': message,
            'data': data, 'as_of': as_of, 'stale': stale}


def evaluate(outcome, data, last, key_present, dependency_ok, now, green, red):
    """Decide what the visor shows. Every path returns all six contract keys."""
    if not dependency_ok:
        return _result(STATE_NO_DEPENDENCY, None, MESSAGES[STATE_NO_DEPENDENCY], None, None, False)
    if not key_present:
        return _result(STATE_NO_KEY, None, MESSAGES[STATE_NO_KEY], None, None, False)

    if outcome == 'ok' and isinstance(data, dict):
        colour = classify(_balance_of(data), green, red)
        state = STATE_LOW if colour == COLOUR_RED else STATE_OK
        return _result(state, colour, MESSAGES[state], data, _number(now), False)

    last_data, last_as_of = _valid_last(last)
    if outcome == 'refused' and last_data is None:
        return _result(STATE_AUTH, None, MESSAGES[STATE_AUTH], None, None, False)
    if last_data is None:
        return _result(STATE_STALE, None, MESSAGES['stale_empty'], None, None, True)
    colour = classify(_balance_of(last_data), green, red)
    return _result(STATE_STALE, colour, MESSAGES[STATE_STALE], last_data, last_as_of, True)
