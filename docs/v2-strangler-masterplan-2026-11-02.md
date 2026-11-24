# LANOVEL V2 전체 스트랭글러(Strangler) 현대화 마스터플랜

> **문서 목적**: 1인 사용자의 극상 라노벨 번역 & 독서 경험을 위해, 불필요한 엔터프라이즈 오버엔지니어링을 배제하고 기존 시스템(V1)의 무중단 일상을 100% 보장하면서 4대 레거시를 점진적으로 도려내어 V2로 완전 전환하는 스트랭글러(Strangler Fig) 실행 계획을 정의합니다.  
> **상세 마스터플랜 경로**: [V2_STRANGLER_MASTERPLAN.md](file:///c:/LANOVEL/v2_modernization_plan/V2_STRANGLER_MASTERPLAN.md)  
> **작성 일자**: 2026-11-02  

---

## 4대 레거시 청산 및 V2 흡수 요약

1. **[번역 엔진]** 크롬 확장(`extension/`) 화면 감시 → **Playwright 스텔스 무인 자율 워커** (PC 화면 없이 24시간 자율 완역)
2. **[프론트엔드]** 바닐라 DOM 조작 7개 JS 스파게티 → **Svelte 원문/번역 듀얼 뷰어 대시보드** (가상 스크롤로 100만 행 렉 제로)
3. **[데이터 안전]** SQLite 동시 락 & AI 파괴 공포 → **libSQL 단일 로컬 파일 + 1초 타임머신(PITR)** (실수 시 1초 롤백)
4. **[모바일 싱크]** 수동 zlib 팩 덤프 전송 → **Local-First 무의식 실시간 자동 싱크** (동기화 버튼 영구 폐지)

상세 4단계 실행 절차 및 안전 규칙은 `v2_modernization_plan/V2_STRANGLER_MASTERPLAN.md`를 참조하십시오.
