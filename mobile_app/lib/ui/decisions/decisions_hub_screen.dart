import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;

import '../../services/decisions_service.dart';
import '../../services/font_helper.dart';
import '../../services/preferences_service.dart';
import '../../services/text_diff_helper.dart';
import '../themes/reader_themes.dart';

class DecisionsHubScreen extends StatefulWidget {
  final http.Client? httpClient;
  final String? baseUrlOverride;

  const DecisionsHubScreen({
    super.key,
    this.httpClient,
    this.baseUrlOverride,
  });

  @override
  State<DecisionsHubScreen> createState() => _DecisionsHubScreenState();
}

class _DecisionsHubScreenState extends State<DecisionsHubScreen>
    with TickerProviderStateMixin {
  late TabController _tabController;
  late AnimationController _confettiController;
  Timer? _pollTimer;

  bool _isLoadingOverview = true;
  bool _isLoadingEvals = true;
  bool _isApplying = false;
  bool _isRunningTask = false;
  bool _isInspectingWeb = false;
  bool _showCompletionOverlay = false;
  String _completionTitle = '검수 완료!';
  String _completionSubtitle = '대기 중인 결정 항목을 모두 처리했습니다.';

  double _fontScale = 1.0;

  // Overview state
  Map<String, dynamic> _overview = const {};
  // Evaluations & filters
  List<DecisionEvalItem> _items = const [];
  DecisionFacetCounts _facets = DecisionFacetCounts.fromJson(null);
  int _focusIndex = 0;
  final List<int> _undoStack = [];

  int? _filterApplied = 0; // null = all, 0 = pending, 1 = applied, -1 = dismissed
  String _filterModule = '';
  String _filterConfidence = 'all';
  String _filterFolder = '';
  final TextEditingController _searchController = TextEditingController();
  Timer? _searchDebounce;

  // Draft overrides per evaluation id
  final Map<int, Map<String, dynamic>> _drafts = {};
  final Map<int, TextEditingController> _primaryTextCtrls = {};
  final Map<int, TextEditingController> _secondaryTextCtrls = {};
  final Map<int, TextEditingController> _chipAddCtrls = {};
  final Map<String, TextEditingController> _semanticEditCtrls = {};

  // Remote execution controls
  bool _autoApplySwitch = false;
  final TextEditingController _reserveRpdCtrl = TextEditingController(text: '30');

  // Web inspector controls
  String _selectedInspectFolder = '';
  final TextEditingController _inspectUrlCtrl = TextEditingController();
  bool _webRunDecisionApi = true;
  bool _webAutoSaveEval = true;
  Map<String, dynamic>? _webInspectReport;

  static const List<MapEntry<String, String>> _moduleLabels = [
    MapEntry('', '전체 모듈'),
    MapEntry('ai_review_triage', 'AI 검수 트리아지'),
    MapEntry('semantic_audit', '의미 오류 탐지'),
    MapEntry('separator_detect', '구분선 탐지'),
    MapEntry('book_tagging', '작품 태깅'),
    MapEntry('illustration_match', '삽화 매칭'),
    MapEntry('reretranslate_routing', '재재번역 라우팅'),
    MapEntry('character_disambig', '인명 동음이의'),
    MapEntry('web_ruby_audit', '웹 루비 검수'),
    MapEntry('web_illustration_scan', '웹 삽화 스캔'),
    MapEntry('web_page_audit', '웹 본문·강조점 진단'),
  ];

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 3, vsync: this);
    _confettiController = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 2400),
    );
    _loadAll(initial: true);
    _pollTimer = Timer.periodic(const Duration(seconds: 4), (_) {
      if (mounted && _isRunningTask) {
        _loadOverview(silent: true);
      }
    });
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _searchDebounce?.cancel();
    _tabController.dispose();
    _confettiController.dispose();
    _searchController.dispose();
    _reserveRpdCtrl.dispose();
    _inspectUrlCtrl.dispose();
    for (final c in _primaryTextCtrls.values) {
      c.dispose();
    }
    for (final c in _secondaryTextCtrls.values) {
      c.dispose();
    }
    for (final c in _chipAddCtrls.values) {
      c.dispose();
    }
    for (final c in _semanticEditCtrls.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _loadAll({bool initial = false}) async {
    await Future.wait([
      _loadOverview(silent: !initial),
      _loadEvaluations(silent: !initial),
    ]);
  }

  Future<void> _loadOverview({bool silent = false}) async {
    if (!silent && mounted) setState(() => _isLoadingOverview = true);
    try {
      final data = await DecisionsService.fetchOverview(
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      if (!mounted) return;
      final activeTask = data['active_task'];
      final running = activeTask is Map && activeTask['running'] == true;
      final wasRunning = _isRunningTask;
      setState(() {
        _overview = data;
        _isLoadingOverview = false;
        _isRunningTask = running;
      });
      if (wasRunning && !running) {
        await _loadEvaluations(silent: true);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _isLoadingOverview = false);
      if (!silent) _showSnack('개요 로드 실패: $e', isError: true);
    }
  }

  Future<void> _loadEvaluations({bool silent = false, int? keepEvalId}) async {
    if (!silent && mounted) setState(() => _isLoadingEvals = true);
    try {
      double? minConf;
      double? maxConf;
      bool lowCleanOnly = false;
      switch (_filterConfidence) {
        case '0.90':
          minConf = 0.90;
          break;
        case '0.80':
          minConf = 0.80;
          break;
        case '0.70':
          minConf = 0.70;
          break;
        case 'low_70':
          maxConf = 0.70;
          break;
        case 'low_clean':
          lowCleanOnly = true;
          break;
      }

      final res = await DecisionsService.fetchEvaluations(
        moduleKey: _filterModule,
        applied: _filterApplied,
        minConfidence: minConf,
        maxConfidence: maxConf,
        folderName: _filterFolder,
        search: _searchController.text.trim(),
        lowConfCleanOnly: lowCleanOnly,
        limit: 200,
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      if (!mounted) return;
      int nextIdx = 0;
      if (keepEvalId != null) {
        final found = res.items.indexWhere((it) => it.id == keepEvalId);
        if (found >= 0) nextIdx = found;
      } else if (_focusIndex < res.items.length) {
        nextIdx = _focusIndex;
      }
      setState(() {
        _items = res.items;
        _facets = res.facetCounts;
        _focusIndex = res.items.isEmpty ? 0 : nextIdx.clamp(0, res.items.length - 1);
        _isLoadingEvals = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _isLoadingEvals = false);
      if (!silent) _showSnack('목록 조회 실패: $e', isError: true);
    }
  }

  void _showSnack(String msg, {bool isError = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).hideCurrentSnackBar();
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(msg),
        backgroundColor: isError ? Colors.red.shade700 : Colors.teal.shade700,
        behavior: SnackBarBehavior.floating,
        duration: const Duration(seconds: 2),
      ),
    );
  }

  void _triggerCompletion(String title, String subtitle) {
    if (!mounted) return;
    setState(() {
      _completionTitle = title;
      _completionSubtitle = subtitle;
      _showCompletionOverlay = true;
    });
    _confettiController.forward(from: 0);
  }

  Map<String, dynamic> _ensureDraft(DecisionEvalItem item) {
    return _drafts.putIfAbsent(item.id, () {
      final p = item.payload;
      switch (item.moduleKey) {
        case 'ai_review_triage':
          return <String, dynamic>{
            'verdict': item.verdict.isNotEmpty ? item.verdict : 'approve_ai',
            'edited_translated': (p['ai_translated_text'] ??
                    p['ai_preview'] ??
                    p['translated'] ??
                    p['old_translated_text'] ??
                    '')
                .toString(),
          };
        case 'semantic_audit':
          final rawFlagged = (p['flagged'] is List)
              ? p['flagged'] as List
              : ((p['suspicious_pids'] is List) ? p['suspicious_pids'] as List : const []);
          final tids = <int>[];
          final edits = <int, String>{};
          for (final entry in rawFlagged) {
            if (entry is Map) {
              final tid = ((entry['translation_id'] ?? entry['tid']) as num?)?.toInt() ?? 0;
              if (tid > 0) {
                tids.add(tid);
                edits[tid] = (entry['translated'] ?? entry['ko'] ?? entry['suggested_ko'] ?? '').toString();
              }
            }
          }
          return <String, dynamic>{
            'target_action': 'ai_review',
            'selected_tids': tids,
            'edited_paragraphs': edits,
          };
        case 'separator_detect':
          final rawSep =
              p['detected_separators'] ?? p['recommended_separators'] ?? p['proposed_separators'] ?? const [];
          return <String, dynamic>{
            'separators': rawSep is List ? rawSep.map((e) => e.toString()).toList() : <String>[],
          };
        case 'book_tagging':
          final rawTags = p['recommended_tags'] ?? p['tags'] ?? const [];
          return <String, dynamic>{
            'tags': rawTags is List ? rawTags.map((e) => e.toString()).toList() : <String>[],
          };
        case 'illustration_match':
        case 'web_illustration_scan':
          return <String, dynamic>{
            'recommended_pid':
                (p['recommended_pid'] ?? p['best_after_pid'] ?? p['after_pid'] ?? 'END').toString(),
            'caption': (p['caption'] ?? '').toString(),
            'img_url': (p['img_url'] ?? '').toString(),
          };
        case 'reretranslate_routing':
          return <String, dynamic>{
            'recommended_model':
                (p['recommended_model'] ?? (item.verdict.isNotEmpty ? item.verdict : 'gemini-3.6-flash')).toString(),
            'edited_translated': (p['translated'] ?? p['cur_preview'] ?? '').toString(),
          };
        case 'character_disambig':
          final hasTrans = (p['translated'] ?? '').toString().trim().isNotEmpty;
          return <String, dynamic>{
            'action': (hasTrans && item.verdict == 'character_name') ? 'apply_translation' : 'confirm_only',
            'edited_translated': (p['translated'] ?? '').toString(),
            'exception_word': (p['source'] ?? p['source_term'] ?? '').toString(),
          };
        case 'web_ruby_audit':
          return <String, dynamic>{
            'edited_translated': (p['db_translated'] ?? '').toString(),
            'apply_clean_original': p['has_concatenated_in_db'] == true,
          };
        default:
          return <String, dynamic>{};
      }
    });
  }

  Map<String, dynamic>? _buildOverride(DecisionEvalItem item) {
    final d = _ensureDraft(item);
    switch (item.moduleKey) {
      case 'ai_review_triage':
        final txt = _primaryTextCtrls[item.id]?.text ?? (d['edited_translated'] ?? '').toString();
        return {
          'verdict': d['verdict'],
          'edited_translated': txt.trim().isNotEmpty ? txt : null,
        };
      case 'semantic_audit':
        final rawEdits = d['edited_paragraphs'] as Map<int, String>? ?? {};
        final outEdits = <String, String>{};
        for (final tid in (d['selected_tids'] as List<int>? ?? const [])) {
          final ctrlKey = '${item.id}_$tid';
          outEdits[tid.toString()] = _semanticEditCtrls[ctrlKey]?.text ?? rawEdits[tid] ?? '';
        }
        return {
          'target_action': d['target_action'],
          'selected_tids': d['selected_tids'],
          'edited_paragraphs': outEdits,
        };
      case 'separator_detect':
        return {'separators': d['separators']};
      case 'book_tagging':
        return {'tags': d['tags']};
      case 'illustration_match':
      case 'web_illustration_scan':
        final pid = (_primaryTextCtrls[item.id]?.text ?? d['recommended_pid'] ?? 'END').toString().trim();
        final cap = (_secondaryTextCtrls[item.id]?.text ?? d['caption'] ?? '').toString();
        return {
          'recommended_pid': pid.isEmpty ? 'END' : pid,
          'caption': cap,
          if (item.moduleKey == 'web_illustration_scan' && (d['img_url'] ?? '').toString().isNotEmpty)
            'img_url': d['img_url'],
        };
      case 'reretranslate_routing':
        final edited = (_primaryTextCtrls[item.id]?.text ?? d['edited_translated'] ?? '').toString();
        return {
          'recommended_model': d['recommended_model'],
          'edited_translated': edited.trim().isNotEmpty ? edited : null,
        };
      case 'character_disambig':
        return {
          'action': d['action'],
          'edited_translated': (_secondaryTextCtrls[item.id]?.text ?? d['edited_translated'] ?? '').toString(),
          'exception_word': (_primaryTextCtrls[item.id]?.text ?? d['exception_word'] ?? '').toString(),
        };
      case 'web_ruby_audit':
        final edited = (_primaryTextCtrls[item.id]?.text ?? d['edited_translated'] ?? '').toString();
        return {
          'edited_translated': edited.trim().isNotEmpty ? edited : null,
          'apply_clean_original': d['apply_clean_original'] == true,
        };
      default:
        return null;
    }
  }

  Future<void> _applyCurrentItem(DecisionEvalItem item) async {
    if (_isApplying) return;
    setState(() => _isApplying = true);
    try {
      final override = _buildOverride(item);
      final res = await DecisionsService.applyEvaluation(
        item.id,
        override: override,
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      _undoStack.add(item.id);
      _showSnack(res['message']?.toString() ?? 'DB 반영 완료');
      final remainingBefore = _items.length;
      await _loadEvaluations(silent: true);
      await _loadOverview(silent: true);
      if (mounted && _filterApplied == 0 && remainingBefore > 0 && _items.isEmpty) {
        _triggerCompletion('집중 검수 완료!', '남아 있던 모든 대기 결정을 DB에 반영했습니다.');
      }
    } catch (e) {
      _showSnack('반영 실패: $e', isError: true);
    } finally {
      if (mounted) setState(() => _isApplying = false);
    }
  }

  Future<void> _dismissItem(DecisionEvalItem item) async {
    if (_isApplying) return;
    setState(() => _isApplying = true);
    try {
      await DecisionsService.dismissEvaluation(
        item.id,
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      _undoStack.add(item.id);
      _showSnack('항목을 무시 처리했습니다.');
      final remainingBefore = _items.length;
      await _loadEvaluations(silent: true);
      await _loadOverview(silent: true);
      if (mounted && _filterApplied == 0 && remainingBefore > 0 && _items.isEmpty) {
        _triggerCompletion('검수 대기열 비움!', '남은 모든 결정 항목을 처리했습니다.');
      }
    } catch (e) {
      _showSnack('무시 실패: $e', isError: true);
    } finally {
      if (mounted) setState(() => _isApplying = false);
    }
  }

  Future<void> _undoEval(int evalId) async {
    if (_isApplying) return;
    setState(() => _isApplying = true);
    try {
      final res = await DecisionsService.undoEvaluation(
        evalId,
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      _undoStack.removeWhere((id) => id == evalId);
      _showSnack(res['message']?.toString() ?? 'Undo 복원 완료');
      await _loadEvaluations(silent: true, keepEvalId: evalId);
      await _loadOverview(silent: true);
    } catch (e) {
      _showSnack('Undo 실패: $e', isError: true);
    } finally {
      if (mounted) setState(() => _isApplying = false);
    }
  }

  Future<void> _requeueItem(DecisionEvalItem item) async {
    if (_isApplying) return;
    setState(() => _isApplying = true);
    try {
      final res = await DecisionsService.requeueEvaluation(
        item.id,
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      _showSnack(res['message']?.toString() ?? '재검토 대기열로 이동했습니다.');
      await _loadEvaluations(silent: true);
      await _loadOverview(silent: true);
    } catch (e) {
      _showSnack('재검토 실패: $e', isError: true);
    } finally {
      if (mounted) setState(() => _isApplying = false);
    }
  }

  Future<void> _copyText(String text, String label) async {
    await Clipboard.setData(ClipboardData(text: text));
    _showSnack('$label 복사되었습니다.');
  }

  Future<void> _startRemoteRun(String moduleKey, {int maxCalls = 0}) async {
    try {
      final reserve = int.tryParse(_reserveRpdCtrl.text.trim()) ?? 30;
      final res = await DecisionsService.startRun(
        moduleKey: moduleKey,
        maxCalls: maxCalls,
        reserveRpd: reserve,
        autoApply: _autoApplySwitch,
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      setState(() => _isRunningTask = true);
      _showSnack(res['message']?.toString() ?? '원격 실행 시작됨');
      await _loadOverview(silent: true);
    } catch (e) {
      _showSnack('실행 실패: $e', isError: true);
    }
  }

  Future<void> _stopRemoteRun() async {
    try {
      final res = await DecisionsService.stopRun(
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      _showSnack(res['message']?.toString() ?? '중지 요청됨');
      await _loadOverview(silent: true);
    } catch (e) {
      _showSnack('중지 실패: $e', isError: true);
    }
  }

  Future<void> _triggerRecheckLowClean() async {
    try {
      final res = await DecisionsService.recheckLowClean(
        moduleKey: _filterModule,
        autoApply: _autoApplySwitch,
        maxCalls: 20,
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      _showSnack(res['message']?.toString() ?? '저신뢰 클린 재확인 완료');
      await _loadAll(initial: false);
    } catch (e) {
      _showSnack('재확인 실패: $e', isError: true);
    }
  }

  Future<void> _runWebInspection() async {
    if (_inspectUrlCtrl.text.trim().isEmpty && _selectedInspectFolder.isEmpty) {
      _showSnack('작품을 선택하거나 에피소드 URL을 입력해주세요.', isError: true);
      return;
    }
    setState(() => _isInspectingWeb = true);
    try {
      final res = await DecisionsService.inspectOriginalWeb(
        url: _inspectUrlCtrl.text.trim(),
        folderName: _selectedInspectFolder,
        runDecisionApi: _webRunDecisionApi,
        autoSaveEval: _webAutoSaveEval,
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      if (!mounted) return;
      setState(() {
        _webInspectReport = res;
        _isInspectingWeb = false;
      });
      await _loadAll(initial: false);
    } catch (e) {
      if (!mounted) return;
      setState(() => _isInspectingWeb = false);
      _showSnack('원문 진단 실패: $e', isError: true);
    }
  }

  TextStyle _koStyle(ReaderThemeData theme, {double size = 14, FontWeight weight = FontWeight.normal}) {
    return FontHelper.getKoreanStyle(
      fontName: PreferencesService.koreanFont,
      baseStyle: TextStyle(
        color: theme.textColor,
        fontSize: size * _fontScale,
        fontWeight: weight,
        height: 1.65,
      ),
    );
  }

  TextStyle _jpStyle(ReaderThemeData theme, {double size = 13.5}) {
    return FontHelper.getJapaneseStyle(
      fontName: PreferencesService.japaneseFont,
      baseStyle: TextStyle(
        color: theme.originalTextColor,
        fontSize: size * _fontScale,
        height: 1.7,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = ReaderThemes.getTheme(PreferencesService.theme);
    final pendingTotal = _facets.byApplied['0'] ?? 0;

    return Scaffold(
      backgroundColor: theme.background,
      appBar: AppBar(
        backgroundColor: theme.surfaceColor,
        foregroundColor: theme.textColor,
        elevation: 0,
        title: Row(
          children: [
            const Text('⚖️ ', style: TextStyle(fontSize: 18)),
            Expanded(
              child: Text(
                '디시전 허브',
                style: TextStyle(
                  color: theme.textColor,
                  fontWeight: FontWeight.bold,
                  fontSize: 17,
                ),
                overflow: TextOverflow.ellipsis,
              ),
            ),
            if (pendingTotal > 0)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: theme.accentColor.withOpacity(0.15),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: theme.accentColor.withOpacity(0.4)),
                ),
                child: Text(
                  '대기 $pendingTotal',
                  style: TextStyle(
                    color: theme.accentColor,
                    fontSize: 11,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
          ],
        ),
        actions: [
          IconButton(
            tooltip: '글자 작게',
            icon: const Icon(Icons.text_decrease, size: 19),
            onPressed: () => setState(() => _fontScale = (_fontScale - 0.08).clamp(0.82, 1.38)),
          ),
          IconButton(
            tooltip: '글자 크게',
            icon: const Icon(Icons.text_increase, size: 19),
            onPressed: () => setState(() => _fontScale = (_fontScale + 0.08).clamp(0.82, 1.38)),
          ),
          if (_undoStack.isNotEmpty)
            IconButton(
              tooltip: '직전 작업 되돌리기 (Undo)',
              icon: Icon(Icons.undo, color: theme.accentColor),
              onPressed: _isApplying ? null : () => _undoEval(_undoStack.last),
            ),
          IconButton(
            tooltip: '새로고침',
            icon: const Icon(Icons.refresh),
            onPressed: () => _loadAll(initial: false),
          ),
        ],
        bottom: TabBar(
          controller: _tabController,
          labelColor: theme.accentColor,
          unselectedLabelColor: theme.subTextColor,
          indicatorColor: theme.accentColor,
          tabs: const [
            Tab(icon: Icon(Icons.style_outlined, size: 18), text: '집중 검수'),
            Tab(icon: Icon(Icons.bolt, size: 18), text: '원격 실행'),
            Tab(icon: Icon(Icons.language, size: 18), text: '원문 진단'),
          ],
        ),
      ),
      body: Stack(
        children: [
          TabBarView(
            controller: _tabController,
            children: [
              _buildFocusReviewTab(theme),
              _buildRemoteExecutionTab(theme),
              _buildWebInspectTab(theme),
            ],
          ),
          if (_showCompletionOverlay) _buildCompletionOverlay(theme),
        ],
      ),
    );
  }

  // ==================== TAB 1: 집중 검수 ====================

  Widget _buildFocusReviewTab(ReaderThemeData theme) {
    final isWide = MediaQuery.of(context).size.width >= 760;

    return RefreshIndicator(
      onRefresh: () => _loadAll(initial: false),
      child: Column(
        children: [
          _buildFilterBar(theme),
          Expanded(
            child: _isLoadingEvals && _items.isEmpty
                ? const Center(child: CircularProgressIndicator())
                : _items.isEmpty
                    ? _buildEmptyEvalState(theme)
                    : (_filterApplied == 0
                        ? _buildSingleFocusDeck(theme, isWide)
                        : _buildHistoryList(theme)),
          ),
        ],
      ),
    );
  }

  Widget _buildFilterBar(ReaderThemeData theme) {
    final byApplied = _facets.byApplied;
    final byMod = _facets.byModule;
    final byConf = _facets.byConfidence;
    final lowCleanCount = byConf['low_clean'] ?? (_overview['low_conf_clean_total'] as num?)?.toInt() ?? 0;

    return Container(
      padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
      decoration: BoxDecoration(
        color: theme.surfaceColor,
        border: Border(bottom: BorderSide(color: theme.borderColor)),
      ),
      child: Column(
        children: [
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                _buildDropdownChip<int?>(
                  theme: theme,
                  value: _filterApplied,
                  items: [
                    DropdownMenuItem(value: 0, child: Text('반영 대기 (${byApplied['0'] ?? 0}건)')),
                    DropdownMenuItem(value: 1, child: Text('반영 완료 (${byApplied['1'] ?? 0}건)')),
                    DropdownMenuItem(value: -1, child: Text('무시됨 (${byApplied['-1'] ?? 0}건)')),
                    DropdownMenuItem(value: null, child: Text('전체 (${byApplied['all'] ?? 0}건)')),
                  ],
                  onChanged: (v) {
                    setState(() {
                      _filterApplied = v;
                      _focusIndex = 0;
                    });
                    _loadEvaluations();
                  },
                ),
                const SizedBox(width: 8),
                _buildDropdownChip<String>(
                  theme: theme,
                  value: _moduleLabels.any((m) => m.key == _filterModule) ? _filterModule : '',
                  items: _moduleLabels.map((m) {
                    final cnt = m.key.isEmpty
                        ? (byMod['__all__'] ?? _items.length)
                        : (byMod[m.key] ?? 0);
                    return DropdownMenuItem(
                      value: m.key,
                      child: Text('${m.value} ($cnt건)'),
                    );
                  }).toList(),
                  onChanged: (v) {
                    setState(() {
                      _filterModule = v ?? '';
                      _focusIndex = 0;
                    });
                    _loadEvaluations();
                  },
                ),
                const SizedBox(width: 8),
                _buildDropdownChip<String>(
                  theme: theme,
                  value: _filterConfidence,
                  items: [
                    DropdownMenuItem(value: 'all', child: Text('모든 신뢰도 (${byConf['all'] ?? 0}건)')),
                    DropdownMenuItem(value: '0.90', child: Text('90%+ (${byConf['0.90'] ?? 0}건)')),
                    DropdownMenuItem(value: '0.80', child: Text('80%+ (${byConf['0.80'] ?? 0}건)')),
                    DropdownMenuItem(value: '0.70', child: Text('70%+ (${byConf['0.70'] ?? 0}건)')),
                    DropdownMenuItem(value: 'low_70', child: Text('70% 미만 (${byConf['low_70'] ?? 0}건)')),
                    DropdownMenuItem(value: 'low_clean', child: Text('저신뢰 클린 ($lowCleanCount건)')),
                  ],
                  onChanged: (v) {
                    setState(() {
                      _filterConfidence = v ?? 'all';
                      _focusIndex = 0;
                    });
                    _loadEvaluations();
                  },
                ),
                const SizedBox(width: 8),
                _buildDropdownChip<String>(
                  theme: theme,
                  value: _facets.byFolder.any((f) => f.folderName == _filterFolder) ? _filterFolder : '',
                  items: [
                    DropdownMenuItem(value: '', child: Text('전체 작품 (${_facets.folderTotal}건)')),
                    ..._facets.byFolder.map((f) => DropdownMenuItem(
                          value: f.folderName,
                          child: Text(
                            '${f.folderName} (${f.count}건)',
                            overflow: TextOverflow.ellipsis,
                          ),
                        )),
                  ],
                  onChanged: (v) {
                    setState(() {
                      _filterFolder = v ?? '';
                      _focusIndex = 0;
                    });
                    _loadEvaluations();
                  },
                ),
              ],
            ),
          ),
          const SizedBox(height: 8),
          TextField(
            controller: _searchController,
            style: TextStyle(color: theme.textColor, fontSize: 13),
            decoration: InputDecoration(
              isDense: true,
              hintText: '작품명, URL, 사유, 본문 키워드 검색...',
              hintStyle: TextStyle(color: theme.subTextColor, fontSize: 13),
              prefixIcon: Icon(Icons.search, size: 18, color: theme.subTextColor),
              suffixIcon: _searchController.text.isNotEmpty
                  ? IconButton(
                      icon: Icon(Icons.clear, size: 16, color: theme.subTextColor),
                      onPressed: () {
                        _searchController.clear();
                        _loadEvaluations();
                      },
                    )
                  : null,
              filled: true,
              fillColor: theme.background,
              contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(10),
                borderSide: BorderSide(color: theme.borderColor),
              ),
              enabledBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(10),
                borderSide: BorderSide(color: theme.borderColor),
              ),
            ),
            onChanged: (_) {
              _searchDebounce?.cancel();
              _searchDebounce = Timer(const Duration(milliseconds: 300), () {
                _focusIndex = 0;
                _loadEvaluations();
              });
            },
          ),
        ],
      ),
    );
  }

  Widget _buildDropdownChip<T>({
    required ReaderThemeData theme,
    required T value,
    required List<DropdownMenuItem<T>> items,
    required ValueChanged<T?> onChanged,
  }) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10),
      decoration: BoxDecoration(
        color: theme.background,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: theme.borderColor),
      ),
      child: DropdownButtonHideUnderline(
        child: DropdownButton<T>(
          value: value,
          dropdownColor: theme.surfaceColor,
          style: TextStyle(color: theme.textColor, fontSize: 12.5, fontWeight: FontWeight.w500),
          icon: Icon(Icons.arrow_drop_down, color: theme.subTextColor, size: 18),
          isDense: true,
          items: items,
          onChanged: onChanged,
        ),
      ),
    );
  }

  Widget _buildEmptyEvalState(ReaderThemeData theme) {
    return ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(32),
      children: [
        const SizedBox(height: 40),
        Icon(Icons.check_circle_outline, size: 56, color: theme.accentColor.withOpacity(0.7)),
        const SizedBox(height: 16),
        Center(
          child: Text(
            '조건에 해당하는 결정 항목이 없습니다.',
            style: _koStyle(theme, size: 15, weight: FontWeight.w600),
          ),
        ),
        const SizedBox(height: 8),
        Center(
          child: Text(
            '필터를 조정하거나 "원격 실행" 탭에서 새 판단을 수집해보세요.',
            style: TextStyle(color: theme.subTextColor, fontSize: 13),
            textAlign: TextAlign.center,
          ),
        ),
      ],
    );
  }

  Widget _buildSingleFocusDeck(ReaderThemeData theme, bool isWide) {
    final safeIdx = _focusIndex.clamp(0, _items.length - 1);
    final item = _items[safeIdx];
    final pct = (item.confidence * 100).round();

    final cardContent = SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(12, 10, 12, 24),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 780),
          child: Dismissible(
            key: ValueKey('eval_card_${item.id}'),
            confirmDismiss: (dir) async {
              if (_isApplying) return false;
              if (dir == DismissDirection.startToEnd) {
                await _applyCurrentItem(item);
              } else {
                await _dismissItem(item);
              }
              return false; // State list updates cleanly after server response
            },
            background: _buildSwipeBg(
              color: Colors.green.shade700,
              icon: Icons.check_circle,
              label: 'DB 반영',
              alignLeft: true,
            ),
            secondaryBackground: _buildSwipeBg(
              color: Colors.grey.shade700,
              icon: Icons.close,
              label: '무시 처리',
              alignLeft: false,
            ),
            child: Container(
              padding: EdgeInsets.all(isWide ? 20 : 14),
              decoration: BoxDecoration(
                color: theme.surfaceColor,
                borderRadius: BorderRadius.circular(16),
                border: Border.all(color: theme.borderColor),
                boxShadow: [
                  BoxShadow(
                    color: Colors.black.withOpacity(theme.isDark ? 0.25 : 0.06),
                    blurRadius: 12,
                    offset: const Offset(0, 4),
                  ),
                ],
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // Header row
                  Row(
                    children: [
                      _badge(item.moduleTitle, theme.accentColor, theme),
                      const SizedBox(width: 6),
                      _badge('${item.verdict} · $pct%', pct >= 85 ? Colors.teal : Colors.amber.shade800, theme),
                      if (item.lowConfClean) ...[
                        const SizedBox(width: 6),
                        _badge('저신뢰 클린', Colors.deepOrange, theme),
                      ],
                      const Spacer(),
                      Text(
                        '${safeIdx + 1} / ${_items.length}',
                        style: TextStyle(
                          color: theme.subTextColor,
                          fontWeight: FontWeight.bold,
                          fontSize: 12.5,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  if (item.folderName.isNotEmpty)
                    Text(
                      item.folderName,
                      style: _koStyle(theme, size: 14.5, weight: FontWeight.bold),
                    ),
                  if (item.targetUrl.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: 2),
                      child: SelectableText(
                        item.targetUrl,
                        style: TextStyle(color: theme.subTextColor, fontSize: 11.5),
                      ),
                    ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      OutlinedButton.icon(
                        onPressed: () => _copyText(item.buildFullCopyText(), '전체 상세 정보'),
                        icon: const Icon(Icons.copy_all, size: 16),
                        label: const Text('전체 복사', style: TextStyle(fontSize: 12)),
                      ),
                      const SizedBox(width: 8),
                      if (safeIdx > 0)
                        OutlinedButton(
                          onPressed: () => setState(() => _focusIndex = safeIdx - 1),
                          child: const Text('← 이전', style: TextStyle(fontSize: 12)),
                        ),
                      const Spacer(),
                      if (safeIdx < _items.length - 1)
                        TextButton(
                          onPressed: () => setState(() => _focusIndex = safeIdx + 1),
                          child: const Text('건너뛰기 →', style: TextStyle(fontSize: 12)),
                        ),
                    ],
                  ),
                  Divider(height: 22, color: theme.borderColor),
                  _buildModuleDetailAndEditor(item, theme),
                ],
              ),
            ),
          ),
        ),
      ),
    );

    return Column(
      children: [
        Expanded(child: cardContent),
        // Sticky Bottom Action Bar
        Container(
          padding: const EdgeInsets.fromLTRB(12, 10, 12, 12),
          decoration: BoxDecoration(
            color: theme.surfaceColor,
            border: Border(top: BorderSide(color: theme.borderColor)),
          ),
          child: SafeArea(
            top: false,
            child: Row(
              children: [
                if (_undoStack.isNotEmpty)
                  IconButton(
                    tooltip: 'Undo',
                    onPressed: _isApplying ? null : () => _undoEval(_undoStack.last),
                    icon: const Icon(Icons.undo),
                    color: Colors.amber.shade700,
                  ),
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: _isApplying ? null : () => _dismissItem(item),
                    icon: const Icon(Icons.close, size: 18),
                    label: const Text('무시'),
                  ),
                ),
                const SizedBox(width: 8),
                OutlinedButton(
                  onPressed: _isApplying ? null : () => _requeueItem(item),
                  child: const Text('재검토'),
                ),
                const SizedBox(width: 8),
                Expanded(
                  flex: 2,
                  child: ElevatedButton.icon(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: theme.accentColor,
                      foregroundColor: theme.onAccentColor,
                      padding: const EdgeInsets.symmetric(vertical: 12),
                    ),
                    onPressed: _isApplying ? null : () => _applyCurrentItem(item),
                    icon: _isApplying
                        ? SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: theme.onAccentColor,
                            ),
                          )
                        : const Icon(Icons.check, size: 18),
                    label: Text(_isApplying ? '반영 중...' : 'DB 반영 (확정)'),
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildSwipeBg({
    required Color color,
    required IconData icon,
    required String label,
    required bool alignLeft,
  }) {
    return Container(
      alignment: alignLeft ? Alignment.centerLeft : Alignment.centerRight,
      padding: const EdgeInsets.symmetric(horizontal: 24),
      decoration: BoxDecoration(
        color: color,
        borderRadius: BorderRadius.circular(16),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, color: Colors.white),
          const SizedBox(width: 8),
          Text(label, style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
        ],
      ),
    );
  }

  Widget _buildSegmentedBlock({
    required String label,
    required String? rawText,
    required ReaderThemeData theme,
    bool isJapanese = false,
  }) {
    final segments = DecisionEvalItem.segmentParagraphs(rawText);
    if (segments.isEmpty) return const SizedBox.shrink();
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: theme.background,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: theme.borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Text(
                label,
                style: TextStyle(
                  color: theme.subTextColor,
                  fontSize: 11.5,
                  fontWeight: FontWeight.bold,
                ),
              ),
              const Spacer(),
              InkWell(
                onTap: () => _copyText(rawText ?? '', label),
                child: Icon(Icons.copy, size: 15, color: theme.subTextColor),
              ),
            ],
          ),
          const SizedBox(height: 6),
          ...segments.asMap().entries.map((entry) {
            return Container(
              width: double.infinity,
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
              decoration: BoxDecoration(
                color: theme.surfaceColor,
                borderRadius: BorderRadius.circular(6),
                border: Border.all(color: theme.borderColor.withOpacity(0.6)),
              ),
              child: SelectableText(
                'P${entry.key + 1} · ${entry.value}',
                style: isJapanese ? _jpStyle(theme) : _koStyle(theme),
              ),
            );
          }),
        ],
      ),
    );
  }

  Widget _buildModuleDetailAndEditor(DecisionEvalItem item, ReaderThemeData theme) {
    final p = item.payload;
    final d = _ensureDraft(item);
    final reason = (p['reason'] ?? p['failure_reason'] ?? p['summary'] ?? '').toString();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (reason.isNotEmpty)
          Container(
            width: double.infinity,
            margin: const EdgeInsets.only(bottom: 10),
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: theme.accentColor.withOpacity(0.08),
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: theme.accentColor.withOpacity(0.25)),
            ),
            child: SelectableText('판단 사유: $reason', style: _koStyle(theme, size: 13.5)),
          ),
        ..._buildModuleSpecificWidgets(item, p, d, theme),
      ],
    );
  }

  List<Widget> _buildModuleSpecificWidgets(
    DecisionEvalItem item,
    Map<String, dynamic> p,
    Map<String, dynamic> d,
    ReaderThemeData theme,
  ) {
    switch (item.moduleKey) {
      case 'ai_review_triage':
        final ctrl = _primaryTextCtrls.putIfAbsent(
          item.id,
          () => TextEditingController(text: (d['edited_translated'] ?? '').toString()),
        );
        final currentPreview = (p['old_translated_text'] ?? p['current_preview'] ?? '').toString();
        final aiPreview = (p['ai_translated_text'] ?? p['ai_preview'] ?? '').toString();
        final origPreview = (p['original_text'] ?? p['orig_preview'] ?? '').toString();
        final diff = TextDiffHelper.computeDiff(currentPreview, ctrl.text);

        return [
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              ChoiceChip(
                label: const Text('AI 수정안 승인'),
                selected: d['verdict'] == 'approve_ai',
                onSelected: (_) => setState(() => d['verdict'] = 'approve_ai'),
              ),
              ChoiceChip(
                label: const Text('재재번역 큐 전환'),
                selected: d['verdict'] == 'reject_reretranslate',
                onSelected: (_) => setState(() => d['verdict'] = 'reject_reretranslate'),
              ),
              ChoiceChip(
                label: const Text('수동 보류'),
                selected: d['verdict'] == 'needs_human',
                onSelected: (_) => setState(() => d['verdict'] = 'needs_human'),
              ),
            ],
          ),
          const SizedBox(height: 10),
          _buildSegmentedBlock(label: '일본어 원문', rawText: origPreview, theme: theme, isJapanese: true),
          _buildSegmentedBlock(label: '기존 번역', rawText: currentPreview, theme: theme),
          if (currentPreview.isNotEmpty && aiPreview.isNotEmpty) ...[
            Container(
              width: double.infinity,
              margin: const EdgeInsets.only(bottom: 10),
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: theme.background,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: theme.borderColor),
              ),
              child: RichText(
                text: TextSpan(
                  children: TextDiffHelper.buildDiffSpans(
                    ops: diff.ops,
                    defaultTextColor: theme.textColor,
                    isDarkMode: theme.isDark,
                  ),
                ),
              ),
            ),
          ],
          TextField(
            controller: ctrl,
            maxLines: 5,
            style: _koStyle(theme),
            decoration: InputDecoration(
              labelText: '반영 전 번역문 직접 수정',
              border: OutlineInputBorder(borderRadius: BorderRadius.circular(10)),
            ),
            onChanged: (v) {
              d['edited_translated'] = v;
              setState(() {});
            },
          ),
        ];

      case 'semantic_audit':
        final rows = (p['flagged'] is List)
            ? p['flagged'] as List
            : ((p['suspicious_pids'] is List) ? p['suspicious_pids'] as List : const []);
        final selectedTids = (d['selected_tids'] as List<int>?) ?? <int>[];
        final edits = (d['edited_paragraphs'] as Map<int, String>?) ?? <int, String>{};

        return [
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              for (final entry in const [
                MapEntry('ai_review', 'AI 검수 대기열'),
                MapEntry('direct_save', '수정문 DB 직접 저장'),
                MapEntry('reretranslate', '재번역 큐'),
                MapEntry('highlight', '하이라이트 마킹'),
              ])
                ChoiceChip(
                  label: Text(entry.value),
                  selected: d['target_action'] == entry.key,
                  onSelected: (_) => setState(() => d['target_action'] = entry.key),
                ),
            ],
          ),
          const SizedBox(height: 8),
          ...rows.whereType<Map>().map((row) {
            final tid = ((row['translation_id'] ?? row['tid']) as num?)?.toInt() ?? 0;
            final pid = row['pid']?.toString() ?? '?';
            final orig = (row['original'] ?? row['orig'] ?? '').toString();
            final ko = (row['translated'] ?? row['ko'] ?? '').toString();
            final prob = row['prob'] is num ? '${((row['prob'] as num) * 100).round()}%' : '';
            final ctrlKey = '${item.id}_$tid';
            final editCtrl = _semanticEditCtrls.putIfAbsent(
              ctrlKey,
              () => TextEditingController(text: edits[tid] ?? ko),
            );
            final checked = selectedTids.contains(tid);
            return Container(
              margin: const EdgeInsets.only(bottom: 10),
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: theme.background,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: theme.borderColor),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      if (tid > 0)
                        Checkbox(
                          value: checked,
                          onChanged: (v) {
                            setState(() {
                              if (v == true && !selectedTids.contains(tid)) {
                                selectedTids.add(tid);
                              } else {
                                selectedTids.remove(tid);
                              }
                            });
                          },
                        ),
                      Text('PID $pid ${prob.isNotEmpty ? "· 의심 $prob" : ""}',
                          style: TextStyle(color: theme.accentColor, fontWeight: FontWeight.bold, fontSize: 12.5)),
                      const Spacer(),
                      IconButton(
                        icon: const Icon(Icons.copy, size: 16),
                        onPressed: () => _copyText('$orig\n$ko', 'PID $pid'),
                      ),
                    ],
                  ),
                  if (orig.isNotEmpty) SelectableText(orig, style: _jpStyle(theme)),
                  const SizedBox(height: 6),
                  if (tid > 0)
                    TextField(
                      controller: editCtrl,
                      maxLines: 3,
                      style: _koStyle(theme),
                      decoration: const InputDecoration(
                        isDense: true,
                        labelText: '반영할 번역문',
                        border: OutlineInputBorder(),
                      ),
                      onChanged: (v) => edits[tid] = v,
                    )
                  else
                    SelectableText(ko, style: _koStyle(theme)),
                ],
              ),
            );
          }),
        ];

      case 'web_ruby_audit':
        final ctrl = _primaryTextCtrls.putIfAbsent(
          item.id,
          () => TextEditingController(text: (d['edited_translated'] ?? '').toString()),
        );
        return [
          _buildSegmentedBlock(
            label: '정제된 원문 (루비 괄호 유지)',
            rawText: p['clean_original_with_parens']?.toString(),
            theme: theme,
            isJapanese: true,
          ),
          CheckboxListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: const Text('DB 원문의 훼손된 루비 결합도 정제 원문으로 교정'),
            value: d['apply_clean_original'] == true,
            onChanged: (v) => setState(() => d['apply_clean_original'] = v == true),
          ),
          const SizedBox(height: 6),
          TextField(
            controller: ctrl,
            maxLines: 4,
            style: _koStyle(theme),
            decoration: const InputDecoration(
              labelText: '번역문 수정 (선택)',
              border: OutlineInputBorder(),
            ),
            onChanged: (v) => d['edited_translated'] = v,
          ),
        ];

      case 'separator_detect':
        final seps = (d['separators'] as List<String>?) ?? <String>[];
        final addCtrl = _chipAddCtrls.putIfAbsent(item.id, () => TextEditingController());
        return [
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: seps
                .map((s) => InputChip(
                      label: Text(s),
                      onDeleted: () => setState(() => seps.remove(s)),
                    ))
                .toList(),
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: addCtrl,
                  decoration: const InputDecoration(
                    isDense: true,
                    hintText: '구분선 문자열 추가...',
                    border: OutlineInputBorder(),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              ElevatedButton(
                onPressed: () {
                  final val = addCtrl.text.trim();
                  if (val.isNotEmpty && !seps.contains(val)) {
                    setState(() {
                      seps.add(val);
                      addCtrl.clear();
                    });
                  }
                },
                child: const Text('추가'),
              ),
            ],
          ),
          const SizedBox(height: 10),
          _buildSegmentedBlock(
            label: '검출 샘플 라인',
            rawText: (p['sample_lines'] is List) ? (p['sample_lines'] as List).join('\n') : p['sample_lines']?.toString(),
            theme: theme,
          ),
        ];

      case 'book_tagging':
        final tags = (d['tags'] as List<String>?) ?? <String>[];
        final addCtrl = _chipAddCtrls.putIfAbsent(item.id, () => TextEditingController());
        return [
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: tags
                .map((t) => InputChip(
                      label: Text(t),
                      onDeleted: () => setState(() => tags.remove(t)),
                    ))
                .toList(),
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: addCtrl,
                  decoration: const InputDecoration(
                    isDense: true,
                    hintText: '새 태그 추가...',
                    border: OutlineInputBorder(),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              ElevatedButton(
                onPressed: () {
                  final val = addCtrl.text.trim();
                  if (val.isNotEmpty && !tags.contains(val)) {
                    setState(() {
                      tags.add(val);
                      addCtrl.clear();
                    });
                  }
                },
                child: const Text('추가'),
              ),
            ],
          ),
          const SizedBox(height: 10),
          _buildSegmentedBlock(label: '시놉시스 미리보기', rawText: p['synopsis_preview']?.toString(), theme: theme),
        ];

      case 'illustration_match':
      case 'web_illustration_scan':
        final pidCtrl = _primaryTextCtrls.putIfAbsent(
          item.id,
          () => TextEditingController(text: (d['recommended_pid'] ?? 'END').toString()),
        );
        final capCtrl = _secondaryTextCtrls.putIfAbsent(
          item.id,
          () => TextEditingController(text: (d['caption'] ?? '').toString()),
        );
        return [
          TextField(
            controller: pidCtrl,
            decoration: const InputDecoration(
              isDense: true,
              labelText: '삽화 배치 recommended_pid (예: p12 또는 END)',
              border: OutlineInputBorder(),
            ),
            onChanged: (v) => d['recommended_pid'] = v,
          ),
          const SizedBox(height: 8),
          TextField(
            controller: capCtrl,
            decoration: const InputDecoration(
              isDense: true,
              labelText: '삽화 캡션',
              border: OutlineInputBorder(),
            ),
            onChanged: (v) => d['caption'] = v,
          ),
          if ((p['img_url'] ?? '').toString().isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: SelectableText('이미지 URL: ${p['img_url']}', style: TextStyle(color: theme.subTextColor, fontSize: 12)),
            ),
          _buildSegmentedBlock(
            label: '주변 문단 미리보기',
            rawText: (p['paragraphs_preview'] is List) ? (p['paragraphs_preview'] as List).join('\n') : p['paragraphs_preview']?.toString(),
            theme: theme,
          ),
        ];

      case 'reretranslate_routing':
        final ctrl = _primaryTextCtrls.putIfAbsent(
          item.id,
          () => TextEditingController(text: (d['edited_translated'] ?? '').toString()),
        );
        const modelOptions = [
          'gemini-3.6-flash',
          'gemini-2.5-flash',
          'gemini-2.5-pro',
          'gemini-3.1-flash-lite-preview',
        ];
        final selectedModel = modelOptions.contains(d['recommended_model'])
            ? d['recommended_model'].toString()
            : modelOptions.first;
        return [
          DropdownButtonFormField<String>(
            value: selectedModel,
            decoration: const InputDecoration(isDense: true, labelText: '추천 모델', border: OutlineInputBorder()),
            items: modelOptions.map((m) => DropdownMenuItem(value: m, child: Text(m))).toList(),
            onChanged: (v) => setState(() => d['recommended_model'] = v ?? 'gemini-3.6-flash'),
          ),
          const SizedBox(height: 10),
          _buildSegmentedBlock(label: '원문', rawText: (p['original_text'] ?? p['orig_preview'])?.toString(), theme: theme, isJapanese: true),
          TextField(
            controller: ctrl,
            maxLines: 4,
            style: _koStyle(theme),
            decoration: const InputDecoration(labelText: '직접 교정 번역문 (비우면 모델 라우팅만 저장)', border: OutlineInputBorder()),
            onChanged: (v) => d['edited_translated'] = v,
          ),
        ];

      case 'character_disambig':
        final excCtrl = _primaryTextCtrls.putIfAbsent(
          item.id,
          () => TextEditingController(text: (d['exception_word'] ?? '').toString()),
        );
        final trCtrl = _secondaryTextCtrls.putIfAbsent(
          item.id,
          () => TextEditingController(text: (d['edited_translated'] ?? '').toString()),
        );
        return [
          Wrap(
            spacing: 8,
            children: [
              ChoiceChip(
                label: const Text('번역 교정 저장'),
                selected: d['action'] == 'apply_translation',
                onSelected: (_) => setState(() => d['action'] = 'apply_translation'),
              ),
              ChoiceChip(
                label: const Text('오탐 예외 규칙 추가'),
                selected: d['action'] == 'add_exception',
                onSelected: (_) => setState(() => d['action'] = 'add_exception'),
              ),
              ChoiceChip(
                label: const Text('판정 확인만'),
                selected: d['action'] == 'confirm_only',
                onSelected: (_) => setState(() => d['action'] = 'confirm_only'),
              ),
            ],
          ),
          const SizedBox(height: 8),
          TextField(
            controller: excCtrl,
            decoration: const InputDecoration(
              isDense: true,
              labelText: '예외 등록 원문/단어',
              border: OutlineInputBorder(),
            ),
            onChanged: (v) => d['exception_word'] = v,
          ),
          const SizedBox(height: 8),
          TextField(
            controller: trCtrl,
            maxLines: 3,
            style: _koStyle(theme),
            decoration: const InputDecoration(
              labelText: '번역 교정문',
              border: OutlineInputBorder(),
            ),
            onChanged: (v) => d['edited_translated'] = v,
          ),
          const SizedBox(height: 10),
          _buildSegmentedBlock(
            label: '원문 / 문맥',
            rawText: (p['original_text'] ?? (p['sample_pids'] is List ? (p['sample_pids'] as List).join('\n') : p['sample_pids']))?.toString(),
            theme: theme,
            isJapanese: true,
          ),
        ];

      default:
        const encoder = JsonEncoder.withIndent('  ');
        return [
          _buildSegmentedBlock(label: '상세 데이터 (JSON)', rawText: encoder.convert(p), theme: theme),
        ];
    }
  }

  Widget _buildHistoryList(ReaderThemeData theme) {
    return ListView.builder(
      padding: const EdgeInsets.all(12),
      itemCount: _items.length,
      itemBuilder: (context, idx) {
        final item = _items[idx];
        final pct = (item.confidence * 100).round();
        return Container(
          margin: const EdgeInsets.only(bottom: 10),
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: theme.surfaceColor,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: theme.borderColor),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  _badge(item.moduleTitle, theme.accentColor, theme),
                  const SizedBox(width: 6),
                  _badge(
                    item.applied == 1 ? '반영됨' : (item.applied == -1 ? '무시됨' : '대기'),
                    item.applied == 1 ? Colors.green : Colors.grey,
                    theme,
                  ),
                  const SizedBox(width: 6),
                  Text('$pct%', style: TextStyle(color: theme.subTextColor, fontSize: 12)),
                  const Spacer(),
                  if (item.canUndo)
                    TextButton.icon(
                      onPressed: _isApplying ? null : () => _undoEval(item.id),
                      icon: const Icon(Icons.undo, size: 16),
                      label: const Text('Undo', style: TextStyle(fontSize: 12)),
                    ),
                  IconButton(
                    icon: const Icon(Icons.copy_all, size: 17),
                    onPressed: () => _copyText(item.buildFullCopyText(), '전체 상세'),
                  ),
                ],
              ),
              if (item.folderName.isNotEmpty)
                Text(item.folderName, style: _koStyle(theme, size: 13.5, weight: FontWeight.bold)),
              if (item.payload['reason'] != null)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: SelectableText(
                    item.payload['reason'].toString(),
                    style: _koStyle(theme, size: 13),
                  ),
                ),
            ],
          ),
        );
      },
    );
  }

  // ==================== TAB 2: 원격 실행 ====================

  Widget _buildRemoteExecutionTab(ReaderThemeData theme) {
    final quota = (_overview['quota'] is Map) ? _overview['quota'] as Map : const {};
    final modules = (_overview['modules'] is List) ? _overview['modules'] as List : const [];
    final webModules = (_overview['web_modules'] is List) ? _overview['web_modules'] as List : const [];
    final activeTask = (_overview['active_task'] is Map) ? _overview['active_task'] as Map : const {};
    final lowCleanTotal = (_overview['low_conf_clean_total'] as num?)?.toInt() ?? 0;

    return RefreshIndicator(
      onRefresh: () => _loadOverview(silent: false),
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          if (_isLoadingOverview) ...[
            LinearProgressIndicator(color: theme.accentColor),
            const SizedBox(height: 8),
          ],
          // Quota telemetry
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: theme.surfaceColor,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: theme.borderColor),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Gemini Decisions 할당량 현황', style: _koStyle(theme, size: 15, weight: FontWeight.bold)),
                const SizedBox(height: 10),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceAround,
                  children: [
                    _telemetryStat('RPD 잔여', '${quota['rpd_remaining'] ?? 0} / ${quota['rpd_limit'] ?? 0}', theme),
                    _telemetryStat('RPM', '${quota['rpm_current'] ?? 0} / ${quota['rpm_limit'] ?? 0}', theme),
                    _telemetryStat('TPM', '${quota['tpm_current'] ?? 0} / ${quota['tpm_limit'] ?? 0}', theme),
                  ],
                ),
                if (activeTask['running'] == true) ...[
                  const SizedBox(height: 10),
                  LinearProgressIndicator(color: theme.accentColor),
                  const SizedBox(height: 6),
                  Text(
                    '실행 중: ${activeTask['module_key'] ?? ''} · ${activeTask['status_text'] ?? ''}',
                    style: TextStyle(color: theme.accentColor, fontSize: 12.5, fontWeight: FontWeight.w600),
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: 12),
          // Auto-sweep control card
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: theme.surfaceColor,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: theme.borderColor),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('전체 파이프라인 원격 실행 (Auto-Sweep)', style: _koStyle(theme, size: 15, weight: FontWeight.bold)),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: SwitchListTile(
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        title: const Text('고신뢰 자동 DB 반영', style: TextStyle(fontSize: 13)),
                        value: _autoApplySwitch,
                        onChanged: (v) => setState(() => _autoApplySwitch = v),
                      ),
                    ),
                    SizedBox(
                      width: 96,
                      child: TextField(
                        controller: _reserveRpdCtrl,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(
                          isDense: true,
                          labelText: '보존 RPD',
                          border: OutlineInputBorder(),
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: ElevatedButton.icon(
                        style: ElevatedButton.styleFrom(
                          backgroundColor: theme.accentColor,
                          foregroundColor: theme.onAccentColor,
                        ),
                        onPressed: _isRunningTask ? null : () => _startRemoteRun('auto_sweep', maxCalls: 0),
                        icon: const Icon(Icons.play_arrow),
                        label: const Text('Auto-Sweep 시작'),
                      ),
                    ),
                    const SizedBox(width: 8),
                    OutlinedButton.icon(
                      onPressed: _isRunningTask ? _stopRemoteRun : null,
                      icon: const Icon(Icons.stop),
                      label: const Text('중지'),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                OutlinedButton.icon(
                  onPressed: _triggerRecheckLowClean,
                  icon: const Icon(Icons.refresh),
                  label: Text('저신뢰 클린 Pass-2 재확인 ($lowCleanTotal건)'),
                ),
              ],
            ),
          ),
          const SizedBox(height: 14),
          Text('개별 모듈 원격 실행', style: _koStyle(theme, size: 15, weight: FontWeight.bold)),
          const SizedBox(height: 8),
          ...[...modules, ...webModules].whereType<Map>().map((m) {
            final key = (m['key'] ?? m['module_key'] ?? '').toString();
            final title = (m['title'] ?? key).toString();
            final pending = m['pending_count'] ?? m['eval_pending'] ?? 0;
            return Container(
              margin: const EdgeInsets.only(bottom: 8),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: theme.surfaceColor,
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: theme.borderColor),
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(title, style: _koStyle(theme, size: 14, weight: FontWeight.w600)),
                        Text('대기/대상: $pending', style: TextStyle(color: theme.subTextColor, fontSize: 12)),
                      ],
                    ),
                  ),
                  TextButton(
                    onPressed: _isRunningTask ? null : () => _startRemoteRun(key, maxCalls: 20),
                    child: const Text('20콜'),
                  ),
                  ElevatedButton(
                    onPressed: _isRunningTask ? null : () => _startRemoteRun(key, maxCalls: 100),
                    child: const Text('100콜'),
                  ),
                ],
              ),
            );
          }),
        ],
      ),
    );
  }

  Widget _telemetryStat(String label, String val, ReaderThemeData theme) {
    return Column(
      children: [
        Text(label, style: TextStyle(color: theme.subTextColor, fontSize: 11.5)),
        const SizedBox(height: 4),
        Text(val, style: TextStyle(color: theme.textColor, fontSize: 14, fontWeight: FontWeight.bold)),
      ],
    );
  }

  // ==================== TAB 3: 원문 웹페이지 방문 진단 ====================

  Widget _buildWebInspectTab(ReaderThemeData theme) {
    final books = (_overview['normal_books'] is List) ? _overview['normal_books'] as List : const [];
    final bookNames = books
        .map((b) => b is Map ? (b['folder_name'] ?? '').toString() : b.toString())
        .where((s) => s.isNotEmpty)
        .toList();

    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: theme.surfaceColor,
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: theme.borderColor),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('원문 웹페이지 직접 방문 진단', style: _koStyle(theme, size: 15, weight: FontWeight.bold)),
              const SizedBox(height: 10),
              if (bookNames.isNotEmpty) ...[
                DropdownButtonFormField<String>(
                  value: bookNames.contains(_selectedInspectFolder) ? _selectedInspectFolder : '',
                  isExpanded: true,
                  decoration: const InputDecoration(isDense: true, labelText: '작품 선택 (선택)', border: OutlineInputBorder()),
                  items: [
                    const DropdownMenuItem(value: '', child: Text('직접 URL 입력')),
                    ...bookNames.map((n) => DropdownMenuItem(value: n, child: Text(n, overflow: TextOverflow.ellipsis))),
                  ],
                  onChanged: (v) => setState(() => _selectedInspectFolder = v ?? ''),
                ),
                const SizedBox(height: 8),
              ],
              TextField(
                controller: _inspectUrlCtrl,
                decoration: const InputDecoration(
                  isDense: true,
                  labelText: '원문 에피소드 URL',
                  hintText: 'https://ncode.syosetu.com/...',
                  border: OutlineInputBorder(),
                ),
              ),
              SwitchListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                title: const Text('Gemini Decisions 정밀 검수 병행', style: TextStyle(fontSize: 13)),
                value: _webRunDecisionApi,
                onChanged: (v) => setState(() => _webRunDecisionApi = v),
              ),
              SwitchListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                title: const Text('발견 결과를 집중 검수 큐에 저장', style: TextStyle(fontSize: 13)),
                value: _webAutoSaveEval,
                onChanged: (v) => setState(() => _webAutoSaveEval = v),
              ),
              const SizedBox(height: 6),
              SizedBox(
                width: double.infinity,
                child: ElevatedButton.icon(
                  style: ElevatedButton.styleFrom(
                    backgroundColor: theme.accentColor,
                    foregroundColor: theme.onAccentColor,
                    padding: const EdgeInsets.symmetric(vertical: 12),
                  ),
                  onPressed: _isInspectingWeb ? null : _runWebInspection,
                  icon: _isInspectingWeb
                      ? SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2, color: theme.onAccentColor))
                      : const Icon(Icons.travel_explore),
                  label: Text(_isInspectingWeb ? '원문 HTML 수집·분석 중...' : '웹페이지 방문 진단 시작'),
                ),
              ),
            ],
          ),
        ),
        if (_webInspectReport != null) ...[
          const SizedBox(height: 14),
          _buildWebInspectResultCard(_webInspectReport!, theme),
        ],
      ],
    );
  }

  Widget _buildWebInspectResultCard(Map<String, dynamic> rep, ReaderThemeData theme) {
    final illFound = (rep['illustrations_found'] is List) ? rep['illustrations_found'] as List : const [];
    final rubyPids = (rep['ruby_pids'] is List) ? rep['ruby_pids'] as List : const [];
    final rubyParas = (rep['ruby_paragraphs'] is List) ? rep['ruby_paragraphs'] as List : const [];
    final extra = (rep['extra_diagnostics'] is Map) ? rep['extra_diagnostics'] as Map : const {};
    final created = (rep['created_evaluations'] is List) ? rep['created_evaluations'] as List : const [];

    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: theme.surfaceColor,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: theme.borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              _badge('${rep['platform'] ?? 'unknown'} · HTTP ${rep['http_status'] ?? '-'}', theme.accentColor, theme),
              const Spacer(),
              if (created.isNotEmpty)
                TextButton(
                  onPressed: () {
                    _filterApplied = 0;
                    _loadEvaluations();
                    _tabController.animateTo(0);
                  },
                  child: Text('생성된 ${created.length}건 검수 →'),
                ),
            ],
          ),
          const SizedBox(height: 6),
          if ((rep['episode_title'] ?? '').toString().isNotEmpty)
            Text(rep['episode_title'].toString(), style: _koStyle(theme, size: 14.5, weight: FontWeight.bold)),
          const SizedBox(height: 10),
          Text('삽화 발견 (${illFound.length}개)', style: _koStyle(theme, size: 13.5, weight: FontWeight.bold)),
          const SizedBox(height: 4),
          if (illFound.isEmpty)
            Text('원문 내 삽화 태그 없음', style: TextStyle(color: theme.subTextColor, fontSize: 12.5))
          else
            ...illFound.whereType<Map>().map((ill) => Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: SelectableText(
                    '• after_pid ${ill['after_pid']}: ${ill['img_url']} (${ill['alt'] ?? ''})',
                    style: _koStyle(theme, size: 12.5),
                  ),
                )),
          const SizedBox(height: 10),
          Text('루비(후리가나) 포함 PID (${rubyPids.length}문단)', style: _koStyle(theme, size: 13.5, weight: FontWeight.bold)),
          const SizedBox(height: 4),
          if (rubyPids.isEmpty)
            Text('루비 태그 없음', style: TextStyle(color: theme.subTextColor, fontSize: 12.5))
          else
            Wrap(
              spacing: 6,
              runSpacing: 4,
              children: rubyPids.map((pid) => _badge('PID $pid', Colors.indigo, theme)).toList(),
            ),
          if (rubyParas.any((e) => e is Map && e['has_concatenated_in_db'] == true)) ...[
            const SizedBox(height: 6),
            const Text(
              '⚠️ DB 내 루비 결합 훼손 의심 문단이 감지되었습니다. 집중 검수 탭에서 바로 수정/저장할 수 있습니다.',
              style: TextStyle(color: Colors.redAccent, fontSize: 12.5, fontWeight: FontWeight.w600),
            ),
          ],
          if (extra.isNotEmpty) ...[
            const SizedBox(height: 10),
            Text('추가 DOM 진단', style: _koStyle(theme, size: 13.5, weight: FontWeight.bold)),
            SelectableText(
              '강조점 PID: ${extra['emphasis_pids'] ?? []} · 본문 변경율: ${extra['revision_diff']?['diff_ratio'] ?? 0}',
              style: _koStyle(theme, size: 12.5),
            ),
          ],
        ],
      ),
    );
  }

  Widget _badge(String label, Color color, ReaderThemeData theme) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withOpacity(theme.isDark ? 0.25 : 0.12),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: color.withOpacity(0.4)),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: theme.isDark ? color.withOpacity(0.95) : color,
          fontSize: 11.5,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }

  Widget _buildCompletionOverlay(ReaderThemeData theme) {
    return Positioned.fill(
      child: Material(
        color: Colors.black.withOpacity(0.65),
        child: Stack(
          alignment: Alignment.center,
          children: [
            Positioned.fill(
              child: AnimatedBuilder(
                animation: _confettiController,
                builder: (_, __) => CustomPaint(
                  painter: _ConfettiPainter(progress: _confettiController.value),
                ),
              ),
            ),
            Container(
              margin: const EdgeInsets.all(24),
              padding: const EdgeInsets.all(24),
              constraints: const BoxConstraints(maxWidth: 400),
              decoration: BoxDecoration(
                color: theme.surfaceColor,
                borderRadius: BorderRadius.circular(20),
                border: Border.all(color: Colors.tealAccent.withOpacity(0.5), width: 1.5),
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const CircleAvatar(
                    radius: 32,
                    backgroundColor: Color(0xFF10B981),
                    child: Icon(Icons.check, color: Colors.white, size: 36),
                  ),
                  const SizedBox(height: 16),
                  Text(_completionTitle, style: _koStyle(theme, size: 19, weight: FontWeight.bold)),
                  const SizedBox(height: 8),
                  Text(
                    _completionSubtitle,
                    style: TextStyle(color: theme.subTextColor, fontSize: 13.5),
                    textAlign: TextAlign.center,
                  ),
                  const SizedBox(height: 20),
                  SizedBox(
                    width: double.infinity,
                    child: ElevatedButton(
                      style: ElevatedButton.styleFrom(
                        backgroundColor: theme.accentColor,
                        foregroundColor: theme.onAccentColor,
                      ),
                      onPressed: () => setState(() => _showCompletionOverlay = false),
                      child: const Text('확인'),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ConfettiPainter extends CustomPainter {
  final double progress;
  _ConfettiPainter({required this.progress});

  @override
  void paint(Canvas canvas, Size size) {
    final colors = [
      Colors.tealAccent,
      Colors.amber,
      Colors.pinkAccent,
      Colors.lightBlueAccent,
      Colors.greenAccent,
    ];
    final paint = Paint();
    for (int i = 0; i < 42; i++) {
      final seed = (i * 9301 + 49297) % 233280;
      final rx = (seed % 1000) / 1000.0;
      final speed = 0.7 + ((seed ~/ 13) % 100) / 100.0;
      final drift = math.sin(progress * 6 + i) * 18;
      final x = rx * size.width + drift;
      final y = (progress * speed * 1.25 * size.height) - 30;
      if (y < 0 || y > size.height) continue;
      paint.color = colors[i % colors.length].withOpacity((1.0 - progress * 0.75).clamp(0.0, 1.0));
      canvas.drawRect(Rect.fromLTWH(x, y, 8, 5), paint);
    }
  }

  @override
  bool shouldRepaint(covariant _ConfettiPainter oldDelegate) => oldDelegate.progress != progress;
}
