"""Source-scoped terminology repairs, shared by cached and newly rendered copy."""
from __future__ import annotations

import re
import hashlib
from decimal import Decimal


def repair_translation(source, translated):
    # Product-only release titles are not prose: retain the actual name/version.
    version = re.fullmatch(r'Claude Code\s+(v\d+\.\d+\.\d+(?:[-.][A-Za-z0-9]+)*)',source.strip())
    if version:
        translated_versions = re.findall(r'v\d+\.\d+\.\d+(?:[-.][A-Za-z0-9]+)*',translated)
        if translated_versions != [version[1]]:
            raise ValueError('release version identity changed or missing')
        translated = 'Claude Code 版本更新 '+version[1]
    elif re.search(r'\bClaude Code\b',source):
        translated = re.sub(r'Claude\s*(?:代碼|代码|程式碼)', 'Claude Code', translated)
    if re.search(r'\bClaude Fable\b',source) and re.search(r'claude-fable-|\bmodel\b',source,re.I):
        translated = re.sub(r'克勞德\s*寓言|Claude\s*寓言','Claude Fable',translated)
        translated = translated.replace('默認寓言模型','預設 Fable 模型').replace('預設寓言模型','預設 Fable 模型')
    if re.search(r'\bclaude remote-control\b',source,re.I):
        translated = re.sub(r'claude\s*(?:遙控器|遥控器|遠端控制|远程控制)', 'claude remote-control', translated,flags=re.I)
    if re.match(r'^Added --settings\s+〈file〉 to claude remote-control,',source):
        if re.search(r'--settings\s*〈[^〉]+〉.{0,8}claude remote-control',translated,re.I):
            translated = re.sub(r'^.*?claude remote-control\s*[，,]?',
                'claude remote-control 新增 --settings〈file〉參數，',translated,count=1,flags=re.I)
    # v2.1.328 "interactive sessions with no permission mode start in it": no mode
    # was specified, and "it" is the auto mode added in the same line. Never a
    # named "no-permission" or approval-free mode (2026-11-20 review).
    if re.search(r'\bwith no permission mode\b', source, re.I):
        if re.search(r'(?:以|在|於|進入)(?:無|沒有|不具|免)(?:任何)?(?:權限|許可)模式(?:中|下)?(?:啟動|開始|執行)', translated):
            raise ValueError('sessions placed in an invented no-permission mode')
        translated = re.sub(r'(?:沒有|無|不具)(?:任何)?(?:權限|許可)模式', '未指定權限模式', translated)
        if re.search(r'\bauto mode\b.{0,300}?\bwith no permission mode starts? in it\b', source, re.I):
            translated = re.sub(r'(?:在其中|於其中|從其中|在它之中|在它裡面|從它|以它|用它|在此模式中|在該模式中|以此模式|以該模式|進入此模式|進入該模式)(?=啟動|開始|執行)',
                                '以自動模式', translated)
            clause = next((s for s in re.split(r'[；;。]', translated) if '未指定權限模式' in s), '')
            if not re.search(r'自動模式|auto mode', clause, re.I):
                raise ValueError('permission mode pronoun antecedent missing')
        if not re.search(r'未(?:指定|設定)(?:任何)?權限模式', translated):
            raise ValueError('unspecified permission mode not preserved')
        if (re.search(r'免(?:審核|核准|批准|許可)|無需(?:審核|核准|批准|許可)|不需(?:要)?(?:審核|核准|批准|許可)|任意權限', translated)
                and not re.search(r'\b(?:without (?:approval|asking|prompts?)|skip\w* (?:permission|approval)|bypass\w*)\b', source, re.I)):
            raise ValueError('auto mode described as approval-free')
    quantity = re.search(r'(?<![\w$])([\d,]+(?:\.\d+)?)\s+NEAR\b',source)
    if quantity:
        translated = re.sub(re.escape(quantity[1])+r'\s*(?:附近|接近)',quantity[1]+'枚 NEAR',translated)
        from notification_quality import numeric_values
        if numeric_values(quantity[1]) & numeric_values(translated) and not re.search(r'\bNEAR\b',translated):
            raise ValueError('NEAR token denomination missing')
    if re.search(r'\bpre-hack balances?\b',source,re.I):
        translated = translated.replace('預先破解餘額','遭駭前的餘額').replace('破解前的餘額','遭駭前的餘額')
    if source.strip() == 'Binance Hack Launderers Mint Elon Musk and Animal Meme Coins to Move Stolen Crypto':
        translated = '幣安失竊資金洗錢者鑄造Elon Musk與動物主題迷因幣，轉移被盜加密資產'
    if (re.search(r'\bmidterms?\b', source, re.I)
            and re.search(r'\b(?:elections?|democratic|democrats?|republicans?|congress|senate|agencies|regulators?)\b', source, re.I)
            and not re.search(r'\b(?:exams?|semester|school|college)\b', source, re.I)):
        translated = translated.replace('中期考試', '期中選舉').replace('期中考試', '期中選舉')
        if re.search(r'\bmidterm wins\b', source, re.I):
            translated = translated.replace('中期勝利', '期中選舉勝選')
    if re.search(r'\b1inch\b', source, re.I):
        translated = translated.replace('1 英寸', '1inch').replace('1英寸', '1inch')
    if (re.search(r'\bBitcoin consolidated\b', source, re.I)
            and re.search(r'\b(?:price|market|volatility|trading|stock.market)\b', source, re.I)):
        for old in ('Bitcoin 得到了整合', 'Bitcoin得到了整合', '比特幣得到了整合', '比特幣進行整合'):
            translated = translated.replace(old, '比特幣呈現盤整')
    if re.search(r'\bshort covering\b', source, re.I):
        translated = translated.replace('空頭補償', '空頭回補')
    if (re.search(r'\bcold storage\b', source, re.I)
            and re.search(r'\b(?:wallets?|crypto|assets|Gate)\b', source, re.I)):
        translated = translated.replace('冷藏庫', '冷錢包儲存')
    # 已核對的 CFTC／CME 原文：perps 是永續合約，may 與未證明均須保留。
    from news_streak_guard import TITLE, COPY
    if source.strip() == TITLE:
        translated = COPY
    normalized = re.sub(r'\s+', ' ', source.replace('’', "'").replace('‘', "'").strip()).casefold()
    cftc_title = ('U.S. CFTC rebuffs CME legal stance in consequential fight '
                  'over perpetual futures')
    cftc_summary = ("The future of perps in the U.S. may be at stake as the CFTC argues "
                    "that CME hasn't shown the new policy is hurting it after the "
                    "agency OK'd its first bitcoin perp.")
    if normalized == cftc_title.casefold():
        translated = '在關鍵永續期貨爭議中，美國 CFTC 反駁 CME 的法律立場'
    elif normalized == cftc_summary.casefold():
        translated = ('美國永續合約的未來可能受到影響；CFTC 主張，該機關核准首個比特幣永續合約後，'
                      'CME 並未證明新政策對其造成損害。')
    # 軟體發布與IPO撤回的狹義語境；不改寫一般cut/pull/release。
    if re.search(r'\bbackport fixes\b.*\bcut releases immediately\b', source, re.I):
        translated = translated.replace('立即刪除版本', '立即發布修正版').replace('刪除版本', '發布修正版')
        translated = translated.replace('回溯修復', '回溯套用修補')
    if re.search(r'\bSolidigm pulls IPO\b|\bpulled IPOs\b', source, re.I):
        translated = translated.replace('拉動 IPO', '撤回 IPO').replace('拉動IPO', '撤回IPO')
        translated = translated.replace('IPO 拉動', 'IPO 撤回').replace('IPO拉動', 'IPO撤回')
    if re.search(r'\bAI buildout\b', source, re.I):
        translated = translated.replace('AI 的構建', 'AI 基建擴張').replace('AI的構建', 'AI基建擴張')
    if re.search(r'\bneoclouds\b', source, re.I):
        translated = translated.replace('新雲', '新興雲端服務商')
    if re.search(r'\bSpaceX\b', source, re.I) and re.search(r'\bTesla\b', source, re.I) and re.search(r'\belection stakes\b', source, re.I):
        translated = translated.replace('選舉權益', '選舉利害關係')
    if re.search(r'\bBitcoin circles\b.*\bETF cost basis\b', source, re.I):
        translated = translated.replace('Bitcoin圈為', '比特幣徘徊在').replace('Bitcoin 圈為', '比特幣徘徊在')
        translated = translated.replace('成本基礎', '成本基準')
    if re.search(r'\bBitcoin\b', source, re.I) and re.search(r'\bextended (?:its )?daily losses to\b', source, re.I):
        translated = translated.replace('每日損失延長至', '單日跌幅擴大至').replace('延長每日損失至', '單日跌幅擴大至')
    if re.search(r'\bSolana\b.*\bAlpenglow\b', source, re.I):
        translated = translated.replace('阿爾卑斯光', 'Alpenglow').replace('索拉娜', 'Solana')
        if normalized == "solana alpenglow goes live in 'most ambitious' upgrade since ethereum's merge":
            translated = translated.replace('將進行', '已完成').replace('將上線', '已上線')

    # 既有CNBC／Decrypt RSS已核對來源指紋；不套用到改數字、否認或新增進展。
    source_scoped = {
        '203a115ab2df8413b6fa2fd85cc18db819aaaec895419e5d27562f17b1bd872e':
            '標普因現金流與資本支出疑慮，下調 Meta 展望',
        'aeb52716f0fb1dafd9750efb47c8ee0eed785e3092dd512b57888143e8039cdf':
            '幣安創紀錄駭客事件後，比特幣 ETF 投資人撤資',
        'b65deb183f656b8eddf0b4e3c665655315472cec3fbaccf4bc23073f6e82ac91':
            '比特幣 ETF 週五流出6.432億美元，這是幣安64億美元駭客事件後首個完整交易日；十月合計淨流出約5.16億美元。',
    }
    translated = source_scoped.get(hashlib.sha256(normalized.encode('utf-8')).hexdigest(), translated)

    # 已核對的完整來源定稿；日期、語氣、角色及資格一變，不套固定譯文。
    exact_copy = {
        "America's newest small business owners with no employees are off to a hot start in AI era":
            'AI時代，不僱員工的新一批美國小企業主起步熱絡',
        'Democrat shaping AI policy bought chip stocks despite backing congressional trading ban':
            '參與制定AI政策的民主黨議員，雖支持國會交易禁令，仍買進晶片股',

        'Meta chief strategy officer Dave Wehner leaves to join AI infrastructure startup Fireworks as CFO':
            'Meta 策略長 Dave Wehner 離職，轉任 AI 基礎設施新創 Fireworks 財務長',
        'AI is speeding up recruitment — and putting agency fees under pressure':
            'AI 加快招募流程，招募服務費也面臨壓力',
        'Why a new report on Anthropic automating AI development is alarming researchers':
            '為何一份關於 Anthropic 自動化 AI 開發的新報告，讓研究者感到憂心',
        "AI broke the cybersecurity world. What's next?":
            'AI 打亂了資安領域，接下來會如何發展？',
        "NYT Cooking's AI assistant saved my weeknight chicken, but almost ruined my cake":
            '《紐約時報》Cooking 的 AI 助手幫我搞定平日晚餐雞肉，卻差點毀了蛋糕',
        'AI Chip Stocks Bounce After Global Rout—But Is the Bubble Starting to Burst?':
            'AI 晶片股在全球市場重挫後反彈，但泡沫開始破裂了嗎？',
        '1inch lawyer sees agencies driving US crypto regulation as midterms unfold':
            '期中選舉進行之際，1inch律師認為監管機關將主導美國加密規則制定',
        "Bitcoin Shrugs Off Midterms as Experts Say Democratic Sweep Was 'Priced In'":
            '比特幣淡化期中選舉影響；專家稱民主黨全面勝選已反映於價格',
        'Gate CEO says crypto exchanges must prove they can survive a hack like Binance’s':
            'Gate執行長：加密交易所應證明能承受類似幣安的駭客攻擊',
        'Binance hack is ‘cyber war,’ TRM Labs executive says':
            'TRM Labs高管稱幣安駭侵事件是「網路戰」',
        'Mercado Bitcoin Said Its Hack Was Contained, But Blockchain Data Tells a Different Story':
            'Mercado Bitcoin稱駭侵事件已受控制，但鏈上數據顯示不同情況',
        'Fresh forensic analysis traces $48.6 million across 11 blockchains and finds thousands of customer deposit addresses drained hours after the Brazilian exchange said it had stopped the breach on Monday.':
            '最新鏈上鑑識追蹤了跨11條區塊鏈的4860萬美元資金，發現巴西交易所稱週一已控制入侵後數小時，仍有數千個客戶入金地址的資金遭轉走。',
        'Nothing teases a screen-free AI device ahead of launch next month':
            'Nothing 預告無螢幕 AI 裝置，預計下月推出',
        'Canton Coin Gets SEC Nod as Wall Street Tokenization Heats Up':
            'Canton Coin 獲 SEC 點頭，華爾街代幣化發展升溫',
        'Crypto Docs Host GitBook Hit by AI Agent Security Breach, Urges Users to Rotate Keys': '加密專案文件託管平台 GitBook 遭 AI 代理相關資安入侵，敦促使用者更換金鑰',
        'CFTC clears stock perpetual futures for trading on US exchanges': 'CFTC 核准股票永續期貨在美國交易所交易',
        "Canada's Draft Stablecoin Rules Cap Redemption Fees at 1% and Ban Yield":
            '加拿大穩定幣規則草案：贖回費上限1%，禁止支付持幣利息',
        'Bitcoin Dips Below $80,000 Ahead of Fed Decision, Midterms':
            '聯準會決策與期中選舉前，比特幣跌破8萬美元',
        'Bitcoin Wallet Maker Keystone Pulls Devices as Stolen Key Opens Door to Fakes':
            'Keystone 撤回比特幣錢包設備，遭竊金鑰帶來偽造風險',
        "Wall Street's Fast Money Fled Bitcoin ETFs, Sovereign Funds Stepped In":
            '華爾街短線資金撤出比特幣 ETF，主權基金進場',
        ('Bithumb hacked through employee system as South Korean financial firms face cyberattacks'):
            '韓國金融業面臨網路攻擊，Bithumb 遭駭，入侵途徑為員工系統',
        'Qubic restarts blockchain, opens recovery claims after $1.4M hack':
            'Qubic 在140萬美元駭客攻擊後重啟區塊鏈，開放資產追回申請',
        'Crypto rises with Asian tech stocks, zcash extends gain after setting upgrade date':
            '加密資產隨亞洲科技股上漲，Zcash 確定升級日期後延續漲勢',
        'Housing is flashing warning signs just as the Fed weighs more interest rate hikes':
            '聯準會考慮進一步升息之際，房市浮現警訊',
        ('Lloyds drew the most complaints despite having no published policy restricting crypto '
         'transfers, according to a Stand With Crypto report.'):
            '根據 Stand With Crypto 報告，Lloyds 收到的投訴最多，儘管該行未公布限制加密資產轉帳的政策。',
        'Bitcoin is rejected at $83K as US bond yields reverse higher with equities':
            '比特幣在8.3萬美元受阻，美國公債殖利率轉升、股市走高',
        "Market participants weigh in on SEC's proposed crypto regulations":
            '市場參與者就 SEC 擬議的加密資產規則發表意見',
        ("The financial agency is scheduled to close public comments on its "
         "'Regulation Crypto Assets' proposed in August."):
            '該監管機關預定結束對八月提出的《Regulation Crypto Assets》提案公開徵詢意見。',
        ("Nine other crypto platforms voluntarily restricted app access in Kazakhstan, "
         "prompting the regulator to withdraw its claims against them."):
            '另外九個加密平台已自願限制在哈薩克的應用程式存取，因此監管機關撤回對這些平台的相關法律請求。',
    }
    for original, copy in exact_copy.items():
        if normalized == original.casefold():
            translated = copy
            break
    # 被駭方不能變成入侵者；僅保護明確的Bithumb員工系統入侵途徑語句。
    # 新增條件或不同事件不套固定譯文，讓既有資格／數字檢查繼續判斷。
    if re.match(r'^\s*Bithumb\s+(?:(?:was|is|has been)\s+)?hacked\s+through\s+(?:an?\s+)?(?:employee|staff)\s+systems?\b', source, re.I):
        if re.search(r'Bithumb\s*(?:(?:已|成功)\s*)?(?:駭入|駭進|入侵)', translated, re.I):
            raise ValueError('translation reversed breach victim and attacker')
    # 稅務提案不得混成商品出口稅，也不把研議中的提案寫成已生效。
    if re.fullmatch(r'France advances stablecoin tax, eyes self-custodial wallets and exit tax proposals[.!]?', source.strip(), re.I):
        translated = '法國推進穩定幣稅制，研議自託管錢包與離境稅提案'
    if re.search(r'\bexit tax(?:es)?\b', source, re.I) and '出口稅' in translated:
        if re.search(r'\bexport tax(?:es)?\b', source, re.I):
            raise ValueError('mixed exit and export tax meanings require another translation')
        translated = translated.replace('出口稅', '離境稅')
    if re.search(r'\bself-custodial wallets?\b', source, re.I):
        translated = translated.replace('自我保管錢包', '自託管錢包')
    if re.search(r'\bcertain stablecoin swaps\b', source, re.I) and not re.search(r'\bswap contracts?\b', source, re.I):
        translated = translated.replace('穩定幣掉期', '穩定幣兌換')

    # DeFi 策略管理者與美術館策展人不同；混合語境不做全域取代。
    if (re.search(r'\bcurators?(?:-managed)?\b', source, re.I)
            and re.search(r'\b(?:lending strategies|defi vaults?|crypto vaults?)\b', source, re.I)
            and '策展人' in translated):
        if re.search(r'\b(?:museum|exhibition|art gallery)\b', source, re.I):
            raise ValueError('mixed curator meanings require another translation')
        translated = translated.replace('策展人', '策略管理人')
    if re.search(r'\bcrypto vault deposits\b', source, re.I):
        translated = translated.replace('加密保管庫', '加密資產金庫')

    # USD1 是幣種名稱；僅在原文明確連結發行方與此幣時補回專名。
    if re.search(r'\bWorld Liberty(?: Financial)?[’\']s USD1 stablecoin\b', source, re.I) and not re.search(r'\bUSD1\b', translated):
        translated, restored = re.subn(
            r'(World\s+Liberty(?:\s+Financial)?\s*的?\s*)(?:美元|美金)穩定幣',
            r'\1USD1 穩定幣', translated, flags=re.I)
        if not restored:
            raise ValueError('USD1 stablecoin identity not preserved')

    # 完整原標題已明確提供主體、停鏈、被盜錢包數及弱種子語境。
    # 僅處理這種完整句型，不能將預計／否認停鏈或凍結資金改成停鏈。
    wallet_incident = re.fullmatch(
        r'([A-Za-z][A-Za-z0-9-]{1,30}) freezes chain after attacker drains '
        r'(\d+(?:\.\d+)?K) wallets with weak seeds[.!]?', source.strip(), re.I)
    if wallet_incident:
        subject, count = wallet_incident.groups()
        wallets = Decimal(count[:-1]) * 1000
        if wallets != wallets.to_integral_value():
            raise ValueError('wallet count must be a whole number')
        translated = (f'{subject} 暫停區塊鏈運作，攻擊者盜取'
                      f'{int(wallets):,}個使用弱種子金鑰的錢包內資產')

    # 法院與招攬、收益分成與削減不能只靠英文字面判斷。
    if (re.search(r'\b(?:circle|usdc|stablecoins?)\b', source, re.I)
            and re.search(r'\bpartners?\b', source, re.I)
            and re.search(r'\bbigger cut\b', source, re.I)
            and not re.search(r'\b(?:cuts? (?:in|to)|job cuts?|rate cuts?)\b', source, re.I)):
        translated = re.sub(r'更大(?:的)?削減', '更高的收益分成', translated)
        if re.search(r'削減|削减', translated):
            raise ValueError('ambiguous revenue share translation')
    if re.search(r'\bUSDC economics\b', source, re.I):
        translated = re.sub(r'USDC\s*(?:經濟學|经济学)', 'USDC 商業模式', translated)

    network = bool(re.search(r'\b(?:solana|blockchain|validators?|mainnet|staking)\b', source, re.I))
    if network and re.search(r'\bstake\b', source, re.I):
        if re.search(r'\b(?:equity|shareholding|ownership stake)\b', source, re.I):
            if '股權' in translated:
                raise ValueError('mixed stake meanings require another translation')
        else:
            translated = translated.replace('股權', '質押').replace('股权', '質押')
    if network and re.search(r'\bhosting\b', source, re.I):
        if re.search(r'\b(?:custody|custodial)\b', source, re.I):
            if '託管' in translated:
                raise ValueError('mixed hosting and custody require another translation')
        else:
            translated = translated.replace('託管', '主機服務').replace('托管', '主機服務')
    if re.search(r'\boperational systems\b', source, re.I) and not re.search(r'\boperating systems?\b', source, re.I):
        translated = translated.replace('操作系統', '營運系統')

    # 只在公司與資產儲備語境修正 Strategy；一般策略照常保留。
    if re.search(r'\bStrategy\b', source) and re.search(r'\b(?:bitcoin|btc|treasury)\b', source, re.I):
        translated = re.sub(r'(公司|巨頭|巨头)\s*策略', r'\1 Strategy', translated)
        if 'Strategy' not in translated:
            raise ValueError('Strategy company name not preserved')
    if re.search(r'\beyes Asia\b', source, re.I):
        translated = re.sub(r'\beyes\s+Asia\b', '瞄準亞洲', translated, flags=re.I)

    # 此已知事故的代幣數量不改成美元；數字等值另由共同檢查器驗證。
    if re.search(r'\bunauthori[sz]ed\s+mint\b', source, re.I):
        for number in re.findall(r'(?<![\w$€£])(\d+(?:\.\d+)?)M\s+CYS\b', source, re.I):
            if not re.search(r'\bCYS\b', translated, re.I):
                raise ValueError('minted token denomination not preserved')
            if not re.search(r'[$€£]|\b(?:USD|dollars?)\b', source, re.I) and re.search(r'美元|美金|[$€£]', translated):
                raise ValueError('minted token count translated as money')
            amount = Decimal(number) * 100
            display = format(amount, 'f').rstrip('0').rstrip('.') if '.' in format(amount, 'f') else str(amount)
            translated = re.sub(r'\b' + re.escape(number) + r'M\s+CYS\b', display + '萬枚 CYS', translated, flags=re.I)
    return taiwan_terms(semantic_repairs(source, translated))


