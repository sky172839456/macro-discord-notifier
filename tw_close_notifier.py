"""🧾｜收盤對帳單：每 5 分鐘那輪跑一次，07:00 後湊齊資料才發（規則見 tw_market）。

去重記在總經的 .state/notified.json（tw_close 欄），跟總經數據同一份快取與恢復檢查。
`--check`：只讀資料、印出會發的卡，不發送、不改紀錄。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

import tw_market
from sender_identity import sender_name

STATE_FILE = Path(os.getenv('STATE_FILE', '.state/notified.json'))


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {'sent': {}, 'digests': []}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')


def send(webhook: str, card: dict) -> None:
    payload = {'username': sender_name('tw_close'), 'embeds': [card], 'allowed_mentions': {'parse': []}}
    request = Request(webhook + ('&' if '?' in webhook else '?') + 'wait=true',
                      data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                      headers={'Content-Type': 'application/json', 'User-Agent': 'macro-discord-notifier/3.0'},
                      method='POST')
    with urlopen(request, timeout=30):
        pass


def main(argv: list[str]) -> int:
    now = datetime.now(timezone.utc)
    if '--check' in argv:
        tw = tw_market.taiex_close()
        card = tw_market.build_close_card(tw, tw_market.treasury_10y(tw['date']), now)
        print(json.dumps(card, ensure_ascii=False, indent=1))
        return 0
    webhook = os.environ['DISCORD_TW_CLOSE_WEBHOOK_URL']
    state = load_state()
    result = tw_market.check_close(state, now, lambda card: send(webhook, card), lambda: save_state(state))
    print('tw_close=' + result)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
