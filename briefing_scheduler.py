"""GitHub morning orchestration: start early, prepare, then wait for the ET send gate."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import subprocess
import sys
import time

ET = ZoneInfo('America/New_York')


def phase(now):
    local = now.astimezone(ET)
    if local.weekday() >= 5:
        return 'skip'
    if (8, 50) <= (local.hour, local.minute) < (9, 20):
        return 'prepare'
    if (9, 20) <= (local.hour, local.minute) < (10, 30):
        return 'send'
    return 'skip'


def wait_until(hour, minute, *, clock, sleep):
    current = clock()
    target = current.astimezone(ET).replace(hour=hour, minute=minute, second=0, microsecond=0)
    while current < target:
        sleep(min(60, (target-current).total_seconds()))
        current = clock()


def main(now=None, *, clock=None, sleep=time.sleep, run=subprocess.run):
    # Fixed `now` is for dry schedule tests; production always rereads the clock.
    clock = clock or ((lambda: now) if now is not None else (lambda: datetime.now(timezone.utc)))
    selected = phase(clock())
    print(f'Market briefing scheduler: {selected}', flush=True)
    if selected == 'skip':
        return
    if selected == 'prepare':
        print('Preparing at/after 09:10 Eastern; email gate remains 09:20.', flush=True)
        wait_until(9, 10, clock=clock, sleep=sleep)
        run([sys.executable, 'send_market_briefing.py', '--refresh-only'], check=True, timeout=480)
        wait_until(9, 20, clock=clock, sleep=sleep)
    # A delayed preparation must not turn into an afternoon send.
    if phase(clock()) != 'send':
        print('Outside delivery window. No send.', flush=True)
        return
    run([sys.executable, 'send_market_briefing.py'], check=True, timeout=480)


if __name__ == '__main__':
    main()