# 2026-11-26 本人要修CNBC／CoinDesk舊卡：half-point寫成半碼、SEC人選寫成主席、
# 規則制定寫成立法、署名分析的作者被音譯成像受訪者。只修原文明確支持的狹義語境；
# 每項重複套用結果不變，content_contract 用它找出更新前留在待發佇列的舊譯文。
# 1碼＝0.25個百分點＝25個基點（台灣央行用法）；回傳基點。
RATE_STEPS = (
    (r'(?<!three-)(?<!three )\bquarter(?:[- ]of[- ]a)?[- ](?:percentage[- ])?points?\b|\b0?\.25[- ]percentage[- ]points?\b', 25),
    (r'\bhalf(?:[- ]a)?[- ](?:percentage[- ])?points?\b|\b0?\.50?[- ]percentage[- ]points?\b', 50),
    (r'\bthree[- ]quarters?(?:[- ]of[- ]a)?[- ](?:percentage[- ])?points?\b|\b0?\.75[- ]percentage[- ]points?\b', 75),
    (r'\bfull[- ](?:percentage[- ])?points?\b|\b(?:one|1)[- ]percentage[- ]points?\b', 100),
)
RATE_CONTEXT = r'\b(?:rates?|hikes?|cuts?|fed|federal reserve|central banks?|ecb|boj|basis points?|bps|tighten\w*|monetary)\b'
CHAIR_SOURCE = r'\b(?:chair\w*|presid\w*|heads?|headed)\b'
RULEMAKING = (r'\brule[- ]?making\b|\brule process\b|\b(?:proposed|final|formal|interim|full-fledged) rules?\b'
              r'|\brule proposals?\b|\bnotice[- ]and[- ]comment\b')
