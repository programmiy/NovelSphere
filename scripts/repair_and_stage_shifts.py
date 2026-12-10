import os
import sys
import time
import re

os.environ["ALLOW_PROD_DB_WRITE"] = "1"
sys.stdout.reconfigure(encoding='utf-8')

APP_ROOT = r"C:\LANOVEL"
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)

from server.settings import settings
from server.database import SessionLocal
from server.models import Translation, SpecialBatchQueue
from server.services.translation_engine import (
    call_gemini_api,
    _build_translation_prompt,
    parse_translation_response,
    TranslationItemInput
)

# 22개 회차 및 대상 인덱스 범위 정의
TARGET_EPISODES = [
    {
        "url": "https://kakuyomu.jp/works/1177354054921508803/episodes/16817139559090137964",
        "title_hint": "나 혼자지 레벨업 166화",
        "start_pid": "p36",
        "end_pid": "p60"
    },
    {
        "url": "https://kakuyomu.jp/works/1177354055233905553/episodes/16816452219420923247",
        "title_hint": "음침남 리벤지 71화",
        "start_pid": "p68",
        "end_pid": "p86"
    },
    {
        "url": "https://kakuyomu.jp/works/16816452218390962442/episodes/16816927861858917125",
        "title_hint": "청초 가련 192화",
        "start_pid": "p82",
        "end_pid": "p107"
    },
    {
        "url": "https://kakuyomu.jp/works/16816452220621539359/episodes/16816452221015020541",
        "title_hint": "해피 친가 19화",
        "start_pid": "p105",
        "end_pid": "p113"
    },
    {
        "url": "https://kakuyomu.jp/works/16816452220621539359/episodes/16816700429098385383",
        "title_hint": "해피 친가 57화",
        "start_pid": "p37",
        "end_pid": "p48"
    },
    {
        "url": "https://kakuyomu.jp/works/16816452220621539359/episodes/16816927859373611127",
        "title_hint": "해피 친가 62화",
        "start_pid": "p26",
        "end_pid": "p46"
    },
    {
        "url": "https://kakuyomu.jp/works/16817330665423914887/episodes/7667601419957610055",
        "title_hint": "백작영애 111화",
        "start_pid": "p119",
        "end_pid": "p127"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/119/",
        "title_hint": "얀데레마망 119화",
        "start_pid": "L50",
        "end_pid": "L68"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/122/",
        "title_hint": "얀데레마망 122화",
        "start_pid": "L22",
        "end_pid": "L66"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/13/",
        "title_hint": "얀데레마망 13화",
        "start_pid": "L45",
        "end_pid": "L57"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/162/",
        "title_hint": "얀데레마망 162화",
        "start_pid": "L11",
        "end_pid": "L22"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/167/",
        "title_hint": "얀데레마망 167화",
        "start_pid": "L96",
        "end_pid": "L118"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/17/",
        "title_hint": "얀데레마망 17화",
        "start_pid": "L21",
        "end_pid": "L56"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/19/",
        "title_hint": "얀데레마망 19화",
        "start_pid": "L20",
        "end_pid": "L58"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/33/",
        "title_hint": "얀데레마망 33화",
        "start_pid": "L41",
        "end_pid": "L63"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/34/",
        "title_hint": "얀데레마망 34화",
        "start_pid": "L23",
        "end_pid": "L56"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/36/",
        "title_hint": "얀데레마망 36화",
        "start_pid": "L59",
        "end_pid": "L73"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/64/",
        "title_hint": "얀데레마망 64화",
        "start_pid": "L53",
        "end_pid": "L68"
    },
    {
        "url": "https://ncode.syosetu.com/n5955en/68/",
        "title_hint": "얀데레마망 68화",
        "start_pid": "L89",
        "end_pid": "L103"
    },
    {
        "url": "https://ncode.syosetu.com/n6526gb/18/",
        "title_hint": "벌칙 갸루 18화",
        "start_pid": "L39",
        "end_pid": "L57"
    },
    {
        "url": "https://ncode.syosetu.com/n6526gb/36/",
        "title_hint": "벌칙 갸루 36화",
        "start_pid": "L141",
        "end_pid": "L155"
    },
    {
        "url": "https://novel18.syosetu.com/n3298hj/105/",
        "title_hint": "중간보스 103화",
        "start_pid": "L108",
        "end_pid": "L120"
    }
]

