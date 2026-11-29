"""Private material cards, 2026-11-29 review: one Binance milestone, three cards;
a dropped scope limit; bStocks generic first point; unlocatable held candidate.

Titles and RSS descriptions below are the real 2026-11-26/27 Cointelegraph, CoinDesk
and Decrypt feed entries and the official Binance notice body (read 2026-11-29).
"""
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import material_inbox as inbox
import material_quality
from material_source_copy import excerpt_parts, scope_caveat

UTC = timezone.utc
CT = {'title': 'Binance completes withdrawal recovery four weeks after $6.3B hack',
      'summary': 'The announcement concludes a phased withdrawal recovery that began on Nov. 1, when Binance restored '
                 'Bitcoin withdrawals following the record crypto theft.',
      'url': 'https://cointelegraph.com/news/binance-completes-withdrawal-recovery-four-weeks-after-63b-hack',
      'source': 'Cointelegraph', 'official': False, 'published': datetime(2026, 11, 26, 21, 33, 47, tzinfo=UTC)}
CD = {'title': 'Binance says customer withdrawals are fully restored, four weeks after the $6.3 billion hack',
      'summary': 'Binance says it has fully lifted withdrawal suspensions imposed after October’s $6.3 billion hack, '
                 'though a small number of networks remain paused for unrelated maintenance.',
      'url': 'https://www.coindesk.com/markets/2026/11/27/binance-says-its-withdrawal-suspension-is-over-four-weeks-after-a-usd6-3-billion-hack',
      'source': 'CoinDesk', 'official': False, 'published': datetime(2026, 11, 27, 4, 45, 47, tzinfo=UTC)}
DE = {'title': 'Binance Fully Lifts Withdrawal Suspension Four Weeks After $6.4B Hack',
      'summary': 'Binance has restored all withdrawals after October’s hack, as the U.S. says it has helped freeze, '
                 'seize or return $2.9 billion of the funds.',
      'url': 'https://decrypt.co/384121/binance-fully-lifts-withdrawal-suspension-four-weeks-after-6-4b-hack',
      'source': 'Decrypt', 'official': False, 'published': datetime(2026, 11, 27, 13, 24, 17, tzinfo=UTC)}
# Fixture for the 11/23 (Mon) DOJ report the inbox had already collected. The summary
# is Decrypt's own sentence about that Monday action; the headline is a fixture.
DOJ = {'title': 'US files forfeiture action for $1.1 billion USDC stolen in Binance hack',
       'summary': 'On Monday, the U.S. Justice Department filed a civil forfeiture action for more than $1.1 billion in '
                  'USDC stolen in the hack, and said the U.S. has helped freeze, seize or return more than $2.9 billion '
                  'in crypto since the attack.',
       'url': 'https://example.com/doj-forfeiture-binance-hack', 'source': 'CoinDesk', 'official': False,
       'published': datetime(2026, 11, 23, 20, 0, tzinfo=UTC)}
OFFICIAL_BODY = ('Fellow Binancians, Our withdrawal recovery work is completed and the withdrawal suspension from the '
                 'October security incident has been fully lifted. Thank you for your patience and understanding while '
                 'we worked to safely restore all services. Withdrawals for a small number of networks are temporarily '
                 'paused while they undergo maintenance or planned upgrades. This affects a very small percentage of '
                 'regular traffic. This is separate from our completed recovery work, and is part of our standard practice '
                 'of pausing withdrawals for a network when external conditions require it. A few things to keep in mind: '
                 'Network status. Occasional delays can originate on the network.')