LEGISLATION = r'\b(?:legislat\w*|laws?|lawmakers?|bills?|congress\w*|statut\w*|parliament\w*)\b'


def rate_sizes(source):
    """Basis-point sizes the source states explicitly; no size means none."""
    sizes = {bp for pattern, bp in RATE_STEPS if re.search(pattern, source, re.I)}
    sizes.update(Decimal(n) for n in re.findall(r'\b(\d+(?:\.\d+)?)[- ]?(?:basis[- ]points?|bps?)\b', source, re.I))
    sizes.update(Decimal(n) * 100 for n in re.findall(r'\b(\d+(?:\.\d+)?)[- ]percentage[- ]points?\b', source, re.I))
    return {Decimal(v) for v in sizes}


def copy_rate_steps(copy):
    """碼 counts written as a size (升息兩碼、半碼); 加碼、密碼、統一碼 are not sizes."""
    numerals = {'半': Decimal('0.5'), '一': 1, '兩': 2, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8}
    steps = {Decimal('6.25') for _ in re.findall(r'四分之一碼', copy)}
    for numeral in re.findall(r'(?<![統單唯同萬第之歸])(半|[一兩二三四五六七八]|\d+(?:\.\d+)?)\s*個?碼(?!歸)', copy):
        steps.add(Decimal(numerals.get(numeral, numeral)) * 25)
    return steps