def get_pid_num(pid):
    if not pid: return 0
    m = re.search(r'\d+', pid)
    return int(m.group()) if m else 0

def extract_chapter_index(url, title):
    # 제목에서 먼저 회차 번호 추출 시도 (예: 166話, 第166話, 166화)
    m_title = re.search(r'(?:第|제)?\s*(\d+)\s*(?:話|화)', title)
    if m_title:
        return int(m_title.group(1))
    # 소설가가 되자 / 녹턴 URL (/n5955en/119/ -> 119)
    m_syosetu = re.search(r'/n\w+/(\d+)/?', url)
    if m_syosetu:
        return int(m_syosetu.group(1))
    return 1

def run_batch_repair():
    db = SessionLocal()
    batch_id = f"shift_fix_{int(time.time())}"
    now = int(time.time())
    
    model = settings.gemini_default_model
    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    
    total_staged = 0
    episodes_processed = 0
    
    print(f"=== 번역 밀림 22개 회차 교정 및 특별적재큐 적재 시작 (Batch ID: {batch_id}) ===")
    
    for idx, ep_info in enumerate(TARGET_EPISODES, 1):
        url = ep_info["url"]
        start_num = get_pid_num(ep_info["start_pid"])
        end_num = get_pid_num(ep_info["end_pid"])
        
        # 회차 행 조회
        rows = (
            db.query(Translation)
            .filter(Translation.url == url)
            .all()
        )
        if not rows:
            print(f"[{idx}/22] ⚠️ URL 레코드 없음: {url}")
            continue
            
        rows.sort(key=lambda r: (get_pid_num(r.pid), r.id))
        
        # 대상 PID 범위 필터링
        target_rows = [r for r in rows if start_num <= get_pid_num(r.pid) <= end_num]
        if not target_rows:
            print(f"[{idx}/22] ⚠️ 범위 내 단락 없음 ({ep_info['start_pid']}~{ep_info['end_pid']})")
            continue
            
        folder_name = target_rows[0].folderName
        chapter_title = target_rows[0].title or ep_info["title_hint"]
        ch_index = extract_chapter_index(url, chapter_title)
        
        print(f"\n[{idx}/22] [{folder_name}] {chapter_title} (단락 {len(target_rows)}개: {ep_info['start_pid']}~{ep_info['end_pid']})")
        
        # Gemini API 호출
        items = [TranslationItemInput(id=r.pid, text=r.original) for r in target_rows]
        prompt = _build_translation_prompt(items)
        
        try:
            data = call_gemini_api(api_url, prompt)
            raw_text = data['candidates'][0]['content']['parts'][0]['text']
            trans_map = parse_translation_response(raw_text)
        except Exception as e:
            print(f"  ❌ 번역 API 호출/파싱 실패: {e}")
            continue
            
        # SpecialBatchQueue에 적재
        ch_staged = 0
        for r in target_rows:
            new_trans = trans_map.get(str(r.pid))
            if not new_trans or not new_trans.strip():
                print(f"  ⚠️ PID {r.pid} 번역 누락, 기존 텍스트 유지")
                new_trans = r.translated or ""
                
            q_item = SpecialBatchQueue(
                batch_id=batch_id,
                url=url,
                folder_name=folder_name,
                chapter_title=chapter_title,
                chapter_index=ch_index,
                pid=r.pid,
                original_text=r.original,
                translated_text=new_trans.strip(),
                status="staged",
                created_at=now,
                promoted_at=None
            )
            db.add(q_item)
            ch_staged += 1
            
        db.commit()
        total_staged += ch_staged
        episodes_processed += 1
        print(f"  ✅ {ch_staged}개 문단 교정본 적재 완료 (누적 {total_staged}개)")
        
        # RPM 매너 휴식 (1.2초)
        time.sleep(1.2)
        
    print("\n==========================================")
    print("🎉 전체 작업 완료!")
    print(f"- 처리된 회차: {episodes_processed}/{len(TARGET_EPISODES)}")
    print(f"- 특별적재큐 적재 완료 문단 수: {total_staged}개")
    print(f"- 적용 Batch ID: {batch_id}")
    print("==========================================")
    db.close()

if __name__ == "__main__":
    run_batch_repair()
