import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lanovel_reader/ui/viewer/novel_ruby_text.dart';

void main() {
  test('Bouten with spaces test', () {
    const text = '내(・)가(・) 지(・)켜(・)주(・)고(・) 싶(・)다(・)는 욕구';
    final tokens = NovelRubyParser.parse(text);

    // Verify reconstructed text matches original without (・)
    final plainChars = tokens.map((t) => t.text).join();
    expect(plainChars, '내가 지켜주고 싶다는 욕구');
  });

  test('Multi-word pipe ruby in Korean and Japanese', () {
    final koTokens = NovelRubyParser.parse('|약속된 승리의 검《엑스칼리버》를 뽑았다.');
    expect(koTokens.length, 2);
    expect(koTokens[0].type, NovelSpanType.ruby);
    expect(koTokens[0].text, '약속된 승리의 검');
    expect(koTokens[0].ruby, '엑스칼리버');
    expect(koTokens[1].type, NovelSpanType.normal);
    expect(koTokens[1].text, '를 뽑았다.');

    final jpTokens = NovelRubyParser.parse('彼女は|超電磁砲《レールガン》を放った');
    expect(jpTokens.length, 3);
    expect(jpTokens[0].type, NovelSpanType.normal);
    expect(jpTokens[0].text, '彼女は');
    expect(jpTokens[1].type, NovelSpanType.ruby);
    expect(jpTokens[1].text, '超電磁砲');
    expect(jpTokens[1].ruby, 'レールガン');
    expect(jpTokens[2].type, NovelSpanType.normal);
    expect(jpTokens[2].text, 'を放った');
  });

  test('Single-word kanji/korean ruby and standalone guillemets preservation', () {
    final singleTokens = NovelRubyParser.parse('그것은 빙탄환《아이스 불릿》이었다.');
    expect(singleTokens.length, 3);
    expect(singleTokens[1].type, NovelSpanType.ruby);
    expect(singleTokens[1].text, '빙탄환');
    expect(singleTokens[1].ruby, '아이스 불릿');

    final standaloneTokens = NovelRubyParser.parse('《해리포터》와 「《코우미》」, 던전에서의《첫 만남》');
    expect(standaloneTokens.every((t) => t.type == NovelSpanType.normal), isTrue);
    expect(standaloneTokens.map((t) => t.text).join(), '《해리포터》와 「《코우미》」, 던전에서의《첫 만남》');
  });

  test('Inline HTML <ruby> tag parsing', () {
    final htmlTokens = NovelRubyParser.parse('<ruby>魔術<rp>(</rp><rt>마술</rt><rp>)</rp></ruby>을 발동했다.');
    expect(htmlTokens.length, 2);
    expect(htmlTokens[0].type, NovelSpanType.ruby);
    expect(htmlTokens[0].text, '魔術');
    expect(htmlTokens[0].ruby, '마술');
    expect(htmlTokens[1].type, NovelSpanType.normal);
    expect(htmlTokens[1].text, '을 발동했다.');
  });

  test('Japanese kanji+kana furigana parens, pipe/possessive Korean ruby, and space-separated guillemet guard', () {
    final jpTokens = NovelRubyParser.parse('幾何学（きかがく）と一宵華の蜜（ノクターン・ネクター）、金剛寺(こんごうじ)');
    final rubyPairs = jpTokens
        .where((t) => t.type == NovelSpanType.ruby)
        .map((t) => '${t.text}:${t.ruby}')
        .toList();
    expect(rubyPairs, ['幾何学:きかがく', '一宵華の蜜:ノクターン・ネクター', '金剛寺:こんごうじ']);

    final koTokens = NovelRubyParser.parse('｜성감 전이《컷＆페이스트》와 일루화의 꿀《녹턴 넥타》');
    final koRubies = koTokens
        .where((t) => t.type == NovelSpanType.ruby)
        .map((t) => '${t.text}:${t.ruby}')
        .toList();
    expect(koRubies, ['성감 전이:컷＆페이스트', '일루화의 꿀:녹턴 넥타']);

    final guardedTokens = NovelRubyParser.parse('성녀의 《비밀》, 고유 스킬 《능력 대여》, 그녀는 《성공 보수》를 받았다.');
    expect(guardedTokens.every((t) => t.type == NovelSpanType.normal), isTrue);
  });

  testWidgets('NovelRubyText aligns base text baseline with surrounding sentence baseline', (tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: Center(
            child: Row(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.baseline,
              textBaseline: TextBaseline.alphabetic,
              children: [
                Text(
                  '기준문장',
                  style: TextStyle(fontSize: 20, height: 1.0, color: Colors.black),
                ),
                NovelRubyText(
                  text: '「어? 뻔하잖아. |한밤의 꽃꿀《녹턴 넥타》이거든?」',
                  style: TextStyle(fontSize: 20, height: 1.0, color: Colors.black),
                ),
              ],
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final refFinder = find.text('기준문장');
    final baseTextFinder = find.text('한밤의 꽃꿀');
    final rtTextFinder = find.text('녹턴 넥타');
    expect(refFinder, findsOneWidget);
    expect(baseTextFinder, findsOneWidget);
    expect(rtTextFinder, findsOneWidget);
    expect(find.byType(IgnoreBaseline), findsOneWidget);

    final richWidget = tester.widget<RichText>(
      find.byWidgetPredicate((w) => w is RichText && w.text.toPlainText().contains('뻔하잖아')),
    );
    final widgetSpans = <WidgetSpan>[];
    richWidget.text.visitChildren((span) {
      if (span is WidgetSpan) {
        widgetSpans.add(span);
      }
      return true;
    });
    final rubySpan = widgetSpans.single;
    expect(rubySpan.alignment, PlaceholderAlignment.baseline);
    expect(rubySpan.baseline, TextBaseline.alphabetic);

    final refRect = tester.getRect(refFinder);
    final baseRect = tester.getRect(baseTextFinder);
    final rtRect = tester.getRect(rtTextFinder);

    // 상단 루비는 본문 위에 위치해야 하며, 본문 단어의 Y 좌표는 동일 폰트 크기의 기준 텍스트와 베이스라인 수평 정렬되어야 함
    expect(rtRect.bottom, lessThanOrEqualTo(baseRect.top));
    expect(baseRect.top, closeTo(refRect.top, 0.5));
    expect(baseRect.bottom, closeTo(refRect.bottom, 0.5));
  });

  test('Bouten variants: middle-dot (·), grouped parens, and angle/ruby dots', () {
    final middleDot = NovelRubyParser.parse('처(·)리(·)한다.');
    final midChars = middleDot.where((t) => t.type == NovelSpanType.bouten).map((t) => t.text).toList();
    expect(midChars, ['처', '리']);

    final groupedKo = NovelRubyParser.parse('제1왕자(・・・・)와 그사람(・・)');
    final koChars = groupedKo.where((t) => t.type == NovelSpanType.bouten).map((t) => t.text).toList();
    expect(koChars, ['제', '1', '왕', '자', '그', '사', '람']);

    final groupedJp = NovelRubyParser.parse('かつてのはるき（・・・）だ');
    expect(groupedJp[0].type, NovelSpanType.normal);
    expect(groupedJp[0].text, 'かつての');
    final jpBouten = groupedJp.where((t) => t.type == NovelSpanType.bouten).map((t) => t.text).toList();
    expect(jpBouten, ['は', 'る', 'き']);

    final angleDots = NovelRubyParser.parse('유키시로 양《・・・・》과 |반드시《・・・》');
    final angleBouten = angleDots.where((t) => t.type == NovelSpanType.bouten).map((t) => t.text).toList();
    expect(angleBouten, ['양', '반', '드', '시']);
  });

  test('Bracketed, middle-dot, and fullwidth ruby tokens in Korean and Japanese', () {
    final bracketed = NovelRubyParser.parse(
      '｜【過剰回復】《エクセシブ・ヒール》와 ｜【과잉 회복】《엑세시브 힐》, ｜[과잉 회복]《엑세시브 힐》',
    );
    final bRubies = bracketed
        .where((t) => t.type == NovelSpanType.ruby)
        .map((t) => '${t.text}:${t.ruby}')
        .toList();
    expect(bRubies, [
      '【過剰回復】:エクセシブ・ヒール',
      '【과잉 회복】:엑세시브 힐',
      '[과잉 회복]:엑세시브 힐',
    ]);

    final unpipedBrackets = NovelRubyParser.parse('【付与】《エンチャント》과 [부여]《인챈트》, ＧＪ《グッジョブ》');
    final uRubies = unpipedBrackets
        .where((t) => t.type == NovelSpanType.ruby)
        .map((t) => '${t.text}:${t.ruby}')
        .toList();
    expect(uRubies, [
      '【付与】:エンチャント',
      '[부여]:인챈트',
      'ＧＪ:グッジョブ',
    ]);

    final jpBracketed = NovelRubyParser.parse(
      '【過剰回復】（エクセシブ・ヒール）와 【過剰回復・竜角】（エクセシブ・ドラゴンホーン）',
    );
    final jpRubies = jpBracketed
        .where((t) => t.type == NovelSpanType.ruby)
        .map((t) => '${t.text}:${t.ruby}')
        .toList();
    expect(jpRubies, [
      '【過剰回復】:エクセシブ・ヒール',
      '【過剰回復・竜角】:エクセシブ・ドラゴンホーン',
    ]);

    final statusPipe = NovelRubyParser.parse('【대상：카스가노 유이｜성욕치：96 / 100】과 《책》');
    expect(statusPipe.every((t) => t.type == NovelSpanType.normal), isTrue);
  });
}