def semantic_repairs(source, translated):
    sizes = rate_sizes(source) if re.search(RATE_CONTEXT, source, re.I) else set()
    if 50 in sizes:
        translated = translated.replace('半碼', '半個百分點')
    if 25 in sizes:
        translated = translated.replace('四分之一碼', '一碼')
    agency_pick = re.search(r'\b(?:SEC|CFTC|FTC|FCC|FDIC)\s+(?:commissioner\s+)?(?:pick|nominee)s?\b', source)
    if agency_pick and not re.search(CHAIR_SOURCE, source, re.I):
        seat = '委員' if re.search(r'\bcommissioners?\b', source, re.I) else ''
        translated = re.sub(r'(SEC|CFTC|FTC|FCC|FDIC)\s*主席(?=人選|提名人|候選人)', lambda m: m[1] + ' ' + seat, translated)
    if re.search(RULEMAKING, source, re.I) and not (re.search(LEGISLATION, source, re.I) or re.search(r'\bAct\b', source)):
        for word in ('程序', '過程', '流程'):
            translated = translated.replace('立法' + word, '規則制定' + word)
    # 原文把股票、股份與某公司的 debt 並列時，債務不是只指債券。
    if (re.search(r'\b(?:stocks?|shares?|equity)\b', source, re.I) and re.search(r'\b[A-Z][\w.&-]*\s+debt\b', source)
            and not re.search(r'\b(?:bonds?|notes?|debentures?|treasur(?:y|ies)|munis?|municipal|securities)\b', source, re.I)):
        translated = translated.replace('債券', '債務工具')
    # CNBC 署名分析「Peterson: ...」的姓氏是作者；統一英文姓氏，分析標籤由 news_editorial 依網址判斷。
    from news_editorial import SIGNED_ANALYSIS
    byline = re.match(r'\s*(' + '|'.join(SIGNED_ANALYSIS) + r')\s*:\s+\S', source)
    if byline:
        name = byline[1]
        head = r'^\s*(?:' + '|'.join(map(re.escape, (name, *SIGNED_ANALYSIS[name]))) + r')\s*[：:]\s*'
        translated, count = re.subn(head, name + '：', translated)
        if not count:
            raise ValueError('signed analysis byline not preserved')
    return withdrawal_meaning(source, gas_meaning(source, strike_meaning(source, translated)))


