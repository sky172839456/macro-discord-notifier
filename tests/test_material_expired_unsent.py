"""2026-11-30 本人選「改成不算」：過了 24 小時送出窗口的私素材候選永遠不會送，
改標 expired（過期未送），不再算進待送、重試與巡檢警告。

實例：11/29 run 46224271332 的 pending_detail 定位到一則 TradingView Blog 候選，
queued、發布 38.5 小時、翻譯試 6 次沒完成，30 天清除前一直被算成待送。
"""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import material_inbox as inbox
import material_quality

from tests.test_material_same_milestone import CT, DE, stored

UTC = timezone.utc
NOW = datetime(2026, 11, 29, 4, 19, tzinfo=UTC)  # 11/29（日）12:19 台灣


def aged(row, hours, **extra):
    item = stored(row, **extra)
    item['published'] = (NOW-timedelta(hours=hours)).isoformat()
    item.setdefault('collected_at', (NOW-timedelta(hours=min(hours, 22.1))).isoformat())
    return item


def run_once(state, now=NOW, rows=()):
    send = Mock(side_effect=[str(i) for i in range(1, 9)])
    with patch.dict(os.environ, {'MATERIAL_INBOX_ENABLED': '1', 'DISCORD_MATERIAL_WEBHOOK_URL': 'test',
                                 'SLIM_NOTIFICATIONS': '1', 'NEWS_AUTO_RECOVERY': '1'}), \
         patch('material_quality.selection', return_value=None), \
         patch('content_contract.strict', return_value=False):
        inbox.run(list(rows), state, now, fetch=Mock(side_effect=OSError()), send=send, persist=Mock(), verify=Mock())
    return send


def box(*items):
    return {'material_inbox_v1': {'started_at': (NOW-timedelta(days=5)).isoformat(), 'items': list(items)}}


class ExpiredUnsentTests(unittest.TestCase):
    def test_stuck_queued_candidate_is_expired_and_no_longer_counted(self):
        stuck = aged(CT, 38.5, status='queued',
                     copy_retry={'attempts': 6, 'next_at': (NOW-timedelta(hours=1)).isoformat()},
                     render_audit={'issues': ['translation_pending', 'incomplete_selected_excerpt']})
        state = box(stuck)
        before = material_quality.inspect(state, NOW)
        self.assertEqual(before['metrics']['queued'], 1)
        self.assertTrue(any('素材待送超過60分鐘' in w for w in before['warnings']))
        self.assertTrue(any('退避重試' in w for w in before['warnings']))

        send = run_once(state)
        send.assert_not_called()
        self.assertEqual((stuck['status'], stuck['quality_hold_reason']), ('expired', 'outside_send_window'))
        self.assertEqual(stuck['expired_at'], NOW.isoformat())
        self.assertEqual(stuck['expired_from'], {'status': 'queued', 'reason': None})
        self.assertEqual(stuck['copy_retry']['attempts'], 6)  # 證據保留，只是不再重試

        after = material_quality.inspect(state, NOW)
        m = after['metrics']
        self.assertEqual((m['queued'], m['private_copy_retrying'], m['pending_detail']), (0, 0, []))
        self.assertEqual((m['expired_unsent'], m['expired24h']), (1, 1))
        for w in after['warnings']:
            self.assertNotIn('素材待送', w)
            self.assertNotIn('退避重試', w)
            self.assertNotIn('暫緩發送', w)

    def test_held_render_failure_past_the_window_also_stops_warning(self):
        held = aged(CT, 30, status='quality_hold', quality_hold_reason='render_quality',
                    copy_retry={'attempts': 4, 'next_at': (NOW+timedelta(minutes=30)).isoformat()})
        state = box(held)
        self.assertTrue(any('暫緩發送' in w for w in material_quality.inspect(state, NOW)['warnings']))
        run_once(state)
        self.assertEqual(held['status'], 'expired')
        self.assertEqual(held['expired_from'], {'status': 'quality_hold', 'reason': 'render_quality'})
        self.assertFalse(any('暫緩發送' in w for w in material_quality.inspect(state, NOW)['warnings']))

    def test_old_low_value_holds_expire_without_losing_their_reason(self):
        # 11/29 20:04 log：收件匣有 479 筆暫留，多數是早就超過窗口的低價值候選。
        lows = [aged(CT, 24+h, status='quality_hold', quality_hold_reason='insufficient_shareable_detail') for h in (1, 100, 600)]
        state = box(*lows)
        run_once(state)
        self.assertEqual({r['status'] for r in lows}, {'expired'})
        self.assertEqual({r['expired_from']['reason'] for r in lows}, {'insufficient_shareable_detail'})
        self.assertEqual(material_quality.inspect(state, NOW)['metrics']['expired_unsent'], 3)

    def test_candidate_inside_the_window_is_still_sent(self):
        fresh = aged(CT, 23, status='queued', collected_at=(NOW-timedelta(minutes=5)).isoformat())
        state = box(fresh)
        send = run_once(state)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(fresh['status'], 'notified')
        self.assertNotIn('expired_at', fresh)

    def test_expired_is_final_and_its_timestamp_is_not_rewritten(self):
        stuck = aged(CT, 38.5, status='queued')
        state = box(stuck)
        run_once(state)
        later = NOW+timedelta(hours=3)
        send = run_once(state, now=later)
        send.assert_not_called()
        self.assertEqual((stuck['status'], stuck['expired_at']), ('expired', NOW.isoformat()))
        self.assertEqual(material_quality.inspect(state, later)['metrics']['expired24h'], 1)
        self.assertEqual(material_quality.inspect(state, NOW+timedelta(hours=25))['metrics']['expired24h'], 0)

    def test_source_redating_the_same_article_reopens_it(self):
        stuck = aged(CT, 38.5, status='queued')
        state = box(stuck)
        run_once(state)
        redated = dict(CT, published=NOW+timedelta(hours=1))
        send = run_once(state, now=NOW+timedelta(hours=2), rows=[redated])
        self.assertEqual(send.call_count, 1)
        self.assertEqual(stuck['status'], 'notified')
        self.assertNotIn('expired_at', stuck)
        self.assertNotIn('expired_from', stuck)

    def test_sent_and_unknown_items_are_never_touched(self):
        done = aged(CT, 40, status='notified', notified_at=(NOW-timedelta(hours=39)).isoformat())
        unknown = aged(DE, 40, status='delivery_unknown')
        state = box(done, unknown)
        run_once(state)
        self.assertEqual((done['status'], unknown['status']), ('notified', 'delivery_unknown'))
        self.assertNotIn('expired_at', done)
        self.assertNotIn('expired_at', unknown)
        self.assertEqual(material_quality.inspect(state, NOW)['metrics']['unknown'], 1)

    def test_expired_candidate_does_not_absorb_a_later_report_of_the_same_milestone(self):
        # 沒送出的候選不能讓同一里程碑之後的報導被當成重複。
        expired = aged(CT, 30, status='expired', quality_hold_reason='outside_send_window')
        queued = aged(CT, 30, status='queued')
        plain = dict(DE, summary='Binance has restored all withdrawals after October’s hack.',
                     published=NOW-timedelta(hours=1))
        with patch.dict(os.environ, {'SLIM_NOTIFICATIONS': '1', 'NEWS_AUTO_RECOVERY': '1', 'CONTENT_PREFLIGHT_STRICT': '1'}):
            self.assertIsNotNone(inbox.same_milestone(plain, [queued]))
            self.assertIsNone(inbox.same_milestone(plain, [expired]))


if __name__ == '__main__':
    unittest.main()
