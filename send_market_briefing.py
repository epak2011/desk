"""Operator/cron entry point. No live send without explicit configuration."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import market_briefing


def record_verification(snapshot, delivery):
    """Private workflow receipt; never raw provider text, addresses or opt-out links."""
    editorial = snapshot.get('briefing_editorial') or {}
    research_ready = editorial.get('status') == 'ready'
    result = {'snapshot_id':snapshot.get('snapshot_id'), 'day':snapshot.get('day'),
        'data_trust':(snapshot.get('data_trust') or {}).get('status'),
        'research_status':editorial.get('status','unavailable'),
        'research_reason':editorial.get('reason'), 'research_failure_code':editorial.get('failure_code'),
        'research_provenance':editorial.get('provenance','automated'),
        'story_count':len((snapshot.get('daily_context') or {}).get('dc_stories') or []),
        'delivery':delivery, 'content_complete':research_ready}
    print(json.dumps({'briefing_verification':result}))
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary,'a') as stream:
            stream.write('\n## Market briefing verification\n\n')
            stream.write('- Detailed research: ' + ('ready' if research_ready else 'unavailable — labelled feed-summary fallback') + '\n')
            stream.write('- Content completeness: ' + ('complete' if research_ready else 'degraded; delivery success does not establish research success') + '\n')
            stream.write('- Delivery mode: ' + delivery + '\n')
    return result


def prepared_snapshot(worker):
    """Reuse a recently prepared canonical snapshot; validate before every send."""
    saved = worker.backend.read_json_table('market_regime_daily', limit=1)
    snapshot = next(iter(saved.values()), {}) if isinstance(saved,dict) else {}
    try:
        market_briefing.validate_for_delivery(snapshot)
        return snapshot
    except ValueError:
        return worker.refresh_market_regime_daily({'source':'morning_market_briefing'})


def deliver(worker, snapshot, queued):
    """Drain every queued batch, then confirm provider acceptance for each subscriber."""
    result = dict(worker.drain_notification_outbox())
    batch = result
    while batch.get('claimed', 0) >= 10 and not batch.get('failed'):
        batch = worker.drain_notification_outbox()
        for key in ('claimed', 'sent', 'failed'):
            result[key] = result.get(key, 0) + batch.get(key, 0)
    users = worker.backend.notification_users(channel='market_briefing')
    keys = {market_briefing.delivery_key(
        str(((user.get('state') or {}).get('notification_preferences') or {}).get('email') or ''), snapshot.get('day'))
        for user in users}
    accepted = worker.backend.sent_notification_count(keys) if keys else 0
    result['briefings_accepted'] = accepted
    result['briefings_expected'] = len(keys)
    result['complete'] = bool(queued.get('subscribers')) and bool(keys) and accepted >= len(keys) and not result.get('failed')
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--audit-outcomes', action='store_true', help='Validate bounded outcome reads and projection parity; no scoring or model requests.')
    parser.add_argument('--recover-outcomes-once', action='store_true', help='One recorded bounded-reader migration recovery; no retry/day-claim resets.')
    parser.add_argument('--score-outcomes', action='store_true', help='Run one normal bounded outcome maintenance batch; no model or email calls.')
    parser.add_argument('--audit-history', action='store_true', help='Read history byte counts only; no history download, scoring or model requests.')
    parser.add_argument('--catchup', action='store_true', help='Explicit same-day delayed recovery; fresh data and normal daily dedup, no new model calls.')
    parser.add_argument('--diagnose-research', action='store_true', help='Read-only free replay of retained research; never generates or sends.')
    parser.add_argument('--preview', type=Path, help='Render saved app snapshot locally; never sends.')
    parser.add_argument('--snapshot', type=Path, help='Input JSON for local preview only.')
    parser.add_argument('--refresh-only', action='store_true', help='Refresh and audit the app; never send.')
    parser.add_argument('--test-recipient', help='One explicit delivery test to an existing verified account.')
    parser.add_argument('--enroll', help='Enroll an existing verified app account; migration only.')
    args = parser.parse_args()
    import worker
    if args.audit_outcomes:
        import outcome_store
        import engine_evaluation
        from datetime import date
        store = outcome_store.OutcomeStore()
        rows = store.load()
        selected = rows[:12]
        originals = store.full_rows([row['id'] for row in selected])
        for row in selected:
            if outcome_store.project(originals[row['id']]) != row:
                raise RuntimeError('Database outcome projection parity failed; scoring withheld')
        original_report = engine_evaluation.evidence_payload(engine_evaluation.rules_performance_snapshot(list(originals.values()),as_of=date.today()),include_cases=True)
        compact_report = engine_evaluation.evidence_payload(engine_evaluation.rules_performance_snapshot(selected,as_of=date.today()),include_cases=True)
        if original_report != compact_report:
            raise RuntimeError('Published outcome report parity failed; scoring withheld')
        print(json.dumps(dict(outcome_read_audit='passed',**store.counts,cohort_count=len(rows),
                              original_rows_verified=len(originals),reserved_read_bytes=store.bytes_read)))
        return
    if args.score_outcomes or args.recover_outcomes_once:
        result = worker.score_due_rule_outcomes(recovery=args.recover_outcomes_once)
        print(json.dumps({'outcome_maintenance':{key:value for key,value in result.items() if key not in ('flags','errors')},
                          'error_count':len(result.get('errors') or {})}))
        if result.get('errors'):
            raise SystemExit('Some outcome paths remain unscored; see private maintenance diagnostics.')
        return
    if args.audit_history:
        with worker.backend.db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""SELECT COUNT(*), COALESCE(SUM(octet_length(entry::text)),0),
                    COUNT(*) FILTER (WHERE entry->'auto_logged' = 'true'::jsonb OR entry->>'source' = 'rules_engine'),
                    COALESCE(SUM(octet_length(entry::text)) FILTER
                    (WHERE entry->'auto_logged' = 'true'::jsonb OR entry->>'source' = 'rules_engine'),0)
                    FROM decisions_log""")
                row = cur.fetchone()
        print(json.dumps(dict(history_metadata_only=True,total_count=row[0],total_bytes=int(row[1]),
                              engine_count=row[2],engine_bytes=int(row[3]))))
        return
    if args.diagnose_research:
        import market_briefing_research
        snapshot = next(iter(worker.backend.read_json_table('market_regime_daily', limit=1).values()))
        print(json.dumps({'research_replay':market_briefing_research.diagnose_saved_response(snapshot)}))
        return
    if args.preview:
        if args.snapshot:
            snapshot = json.loads(args.snapshot.read_text())
            if 'regime' in snapshot:
                envelope = snapshot
                snapshot = dict(envelope['regime'], **{k: envelope['meta'].get(k) for k in ('generated_at', 'engine_version')})
        else:
            snapshot = next(iter(worker.backend.read_json_table('market_regime_daily', limit=1).values()))
        message = market_briefing.render(snapshot, app_url='https://tradingdeskinvestments.lovable.app',
            unsubscribe_url='https://tradingdeskinvestments.lovable.app/email-preferences?token=preview-only')
        args.preview.write_text(message['html'])
        args.preview.with_suffix('.txt').write_text(message['text'])
        print('Preview rendered. No email sent.')
        return
    if args.refresh_only:
        snapshot = worker.refresh_market_regime_daily({'source': 'market_briefing_verification'})
        record_verification(snapshot,'refresh_only')
        print(json.dumps({'snapshot_id': snapshot.get('snapshot_id'), 'day': snapshot['day'], 'data_trust': snapshot['data_trust']}))
        if not snapshot['data_trust']['executable']:
            raise SystemExit('App snapshot refreshed, but required observations are missing or stale.')
        return
    config = worker.email_delivery.config_from_env()
    if not config.ready or not os.environ.get('UNSUBSCRIBE_SECRET') or os.environ.get('MARKET_BRIEFING_ENABLED', '').lower() != 'true':
        raise SystemExit('Delivery blocked: configure email provider, sender, unsubscribe signing and enable flag before cutover.')
    if args.test_recipient:
        recipient = args.test_recipient.strip().lower()
        user_id = worker.backend.verified_email_account(recipient)
        if not user_id:
            raise SystemExit('Test recipient must be an existing verified Trading Desk account.')
        snapshot = worker.refresh_market_regime_daily({'source': 'market_briefing_delivery_test'})
        market_briefing.validate_for_delivery(snapshot)
        token = worker.unsubscribe.create_token(user_id, recipient, os.environ['UNSUBSCRIBE_SECRET'])
        base = os.environ.get('APP_BASE_URL', '').rstrip('/')
        message = market_briefing.render(snapshot, app_url=base, unsubscribe_url=f'{base}/email-preferences?token={token}')
        receipt = worker.email_delivery.send_email(recipient=recipient, subject='[Delivery test] ' + message['subject'],
            html=message['html'], text=message['text'], config=config,
            idempotency_key='test-' + market_briefing.delivery_key(recipient, snapshot['day']) + '-' + snapshot['snapshot_id'])
        print(json.dumps({'provider_accepted': True, 'provider_id': receipt, 'snapshot_id': snapshot.get('snapshot_id')}))
        record_verification(snapshot,'explicit_test_provider_accepted')
        return
    if args.enroll:
        if not worker.backend.enroll_market_briefing(args.enroll):
            raise SystemExit('Enrollment requires an existing verified Trading Desk account.')
        print('Market briefing subscription enabled for the verified account.')
        return
    if args.catchup:
        if not market_briefing.catchup_due():
            raise SystemExit('Delayed recovery is limited to weekdays before 16:30 Eastern.')
        snapshot = worker.refresh_market_regime_daily({'source':'explicit_delayed_briefing','skip_research_generation':True})
        queued = worker.queue_market_briefings(snapshot,catchup=True)
        result = deliver(worker, snapshot, queued)
        record_verification(snapshot,'explicit_delayed_queue_drained')
        print(json.dumps({'briefing':queued,'delivery':result,'delayed':True}))
        if not result['complete']:
            raise SystemExit('Delayed briefing incomplete: subscription or delivery failure.')
        return
    if not market_briefing.briefing_due():
        print('Outside weekday 9:20–10:30 ET delivery window. No send.')
        return
    # Refresh synchronously, then validate, then freeze/queue, then deliver.
    # Never depend on a separate queued refresh finishing before an email run.
    snapshot = prepared_snapshot(worker)
    queued = worker.queue_market_briefings(snapshot)
    result = deliver(worker, snapshot, queued)
    record_verification(snapshot,'scheduled_queue_drained')
    print(json.dumps({'briefing': queued, 'delivery': result}))
    if not result['complete']:
        raise SystemExit('Market briefing not ready: no subscribers or delivery failure.')


if __name__ == '__main__':
    main()