# 2026-11-26 本人說「罷工誤譯也一起修」：strike 被機器翻譯一律寫成「罷工」。
# 7～10 月幣圈又有事 13 張卡實際出現三種：對伊朗等的軍事打擊、選擇權履約價（strike-by-strike）、
# Strike 這家公司（Twenty One 與 Strike 合併）。原文有勞工語境才是真的罷工；
# 只能判斷成一種意思才修，判斷不了或混在一起就不採用這份譯文。
STRIKE_LABOR = (r'\b(?:workers?|unions?|walk-?outs?|labou?r|employees|pickets?|picket lines?|wages?|'
                r'dockworkers?|strikers?|general strike|(?:go|goes|going|went|gone) on strike|on strike)\b')
STRIKE_MILITARY = (r'\b(?:iran\w*|israel\w*|ukrain\w*|russia\w*|military|missiles?|wars?|ceasefire|hormuz|'
                   r'air ?strikes?|attacks?|bomb\w*|troops|drones?|pentagon|navy|houthis?|hezbollah|'
                   r'strikes? (?:on|against))\b')
STRIKE_OPTIONS = (r'\b(?:options?|open interest|expir(?:y|ies|e|es|ing|ation)|strike[- ]by[- ]strike|'
                  r'strike prices?|max pain|deribit|put[- ]call)\b')
