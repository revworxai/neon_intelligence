"""Last-known snapshot persistence for the Neon Intelligence visor.

One snapshot per range ({'data': {...}, 'as_of': unix_seconds}). Disk, not memory,
so a restart keeps history: without it, the first failed poll after a restart
would read as 'never succeeded' and show the misleading `auth` state.

Only successful polls are recorded; failures never overwrite history.
Every operation is fail-soft: a broken or unwritable file degrades the display
and never raises into the WebUI. Writes are atomic (temp file + os.replace).
No credential or key material is ever written here.
"""

import json
import os
import tempfile

VALID_RANGES = ('7d', '30d', '90d')


def _empty():
    return {'ranges': {}}


def _valid_snapshot(snapshot):
    if not isinstance(snapshot, dict):
        return False
    as_of = snapshot.get('as_of')
    return (isinstance(snapshot.get('data'), dict)
            and isinstance(as_of, (int, float)) and not isinstance(as_of, bool))


def load_state(path):
    """Read persisted state; any problem degrades to {'ranges': {}}."""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            raw = f.read()
    except (OSError, ValueError, UnicodeDecodeError):
        return _empty()
    if not raw.strip():
        return _empty()
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return _empty()
    if not isinstance(parsed, dict) or not isinstance(parsed.get('ranges'), dict):
        return _empty()
    ranges = {r: s for r, s in parsed['ranges'].items() if r in VALID_RANGES and _valid_snapshot(s)}
    return {'ranges': ranges}


def last_for(state, range_):
    """Snapshot for one range, or None when there is no usable history."""
    if not isinstance(state, dict) or not isinstance(state.get('ranges'), dict):
        return None
    snapshot = state['ranges'].get(range_)
    if not _valid_snapshot(snapshot):
        return None
    return {'data': snapshot['data'], 'as_of': snapshot['as_of']}


def record_success(path, range_, data, as_of):
    """Persist a successful poll for one range. Returns True on success, else False."""
    snapshot = {'data': data, 'as_of': as_of}
    if range_ not in VALID_RANGES or not _valid_snapshot(snapshot):
        return False
    state = load_state(path)
    state['ranges'][range_] = snapshot
    directory = os.path.dirname(os.path.abspath(path))
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(prefix='.neon-visor-', suffix='.tmp', dir=directory)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(state, f)
        os.replace(tmp_path, path)
        tmp_path = None
        return True
    except (OSError, TypeError, ValueError):
        return False
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
