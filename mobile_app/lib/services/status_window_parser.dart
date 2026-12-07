import '../models/sentence.dart';
import '../models/status_window.dart';

class _RowMeta {
  final StatusRowType rowType;
  final List<StatusKvPair> pairs;
  final String? listKey;
  final String? sectionName;
  final String speaker;
  final String timestampLabel;
  final String postNo;
  final String replyTo;

  const _RowMeta({
    required this.rowType,
    this.pairs = const [],
    this.listKey,
    this.sectionName,
    this.speaker = '',
    this.timestampLabel = '',
    this.postNo = '',
    this.replyTo = '',
  });
}

class StatusWindowParser {
  static const int maxFramedBlockLen = 45;
  static const int maxUnframedBlockLen = 50;
  static const int maxContinuationRun = 12;
  static const int maxContinuationLen = 60;
  static const int maxThreadBlockLen = 60;
  static const int maxChatBlockLen = 60;
  static const int maxLetterBlockLen = 35;

  static const Set<String> _borderChars = {
    '=', '-', '─', '━', '―', '_', '*', '~', '□', '■', '◇', '◆',
    '△', '▲', '▽', '▼', '○', '●', '★', '☆', '+', '|', '｜', '※',
    '#', '/', '┏', '┓', '┗', '┛', '┌', '┐', '└', '┘', '╔', '╗',
    '╚', '╝', '╭', '╮', '╰', '╯', '═', '║',
  };

  static final RegExp _ellipsisOnlyRe = RegExp(r'^[.…・·•\s]+$');
  static final RegExp _urlSchemeRe = RegExp(r'https?://', caseSensitive: false);
  static final RegExp _timeOrRatioStartRe = RegExp(r'^\d+\s*:\s*\d+');
  static final RegExp _pureDigitsRe = RegExp(r'^\d+$');

  static final RegExp _bracketKvTokenRe = RegExp(r'[【［]([^【】［］\r\n]{1,28})[】］]\s*(?::\s*)?');
  static final RegExp _entityHeaderPrefixRe = RegExp(r'^[◆◇■□▼▽★☆◎●▶▷]+');
  static final RegExp _bracketHeaderRe = RegExp(r'^[【［\[『〈《]([^】］\]』〉》\r\n]{1,36})[】］\]』〉》]$');
  static final RegExp _sectionOnlyRe = RegExp(r'^[【［\[]([^】］\]\r\n]{1,24})[】］\]]$');
  static final RegExp _leadingBulletRe = RegExp(r'^[・·•\-*]+\s*');

  static final RegExp _questHintRe = RegExp(
    r'(?:의뢰서|의뢰|퀘스트|공고|지명\s*수배|현상\s*수배|수배서|게시판|모집|미션|'
    r'依頼書|依頼|クエスト|指名手配|賞金首|quest|bounty)',
    caseSensitive: false,
  );
  static final RegExp _threadHintRe = RegExp(
    r'(?:스레|게시판|코멘트|댓글|채널|생방송|방송|スレ|掲示板|コメント|実況|配信|BBS)',
    caseSensitive: false,
  );
  static final RegExp _chatHintRe = RegExp(
    r'(?:채팅|메시지|메신저|그룹톡|단톡|톡|염화|통신|チャット|メッセージ|トーク|chat)',
    caseSensitive: false,
  );
  static final RegExp _letterHintRe = RegExp(
    r'(?:편지|서한|서신|왕명|포고|조서|유서|초대장|안내장|手紙|書簡|招待状)',
    caseSensitive: false,
  );
  static final RegExp _headerHintRe = RegExp(
    r'(?:스테이터스|상태창|상태|감정\s*결과|감정|프로필|자기소개|능력치|스킬\s*일람|스탯|카드|정보|'
    r'의뢰서|의뢰|퀘스트|지명\s*수배|현상\s*수배|수배서|스레|게시판|채팅|메신저|서한|서신|편지|왕명|포고|조서|초대장|'
    r'ステータス|鑑定結果|鑑定|プロフィール|自己紹介|依頼書|依頼|クエスト|スレ|掲示板|チャット|手紙|書簡|'
    r'status|profile|appraisal|quest|bounty|chat)',
    caseSensitive: false,
  );
  static final RegExp _headerHintFullRe = RegExp(
    r'^(?:스테이터스|상태창|상태|감정\s*결과|감정|프로필|자기소개|능력치|스킬\s*일람|스탯|카드|정보|'
    r'의뢰서|의뢰|퀘스트|지명\s*수배|현상\s*수배|수배서|스레|게시판|채팅|메신저|서한|서신|편지|왕명|포고|조서|초대장|'
    r'ステータス|鑑定結果|鑑定|プロフィール|自己紹介|依頼書|依頼|クエスト|スレ|掲示板|チャット|手紙|書簡|'
    r'status|profile|appraisal|quest|bounty|chat)$',
    caseSensitive: false,
  );
  static final RegExp _bareHeaderRe = RegExp(
    r'^(?:스테이터스|상태창|감정\s*결과|감정|프로필|능력치|자기소개|스킬\s*일람|'
    r'의뢰서|길드\s*의뢰서|퀘스트|서한|편지|왕명서|채팅|스레드|'
    r'ステータス|鑑定結果|プロフィール|依頼書|クエスト|手紙|書簡|掲示板|'
    r'STATUS|PROFILE|APPRAISAL|QUEST)(?:\s*[:\-]?\s*)$',
    caseSensitive: false,
  );
  static final RegExp _appraisalHintRe = RegExp(
    r'(?:감정|아이템|무기|장비|마도구|아티팩트|鑑定|appraisal)',
    caseSensitive: false,
  );
  static final RegExp _profileHintRe = RegExp(
    r'(?:프로필|자기소개|소개\s*카드|プロフィール|自己紹介|profile)',
    caseSensitive: false,
  );

  static final RegExp _threadTimePrefixRe = RegExp(r'^\d{1,2}\s*:\s*\d{2}(?:\s|$|경|분|쯤)');
  static final RegExp _threadPostColonRe = RegExp(r'^(\d{1,5}):(?:\s+([^\r\n]{1,42})|(?![0-9\s])([^\r\n]{1,42}))$');
  static final RegExp _threadPostSpaceRe = RegExp(
    r'^(\d{1,5})\s+((?:무명|익명|이름\s*없음|바람이\s*불면|유저|시청자|모험가|학생|주민|관리자|스레주|작성자|'
    r'名無し|匿名|通りすがり|モブ|ＩＤ|ID).*)$',
    caseSensitive: false,
  );
  static final RegExp _threadReplyAnchorRe = RegExp(r'^(?:>>|≫)\s*(\d{1,5}(?:\s*[-~〜,]\s*\d{1,5})*)(?:\s+(.*))?$');
  static final RegExp _threadTimeAuthorFalseRe = RegExp(r'^\d+\s*(?:시|분|초|시간|년|월|일|회|화|번|할|원|엔|\/|:)');

  static final RegExp _chatInlineRe = RegExp(r'^[《【]([^《》【】:：\r\n]{1,20})\s*:\s*(.+?)[》】](?:\s*(\d{1,2}:\d{2}))?$');
  static final RegExp _chatSpeakerOnlyRe = RegExp(r'^《([^《》【】:：\r\n]{1,24})》$');
  static final RegExp _chatBubbleRe = RegExp(r'^『([^』\r\n]+?)』(?:\s*(\d{1,2}:\d{2}))?$');
  static final RegExp _chatSystemRe = RegExp(
    r'^【(?:메시지|전송|수신|발신|부재중|통화|읽음|사진|이미지|스탬프|입장|퇴장|초대|차단|그룹|알림|시스템|'
    r'メッセージ|着信|発信|不在着信|既読|スタンプ|画像)[^】\r\n]{0,40}】(?:\s*(\d{1,2}:\d{2}))?$',
  );

  static final RegExp _letterSalutationRe = RegExp(
    r'^(?:배계|근계|삼가\s*아룁니다|경애하는\s+.{1,30}(?:께|에게|귀하|전하|폐하|각하)|'
    r'친애하는\s+.{1,30}(?:께|에게|귀하|님)|사랑하는\s+.{1,30}(?:께|에게)|존경하는\s+.{1,30}(?:께|에게|귀하)|'
    r'拝啓|謹啓|親愛なる)(?:\s|[,.]|$)',
  );
  static final RegExp _letterClosingRe = RegExp(
    r'(?:경구|배상|올림|드림|보냄|전함|친애를\s*담아|경의를\s*표하며|敬具|謹白|かしこ|草々|親愛を込めて)[.。]?$',
  );
  static final RegExp _letterFromShortRe = RegExp(r'(?:로부터|より)[.。]?$');
  static final RegExp _letterPsRe = RegExp(r'^(?:추신|P\.?\s*S\.?|追伸|덧붙임)\s*[:：]', caseSensitive: false);