STRIKE_COMPANY = (r'\bStrike\b(?=\s+(?:merger|app|CEO|founder|wallet|users?|Lightning|launch\w*|acquir\w*|'
                  r'partner\w*|deal|plans?|raises?|adds?|integrat\w*))|\b(?:Twenty One|Jack Mallers)\b.{0,40}\bStrike\b'
                  r'|\bStrike\b.{0,40}\b(?:Twenty One|Jack Mallers)\b')


def strike_meaning(source, translated):
    if '罷工' not in translated or not re.search(r'\bstrik(?:e|es|ing)\b', source, re.I):
        return translated
    meanings = [word for word, pattern, flags in (('Strike', STRIKE_COMPANY, 0), ('履約價', STRIKE_OPTIONS, re.I),
                                                  ('軍事打擊', STRIKE_MILITARY, re.I)) if re.search(pattern, source, flags)]
    if re.search(STRIKE_LABOR, source, re.I):
        if meanings:
            raise ValueError('mixed strike meanings require another translation')
        return translated
    if len(meanings) != 1:
        raise ValueError('strike meaning not resolved; not a labor strike')
    return translated.replace('罷工', meanings[0])


# 2026-11-29 本人要修「Ethereum gas 被翻成天然氣」：Glamsterdam 的 Hoodi 升級因 gas pricing 變更
# 可能讓既有智慧合約失效而延後，卡片卻寫「對天然氣價格的變更」。區塊鏈語境的 gas 是執行手續費單位，
# 改成 Gas 費用／Gas；真正的能源新聞（natural gas、LNG、Henry Hub、油氣、汽油）照舊。
# NEO 的 GAS 代幣、名叫 Gas 的公司保留英文名；能源與區塊鏈混在同一則判斷不了，就不採用這份譯文。
GAS_WRONG = r'(?:天然氣|瓦斯|燃氣|汽油)'
GAS_ENERGY = (r'\b(?:natural[- ]gas|LNG|liquefied|Henry Hub|oil[- ](?:and|&)[- ]gas|gasoline|petrol|diesel|crude|OPEC|'
              r'Brent|WTI|Gazprom|TTF|barrels?|refiner(?:y|ies)|heating (?:oil|bills?|costs?|demand|season)|power (?:prices?|plants?|grids?)|'
              r'(?:gas|oil) (?:pipelines?|fields?|reserves?|imports?|exports?|supply|supplies|storage|production|producers?|'
              r'futures|stations?|pumps?|bills?|tariffs?|shortages?|drilling|wells?|prices? at the pump)|'
              r'(?:gas|power|electric|energy) utilit(?:y|ies)|utilities (?:sector|stocks?))\b')
GAS_OTHER = r'\b(?:greenhouse|tear|nerve|noble)[- ]gas(?:es)?\b'
# 「漲勢 runs out of gas」是後繼乏力的比喻，不是 Gas 不足；只擋不猜。
GAS_IDIOM = (r'\b(?:rall(?:y|ies)|momentum|bulls?|uptrend|advance|surge|gains?|run-up|rebound|breakout)\b'
             r'.{0,40}?\b(?:runs?|running|ran) out of gas\b')
GAS_CHAIN = (r'\b(?:ethereum|ether|ETH|EIPs?(?:-\d+)?|ERC-\d+|EVM|smart contracts?|gwei|gas (?:limits?|fees?|usage|units?|'
             r'schedule|repricing|refunds?)|blobs?|layer[- ]?2s?|L2s?|rollups?|transaction fees?|validators?|opcodes?|'
             r'calldata|base fees?|dapps?|on-?chain|blockchains?|mainnet|testnets?|hard forks?|solidity|glamsterdam|pectra|'
             r'fusaka|dencun|hoodi|sepolia|holesky|arbitrum|optimism|polygon)\b')
