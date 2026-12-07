import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lanovel_reader/models/novel_illustration.dart';
import 'package:lanovel_reader/models/sentence.dart';
import 'package:lanovel_reader/models/status_window.dart';
import 'package:lanovel_reader/services/status_window_parser.dart';

String _statusKindName(StatusBlockKind kind) {
  switch (kind) {
    case StatusBlockKind.status:
      return 'status';
    case StatusBlockKind.appraisal:
      return 'appraisal';
    case StatusBlockKind.profile:
      return 'profile';
    case StatusBlockKind.quest:
      return 'quest';
    case StatusBlockKind.thread:
      return 'thread';
    case StatusBlockKind.chat:
      return 'chat';
    case StatusBlockKind.letter:
      return 'letter';
  }
}

void main() {
  final fixtureFile = File('../tests/fixtures/status_window_vectors.json');
  final vectors = jsonDecode(fixtureFile.readAsStringSync()) as Map<String, dynamic>;

  List<Sentence> toSentences(List<dynamic> rawRows) {
    return rawRows.map((item) {
      final m = item as Map<String, dynamic>;
      return Sentence(
        id: (m['id'] as num?)?.toInt(),
        pid: m['pid'] as String?,
        original: m['original'] as String? ?? '',
        translated: m['translated'] as String? ?? '',
        timestamp: 100,
      );
    }).toList();
  }

  test('Dart StatusWindowParser matches all shared block vectors', () {
    final blockCases = vectors['block_cases'] as List<dynamic>;
    for (final rawCase in blockCases) {
      final c = rawCase as Map<String, dynamic>;
      final name = c['name'] as String;
      final sentences = toSentences(c['rows'] as List<dynamic>);
      final blocks = StatusWindowParser.detectBlocks(sentences);
      final expected = c['expected_blocks'] as List<dynamic>;

      expect(blocks.length, expected.length, reason: '$name block count');

      for (var i = 0; i < blocks.length; i++) {
        final blk = blocks[i];
        final exp = expected[i] as Map<String, dynamic>;

        expect(blk.framed, exp['framed'], reason: '$name[$i].framed');
        expect(_statusKindName(blk.kind), exp['kind'], reason: '$name[$i].kind');
        expect(blk.entityKey, exp['entity_key'], reason: '$name[$i].entityKey');
        expect(blk.firstPid ?? '', exp['start_pid'], reason: '$name[$i].startPid');
        expect(blk.sentences.last.pid ?? '', exp['end_pid'], reason: '$name[$i].endPid');
        expect(blk.rows.length, exp['row_count'], reason: '$name[$i].rowCount');
        if (exp.containsKey('chat_mode')) {
          expect(blk.chatMode, exp['chat_mode'], reason: '$name[$i].chatMode');
        }

        final expStats = (exp['expected_stats'] as Map<String, dynamic>?) ?? {};
        for (final entry in expStats.entries) {
          expect(blk.statsMap[entry.key], entry.value, reason: '$name[$i].stats[${entry.key}]');
        }
        final listKeys = (exp['list_keys_subset'] as List<dynamic>?) ?? const [];
        for (final lk in listKeys) {
          expect(blk.listMap.containsKey(lk), isTrue, reason: '$name[$i].listMap[$lk]');
        }
      }
    }
  });

  test('Dart StatusWindowParser matches all numeric drift vectors', () {
    final driftCases = vectors['numeric_drift_cases'] as List<dynamic>;
    for (final rawCase in driftCases) {
      final c = rawCase as Map<String, dynamic>;
      final name = c['name'] as String;
      final res = StatusWindowParser.detectNumericDrift(
        c['original'] as String,
        c['translated'] as String,
      );
      expect(res.hasDrift, c['expected_has_drift'], reason: name);
      if (c.containsKey('expected_original_numbers')) {
        expect(res.originalNumbers, c['expected_original_numbers'], reason: name);
      }
      if (c.containsKey('expected_translated_numbers')) {
        expect(res.translatedNumbers, c['expected_translated_numbers'], reason: name);
      }
    }
  });

  test('Dart StatusWindowParser matches all diff vectors', () {
    final diffCases = vectors['diff_cases'] as List<dynamic>;
    for (final rawCase in diffCases) {
      final c = rawCase as Map<String, dynamic>;
      final pb = StatusWindowParser.detectBlocks(toSentences(c['prev_rows'] as List<dynamic>)).first;
      final cb = StatusWindowParser.detectBlocks(toSentences(c['curr_rows'] as List<dynamic>)).first;
      final diff = StatusWindowParser.computeDiff(pb, cb, prevChapterTitle: '제1화', prevChapterIndex: 0);

      expect(diff.hasPrevious, isTrue);
      expect(diff.hasChanges, c['expected_has_changes']);

      final byKey = {for (final e in diff.entries) e.key: e};
      for (final rawExp in c['expected_entries'] as List<dynamic>) {
        final exp = rawExp as Map<String, dynamic>;
        final got = byKey[exp['key']];
        expect(got, isNotNull, reason: 'missing diff entry ${exp['key']}');
        expect(got!.kind, exp['kind']);
        expect(got.prev, exp['prev']);
        expect(got.curr, exp['curr']);
        expect(got.direction, exp['direction']);
        if (exp.containsKey('delta')) {
          expect(got.delta, exp['delta']);
        }
      }
      for (final sk in (c['expected_added_skills'] as List<dynamic>? ?? const [])) {
        expect(diff.addedSkills, contains(sk));
      }
      for (final sk in (c['expected_removed_skills'] as List<dynamic>? ?? const [])) {
        expect(diff.removedSkills, contains(sk));
      }
    }
  });

  test('buildReaderFlowItems preserves internal illustrations & PID lookup with HUD enabled', () {
    final sentences = [
      Sentence(pid: 'p1', original: '導入', translated: '도입부.', timestamp: 1),
      Sentence(pid: 'p2', original: '＝＝＝＝', translated: '＝＝＝＝', timestamp: 2),
      Sentence(pid: 'p3', original: '【ステータス】', translated: '【스테이터스】', timestamp: 3),
      Sentence(pid: 'p4', original: '名前：アレン', translated: '이름: 아렌', timestamp: 4),
      Sentence(pid: 'p5', original: 'レベル：12', translated: '레벨: 12', timestamp: 5),
      Sentence(pid: 'p6', original: '＝＝＝＝', translated: '＝＝＝＝', timestamp: 6),
      Sentence(pid: 'p7', original: '終わり', translated: '끝.', timestamp: 7),
    ];
    final illus = [
      const NovelIllustration(
        id: 10,
        bookName: 'Book',
        chapterUrl: 'https://example.com/1',
        chapterTitle: 'Ch1',
        afterPid: 'p4',
        fileRelPath: 'b_test/img.png',
      ),
    ];

    final flowOff = buildReaderFlowItems(sentences, illus);
    expect(flowOff.any((it) => it.isStatusBlock), isFalse);

    final flowOn = buildReaderFlowItems(sentences, illus, enableStatusHud: true);
    expect(flowOn.map((e) => e.type).toList(), [
      ReaderFlowItemType.sentence,
      ReaderFlowItemType.statusBlock,
      ReaderFlowItemType.illustration,
      ReaderFlowItemType.sentence,
    ]);

    final pages = paginateReaderFlowItems(flowOn, 3);
    expect(findFlowPageForPid(pages, 'p5'), isNot(-1));
    final blockPage = findFlowPageForPid(pages, 'p5');
    expect(pages[blockPage].any((it) => it.isStatusBlock && it.containsPid('P5')), isTrue);
  });
}