  static final RegExp _sentenceEndPunctRe = RegExp(r'(?:[。.!?…~][a-zA-Z0-9\s]*$|……|\.\.\.)');
  static final RegExp _koreanProseEndingRe = RegExp(
    r'(?:입니다|습니다|ㅂ니다|했다|였다|이다|있다|없다|된다|한다|갔다|왔다|봤다|'
    r'한다네|라네|구나|잖아|거든|군요|네요|해요|돼요|할까|일까|인가요|나요|'
    r'라니|다니|다니요|걸요|건가|인가)\s*[.!?~a-zA-Z]*$',
  );

  static final RegExp _rubyAngleStripRe = RegExp(r'《[^《》\r\n]*》');
  static final RegExp _boutenParenStripRe = RegExp(r'[（(][・·•丶﹅]+[）)]');
  static final RegExp _thousandsCommaRe = RegExp(r'(?<=\d),(?=\d{3}(?!\d))');
  static final RegExp _numberTokenRe = RegExp(r'\d+(?:\.\d+)?');
  static final RegExp _cjkNumeralRe = RegExp(r'[一二三四五六七八九十百千万億兆零〇]');

  static final RegExp _entityModifierParenRe = RegExp(
    r'\s*[(\[（【]\s*(?:before|after|전|후|前|後|구|신|초기|현재|\d+)\s*[)\]）】]\s*$',
    caseSensitive: false,
  );
  static final RegExp _parenContentRe = RegExp(r'\([^)]*\)');
  static final RegExp _keyHasLetterRe = RegExp(r'[가-힣a-zA-Z\u3040-\u30FF\u4E00-\u9FFF]');
  static final RegExp _keyBadPunctRe = RegExp(r'[。.!?「」『』,…\u3002]');

  static const Set<String> _entityNameKeys = {
    '이름', '성명', '명칭', '개체명', '진명', 'name', '名前',
  };

  static const Set<String> _listKeys = {
    '스킬', '고유 스킬', '특수 스킬', '통상 스킬', '내성 스킬', '레어 스킬',
    '기능 스킬', '직종 스킬', '유니크 스킬', '엑스트라 스킬', '패시브 스킬', '액티브 스킬',
    '패시브', '액티브', '마법', '어빌리티', '아츠', '기프트', '특성', '칭호',
    '장비', '무기', '방어구', '장신구', '소지품', '아이템', '가호', '축복', '권속',
    'skills', 'skill', 'titles', 'equipment', 'items',
    'スキル', '固有スキル', '特殊スキル', '通常スキル', '耐性スキル', 'レアスキル',
    '職種スキル', '称号', '装備', '特性', '魔法',
  };

  static const Set<String> _questLongKeys = {
    '의뢰 내용', '보수', '보상', '달성 조건', '실패 조건', '참고 사항',
    '依頼内容', '報酬', '達成条件', '失敗条件',
  };

  static const Set<String> _questExtraKeys = {
    '의뢰명', '의뢰인', '의뢰처', '발주처', '기한', '마감', '마감일',
    '토벌 대상', '권장 랭크', '의뢰 랭크', '의뢰 등급', '발신', '수신', '제목',
    '依頼名', '依頼主', '依頼人', '期限', '討伐対象', '推奨ランク', '依頼ランク',
  };

  static const Set<String> _questCoreKeys = {
    ..._questLongKeys,
    ..._questExtraKeys,
  };

  static const Set<String> _longValueKeys = {
    ..._listKeys,
    ..._questLongKeys,
    '상세', '설명', '효과', '비고', '내용', '정보', '특기', '퍼스낼리티', '성격',
    '좋아하는 것', '싫어하는 것', '반 친구들에게 한마디', '한마디', '소속', '지위',
    'detail', 'description', 'effect', 'personality',
    '詳細', '説明', '効果', '備考', 'パーソナリティ', '好きなもの', '嫌いなもの', '地位',
  };

  static const Set<String> _knownKeys = {
    ..._entityNameKeys,
    ..._longValueKeys,
    ..._questExtraKeys,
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
  };

  static const List<String> _knownKeySuffixes = [
    '내성', '스킬', '마법', '공격력', '방어력', '포인트', '랭크', '등급',
    '레벨', '적성', '보정', '저항', '경험치', '스테이터스', '파라미터',
    '자격', '사이즈', '한마디', '耐性', 'スキル', '魔法',
  ];

  static const Map<String, int> _rankOrder = {
    'G-': 1, 'G': 2, 'G+': 3,
    'F-': 4, 'F': 5, 'F+': 6,
    'E-': 7, 'E': 8, 'E+': 9,
    'D-': 10, 'D': 11, 'D+': 12,
    'C-': 13, 'C': 14, 'C+': 15,
    'B-': 16, 'B': 17, 'B+': 18,
    'A-': 19, 'A': 20, 'A+': 21,
    'AA': 22, 'AAA': 23,
    'S-': 24, 'S': 25, 'S+': 26,
    'SS-': 27, 'SS': 28, 'SS+': 29,
    'SSS-': 30, 'SSS': 31, 'SSS+': 32,
    'EX': 35,
  };

  /// 전각 ASCII(U+FF01~U+FF5E) 및 전각 공백(U+3000)을 반각으로 정규화합니다.
  static String normalizeNfkc(String text) {
    if (text.isEmpty) return '';
    final sb = StringBuffer();
    for (final code in text.runes) {
      if (code == 0x3000) {
        sb.write(' ');
      } else if (code >= 0xFF01 && code <= 0xFF5E) {
        sb.writeCharCode(code - 0xFEE0);
      } else {
        sb.writeCharCode(code);
      }
    }
    return sb.toString();
  }

  static String _normKeyForLookup(String key) {
    var k = normalizeNfkc(key).trim();
    k = k.replaceFirst(_leadingBulletRe, '');
    k = k.replaceAll(RegExp(r'^[【】\[\]［］]+|[【】\[\]［］]+$'), '');
    k = k.replaceAll(RegExp(r'\s+'), ' ').trim().toLowerCase();
    return k;
  }

  static bool isKnownStatusKey(String key) {
    final norm = _normKeyForLookup(key);
    if (norm.isEmpty) return false;
    if (_knownKeys.contains(norm)) return true;
    final strippedParen = norm.replaceAll(_parenContentRe, '').replaceAll(RegExp(r'\s+'), ' ').trim();
    if (strippedParen.isNotEmpty && _knownKeys.contains(strippedParen)) return true;
    final compact = strippedParen.replaceAll(RegExp(r'\s+'), '');
    if (_knownKeys.contains(compact)) return true;
    return _knownKeySuffixes.any((suf) => compact.endsWith(suf));
  }

  static bool _isListKey(String key) {
    final norm = _normKeyForLookup(key);
    if (_listKeys.contains(norm)) return true;
    final compact = norm.replaceAll(RegExp(r'\s+'), '');
    return const ['스킬', '칭호', '장비', '특성', '마법', '아이템', '소지품', '권속', 'スキル']
        .any((s) => compact.endsWith(s));
  }

  static bool _isLongValueKey(String key) {
    final norm = _normKeyForLookup(key);
    if (_longValueKeys.contains(norm)) return true;
    final strippedParen = norm.replaceAll(_parenContentRe, '').replaceAll(RegExp(r'\s+'), ' ').trim();
    return _longValueKeys.contains(strippedParen) || _isListKey(norm);
  }

  static bool isBorderLine(String text) {
    final raw = text.trim();
    if (raw.isEmpty) return false;
    final norm = normalizeNfkc(raw).trim();
    if (_ellipsisOnlyRe.hasMatch(norm)) return false;
    final nonSpace = norm.replaceAll(RegExp(r'\s+'), '');
    if (nonSpace.length < 3) return false;
    for (final rune in nonSpace.runes) {
      if (!_borderChars.contains(String.fromCharCode(rune))) return false;
    }
    return true;
  }

  static bool isDialogueLine(String text) {
    final raw = text.trim();
    if (raw.isEmpty) return false;
    final first = raw[0];
    if (first == '「' || first == '」' || first == '"' || first == "'" || first == '“' || first == '‘') {
      return true;
    }
    if (first == '『') {
      return !(_bracketHeaderRe.hasMatch(raw) && _headerHintRe.hasMatch(raw));
    }
    return false;
  }

  static bool isSectionLine(String text) {
    final raw = text.trim();
    if (raw.isEmpty || isDialogueLine(raw)) return false;
    if (_entityHeaderPrefixRe.hasMatch(raw)) {
      final body = raw.replaceFirst(_entityHeaderPrefixRe, '').trim();
      return body.isNotEmpty && body.length <= 40 && !_sentenceEndPunctRe.hasMatch(body);
    }
    final m = _sectionOnlyRe.firstMatch(raw);
    if (m != null) {
      final inner = (m.group(1) ?? '').trim();
      return inner.isNotEmpty && !_pureDigitsRe.hasMatch(inner);
    }
    return false;
  }

