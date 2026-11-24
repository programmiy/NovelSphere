import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:lanovel_reader/services/decisions_service.dart';
import 'package:lanovel_reader/services/preferences_service.dart';
import 'package:lanovel_reader/ui/decisions/decisions_hub_screen.dart';

void main() {
  setUpAll(() async {
    TestWidgetsFlutterBinding.ensureInitialized();
    SharedPreferences.setMockInitialValues({
      'server_url': 'http://localhost:8001',
      'reader_theme': 'dark',
    });
    await PreferencesService.init();
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  group('DecisionsService Tests', () {
    test('segmentParagraphs splits lines cleanly and builds full copy text', () {
      final segments = DecisionEvalItem.segmentParagraphs('첫 문단입니다.\n\n둘째 문단입니다.\n셋째 문단');
      expect(segments, ['첫 문단입니다.', '둘째 문단입니다.', '셋째 문단']);

      const item = DecisionEvalItem(
        id: 7,
        moduleKey: 'ai_review_triage',
        moduleTitle: 'AI 검수 트리아지',
        pointBadge: 'P1',
        entityKey: 'e1',
        folderName: '이세계 용사',
        targetUrl: 'https://ncode.syosetu.com/n0001/1/',
        verdict: 'approve_ai',
        confidence: 0.92,
        score: 0.92,
        applied: 0,
        canUndo: false,
        hasUndoSnapshot: false,
        lowConfClean: true,
        recheckCount: 1,
        payload: {'reason': '조사 교정'},
      );

      final copied = item.buildFullCopyText();
      expect(copied, contains('[#7] AI 검수 트리아지'));
      expect(copied, contains('이세계 용사'));
      expect(copied, contains('조사 교정'));
    });

    test('fetchEvaluations, applyEvaluation override, undoEvaluation, and webInspect work via MockClient', () async {
      String? capturedApplyBody;
      String? capturedInspectBody;

      final client = MockClient((req) async {
        final path = req.url.path;
        if (path.endsWith('/api/decisions/evaluations')) {
          return http.Response.bytes(
            utf8.encode(jsonEncode({
              'total': 1,
              'items': [
                {
                  'id': 11,
                  'module_key': 'book_tagging',
                  'module_title': '작품 태깅',
                  'point_badge': 'P4',
                  'entity_key': 'book:1',
                  'folder_name': '테스트 소설',
                  'target_url': '',
                  'verdict': 'tags_ready',
                  'confidence': 0.95,
                  'applied': 0,
                  'can_undo': false,
                  'has_undo_snapshot': false,
                  'low_conf_clean': false,
                  'recheck_count': 0,
                  'payload': {
                    'recommended_tags': ['판타지', '성장'],
                    'reason': '시놉시스 분석',
                  },
                },
              ],
              'facet_counts': {
                'by_applied': {'0': 1, '1': 0, '-1': 0, 'all': 1},
                'by_module': {'__all__': 1, 'book_tagging': 1},
                'by_confidence': {'all': 1, '0.90': 1, '0.80': 1, '0.70': 1, 'low_70': 0, 'low_clean': 0},
                'by_folder': [
                  {'folder_name': '테스트 소설', 'count': 1},
                ],
                'folder_total': 1,
              },
            })),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        if (path.endsWith('/api/decisions/evaluations/11/apply')) {
          capturedApplyBody = req.body;
          return http.Response.bytes(
            utf8.encode(jsonEncode({'success': true, 'message': '반영 성공'})),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        if (path.endsWith('/api/decisions/evaluations/11/undo')) {
          return http.Response.bytes(
            utf8.encode(jsonEncode({'success': true, 'message': 'Undo 완료'})),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        if (path.endsWith('/api/decisions/web_inspect')) {
          capturedInspectBody = req.body;
          return http.Response.bytes(
            utf8.encode(jsonEncode({'status': 'ok', 'platform': 'syosetu', 'ruby_pids': [3, 7]})),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        return http.Response('{}', 200);
      });

      final res = await DecisionsService.fetchEvaluations(
        applied: 0,
        client: client,
        baseUrl: 'http://localhost:8001',
      );
      expect(res.items.length, 1);
      expect(res.facetCounts.byModule['book_tagging'], 1);
      expect(res.facetCounts.byFolder.first.folderName, '테스트 소설');

      final applyRes = await DecisionsService.applyEvaluation(
        11,
        override: {'action': 'add', 'tags': ['판타지']},
        client: client,
        baseUrl: 'http://localhost:8001',
      );
      expect(applyRes['success'], isTrue);
      expect(jsonDecode(capturedApplyBody!)['override']['tags'], ['판타지']);

      final undoRes = await DecisionsService.undoEvaluation(
        11,
        client: client,
        baseUrl: 'http://localhost:8001',
      );
      expect(undoRes['success'], isTrue);

      final inspectRes = await DecisionsService.inspectOriginalWeb(
        url: 'https://ncode.syosetu.com/n9999/1/',
        client: client,
        baseUrl: 'http://localhost:8001',
      );
      expect(inspectRes['ruby_pids'], [3, 7]);
      expect(jsonDecode(capturedInspectBody!)['url'], contains('syosetu.com'));
    });
  });

  group('DecisionsHubScreen Widget Tests', () {
    testWidgets('renders focus card, dropdown facet counts, and tabs', (WidgetTester tester) async {
      final client = MockClient((req) async {
        final path = req.url.path;
        if (path.endsWith('/api/decisions/overview')) {
          return http.Response.bytes(
            utf8.encode(jsonEncode({
              'quota': {'rpd_remaining': 950, 'rpd_limit': 1000, 'rpm_current': 0, 'rpm_limit': 180, 'tpm_current': 0, 'tpm_limit': 42000},
              'modules': [
                {'key': 'ai_review_triage', 'title': 'AI 검수 트리아지', 'pending_count': 1},
              ],
              'web_modules': [
                {'key': 'web_ruby_audit', 'title': '웹 루비 검수', 'pending_count': 0},
              ],
              'evaluation_summary': {'pending': 1, 'applied': 0},
              'low_conf_clean_total': 1,
              'normal_books': [
                {'folder_name': '용사 이야기'},
              ],
              'active_task': {'running': false},
            })),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        if (path.endsWith('/api/decisions/evaluations')) {
          return http.Response.bytes(
            utf8.encode(jsonEncode({
              'total': 1,
              'items': [
                {
                  'id': 42,
                  'module_key': 'ai_review_triage',
                  'module_title': 'AI 검수 트리아지',
                  'point_badge': 'P1',
                  'entity_key': 'ai:42',
                  'folder_name': '용사 이야기',
                  'target_url': 'https://ncode.syosetu.com/n1/1/',
                  'verdict': 'approve_ai',
                  'confidence': 0.91,
                  'applied': 0,
                  'can_undo': false,
                  'has_undo_snapshot': false,
                  'low_conf_clean': false,
                  'recheck_count': 0,
                  'payload': {
                    'reason': '어색한 번역 교정',
                    'orig_preview': '勇者は笑った。',
                    'current_preview': '용사는 웃었다.\n\n다음 문단.',
                    'ai_preview': '용사는 미소 지었다.\n\n다음 문단.',
                  },
                },
              ],
              'facet_counts': {
                'by_applied': {'0': 1, '1': 0, '-1': 0, 'all': 1},
                'by_module': {'__all__': 1, 'ai_review_triage': 1},
                'by_confidence': {'all': 1, '0.90': 1, '0.80': 1, '0.70': 1, 'low_70': 0, 'low_clean': 1},
                'by_folder': [
                  {'folder_name': '용사 이야기', 'count': 1},
                ],
                'folder_total': 1,
              },
            })),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        return http.Response('{}', 200);
      });

      await tester.pumpWidget(
        MaterialApp(
          home: DecisionsHubScreen(
            httpClient: client,
            baseUrlOverride: 'http://localhost:8001',
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('디시전 허브'), findsOneWidget);
      expect(find.text('반영 대기 (1건)'), findsOneWidget);
      expect(find.text('용사 이야기'), findsOneWidget);
      expect(find.text('DB 반영 (확정)'), findsOneWidget);
      expect(find.textContaining('어색한 번역 교정'), findsOneWidget);
    });

    testWidgets('shows live PC sync banner with backend quota keys and 1-paragraph semantic stepper', (WidgetTester tester) async {
      final client = MockClient((req) async {
        final path = req.url.path;
        if (path.endsWith('/api/decisions/overview')) {
          return http.Response.bytes(
            utf8.encode(jsonEncode({
              'quota': {'remaining_rpd': 8400, 'quota_limit': 10000, 'rpm_current': 3, 'rpm_limit': 180, 'tpm_current': 1200, 'tpm_limit': 42000},
              'modules': [
                {'module_key': 'semantic_audit', 'title': '의미 오류 탐지', 'point_badge': 'P2', 'pending_count': 4},
              ],
              'web_modules': [],
              'evaluation_summary': {'semantic_audit': {'pending': 1}},
              'low_conf_clean_total': 0,
              'normal_books': ['연동 소설'],
              'active_task': {
                'state': 'PROGRESS',
                'module_key': 'semantic_audit',
                'module_title': '의미 오류 탐지',
                'meta': {'percentage': 42, 'current': 42, 'total': 100, 'status': '42/100회차 분석 중'},
              },
            })),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        if (path.endsWith('/api/decisions/evaluations')) {
          return http.Response.bytes(
            utf8.encode(jsonEncode({
              'total': 1,
              'items': [
                {
                  'id': 99,
                  'module_key': 'semantic_audit',
                  'module_title': '의미 오류 탐지',
                  'point_badge': 'P2',
                  'entity_key': 'ep:99',
                  'folder_name': '연동 소설',
                  'target_url': 'https://ncode.syosetu.com/n99/1/',
                  'verdict': 'flagged',
                  'confidence': 0.91,
                  'applied': 0,
                  'can_undo': false,
                  'has_undo_snapshot': false,
                  'low_conf_clean': false,
                  'recheck_count': 0,
                  'payload': {
                    'flagged': [
                      {'translation_id': 1001, 'pid': '10', 'original': '最初の一文', 'translated': '첫 번째 문장', 'prob': 0.91},
                      {'translation_id': 1002, 'pid': '25', 'original': '次の文段落', 'translated': '두 번째 문단 내용', 'prob': 0.87},
                    ],
                  },
                },
              ],
              'facet_counts': {
                'by_applied': {'0': 1, '1': 0, '-1': 0, 'all': 1},
                'by_module': {'__all__': 1, 'semantic_audit': 1},
                'by_confidence': {'all': 1, '0.90': 1, '0.80': 1, '0.70': 1, 'low_70': 0, 'low_clean': 0},
                'by_folder': [{'folder_name': '연동 소설', 'count': 1}],
                'folder_total': 1,
              },
            })),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        return http.Response('{}', 200);
      });

      await tester.pumpWidget(
        MaterialApp(
          home: DecisionsHubScreen(
            httpClient: client,
            baseUrlOverride: 'http://localhost:8001',
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 150));

      // PC active task banner & RPD quota badge visible on Tab 1 immediately
      expect(find.text('PC 연동 진행 중'), findsOneWidget);
      expect(find.textContaining('42% (42/100)'), findsOneWidget);
      expect(find.text('RPD 8400'), findsOneWidget);

      // 1-paragraph mode shows paragraph 1 initially and hides paragraph 2 until stepped
      expect(find.text('문단 1 / 2'), findsOneWidget);
      expect(find.textContaining('첫 번째 문장'), findsWidgets);
      expect(find.textContaining('두 번째 문단 내용'), findsNothing);

      // Step to paragraph 2
      await tester.tap(find.byTooltip('다음 문단'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('문단 2 / 2'), findsOneWidget);
      expect(find.textContaining('두 번째 문단 내용'), findsWidgets);
    });
  });
}
