import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:lanovel_reader/models/book.dart';
import 'package:lanovel_reader/models/pending_upload.dart';
import 'package:lanovel_reader/services/local_db_service.dart';

void main() {
  group('Book model isCensored mapping', () {
    test('parses is_censored from num, bool, string, and defaults to false', () {
      expect(Book.fromMap({'folder_name': '일반작'}).isCensored, isFalse);
      expect(Book.fromMap({'folder_name': '작품1', 'is_censored': 0}).isCensored, isFalse);
      expect(Book.fromMap({'folder_name': '작품2', 'is_censored': 1}).isCensored, isTrue);
      expect(Book.fromMap({'folder_name': '작품3', 'is_censored': true}).isCensored, isTrue);
      expect(Book.fromMap({'folder_name': '작품4', 'is_censored': '1'}).isCensored, isTrue);

      final book = Book(folderName: '검열작', isCensored: true);
      expect(book.toMap()['is_censored'], 1);
      expect(book.copyWith(isCensored: false).isCensored, isFalse);
    });
  });

  group('LocalDbService.buildBooksQueryFilter censored library separation', () {
    test('excludes censored books from all normal library filters', () {
      for (final filter in ['all', 'pinned', 'reading', 'unread', 'completed', 'hidden']) {
        final q = LocalDbService.buildBooksQueryFilter(filter: filter);
        expect(q.whereSql, contains('COALESCE(is_censored, 0) = 0'), reason: 'filter=$filter');
      }
    });

    test('selects only censored visible books for censored filter and preserves search query', () {
      final q = LocalDbService.buildBooksQueryFilter(filter: 'censored', query: '검색어');
      expect(q.whereSql, contains('COALESCE(is_visible, 1) = 1'));
      expect(q.whereSql, contains('COALESCE(is_censored, 0) = 1'));
      expect(q.whereSql, contains('folder_name LIKE ?'));
      expect(q.whereArgs, ['%검색어%']);
    });

    test('supports censoredOnly flag across all sub-filters (all, pinned, reading, unread, completed, hidden)', () {
      for (final filter in ['all', 'pinned', 'reading', 'unread', 'completed', 'hidden']) {
        final q = LocalDbService.buildBooksQueryFilter(
          filter: filter,
          query: '검열작',
          censoredOnly: true,
        );
        expect(q.whereSql, contains('COALESCE(is_censored, 0) = 1'), reason: 'filter=$filter');
        if (filter == 'hidden') {
          expect(q.whereSql, contains('COALESCE(is_visible, 1) = 0'));
        } else {
          expect(q.whereSql, contains('COALESCE(is_visible, 1) = 1'));
        }
        expect(q.whereSql, contains('folder_name LIKE ?'));
        expect(q.whereArgs, ['%검열작%']);
      }
    });
  });

  group('PendingUploadSummary censored change coalescing', () {
    test('coalesces repeated censored toggles per book cleanly', () {
      final rows = <Map<String, dynamic>>[
        {
          'id': 1,
          'change_type': 'censored',
          'target_id': '테스트소설',
          'created_at': 1000,
          'payload_json': jsonEncode({'folderName': '테스트소설', 'is_censored': true}),
        },
        {
          'id': 2,
          'change_type': 'censored',
          'target_id': '테스트소설',
          'created_at': 1020,
          'payload_json': jsonEncode({'folderName': '테스트소설', 'is_censored': false}),
        },
      ];

      final summary = PendingUploadSummary.fromQueueRows(rows);
      expect(summary.logicalCount, 1);
      expect(summary.items.first.title, '테스트소설');
      expect(summary.items.first.subtitle, contains('일반 서재로 복원'));
      expect(summary.items.first.mergedCount, 2);
    });
  });
}
