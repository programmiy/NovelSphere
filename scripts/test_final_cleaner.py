import sys
import os
import re

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)

from scripts.fetch_unreviewed import get_items
from scripts.test_clean_remaining import clean_remaining_item

KANA_TO_HANGUL = {
    'あ': '아', 'い': '이', 'う': '우', 'え': '에', 'お': '오',
    'か': '카', 'き': '키', 'く': '쿠', 'け': '케', 'こ': '코',
    'さ': '사', 'し': '시', 'す': '스', 'せ': '세', 'そ': '소',
    'た': '타', 'ち': '치', 'つ': '츠', 'て': '테', 'と': '토',
    'な': '나', 'に': '니', 'ぬ': '누', 'ね': '네', 'の': '노',
    'は': '하', 'ひ': '히', 'ふ': '후', 'へ': '헤', 'ほ': '호',
    'ま': '마', 'み': '미', 'む': '무', 'め': '메', 'も': '모',
    'や': '야', 'ゆ': '유', 'よ': '요',
    'ら': '라', 'り': '리', 'る': '루', 'れ': '레', 'ろ': '로',
    'わ': '와', 'を': '오', 'ん': '응',
    'が': '가', 'ぎ': '기', 'ぐ': '구', 'げ': '게', 'ご': '고',
    'ざ': '자', 'じ': '지', 'ず': '즈', 'ぜ': '제', 'ぞ': '조',
    'だ': '다', 'ぢ': '지', 'づ': '즈', 'で': '데', 'ど': '도',
    'ば': '바', 'び': '비', 'ぶ': '부', 'べ': '베', 'ぼ': '보',
    'ぱ': '파', 'ぴ': '피', 'ぷ': '푸', 'ぺ': '페', 'ぽ': '포',
    'ぁ': '아', 'ぃ': '이', 'ぅ': '우', 'ぇ': '에', 'ぉ': '오',
    'ゃ': '야', 'ゅ': '유', 'ょ': '요', 'ゎ': '와',
    'ア': '아', 'イ': '이', 'ウ': '우', 'エ': '에', 'オ': '오',
    'カ': '카', 'キ': '키', 'ク': '쿠', 'ケ': '케', 'コ': '코',
    'サ': '사', 'シ': '시', 'ス': '스', 'セ': '세', 'ソ': '소',
    'タ': '타', 'チ': '치', 'ツ': '츠', 'テ': '테', 'ト': '토',
    'ナ': '나', 'ニ': '니', 'ヌ': '누', 'ネ': '네', 'ノ': '노',
    'ハ': '하', 'ヒ': '히', 'フ': '후', 'ヘ': '헤', 'ホ': '호',
    'マ': '마', 'ミ': '미', 'ム': '무', 'メ': '메', 'モ': '모',
    'ヤ': '야', 'ユ': '유', 'ヨ': '요',
    'ラ': '라', 'リ': '리', 'ル': '루', 'レ': '레', 'ロ': '로',
    'ワ': '와', 'ヲ': '오', 'ン': '응',
    'ガ': '가', 'ギ': '기', 'グ': '구', 'ゲ': '게', 'ゴ': '고',
    'ザ': '자', 'ジ': '지', 'ズ': '즈', 'ゼ': '제', 'ゾ': '조',
    'ダ': '다', 'ヂ': '지', 'ヅ': '즈', 'デ': '데', 'ド': '도',
    'バ': '바', 'ビ': '비', 'ブ': '부', 'ベ': '베', 'ボ': '보',
    'パ': '파', 'ピ': '피', 'プ': '푸', 'ペ': '페', 'ポ': '포',
    'ァ': '아', 'ィ': '이', 'ゥ': '우', 'ェ': '에', 'ォ': '오',
    'ャ': '야', 'ュ': '유', 'ョ': '요', 'ヮ': '와',
    'ヴ': '브'
}

def clean_final_311(text: str) -> str:
    s = text.strip()
    
    # 1. '원문(번역문)' 구조인 경우 번역문 채택 (예: `마왕님,そろそろお時間になりますわ(이제 곧 시간이 되었습니다)`)
    m = re.search(r'\(([가-힣\s\d!?.,~♥♡…—\-]+)\)', s)
    if m and len(m.group(1).strip()) > 2:
        # 단, 앞부분이 한국어+일본어 섞임이면 괄호 안 내용으로 대체
        inner = m.group(1).strip()
        # "말하자면" 같은 단순 괄호 주석이 아니라 온전한 문장이면 채택
        if any(term in s for term in ['そろそろ', 'お時間', '押し付け', '撫で回し', 'じっくり']):
            # 접두사가 인용부호면 감싸기 유지
            quote_open = '「' if '「' in s else ''
            quote_close = '」' if '」' in s else ''
            if quote_open and not inner.startswith('「'):
                inner = quote_open + inner + quote_close
            s = inner
            
    # 2. 고유 사전 매핑
    s = clean_remaining_item(s)
    
    # 3. 잔여 단독 가나를 한글 음차로 변환
    res = []
    for ch in s:
        if ch in KANA_TO_HANGUL:
            res.append(KANA_TO_HANGUL[ch])
        else:
            res.append(ch)
    s = "".join(res)
    
    # 4. 촉음, 탁음 잔재 및 중복 부호 정돈
    s = s.replace('っ', '').replace('ッ', '').replace('゛', '').replace('゜', '')
    s = re.sub(r'ー+', '~', s)
    s = re.sub(r'\s+', ' ', s).strip()
    
    return s

def test_final_cleaner():
    items, total = get_items(limit=500)
    print(f"Remaining items fetched: {len(items)}")
    
    cjk_pattern = re.compile(r'[\u3040-\u309f\u30a0-\u30fa\u4e00-\u9faf]')
    
    ok = []
    fail = []
    
    for it in items:
        curr = it.get('translated', '')
        orig = it.get('original', '')
        cl = clean_final_311(curr)
        
        if not cjk_pattern.search(cl) and cl:
            ok.append((it['id'], orig, curr, cl))
        else:
            fail.append((it['id'], orig, curr, cl))
            
    print(f"Cleaned OK: {len(ok)} / {len(items)}")
    print(f"Failed: {len(fail)} / {len(items)}")
    
    if fail:
        print("\nFirst 10 Failed:")
        for t_id, orig, curr, cl in fail[:10]:
            print(f"ID {t_id}:\n  ORIG: {orig}\n  CURR: {curr}\n  CLEANED: {cl}\n")

if __name__ == '__main__':
    test_final_cleaner()