# 專名：NEO 的 GAS 代幣（改回 GAS）、Gas Network 這類公司名（要譯文保留英文，否則換來源）；大小寫有意義。
GAS_TOKEN = r'\bGAS\b'
GAS_COMPANY = r'\bGas(?=\s+(?:Protocol|Network|Labs|Hero|Foundation|Inc\b|Corp\b|Ltd\b|Co\b))'
GAS_NAME = GAS_TOKEN + '|' + GAS_COMPANY
GAS_COPY = (
    (GAS_WRONG + r'(?:的)?(?:價格|定價|計價)', 'Gas 費用定價'),
    (GAS_WRONG + r'(?:的)?(?:費用|手續費|費)', 'Gas 費用'),
    (GAS_WRONG + r'(?:的)?(?:上限|限制|限額)', 'Gas 上限'),
    (GAS_WRONG + r'(?:的)?(?:用量|數量|量)', 'Gas 用量'),
    (GAS_WRONG + r'(?:的)?成本', 'Gas 成本'),
    (r'(?:耗盡|用完|用盡|耗光)(?:了)?(?:的)?' + GAS_WRONG, 'Gas 不足'),
    (GAS_WRONG + r'(?:耗盡|用完|用盡|不足)', 'Gas 不足'),
    (GAS_WRONG, 'Gas'),
)


def _spaced(text, name):
    # 中文字也算 \w，英文名前後用 [A-Za-z] 判斷，與 normalize_zh_title 一樣在中英之間留空格。
    text = re.sub(r'([\u3400-\u9fff])(?=' + name + r'(?![A-Za-z]))', r'\1 ', text)
    return re.sub(r'(?<![A-Za-z])(' + name + r')(?=[\u3400-\u9fff])', r'\1 ', text)


def gas_meaning(source, translated):
    if not re.search(GAS_WRONG, translated) or not re.search(r'\bgas\b', source, re.I):
        return translated
    names = re.findall(GAS_NAME, source)
    rest = re.sub(GAS_OTHER, ' ', re.sub(GAS_ENERGY, ' ', re.sub(GAS_NAME, ' ', source), flags=re.I), flags=re.I)
    bare = re.search(r'\bgas\b', rest, re.I)  # 不在能源詞組、專名裡的 gas
    chain = re.search(GAS_CHAIN, source, re.I)
    if re.search(GAS_IDIOM, source, re.I):
        raise ValueError('market idiom "out of gas" translated literally')
    if not names and not (bare and chain):
        return translated  # 能源新聞，或沒有區塊鏈語境：天然氣照舊
    if re.search(GAS_ENERGY, source, re.I):
        raise ValueError('mixed natural gas and blockchain gas meanings require another translation')
    if names:
        if bare or re.search(GAS_COMPANY, source):
            raise ValueError('gas name not kept or mixed with gas fees; another translation required')
        return _spaced(re.sub(GAS_WRONG, 'GAS', translated), 'GAS')
    for pattern, new in GAS_COPY:
        translated = re.sub(pattern, new, translated)
    return _spaced(translated, 'Gas')


# 2026-11-29 本人要修「幣安提款恢復被寫成追回／撤回」：幣安遭駭63億美元四週後解除所有提款暫停，
# 標題卻寫「完成提領款項的追回」，摘要寫「分階段撤回恢復」。交易所的 withdrawal 是提款服務，
# withdrawal recovery／resumed／restored／lifts withdrawal suspensions 是提款恢復，
# 不是追回失竊資金（recover stolen funds），也不是撤回申請或提案（withdraw its claims）。
# 原文真的有追回資金或撤回時照舊；兩種意思在同一句、判斷不了的就不採用這份譯文。
WITHDRAWAL_CONTEXT = (r'\b(?:exchanges?|platforms?|binance|coinbase|kraken|okx|bybit|bitget|bithumb|upbit|kucoin|htx|gate|'
                      r'users?|customers?|deposits?|networks?|hot wallets?|wallets?|crypto\w*|bitcoin|btc|eth|usdc|usdt|'
                      r'tokens?|chains?|blockchains?|hack\w*)\b')
# ETF 資金撤出、退出條約或選舉、戒斷症狀不是交易所提款。
WITHDRAWAL_OTHER = (r'\b(?:ETFs?|ETPs?|mutual funds?|fund flows?|redemptions?)\b|\bwithdrawals?\s+(?:from\s+(?:the\s+)?'
                    r'(?:race|treaty|agreement|accord|paris|nato|afghanistan|ukraine|syria|iraq|gaza)|agreement|symptoms?)\b'
                    r'|\bwithdrawals? of (?:troops|forces|soldiers)\b')
WITHDRAWAL_RESTORED = (r'\bwithdrawals?\s+(?:recovery|resumption|restoration|reopening)\b'
                       r'|\b(?:resum\w*|restor\w*|reopen\w*|re-?enabl\w*|reinstat\w*|unpaus\w*|lift\w*)\s+(?:[\w()-]+\s+){0,4}?withdrawals?\b'
                       r'|\bwithdrawals?\s+(?:[\w,]+\s+){0,3}?(?:resum\w*|restor\w*|reopen\w*|re-?enabl\w*|back online)\b'
                       r'|\bphased (?:\w+\s+)?recovery\b')
FUNDS_RECOVERED = (r'\b(?:recover\w*|reclaim\w*|claw\w*\s+back|clawbacks?|retriev\w*)\b.{0,60}?(?:\b(?:stolen|funds?|assets?|loot|'
                   r'proceeds|tokens?|coins?|crypto|btc|eth|usdt|usdc|\d[\d.,]*\s*(?:million|billion|[MB]))\b|[$€£]\s?\d)'
                   r'|\b(?:stolen|funds?|assets?|loot|proceeds)\b.{0,40}?\b(?:recover\w*|reclaim\w*|clawed back|retriev\w*)\b')
