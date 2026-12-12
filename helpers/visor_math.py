"""Pure arithmetic for the Neon Intelligence visor.

No network, no config, no framework imports. Inputs are untrusted Surplus payloads;
anything malformed degrades to None (rendered n/a), never to 0 (which would read
as a real $0 and mislead).

Units, verified live 2026-12-11:
- Every money field is micro-USD: *_micro integers AND the *_usdc decimal strings
  in /v1/buyer/me (stats.total_spent equals the 30d buyer_cost_micro exactly).
- prompt_tokens already includes cache reads: reads / prompt_tokens equals
  Surplus's kpis.prompt_cache_hit_pct exactly.
- kpis.cache_hit_pct reported 0 while 38.6% of requests hit cache, so the Surplus
  figure shown alongside ours is prompt_cache_hit_pct.
"""

from decimal import Decimal, InvalidOperation

MICRO = Decimal(1_000_000)


def _decimal(value):
    """Finite Decimal from an int, float or numeric string; else None. Bools rejected."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, str)):
        try:
            d = Decimal(str(value).strip())
        except (InvalidOperation, ValueError):
            return None
        return d if d.is_finite() else None
    return None


def _float(value):
    d = _decimal(value)
    return float(d) if d is not None else None


def micro_to_usd(value):
    """Micro-USD (int or decimal string) to dollars; None when unusable."""
    d = _decimal(value)
    return float(d / MICRO) if d is not None else None


def balance_usd(me):
    """Spendable credit from /v1/buyer/me (credit_balance_usdc, micro-USD)."""
    if not isinstance(me, dict):
        return None
    return micro_to_usd(me.get('credit_balance_usdc'))


def runway_days(balance, avg_daily_spend_micro):
    """Days of credit left at the current pace; None when pace is missing or zero."""
    pace = micro_to_usd(avg_daily_spend_micro)
    if balance is None or pace is None or pace <= 0:
        return None
    return balance / pace


def hit_rate(measures):
    """Token cache hit rate in percent. Writes count as misses; never above 100."""
    if not isinstance(measures, dict):
        return None
    prompt = _float(measures.get('prompt_tokens'))
    if prompt is None or prompt <= 0:
        return None
    counts = []
    for field in ('cache_read_tokens', 'cache_write_tokens'):
        raw = measures.get(field)
        if raw is None:
            counts.append(0.0)  # absent: Surplus omits zero counts
            continue
        value = _float(raw)
        if value is None or value < 0:
            return None  # present but malformed: n/a, never a confident 0%
        counts.append(value)
    reads, writes = counts
    denominator = max(prompt, reads + writes)
    return 100.0 * reads / denominator


def _difference_usd(minuend_micro, subtrahend_micro):
    a, b = _decimal(minuend_micro), _decimal(subtrahend_micro)
    if a is None or b is None:
        return None
    return float((a - b) / MICRO)


def _int_or_none(value):
    d = _decimal(value)
    return int(d) if d is not None and d == d.to_integral_value() else None


def model_rows(overview):
    """Per-model rows from by_model.top; None when absent (90d returns no rows)."""
    if not isinstance(overview, dict):
        return None
    by_model = overview.get('by_model')
    if not isinstance(by_model, dict) or not isinstance(by_model.get('top'), list):
        return None
    rows = []
    for entry in by_model['top']:
        if not isinstance(entry, dict):
            continue
        model = entry.get('group')
        if not isinstance(model, str) or not model:
            continue
        m = entry.get('measures') if isinstance(entry.get('measures'), dict) else {}
        rows.append({
            'model': model,
            'share_pct': _float(entry.get('share_pct')),
            'requests': _int_or_none(m.get('requests')),
            'cost_usd': micro_to_usd(m.get('buyer_cost_micro')),
            'saved_usd': _difference_usd(m.get('direct_cost_micro'), m.get('buyer_cost_micro')),
            'cache_saved_usd': micro_to_usd(m.get('cache_savings_micro')),
            'cache_read_tokens': _int_or_none(m.get('cache_read_tokens')),
            'cache_write_tokens': _int_or_none(m.get('cache_write_tokens')),
            'hit_rate': hit_rate(m),
        })
    return rows


def summary(overview, balance):
    """Account-level figures for the selected range. Every key always present."""
    ov = overview if isinstance(overview, dict) else {}
    totals = ov.get('totals') if isinstance(ov.get('totals'), dict) else {}
    kpis = ov.get('kpis') if isinstance(ov.get('kpis'), dict) else {}
    pace_micro = ov.get('avg_daily_spend_micro')
    return {
        'spend_usd': micro_to_usd(totals.get('buyer_cost_micro')),
        'pace_usd_per_day': micro_to_usd(pace_micro),
        'runway_days': runway_days(balance, pace_micro),
        'saved_usd': micro_to_usd(totals.get('savings_micro')),
        'cache_saved_usd': micro_to_usd(totals.get('cache_savings_micro')),
        'savings_pct': _float(kpis.get('savings_pct')),
        'hit_rate': hit_rate(totals) if totals else None,
        'surplus_hit_pct': _float(kpis.get('prompt_cache_hit_pct')),
    }
