/**
 * LitRPG 상태창·감정·프로필 블록 감지기, 0-RPD 수치 오기 감지기, 회차 간 스탯 Diff 계산기.
 * server/services/status_window_service.py 와 1:1 동일 규칙을 구현한 순수 ES Module 입니다.
 */

export const MAX_FRAMED_BLOCK_LEN = 45;
export const MAX_UNFRAMED_BLOCK_LEN = 50;
export const MAX_CONTINUATION_RUN = 12;
export const MAX_CONTINUATION_LEN = 60;
export const MAX_THREAD_BLOCK_LEN = 60;
export const MAX_CHAT_BLOCK_LEN = 60;
export const MAX_LETTER_BLOCK_LEN = 35;

const BORDER_CHARS = new Set(
  '=-─━―_*~□■◇◆△▲▽▼○●★☆+|｜※#/┏┓┗┛┌┐└┘╔╗╚╝╭╮╰╯═║'.split('')
);

const ELLIPSIS_ONLY_RE = /^[.…・·•\s]+$/;
const URL_SCHEME_RE = /https?:\/\//i;
const TIME_OR_RATIO_START_RE = /^\d+\s*:\s*\d+/;
const PURE_DIGITS_RE = /^\d+$/;

const BRACKET_KV_TOKEN_RE = /[【［]([^【】［］\r\n]{1,28})[】］]\s*(?::\s*)?/g;
const ENTITY_HEADER_PREFIX_RE = /^[◆◇■□▼▽★☆◎●▶▷]+/;
const BRACKET_HEADER_RE = /^[【［\[『〈《]([^】］\]』〉》\r\n]{1,36})[】］\]』〉》]$/;
const SECTION_ONLY_RE = /^[【［\[]([^】］\]\r\n]{1,24})[】］\]]$/;
const LEADING_BULLET_RE = /^[・·•\-*]+\s*/;

const QUEST_HINT_RE =
  /(?:의뢰서|의뢰|퀘스트|공고|지명\s*수배|현상\s*수배|수배서|게시판|모집|미션|依頼書|依頼|クエスト|指名手配|賞金首|quest|bounty)/i;
const THREAD_HINT_RE =
  /(?:스레|게시판|코멘트|댓글|채널|생방송|방송|スレ|掲示板|コメント|実況|配信|BBS)/i;
const CHAT_HINT_RE =
  /(?:채팅|메시지|메신저|그룹톡|단톡|톡|염화|통신|チャット|メッセージ|トーク|chat)/i;
const LETTER_HINT_RE =
  /(?:편지|서한|서신|왕명|포고|조서|유서|초대장|안내장|手紙|書簡|招待状)/i;

const HEADER_HINT_RE =
  /(?:스테이터스|상태창|상태|감정\s*결과|감정|프로필|자기소개|능력치|스킬\s*일람|스탯|카드|정보|의뢰서|의뢰|퀘스트|지명\s*수배|현상\s*수배|수배서|스레|게시판|채팅|메신저|서한|서신|편지|왕명|포고|조서|초대장|ステータス|鑑定結果|鑑定|プロフィール|自己紹介|依頼書|依頼|クエスト|スレ|掲示板|チャット|手紙|書簡|status|profile|appraisal|quest|bounty|chat)/i;
const HEADER_HINT_FULL_RE =
  /^(?:스테이터스|상태창|상태|감정\s*결과|감정|프로필|자기소개|능력치|스킬\s*일람|스탯|카드|정보|의뢰서|의뢰|퀘스트|지명\s*수배|현상\s*수배|수배서|스레|게시판|채팅|메신저|서한|서신|편지|왕명|포고|조서|초대장|ステータス|鑑定結果|鑑定|プロフィール|自己紹介|依頼書|依頼|クエスト|スレ|掲示板|チャット|手紙|書簡|status|profile|appraisal|quest|bounty|chat)$/i;
const BARE_HEADER_RE =
  /^(?:스테이터스|상태창|감정\s*결과|감정|프로필|능력치|자기소개|스킬\s*일람|의뢰서|길드\s*의뢰서|퀘스트|서한|편지|왕명서|채팅|스레드|ステータス|鑑定結果|プロフィール|依頼書|クエスト|手紙|書簡|掲示板|STATUS|PROFILE|APPRAISAL|QUEST)(?:\s*[:\-]?\s*)$/i;
const APPRAISAL_HINT_RE = /(?:감정|아이템|무기|장비|마도구|아티팩트|鑑定|appraisal)/i;
const PROFILE_HINT_RE = /(?:프로필|자기소개|소개\s*카드|プロフィール|自己紹介|profile)/i;

const THREAD_TIME_PREFIX_RE = /^\d{1,2}\s*:\s*\d{2}(?:\s|$|경|분|쯤)/;
const THREAD_POST_COLON_RE = /^(\d{1,5}):(?:\s+([^\r\n]{1,42})|(?![0-9\s])([^\r\n]{1,42}))$/;
const THREAD_POST_SPACE_RE =
  /^(\d{1,5})\s+((?:무명|익명|이름\s*없음|바람이\s*불면|유저|시청자|모험가|학생|주민|관리자|스레주|작성자|名無し|匿名|通りすがり|モブ|ＩＤ|ID).*)$/i;
const THREAD_REPLY_ANCHOR_RE = /^(?:>>|≫)\s*(\d{1,5}(?:\s*[-~〜,]\s*\d{1,5})*)(?:\s+(.*))?$/;
const THREAD_TIME_AUTHOR_FALSE_RE = /^\d+\s*(?:시|분|초|시간|년|월|일|회|화|번|할|원|엔|\/|:)/;

const CHAT_INLINE_RE = /^[《【]([^《》【】:：\r\n]{1,20})\s*:\s*(.+?)[》】](?:\s*(\d{1,2}:\d{2}))?$/;
const CHAT_SPEAKER_ONLY_RE = /^《([^《》【】:：\r\n]{1,24})》$/;
const CHAT_BUBBLE_RE = /^『([^』\r\n]+?)』(?:\s*(\d{1,2}:\d{2}))?$/;
const CHAT_SYSTEM_RE =
  /^【(?:메시지|전송|수신|발신|부재중|통화|읽음|사진|이미지|스탬프|입장|퇴장|초대|차단|그룹|알림|시스템|メッセージ|着信|発信|不在着信|既読|スタンプ|画像)[^】\r\n]{0,40}】(?:\s*(\d{1,2}:\d{2}))?$/;

const LETTER_SALUTATION_RE =
  /^(?:배계|근계|삼가\s*아룁니다|경애하는\s+.{1,30}(?:께|에게|귀하|전하|폐하|각하)|친애하는\s+.{1,30}(?:께|에게|귀하|님)|사랑하는\s+.{1,30}(?:께|에게)|존경하는\s+.{1,30}(?:께|에게|귀하)|拝啓|謹啓|親愛なる)(?:\s|[,.]|$)/;
const LETTER_CLOSING_RE =
  /(?:경구|배상|올림|드림|보냄|전함|친애를\s*담아|경의를\s*표하며|敬具|謹白|かしこ|草々|親愛を込めて)[.。]?$/;
const LETTER_FROM_SHORT_RE = /(?:로부터|より)[.。]?$/;
const LETTER_PS_RE = /^(?:추신|P\.?\s*S\.?|追伸|덧붙임)\s*[:：]/i;

const SENTENCE_END_PUNCT_RE = /(?:[。.!?…~][a-zA-Z0-9\s]*$|……|\.\.\.)/;
const KOREAN_PROSE_ENDING_RE =
  /(?:입니다|습니다|ㅂ니다|했다|였다|이다|있다|없다|된다|한다|갔다|왔다|봤다|한다네|라네|구나|잖아|거든|군요|네요|해요|돼요|할까|일까|인가요|나요|라니|다니|다니요|걸요|건가|인가)\s*[.!?~a-zA-Z]*$/;

