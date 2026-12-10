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
from scripts.test_auto_cleaner import clean_text_advanced

# 311건 전용 정밀 치환 규칙
SPECIFIC_REPLACEMENTS = [
    # 일본어 단어 / 표현
    ("押し付けて", "밀어붙여"),
    ("押し付ける", "밀어붙인다"),
    ("押し付けた", "밀어붙였다"),
    ("撫で回し", "어루만지며"),
    ("じっくりと", "충분히"),
    ("じっくり", "충분히"),
    ("だ、だって", "그, 그야"),
    ("だって", "그야"),
    ("わたし", "나"),
    ("びくんっ", "흠칫"),
    ("びくん", "흠칫"),
    ("イくまでずっとぐりぐりしててやっからな", "갈 때까지 계속 마구 비벼대 줄 테니까"),
    ("チュッと", "쪽 하고"),
    ("ちゅっと", "쪽 하고"),
    ("츄ッと", "쪽 하고"),
    ("쿠、お゛っ", "크, 으윽"),
    ("ウオ゛ッ", "우오옷"),
    ("우오゛", "우오옷"),
    ("오゛", "오옷"),
    ("아゛", "아앗"),
    ("어゛", "어억"),
    ("앗゛", "아앗"),
    ("이゛", "이익"),
    ("으゛", "으윽"),
    ("응゛", "응앗"),
    ("하やくぅっ(빨리)", "빨리"),
    ("하やく", "빨리"),
    ("모우", "이제"),
    ("옷だけでも", "옷이라도"),
    ("음핵への(음핵을 향한)", "음핵을 향한"),
    ("음핵への", "음핵을 향한"),
    ("다이닝 キッチン", "주방 겸 식당"),
    ("キッチン", "주방"),
    ("호의에 甘えて", "호의를 받아들여"),
    ("甘えて", "응석 부려"),
    ("甘えよう", "받아들이자"),
    ("プロゲーマー", "프로게이머"),
    ("ゲーマー", "게이머"),
    ("クソ", "제길"),
    ("くそ", "제길"),
    ("イく", "가버려"),
    ("イク", "가버려"),
    ("イき", "가버려"),
    ("イキ", "가버려"),
    ("イっちゃ", "가버려"),
    ("イっ", "가"),
    ("ザーメン", "정액"),
    ("チンポ", "자지"),
    ("ちんぽ", "자지"),
    ("おちんぽ", "자지"),
    ("おまんこ", "보지"),
    ("おマンコ", "보지"),
    ("マンコ", "보지"),
    ("まんこ", "보지"),
    ("クリトリス", "클리토리스"),
    ("カリ", "귀두"),
    ("トバイ", "변기"),
    ("クズ", "쓰레기"),
    ("ゲス", "인간 말종"),
    ("エアリィ", "에어리"),
    ("ヨアル", "요알"),
    ("シャルロット", "샤를로트"),
    ("アルマエイラ", "알마에이라"),
    ("アルマ", "알마"),
    ("由弦", "유즈루"),
    ("愛理沙", "아이리사"),
    ("佐竹", "사타케"),
    ("亜夜香", "아야카"),
    ("千春", "치하루"),
    ("天城絵美", "아마기 에미"),
    ("高瀬川", "타카세가와"),
    ("宗弦", "소겐"),
    ("千和子", "치와코"),
    ("彩由", "사요리"),
]

def clean_remaining_item(text: str) -> str:
    s = text
    # 괄호 설명 메모 제거 (예: `(음핵을 향한)`, `(진득하게)`, `(빨리)`)
    s = re.sub(r'\([가-힣\s,/~!]+\)', '', s)
    
    for old, new in SPECIFIC_REPLACEMENTS:
        s = s.replace(old, new)
        
    # 탁음 기호 제거
    s = s.replace('゛', '')
    s = s.replace('゜', '')
    
    # 2단계 표준 클리너 적용
    s = clean_text_advanced(s)
    
    return s

def test_remaining():
    items, total = get_items(limit=500)
    print(f"Remaining items fetched: {len(items)}")
    
    cjk_pattern = re.compile(r'[\u3040-\u309f\u30a0-\u30fa\u4e00-\u9faf]')
    
    cleaned_ok = []
    still_cjk = []
    
    for it in items:
        curr = it.get('translated', '')
        cleaned = clean_remaining_item(curr)
        if not cjk_pattern.search(cleaned):
            cleaned_ok.append((it['id'], curr, cleaned))
        else:
            still_cjk.append((it['id'], it.get('original', ''), curr, cleaned))
            
    print(f"Cleaned OK: {len(cleaned_ok)}")
    print(f"Still CJK: {len(still_cjk)}")
    
    if still_cjk:
        print("\nFirst 10 Still CJK:")
        for t_id, orig, curr, cl in still_cjk[:10]:
            print(f"ID {t_id}:\n  ORIG: {orig}\n  CURR: {curr}\n  CLEANED: {cl}\n")

if __name__ == '__main__':
    test_remaining()
