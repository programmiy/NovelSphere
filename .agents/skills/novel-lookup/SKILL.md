---
name: novel-lookup
description: >-
  Use when the user asks about a Japanese web novel by title or URL to check
  LANOVEL DB translation status, serialization/completion status, and plot summary.
---

# Web Novel Lookup Guidelines

## 1. True Completion vs. Long-Hiatus Cutoff (2+ Years)
- Check platform status, latest episode dates, **and the actual final chapter/postscript text** before judging completion—some authors finish a story without changing the platform tag from `連載中` (ongoing) to `完結` (completed).
- If the work is **genuinely incomplete**—or has an **announced sequel/next part**—and has had **no updates for 2 years or more**, report **only the serialization/hiatus status (including when it stopped)**. Omit DB holdings, plot summaries, and character lists.

## 2. Standard Output (Completed or Active Serializations)
1. **내 DB(LANOVEL) 보유·번역 여부**: Query `server/translations.db`, backup DB, and `logs/app.log` strictly in read-only mode (`?mode=ro`).
2. **연재 및 완결·출하 여부**: Report platform status (noting if it is effectively complete despite an unedited `連載中` tag), total episodes, commercial adaptations, and—if present—include the exact **episode number and original title of postscripts (후기) and after-stories (후일담)** only (do not list epilogue or spin-off episode titles).
3. **작품 줄거리 및 핵심 내용 요약**: Verify actual chapter text before summarizing characters, plot progression, and ending.