BSTOCKS_BODY = ('This is a general announcement. Products and services referred to here may not be available in your region. '
                'Terms and conditions apply. Fellow Binancians, To expand the list of trading choices offered on Binance Spot '
                'and enhance users’ trading experience, Binance Exchange will open trading and Rebalancing Bots services for the '
                'bStocks iShares Future AI & Tech ETF (ARTYB), Freedom Holding Corp (FRHCB), iShares Bitcoin Trust (IBITB), '
                'iShares Expanded Tech-Software Sector ETF (IGVB), and iShares Semiconductor ETF (SOXXB) trading pairs according '
                'to the following schedule: Trading pairs: ARTYB/USDT, FRHCB/USDT, IBITB/USDT, IGVB/USDT and SOXXB/USDT at '
                '2026-11-25 12:00 (UTC) Rebalancing Bots: Will be enabled within 24 hours of it being listed on Spot In addition, '
                'users will be able to start trading bStocks against BTC, USDT, and any other tokens on Binance Convert at zero '
                'fees within one hour of bStocks being listed on Binance Spot. Furthermore, Binance is excited to announce that '
                'the Zero Maker Fee Promotion for all bStocks trading pairs has been extended until 2026-12-31 23:59 (UTC) . '
                'Conversion is 1:1 between each underlying stock and its bStocks, with zero conversion fees.')


def stored(row, status='notified', **extra):
    return dict(row, published=row['published'].isoformat(), status=status, material_topic='security',
                material_key=inbox.key(row), **extra)


class SameMilestoneTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'SLIM_NOTIFICATIONS': '1', 'NEWS_AUTO_RECOVERY': '1', 'CONTENT_PREFLIGHT_STRICT': '1'})
        env.start(); self.addCleanup(env.stop)

    def test_shared_news_dedupe_alone_kept_all_three_reports_apart(self):
        for a, b in ((CT, CD), (CT, DE), (CD, DE)):
            self.assertFalse(inbox.equivalent(a, b))

    def test_headline_families_and_actor(self):
        for row in (CT, CD, DE):
            self.assertEqual(inbox.action_families(row['title']), {'service_restored'})
        self.assertEqual(inbox.action_families('Service Recovery Update: Withdrawals Recovery Work Complete (2026-11-26)'), {'service_restored'})
        self.assertEqual(inbox.action_families('Binance confirms new hack and pauses withdrawals'), {'service_halted'})
        self.assertEqual(inbox.action_families('US seizes $1.1 billion of stolen funds from Binance hack'), {'funds_recovered'})

    def test_decrypt_repeat_is_merged_when_its_figures_were_already_collected(self):
        items = [stored(DOJ), stored(CT), stored(CD)]
        self.assertIs(inbox.same_milestone(DE, items), items[1])

    def test_coindesk_scope_limit_is_new_information_not_a_repeat(self):
        self.assertIsNone(inbox.same_milestone(CD, [stored(CT)]))

    def test_plain_repeat_merges_and_rounded_hack_size_is_not_a_new_fact(self):
        plain = dict(DE, summary='Binance has restored all withdrawals after October’s hack.')
        self.assertIsNotNone(inbox.same_milestone(plain, [stored(CT)]))
        self.assertIsNotNone(inbox.same_milestone(dict(CD, summary=''), [stored(CT)]))

    def test_uncollected_amount_keeps_the_report(self):
        # Without the Monday report in the inbox, $2.9 billion is new to the reader.
        self.assertIsNone(inbox.same_milestone(DE, [stored(CT), stored(CD)]))

    def test_genuine_new_facts_and_other_milestones_are_not_merged(self):
        items = [stored(DOJ), stored(CT), stored(CD)]
        cases = (
            dict(DE, summary='Binance says it will reimburse $40 million in network fees to affected users.'),
            dict(DE, title='Binance resumes Solana and Tron withdrawals after $6.4B hack', summary=''),
            dict(DE, title='Binance pauses withdrawals again four weeks after $6.4B hack', summary=''),
            dict(DE, title='Binance recovers $1.5 billion of stolen funds four weeks after $6.4B hack', summary=''),
            dict(DE, title='Bybit fully restores withdrawals four weeks after $6.4B hack', summary=''),
            dict(DE, summary='Losses from the hack were revised to $7.1 billion, Binance said.'),
            dict(DE, published=CT['published']+timedelta(days=3)),
        )
        for case in cases:
            with self.subTest(title=case['title'], summary=case['summary']):
                self.assertIsNone(inbox.same_milestone(case, items))

    def test_parked_low_value_item_does_not_suppress_a_report(self):
        held = stored(CT, status='quality_hold', quality_hold_reason='insufficient_shareable_detail')
        self.assertIsNone(inbox.same_milestone(dict(DE, summary=''), [held]))

    def test_same_official_article_id_matches_without_actor_words(self):
        official = {'title': 'Service Recovery Update: Withdrawals Recovery Work Complete (2026-11-26)', 'summary': OFFICIAL_BODY,
                    'url': 'https://www.binance.com/en/support/announcement/95c463396a034f1ab3994814225e6d69',
                    'source': 'Binance News', 'official': True, 'published': datetime(2026, 11, 26, 18, 30, 8, tzinfo=UTC)}
        media = dict(CD, title='Exchange update', summary='Details: https://www.binance.com/en/support/announcement/detail/95c463396a034f1ab3994814225e6d69')
        self.assertEqual(inbox.official_ids(media), {'95c463396a034f1ab3994814225e6d69'})
        self.assertIs(inbox.same_milestone(media, [o := stored(official)]), o)

    def test_run_posts_ct_and_coindesk_once_each_and_merges_decrypt(self):
        now = datetime(2026, 11, 27, 13, 40, tzinfo=UTC)
        state = {'seen': {'member': 'keep'}, 'material_inbox_v1': {'started_at': (now-timedelta(days=5)).isoformat(),
                 'items': [stored(DOJ)]}}
        send = Mock(side_effect=['1', '2', '3'])
        with patch.dict(os.environ, {'MATERIAL_INBOX_ENABLED': '1', 'DISCORD_MATERIAL_WEBHOOK_URL': 'test'}), \
             patch('material_quality.selection', return_value=None), \
             patch('content_contract.strict', return_value=False):
            for rows in ([CT], [CD], [DE]):
                inbox.run(rows, state, now, fetch=Mock(side_effect=OSError()), send=send, persist=Mock(), verify=Mock())
        items = state['material_inbox_v1']['items']
        self.assertEqual(send.call_count, 2)
        self.assertEqual([r['source'] for r in items], ['CoinDesk', 'Cointelegraph', 'CoinDesk'])
        self.assertIn({'source': 'Decrypt', 'url': DE['url']}, items[1].get('related_sources', []))
        audit = state['material_inbox_v1']['selection_audit']['decisions']
        self.assertEqual(audit[0].get('match'), 'same_milestone')
        self.assertEqual(state['seen'], {'member': 'keep'})


