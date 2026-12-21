"""Dedicated cloud cron entry point; ET gates both UTC offsets, no local clock dependency."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import subprocess
import sys


def phase(now):
    local = now.astimezone(ZoneInfo('America/New_York'))
    if local.weekday() >= 5:
        return 'skip'
    if local.hour == 9 and 10 <= local.minute < 20:
        return 'prepare'
    if local.hour == 9 and 20 <= local.minute < 30:
        return 'send'
    return 'skip'


def main(now=None):
    selected = phase(now or datetime.now(timezone.utc))
    print(f'Market briefing scheduler: {selected}', flush=True)
    if selected == 'skip':
        return
    args = [sys.executable, 'send_market_briefing.py']
    if selected == 'prepare':
        args.append('--refresh-only')
    # Existing validation, once-daily provider claim and recipient delivery key remain authoritative.
    subprocess.run(args, check=True, timeout=480)


if __name__ == '__main__':
    main()