RETRACT = (r'\bwithdr(?:aw|aws|awing|awn|ew)\b(?!\s+(?:from\b|(?:\w+\s+){0,2}?(?:funds?|money|cash|crypto|assets?|tokens?|'
           r'coins?|bitcoin|btc|eth|ether|usdt|usdc|stablecoins?|deposits?|savings|balances?)\b))'
           r'|\bwithdrawal of (?:the |its |a |an |their )?(?:claims?|application|proposal|bill|lawsuit|suit|offer|bid|support|'
           r'nomination|complaint|filing|request|listing|charges?|guidance|licen[cs]e|registration|stimulus|liquidity)\b'
           r'|\b(?:retract\w*|rescind\w*|revok\w*|cancel\w*)\b')
WITHDRAWAL_ZH = r'(?:提款|提領|提現|取款)'
WITHDRAWAL_CLAWED = (WITHDRAWAL_ZH + r'(?:款項|資金|服務)?(?:的)?(?:追回|收回)',
                     r'(?:追回|收回)(?:了)?(?:的)?' + WITHDRAWAL_ZH + r'(?:款項|資金|服務)?')


def withdrawal_meaning(source, translated):
    if not re.search(r'\bwithdrawals?\b', source, re.I) or not re.search(r'撤回|追回|收回', translated):
        return translated
    if not re.search(WITHDRAWAL_CONTEXT, source, re.I) or re.search(WITHDRAWAL_OTHER, source, re.I):
        return translated
    if '撤回' in translated:
        retract = re.search(RETRACT, source, re.I)
        if re.search(r'撤回[^，,。；;：:]{0,12}?' + WITHDRAWAL_ZH, translated):
            # 「撤回提款申請」可能是取消提款；原文有 cancel 等字才照舊，否則換來源。
            if not retract:
                raise ValueError('withdrawal translated as retracting a withdrawal')
        elif len(re.findall(WITHDRAWAL_ZH, translated)) >= len(re.findall(r'\bwithdrawals?\b', source, re.I)):
            pass  # 每個 withdrawal 都已譯成提款，撤回是另一件事（撤回申請、撤下上架）
        elif retract:
            raise ValueError('mixed withdrawal and retraction meanings require another translation')
        else:
            translated = re.sub(r'(提款|提領|提現|取款)(?:的)?提款', r'\1', translated.replace('撤回', '提款'))
    if re.search(r'追回|收回', translated):
        masked = re.sub(WITHDRAWAL_RESTORED, ' ', source, flags=re.I)
        clawed = any(re.search(p, translated) for p in WITHDRAWAL_CLAWED)
        if re.search(FUNDS_RECOVERED, masked, re.I):
            # 同句也有追回資金：追回只能接資金，提款要寫恢復。
            if clawed:
                raise ValueError('withdrawal recovery and recovered funds mixed up')
            if re.search(WITHDRAWAL_RESTORED, source, re.I) and not re.search(r'恢復|重啟|重新開放', translated):
                raise ValueError('withdrawal resumption missing beside recovered funds')
            return translated
        if not re.search(WITHDRAWAL_RESTORED, source, re.I):
            raise ValueError('withdrawal recovery meaning not resolved')
        translated = re.sub(WITHDRAWAL_CLAWED[0], '提款服務恢復', translated)
        translated = re.sub(WITHDRAWAL_CLAWED[1], '恢復提款', translated)
        if re.search(r'\bphased (?:\w+\s+)?recovery\b', source, re.I):
            translated = re.sub(r'(分階段|逐步)(?:的)?(?:追回|收回)', r'\1恢復', translated)
        if re.search(r'追回|收回', translated):
            raise ValueError('withdrawal service recovery translated as clawback')
    return translated


# 2026-11-15 本人選「推播文字修正」：同一張卡曾同時出現「聯準會／美聯儲」「人工智慧／人工智能」等用語，
# 統一成台灣常用說法。只換固定詞，不改句意與數字。
TAIWAN_TERMS = (
    ('美國聯邦儲備委員會', '聯準會'), ('美聯儲', '聯準會'), ('聯儲局', '聯準會'), ('美聯準會', '聯準會'),
    ('人工智能', '人工智慧'), ('黑客', '駭客'), ('網絡', '網路'), ('信息', '資訊'),
    ('數據中心', '資料中心'), ('通脹', '通膨'), ('特朗普', '川普'),
)


def taiwan_terms(text):
    for old, new in TAIWAN_TERMS:
        text = text.replace(old, new)
    return text


def validate_identifiers(source,translated):
    """Full segment validation, not a requirement on each partial display point."""
    if re.search(r'\bClaude Code\b',source) and not re.search(r'(?<![A-Za-z])Claude Code(?![A-Za-z])',translated):
        raise ValueError('Claude Code product identity missing')
    if re.search(r'\bClaude Fable\b',source) and not re.search(r'(?<![A-Za-z])Claude Fable(?![A-Za-z])',translated):
        raise ValueError('Claude Fable model identity missing')
    if re.search(r'\bclaude remote-control\b',source,re.I) and not re.search(r'(?<![A-Za-z])claude remote-control(?![A-Za-z])',translated,re.I):
        raise ValueError('CLI command identity missing')
    for flag in re.findall(r'(?<!\w)--[a-z][a-z-]*\b',source):
        if flag not in translated:
            raise ValueError('CLI option identity missing')
    if re.search(r'--settings\s+〈file〉',source) and not re.search(r'--settings\s*〈file〉',translated):
        raise ValueError('CLI argument syntax missing')
    if re.search(r'\bpre-hack balances?\b',source,re.I) and not re.search(r'(?:遭駭|駭客攻擊|被駭|遭入侵)前.{0,8}餘額',translated):
        raise ValueError('pre-hack balance meaning missing')