  static bool isHeaderLine(String text) {
    final raw = text.trim();
    if (raw.isEmpty || raw.length > 45 || isDialogueLine(raw) || isBorderLine(raw)) return false;
    if (_entityHeaderPrefixRe.hasMatch(raw)) {
      final body = raw.replaceFirst(_entityHeaderPrefixRe, '').trim();
      return body.isNotEmpty && body.length <= 40 && !_sentenceEndPunctRe.hasMatch(body);
    }
    final m = _bracketHeaderRe.firstMatch(raw);
    if (m != null) {
      return _headerHintRe.hasMatch((m.group(1) ?? '').trim());
    }
    return _bareHeaderRe.hasMatch(normalizeNfkc(raw));
  }

  static String? _validateKvKey(String rawKey) {
    var key = rawKey.replaceFirst(_leadingBulletRe, '').replaceAll(RegExp(r'\s+'), ' ').trim();
    if (key.isEmpty || key.length > 28) return null;
    if (_pureDigitsRe.hasMatch(key)) return null;
    if (RegExp(r'https?$', caseSensitive: false).hasMatch(key)) return null;
    final outsideParen = key.replaceAll(_parenContentRe, '');
    if (_keyBadPunctRe.hasMatch(outsideParen)) return null;
    if (!_keyHasLetterRe.hasMatch(key)) return null;
    return key;
  }

  static String _cleanKvValue(String rawVal) {
    return rawVal.replaceAll(RegExp(r'\s+'), ' ').trim();
  }

  static StatusKvPair? _splitColonSingle(String segment) {
    final idx = segment.indexOf(':');
    if (idx <= 0) return null;
    if (idx + 3 <= segment.length && segment.substring(idx, idx + 3) == '://') return null;
    final rawKey = segment.substring(0, idx).trim();
    final rawVal = segment.substring(idx + 1).trim();
    final key = _validateKvKey(rawKey);
    if (key == null) return null;
    if (rawVal.isNotEmpty &&
        _pureDigitsRe.hasMatch(rawKey[rawKey.length - 1]) &&
        _pureDigitsRe.hasMatch(rawVal[0])) {
      return null;
    }
    final maxLen = _isLongValueKey(key) ? 320 : 140;
    if (rawVal.length > maxLen) return null;
    return StatusKvPair(key: key, value: _cleanKvValue(rawVal));
  }

  static List<StatusKvPair>? _splitInlineMultiColon(String segment) {
    final colonPositions = <int>[];
    for (final m in RegExp(r':(?!//)').allMatches(segment)) {
      colonPositions.add(m.start);
    }
    if (colonPositions.length <= 1) {
      final single = _splitColonSingle(segment);
      return single != null ? [single] : null;
    }

    final firstKey = _validateKvKey(segment.substring(0, colonPositions[0]).trim());
    if (firstKey == null) return null;
    if (_isLongValueKey(firstKey) && segment.length > 90) {
      final single = _splitColonSingle(segment);
      return single != null ? [single] : null;
    }

    final boundaries = <({int start, int cpos, String key})>[];
    for (var idxM = 0; idxM < colonPositions.length; idxM++) {
      final cpos = colonPositions[idxM];
      if (idxM == 0) {
        boundaries.add((start: 0, cpos: cpos, key: firstKey));
        continue;
      }
      final prevColon = colonPositions[idxM - 1];
      final between = segment.substring(prevColon + 1, cpos);
      final candM2 = RegExp(r'(?:^|\s)([^\s:]{1,12}\s+[^\s:]{1,12})\s*$').firstMatch(between);
      final candM1 = RegExp(r'(?:^|\s)([^\s:]{1,16})\s*$').firstMatch(between);

      int? chosenStart;
      String? chosenKey;
      if (candM2 != null) {
        final grp = candM2.group(1) ?? '';
        final k2 = _validateKvKey(grp);
        if (k2 != null && isKnownStatusKey(k2)) {
          final whole = candM2.group(0) ?? '';
          final leadingSpace = whole.length - whole.trimLeft().length;
          chosenStart = prevColon + 1 + candM2.start + leadingSpace;
          chosenKey = k2;
        }
      }
      if (chosenKey == null && candM1 != null) {
        final grp = candM1.group(1) ?? '';
        final k1 = _validateKvKey(grp);
        if (k1 != null) {
          final whole = candM1.group(0) ?? '';
          final leadingSpace = whole.length - whole.trimLeft().length;
          final startInBetween = candM1.start + leadingSpace;
          final prefixBeforeK1 = between.substring(0, startInBetween);
          if (isKnownStatusKey(k1) ||
              RegExp(r'\s{2,}$').hasMatch(prefixBeforeK1) ||
              (idxM == 1 && prefixBeforeK1.trim().isNotEmpty)) {
            chosenStart = prevColon + 1 + startInBetween;
            chosenKey = k1;
          }
        }
      }
      if (chosenKey != null && chosenStart != null) {
        boundaries.add((start: chosenStart, cpos: cpos, key: chosenKey));
      }
    }

    if (boundaries.length <= 1) {
      final single = _splitColonSingle(segment);
      return single != null ? [single] : null;
    }

    final pairs = <StatusKvPair>[];
    for (var bIdx = 0; bIdx < boundaries.length; bIdx++) {
      final b = boundaries[bIdx];
      final valEnd = bIdx + 1 < boundaries.length ? boundaries[bIdx + 1].start : segment.length;
      final val = _cleanKvValue(segment.substring(b.cpos + 1, valEnd));
      final maxLen = _isLongValueKey(b.key) ? 320 : 140;
      if (val.length > maxLen) return null;
      pairs.add(StatusKvPair(key: b.key, value: val));
    }
    return pairs;
  }

  static List<StatusKvPair> parseKeyValueLine(String text) {
    final raw = text.trim();
    if (raw.isEmpty || isDialogueLine(raw) || isBorderLine(raw)) return const [];

    final norm = normalizeNfkc(raw).trim();
    if (_timeOrRatioStartRe.hasMatch(norm) || _urlSchemeRe.hasMatch(norm)) return const [];

    final bracketMatches = _bracketKvTokenRe.allMatches(norm).toList();
    if (bracketMatches.isNotEmpty && bracketMatches.first.start == 0) {
      final firstM = bracketMatches.first;
      if (bracketMatches.length == 1 &&
          norm.substring(firstM.end).trim().isEmpty &&
          !(firstM.group(0) ?? '').contains(':')) {
        return const [];
      }
      final pairs = <StatusKvPair>[];
      for (var idxB = 0; idxB < bracketMatches.length; idxB++) {
        final bm = bracketMatches[idxB];
        final key = _validateKvKey(bm.group(1) ?? '');
        if (key == null) return const [];
        final valEnd = idxB + 1 < bracketMatches.length ? bracketMatches[idxB + 1].start : norm.length;
        final rawSlice = norm.substring(bm.end, valEnd).trim().replaceAll(RegExp(r'/+$'), '');
        final val = _cleanKvValue(rawSlice);
        final maxLen = _isLongValueKey(key) ? 320 : 140;
        if (val.length > maxLen) return const [];
        pairs.add(StatusKvPair(key: key, value: val));
      }
      return pairs;
    }

    if (norm.contains('/') && !_urlSchemeRe.hasMatch(norm)) {
      final parts = norm.split('/').map((p) => p.trim()).where((p) => p.isNotEmpty).toList();
      if (parts.length >= 2 && parts.every((p) => p.contains(':'))) {
        final allPairs = <StatusKvPair>[];
        var validAll = true;
        for (final part in parts) {
          final sub = _splitInlineMultiColon(part);
          if (sub == null) {
            validAll = false;
            break;
          }
          allPairs.addAll(sub);
        }
        if (validAll && allPairs.isNotEmpty) return allPairs;
      }
    }

    if (!norm.contains(':')) return const [];
    return _splitInlineMultiColon(norm) ?? const [];
  }

  static bool isContinuationLine(String text, String? activeListKey) {
    if (activeListKey == null || activeListKey.isEmpty) return false;
    final raw = text.trim();
    if (raw.isEmpty || raw.length > maxContinuationLen) return false;
    if (isBorderLine(raw) || isDialogueLine(raw) || isHeaderLine(raw) || isSectionLine(raw)) return false;
    if (parseKeyValueLine(raw).isNotEmpty) return false;
    if (_sentenceEndPunctRe.hasMatch(raw) || raw.contains('……') || raw.contains('...')) return false;
    if (_koreanProseEndingRe.hasMatch(raw)) return false;
    return true;
  }

  static String _stripRubyTokens(String text) {
    return text.replaceAll(_rubyAngleStripRe, '').replaceAll(_boutenParenStripRe, '');
  }

  static List<String> _extractNumberTokens(String text) {
    final norm = normalizeNfkc(text).replaceAll(_thousandsCommaRe, '');
    return _numberTokenRe.allMatches(norm).map((m) => m.group(0)!).toList();
  }