class ScopeLimitTests(unittest.TestCase):
    def test_official_notice_keeps_paused_networks_with_the_recovery_claim(self):
        row = {'title': 'Service Recovery Update: Withdrawals Recovery Work Complete (2026-11-26)', 'summary': OFFICIAL_BODY}
        for strict in ('1', '0'):
            with self.subTest(strict=strict), patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': strict}):
                parts = excerpt_parts(row)
                self.assertIn('has been fully lifted', parts[0])
                self.assertTrue(parts[1].startswith('Withdrawals for a small number of networks are temporarily paused'))
                self.assertEqual(scope_caveat(row), '')

    def test_inline_though_clause_stays_and_needs_no_caveat(self):
        with patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': '1'}):
            self.assertEqual(excerpt_parts(CD), [CD['summary']])
            self.assertEqual(scope_caveat(CD), '')

    def test_unqualified_full_recovery_teaser_gets_a_check_note(self):
        for row in (DE, CT):
            with self.subTest(source=row['source']), patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': '1'}):
                card = inbox.card(dict(row, material_topic='security'), datetime(2026, 11, 27, 14, 20, tzinfo=UTC))
                status = next(f['value'] for f in card['fields'] if f['name'] == '🔎 查證狀態')
                self.assertIn('不寫成全部無例外開放', status)

    def test_ordinary_claims_and_claims_with_limits_get_no_note(self):
        with patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': '1'}):
            for row in ({'title': 'Binance partners with Mastercard to launch crypto payments', 'summary': 'The companies announced the partnership.'},
                        {'title': 'Binance confirms new hack and pauses withdrawals', 'summary': 'Withdrawals are paused while the exchange investigates.'},
                        {'title': 'Kraken restores all services except margin trading', 'summary': ''},
                        {'title': 'Binance Extends Zero Maker Fee Promotion', 'summary': BSTOCKS_BODY}):
                with self.subTest(title=row['title']):
                    self.assertEqual(scope_caveat(row), '')

    def test_unrelated_later_limit_is_not_pulled_far_from_the_claim(self):
        text = ('Binance has fully restored withdrawals. The hack was the largest on record. Analysts expect volumes to rise. '
                'Users were asked to update apps. Prices moved little. Some tokens remain suspended on another exchange.')
        with patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': '1'}):
            self.assertEqual(excerpt_parts({'summary': text}), ['Binance has fully restored withdrawals.', 'The hack was the largest on record.'])