const RUBY_ANGLE_STRIP_RE = /《[^《》\r\n]*》/g;
const BOUTEN_PAREN_STRIP_RE = /[（(][・·•丶﹅]+[）)]/g;
const THOUSANDS_COMMA_RE = /(?<=\d),(?=\d{3}(?!\d))/g;
const NUMBER_TOKEN_RE = /\d+(?:\.\d+)?/g;
const CJK_NUMERAL_RE = /[一二三四五六七八九十百千万億兆零〇]/;

const ENTITY_MODIFIER_PAREN_RE =
  /\s*[(\[（【]\s*(?:before|after|전|후|前|後|구|신|초기|현재|\d+)\s*[)\]）】]\s*$/i;
const PAREN_CONTENT_RE = /\([^)]*\)/g;
const KEY_HAS_LETTER_RE = /[가-힣a-zA-Z\u3040-\u30FF\u4E00-\u9FFF]/;
const KEY_BAD_PUNCT_RE = /[。.!?「」『』,…]/;

const ENTITY_NAME_KEYS = new Set([
  '이름', '성명', '명칭', '개체명', '진명', 'name', '名前',
]);

const LIST_KEYS = new Set([
  '스킬', '고유 스킬', '특수 스킬', '통상 스킬', '내성 스킬', '레어 스킬',
  '기능 스킬', '직종 스킬', '유니크 스킬', '엑스트라 스킬', '패시브 스킬', '액티브 스킬',
  '패시브', '액티브', '마법', '어빌리티', '아츠', '기프트', '특성', '칭호',
  '장비', '무기', '방어구', '장신구', '소지품', '아이템', '가호', '축복', '권속',
  'skills', 'skill', 'titles', 'equipment', 'items',
  'スキル', '固有スキル', '特殊スキル', '通常スキル', '耐性スキル', 'レアスキル',
  '職種スキル', '称号', '装備', '特性', '魔法',
]);

const QUEST_LONG_KEYS = new Set([
  '의뢰 내용', '보수', '보상', '달성 조건', '실패 조건', '참고 사항',
  '依頼内容', '報酬', '達成条件', '失敗条件',
]);

const QUEST_CORE_KEYS = new Set([
  ...QUEST_LONG_KEYS,
  '의뢰명', '의뢰인', '의뢰처', '발주처', '기한', '마감', '마감일',
  '토벌 대상', '권장 랭크', '의뢰 랭크', '의뢰 등급', '발신', '수신', '제목',
  '依頼名', '依頼主', '依頼人', '期限', '討伐対象', '推奨ランク', '依頼ランク',
]);

const LONG_VALUE_KEYS = new Set([
  ...LIST_KEYS,
  ...QUEST_LONG_KEYS,
  '상세', '설명', '효과', '비고', '내용', '정보', '특기', '퍼스낼리티', '성격',
  '좋아하는 것', '싫어하는 것', '반 친구들에게 한마디', '한마디', '소속', '지위',
  'detail', 'description', 'effect', 'personality',
  '詳細', '説明', '効果', '備考', 'パーソナリティ', '好きなもの', '嫌いなもの', '地位',
]);

const KNOWN_KEYS = new Set([
  ...ENTITY_NAME_KEYS,
  ...LONG_VALUE_KEYS,
  ...QUEST_CORE_KEYS,
  '성별', '나이', '연령', '신장', '키', '체중', '몸무게', '쓰리 사이즈', '쓰리사이즈',
  '생년월일', '생일', '출신', '출신 중', '계급', '작위', '직위', '종족', '직업', '직종',
  '클래스', '메인 직업', '서브 직업', '메인 좁', '서브 좁', '이명', '별명',
  '상태', '컨디션', '배드 스테이터스', '상태이상', '제작자', '제작', '품질',
  '레어도', '희귀도', '등급', '랭크', '탐색 자격', '자격', '취미', '종합 평가', '평가',
  '전투력', '위험도', '현상금', '소지금', '골드', '속성', '적성', '동료', '파티',
  '계약', '저주', '업', '카르마',
  '레벨', 'lv', 'level', 'hp', 'mp', 'sp', 'str', 'vit', 'agi', 'dex',
  'int', 'mnd', 'luk', 'atk', 'def', 'spd', 'exp', '경험치', '체력', '생명력',
  '마력', '마나', '기력', '스태미나', '근력', '완력', '힘', '내구', '내구력',
  '체질', '민첩', '민첩성', '속도', '재주', '손재주', '기용', '지능', '지력', '마공',
  '정신', '정신력', '운', '행운', '매력', '무용', '통솔', '내정',
  '공격', '공격력', '방어', '방어력', '마법 공격력', '마법 방어력', '회피', '명중',
  '치명타', '크리티컬', '숙련도', '능력치', '스탯', '포인트', '스탯 포인트',
  '스킬 포인트', '남은 포인트',
  'race', 'job', 'class', 'rank', 'age', 'gender', 'sex', 'status', 'maker',
  '種族', '職業', '職種', '年齢', '性別', '身長', '体重', 'スリーサイズ',
  'レベル', '総合評価', '筋力', '耐久力', '敏捷度', '器用度', '魔力', '精神力', '幸運',
  '武勇', '統率', '知力', '内政', '魅力', '熟練度', '探索資格', 'バッドステータス',
  '制作者', '出身中', '趣味',
]);

const KNOWN_KEY_SUFFIXES = [
  '내성', '스킬', '마법', '공격력', '방어력', '포인트', '랭크', '등급',
  '레벨', '적성', '보정', '저항', '경험치', '스테이터스', '파라미터',
  '자격', '사이즈', '한마디', '耐性', 'スキル', '魔法',
];

const RANK_ORDER = {
  'G-': 1, G: 2, 'G+': 3,
  'F-': 4, F: 5, 'F+': 6,
  'E-': 7, E: 8, 'E+': 9,
  'D-': 10, D: 11, 'D+': 12,
  'C-': 13, C: 14, 'C+': 15,
  'B-': 16, B: 17, 'B+': 18,
  'A-': 19, A: 20, 'A+': 21,
  AA: 22, AAA: 23,
  'S-': 24, S: 25, 'S+': 26,
  'SS-': 27, SS: 28, 'SS+': 29,
  'SSS-': 30, SSS: 31, 'SSS+': 32,
  EX: 35,
};

export function normalizeNfkc(text) {
  if (!text) return '';
  return String(text).normalize('NFKC');
}

function normKeyForLookup(key) {
  let k = normalizeNfkc(key || '').trim();
  k = k.replace(LEADING_BULLET_RE, '');
  k = k.replace(/^[【】\[\]［］]+|[【】\[\]［］]+$/g, '');
  k = k.replace(/\s+/g, ' ').trim().toLowerCase();
  return k;
}

export function isKnownStatusKey(key) {
  const norm = normKeyForLookup(key);
  if (!norm) return false;
  if (KNOWN_KEYS.has(norm)) return true;
  const strippedParen = norm.replace(PAREN_CONTENT_RE, '').replace(/\s+/g, ' ').trim();
  if (strippedParen && KNOWN_KEYS.has(strippedParen)) return true;
  const compact = strippedParen.replace(/\s+/g, '');
  if (KNOWN_KEYS.has(compact)) return true;
  return KNOWN_KEY_SUFFIXES.some((suf) => compact.endsWith(suf));
}

function isListKey(key) {
  const norm = normKeyForLookup(key);
  if (LIST_KEYS.has(norm)) return true;
  const compact = norm.replace(/\s+/g, '');
  return ['스킬', '칭호', '장비', '특성', '마법', '아이템', '소지품', '권속', 'スキル'].some((s) =>
    compact.endsWith(s)
  );
}

function isLongValueKey(key) {
  const norm = normKeyForLookup(key);
  if (LONG_VALUE_KEYS.has(norm)) return true;
  const strippedParen = norm.replace(PAREN_CONTENT_RE, '').replace(/\s+/g, ' ').trim();
  return LONG_VALUE_KEYS.has(strippedParen) || isListKey(norm);
}

