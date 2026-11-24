import 'package:flutter/material.dart';

enum NovelSpanType { normal, ruby, bouten }

class NovelSpanToken {
  final NovelSpanType type;
  final String text;
  final String? ruby;

  const NovelSpanToken({
    required this.type,
    required this.text,
    this.ruby,
  });
}

/// 라노벨 특화 루비(Ruby) 및 방점/강조점(傍点) 파서
class NovelRubyParser {
  // 1. 방점: 글(・) / 글(·) / 글（・） 등
  static final RegExp _boutenCharRegex = RegExp(r'([^\s(（])\s*[（(][・·•丶﹅][）)](\s*)');
  static final RegExp _boutenPureRegex = RegExp(r'^\s*[・·•丶﹅][・·•丶﹅\s]*$');
  static final RegExp _nonRubyParticleSuffixRegex = RegExp(
    r'(?:에서의|에게서|으로부터|로부터|한테서|까지도|까지는|부터는|이라고|이라는|라며|라고)$',
  );

  static final RegExp _hasKanaRegex = RegExp(r'[\u3040-\u309F\u30A0-\u30FF]');
  static final RegExp _hasKanjiRegex = RegExp(r'[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]');
  static final RegExp _hasHangulRegex = RegExp(r'[가-힣]');
  static final RegExp _bracketAngleBaseRegex = RegExp(r'^(?:【[^【】]+】|\[[^\[\]]+\]|『[^『』]+』)$');
  static final RegExp _quickTriggerRegex = RegExp(r'[・·•丶﹅《（(<]');

  static ({String prefix, String emph}) _splitGroupedBoutenBase(String base, int dotCount) {
    final runes = base.runes.toList();
    if (runes.length <= dotCount ||
        (_hasHangulRegex.hasMatch(base) && runes.length <= dotCount + 1)) {
      return (prefix: '', emph: base);
    }
    return (
      prefix: String.fromCharCodes(runes.sublist(0, runes.length - dotCount)),
      emph: String.fromCharCodes(runes.sublist(runes.length - dotCount)),
    );
  }

  static void _appendBoutenChars(List<NovelSpanToken> tokens, String text) {
    for (final rune in text.runes) {
      final ch = String.fromCharCode(rune);
      if (ch.trim().isEmpty) {
        tokens.add(NovelSpanToken(type: NovelSpanType.normal, text: ch));
      } else {
        tokens.add(NovelSpanToken(type: NovelSpanType.bouten, text: ch, ruby: '・'));
      }
    }
  }

  /// 파이프(`｜`) 없는 레거시 무공백 부착 `단어《...》`가 일반 강조·칭호 괄호인지 판별합니다.
  static bool isLikelyNonRubyAnglePrefix(String base) {
    final clean = base.trim();
    if (clean.isEmpty) return true;
    if (_bracketAngleBaseRegex.hasMatch(clean)) {
      return clean.length > 32;
    }
    if (clean.length > 16) return true;
    return _nonRubyParticleSuffixRegex.hasMatch(clean);
  }

  /// 루비 또는 방점 후보 문자가 있는지 O(1) 고속 검사
  static bool hasRubyOrBouten(String text) {
    return _quickTriggerRegex.hasMatch(text);
  }