class BStocksBoilerplateTests(unittest.TestCase):
    def test_terms_line_is_not_the_first_point(self):
        row = {'title': 'Binance Exchange Adds New bStocks Trading Pairs on Binance Spot/Convert and Extends Zero Maker Fee Promotion - 2026-11-25',
               'summary': BSTOCKS_BODY, 'source': 'Binance Listings', 'official': True}
        with patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': '1'}):
            parts = excerpt_parts(row)
        self.assertNotIn('Terms and conditions apply.', parts)
        self.assertTrue(parts[0].startswith('Furthermore, Binance is excited to announce that the Zero Maker Fee Promotion'))

    def test_terms_words_inside_an_event_sentence_are_kept(self):
        text = 'Terms and conditions apply to the new 12/31 zero maker fee period for bStocks pairs.'
        with patch.dict(os.environ, {'CONTENT_PREFLIGHT_STRICT': '1'}):
            self.assertEqual(excerpt_parts({'summary': 'Terms and conditions apply. '+text}), [text])


class HeldCandidateDiagnosticTests(unittest.TestCase):
    def test_queued_outside_window_and_retrying_items_are_locatable_without_content(self):
        now = datetime(2026, 11, 28, 21, 54, tzinfo=UTC)
        aged = stored(CT, status='queued', collected_at=(now-timedelta(hours=30)).isoformat(),
                      copy_retry={'attempts': 6, 'next_at': (now-timedelta(hours=2)).isoformat()},
                      render_audit={'issues': ['segment_translation_invalid']})
        aged['published'] = (now-timedelta(hours=31)).isoformat()
        backoff = stored(CD, status='quality_hold', quality_hold_reason='copy_retry_backoff',
                         copy_retry={'attempts': 1, 'next_at': (now+timedelta(minutes=15)).isoformat()})
        backoff['published'] = (now-timedelta(hours=1)).isoformat()
        state = {'material_inbox_v1': {'items': [aged, backoff, stored(DE)]}}
        audit = material_quality.inspect(state, now)
        detail = audit['metrics']['pending_detail']
        self.assertEqual([d['stage'] for d in detail], ['outside_send_window', 'retry_backoff'])
        self.assertEqual(detail[0]['key'], aged['material_key'][:12])
        self.assertEqual(detail[0]['issues'], ['segment_translation_invalid'])
        self.assertEqual((detail[0]['attempts'], detail[0]['published_age_h']), (6, 31.0))
        self.assertEqual(detail[1]['reason'], 'copy_retry_backoff')
        text = json.dumps(audit, ensure_ascii=True)
        for secret_or_copy in (CT['url'], CT['title'], CD['summary'][:30], 'webhook'):
            self.assertNotIn(secret_or_copy, text)
        self.assertEqual(len(detail[0]['url_sha']), 12)


if __name__ == '__main__':
    unittest.main()