export function isBorderLine(text) {
  const raw = String(text || '').trim();
  if (!raw) return false;
  const norm = normalizeNfkc(raw).trim();
  if (ELLIPSIS_ONLY_RE.test(norm)) return false;
  const nonSpace = norm.replace(/\s+/g, '');
  if (nonSpace.length < 3) return false;
  for (const ch of nonSpace) {
    if (!BORDER_CHARS.has(ch)) return false;
  }
  return true;
}

export function isDialogueLine(text) {
  const raw = String(text || '').trim();
  if (!raw) return false;
  const first = raw[0];
  if ('「」"\'“‘'.includes(first)) return true;
  if (first === '『') {
    return !(BRACKET_HEADER_RE.test(raw) && HEADER_HINT_RE.test(raw));
  }
  return false;
}

export function isSectionLine(text) {
  const raw = String(text || '').trim();
  if (!raw || isDialogueLine(raw)) return false;
  if (ENTITY_HEADER_PREFIX_RE.test(raw)) {
    const body = raw.replace(ENTITY_HEADER_PREFIX_RE, '').trim();
    return body.length >= 1 && body.length <= 40 && !SENTENCE_END_PUNCT_RE.test(body);
  }
  const m = raw.match(SECTION_ONLY_RE);
  if (m) {
    const inner = m[1].trim();
    return Boolean(inner) && !PURE_DIGITS_RE.test(inner);
  }
  return false;
}

export function isHeaderLine(text) {
  const raw = String(text || '').trim();
  if (!raw || raw.length > 45 || isDialogueLine(raw) || isBorderLine(raw)) return false;
  if (ENTITY_HEADER_PREFIX_RE.test(raw)) {
    const body = raw.replace(ENTITY_HEADER_PREFIX_RE, '').trim();
    return body.length >= 1 && body.length <= 40 && !SENTENCE_END_PUNCT_RE.test(body);
  }
  const m = raw.match(BRACKET_HEADER_RE);
  if (m) {
    return HEADER_HINT_RE.test(m[1].trim());
  }
  return BARE_HEADER_RE.test(normalizeNfkc(raw));
}

function validateKvKey(rawKey) {
  let key = String(rawKey || '').replace(LEADING_BULLET_RE, '').replace(/\s+/g, ' ').trim();
  if (!key || key.length > 28) return null;
  if (PURE_DIGITS_RE.test(key)) return null;
  if (/https?$/i.test(key)) return null;
  const outsideParen = key.replace(PAREN_CONTENT_RE, '');
  if (KEY_BAD_PUNCT_RE.test(outsideParen)) return null;
  if (!KEY_HAS_LETTER_RE.test(key)) return null;
  return key;
}

function cleanKvValue(rawVal) {
  return String(rawVal || '').replace(/\s+/g, ' ').trim();
}

function splitColonSingle(segment) {
  const idx = segment.indexOf(':');
  if (idx <= 0) return null;
  if (segment.slice(idx, idx + 3) === '://') return null;
  const rawKey = segment.slice(0, idx).trim();
  const rawVal = segment.slice(idx + 1).trim();
  const key = validateKvKey(rawKey);
  if (!key) return null;
  if (rawVal && PURE_DIGITS_RE.test(rawKey[rawKey.length - 1]) && PURE_DIGITS_RE.test(rawVal[0])) {
    return null;
  }
  const maxLen = isLongValueKey(key) ? 320 : 140;
  if (rawVal.length > maxLen) return null;
  return { key, value: cleanKvValue(rawVal) };
}

function splitInlineMultiColon(segment) {
  const colonPositions = [];
  const re = /:(?!\/\/)/g;
  let m;
  while ((m = re.exec(segment)) !== null) {
    colonPositions.push(m.index);
  }
  if (colonPositions.length <= 1) {
    const single = splitColonSingle(segment);
    return single ? [single] : null;
  }

  const firstKey = validateKvKey(segment.slice(0, colonPositions[0]).trim());
  if (!firstKey) return null;
  if (isLongValueKey(firstKey) && segment.length > 90) {
    const single = splitColonSingle(segment);
    return single ? [single] : null;
  }

  const boundaries = [];
  for (let idxM = 0; idxM < colonPositions.length; idxM++) {
    const cpos = colonPositions[idxM];
    if (idxM === 0) {
      boundaries.push([0, cpos, firstKey]);
      continue;
    }
    const prevColon = colonPositions[idxM - 1];
    const between = segment.slice(prevColon + 1, cpos);
    const candM2 = between.match(/(?:^|\s)([^\s:]{1,12}\s+[^\s:]{1,12})\s*$/);
    const candM1 = between.match(/(?:^|\s)([^\s:]{1,16})\s*$/);

    let chosenStart = null;
    let chosenKey = null;
    if (candM2) {
      const k2 = validateKvKey(candM2[1]);
      if (k2 && isKnownStatusKey(k2)) {
        const leadingSpace = candM2[0].length - candM2[0].trimStart().length;
        chosenStart = prevColon + 1 + candM2.index + leadingSpace;
        chosenKey = k2;
      }
    }
    if (chosenKey === null && candM1) {
      const k1 = validateKvKey(candM1[1]);
      if (k1) {
        const leadingSpace = candM1[0].length - candM1[0].trimStart().length;
        const startInBetween = candM1.index + leadingSpace;
        const prefixBeforeK1 = between.slice(0, startInBetween);
        if (
          isKnownStatusKey(k1) ||
          /\s{2,}$/.test(prefixBeforeK1) ||
          (idxM === 1 && prefixBeforeK1.trim())
        ) {
          chosenStart = prevColon + 1 + startInBetween;
          chosenKey = k1;
        }
      }
    }
    if (chosenKey !== null && chosenStart !== null) {
      boundaries.push([chosenStart, cpos, chosenKey]);
    }
  }

  if (boundaries.length <= 1) {
    const single = splitColonSingle(segment);
    return single ? [single] : null;
  }

  const pairs = [];
  for (let bIdx = 0; bIdx < boundaries.length; bIdx++) {
    const [, cpos, key] = boundaries[bIdx];
    const valEnd = bIdx + 1 < boundaries.length ? boundaries[bIdx + 1][0] : segment.length;
    const val = cleanKvValue(segment.slice(cpos + 1, valEnd));
    const maxLen = isLongValueKey(key) ? 320 : 140;
    if (val.length > maxLen) return null;
    pairs.push({ key, value: val });
  }
  return pairs;
}

export function parseKeyValueLine(text) {
  const raw = String(text || '').trim();
  if (!raw || isDialogueLine(raw) || isBorderLine(raw)) return [];

  const norm = normalizeNfkc(raw).trim();
  if (TIME_OR_RATIO_START_RE.test(norm) || URL_SCHEME_RE.test(norm)) return [];

  const bracketMatches = [];
  BRACKET_KV_TOKEN_RE.lastIndex = 0;
  let bm;
  while ((bm = BRACKET_KV_TOKEN_RE.exec(norm)) !== null) {
    bracketMatches.push({ index: bm.index, end: bm.index + bm[0].length, raw: bm[0], inner: bm[1] });
  }
  if (bracketMatches.length > 0 && bracketMatches[0].index === 0) {
    if (
      bracketMatches.length === 1 &&
      !norm.slice(bracketMatches[0].end).trim() &&
      !bracketMatches[0].raw.includes(':')
    ) {
      return [];
    }
    const pairs = [];
    for (let idxB = 0; idxB < bracketMatches.length; idxB++) {
      const m = bracketMatches[idxB];
      const key = validateKvKey(m.inner);
      if (!key) return [];
      const valEnd = idxB + 1 < bracketMatches.length ? bracketMatches[idxB + 1].index : norm.length;
      const val = cleanKvValue(norm.slice(m.end, valEnd).trim().replace(/\/+$/, ''));
      const maxLen = isLongValueKey(key) ? 320 : 140;
      if (val.length > maxLen) return [];
      pairs.push({ key, value: val });
    }
    return pairs;
  }

  if (norm.includes('/') && !URL_SCHEME_RE.test(norm)) {
    const parts = norm.split('/').map((p) => p.trim()).filter(Boolean);
    if (parts.length >= 2 && parts.every((p) => p.includes(':'))) {
      const allPairs = [];
      let validAll = true;
      for (const part of parts) {
        const sub = splitInlineMultiColon(part);
        if (!sub) {
          validAll = false;
          break;
        }
        allPairs.push(...sub);
      }
      if (validAll && allPairs.length > 0) return allPairs;
    }
  }

  if (!norm.includes(':')) return [];
  return splitInlineMultiColon(norm) || [];
}