  static bool _listsEqual(List<String> a, List<String> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i] != b[i]) return false;
    }
    return true;
  }

  static bool _isSubMultiset(List<String> sub, List<String> sup) {
    final counts = <String, int>{};
    for (final x in sup) {
      counts[x] = (counts[x] ?? 0) + 1;
    }
    for (final x in sub) {
      final cur = counts[x] ?? 0;
      if (cur <= 0) return false;
      counts[x] = cur - 1;
    }
    return true;
  }

  static NumericDriftInfo detectNumericDrift(String original, String translated) {
    final orig = original.trim();
    final trans = translated.trim();
    if (orig.isEmpty || trans.isEmpty) {
      return const NumericDriftInfo(hasDrift: false);
    }
    final origBase = _extractNumberTokens(_stripRubyTokens(orig));
    if (origBase.isEmpty) {
      return const NumericDriftInfo(hasDrift: false);
    }
    final transBase = _extractNumberTokens(_stripRubyTokens(trans));
    if (_listsEqual(origBase, transBase)) {
      return NumericDriftInfo(hasDrift: false, originalNumbers: origBase, translatedNumbers: transBase);
    }
    final origAll = _extractNumberTokens(orig);
    final transAll = _extractNumberTokens(trans);
    if (_listsEqual(origAll, transAll) || _listsEqual(origBase, transAll)) {
      return NumericDriftInfo(hasDrift: false, originalNumbers: origBase, translatedNumbers: transAll);
    }
    if (_cjkNumeralRe.hasMatch(orig) && _isSubMultiset(origBase, transBase)) {
      return NumericDriftInfo(hasDrift: false, originalNumbers: origBase, translatedNumbers: transBase);
    }
    return NumericDriftInfo(
      hasDrift: true,
      originalNumbers: origBase,
      translatedNumbers: transBase,
    );
  }

  static ({String label, String key}) extractEntityKey(String header, List<StatusKvPair> pairs) {
    for (final pair in pairs) {
      if (_entityNameKeys.contains(_normKeyForLookup(pair.key))) {
        final rawVal = pair.value
            .replaceAll(_rubyAngleStripRe, '')
            .replaceAll(RegExp(r'[｜|]'), '')
            .trim();
        if (rawVal.isNotEmpty) {
          final normKey = normalizeNfkc(rawVal).replaceAll(RegExp(r'\s+'), '').toLowerCase();
          return (label: rawVal, key: normKey);
        }
      }
    }

    final hdr = header.trim();
    if (hdr.isNotEmpty && _entityHeaderPrefixRe.hasMatch(hdr)) {
      var label = hdr
          .replaceFirst(_entityHeaderPrefixRe, '')
          .replaceAll(_rubyAngleStripRe, '')
          .replaceAll(RegExp(r'[｜|]'), '')
          .trim()
          .replaceFirst(_entityModifierParenRe, '')
          .trim();
      if (label.isNotEmpty && !_headerHintFullRe.hasMatch(label)) {
        final normKey = normalizeNfkc(label).replaceAll(RegExp(r'\s+'), '').toLowerCase();
        return (label: label, key: normKey);
      }
    }
    return (label: '', key: '');
  }

  static List<String> _splitListValues(String rawVal) {
    final val = rawVal.trim();
    if (val.isEmpty || val == '없음' || val == 'なし' || val == '-' || val == '—' || val == '없다') {
      return const [];
    }
    final angleMatches = RegExp(r'《([^《》\r\n]+)》')
        .allMatches(val)
        .map((m) => (m.group(1) ?? '').trim())
        .where((s) => s.isNotEmpty)
        .toList();
    if (angleMatches.isNotEmpty &&
        val.replaceAll(_rubyAngleStripRe, '').replaceAll(RegExp(r'[｜|]'), '').trim().isEmpty) {
      return angleMatches;
    }

    final parts = <String>[];
    final buf = StringBuffer();
    var depth = 0;
    for (final rune in val.runes) {
      final ch = String.fromCharCode(rune);
      if (ch == '(' || ch == '（' || ch == '[' || ch == '【' || ch == '《') {
        depth += 1;
      } else if (ch == ')' || ch == '）' || ch == ']' || ch == '】' || ch == '》') {
        if (depth > 0) depth -= 1;
      }
      if (depth == 0 && (ch == ',' || ch == '、' || ch == '/')) {
        final item = buf.toString().trim();
        if (item.isNotEmpty) parts.add(item);
        buf.clear();
      } else {
        buf.write(ch);
      }
    }
    final tail = buf.toString().trim();
    if (tail.isNotEmpty) parts.add(tail);

    if (parts.length == 1 && RegExp(r'[\u3000 ]{2,}').hasMatch(parts.first)) {
      final sub = parts.first
          .split(RegExp(r'[\u3000 ]{2,}'))
          .map((s) => s.trim())
          .where((s) => s.isNotEmpty)
          .toList();
      if (sub.length > 1) return sub;
    }
    return parts;
  }

  static String _rowDisplayText(Sentence s) {
    final trans = s.translated.trim();
    if (trans.isNotEmpty) return trans;
    return s.original.trim();
  }

  static StatusBlockKind _inferBlockKind(String title, List<StatusKvPair> pairs) {
    final keys = pairs.map((p) => _normKeyForLookup(p.key)).toSet();
    const combatCore = {
      'hp', 'mp', 'sp', '레벨', 'lv', 'level', '근력', '민첩', '민첩성',
      '마력', '내구력', '고유 스킬', '통상 스킬', '내성 스킬',
    };
    final hasCombatCore = keys.any(combatCore.contains);
    const profileKeys = {
      '취미', '생년월일', '생일', '좋아하는 것', '싫어하는 것', '반 친구들에게 한마디',
      '한마디', '퍼스낼리티', '출신 중', '쓰리 사이즈', '쓰리사이즈',
    };
    if (_profileHintRe.hasMatch(title) || (keys.any(profileKeys.contains) && !hasCombatCore)) {
      return StatusBlockKind.profile;
    }
    if (!hasCombatCore) {
      final questHits = keys.where(_questCoreKeys.contains).length;
      if (_questHintRe.hasMatch(title) || questHits >= 2) {
        return StatusBlockKind.quest;
      }
    }
    const appraisalKeys = {'상세', '제작자', '제작', '품질', '효과'};
    const charKeys = {'hp', 'mp', '레벨', 'lv', '종족', '직업', '직종'};
    if (_appraisalHintRe.hasMatch(title) ||
        (keys.any(appraisalKeys.contains) && !keys.any(charKeys.contains))) {
      return StatusBlockKind.appraisal;
    }
    return StatusBlockKind.status;
  }

  static ({String postNo, String speaker})? _parseThreadPostHeader(String text) {
    final raw = text.trim();
    if (raw.isEmpty || raw.length > 55 || isBorderLine(raw) || isDialogueLine(raw)) return null;
    final norm = normalizeNfkc(raw).trim();
    if (_threadTimePrefixRe.hasMatch(norm)) return null;
    final mColon = _threadPostColonRe.firstMatch(norm);
    if (mColon != null) {
      final postNo = mColon.group(1)!;
      final author = (mColon.group(2) ?? mColon.group(3) ?? '').trim();
      if (author.isEmpty ||
          _koreanProseEndingRe.hasMatch(author) ||
          _threadTimeAuthorFalseRe.hasMatch(author)) {
        return null;
      }
      return (postNo: postNo, speaker: author);
    }
    if (norm.length <= 45) {
      final mSp = _threadPostSpaceRe.firstMatch(norm);
      if (mSp != null) {
        return (postNo: mSp.group(1)!, speaker: mSp.group(2)!.trim());
      }
    }
    return null;
  }

  static String? _parseThreadReplyAnchor(String text) {
    final norm = normalizeNfkc(text.trim());
    if (norm.isEmpty || isDialogueLine(norm)) return null;
    final m = _threadReplyAnchorRe.firstMatch(norm);
    return m?.group(1)?.trim();
  }

  static ({String speaker, String message, String timestampLabel})? _parseChatInline(String text) {
    final raw = text.trim();
    if (raw.isEmpty || isBorderLine(raw) || isDialogueLine(raw)) return null;
    final norm = normalizeNfkc(raw);
    final m = _chatInlineRe.firstMatch(norm);
    if (m == null) return null;
    final speaker = m.group(1)!.trim();
    if (speaker.isEmpty || isKnownStatusKey(speaker) || _headerHintFullRe.hasMatch(speaker)) {
      return null;
    }
    return (
      speaker: speaker,
      message: m.group(2)!.trim(),
      timestampLabel: (m.group(3) ?? '').trim(),
    );
  }

  static String? _parseChatSpeakerOnly(String text) {
    final raw = text.trim();
    final m = _chatSpeakerOnlyRe.firstMatch(raw);
    if (m == null) return null;
    final speaker = m.group(1)!.trim();
    if (speaker.isEmpty ||
        _headerHintRe.hasMatch(speaker) ||
        _sentenceEndPunctRe.hasMatch(speaker) ||
        speaker.contains('……') ||
        speaker.contains('...') ||
        _timeOrRatioStartRe.hasMatch(normalizeNfkc(speaker))) {
      return null;
    }
    return speaker;
  }

  static ({String message, String timestampLabel})? _parseChatBubble(String text) {
    final raw = text.trim();
    final m = _chatBubbleRe.firstMatch(raw);
    if (m == null) return null;
    return (message: m.group(1)!.trim(), timestampLabel: (m.group(2) ?? '').trim());
  }

  static String? _parseChatSystem(String text) {
    final norm = normalizeNfkc(text.trim());
    final m = _chatSystemRe.firstMatch(norm);
    return m == null ? null : (m.group(1) ?? '').trim();
  }

  static bool _isLetterSalutation(String text) {
    final raw = text.trim();
    if (raw.isEmpty || raw.length > 55 || isBorderLine(raw) || isDialogueLine(raw)) return false;
    return _letterSalutationRe.hasMatch(raw);
  }

  static bool _isLetterClosing(String text) {
    final raw = text.trim();
    if (raw.isEmpty || raw.length > 80 || isDialogueLine(raw)) return false;
    if (_letterClosingRe.hasMatch(raw)) return true;
    if (raw.length <= 45 && _letterFromShortRe.hasMatch(raw)) return true;
    return false;
  }

  static bool _isLetterSignatureCandidate(String text) {
    final raw = text.trim();
    if (raw.isEmpty || raw.length > 42 || isBorderLine(raw) || isDialogueLine(raw)) return false;
    if (_sentenceEndPunctRe.hasMatch(raw) || raw.contains('……') || raw.contains('...')) return false;
    if (_koreanProseEndingRe.hasMatch(raw)) return false;
    return true;
  }

  static StatusWindowBlock _finalizeBlock({
    required int blockIndex,
    required int startIdx,
    required int endIdx,
    required bool framed,
    required List<Sentence> rawSentences,
    required List<_RowMeta> rowMetas,
  }) {
    final allPairs = <StatusKvPair>[];
    final statsMap = <String, String>{};
    final listMap = <String, List<String>>{};
    var headerText = '';
    var driftCount = 0;
    final builtRows = <StatusWindowRow>[];

    for (var idx = 0; idx < rawSentences.length; idx++) {
      final sent = rawSentences[idx];
      final meta = rowMetas[idx];
      final rtype = meta.rowType;
      final pairs = meta.pairs;
      final drift = detectNumericDrift(sent.original, sent.translated);
      if (drift.hasDrift) driftCount += 1;

      final disp = _rowDisplayText(sent);
      if (rtype == StatusRowType.header && headerText.isEmpty) {
        headerText = disp;
      }

      if (rtype == StatusRowType.kv) {
        for (final p in pairs) {
          allPairs.add(p);
          if (_isListKey(p.key)) {
            final items = _splitListValues(p.value);
            final list = listMap.putIfAbsent(p.key, () => <String>[]);
            for (final it in items) {
              if (!list.contains(it)) list.add(it);
            }
          } else {
            statsMap[p.key] = p.value;
          }
        }
      } else if (rtype == StatusRowType.section) {
        final secName = meta.sectionName ??
            disp.replaceAll(RegExp(r'^[【】\[\]［］]+|[【】\[\]［］]+$'), '');
        if (_isListKey(secName)) {
          listMap.putIfAbsent(secName, () => <String>[]);
        }
      } else if (rtype == StatusRowType.continuation) {
        final targetK = meta.listKey ?? '';
        if (targetK.isNotEmpty && disp.isNotEmpty) {
          final list = listMap.putIfAbsent(targetK, () => <String>[]);
          if (!list.contains(disp)) list.add(disp);
        }
      }

      builtRows.add(
        StatusWindowRow(
          sentence: sent,
          rowType: rtype,
          pairs: pairs,
          listKey: meta.listKey,
          sectionName: meta.sectionName,
          speaker: meta.speaker,
          timestampLabel: meta.timestampLabel,
          postNo: meta.postNo,
          replyTo: meta.replyTo,
          drift: drift,
        ),
      );
    }

    final kind = _inferBlockKind(headerText, allPairs);
    final ent = kind == StatusBlockKind.quest
        ? (label: '', key: '')
        : extractEntityKey(headerText, allPairs);
    if (headerText.isEmpty) {
      if (ent.label.isNotEmpty) {
        headerText = ent.label;
      } else if (kind == StatusBlockKind.quest) {
        headerText = '의뢰서';
      } else if (kind == StatusBlockKind.appraisal) {
        headerText = '감정 결과';
      } else if (kind == StatusBlockKind.profile) {
        headerText = '프로필';
      } else {
        headerText = '스테이터스';
      }
    }

    return StatusWindowBlock(
      blockIndex: blockIndex,
      startIdx: startIdx,
      endIdx: endIdx,
      framed: framed,
      kind: kind,
      title: headerText,
      entityLabel: ent.label,
      entityKey: ent.key,
      rows: builtRows,
      sentences: rawSentences,
      driftCount: driftCount,
      statsMap: statsMap,
      listMap: listMap,
    );
  }

  static StatusWindowBlock _finalizeExtendedBlock({
    required int blockIndex,
    required int startIdx,
    required int endIdx,
    required bool framed,
    required StatusBlockKind kind,
    required List<Sentence> rawSentences,
    required List<_RowMeta> rowMetas,
    String chatMode = '',
  }) {
    var headerText = '';
    var salutationTitle = '';
    var driftCount = 0;
    final builtRows = <StatusWindowRow>[];

    for (var idx = 0; idx < rawSentences.length; idx++) {
      final sent = rawSentences[idx];
      final meta = rowMetas[idx];
      final drift = detectNumericDrift(sent.original, sent.translated);
      if (drift.hasDrift) driftCount += 1;
      final disp = _rowDisplayText(sent);
      if (meta.rowType == StatusRowType.header && headerText.isEmpty) {
        headerText = disp;
      } else if (meta.rowType == StatusRowType.salutation && salutationTitle.isEmpty) {
        salutationTitle = disp;
      }
      builtRows.add(
        StatusWindowRow(
          sentence: sent,
          rowType: meta.rowType,
          sectionName: meta.sectionName,
          speaker: meta.speaker,
          timestampLabel: meta.timestampLabel,
          postNo: meta.postNo,
          replyTo: meta.replyTo,
          drift: drift,
        ),
      );
    }

    if (headerText.isEmpty) {
      if (kind == StatusBlockKind.thread) {
        headerText = '스레드';
      } else if (kind == StatusBlockKind.chat) {
        headerText = chatMode == 'dm' ? '메시지 대화' : '실시간 채팅';
      } else if (kind == StatusBlockKind.letter) {
        headerText = salutationTitle.isNotEmpty ? salutationTitle : '서한';
      }
    }

    return StatusWindowBlock(
      blockIndex: blockIndex,
      startIdx: startIdx,
      endIdx: endIdx,
      framed: framed,
      kind: kind,
      chatMode: chatMode,
      title: headerText,
      entityLabel: '',
      entityKey: '',
      rows: builtRows,
      sentences: rawSentences,
      driftCount: driftCount,
      statsMap: const {},
      listMap: const {},
    );
  }

  static ({int endCur, List<_RowMeta> metas}) _collectThreadCandidate(
    List<Sentence> sentences,
    int startIdx, {
    bool framed = false,
    int? fixedEnd,
  }) {
    final n = sentences.length;
    final limitInner = (framed && fixedEnd != null)
        ? fixedEnd
        : ((startIdx + maxThreadBlockLen) < n ? (startIdx + maxThreadBlockLen) : n);
    final metas = <_RowMeta>[];
    var postHeaders = 0;
    var replyAnchors = 0;
    var msgRun = 0;
    var cur = startIdx;
    if (framed) {
      metas.add(const _RowMeta(rowType: StatusRowType.border));
      cur += 1;
    }

    while (cur < limitInner) {
      final text = _rowDisplayText(sentences[cur]);
      if (text.isEmpty || isDialogueLine(text)) {
        if (framed) return (endCur: startIdx, metas: const []);
        break;
      }
      if (isBorderLine(text)) {
        if (framed) {
          metas.add(const _RowMeta(rowType: StatusRowType.border));
          cur += 1;
          continue;
        }
        break;
      }

      final ph = _parseThreadPostHeader(text);
      if (ph != null) {
        metas.add(_RowMeta(rowType: StatusRowType.postHeader, postNo: ph.postNo, speaker: ph.speaker));
        postHeaders += 1;
        msgRun = 0;
        cur += 1;
        continue;
      }

      final ra = _parseThreadReplyAnchor(text);
      if (ra != null) {
        metas.add(_RowMeta(rowType: StatusRowType.replyAnchor, replyTo: ra));
        replyAnchors += 1;
        msgRun = 0;
        cur += 1;
        continue;
      }

      final kvPairs = parseKeyValueLine(text);
      if (kvPairs.isNotEmpty && kvPairs.any((p) => isKnownStatusKey(p.key))) {
        if (framed) return (endCur: startIdx, metas: const []);
        break;
      }

      if (cur == startIdx + (framed ? 1 : 0) && _threadHintRe.hasMatch(text) && text.length <= 60) {
        metas.add(const _RowMeta(rowType: StatusRowType.header));
        cur += 1;
        continue;
      }

      if ((postHeaders >= 1 || replyAnchors >= 1) && msgRun < 4 && text.length <= 240) {
        metas.add(const _RowMeta(rowType: StatusRowType.message));
        msgRun += 1;
        cur += 1;
        continue;
      }

      if (framed) return (endCur: startIdx, metas: const []);
      break;
    }

    final valid = postHeaders >= 3 ||
        (postHeaders >= 2 && replyAnchors >= 1) ||
        replyAnchors >= 3 ||
        (framed && postHeaders >= 2);
    if (!valid) return (endCur: startIdx, metas: const []);
    if (framed && fixedEnd != null) {
      metas.add(const _RowMeta(rowType: StatusRowType.border));
      return (endCur: fixedEnd + 1, metas: metas);
    }
    return (endCur: cur, metas: metas);
  }

  static ({int endCur, List<_RowMeta> metas, String chatMode}) _collectChatCandidate(
    List<Sentence> sentences,
    int startIdx, {
    bool framed = false,
    int? fixedEnd,
  }) {
    final n = sentences.length;
    final limitInner = (framed && fixedEnd != null)
        ? fixedEnd
        : ((startIdx + maxChatBlockLen) < n ? (startIdx + maxChatBlockLen) : n);
    final metas = <_RowMeta>[];
    var cur = startIdx;
    if (framed) {
      metas.add(const _RowMeta(rowType: StatusRowType.border));
      cur += 1;
    }

    final speakersSeen = <String>{};
    var turnCount = 0;
    var tsOrSysCount = 0;
    String? activeSpeaker;
    var hasChatHeader = false;

    while (cur < limitInner) {
      final text = _rowDisplayText(sentences[cur]);
      if (text.isEmpty) {
        if (framed) return (endCur: startIdx, metas: const [], chatMode: '');
        break;
      }
      if (isBorderLine(text)) {
        if (framed) {
          metas.add(const _RowMeta(rowType: StatusRowType.border));
          cur += 1;
          continue;
        }
        break;
      }

      if (cur == startIdx + (framed ? 1 : 0) &&
          _chatHintRe.hasMatch(text) &&
          text.length <= 45 &&
          !isDialogueLine(text)) {
        metas.add(const _RowMeta(rowType: StatusRowType.header));
        hasChatHeader = true;
        cur += 1;
        continue;
      }

      final sysTs = _parseChatSystem(text);
      if (sysTs != null) {
        metas.add(_RowMeta(rowType: StatusRowType.system, timestampLabel: sysTs));
        tsOrSysCount += 1;
        cur += 1;
        continue;
      }

      final inl = _parseChatInline(text);
      if (inl != null) {
        metas.add(_RowMeta(
          rowType: StatusRowType.message,
          speaker: inl.speaker,
          timestampLabel: inl.timestampLabel,
        ));
        speakersSeen.add(normalizeNfkc(inl.speaker).toLowerCase());
        turnCount += 1;
        if (inl.timestampLabel.isNotEmpty) tsOrSysCount += 1;
        activeSpeaker = inl.speaker;
        cur += 1;
        continue;
      }

      final spOnly = _parseChatSpeakerOnly(text);
      if (spOnly != null) {
        if (cur + 1 < limitInner && _parseChatBubble(_rowDisplayText(sentences[cur + 1])) != null) {
          metas.add(_RowMeta(rowType: StatusRowType.section, sectionName: spOnly, speaker: spOnly));
          activeSpeaker = spOnly;
          speakersSeen.add(normalizeNfkc(spOnly).toLowerCase());
          cur += 1;
          continue;
        }
        if (framed) return (endCur: startIdx, metas: const [], chatMode: '');
        break;
      }

      if (activeSpeaker != null) {
        final bub = _parseChatBubble(text);
        if (bub != null) {
          metas.add(_RowMeta(
            rowType: StatusRowType.message,
            speaker: activeSpeaker,
            timestampLabel: bub.timestampLabel,
          ));
          turnCount += 1;
          if (bub.timestampLabel.isNotEmpty) tsOrSysCount += 1;
          cur += 1;
          continue;
        }
      }

      if (framed) return (endCur: startIdx, metas: const [], chatMode: '');
      break;
    }

    final valid = turnCount >= 2 || (turnCount >= 1 && tsOrSysCount >= 1);
    if (!valid) return (endCur: startIdx, metas: const [], chatMode: '');
    final chatMode = (speakersSeen.length <= 2 && !hasChatHeader) ? 'dm' : 'stream';
    if (framed && fixedEnd != null) {
      metas.add(const _RowMeta(rowType: StatusRowType.border));
      return (endCur: fixedEnd + 1, metas: metas, chatMode: chatMode);
    }
    return (endCur: cur, metas: metas, chatMode: chatMode);
  }

  static ({int endCur, List<_RowMeta> metas}) _collectLetterCandidate(
    List<Sentence> sentences,
    int startIdx, {
    bool framed = false,
    int? fixedEnd,
  }) {
    final n = sentences.length;
    final limitInner = (framed && fixedEnd != null)
        ? fixedEnd
        : ((startIdx + maxLetterBlockLen) < n ? (startIdx + maxLetterBlockLen) : n);
    final metas = <_RowMeta>[];
    var cur = startIdx;
    if (framed) {
      metas.add(const _RowMeta(rowType: StatusRowType.border));
      cur += 1;
    }

    var hasHeader = false;
    var hasSalutation = false;
    var hasClosing = false;
    var hasSignature = false;
    var bodyCount = 0;
    var seenPs = false;

    while (cur < limitInner) {
      final text = _rowDisplayText(sentences[cur]);
      if (text.isEmpty || isDialogueLine(text)) {
        if (framed) return (endCur: startIdx, metas: const []);
        break;
      }
      if (isBorderLine(text)) {
        if (framed) {
          metas.add(const _RowMeta(rowType: StatusRowType.border));
          cur += 1;
          continue;
        }
        break;
      }

      if (cur == startIdx + (framed ? 1 : 0) && isHeaderLine(text) && _letterHintRe.hasMatch(text)) {
        metas.add(const _RowMeta(rowType: StatusRowType.header));
        hasHeader = true;
        cur += 1;
        continue;
      }

      if (!hasSalutation && bodyCount == 0 && _isLetterSalutation(text)) {
        metas.add(const _RowMeta(rowType: StatusRowType.salutation));
        hasSalutation = true;
        cur += 1;
        continue;
      }

      if (hasClosing && !seenPs && !hasSignature && _isLetterSignatureCandidate(text)) {
        metas.add(const _RowMeta(rowType: StatusRowType.signature));
        hasSignature = true;
        cur += 1;
        if (!framed) {
          if (cur < limitInner && _letterPsRe.hasMatch(_rowDisplayText(sentences[cur]))) {
            continue;
          }
          break;
        }
        continue;
      }

      if ((hasSalutation || bodyCount >= 1) && _isLetterClosing(text)) {
        metas.add(const _RowMeta(rowType: StatusRowType.signature));
        hasClosing = true;
        cur += 1;
        continue;
      }

      if ((hasSalutation || hasHeader) && bodyCount >= 1 && _letterPsRe.hasMatch(text)) {
        metas.add(const _RowMeta(rowType: StatusRowType.body));
        seenPs = true;
        bodyCount += 1;
        cur += 1;
        continue;
      }

      if (hasClosing && hasSignature && !seenPs) {
        if (framed) return (endCur: startIdx, metas: const []);
        break;
      }

      if ((hasSalutation || hasHeader) && text.length <= 280) {
        metas.add(const _RowMeta(rowType: StatusRowType.body));
        bodyCount += 1;
        cur += 1;
        continue;
      }

      if (framed) return (endCur: startIdx, metas: const []);
      break;
    }

    final valid = framed
        ? ((hasHeader || hasSalutation) && bodyCount >= 2)
        : (hasSalutation && bodyCount >= 2 && (hasClosing || hasSignature));
    if (!valid) return (endCur: startIdx, metas: const []);
    if (framed && fixedEnd != null) {
      metas.add(const _RowMeta(rowType: StatusRowType.border));
      return (endCur: fixedEnd + 1, metas: metas);
    }
    return (endCur: cur, metas: metas);
  }

  static ({int endCur, List<_RowMeta> metas}) _collectUnframedCandidate(
    List<Sentence> sentences,
    int startIdx,
  ) {
    final n = sentences.length;
    final limit = (startIdx + maxUnframedBlockLen) < n ? (startIdx + maxUnframedBlockLen) : n;
    final metas = <_RowMeta>[];
    var kvLines = 0;
    var seenEntityNameKv = false;
    String? activeListKey;
    var contRun = 0;

    var cur = startIdx;
    while (cur < limit) {
      final text = _rowDisplayText(sentences[cur]);
      if (text.isEmpty) break;
      if (isBorderLine(text) || isDialogueLine(text)) break;

      final pairs = parseKeyValueLine(text);
      if (pairs.isNotEmpty) {
        final hasEntityName = pairs.any((p) => _entityNameKeys.contains(_normKeyForLookup(p.key)));
        if (hasEntityName && seenEntityNameKv && kvLines >= 1) break;
        if (hasEntityName) seenEntityNameKv = true;

        metas.add(_RowMeta(rowType: StatusRowType.kv, pairs: pairs));
        kvLines += 1;
        final lastKey = pairs.last.key;
        activeListKey = _isListKey(lastKey) ? lastKey : null;
        contRun = 0;
        cur += 1;
        continue;
      }

      if (isSectionLine(text)) {
        final isEntHdr = _entityHeaderPrefixRe.hasMatch(text);
        if (isEntHdr && (kvLines >= 1 || (cur > startIdx && metas.isNotEmpty))) break;
        final secName = text
            .replaceFirst(_entityHeaderPrefixRe, '')
            .trim()
            .replaceAll(RegExp(r'^[【】\[\]［］]+|[【】\[\]［］]+$'), '');
        final rtype = (cur == startIdx && (isEntHdr || isHeaderLine(text)))
            ? StatusRowType.header
            : StatusRowType.section;
        metas.add(_RowMeta(rowType: rtype, sectionName: secName));
        activeListKey = _isListKey(secName) ? secName : null;
        contRun = 0;
        cur += 1;
        continue;
      }

      if (isHeaderLine(text)) {
        if (kvLines >= 1 || (metas.isNotEmpty && cur > startIdx)) break;
        metas.add(const _RowMeta(rowType: StatusRowType.header));
        activeListKey = null;
        contRun = 0;
        cur += 1;
        continue;
      }

      if (activeListKey != null &&
          contRun < maxContinuationRun &&
          isContinuationLine(text, activeListKey)) {
        metas.add(_RowMeta(rowType: StatusRowType.continuation, listKey: activeListKey));
        contRun += 1;
        cur += 1;
        continue;
      }

      break;
    }

    return (endCur: cur, metas: metas);
  }

  static bool _evaluateCandidate(List<_RowMeta> metas, {bool requireRatio = false}) {
    var kvLines = 0;
    var totalPairs = 0;
    var knownKeys = 0;
    var hasHdrOrSec = false;

    for (final m in metas) {
      if (m.rowType == StatusRowType.kv) {
        kvLines += 1;
        totalPairs += m.pairs.length;
        for (final p in m.pairs) {
          if (isKnownStatusKey(p.key)) knownKeys += 1;
        }
      } else if (m.rowType == StatusRowType.header || m.rowType == StatusRowType.section) {
        hasHdrOrSec = true;
      }
    }

    if (requireRatio) {
      final nonBorder = metas.where((m) => m.rowType != StatusRowType.border).toList();
      if (nonBorder.isEmpty || kvLines < 2 || knownKeys < 1) return false;
      final structured = nonBorder
          .where((m) =>
              m.rowType == StatusRowType.header ||
              m.rowType == StatusRowType.section ||
              m.rowType == StatusRowType.kv ||
              m.rowType == StatusRowType.continuation)
          .length;
      return (structured / nonBorder.length) >= 0.65;
    }

    if (kvLines >= 3 && knownKeys >= 2) return true;
    if (kvLines >= 2 && totalPairs >= 4 && knownKeys >= 2) return true;
    if (hasHdrOrSec && kvLines >= 2 && knownKeys >= 2) return true;
    return false;
  }

  static List<StatusWindowBlock> detectBlocks(List<Sentence> sentences) {
    final n = sentences.length;
    if (n < 2) return const [];

    final blocks = <StatusWindowBlock>[];
    var i = 0;
    while (i < n) {
      final text = _rowDisplayText(sentences[i]);
      if (text.isEmpty) {
        i += 1;
        continue;
      }

      if (isBorderLine(text)) {
        final endLimit = (i + maxFramedBlockLen) < n ? (i + maxFramedBlockLen) : n;
        var j = i + 1;
        var aborted = false;
        int? matchedEnd;
        while (j < endLimit) {
          final innerTxt = _rowDisplayText(sentences[j]);
          if (innerTxt.isEmpty || isDialogueLine(innerTxt)) {
            aborted = true;
            break;
          }
          if (isBorderLine(innerTxt) && (j - i) >= 3) {
            matchedEnd = j;
            break;
          }
          if (innerTxt.length > 280 && parseKeyValueLine(innerTxt).isEmpty) {
            aborted = true;
            break;
          }
          j += 1;
        }

        if (!aborted && matchedEnd != null) {
          final metas = <_RowMeta>[const _RowMeta(rowType: StatusRowType.border)];
          String? activeListKey;
          var validInner = true;
          for (var k = i + 1; k < matchedEnd; k++) {
            final kt = _rowDisplayText(sentences[k]);
            if (isBorderLine(kt)) {
              metas.add(const _RowMeta(rowType: StatusRowType.border));
              activeListKey = null;
              continue;
            }
            final pairs = parseKeyValueLine(kt);
            if (pairs.isNotEmpty) {
              metas.add(_RowMeta(rowType: StatusRowType.kv, pairs: pairs));
              final lastK = pairs.last.key;
              activeListKey = _isListKey(lastK) ? lastK : null;
              continue;
            }
            if (isHeaderLine(kt) && k == i + 1) {
              metas.add(const _RowMeta(rowType: StatusRowType.header));
              activeListKey = null;
              continue;
            }
            if (isSectionLine(kt)) {
              final secName = kt
                  .replaceFirst(_entityHeaderPrefixRe, '')
                  .trim()
                  .replaceAll(RegExp(r'^[【】\[\]［］]+|[【】\[\]［］]+$'), '');
              metas.add(_RowMeta(rowType: StatusRowType.section, sectionName: secName));
              activeListKey = _isListKey(secName) ? secName : null;
              continue;
            }
            if (isHeaderLine(kt)) {
              metas.add(const _RowMeta(rowType: StatusRowType.header));
              activeListKey = null;
              continue;
            }
            if (activeListKey != null && isContinuationLine(kt, activeListKey)) {
              metas.add(_RowMeta(rowType: StatusRowType.continuation, listKey: activeListKey));
              continue;
            }
            validInner = false;
            break;
          }

          if (validInner && _evaluateCandidate(metas, requireRatio: true)) {
            metas.add(const _RowMeta(rowType: StatusRowType.border));
            blocks.add(
              _finalizeBlock(
                blockIndex: blocks.length,
                startIdx: i,
                endIdx: matchedEnd,
                framed: true,
                rawSentences: sentences.sublist(i, matchedEnd + 1),
                rowMetas: metas,
              ),
            );
            i = matchedEnd + 1;
            continue;
          }
        }

        if (!aborted && matchedEnd != null) {
          final tCand = _collectThreadCandidate(sentences, i, framed: true, fixedEnd: matchedEnd);
          if (tCand.endCur > i) {
            blocks.add(_finalizeExtendedBlock(
              blockIndex: blocks.length,
              startIdx: i,
              endIdx: matchedEnd,
              framed: true,
              kind: StatusBlockKind.thread,
              rawSentences: sentences.sublist(i, matchedEnd + 1),
              rowMetas: tCand.metas,
            ));
            i = matchedEnd + 1;
            continue;
          }

          final cCand = _collectChatCandidate(sentences, i, framed: true, fixedEnd: matchedEnd);
          if (cCand.endCur > i) {
            blocks.add(_finalizeExtendedBlock(
              blockIndex: blocks.length,
              startIdx: i,
              endIdx: matchedEnd,
              framed: true,
              kind: StatusBlockKind.chat,
              rawSentences: sentences.sublist(i, matchedEnd + 1),
              rowMetas: cCand.metas,
              chatMode: cCand.chatMode,
            ));
            i = matchedEnd + 1;
            continue;
          }

          final lCand = _collectLetterCandidate(sentences, i, framed: true, fixedEnd: matchedEnd);
          if (lCand.endCur > i) {
            blocks.add(_finalizeExtendedBlock(
              blockIndex: blocks.length,
              startIdx: i,
              endIdx: matchedEnd,
              framed: true,
              kind: StatusBlockKind.letter,
              rawSentences: sentences.sublist(i, matchedEnd + 1),
              rowMetas: lCand.metas,
            ));
            i = matchedEnd + 1;
            continue;
          }
        }
        i += 1;
        continue;
      }

      if (isHeaderLine(text) || isSectionLine(text) || parseKeyValueLine(text).isNotEmpty) {
        final cand = _collectUnframedCandidate(sentences, i);
        if (cand.endCur > i && _evaluateCandidate(cand.metas, requireRatio: false)) {
          blocks.add(
            _finalizeBlock(
              blockIndex: blocks.length,
              startIdx: i,
              endIdx: cand.endCur - 1,
              framed: false,
              rawSentences: sentences.sublist(i, cand.endCur),
              rowMetas: cand.metas,
            ),
          );
          i = cand.endCur;
          continue;
        }
      }

      if (_parseThreadPostHeader(text) != null ||
          _parseThreadReplyAnchor(text) != null ||
          (_threadHintRe.hasMatch(text) && isHeaderLine(text))) {
        final tCand = _collectThreadCandidate(sentences, i, framed: false);
        if (tCand.endCur > i) {
          blocks.add(_finalizeExtendedBlock(
            blockIndex: blocks.length,
            startIdx: i,
            endIdx: tCand.endCur - 1,
            framed: false,
            kind: StatusBlockKind.thread,
            rawSentences: sentences.sublist(i, tCand.endCur),
            rowMetas: tCand.metas,
          ));
          i = tCand.endCur;
          continue;
        }
      }

      if (_parseChatInline(text) != null ||
          _parseChatSpeakerOnly(text) != null ||
          _parseChatSystem(text) != null ||
          (_chatHintRe.hasMatch(text) && isHeaderLine(text))) {
        final cCand = _collectChatCandidate(sentences, i, framed: false);
        if (cCand.endCur > i) {
          blocks.add(_finalizeExtendedBlock(
            blockIndex: blocks.length,
            startIdx: i,
            endIdx: cCand.endCur - 1,
            framed: false,
            kind: StatusBlockKind.chat,
            rawSentences: sentences.sublist(i, cCand.endCur),
            rowMetas: cCand.metas,
            chatMode: cCand.chatMode,
          ));
          i = cCand.endCur;
          continue;
        }
      }

      if (_isLetterSalutation(text)) {
        final lCand = _collectLetterCandidate(sentences, i, framed: false);
        if (lCand.endCur > i) {
          blocks.add(_finalizeExtendedBlock(
            blockIndex: blocks.length,
            startIdx: i,
            endIdx: lCand.endCur - 1,
            framed: false,
            kind: StatusBlockKind.letter,
            rawSentences: sentences.sublist(i, lCand.endCur),
            rowMetas: lCand.metas,
          ));
          i = lCand.endCur;
          continue;
        }
      }

      i += 1;
    }

    return blocks;
  }

  static double? _parseNumericValue(String val) {
    final v = normalizeNfkc(val).trim().replaceAll(_thousandsCommaRe, '');
    if (!RegExp(r'^-?\d+(?:\.\d+)?$').hasMatch(v)) return null;
    return double.tryParse(v);
  }

  static ({double cur, double max})? _parseRatioValue(String val) {
    final v = normalizeNfkc(val).trim().replaceAll(_thousandsCommaRe, '');
    final m = RegExp(r'^(-?\d+(?:\.\d+)?)\s*/\s*(-?\d+(?:\.\d+)?)$').firstMatch(v);
    if (m == null) return null;
    final a = double.tryParse(m.group(1)!);
    final b = double.tryParse(m.group(2)!);
    if (a == null || b == null) return null;
    return (cur: a, max: b);
  }

  static int? _parseRankValue(String val) {
    final norm = normalizeNfkc(val).trim().toUpperCase();
    return _rankOrder[norm];
  }

  static StatusWindowDiff computeDiff(
    StatusWindowBlock? prevBlock,
    StatusWindowBlock currBlock, {
    String prevChapterTitle = '',
    int? prevChapterIndex,
  }) {
    if (prevBlock == null) {
      return const StatusWindowDiff(hasPrevious: false, hasChanges: false);
    }

    final prevStats = prevBlock.statsMap;
    final currStats = currBlock.statsMap;
    final prevLists = prevBlock.listMap;
    final currLists = currBlock.listMap;

    final orderedKeys = <String>{...currStats.keys, ...prevStats.keys}.toList();
    final entries = <StatusDiffEntry>[];

    for (final key in orderedKeys) {
      if (_entityNameKeys.contains(_normKeyForLookup(key))) continue;
      final pVal = (prevStats[key] ?? '').trim();
      final cVal = (currStats[key] ?? '').trim();
      if (pVal.isEmpty && cVal.isEmpty) continue;
      if (normalizeNfkc(pVal) == normalizeNfkc(cVal)) continue;

      if (pVal.isEmpty && cVal.isNotEmpty) {
        entries.add(StatusDiffEntry(
          key: key,
          kind: 'added',
          prev: '',
          curr: cVal,
          direction: 'up',
        ));
        continue;
      }
      if (pVal.isNotEmpty && cVal.isEmpty) continue;

      final pNum = _parseNumericValue(pVal);
      final cNum = _parseNumericValue(cVal);
      if (pNum != null && cNum != null) {
        final diffVal = cNum - pNum;
        if (diffVal.abs() > 1e-9) {
          final isInt = (diffVal - diffVal.roundToDouble()).abs() < 1e-9;
          final num cleanDelta = isInt
              ? diffVal.round()
              : double.parse(diffVal.toStringAsFixed(2));
          entries.add(StatusDiffEntry(
            key: key,
            kind: 'numeric',
            prev: pVal,
            curr: cVal,
            delta: cleanDelta,
            direction: diffVal > 0 ? 'up' : 'down',
          ));
        }
        continue;
      }

      final pRatio = _parseRatioValue(pVal);
      final cRatio = _parseRatioValue(cVal);
      if (pRatio != null && cRatio != null) {
        final diffMax = cRatio.max - pRatio.max;
        final diffCur = cRatio.cur - pRatio.cur;
        final refDiff = diffMax.abs() > 1e-9 ? diffMax : diffCur;
        if (refDiff.abs() > 1e-9) {
          final isInt = (refDiff - refDiff.roundToDouble()).abs() < 1e-9;
          final num cleanDelta = isInt
              ? refDiff.round()
              : double.parse(refDiff.toStringAsFixed(2));
          entries.add(StatusDiffEntry(
            key: key,
            kind: 'numeric',
            prev: pVal,
            curr: cVal,
            delta: cleanDelta,
            direction: refDiff > 0 ? 'up' : 'down',
          ));
        }
        continue;
      }

      final pRank = _parseRankValue(pVal);
      final cRank = _parseRankValue(cVal);
      if (pRank != null && cRank != null) {
        if (cRank != pRank) {
          entries.add(StatusDiffEntry(
            key: key,
            kind: 'rank',
            prev: pVal,
            curr: cVal,
            direction: cRank > pRank ? 'up' : 'down',
          ));
        }
        continue;
      }

      entries.add(StatusDiffEntry(
        key: key,
        kind: 'text',
        prev: pVal,
        curr: cVal,
        direction: 'changed',
      ));
    }

    final addedSkills = <String>[];
    final removedSkills = <String>[];
    final addedItems = <StatusDiffListItem>[];
    final removedItems = <StatusDiffListItem>[];

    final listKeys = <String>{...currLists.keys, ...prevLists.keys}.toList();
    for (final lk in listKeys) {
      final pItems = prevLists[lk] ?? const <String>[];
      final cItems = currLists[lk] ?? const <String>[];
      final pNorm = pItems.map((x) => normalizeNfkc(x).trim()).toSet();
      final cNorm = cItems.map((x) => normalizeNfkc(x).trim()).toSet();
      final isSkillCat = lk.contains('스킬') ||
          lk.toLowerCase().contains('skill') ||
          lk.contains('마법') ||
          lk.contains('특성') ||
          lk.contains('어빌리티') ||
          lk.contains('아츠') ||
          lk.contains('기프트');

      for (final item in cItems) {
        if (!pNorm.contains(normalizeNfkc(item).trim())) {
          addedItems.add(StatusDiffListItem(category: lk, item: item));
          if (isSkillCat && !addedSkills.contains(item)) {
            addedSkills.add(item);
          }
        }
      }
      for (final item in pItems) {
        if (!cNorm.contains(normalizeNfkc(item).trim())) {
          removedItems.add(StatusDiffListItem(category: lk, item: item));
          if (isSkillCat && !removedSkills.contains(item)) {
            removedSkills.add(item);
          }
        }
      }
    }

    return StatusWindowDiff(
      hasPrevious: true,
      hasChanges: entries.isNotEmpty || addedItems.isNotEmpty || removedItems.isNotEmpty,
      prevChapterTitle: prevChapterTitle,
      prevChapterIndex: prevChapterIndex,
      entries: entries,
      addedSkills: addedSkills,
      removedSkills: removedSkills,
      addedItems: addedItems,
      removedItems: removedItems,
    );
  }
}