  /// 텍스트를 파싱하여 [NovelSpanToken] 리스트로 분할
  static List<NovelSpanToken> parse(String text) {
    if (!hasRubyOrBouten(text)) {
      return [NovelSpanToken(type: NovelSpanType.normal, text: text)];
    }

    final tokens = <NovelSpanToken>[];

    // 우선순위:
    // 1) 단일 음절 방점 블록: ((글자)(・/·/•/丶/﹅) 반복)
    // 2) 다중 점 묶음 괄호 방점: 단어(・・・) / 単語（・・・・） / 【단어】(・・・)
    // 3) 명시적 파이프 루비: ｜단어《루비》 / |단어《루비》 / ｜【단어】《루비》
    // 4) 파이프 없는 무공백 부착 루비: 【단어】《루비》 / [명사]의 [명사]《루비》 / 단어《루비》
    // 5) 일본어 한자+가나 후리가나 괄호: 漢字（かんじ） / 【漢字】（かんじ）
    // 6) 인라인 HTML <ruby> 태그: <ruby>베이스<rt>루비</rt></ruby>
    final combinedRegex = RegExp(
      r'((?:[^\s(（]\s*[（(][・·•丶﹅][）)]\s*)+)|(?:((?:【[^|｜《》【】\r\n]{1,20}】|\[[^|｜《》\[\]\r\n]{1,20}\]|『[^|｜《》『』\r\n]{1,20}』|[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ・·]{1,20}))([（(][・·•丶﹅]{2,20}[）)]))|(?:[|｜]((?:【[^|｜《》【】\r\n]{1,40}?】?|\[[^|｜《》\[\]\r\n]{1,40}?\]?|『[^|｜《》『』\r\n]{1,40}?』?|「[^|｜《》「」\r\n]{1,40}?」?|[〈＜<][^|｜《》〈〉＜＞<>\r\n]{1,40}?[〉＞>]?|[（(][^|｜《》（）()\r\n]{1,40}?[）)]?|[^|｜《》\[\]【】「」『』()\r\n]{1,40}?))[ \t]*《([^《》\r\n]+)》)|(?:((?:【[^|｜《》【】\r\n]{1,30}】|\[[^|｜《》\[\]\r\n]{1,30}\]|『[^|｜《》『』\r\n]{1,30}』|(?:[가-힣]{1,10}의[ \t]+)?[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+(?:[・·][가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+)*))《([^《》\r\n]+)》)|(?:((?:【[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}】|『[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}』|[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10}(?:[の・][\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10})*))([（(])([\u3040-\u309F\u30A0-\u30FFー・]{1,24})([）)]))|(?:<ruby[^>]*>\s*(?:<rb[^>]*>)?([^<]+?)(?:</rb>)?\s*(?:<rp[^>]*>[^<]*</rp>\s*)?<rt[^>]*>([^<]+?)</rt>\s*(?:<rp[^>]*>[^<]*</rp>\s*)?</ruby>)',
      caseSensitive: false,
    );

    int lastIndex = 0;
    for (final match in combinedRegex.allMatches(text)) {
      if (match.start > lastIndex) {
        tokens.add(NovelSpanToken(
          type: NovelSpanType.normal,
          text: text.substring(lastIndex, match.start),
        ));
      }

      if (match.group(1) != null) {
        // 1. 단일 음절 방점(傍点) 블록 처리
        final boutenBlock = match.group(1)!;
        final charMatches = _boutenCharRegex.allMatches(boutenBlock);
        for (final cm in charMatches) {
          final char = cm.group(1)!;
          final trailingSpace = cm.group(2) ?? '';
          tokens.add(NovelSpanToken(
            type: NovelSpanType.bouten,
            text: char,
            ruby: '・',
          ));
          if (trailingSpace.isNotEmpty) {
            tokens.add(NovelSpanToken(
              type: NovelSpanType.normal,
              text: trailingSpace,
            ));
          }
        }
      } else if (match.group(2) != null && match.group(3) != null) {
        // 2. 다중 점 묶음 괄호 방점 처리 (예: 제1왕자(・・・・), かつてのはるき（・・・）)
        final base = match.group(2)!;
        final parenDots = match.group(3)!;
        final dotCount = parenDots.runes.length - 2;
        final split = _splitGroupedBoutenBase(base, dotCount);
        if (split.prefix.isNotEmpty) {
          tokens.add(NovelSpanToken(type: NovelSpanType.normal, text: split.prefix));
        }
        _appendBoutenChars(tokens, split.emph);
      } else if (match.group(4) != null && match.group(5) != null) {
        // 3. 명시적 파이프 루비 (순수 방점이면 글자별 방점 변환)
        final base = match.group(4)!.trim();
        final ruby = match.group(5)!.trim();
        if (base.isNotEmpty && ruby.isNotEmpty) {
          if (_boutenPureRegex.hasMatch(match.group(5)!)) {
            _appendBoutenChars(tokens, base);
          } else {
            tokens.add(NovelSpanToken(
              type: NovelSpanType.ruby,
              text: base,
              ruby: ruby,
            ));
          }
        } else {
          tokens.add(NovelSpanToken(
            type: NovelSpanType.normal,
            text: match.group(0)!,
          ));
        }
      } else if (match.group(6) != null && match.group(7) != null) {
        // 4. 파이프 없는 무공백 부착 루비/방점
        final base = match.group(6)!;
        final ruby = match.group(7)!;
        if (_boutenPureRegex.hasMatch(ruby)) {
          _appendBoutenChars(tokens, base);
        } else if (isLikelyNonRubyAnglePrefix(base)) {
          tokens.add(NovelSpanToken(
            type: NovelSpanType.normal,
            text: match.group(0)!,
          ));
        } else {
          tokens.add(NovelSpanToken(
            type: NovelSpanType.ruby,
            text: base,
            ruby: ruby,
          ));
        }
      } else if (match.group(8) != null && match.group(10) != null) {
        // 5. 일본어 한자 + 가나 후리가나 괄호
        final kanjiBase = match.group(8)!;
        final kanaRt = match.group(10)!;
        if (!_hasKanjiRegex.hasMatch(kanjiBase) || !_hasKanaRegex.hasMatch(kanaRt)) {
          tokens.add(NovelSpanToken(
            type: NovelSpanType.normal,
            text: match.group(0)!,
          ));
        } else {
          tokens.add(NovelSpanToken(
            type: NovelSpanType.ruby,
            text: kanjiBase,
            ruby: kanaRt,
          ));
        }
      } else if (match.group(12) != null && match.group(13) != null) {
        // 6. 인라인 HTML <ruby> 태그 처리 (순수 방점이면 글자별 방점 변환)
        final base = match.group(12)!.trim();
        final ruby = match.group(13)!.trim();
        if (base.isNotEmpty && ruby.isNotEmpty) {
          if (_boutenPureRegex.hasMatch(match.group(13)!)) {
            _appendBoutenChars(tokens, base);
          } else {
            tokens.add(NovelSpanToken(
              type: NovelSpanType.ruby,
              text: base,
              ruby: ruby,
            ));
          }
        } else {
          tokens.add(NovelSpanToken(
            type: NovelSpanType.normal,
            text: match.group(0)!,
          ));
        }
      } else {
        tokens.add(NovelSpanToken(
          type: NovelSpanType.normal,
          text: match.group(0)!,
        ));
      }

      lastIndex = match.end;
    }

    if (lastIndex < text.length) {
      tokens.add(NovelSpanToken(
        type: NovelSpanType.normal,
        text: text.substring(lastIndex),
      ));
    }

    return tokens;
  }
}

