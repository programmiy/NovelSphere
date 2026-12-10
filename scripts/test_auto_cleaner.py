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

def clean_text_advanced(text: str) -> str:
    if not text:
        return text
    
    s = text
    
    # 1. 특정 일본어 잔여 단어 치환
    replacements = [
        ("그どころか", "그뿐만이 아니라"),
        ("どころか", "커녕"),
        ("そろそろ", "슬슬"),
        ("確かに", "확실히"),
        ("いわゆる", "이른바"),
        ("というわけで", "그리하여"),
        ("などで", "등으로"),
        ("つもり", "생각"),
        ("憧れ", "동경"),
        ("全ッ然", "전혀"),
        ("자지 토바이에", "자지 변기에"), # 오탈자 교정
        ("정자, 빨리", "정액, 빨리"),
        ("응nn", "응응"),
    ]
    for old, new in replacements:
        s = s.replace(old, new)
        
    # 2. 일본어 장음 부호 'ー' 정제 (단, 한국어 문맥에서 물결표나 말줄임 또는 하이픈으로)
    s = re.sub(r'ー{2,}', '……', s)
    s = re.sub(r'ー(?=[!?,.♥♡\s」』\'"]|$)', '', s)
    s = s.replace('ー', '~')
    
    # 3. 소형 가나 늘임표 정제 (ぁ, ぃ, ぅ, ぇ, ぉ, ゃ, ゅ, ょ 등)
    # 문장 끝이나 부호 앞의 소형 가나 제거
    s = re.sub(r'[ぁぃぅぇぉゃゅょゎァィゥェォャュョヮ]', '', s)
    
    # 4. 일본어 촉음 부호 'っ', 'ッ' 정제
    s = re.sub(r'[っッ]+(?=[!?,.♥♡\s」』\'"]|$)', '', s)
    s = re.sub(r'[っッ]+', '', s)
    
    # 5. 가나 문자 단독 잔재 정제 (ん, さ, ね, ぞ 등)
    s = re.sub(r'(?<=[가-힣])ん(?=[!?,.♥♡\s」』\'"]|$)', '', s)
    s = re.sub(r'(?<=[가-힣])[ねぞさ](?=[!?,.♥♡\s」』\'"]|$)', '', s)
    
    # 6. 문장 부호 및 공백 정돈
    s = re.sub(r'\s+', ' ', s).strip()
    
    return s

def test_cleaner():
    items, total = get_items(limit=3000)
    print(f"Total fetched: {len(items)}")
    
    cjk_pattern = re.compile(r'[\u3040-\u309f\u30a0-\u30fa\u4e00-\u9faf]')
    
    cleaned_count = 0
    remaining_cjk_count = 0
    samples = []
    
    for it in items:
        curr = it.get('translated', '')
        cleaned = clean_text_advanced(curr)
        
        # 여전히 CJK 가나나 한자가 남아있는지 확인
        if not cjk_pattern.search(cleaned):
            cleaned_count += 1
            if len(samples) < 10 and cleaned != curr:
                samples.append((it['id'], curr, cleaned))
        else:
            remaining_cjk_count += 1
            
    print(f"Successfully cleaned (CJK-free): {cleaned_count}")
    print(f"Still has CJK (needs manual review/translation): {remaining_cjk_count}")
    print("\nSamples:")
    for t_id, before, after in samples:
        print(f"ID {t_id}:\n  BEFORE: {before}\n  AFTER:  {after}\n")

if __name__ == '__main__':
    test_cleaner()
