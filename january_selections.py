"""Recorded January purchases, exported from frozen replay evidence; no ranking is rerun."""
import copy
import hashlib
import json
from pathlib import Path

from strategy_research import ResearchUnavailable

ROOT = Path(__file__).parent / 'research_artifacts'

def snapshot(directory=ROOT):
    try:
        raw = (directory / 'january-recorded-selections-v1.json').read_bytes()
        manifest = json.loads((directory / 'january-recorded-selections-v1.manifest.json').read_text())
        if hashlib.sha256(raw).hexdigest() != manifest['sha256']:
            raise ValueError('selection digest')
        data = json.loads(raw)
        if data['study_id'] != 'january_recorded_selections_v1' or data['research_only'] is not True:
            raise ValueError('selection identity')
        for family, stem in [('history', 'momentum-review-v1'), ('ytd', 'strategy-2026-ytd-v1')]:
            expected = json.loads((directory / (stem + '.manifest.json')).read_text())['sha256']
            if data['sources'][family]['study_sha256'] != expected:
                raise ValueError('selection belongs to a different study')
        if [r['year'] for r in data['rows']] != list(range(2001, 2027)):
            raise ValueError('selection years')
        for row in data['rows']:
            year = row['year']
            if row['ranking_year'] != year - 1 or not row['ranked_as_of'].startswith(f'{year-1}-12-') or not row['purchase_date'].startswith(f'{year}-01-'):
                raise ValueError('formation dates')
            for n in (1, 3, 5):
                stocks = row[f'top{n}']
                if len(stocks) != n or len({s['ticker'] for s in stocks}) != n or any(not s['ticker'] or not s['prior_year_return_pct'] < 200 for s in stocks):
                    raise ValueError('selection constituents')
            if row['top1'] != row['top5'][:1] or row['top3'] != row['top5'][:3]:
                raise ValueError('selection ranks')
        return copy.deepcopy(data)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ResearchUnavailable('The recorded January stock selections cannot be verified.') from exc
