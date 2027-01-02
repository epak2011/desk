import gzip,json
import pytest
from fastapi.testclient import TestClient
import strategy_scorecard as scorecard
from api_service import app
from strategy_research import ResearchUnavailable

def test_api_local_imports_are_packaged_in_the_deployment_image():
    import ast,shlex
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    copied=set()
    for line in (root/'Dockerfile.api').read_text().splitlines():
        if line.startswith('COPY '):copied.update(shlex.split(line)[1:-1])
    names=set()
    for node in ast.walk(ast.parse((root/'api_service.py').read_text())):
        if isinstance(node,ast.Import):names.update(n.name.split('.')[0] for n in node.names)
        elif isinstance(node,ast.ImportFrom) and node.module:names.add(node.module.split('.')[0])
    missing=[n for n in names if (root/(n+'.py')).exists() and n+'.py' not in copied]
    assert missing==[],f'Local API imports missing from Docker image: {missing}'

def test_public_payload_is_verified_and_keeps_account_boundaries():
    response=TestClient(app).get('/v1/strategies/evidence-scorecard')
    assert response.status_code==200
    d=response.json();assert d['eligible_to_implement'] is False
    assert [len(p['results'])-2 for p in d['panels']]==[20,13,13]
    assert all(r['fresh_account_ending_balance'] is None for p in d['panels'] for r in p['results'])
    assert d['fresh_etf_accounts']['TQQQ']['initial']==10000

def test_corrupt_artifact_is_not_served(tmp_path,monkeypatch):
    monkeypatch.setattr(scorecard,'ROOT',tmp_path)
    (tmp_path/'strategy-scorecard-v1.json.gz').write_bytes(b'corrupt')
    (tmp_path/'strategy-scorecard-v1.manifest.json').write_text(json.dumps({'sha256':'0'*64}))
    with pytest.raises(ResearchUnavailable):scorecard.snapshot()
