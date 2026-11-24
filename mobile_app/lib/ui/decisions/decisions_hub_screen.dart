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
import '../viewer/novel_ruby_text.dart';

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
  bool _isPollingStatus = false;
  bool _isInspectingWeb = false;
  bool _showCompletionOverlay = false;
  bool _showSearchBar = false;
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
  final Map<int, int> _semanticSegIdxMap = {};
  final Map<int, bool> _semanticShowAllMap = {};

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
    MapEntry('ruby_paren_audit', '괄호·루비 분리'),
    MapEntry('separator_detect', '구분선 탐지'),
    MapEntry('book_tagging', '작품 태깅'),
    MapEntry('illustration_match', '삽화 매칭'),
    MapEntry('reretranslate_routing', '재재번역 라우팅'),
    MapEntry('character_disambig', '인명 동음이의'),
    MapEntry('web_ruby_audit', '웹 루비 검수'),
    MapEntry('web_illustration_scan', '웹 삽화 스캔'),
    MapEntry('web_page_audit', '웹 본문·강조점 진단'),
  ];

  static const String _wordCorePattern =
      r'[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+(?:[・·][가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+)*';

  static final RegExp _pipeRubyTokenRegex = RegExp(
    r'[|｜](?:【[^|｜《》【】\r\n]{1,40}?】?|\[[^|｜《》\[\]\r\n]{1,40}?\]?|『[^|｜《》『』\r\n]{1,40}?』?|「[^|｜《》「」\r\n]{1,40}?」?|[〈＜<][^|｜《》〈〉＜＞<>\r\n]{1,40}?[〉＞>]?|[（(][^|｜《》（）()\r\n]{1,40}?[）)]?|[^|｜《》\[\]【】「」『』()\r\n]{1,40}?)[ \t]*《[^《》\r\n]{1,60}》',
  );
  static final RegExp _bracketInnerParenRegex = RegExp(
    r'([【\[『])([가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ][가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ・· \t]{0,30}?)[ \t]*[（(](?!\s*[・·•丶﹅]+\s*[）)])([^）)\r\n]{1,40})[）)]([】\]』])',
  );
  static final RegExp _attachedParenTokenRegex = RegExp(
    r'(?:([가-힣]{1,10})([ \t]+))?(【[^|｜《》【】()\r\n]{1,30}】|\[[^|｜《》\[\]()\r\n]{1,30}\]|『[^|｜《》『』()\r\n]{1,30}』|' +
        _wordCorePattern +
        r')[（(](?!\s*[・·•丶﹅]+\s*[）)])([^）)\r\n]{1,40})[）)]',
  );
  static final RegExp _unpipedAngleTokenRegex = RegExp(
    r'(?<![|｜])(【[^|｜《》【】\r\n]{1,30}】|\[[^|｜《》\[\]\r\n]{1,30}\]|『[^|｜《》『』\r\n]{1,30}』|' +
        _wordCorePattern +
        r')《([^《》\r\n]{1,60})》',
  );
  static final RegExp _unpipedPossessiveAngleRegex = RegExp(
    r'(?<![|｜])(【[^|｜《》【】\r\n]{1,30}】|\[[^|｜《》\[\]\r\n]{1,30}\]|『[^|｜《》『』\r\n]{1,30}』|(?:[가-힣]{1,10}의\s+)?' +
        _wordCorePattern +
        r')《([^《》\r\n]{1,60})》',
  );
  static final RegExp _digitsOnlyRegex = RegExp(r'^\d+$');
  static const Set<String> _nonCompoundW1Set = {
    '그런','이런','저런','어떤','모든','다른','같은','작은','많은','적은','높은','낮은','깊은','넓은','짧은','빠른','느린','나쁜','좋은','싫은',
    '크게','작게','다시','이미','아직','모두','함께','같이','매우','아주','너무','가장','제일','특히','물론','설마','혹시','과연','역시','결국',
    '마침','방금','지금','오늘','내일','어제','여기','거기','저기','어디','누구','무엇','우리','너희','그들','자신','서로','혼자','위해','인해',
    '통해','대해','향해','위한','대한','향한','따른','관한','의한','닮은','내겐','이건','그건','저건','나의','너의','그의','년의','명의',
    '나도','너도','그도','이도','말도','힘도','몸도','눈도','손도',
  };
  static final RegExp _nonCompoundW1EndRegex = RegExp(
    r'[은는이가을를에만과와로면며고서해겐건게른운인던할한될된진신본쓴간온선힌린친긴]$',
  );
  static final RegExp _compoundCoreRegex = RegExp(r'^[가-힣・·]{1,12}$');

  String _toCharBoutenMarkup(String text) {
    if (text.isEmpty) return text;
    final buf = StringBuffer();
    for (final rune in text.runes) {
      final ch = String.fromCharCode(rune);
      if (ch.trim().isEmpty) {
        buf.write(ch);
      } else {
        buf.write('$ch(・)');
      }
    }
    return buf.toString();
  }

  String _convertKoParenToRubyPipe(String text) {
    if (text.isEmpty || (!text.contains('(') && !text.contains('（'))) return text;
    String convertSegment(String seg) {
      final s1 = seg.replaceAllMapped(_bracketInnerParenRegex, (m) {
        final body = (m.group(2) ?? '').trim();
        final inside = (m.group(3) ?? '').trim();
        if (body.isEmpty || inside.isEmpty || _digitsOnlyRegex.hasMatch(inside)) return m.group(0)!;
        return '${m.group(1)}｜$body《$inside》${m.group(4)}';
      });
      return s1.replaceAllMapped(_attachedParenTokenRegex, (m) {
        final prefix = m.group(1) ?? '';
        final sp = m.group(2) ?? '';
        final core = m.group(3) ?? '';
        final inside = (m.group(4) ?? '').trim();
        if (core.isEmpty || inside.isEmpty || _digitsOnlyRegex.hasMatch(inside)) return m.group(0)!;
        if (prefix.isNotEmpty) {
          final isBracketCore = core.startsWith('【') || core.startsWith('[') || core.startsWith('『');
          final isPossessive = !isBracketCore && prefix.endsWith('의');
          final isCompound = !isBracketCore &&
              prefix.length == 2 &&
              !_nonCompoundW1Set.contains(prefix) &&
              !_nonCompoundW1EndRegex.hasMatch(prefix) &&
              _compoundCoreRegex.hasMatch(core);
          if (isPossessive || isCompound) {
            return '｜$prefix$sp$core《$inside》';
          }
          return '$prefix$sp｜$core《$inside》';
        }
        return '｜$core《$inside》';
      });
    }

    final buf = StringBuffer();
    int last = 0;
    for (final m in _pipeRubyTokenRegex.allMatches(text)) {
      buf.write(convertSegment(text.substring(last, m.start)));
      buf.write(m.group(0));
      last = m.end;
    }
    buf.write(convertSegment(text.substring(last)));
    return buf.toString();
  }

  bool _isTaskActive(dynamic rawTask) {
    if (rawTask is! Map) return false;
    if (rawTask['running'] == true) return true;
    final st = rawTask['state']?.toString();
    return st == 'PENDING' || st == 'PROGRESS';
  }

  int _taskPercent(Map task) {
    final meta = task['meta'] is Map ? task['meta'] as Map : const {};
    final p = task['percentage'] ?? meta['percentage'] ?? 0;
    return p is num ? p.round().clamp(0, 100) : 0;
  }

  int _taskCurrent(Map task) {
    final meta = task['meta'] is Map ? task['meta'] as Map : const {};
    final v = task['current'] ?? meta['current'] ?? 0;
    return v is num ? v.toInt() : 0;
  }

  int _taskTotal(Map task) {
    final meta = task['meta'] is Map ? task['meta'] as Map : const {};
    final v = task['total'] ?? meta['total'] ?? 0;
    return v is num ? v.toInt() : 0;
  }

  String _taskModuleLabel(Map task) {
    final title = (task['module_title'] ?? '').toString().trim();
    if (title.isNotEmpty) return title;
    final key = (task['module_key'] ?? '').toString().trim();
    if (key.isEmpty || key == 'auto_sweep') return '전체 Auto-Sweep';
    for (final e in _moduleLabels) {
      if (e.key == key) return e.value;
    }
    return key;
  }

  String _taskStatusText(Map task) {
    final meta = task['meta'] is Map ? task['meta'] as Map : const {};
    final txt = (task['status_text'] ?? meta['status'] ?? task['status'] ?? '').toString().trim();
    return txt.isNotEmpty ? txt : 'PC 백그라운드 작업 진행 중...';
  }

  int _quotaRpdRemaining(Map q) {
    final v = q['remaining_rpd'] ?? q['rpd_remaining'] ?? 0;
    return v is num ? v.toInt() : 0;
  }

  int _quotaRpdLimit(Map q) {
    final v = q['quota_limit'] ?? q['rpd_limit'] ?? 0;
    return v is num ? v.toInt() : 0;
  }

  int _pendingTotalFromOverview(Map<String, dynamic> src) {
    final raw = src['evaluation_summary'];
    if (raw is! Map) return 0;
    var sum = 0;
    for (final v in raw.values) {
      if (v is Map) {
        final p = v['pending'];
        if (p is num) sum += p.toInt();
      }
    }
    return sum;
  }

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
      if (mounted) {
        _pollStatus();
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

  Future<void> _pollStatus() async {
    if (_isPollingStatus || _isApplying) return;
    _isPollingStatus = true;
    try {
      final statusData = await DecisionsService.fetchStatus(
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      if (!mounted) return;
      if (!statusData.containsKey('quota') && !statusData.containsKey('active_task')) {
        return;
      }
      final prevPending = _pendingTotalFromOverview(_overview);
      final wasRunning = _isRunningTask;
      final running = _isTaskActive(statusData['active_task']);
      final nextOverview = Map<String, dynamic>.from(_overview);
      for (final k in const ['quota', 'active_task', 'evaluation_summary', 'low_conf_clean_counts', 'low_conf_clean_total']) {
        if (statusData.containsKey(k)) {
          nextOverview[k] = statusData[k];
        }
      }
      final nextPending = _pendingTotalFromOverview(nextOverview);
      setState(() {
        _overview = nextOverview;
        _isRunningTask = running;
      });
      if ((wasRunning && !running) || (!wasRunning && running) || (prevPending != nextPending)) {
        await _loadEvaluations(silent: true);
        if (wasRunning && !running) {
          await _loadOverview(silent: true);
        }
      }
    } catch (_) {
      // Quietly ignore polling transients so mobile doesn't spam snackbars
    } finally {
      _isPollingStatus = false;
    }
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
      final running = _isTaskActive(activeTask);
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
          final rawDbTrans = (p['db_translated'] ?? '').toString();
          final sugTrans = (p['suggested_translated'] ?? '').toString();
          String initEdited = sugTrans.isNotEmpty ? sugTrans : rawDbTrans;
          if (item.verdict != 'standard_furigana' &&
              (rawDbTrans.contains('(') || rawDbTrans.contains('（'))) {
            final converted = _convertKoParenToRubyPipe(rawDbTrans);
            if (converted != rawDbTrans) {
              initEdited = converted;
            }
          }
          return <String, dynamic>{
            'edited_translated': initEdited,
            'apply_clean_original': true,
          };
        case 'ruby_paren_audit':
          final rawRpTrans = (p['translated'] ?? '').toString();
          final rawRpSugg = (p['suggested_translated'] ?? '').toString();
          String initRp = rawRpSugg.isNotEmpty ? rawRpSugg : rawRpTrans;
          if (item.verdict == 'legacy_paren_to_ruby' && rawRpTrans.isNotEmpty) {
            final convertedRp = _convertKoParenToRubyPipe(rawRpTrans);
            if (convertedRp != rawRpTrans) {
              initRp = convertedRp;
            }
          }
          return <String, dynamic>{
            'verdict': item.verdict.isNotEmpty ? item.verdict : 'normal_paren_keep',
            'edited_translated': initRp,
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
      case 'ruby_paren_audit':
        final rpEdited = (_primaryTextCtrls[item.id]?.text ?? d['edited_translated'] ?? '').toString();
        return {
          'verdict': d['verdict'],
          'edited_translated': rpEdited.trim().isNotEmpty ? rpEdited : null,
        };
      default:
        return null;
    }
  }

  Future<void> _syncStatusOnly() async {
    try {
      final statusData = await DecisionsService.fetchStatus(
        client: widget.httpClient,
        baseUrl: widget.baseUrlOverride,
      );
      if (!mounted) return;
      if (!statusData.containsKey('quota') && !statusData.containsKey('active_task')) return;
      final nextOverview = Map<String, dynamic>.from(_overview);
      for (final k in const ['quota', 'active_task', 'evaluation_summary', 'low_conf_clean_counts', 'low_conf_clean_total']) {
        if (statusData.containsKey(k)) {
          nextOverview[k] = statusData[k];
        }
      }
      setState(() {
        _overview = nextOverview;
        _isRunningTask = _isTaskActive(statusData['active_task']);
      });
    } catch (_) {}
  }

  void _syncAfterMutationQuietly({int? keepEvalId}) {
    unawaited(Future.wait([
      _loadEvaluations(silent: true, keepEvalId: keepEvalId),
      _syncStatusOnly(),
    ]));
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
      if (!mounted) return;
      final remainingBefore = _items.length;
      final nextItems = List<DecisionEvalItem>.from(_items)..removeWhere((x) => x.id == item.id);
      _drafts.remove(item.id);
      setState(() {
        _items = nextItems;
        if (_focusIndex >= nextItems.length) {
          _focusIndex = nextItems.isEmpty ? 0 : nextItems.length - 1;
        }
        _isApplying = false;
      });
      if (_filterApplied == 0 && remainingBefore > 0 && nextItems.isEmpty) {
        _triggerCompletion('집중 검수 완료!', '남아 있던 모든 대기 결정을 DB에 반영했습니다.');
      }
      _syncAfterMutationQuietly();
    } catch (e) {
      _showSnack('반영 실패: $e', isError: true);
    } finally {
      if (mounted && _isApplying) setState(() => _isApplying = false);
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
      if (!mounted) return;
      final remainingBefore = _items.length;
      final nextItems = List<DecisionEvalItem>.from(_items)..removeWhere((x) => x.id == item.id);
      _drafts.remove(item.id);
      setState(() {
        _items = nextItems;
        if (_focusIndex >= nextItems.length) {
          _focusIndex = nextItems.isEmpty ? 0 : nextItems.length - 1;
        }
        _isApplying = false;
      });
      if (_filterApplied == 0 && remainingBefore > 0 && nextItems.isEmpty) {
        _triggerCompletion('검수 대기열 비움!', '남은 모든 결정 항목을 처리했습니다.');
      }
      _syncAfterMutationQuietly();
    } catch (e) {
      _showSnack('무시 실패: $e', isError: true);
    } finally {
      if (mounted && _isApplying) setState(() => _isApplying = false);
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
      if (mounted) setState(() => _isApplying = false);
      unawaited(_syncStatusOnly());
    } catch (e) {
      _showSnack('Undo 실패: $e', isError: true);
    } finally {
      if (mounted && _isApplying) setState(() => _isApplying = false);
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
      if (!mounted) return;
      final nextItems = List<DecisionEvalItem>.from(_items)..removeWhere((x) => x.id == item.id);
      _drafts.remove(item.id);
      setState(() {
        _items = nextItems;
        if (_focusIndex >= nextItems.length) {
          _focusIndex = nextItems.isEmpty ? 0 : nextItems.length - 1;
        }
        _isApplying = false;
      });
      _syncAfterMutationQuietly();
    } catch (e) {
      _showSnack('재검토 실패: $e', isError: true);
    } finally {
      if (mounted && _isApplying) setState(() => _isApplying = false);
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
      await _syncStatusOnly();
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
      await _syncStatusOnly();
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

  Widget _buildGlobalSyncStrip(ReaderThemeData theme) {
    final activeTask = _overview['active_task'];
    if (!_isTaskActive(activeTask) || activeTask is! Map) {
      return const SizedBox.shrink();
    }
    final pct = _taskPercent(activeTask);
    final cur = _taskCurrent(activeTask);
    final tot = _taskTotal(activeTask);
    final modLabel = _taskModuleLabel(activeTask);
    final stTxt = _taskStatusText(activeTask);
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(12, 8, 10, 8),
      decoration: BoxDecoration(
        color: theme.accentColor.withOpacity(theme.isDark ? 0.16 : 0.09),
        border: Border(
          bottom: BorderSide(color: theme.accentColor.withOpacity(0.35)),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              SizedBox(
                width: 14,
                height: 14,
                child: CircularProgressIndicator(
                  strokeWidth: 2,
                  color: theme.accentColor,
                ),
              ),
              const SizedBox(width: 8),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                decoration: BoxDecoration(
                  color: theme.accentColor,
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Text(
                  'PC 연동 진행 중',
                  style: TextStyle(
                    color: theme.onAccentColor,
                    fontSize: 10,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  '$modLabel · $pct% ($cur/$tot)',
                  style: TextStyle(
                    color: theme.textColor,
                    fontSize: 12.5,
                    fontWeight: FontWeight.w700,
                  ),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              TextButton.icon(
                style: TextButton.styleFrom(
                  foregroundColor: Colors.redAccent,
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                  minimumSize: const Size(0, 28),
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
                onPressed: _stopRemoteRun,
                icon: const Icon(Icons.stop_circle_outlined, size: 15),
                label: const Text('중지', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
              ),
            ],
          ),
          const SizedBox(height: 5),
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: LinearProgressIndicator(
              value: tot > 0 ? (pct / 100.0).clamp(0.0, 1.0) : null,
              minHeight: 4,
              color: theme.accentColor,
              backgroundColor: theme.borderColor.withOpacity(0.5),
            ),
          ),
          const SizedBox(height: 4),
          Text(
            stTxt,
            style: TextStyle(color: theme.subTextColor, fontSize: 11.5),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = ReaderThemes.getTheme(PreferencesService.theme);
    final pendingTotal = _facets.byApplied['0'] ?? 0;
    final quota = (_overview['quota'] is Map) ? _overview['quota'] as Map : const {};
    final remRpd = _quotaRpdRemaining(quota);
    final limRpd = _quotaRpdLimit(quota);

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
            if (limRpd > 0)
              Padding(
                padding: const EdgeInsets.only(right: 6),
                child: InkWell(
                  borderRadius: BorderRadius.circular(12),
                  onTap: () => _tabController.animateTo(1),
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                    decoration: BoxDecoration(
                      color: Colors.teal.withOpacity(0.14),
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: Colors.teal.withOpacity(0.35)),
                    ),
                    child: Text(
                      'RPD $remRpd',
                      style: TextStyle(
                        color: theme.isDark ? Colors.tealAccent.shade200 : Colors.teal.shade800,
                        fontSize: 11,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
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
          indicatorWeight: 2.5,
          tabs: const [
            Tab(icon: Icon(Icons.style_outlined, size: 18), text: '집중 검수'),
            Tab(icon: Icon(Icons.bolt, size: 18), text: '원격 실행'),
            Tab(icon: Icon(Icons.language, size: 18), text: '원문 진단'),
          ],
        ),
      ),
      body: Stack(
        children: [
          Column(
            children: [
              _buildGlobalSyncStrip(theme),
              Expanded(
                child: TabBarView(
                  controller: _tabController,
                  children: [
                    _buildFocusReviewTab(theme),
                    _buildRemoteExecutionTab(theme),
                    _buildWebInspectTab(theme),
                  ],
                ),
              ),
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
                const SizedBox(width: 8),
                InkWell(
                  borderRadius: BorderRadius.circular(10),
                  onTap: () => setState(() => _showSearchBar = !_showSearchBar),
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                    decoration: BoxDecoration(
                      color: (_showSearchBar || _searchController.text.isNotEmpty)
                          ? theme.accentColor.withOpacity(0.15)
                          : theme.background,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(
                        color: (_showSearchBar || _searchController.text.isNotEmpty)
                            ? theme.accentColor.withOpacity(0.6)
                            : theme.borderColor,
                      ),
                    ),
                    child: Icon(
                      Icons.search,
                      size: 16,
                      color: (_showSearchBar || _searchController.text.isNotEmpty)
                          ? theme.accentColor
                          : theme.subTextColor,
                    ),
                  ),
                ),
              ],
            ),
          ),
          if (_showSearchBar || _searchController.text.isNotEmpty) ...[
            const SizedBox(height: 8),
            TextField(
              controller: _searchController,
              style: TextStyle(color: theme.textColor, fontSize: 13),
              decoration: InputDecoration(
                isDense: true,
                hintText: '작품명, URL, 사유, 본문 키워드 검색...',
                hintStyle: TextStyle(color: theme.subTextColor, fontSize: 13),
                prefixIcon: Icon(Icons.search, size: 18, color: theme.subTextColor),
                suffixIcon: IconButton(
                  icon: Icon(Icons.clear, size: 16, color: theme.subTextColor),
                  onPressed: () {
                    _searchController.clear();
                    setState(() => _showSearchBar = false);
                    _loadEvaluations();
                  },
                ),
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
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            item.folderName,
                            style: _koStyle(theme, size: 15, weight: FontWeight.bold),
                          ),
                        ),
                        if (item.targetUrl.isNotEmpty) ...[
                          InkWell(
                            borderRadius: BorderRadius.circular(8),
                            onTap: () => _copyText(item.targetUrl, '원문 URL'),
                            onLongPress: () {
                              setState(() {
                                _inspectUrlCtrl.text = item.targetUrl;
                                _selectedInspectFolder = item.folderName;
                              });
                              _tabController.animateTo(2);
                              _showSnack('원문 URL을 진단 탭에 불러왔습니다.');
                            },
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                              decoration: BoxDecoration(
                                color: theme.background,
                                borderRadius: BorderRadius.circular(8),
                                border: Border.all(color: theme.borderColor),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(Icons.link, size: 14, color: theme.accentColor),
                                  const SizedBox(width: 4),
                                  Text(
                                    '원문 URL 복사',
                                    style: TextStyle(color: theme.accentColor, fontSize: 11.5, fontWeight: FontWeight.w600),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                  if (item.folderName.isEmpty && item.targetUrl.isNotEmpty)
                    InkWell(
                      onTap: () => _copyText(item.targetUrl, '원문 URL'),
                      child: Text(
                        item.targetUrl,
                        style: TextStyle(color: theme.accentColor, fontSize: 12, decoration: TextDecoration.underline),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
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

  String _convertRubyMetaToPipeFormat(String text, dynamic rubiesRaw) {
    var out = text;
    if (out.isEmpty || rubiesRaw is! List) return out;
    for (final r in rubiesRaw) {
      if (r is! Map) continue;
      final base = (r['base'] ?? '').toString();
      final rt = (r['rt'] ?? '').toString();
      if (base.isEmpty || rt.isEmpty) continue;
      final pipeForm = '|$base《$rt》';
      final formatted = (r['formatted'] ?? '$base($rt)').toString();
      if (out.contains(formatted) && !out.contains(pipeForm)) {
        out = out.replaceAll(formatted, pipeForm);
      }
      final fwFormatted = '$base（$rt）';
      if (out.contains(fwFormatted) && !out.contains(pipeForm)) {
        out = out.replaceAll(fwFormatted, pipeForm);
      }
    }
    return out;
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
            final segText = 'P${entry.key + 1} · ${entry.value}';
            final segStyle = isJapanese ? _jpStyle(theme) : _koStyle(theme);
            return Container(
              width: double.infinity,
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
              decoration: BoxDecoration(
                color: theme.surfaceColor,
                borderRadius: BorderRadius.circular(6),
                border: Border.all(color: theme.borderColor.withOpacity(0.6)),
              ),
              child: NovelRubyParser.hasRubyOrBouten(entry.value)
                  ? NovelRubyText(
                      text: segText,
                      style: segStyle,
                    )
                  : SelectableText(
                      segText,
                      style: segStyle,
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
        final flaggedRows = (p['flagged'] is List)
            ? (p['flagged'] as List).whereType<Map>().toList()
            : ((p['suspicious_pids'] is List)
                ? (p['suspicious_pids'] as List).whereType<Map>().toList()
                : const <Map>[]);
        final nearRows = (p['near_miss_candidates'] is List)
            ? (p['near_miss_candidates'] as List)
                .whereType<Map>()
                .where((nm) => !flaggedRows.any(
                      (f) => (f['translation_id'] ?? f['tid']) == (nm['translation_id'] ?? nm['tid']),
                    ))
                .toList()
            : const <Map>[];
        final rows = <Map<String, dynamic>>[
          for (final r in flaggedRows) {...Map<String, dynamic>.from(r), '_isNear': false},
          for (final r in nearRows) {...Map<String, dynamic>.from(r), '_isNear': true},
        ];
        final selectedTids = (d['selected_tids'] as List<int>?) ?? <int>[];
        final edits = (d['edited_paragraphs'] as Map<int, String>?) ?? <int, String>{};
        final totalSegs = rows.length;
        final showAll = _semanticShowAllMap[item.id] == true;
        var curSegIdx = _semanticSegIdxMap[item.id] ?? 0;
        if (totalSegs > 0) {
          curSegIdx = curSegIdx.clamp(0, totalSegs - 1);
          _semanticSegIdxMap[item.id] = curSegIdx;
        }
        final visibleIndices = totalSegs == 0
            ? const <int>[]
            : (showAll ? List<int>.generate(totalSegs, (i) => i) : <int>[curSegIdx]);

        Widget buildSemanticCard(int idx) {
          final row = rows[idx];
          final tid = ((row['translation_id'] ?? row['tid']) as num?)?.toInt() ?? 0;
          final pid = row['pid']?.toString() ?? '?';
          final orig = (row['original'] ?? row['orig'] ?? '').toString();
          final ko = (row['translated'] ?? row['ko'] ?? '').toString();
          final prob = row['prob'] is num ? '${((row['prob'] as num) * 100).round()}%' : '';
          final isNear = row['_isNear'] == true;
          final ctrlKey = '${item.id}_$tid';
          final editCtrl = _semanticEditCtrls.putIfAbsent(
            ctrlKey,
            () => TextEditingController(text: edits[tid] ?? ko),
          );
          final checked = selectedTids.contains(tid);
          final diff = TextDiffHelper.computeDiff(ko, editCtrl.text);

          return Container(
            margin: const EdgeInsets.only(bottom: 10),
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: theme.background,
              borderRadius: BorderRadius.circular(10),
              border: Border.all(
                color: checked ? theme.accentColor.withOpacity(0.65) : theme.borderColor,
              ),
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
                    Expanded(
                      child: Wrap(
                        spacing: 6,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          Text(
                            '문단 #${idx + 1} / $totalSegs · PID $pid',
                            style: TextStyle(color: theme.accentColor, fontWeight: FontWeight.bold, fontSize: 12.5),
                          ),
                          if (prob.isNotEmpty)
                            _badge(
                              '${isNear ? '준의심' : '오역의심'} $prob',
                              isNear ? Colors.grey : Colors.deepOrange,
                              theme,
                            ),
                        ],
                      ),
                    ),
                    IconButton(
                      icon: const Icon(Icons.copy, size: 16),
                      tooltip: '문단 원문/번역 복사',
                      onPressed: () => _copyText('$orig\n$ko', 'PID $pid'),
                    ),
                  ],
                ),
                if (orig.isNotEmpty)
                  _buildSegmentedBlock(
                    label: '일본어 원문',
                    rawText: orig,
                    theme: theme,
                    isJapanese: true,
                  ),
                if (ko.isNotEmpty)
                  _buildSegmentedBlock(
                    label: '기존 DB 번역',
                    rawText: ko,
                    theme: theme,
                  ),
                if (ko.isNotEmpty && editCtrl.text.isNotEmpty && editCtrl.text != ko) ...[
                  Container(
                    width: double.infinity,
                    margin: const EdgeInsets.only(bottom: 8),
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: theme.surfaceColor,
                      borderRadius: BorderRadius.circular(8),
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
                    onChanged: (v) => setState(() => edits[tid] = v),
                  )
                else
                  SelectableText(ko, style: _koStyle(theme)),
              ],
            ),
          );
        }

        return [
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              for (final entry in const [
                MapEntry('direct_save', '수정문 DB 직접 저장'),
                MapEntry('ai_review', 'AI 검수 대기열'),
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
          if (totalSegs > 0) ...[
            Container(
              margin: const EdgeInsets.only(bottom: 10),
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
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
                      _badge(
                        showAll ? '전체 $totalSegs문단' : '문단 ${curSegIdx + 1} / $totalSegs',
                        theme.accentColor,
                        theme,
                      ),
                      const SizedBox(width: 6),
                      Text(
                        '선택 ${selectedTids.length}건',
                        style: TextStyle(color: theme.subTextColor, fontSize: 12),
                      ),
                      const Spacer(),
                      if (totalSegs > 1) ...[
                        IconButton(
                          visualDensity: VisualDensity.compact,
                          tooltip: '이전 문단',
                          icon: const Icon(Icons.chevron_left),
                          onPressed: (showAll || curSegIdx <= 0)
                              ? null
                              : () => setState(() => _semanticSegIdxMap[item.id] = curSegIdx - 1),
                        ),
                        IconButton(
                          visualDensity: VisualDensity.compact,
                          tooltip: '다음 문단',
                          icon: const Icon(Icons.chevron_right),
                          onPressed: (showAll || curSegIdx >= totalSegs - 1)
                              ? null
                              : () => setState(() => _semanticSegIdxMap[item.id] = curSegIdx + 1),
                        ),
                        TextButton(
                          style: TextButton.styleFrom(
                            padding: const EdgeInsets.symmetric(horizontal: 8),
                            minimumSize: const Size(0, 30),
                          ),
                          onPressed: () => setState(() => _semanticShowAllMap[item.id] = !showAll),
                          child: Text(showAll ? '1문단씩' : '전체 ($totalSegs)', style: const TextStyle(fontSize: 12)),
                        ),
                      ],
                    ],
                  ),
                  if (totalSegs > 1 && totalSegs <= 12) ...[
                    const SizedBox(height: 6),
                    Wrap(
                      spacing: 6,
                      runSpacing: 4,
                      children: [
                        for (int i = 0; i < totalSegs; i++)
                          ChoiceChip(
                            label: Text('#${i + 1} P${rows[i]['pid'] ?? '?'}', style: const TextStyle(fontSize: 11.5)),
                            visualDensity: VisualDensity.compact,
                            selected: !showAll && i == curSegIdx,
                            onSelected: (_) => setState(() {
                              _semanticShowAllMap[item.id] = false;
                              _semanticSegIdxMap[item.id] = i;
                            }),
                          ),
                      ],
                    ),
                  ],
                ],
              ),
            ),
            ...visibleIndices.map(buildSemanticCard),
          ] else
            Text('의심 문단 없음', style: TextStyle(color: theme.subTextColor, fontSize: 13)),
        ];

      case 'web_ruby_audit':
        final ctrl = _primaryTextCtrls.putIfAbsent(
          item.id,
          () => TextEditingController(text: (d['edited_translated'] ?? '').toString()),
        );
        final rubiesList = (p['rubies'] is List) ? (p['rubies'] as List).whereType<Map>().toList() : const <Map>[];
        final rawRubyOrig = (p['clean_original_with_ruby'] ?? p['ruby_marked_original'] ?? p['clean_original_with_parens'] ?? p['plain_original'] ?? '').toString();
        final convertedRubyOrig = _convertRubyMetaToPipeFormat(rawRubyOrig, rubiesList);
        final dbTransOrig = (p['db_translated'] ?? '').toString();
        return [
          if (rubiesList.isNotEmpty) ...[
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: rubiesList.map((r) {
                final base = (r['base'] ?? '').toString();
                final rt = (r['rt'] ?? '').toString();
                final markup = '|$base《$rt》';
                final isConcat = r['is_concatenated_in_db'] == true;
                return InkWell(
                  borderRadius: BorderRadius.circular(10),
                  onTap: () {
                    final sel = ctrl.selection;
                    final cur = ctrl.text;
                    final next = (sel.isValid && sel.start >= 0 && sel.end >= 0)
                        ? cur.replaceRange(sel.start, sel.end, markup)
                        : '$cur$markup';
                    setState(() {
                      ctrl.text = next;
                      d['edited_translated'] = next;
                    });
                    _showSnack('루비 마크업($markup) 삽입됨');
                  },
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                    decoration: BoxDecoration(
                      color: Colors.amber.withOpacity(theme.isDark ? 0.2 : 0.14),
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: Colors.amber.withOpacity(0.55)),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        NovelRubyText(
                          text: markup,
                          style: _jpStyle(theme).copyWith(fontSize: 13.5, height: 1.5),
                        ),
                        if (isConcat) ...[
                          const SizedBox(width: 4),
                          const Text('⚠️병합오염', style: TextStyle(fontSize: 11, color: Colors.redAccent, fontWeight: FontWeight.bold)),
                        ],
                      ],
                    ),
                  ),
                );
              }).toList(),
            ),
            const SizedBox(height: 8),
          ],
          _buildSegmentedBlock(
            label: '정제된 원문 (상단 루비 표시)',
            rawText: convertedRubyOrig,
            theme: theme,
            isJapanese: true,
          ),
          if (dbTransOrig.isNotEmpty)
            _buildSegmentedBlock(
              label: '기존 DB 번역문',
              rawText: dbTransOrig,
              theme: theme,
            ),
          CheckboxListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: const Text('DB 원문의 훼손된 루비 결합도 정제 원문으로 교정'),
            value: d['apply_clean_original'] == true,
            onChanged: (v) => setState(() => d['apply_clean_original'] = v == true),
          ),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              ActionChip(
                label: const Text('🔤 한글 () → ｜단어《루비》 변환', style: TextStyle(fontSize: 12)),
                onPressed: () {
                  final src = ctrl.text.isNotEmpty ? ctrl.text : dbTransOrig;
                  final converted = _convertKoParenToRubyPipe(src);
                  setState(() {
                    ctrl.text = converted;
                    d['edited_translated'] = converted;
                  });
                  _showSnack('한글 괄호()를 ｜단어《루비》 형식으로 변환했습니다.');
                },
              ),
              ActionChip(
                label: const Text('↩️ 원본 번역', style: TextStyle(fontSize: 12)),
                onPressed: () {
                  setState(() {
                    ctrl.text = dbTransOrig;
                    d['edited_translated'] = dbTransOrig;
                  });
                  _showSnack('기존 DB 번역문으로 복원했습니다.');
                },
              ),
            ],
          ),
          const SizedBox(height: 6),
          TextField(
            controller: ctrl,
            maxLines: 4,
            style: _koStyle(theme),
            decoration: const InputDecoration(
              labelText: '번역문 수정 (|단어《루비》 입력 가능)',
              border: OutlineInputBorder(),
            ),
            onChanged: (v) => setState(() => d['edited_translated'] = v),
          ),
          Container(
            width: double.infinity,
            margin: const EdgeInsets.only(top: 8),
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: theme.background,
              borderRadius: BorderRadius.circular(10),
              border: Border.all(color: theme.accentColor.withOpacity(0.45)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '상단 루비 실시간 미리보기',
                  style: TextStyle(
                    color: theme.accentColor,
                    fontSize: 11,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 6),
                ctrl.text.trim().isEmpty
                    ? Text(
                        '번역문에 |단어《루비》 또는 단어《루비》를 입력하면 상단 루비가 미리보기로 표시됩니다.',
                        style: TextStyle(color: theme.subTextColor, fontSize: 12),
                      )
                    : NovelRubyText(
                        text: ctrl.text,
                        style: _koStyle(theme).copyWith(height: 1.9),
                      ),
              ],
            ),
          ),
        ];

      case 'ruby_paren_audit':
        final ctrl = _primaryTextCtrls.putIfAbsent(
          item.id,
          () => TextEditingController(text: (d['edited_translated'] ?? '').toString()),
        );
        final orig = (p['original'] ?? '').toString();
        final curTrans = (p['translated'] ?? '').toString();
        const verdictOptions = [
          MapEntry('legacy_paren_to_ruby', '🔤 () → ｜단어《루비》 변환'),
          MapEntry('angle_not_ruby_fix', '↔️ 일반 《》 공백 분리'),
          MapEntry('ruby_add_pipe', '｜ 파이프 접두사 보강'),
          MapEntry('normal_paren_keep', '✅ 일반 괄호 그대로 유지'),
        ];
        return [
          _buildSegmentedBlock(
            label: '일본어 원문 문단',
            rawText: orig,
            theme: theme,
            isJapanese: true,
          ),
          Container(
            width: double.infinity,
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
                Text(
                  '기존 DB 번역문',
                  style: TextStyle(
                    color: theme.subTextColor,
                    fontSize: 11.5,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 6),
                NovelRubyText(
                  text: curTrans,
                  style: _koStyle(theme).copyWith(height: 1.85),
                ),
              ],
            ),
          ),
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: verdictOptions.map((opt) {
              return ChoiceChip(
                label: Text(opt.value, style: const TextStyle(fontSize: 12)),
                selected: d['verdict'] == opt.key,
                onSelected: (_) {
                  String next = curTrans;
                  if (opt.key == 'legacy_paren_to_ruby') {
                    next = _convertKoParenToRubyPipe(curTrans);
                  } else if (opt.key == 'angle_not_ruby_fix') {
                    next = curTrans.replaceAllMapped(
                      _unpipedAngleTokenRegex,
                      (m) => '${m.group(1)} 《${m.group(2)}》',
                    );
                  } else if (opt.key == 'ruby_add_pipe') {
                    next = curTrans.replaceAllMapped(
                      _unpipedPossessiveAngleRegex,
                      (m) => '｜${m.group(1)}《${m.group(2)}》',
                    );
                  }
                  setState(() {
                    d['verdict'] = opt.key;
                    ctrl.text = next;
                    d['edited_translated'] = next;
                  });
                },
              );
            }).toList(),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: ctrl,
            maxLines: 4,
            style: _koStyle(theme),
            decoration: const InputDecoration(
              labelText: '반영할 번역문 (｜단어《루비》 / 일반 괄호)',
              border: OutlineInputBorder(),
            ),
            onChanged: (v) => setState(() => d['edited_translated'] = v),
          ),
          Container(
            width: double.infinity,
            margin: const EdgeInsets.only(top: 8),
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: theme.background,
              borderRadius: BorderRadius.circular(10),
              border: Border.all(color: theme.accentColor.withOpacity(0.45)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '상단 루비 실시간 미리보기',
                  style: TextStyle(
                    color: theme.accentColor,
                    fontSize: 11,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 6),
                ctrl.text.trim().isEmpty
                    ? Text(
                        '루비/괄호 표기 미리보기',
                        style: TextStyle(color: theme.subTextColor, fontSize: 12),
                      )
                    : NovelRubyText(
                        text: ctrl.text,
                        style: _koStyle(theme).copyWith(height: 1.9),
                      ),
              ],
            ),
          ),
        ];

      case 'separator_detect':
        final seps = (d['separators'] as List<String>?) ?? <String>[];
        final addCtrl = _chipAddCtrls.putIfAbsent(item.id, () => TextEditingController());
        final prefUrl = (p['preface_url'] ?? '').toString();
        final aftUrl = (p['afterword_url'] ?? '').toString();
        final matchedSamples = (p['matched_samples'] is List)
            ? (p['matched_samples'] as List).whereType<Map>().toList()
            : const <Map>[];
        final prefProb = p['has_preface_prob'] is num ? '${((p['has_preface_prob'] as num) * 100).round()}%' : '-';
        final aftProb = p['has_afterword_prob'] is num ? '${((p['has_afterword_prob'] as num) * 100).round()}%' : '-';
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
          if (prefUrl.isNotEmpty || aftUrl.isNotEmpty || matchedSamples.isNotEmpty) ...[
            const SizedBox(height: 8),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                if (prefUrl.isNotEmpty)
                  ActionChip(
                    avatar: Icon(Icons.link, size: 15, color: theme.accentColor),
                    label: const Text('머리말 감지 회차 URL 복사', style: TextStyle(fontSize: 12)),
                    onPressed: () => _copyText(prefUrl, '머리말 감지 회차 URL'),
                  ),
                if (aftUrl.isNotEmpty && aftUrl != prefUrl)
                  ActionChip(
                    avatar: Icon(Icons.link, size: 15, color: theme.accentColor),
                    label: const Text('후기 감지 회차 URL 복사', style: TextStyle(fontSize: 12)),
                    onPressed: () => _copyText(aftUrl, '후기 감지 회차 URL'),
                  ),
              ],
            ),
            if (matchedSamples.isNotEmpty) ...[
              const SizedBox(height: 6),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(9),
                decoration: BoxDecoration(
                  color: theme.background,
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: theme.borderColor),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '감지 출처 요약 (머리말 $prefProb · 후기 $aftProb)',
                      style: TextStyle(color: theme.subTextColor, fontSize: 11.5, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 4),
                    ...matchedSamples.map((ms) {
                      final role = ms['role'] == 'preface' ? '머리말' : '후기';
                      final sepTxt = (ms['separator'] ?? '').toString();
                      final msUrl = (ms['ep_url'] ?? '').toString();
                      return Padding(
                        padding: const EdgeInsets.only(top: 3),
                        child: Row(
                          children: [
                            _badge(role, ms['role'] == 'preface' ? Colors.cyan : Colors.amber.shade700, theme),
                            const SizedBox(width: 6),
                            Expanded(
                              child: Text(
                                sepTxt,
                                style: _jpStyle(theme, size: 12.5),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            if (msUrl.isNotEmpty)
                              IconButton(
                                visualDensity: VisualDensity.compact,
                                tooltip: '감지 회차 URL 복사',
                                icon: const Icon(Icons.copy, size: 14),
                                onPressed: () => _copyText(msUrl, '$role 회차 URL'),
                              ),
                          ],
                        ),
                      );
                    }),
                  ],
                ),
              ),
            ],
          ],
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

      case 'web_page_audit':
        final emph = (p['emphasis_pids'] is List) ? (p['emphasis_pids'] as List).whereType<Map>().toList() : const <Map>[];
        final rev = (p['revision_diff'] is Map) ? p['revision_diff'] as Map : const {};
        final modifiedList = (rev['modified'] is List) ? (rev['modified'] as List).whereType<Map>().toList() : const <Map>[];
        final domSec = (p['dom_sections'] is Map) ? p['dom_sections'] as Map : const {};
        final prefacePids = (domSec['preface_pids'] is List) ? domSec['preface_pids'] as List : const [];
        final afterwordPids = (domSec['afterword_pids'] is List) ? domSec['afterword_pids'] as List : const [];
        return [
          Text('✨ 강세점(傍点) 발견 PID (${emph.length}개)', style: _koStyle(theme, size: 13.5, weight: FontWeight.bold)),
          const SizedBox(height: 6),
          if (emph.isEmpty)
            Text('감지된 강세점 없음', style: TextStyle(color: theme.subTextColor, fontSize: 12.5))
          else
            ...emph.map((e) {
              final pid = (e['pid'] ?? '-').toString();
              final texts = (e['emphasized_texts'] is List) ? (e['emphasized_texts'] as List).map((x) => x.toString()).toList() : const <String>[];
              final orig = (e['original'] ?? '').toString();
              final trans = (e['translated'] ?? '').toString();
              return Container(
                width: double.infinity,
                margin: const EdgeInsets.only(bottom: 8),
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: theme.background,
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: theme.borderColor),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        _badge('PID $pid', Colors.purple, theme),
                        ...texts.map((t) => Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                              decoration: BoxDecoration(
                                color: Colors.amber.withOpacity(theme.isDark ? 0.2 : 0.14),
                                borderRadius: BorderRadius.circular(8),
                                border: Border.all(color: Colors.amber.withOpacity(0.5)),
                              ),
                              child: NovelRubyText(
                                text: _toCharBoutenMarkup(t),
                                style: _jpStyle(theme).copyWith(fontSize: 13.5, height: 1.7),
                              ),
                            )),
                      ],
                    ),
                    if (orig.isNotEmpty) ...[
                      const SizedBox(height: 6),
                      NovelRubyText(
                        text: orig,
                        style: _jpStyle(theme).copyWith(height: 1.85),
                      ),
                    ],
                    if (trans.isNotEmpty) ...[
                      const SizedBox(height: 4),
                      NovelRubyText(
                        text: '번역: $trans',
                        style: _koStyle(theme).copyWith(fontSize: 12.5, color: theme.subTextColor, height: 1.85),
                      ),
                    ],
                  ],
                ),
              );
            }),
          const SizedBox(height: 8),
          Text('📝 원문 개정(改稿) Diff (${rev['changed_count'] ?? 0}건)', style: _koStyle(theme, size: 13.5, weight: FontWeight.bold)),
          const SizedBox(height: 4),
          if (modifiedList.isEmpty)
            Text('변경된 문단 없음', style: TextStyle(color: theme.subTextColor, fontSize: 12.5))
          else
            ...modifiedList.take(10).map((m) => Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: SelectableText(
                    '[${m['pid']}] 웹: ${m['web_text']}\nDB: ${m['db_original']}',
                    style: _koStyle(theme, size: 12.5),
                  ),
                )),
          const SizedBox(height: 8),
          Text(
            '📑 네이티브 DOM 경계: 머리말 [${prefacePids.isEmpty ? '없음' : prefacePids.join(', ')}] · 후기 [${afterwordPids.isEmpty ? '없음' : afterwordPids.join(', ')}]',
            style: TextStyle(color: theme.subTextColor, fontSize: 12),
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
    final evalSummary = (_overview['evaluation_summary'] is Map) ? _overview['evaluation_summary'] as Map : const {};
    final activeTask = (_overview['active_task'] is Map) ? _overview['active_task'] as Map : const {};
    final lowCleanTotal = (_overview['low_conf_clean_total'] as num?)?.toInt() ?? 0;

    final remRpd = _quotaRpdRemaining(quota);
    final limRpd = _quotaRpdLimit(quota);
    final usedRpd = limRpd > 0 ? (limRpd - remRpd).clamp(0, limRpd) : 0;
    final quotaRatio = limRpd > 0 ? (usedRpd / limRpd).clamp(0.0, 1.0) : 0.0;
    final taskActive = _isTaskActive(activeTask);
    final taskPct = _taskPercent(activeTask);
    final taskCur = _taskCurrent(activeTask);
    final taskTot = _taskTotal(activeTask);

    return RefreshIndicator(
      onRefresh: () => _loadOverview(silent: false),
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          if (_isLoadingOverview) ...[
            LinearProgressIndicator(color: theme.accentColor),
            const SizedBox(height: 8),
          ],
          // Quota & Live Task Telemetry
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: theme.surfaceColor,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(
                color: taskActive ? theme.accentColor.withOpacity(0.55) : theme.borderColor,
              ),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        'Gemini Decisions 할당량 현황',
                        style: _koStyle(theme, size: 15, weight: FontWeight.bold),
                      ),
                    ),
                    if (quota['next_reset_hour'] != null)
                      _badge(
                        '일일 리셋 ${quota['next_reset_hour']}시',
                        Colors.blueGrey,
                        theme,
                      ),
                  ],
                ),
                const SizedBox(height: 10),
                ClipRRect(
                  borderRadius: BorderRadius.circular(6),
                  child: LinearProgressIndicator(
                    value: quotaRatio,
                    minHeight: 7,
                    color: quotaRatio >= 0.9 ? Colors.redAccent : theme.accentColor,
                    backgroundColor: theme.borderColor.withOpacity(0.45),
                  ),
                ),
                const SizedBox(height: 10),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceAround,
                  children: [
                    _telemetryStat('RPD 잔여', '$remRpd / $limRpd', theme),
                    _telemetryStat('RPM', '${quota['rpm_current'] ?? 0} / ${quota['rpm_limit'] ?? 0}', theme),
                    _telemetryStat('TPM', '${quota['tpm_current'] ?? 0} / ${quota['tpm_limit'] ?? 0}', theme),
                  ],
                ),
                if (taskActive) ...[
                  const SizedBox(height: 12),
                  Container(
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: theme.accentColor.withOpacity(0.08),
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: theme.accentColor.withOpacity(0.35)),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                '${_taskModuleLabel(activeTask)} · $taskPct% ($taskCur/$taskTot)',
                                style: TextStyle(color: theme.accentColor, fontSize: 13, fontWeight: FontWeight.bold),
                              ),
                            ),
                            TextButton(
                              style: TextButton.styleFrom(
                                foregroundColor: Colors.redAccent,
                                minimumSize: const Size(0, 28),
                                padding: const EdgeInsets.symmetric(horizontal: 8),
                              ),
                              onPressed: _stopRemoteRun,
                              child: const Text('중지'),
                            ),
                          ],
                        ),
                        const SizedBox(height: 4),
                        LinearProgressIndicator(
                          value: taskTot > 0 ? (taskPct / 100.0).clamp(0.0, 1.0) : null,
                          color: theme.accentColor,
                        ),
                        const SizedBox(height: 6),
                        Text(
                          _taskStatusText(activeTask),
                          style: TextStyle(color: theme.textColor, fontSize: 12),
                        ),
                      ],
                    ),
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
            final key = (m['module_key'] ?? m['key'] ?? '').toString();
            final title = (m['title'] ?? key).toString();
            final pointBadge = (m['point_badge'] ?? '').toString();
            final pending = m['pending_count'] ?? m['eval_pending'] ?? 0;
            final summaryBucket = (evalSummary[key] is Map) ? evalSummary[key] as Map : const {};
            final readyCount = (summaryBucket['pending'] ?? m['ready_to_apply_count'] ?? 0);
            return Container(
              margin: const EdgeInsets.only(bottom: 8),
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
                      if (pointBadge.isNotEmpty) ...[
                        _badge(pointBadge, theme.accentColor, theme),
                        const SizedBox(width: 6),
                      ],
                      Expanded(
                        child: Text(title, style: _koStyle(theme, size: 14, weight: FontWeight.w600)),
                      ),
                      if (readyCount is num && readyCount > 0)
                        _badge('검토 대기 $readyCount', Colors.amber.shade700, theme),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Row(
                    children: [
                      Expanded(
                        child: Text('대기 물량: $pending건', style: TextStyle(color: theme.subTextColor, fontSize: 12)),
                      ),
                      if (readyCount is num && readyCount > 0)
                        TextButton(
                          onPressed: () {
                            setState(() {
                              _filterApplied = 0;
                              _filterModule = key;
                              _focusIndex = 0;
                            });
                            _loadEvaluations();
                            _tabController.animateTo(0);
                          },
                          child: const Text('검수'),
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
          else ...[
            Wrap(
              spacing: 6,
              runSpacing: 4,
              children: rubyPids.map((pid) => _badge('PID $pid', Colors.indigo, theme)).toList(),
            ),
            if (rubyParas.isNotEmpty) ...[
              const SizedBox(height: 8),
              ...rubyParas.whereType<Map>().take(8).map((rp) {
                final rawPara = (rp['clean_original_with_ruby'] ?? rp['ruby_marked_original'] ?? rp['clean_original_with_parens'] ?? rp['plain_original'] ?? '').toString();
                final convertedPara = _convertRubyMetaToPipeFormat(rawPara, rp['rubies']);
                final dbTrans = (rp['db_translated'] ?? '').toString();
                return Container(
                  width: double.infinity,
                  margin: const EdgeInsets.only(bottom: 6),
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(
                    color: theme.background,
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: theme.borderColor),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _badge('PID ${rp['pid'] ?? '-'}', Colors.indigo, theme),
                      const SizedBox(height: 4),
                      NovelRubyText(
                        text: convertedPara,
                        style: _jpStyle(theme).copyWith(height: 1.85),
                      ),
                      if (dbTrans.isNotEmpty) ...[
                        const SizedBox(height: 4),
                        NovelRubyText(
                          text: '번역: $dbTrans',
                          style: _koStyle(theme).copyWith(fontSize: 12.5, color: theme.subTextColor, height: 1.8),
                        ),
                      ],
                    ],
                  ),
                );
              }),
            ],
          ],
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
            const SizedBox(height: 4),
            if (extra['emphasis_pids'] is List && (extra['emphasis_pids'] as List).isNotEmpty) ...[
              Wrap(
                spacing: 6,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: (extra['emphasis_pids'] as List).whereType<Map>().map((e) {
                  final pid = (e['pid'] ?? '-').toString();
                  final emphJoined = (e['emphasized_texts'] is List)
                      ? (e['emphasized_texts'] as List).map((x) => _toCharBoutenMarkup(x.toString())).join(', ')
                      : '';
                  return Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                    decoration: BoxDecoration(
                      color: Colors.amber.withOpacity(theme.isDark ? 0.2 : 0.14),
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(color: Colors.amber.withOpacity(0.5)),
                    ),
                    child: NovelRubyText(
                      text: '$pid: $emphJoined',
                      style: _jpStyle(theme).copyWith(fontSize: 12.5, height: 1.7),
                    ),
                  );
                }).toList(),
              ),
              const SizedBox(height: 6),
            ] else
              Text('강조점 PID 없음', style: TextStyle(color: theme.subTextColor, fontSize: 12.5)),
            SelectableText(
              '본문 변경율: ${extra['revision_diff']?['diff_ratio'] ?? 0}',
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