/// 번역문·원문 내 루비(`단어《루비》`, `|구절《루비》`, `<ruby>`) 및 방점(`글(・)`)을 출판사 스타일로 렌더링하는 위젯
class NovelRubyText extends StatelessWidget {
  final String text;
  final TextStyle style;
  final TextAlign textAlign;
  final int? maxLines;
  final TextOverflow? overflow;

  const NovelRubyText({
    super.key,
    required this.text,
    required this.style,
    this.textAlign = TextAlign.start,
    this.maxLines,
    this.overflow,
  });

  @override
  Widget build(BuildContext context) {
    // 루비/방점이 없는 일반 문장은 즉시 기본 Text로 고속 렌더링 (체감 지연 0%)
    if (!NovelRubyParser.hasRubyOrBouten(text)) {
      return Text(
        text,
        style: style,
        textAlign: textAlign,
        maxLines: maxLines,
        overflow: overflow,
      );
    }

    final tokens = NovelRubyParser.parse(text);
    final spans = <InlineSpan>[];
    final baseFontSize = style.fontSize ?? 18.0;
    final rubyFontSize = (baseFontSize * 0.65).clamp(11.5, 22.0);
    final boutenFontSize = (baseFontSize * 0.60).clamp(10.5, 22.0);

    for (final token in tokens) {
      switch (token.type) {
        case NovelSpanType.normal:
          spans.add(TextSpan(text: token.text, style: style));
          break;

        case NovelSpanType.bouten:
          // 글자 상단에 점('・')을 배치하되, 본문 글자의 베이스라인을 주변 텍스트와 정확히 정렬
          spans.add(WidgetSpan(
            alignment: PlaceholderAlignment.baseline,
            baseline: TextBaseline.alphabetic,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                IgnoreBaseline(
                  child: Text(
                    token.ruby ?? '・',
                    style: style.copyWith(
                      fontSize: boutenFontSize,
                      height: 1.0,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
                const SizedBox(height: 1),
                Text(
                  token.text,
                  style: style.copyWith(height: 1.0),
                ),
              ],
            ),
          ));
          break;

        case NovelSpanType.ruby:
          // 단어 상단에 루비 텍스트를 배치하되, 본문 단어의 베이스라인을 주변 문장과 수평 정렬
          spans.add(WidgetSpan(
            alignment: PlaceholderAlignment.baseline,
            baseline: TextBaseline.alphabetic,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                IgnoreBaseline(
                  child: Text(
                    token.ruby ?? '',
                    style: style.copyWith(
                      fontSize: rubyFontSize,
                      fontWeight: FontWeight.w600,
                      fontStyle: FontStyle.normal,
                      color: (style.color ?? Colors.black).withOpacity(0.95),
                      height: 1.1,
                      letterSpacing: 0.2,
                    ),
                  ),
                ),
                const SizedBox(height: 1),
                Text(
                  token.text,
                  style: style.copyWith(height: 1.0),
                ),
              ],
            ),
          ));
          break;
      }
    }

    return Text.rich(
      TextSpan(children: spans),
      textAlign: textAlign,
      maxLines: maxLines,
      overflow: overflow ?? TextOverflow.clip,
    );
  }
}