export function isContinuationLine(text, activeListKey) {
  if (!activeListKey) return false;
  const raw = String(text || '').trim();
  if (!raw || raw.length > MAX_CONTINUATION_LEN) return false;
  if (isBorderLine(raw) || isDialogueLine(raw) || isHeaderLine(raw) || isSectionLine(raw)) return false;
  if (parseKeyValueLine(raw).length > 0) return false;
  if (SENTENCE_END_PUNCT_RE.test(raw) || raw.includes('……') || raw.includes('...')) return false;
  if (KOREAN_PROSE_ENDING_RE.test(raw)) return false;
  return true;
}

function stripRubyTokens(text) {
  return String(text || '')
    .replace(RUBY_ANGLE_STRIP_RE, '')
    .replace(BOUTEN_PAREN_STRIP_RE, '');
}

function extractNumberTokens(text) {
  const norm = normalizeNfkc(text).replace(THOUSANDS_COMMA_RE, '');
  return norm.match(NUMBER_TOKEN_RE) || [];
}

function arraysEqual(a, b) {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

function isSubMultiset(sub, sup) {
  const counts = new Map();
  for (const x of sup) counts.set(x, (counts.get(x) || 0) + 1);
  for (const x of sub) {
    const cur = counts.get(x) || 0;
    if (cur <= 0) return false;
    counts.set(x, cur - 1);
  }
  return true;
}

export function detectNumericDrift(original, translated) {
  const orig = String(original || '').trim();
  const trans = String(translated || '').trim();
  if (!orig || !trans) {
    return { has_drift: false, original_numbers: [], translated_numbers: [] };
  }
  const origBase = extractNumberTokens(stripRubyTokens(orig));
  if (origBase.length === 0) {
    return { has_drift: false, original_numbers: [], translated_numbers: [] };
  }
  const transBase = extractNumberTokens(stripRubyTokens(trans));
  if (arraysEqual(origBase, transBase)) {
    return { has_drift: false, original_numbers: origBase, translated_numbers: transBase };
  }
  const origAll = extractNumberTokens(orig);
  const transAll = extractNumberTokens(trans);
  if (arraysEqual(origAll, transAll) || arraysEqual(origBase, transAll)) {
    return { has_drift: false, original_numbers: origBase, translated_numbers: transAll };
  }
  if (CJK_NUMERAL_RE.test(orig) && isSubMultiset(origBase, transBase)) {
    return { has_drift: false, original_numbers: origBase, translated_numbers: transBase };
  }
  return {
    has_drift: true,
    original_numbers: origBase,
    translated_numbers: transBase,
  };
}

export function extractEntityKey(header, pairs) {
  for (const pair of pairs || []) {
    if (ENTITY_NAME_KEYS.has(normKeyForLookup(pair.key || ''))) {
      let rawVal = String(pair.value || '').replace(RUBY_ANGLE_STRIP_RE, '').replace(/[｜|]/g, '').trim();
      if (rawVal) {
        const normKey = normalizeNfkc(rawVal).replace(/\s+/g, '').toLowerCase();
        return [rawVal, normKey];
      }
    }
  }

  const hdr = String(header || '').trim();
  if (hdr && ENTITY_HEADER_PREFIX_RE.test(hdr)) {
    let label = hdr
      .replace(ENTITY_HEADER_PREFIX_RE, '')
      .replace(RUBY_ANGLE_STRIP_RE, '')
      .replace(/[｜|]/g, '')
      .trim()
      .replace(ENTITY_MODIFIER_PAREN_RE, '')
      .trim();
    if (label && !HEADER_HINT_FULL_RE.test(label)) {
      const normKey = normalizeNfkc(label).replace(/\s+/g, '').toLowerCase();
      return [label, normKey];
    }
  }
  return ['', ''];
}

function splitListValues(rawVal) {
  const val = String(rawVal || '').trim();
  if (!val || val === '없음' || val === 'なし' || val === '-' || val === '—' || val === '없다') {
    return [];
  }
  const angleMatches = [...val.matchAll(/《([^《》\r\n]+)》/g)].map((m) => m[1].trim()).filter(Boolean);
  if (angleMatches.length > 0 && !val.replace(RUBY_ANGLE_STRIP_RE, '').replace(/[｜|]/g, '').trim()) {
    return angleMatches;
  }

  const parts = [];
  let buf = '';
  let depth = 0;
  for (const ch of val) {
    if ('(（[【《'.includes(ch)) depth += 1;
    else if (')）]】》'.includes(ch)) depth = Math.max(0, depth - 1);
    if (depth === 0 && (ch === ',' || ch === '、' || ch === '/')) {
      const item = buf.trim();
      if (item) parts.push(item);
      buf = '';
    } else {
      buf += ch;
    }
  }
  const tail = buf.trim();
  if (tail) parts.push(tail);

  if (parts.length === 1 && /[\u3000 ]{2,}/.test(parts[0])) {
    const sub = parts[0].split(/[\u3000 ]{2,}/).map((s) => s.trim()).filter(Boolean);
    if (sub.length > 1) return sub;
  }
  return parts;
}

function rowDisplayText(row) {
  const trans = String(row.translated || '').trim();
  if (trans) return trans;
  return String(row.original || '').trim();
}

function inferBlockKind(title, pairs) {
  const keys = new Set((pairs || []).map((p) => normKeyForLookup(p.key || '')));
  const combatCore = ['hp', 'mp', 'sp', '레벨', 'lv', 'level', '근력', '민첩', '민첩성', '마력', '내구력', '고유 스킬', '통상 스킬', '내성 스킬'];
  const hasCombatCore = combatCore.some((k) => keys.has(k));

  const profileKeys = ['취미', '생년월일', '생일', '좋아하는 것', '싫어하는 것', '반 친구들에게 한마디', '한마디', '퍼스낼리티', '출신 중', '쓰리 사이즈', '쓰리사이즈'];
  if (PROFILE_HINT_RE.test(title || '') || (profileKeys.some((k) => keys.has(k)) && !hasCombatCore)) {
    return 'profile';
  }
  if (!hasCombatCore) {
    let questHits = 0;
    for (const k of keys) {
      if (QUEST_CORE_KEYS.has(k)) questHits += 1;
    }
    if (QUEST_HINT_RE.test(title || '') || questHits >= 2) {
      return 'quest';
    }
  }
  const appraisalKeys = ['상세', '제작자', '제작', '품질', '효과'];
  const charKeys = ['hp', 'mp', '레벨', 'lv', '종족', '직업', '직종'];
  if (APPRAISAL_HINT_RE.test(title || '') || (appraisalKeys.some((k) => keys.has(k)) && !charKeys.some((k) => keys.has(k)))) {
    return 'appraisal';
  }
  return 'status';
}

function parseThreadPostHeader(text) {
  const raw = String(text || '').trim();
  if (!raw || raw.length > 55 || isBorderLine(raw) || isDialogueLine(raw)) return null;
  const norm = normalizeNfkc(raw).trim();
  if (THREAD_TIME_PREFIX_RE.test(norm)) return null;
  const mColon = norm.match(THREAD_POST_COLON_RE);
  if (mColon) {
    const postNo = mColon[1];
    const author = String(mColon[2] !== undefined ? mColon[2] : (mColon[3] || '')).trim();
    if (!author || KOREAN_PROSE_ENDING_RE.test(author) || THREAD_TIME_AUTHOR_FALSE_RE.test(author)) {
      return null;
    }
    return { post_no: postNo, speaker: author };
  }
  if (norm.length <= 45) {
    const mSp = norm.match(THREAD_POST_SPACE_RE);
    if (mSp) return { post_no: mSp[1], speaker: mSp[2].trim() };
  }
  return null;
}

function parseThreadReplyAnchor(text) {
  const norm = normalizeNfkc(String(text || '').trim());
  if (!norm || isDialogueLine(norm)) return null;
  const m = norm.match(THREAD_REPLY_ANCHOR_RE);
  return m ? m[1].trim() : null;
}

function parseChatInline(text) {
  const raw = String(text || '').trim();
  if (!raw || isBorderLine(raw) || isDialogueLine(raw)) return null;
  const norm = normalizeNfkc(raw);
  const m = norm.match(CHAT_INLINE_RE);
  if (!m) return null;
  const speaker = m[1].trim();
  if (!speaker || isKnownStatusKey(speaker) || HEADER_HINT_FULL_RE.test(speaker)) return null;
  return {
    speaker,
    message: m[2].trim(),
    timestamp_label: (m[3] || '').trim(),
  };
}

function parseChatSpeakerOnly(text) {
  const raw = String(text || '').trim();
  const m = raw.match(CHAT_SPEAKER_ONLY_RE);
  if (!m) return null;
  const speaker = m[1].trim();
  if (
    !speaker ||
    HEADER_HINT_RE.test(speaker) ||
    SENTENCE_END_PUNCT_RE.test(speaker) ||
    TIME_OR_RATIO_START_RE.test(normalizeNfkc(speaker))
  ) {
    return null;
  }
  return speaker;
}

function parseChatBubble(text) {
  const raw = String(text || '').trim();
  const m = raw.match(CHAT_BUBBLE_RE);
  if (!m) return null;
  return { message: m[1].trim(), timestamp_label: (m[2] || '').trim() };
}

function parseChatSystem(text) {
  const norm = normalizeNfkc(String(text || '').trim());
  const m = norm.match(CHAT_SYSTEM_RE);
  return m ? (m[1] || '').trim() : null;
}

function isLetterSalutation(text) {
  const raw = String(text || '').trim();
  if (!raw || raw.length > 55 || isBorderLine(raw) || isDialogueLine(raw)) return false;
  return LETTER_SALUTATION_RE.test(raw);
}

function isLetterClosing(text) {
  const raw = String(text || '').trim();
  if (!raw || raw.length > 80 || isDialogueLine(raw)) return false;
  if (LETTER_CLOSING_RE.test(raw)) return true;
  if (raw.length <= 45 && LETTER_FROM_SHORT_RE.test(raw)) return true;
  return false;
}

function isLetterSignatureCandidate(text) {
  const raw = String(text || '').trim();
  if (!raw || raw.length > 42 || isBorderLine(raw) || isDialogueLine(raw)) return false;
  if (SENTENCE_END_PUNCT_RE.test(raw) || raw.includes('……') || raw.includes('...')) return false;
  if (KOREAN_PROSE_ENDING_RE.test(raw)) return false;
  return true;
}

function finalizeBlock(blockIndex, startIdx, endIdx, framed, rawRows, rowMetas) {
  const allPairs = [];
  const statsMap = {};
  const listMap = {};
  let headerText = '';
  let driftCount = 0;
  const builtRows = [];

  for (let idx = 0; idx < rawRows.length; idx++) {
    const row = rawRows[idx];
    const meta = rowMetas[idx];
    const rtype = meta.row_type;
    const pairs = meta.pairs || [];
    const drift = detectNumericDrift(row.original || '', row.translated || '');
    if (drift.has_drift) driftCount += 1;

    const disp = rowDisplayText(row);
    if (rtype === 'header' && !headerText) {
      headerText = disp;
    }
    if (rtype === 'kv') {
      for (const p of pairs) {
        allPairs.push(p);
        if (isListKey(p.key)) {
          const items = splitListValues(p.value);
          if (!listMap[p.key]) listMap[p.key] = [];
          for (const it of items) {
            if (!listMap[p.key].includes(it)) listMap[p.key].push(it);
          }
        } else {
          statsMap[p.key] = p.value;
        }
      }
    } else if (rtype === 'section') {
      const secName = meta.section_name || disp.replace(/^[【】\[\]［］]+|[【】\[\]［］]+$/g, '');
      if (isListKey(secName) && !listMap[secName]) {
        listMap[secName] = [];
      }
    } else if (rtype === 'continuation') {
      const targetK = meta.list_key || '';
      if (targetK && disp) {
        if (!listMap[targetK]) listMap[targetK] = [];
        if (!listMap[targetK].includes(disp)) listMap[targetK].push(disp);
      }
    }

    builtRows.push({
      id: row.id,
      pid: row.pid || '',
      original: row.original || '',
      translated: row.translated || '',
      url: row.url || '',
      title: row.title || '',
      is_reviewed: row.is_reviewed,
      row_type: rtype,
      pairs,
      list_key: meta.list_key || null,
      section_name: meta.section_name || null,
      speaker: meta.speaker || '',
      timestamp_label: meta.timestamp_label || '',
      post_no: meta.post_no || '',
      reply_to: meta.reply_to || '',
      drift,
    });
  }

  const kind = inferBlockKind(headerText, allPairs);
  const [entityLabel, entityKey] = kind === 'quest' ? ['', ''] : extractEntityKey(headerText, allPairs);
  if (!headerText) {
    if (entityLabel) headerText = entityLabel;
    else if (kind === 'quest') headerText = '의뢰서';
    else if (kind === 'appraisal') headerText = '감정 결과';
    else if (kind === 'profile') headerText = '프로필';
    else headerText = '스테이터스';
  }

  const pids = rawRows.map((r) => String(r.pid || '')).filter(Boolean);
  return {
    block_index: blockIndex,
    start_idx: startIdx,
    end_idx: endIdx,
    start_pid: pids[0] || '',
    end_pid: pids[pids.length - 1] || '',
    pids,
    framed,
    kind,
    chat_mode: '',
    title: headerText,
    entity_label: entityLabel,
    entity_key: entityKey,
    rows: builtRows,
    drift_count: driftCount,
    stats_map: statsMap,
    list_map: listMap,
  };
}

function finalizeExtendedBlock(blockIndex, startIdx, endIdx, framed, kind, rawRows, rowMetas, chatMode = '') {
  let headerText = '';
  let salutationTitle = '';
  let driftCount = 0;
  const builtRows = [];

  for (let idx = 0; idx < rawRows.length; idx++) {
    const row = rawRows[idx];
    const meta = rowMetas[idx];
    const rtype = meta.row_type;
    const drift = detectNumericDrift(row.original || '', row.translated || '');
    if (drift.has_drift) driftCount += 1;
    const disp = rowDisplayText(row);
    if (rtype === 'header' && !headerText) headerText = disp;
    else if (rtype === 'salutation' && !salutationTitle) salutationTitle = disp;

    builtRows.push({
      id: row.id,
      pid: row.pid || '',
      original: row.original || '',
      translated: row.translated || '',
      url: row.url || '',
      title: row.title || '',
      is_reviewed: row.is_reviewed,
      row_type: rtype,
      pairs: [],
      list_key: null,
      section_name: meta.section_name || null,
      speaker: meta.speaker || '',
      timestamp_label: meta.timestamp_label || '',
      post_no: meta.post_no || '',
      reply_to: meta.reply_to || '',
      drift,
    });
  }

  if (!headerText) {
    if (kind === 'thread') headerText = '스레드';
    else if (kind === 'chat') headerText = chatMode === 'dm' ? '메시지 대화' : '실시간 채팅';
    else if (kind === 'letter') headerText = salutationTitle || '서한';
  }

  const pids = rawRows.map((r) => String(r.pid || '')).filter(Boolean);
  return {
    block_index: blockIndex,
    start_idx: startIdx,
    end_idx: endIdx,
    start_pid: pids[0] || '',
    end_pid: pids[pids.length - 1] || '',
    pids,
    framed,
    kind,
    chat_mode: chatMode,
    title: headerText,
    entity_label: '',
    entity_key: '',
    rows: builtRows,
    drift_count: driftCount,
    stats_map: {},
    list_map: {},
  };
}

function collectThreadCandidate(rows, startIdx, framed = false, fixedEnd = null) {
  const n = rows.length;
  const limitInner = framed && fixedEnd !== null ? fixedEnd : Math.min(n, startIdx + MAX_THREAD_BLOCK_LEN);
  const metas = [];
  let postHeaders = 0;
  let replyAnchors = 0;
  let msgRun = 0;
  let cur = startIdx;

  if (framed) {
    metas.push({ row_type: 'border' });
    cur += 1;
  }

  while (cur < limitInner) {
    const text = rowDisplayText(rows[cur]);
    if (!text || isDialogueLine(text)) {
      if (framed) return [startIdx, []];
      break;
    }
    if (isBorderLine(text)) {
      if (framed) {
        metas.push({ row_type: 'border' });
        cur += 1;
        continue;
      }
      break;
    }

    const ph = parseThreadPostHeader(text);
    if (ph) {
      metas.push({ row_type: 'post_header', post_no: ph.post_no, speaker: ph.speaker });
      postHeaders += 1;
      msgRun = 0;
      cur += 1;
      continue;
    }

    const ra = parseThreadReplyAnchor(text);
    if (ra) {
      metas.push({ row_type: 'reply_anchor', reply_to: ra });
      replyAnchors += 1;
      msgRun = 0;
      cur += 1;
      continue;
    }

    const kvPairs = parseKeyValueLine(text);
    if (kvPairs.length > 0 && kvPairs.some((p) => isKnownStatusKey(p.key))) {
      if (framed) return [startIdx, []];
      break;
    }

    if (cur === startIdx + (framed ? 1 : 0) && THREAD_HINT_RE.test(text) && text.length <= 60) {
      metas.push({ row_type: 'header' });
      cur += 1;
      continue;
    }

    if ((postHeaders >= 1 || replyAnchors >= 1) && msgRun < 4 && text.length <= 240) {
      metas.push({ row_type: 'message' });
      msgRun += 1;
      cur += 1;
      continue;
    }

    if (framed) return [startIdx, []];
    break;
  }

  const valid =
    postHeaders >= 3 ||
    (postHeaders >= 2 && replyAnchors >= 1) ||
    replyAnchors >= 3 ||
    (framed && postHeaders >= 2);
  if (!valid) return [startIdx, []];
  if (framed && fixedEnd !== null) {
    metas.push({ row_type: 'border' });
    return [fixedEnd + 1, metas];
  }
  return [cur, metas];
}

function collectChatCandidate(rows, startIdx, framed = false, fixedEnd = null) {
  const n = rows.length;
  const limitInner = framed && fixedEnd !== null ? fixedEnd : Math.min(n, startIdx + MAX_CHAT_BLOCK_LEN);
  const metas = [];
  let cur = startIdx;
  if (framed) {
    metas.push({ row_type: 'border' });
    cur += 1;
  }

  const speakersSeen = new Set();
  let turnCount = 0;
  let tsOrSysCount = 0;
  let activeSpeaker = null;
  let hasChatHeader = false;

  while (cur < limitInner) {
    const text = rowDisplayText(rows[cur]);
    if (!text) {
      if (framed) return [startIdx, [], ''];
      break;
    }
    if (isBorderLine(text)) {
      if (framed) {
        metas.push({ row_type: 'border' });
        cur += 1;
        continue;
      }
      break;
    }

    if (cur === startIdx + (framed ? 1 : 0) && CHAT_HINT_RE.test(text) && text.length <= 45 && !isDialogueLine(text)) {
      metas.push({ row_type: 'header' });
      hasChatHeader = true;
      cur += 1;
      continue;
    }

    const sysTs = parseChatSystem(text);
    if (sysTs !== null) {
      metas.push({ row_type: 'system', timestamp_label: sysTs });
      tsOrSysCount += 1;
      cur += 1;
      continue;
    }

    const inl = parseChatInline(text);
    if (inl) {
      metas.push({ row_type: 'message', speaker: inl.speaker, timestamp_label: inl.timestamp_label });
      speakersSeen.add(normalizeNfkc(inl.speaker).toLowerCase());
      turnCount += 1;
      if (inl.timestamp_label) tsOrSysCount += 1;
      activeSpeaker = inl.speaker;
      cur += 1;
      continue;
    }

    const spOnly = parseChatSpeakerOnly(text);
    if (spOnly) {
      if (cur + 1 < limitInner && parseChatBubble(rowDisplayText(rows[cur + 1]))) {
        metas.push({ row_type: 'section', section_name: spOnly, speaker: spOnly });
        activeSpeaker = spOnly;
        speakersSeen.add(normalizeNfkc(spOnly).toLowerCase());
        cur += 1;
        continue;
      }
      if (framed) return [startIdx, [], ''];
      break;
    }

    if (activeSpeaker) {
      const bub = parseChatBubble(text);
      if (bub) {
        metas.push({ row_type: 'message', speaker: activeSpeaker, timestamp_label: bub.timestamp_label });
        turnCount += 1;
        if (bub.timestamp_label) tsOrSysCount += 1;
        cur += 1;
        continue;
      }
    }

    if (framed) return [startIdx, [], ''];
    break;
  }

  const valid = turnCount >= 2 || (turnCount >= 1 && tsOrSysCount >= 1);
  if (!valid) return [startIdx, [], ''];
  const chatMode = speakersSeen.size <= 2 && !hasChatHeader ? 'dm' : 'stream';
  if (framed && fixedEnd !== null) {
    metas.push({ row_type: 'border' });
    return [fixedEnd + 1, metas, chatMode];
  }
  return [cur, metas, chatMode];
}

function collectLetterCandidate(rows, startIdx, framed = false, fixedEnd = null) {
  const n = rows.length;
  const limitInner = framed && fixedEnd !== null ? fixedEnd : Math.min(n, startIdx + MAX_LETTER_BLOCK_LEN);
  const metas = [];
  let cur = startIdx;
  if (framed) {
    metas.push({ row_type: 'border' });
    cur += 1;
  }

  let hasHeader = false;
  let hasSalutation = false;
  let hasClosing = false;
  let hasSignature = false;
  let bodyCount = 0;
  let seenPs = false;

  while (cur < limitInner) {
    const text = rowDisplayText(rows[cur]);
    if (!text || isDialogueLine(text)) {
      if (framed) return [startIdx, []];
      break;
    }
    if (isBorderLine(text)) {
      if (framed) {
        metas.push({ row_type: 'border' });
        cur += 1;
        continue;
      }
      break;
    }

    if (cur === startIdx + (framed ? 1 : 0) && isHeaderLine(text) && LETTER_HINT_RE.test(text)) {
      metas.push({ row_type: 'header' });
      hasHeader = true;
      cur += 1;
      continue;
    }

    if (!hasSalutation && bodyCount === 0 && isLetterSalutation(text)) {
      metas.push({ row_type: 'salutation' });
      hasSalutation = true;
      cur += 1;
      continue;
    }

    if (hasClosing && !seenPs && !hasSignature && isLetterSignatureCandidate(text)) {
      metas.push({ row_type: 'signature' });
      hasSignature = true;
      cur += 1;
      if (!framed) {
        if (cur < limitInner && LETTER_PS_RE.test(rowDisplayText(rows[cur]))) {
          continue;
        }
        break;
      }
      continue;
    }

    if ((hasSalutation || bodyCount >= 1) && isLetterClosing(text)) {
      metas.push({ row_type: 'signature' });
      hasClosing = true;
      cur += 1;
      continue;
    }

    if ((hasSalutation || hasHeader) && bodyCount >= 1 && LETTER_PS_RE.test(text)) {
      metas.push({ row_type: 'body' });
      seenPs = true;
      bodyCount += 1;
      cur += 1;
      continue;
    }

    if (hasClosing && hasSignature && !seenPs) {
      if (framed) return [startIdx, []];
      break;
    }

    if ((hasSalutation || hasHeader) && text.length <= 280) {
      metas.push({ row_type: 'body' });
      bodyCount += 1;
      cur += 1;
      continue;
    }

    if (framed) return [startIdx, []];
    break;
  }

  const valid = framed
    ? (hasHeader || hasSalutation) && bodyCount >= 2
    : hasSalutation && bodyCount >= 2 && (hasClosing || hasSignature);
  if (!valid) return [startIdx, []];
  if (framed && fixedEnd !== null) {
    metas.push({ row_type: 'border' });
    return [fixedEnd + 1, metas];
  }
  return [cur, metas];
}

function collectUnframedCandidate(rows, startIdx) {
  const n = rows.length;
  const limit = Math.min(n, startIdx + MAX_UNFRAMED_BLOCK_LEN);
  const metas = [];
  let kvLines = 0;
  let seenEntityNameKv = false;
  let activeListKey = null;
  let contRun = 0;

  let cur = startIdx;
  while (cur < limit) {
    const text = rowDisplayText(rows[cur]);
    if (!text) break;
    if (isBorderLine(text) || isDialogueLine(text)) break;

    const pairs = parseKeyValueLine(text);
    if (pairs.length > 0) {
      const hasEntityName = pairs.some((p) => ENTITY_NAME_KEYS.has(normKeyForLookup(p.key)));
      if (hasEntityName && seenEntityNameKv && kvLines >= 1) break;
      if (hasEntityName) seenEntityNameKv = true;

      metas.push({ row_type: 'kv', pairs, list_key: null, section_name: null });
      kvLines += 1;
      const lastKey = pairs[pairs.length - 1].key;
      activeListKey = isListKey(lastKey) ? lastKey : null;
      contRun = 0;
      cur += 1;
      continue;
    }

    if (isSectionLine(text)) {
      const isEntHdr = ENTITY_HEADER_PREFIX_RE.test(text);
      if (isEntHdr && (kvLines >= 1 || (cur > startIdx && metas.length > 0))) break;
      const secName = text
        .replace(ENTITY_HEADER_PREFIX_RE, '')
        .trim()
        .replace(/^[【】\[\]［］]+|[【】\[\]［］]+$/g, '');
      const rtype = cur === startIdx && (isEntHdr || isHeaderLine(text)) ? 'header' : 'section';
      metas.push({ row_type: rtype, pairs: [], list_key: null, section_name: secName });
      activeListKey = isListKey(secName) ? secName : null;
      contRun = 0;
      cur += 1;
      continue;
    }

    if (isHeaderLine(text)) {
      if (kvLines >= 1 || (metas.length > 0 && cur > startIdx)) break;
      metas.push({ row_type: 'header', pairs: [], list_key: null, section_name: null });
      activeListKey = null;
      contRun = 0;
      cur += 1;
      continue;
    }

    if (activeListKey && contRun < MAX_CONTINUATION_RUN && isContinuationLine(text, activeListKey)) {
      metas.push({ row_type: 'continuation', pairs: [], list_key: activeListKey, section_name: null });
      contRun += 1;
      cur += 1;
      continue;
    }

    break;
  }

  return [cur, metas];
}

function evaluateCandidate(metas, requireRatio = false) {
  let kvLines = 0;
  let totalPairs = 0;
  let knownKeys = 0;
  let hasHdrOrSec = false;

  for (const m of metas) {
    if (m.row_type === 'kv') {
      kvLines += 1;
      const ps = m.pairs || [];
      totalPairs += ps.length;
      for (const p of ps) {
        if (isKnownStatusKey(p.key)) knownKeys += 1;
      }
    } else if (m.row_type === 'header' || m.row_type === 'section') {
      hasHdrOrSec = true;
    }
  }

  if (requireRatio) {
    const nonBorder = metas.filter((m) => m.row_type !== 'border');
    if (nonBorder.length === 0 || kvLines < 2 || knownKeys < 1) return false;
    const structured = nonBorder.filter((m) =>
      ['header', 'section', 'kv', 'continuation'].includes(m.row_type)
    ).length;
    return structured / nonBorder.length >= 0.65;
  }

  if (kvLines >= 3 && knownKeys >= 2) return true;
  if (kvLines >= 2 && totalPairs >= 4 && knownKeys >= 2) return true;
  if (hasHdrOrSec && kvLines >= 2 && knownKeys >= 2) return true;
  return false;
}

export function detectStatusBlocks(rows) {
  const n = Array.isArray(rows) ? rows.length : 0;
  if (n < 2) return [];

  const blocks = [];
  let i = 0;
  while (i < n) {
    const text = rowDisplayText(rows[i]);
    if (!text) {
      i += 1;
      continue;
    }

    if (isBorderLine(text)) {
      const endLimit = Math.min(n, i + MAX_FRAMED_BLOCK_LEN);
      let j = i + 1;
      let aborted = false;
      let matchedEnd = null;
      while (j < endLimit) {
        const innerTxt = rowDisplayText(rows[j]);
        if (!innerTxt || isDialogueLine(innerTxt)) {
          aborted = true;
          break;
        }
        if (isBorderLine(innerTxt) && j - i >= 3) {
          matchedEnd = j;
          break;
        }
        if (innerTxt.length > 280 && parseKeyValueLine(innerTxt).length === 0) {
          aborted = true;
          break;
        }
        j += 1;
      }

      if (!aborted && matchedEnd !== null) {
        const metas = [{ row_type: 'border', pairs: [], list_key: null, section_name: null }];
        let activeListKey = null;
        let validInner = true;
        for (let k = i + 1; k < matchedEnd; k++) {
          const kt = rowDisplayText(rows[k]);
          if (isBorderLine(kt)) {
            metas.push({ row_type: 'border', pairs: [], list_key: null, section_name: null });
            activeListKey = null;
            continue;
          }
          const pairs = parseKeyValueLine(kt);
          if (pairs.length > 0) {
            metas.push({ row_type: 'kv', pairs, list_key: null, section_name: null });
            const lastK = pairs[pairs.length - 1].key;
            activeListKey = isListKey(lastK) ? lastK : null;
            continue;
          }
          if (isHeaderLine(kt) && k === i + 1) {
            metas.push({ row_type: 'header', pairs: [], list_key: null, section_name: null });
            activeListKey = null;
            continue;
          }
          if (isSectionLine(kt)) {
            const secName = kt
              .replace(ENTITY_HEADER_PREFIX_RE, '')
              .trim()
              .replace(/^[【】\[\]［］]+|[【】\[\]［］]+$/g, '');
            metas.push({ row_type: 'section', pairs: [], list_key: null, section_name: secName });
            activeListKey = isListKey(secName) ? secName : null;
            continue;
          }
          if (isHeaderLine(kt)) {
            metas.push({ row_type: 'header', pairs: [], list_key: null, section_name: null });
            activeListKey = null;
            continue;
          }
          if (activeListKey && isContinuationLine(kt, activeListKey)) {
            metas.push({ row_type: 'continuation', pairs: [], list_key: activeListKey, section_name: null });
            continue;
          }
          validInner = false;
          break;
        }

        if (validInner && evaluateCandidate(metas, true)) {
          metas.push({ row_type: 'border', pairs: [], list_key: null, section_name: null });
          blocks.push(
            finalizeBlock(blocks.length, i, matchedEnd, true, rows.slice(i, matchedEnd + 1), metas)
          );
          i = matchedEnd + 1;
          continue;
        }
      }
      if (matchedEnd !== null) {
        const [tEnd, tMetas] = collectThreadCandidate(rows, i, true, matchedEnd);
        if (tEnd > i) {
          blocks.push(
            finalizeExtendedBlock(blocks.length, i, matchedEnd, true, 'thread', rows.slice(i, matchedEnd + 1), tMetas)
          );
          i = matchedEnd + 1;
          continue;
        }
        const [cEnd, cMetas, cMode] = collectChatCandidate(rows, i, true, matchedEnd);
        if (cEnd > i) {
          blocks.push(
            finalizeExtendedBlock(blocks.length, i, matchedEnd, true, 'chat', rows.slice(i, matchedEnd + 1), cMetas, cMode)
          );
          i = matchedEnd + 1;
          continue;
        }
        const [lEnd, lMetas] = collectLetterCandidate(rows, i, true, matchedEnd);
        if (lEnd > i) {
          blocks.push(
            finalizeExtendedBlock(blocks.length, i, matchedEnd, true, 'letter', rows.slice(i, matchedEnd + 1), lMetas)
          );
          i = matchedEnd + 1;
          continue;
        }
      }

      i += 1;
      continue;
    }

    if (isHeaderLine(text) || isSectionLine(text) || parseKeyValueLine(text).length > 0) {
      const [endCur, metas] = collectUnframedCandidate(rows, i);
      if (endCur > i && evaluateCandidate(metas, false)) {
        blocks.push(finalizeBlock(blocks.length, i, endCur - 1, false, rows.slice(i, endCur), metas));
        i = endCur;
        continue;
      }
    }

    if (parseThreadPostHeader(text) || parseThreadReplyAnchor(text) || (THREAD_HINT_RE.test(text) && isHeaderLine(text))) {
      const [tEnd, tMetas] = collectThreadCandidate(rows, i, false);
      if (tEnd > i) {
        blocks.push(finalizeExtendedBlock(blocks.length, i, tEnd - 1, false, 'thread', rows.slice(i, tEnd), tMetas));
        i = tEnd;
        continue;
      }
    }

    if (
      parseChatInline(text) ||
      parseChatSpeakerOnly(text) ||
      parseChatSystem(text) !== null ||
      (CHAT_HINT_RE.test(text) && isHeaderLine(text))
    ) {
      const [cEnd, cMetas, cMode] = collectChatCandidate(rows, i, false);
      if (cEnd > i) {
        blocks.push(
          finalizeExtendedBlock(blocks.length, i, cEnd - 1, false, 'chat', rows.slice(i, cEnd), cMetas, cMode)
        );
        i = cEnd;
        continue;
      }
    }

    if (isLetterSalutation(text)) {
      const [lEnd, lMetas] = collectLetterCandidate(rows, i, false);
      if (lEnd > i) {
        blocks.push(finalizeExtendedBlock(blocks.length, i, lEnd - 1, false, 'letter', rows.slice(i, lEnd), lMetas));
        i = lEnd;
        continue;
      }
    }

    i += 1;
  }

  return blocks;
}

function parseNumericValue(val) {
  const v = normalizeNfkc(val || '').trim().replace(THOUSANDS_COMMA_RE, '');
  if (!/^-?\d+(?:\.\d+)?$/.test(v)) return null;
  const num = Number(v);
  return Number.isFinite(num) ? num : null;
}

function parseRatioValue(val) {
  const v = normalizeNfkc(val || '').trim().replace(THOUSANDS_COMMA_RE, '');
  const m = v.match(/^(-?\d+(?:\.\d+)?)\s*\/\s*(-?\d+(?:\.\d+)?)$/);
  if (!m) return null;
  const a = Number(m[1]);
  const b = Number(m[2]);
  return Number.isFinite(a) && Number.isFinite(b) ? [a, b] : null;
}

function parseRankValue(val) {
  const norm = normalizeNfkc(val || '').trim().toUpperCase();
  return Object.hasOwn(RANK_ORDER, norm) ? [norm, RANK_ORDER[norm]] : null;
}

export function computeStatusDiff(prevBlock, currBlock, prevChapterTitle = '', prevChapterIndex = null) {
  if (!prevBlock) {
    return {
      has_previous: false,
      has_changes: false,
      prev_chapter_title: '',
      prev_chapter_index: null,
      entries: [],
      added_skills: [],
      removed_skills: [],
      added_items: [],
      removed_items: [],
    };
  }

  const prevStats = prevBlock.stats_map || {};
  const currStats = currBlock.stats_map || {};
  const prevLists = prevBlock.list_map || {};
  const currLists = currBlock.list_map || {};

  const orderedKeys = Array.from(new Set([...Object.keys(currStats), ...Object.keys(prevStats)]));
  const entries = [];

  for (const key of orderedKeys) {
    if (ENTITY_NAME_KEYS.has(normKeyForLookup(key))) continue;
    const pVal = String(prevStats[key] || '').trim();
    const cVal = String(currStats[key] || '').trim();
    if (!pVal && !cVal) continue;
    if (normalizeNfkc(pVal) === normalizeNfkc(cVal)) continue;

    if (!pVal && cVal) {
      entries.push({ key, kind: 'added', prev: '', curr: cVal, direction: 'up' });
      continue;
    }
    if (pVal && !cVal) continue;

    const pNum = parseNumericValue(pVal);
    const cNum = parseNumericValue(cVal);
    if (pNum !== null && cNum !== null) {
      const diffVal = cNum - pNum;
      if (Math.abs(diffVal) > 1e-9) {
        const cleanDelta = Math.abs(diffVal - Math.round(diffVal)) < 1e-9
          ? Math.round(diffVal)
          : Math.round(diffVal * 100) / 100;
        entries.push({
          key,
          kind: 'numeric',
          prev: pVal,
          curr: cVal,
          delta: cleanDelta,
          direction: diffVal > 0 ? 'up' : 'down',
        });
      }
      continue;
    }

    const pRatio = parseRatioValue(pVal);
    const cRatio = parseRatioValue(cVal);
    if (pRatio !== null && cRatio !== null) {
      const diffMax = cRatio[1] - pRatio[1];
      const diffCur = cRatio[0] - pRatio[0];
      const refDiff = Math.abs(diffMax) > 1e-9 ? diffMax : diffCur;
      if (Math.abs(refDiff) > 1e-9) {
        const cleanDelta = Math.abs(refDiff - Math.round(refDiff)) < 1e-9
          ? Math.round(refDiff)
          : Math.round(refDiff * 100) / 100;
        entries.push({
          key,
          kind: 'numeric',
          prev: pVal,
          curr: cVal,
          delta: cleanDelta,
          direction: refDiff > 0 ? 'up' : 'down',
        });
      }
      continue;
    }

    const pRank = parseRankValue(pVal);
    const cRank = parseRankValue(cVal);
    if (pRank !== null && cRank !== null) {
      if (cRank[1] !== pRank[1]) {
        entries.push({
          key,
          kind: 'rank',
          prev: pVal,
          curr: cVal,
          direction: cRank[1] > pRank[1] ? 'up' : 'down',
        });
      }
      continue;
    }

    entries.push({ key, kind: 'text', prev: pVal, curr: cVal, direction: 'changed' });
  }

  const addedSkills = [];
  const removedSkills = [];
  const addedItems = [];
  const removedItems = [];

  const listKeys = Array.from(new Set([...Object.keys(currLists), ...Object.keys(prevLists)]));
  for (const lk of listKeys) {
    const pItems = prevLists[lk] || [];
    const cItems = currLists[lk] || [];
    const pNorm = new Set(pItems.map((x) => normalizeNfkc(x).trim()));
    const cNorm = new Set(cItems.map((x) => normalizeNfkc(x).trim()));
    const isSkillCat =
      lk.includes('스킬') ||
      lk.toLowerCase().includes('skill') ||
      lk.includes('마법') ||
      lk.includes('특성') ||
      lk.includes('어빌리티') ||
      lk.includes('아츠') ||
      lk.includes('기프트');

    for (const item of cItems) {
      if (!pNorm.has(normalizeNfkc(item).trim())) {
        addedItems.push({ category: lk, item });
        if (isSkillCat && !addedSkills.includes(item)) addedSkills.push(item);
      }
    }
    for (const item of pItems) {
      if (!cNorm.has(normalizeNfkc(item).trim())) {
        removedItems.push({ category: lk, item });
        if (isSkillCat && !removedSkills.includes(item)) removedSkills.push(item);
      }
    }
  }

  return {
    has_previous: true,
    has_changes: entries.length > 0 || addedItems.length > 0 || removedItems.length > 0,
    prev_chapter_title: prevChapterTitle,
    prev_chapter_index: prevChapterIndex,
    entries,
    added_skills: addedSkills,
    removed_skills: removedSkills,
    added_items: addedItems,
    removed_items: removedItems,
  };
}
