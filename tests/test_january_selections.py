import hashlib
import json
import shutil

import pytest
import january_selections as selections
from strategy_research import ResearchUnavailable


def test_records_match_frozen_studies_and_real_january_trading_dates():
    d = selections.snapshot()
    first = d['rows'][0]
    assert first['year'] == 2001
    assert first['ranked_as_of'] == '2000-12-29'
    assert first['purchase_date'] == '2001-01-02'
    last = d['rows'][-1]
    assert last['purchase_date'] == '2026-01-02'
    assert [s['ticker'] for s in last['top5']] == ['NEM', 'WBD', 'LRCX', 'PLTR', 'FIX']
    assert d['sources']['ytd']['through'] == '2026-11-23'
    assert 'Continuing-account' in d['account_note']


@pytest.mark.parametrize('corruption', ['study', 'ranks', 'dates'])
def test_rejects_wrong_study_or_misleading_selection_records(tmp_path, corruption):
    for p in selections.ROOT.glob('*.manifest.json'):
        shutil.copy(p, tmp_path / p.name)
    d = selections.snapshot()
    if corruption == 'study': d['sources']['history']['study_sha256'] = '0' * 64
    elif corruption == 'ranks': d['rows'][0]['top3'][0]['ticker'] = 'WRONG'
    else: d['rows'][0]['purchase_date'] = '2000-12-29'
    raw = json.dumps(d).encode()
    (tmp_path / 'january-recorded-selections-v1.json').write_bytes(raw)
    (tmp_path / 'january-recorded-selections-v1.manifest.json').write_text(json.dumps({'sha256': hashlib.sha256(raw).hexdigest()}))
    with pytest.raises(ResearchUnavailable): selections.snapshot(tmp_path)
