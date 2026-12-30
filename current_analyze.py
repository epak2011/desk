"""Current technical input contract; frozen tactical/replay implementations stay intact."""
import date_aligned_rs
import missing_history

VERSION = 'rules-2026.12-b'


def compute(stock, bench, atr_threshold=0.015):
    state = missing_history.compute(stock, bench, atr_threshold, engine=date_aligned_rs.compute)
    if state and len(stock) < 250 and len(stock) >= 200:
        # Preserve the existing policy for 200–249 bars; disclose that its
        # slope input is a legacy fallback rather than an observed 250-bar slope.
        state['history']['missing'] = ['ma200_slope']
        state['history']['ma200_slope_available'] = False
    elif state:
        state['history']['ma200_slope_available'] = len(stock) >= 250
    return state


def legacy_compute(stock, bench, atr_threshold=0.015):
    """Legacy renderers already handle absent technical states, not new action keys."""
    state = compute(stock, bench, atr_threshold)
    return None if state and state.get('action') == missing_history.ACTION else state
