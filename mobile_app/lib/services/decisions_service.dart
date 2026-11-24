import 'dart:convert';
import 'package:http/http.dart' as http;
import 'preferences_service.dart';

class DecisionEvalItem {
  final int id;
  final String moduleKey;
  final String moduleTitle;
  final String pointBadge;
  final String entityKey;
  final String folderName;
  final String targetUrl;
  final String verdict;
  final double confidence;
  final double? score;
  final int applied;
  final bool canUndo;
  final bool hasUndoSnapshot;
  final bool lowConfClean;
  final int recheckCount;
  final Map<String, dynamic> payload;
  final String? createdAt;
  final String? updatedAt;

  const DecisionEvalItem({
    required this.id,
    required this.moduleKey,
    required this.moduleTitle,
    required this.pointBadge,
    required this.entityKey,
    required this.folderName,
    required this.targetUrl,
    required this.verdict,
    required this.confidence,
    required this.score,
    required this.applied,
    required this.canUndo,
    required this.hasUndoSnapshot,
    required this.lowConfClean,
    required this.recheckCount,
    required this.payload,
    this.createdAt,
    this.updatedAt,
  });

  factory DecisionEvalItem.fromJson(Map<String, dynamic> json) {
    final rawPayload = json['payload'];
    final Map<String, dynamic> payloadMap =
        rawPayload is Map<String, dynamic>
            ? Map<String, dynamic>.from(rawPayload)
            : (rawPayload is Map ? Map<String, dynamic>.from(rawPayload) : <String, dynamic>{});

    return DecisionEvalItem(
      id: (json['id'] as num?)?.toInt() ?? 0,
      moduleKey: (json['module_key'] ?? '').toString(),
      moduleTitle: (json['module_title'] ?? json['module_key'] ?? '').toString(),
      pointBadge: (json['point_badge'] ?? '').toString(),
      entityKey: (json['entity_key'] ?? '').toString(),
      folderName: (json['folder_name'] ?? '').toString(),
      targetUrl: (json['target_url'] ?? '').toString(),
      verdict: (json['verdict'] ?? '').toString(),
      confidence: (json['confidence'] as num?)?.toDouble() ?? 0.0,
      score: (json['score'] as num?)?.toDouble(),
      applied: (json['applied'] as num?)?.toInt() ?? 0,
      canUndo: json['can_undo'] == true,
      hasUndoSnapshot: json['has_undo_snapshot'] == true,
      lowConfClean: json['low_conf_clean'] == true,
      recheckCount: (json['recheck_count'] as num?)?.toInt() ?? 0,
      payload: payloadMap,
      createdAt: json['created_at']?.toString(),
      updatedAt: json['updated_at']?.toString(),
    );
  }

  /// 문단 구분이 명확한 세그먼트 목록 추출
  static List<String> segmentParagraphs(String? raw) {
    if (raw == null || raw.trim().isEmpty) return const [];
    final normalized = raw.replaceAll('\r\n', '\n').replaceAll('\r', '\n');
    final chunks = normalized.split(RegExp(r'\n{2,}|\n'));
    return chunks.map((e) => e.trim()).where((e) => e.isNotEmpty).toList();
  }

  /// 카드의 전체 상세 정보를 복사용 텍스트로 직렬화
  String buildFullCopyText() {
    final buf = StringBuffer();
    buf.writeln('=== [#$id] $moduleTitle ($verdict / ${(confidence * 100).round()}%) ===');
    if (folderName.isNotEmpty) buf.writeln('작품: $folderName');
    if (targetUrl.isNotEmpty) buf.writeln('URL: $targetUrl');
    if (entityKey.isNotEmpty) buf.writeln('엔티티: $entityKey');
    if (lowConfClean) buf.writeln('저신뢰 클린 (재확인 횟수: $recheckCount)');
    if (payload.isNotEmpty) {
      buf.writeln('--- 상세 Payload ---');
      const encoder = JsonEncoder.withIndent('  ');
      buf.writeln(encoder.convert(payload));
    }
    return buf.toString().trim();
  }
}

class DecisionFolderFacet {
  final String folderName;
  final int count;

  const DecisionFolderFacet({required this.folderName, required this.count});

  factory DecisionFolderFacet.fromJson(Map<String, dynamic> json) {
    return DecisionFolderFacet(
      folderName: (json['folder_name'] ?? '').toString(),
      count: (json['count'] as num?)?.toInt() ?? 0,
    );
  }
}

class DecisionFacetCounts {
  final Map<String, int> byApplied;
  final Map<String, int> byModule;
  final Map<String, int> byConfidence;
  final List<DecisionFolderFacet> byFolder;
  final int folderTotal;

  const DecisionFacetCounts({
    required this.byApplied,
    required this.byModule,
    required this.byConfidence,
    required this.byFolder,
    required this.folderTotal,
  });

  static Map<String, int> _toIntMap(dynamic raw) {
    if (raw is! Map) return const {};
    return raw.map((k, v) => MapEntry(k.toString(), (v as num?)?.toInt() ?? 0));
  }

  factory DecisionFacetCounts.fromJson(Map<String, dynamic>? json) {
    if (json == null) {
      return const DecisionFacetCounts(
        byApplied: {},
        byModule: {},
        byConfidence: {},
        byFolder: [],
        folderTotal: 0,
      );
    }
    final rawFolders = json['by_folder'];
    final folders = <DecisionFolderFacet>[];
    if (rawFolders is List) {
      for (final f in rawFolders) {
        if (f is Map<String, dynamic>) {
          folders.add(DecisionFolderFacet.fromJson(f));
        } else if (f is Map) {
          folders.add(DecisionFolderFacet.fromJson(Map<String, dynamic>.from(f)));
        }
      }
    }
    return DecisionFacetCounts(
      byApplied: _toIntMap(json['by_applied']),
      byModule: _toIntMap(json['by_module']),
      byConfidence: _toIntMap(json['by_confidence']),
      byFolder: folders,
      folderTotal: (json['folder_total'] as num?)?.toInt() ?? 0,
    );
  }
}

class DecisionEvalListResult {
  final int total;
  final List<DecisionEvalItem> items;
  final DecisionFacetCounts facetCounts;

  const DecisionEvalListResult({
    required this.total,
    required this.items,
    required this.facetCounts,
  });

  factory DecisionEvalListResult.fromJson(Map<String, dynamic> json) {
    final rawItems = json['items'];
    final list = <DecisionEvalItem>[];
    if (rawItems is List) {
      for (final item in rawItems) {
        if (item is Map<String, dynamic>) {
          list.add(DecisionEvalItem.fromJson(item));
        } else if (item is Map) {
          list.add(DecisionEvalItem.fromJson(Map<String, dynamic>.from(item)));
        }
      }
    }
    final rawFacets = json['facet_counts'];
    return DecisionEvalListResult(
      total: (json['total'] as num?)?.toInt() ?? list.length,
      items: list,
      facetCounts: rawFacets is Map<String, dynamic>
          ? DecisionFacetCounts.fromJson(rawFacets)
          : (rawFacets is Map
              ? DecisionFacetCounts.fromJson(Map<String, dynamic>.from(rawFacets))
              : DecisionFacetCounts.fromJson(null)),
    );
  }
}

class DecisionsService {
  static String _resolveBaseUrl(String? baseUrl) =>
      (baseUrl ?? PreferencesService.serverUrl).trim().replaceAll(RegExp(r'/+$'), '');

  static Map<String, String> _jsonHeaders() => {
        ...PreferencesService.authHeaders,
        'Content-Type': 'application/json',
      };

  static Map<String, dynamic> _decodeJson(http.Response res) {
    final body = utf8.decode(res.bodyBytes);
    if (body.isEmpty) return <String, dynamic>{};
    final decoded = jsonDecode(body);
    if (decoded is Map<String, dynamic>) return decoded;
    if (decoded is Map) return Map<String, dynamic>.from(decoded);
    return <String, dynamic>{'data': decoded};
  }

  static Future<Map<String, dynamic>> fetchOverview({
    http.Client? client,
    String? baseUrl,
  }) async {
    final url = '${_resolveBaseUrl(baseUrl)}/api/decisions/overview';
    final res = client != null
        ? await client.get(Uri.parse(url), headers: PreferencesService.authHeaders)
        : await http.get(Uri.parse(url), headers: PreferencesService.authHeaders).timeout(const Duration(seconds: 12));
    if (res.statusCode != 200) {
      throw Exception('Overview HTTP ${res.statusCode}');
    }
    return _decodeJson(res);
  }

  static Future<Map<String, dynamic>> fetchStatus({
    http.Client? client,
    String? baseUrl,
  }) async {
    final url = '${_resolveBaseUrl(baseUrl)}/api/decisions/status';
    final res = client != null
        ? await client.get(Uri.parse(url), headers: PreferencesService.authHeaders)
        : await http.get(Uri.parse(url), headers: PreferencesService.authHeaders).timeout(const Duration(seconds: 8));
    if (res.statusCode != 200) {
      throw Exception('Status HTTP ${res.statusCode}');
    }
    return _decodeJson(res);
  }

  static Future<DecisionEvalListResult> fetchEvaluations({
    String moduleKey = '',
    int? applied,
    double? minConfidence,
    double? maxConfidence,
    String folderName = '',
    String search = '',
    bool lowConfCleanOnly = false,
    int limit = 200,
    http.Client? client,
    String? baseUrl,
  }) async {
    final qp = <String, String>{'limit': limit.toString()};
    if (moduleKey.isNotEmpty) qp['module_key'] = moduleKey;
    if (applied != null) qp['applied'] = applied.toString();
    if (minConfidence != null) qp['min_confidence'] = minConfidence.toString();
    if (maxConfidence != null) qp['max_confidence'] = maxConfidence.toString();
    if (folderName.isNotEmpty) qp['folder_name'] = folderName;
    if (search.isNotEmpty) qp['search'] = search;
    if (lowConfCleanOnly) qp['low_conf_clean_only'] = 'true';

    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/evaluations')
        .replace(queryParameters: qp);
    final res = client != null
        ? await client.get(uri, headers: PreferencesService.authHeaders)
        : await http.get(uri, headers: PreferencesService.authHeaders).timeout(const Duration(seconds: 15));
    if (res.statusCode != 200) {
      throw Exception('Evaluations HTTP ${res.statusCode}');
    }
    return DecisionEvalListResult.fromJson(_decodeJson(res));
  }

  static Future<Map<String, dynamic>> startRun({
    String moduleKey = 'auto_sweep',
    int maxCalls = 0,
    int reserveRpd = 30,
    bool autoApply = false,
    bool stopAtReset = true,
    http.Client? client,
    String? baseUrl,
  }) async {
    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/run');
    final trimmedKey = moduleKey.trim();
    final normalizedKey = (trimmedKey.isEmpty || trimmedKey == 'auto_sweep') ? null : trimmedKey;
    final body = jsonEncode({
      'module_key': normalizedKey,
      'max_calls': maxCalls <= 0 ? 0 : maxCalls,
      'reserve_rpd': reserveRpd,
      'auto_apply': autoApply,
      'stop_at_reset': stopAtReset,
    });
    final res = client != null
        ? await client.post(uri, headers: _jsonHeaders(), body: body)
        : await http.post(uri, headers: _jsonHeaders(), body: body).timeout(const Duration(seconds: 15));
    final data = _decodeJson(res);
    if (res.statusCode >= 400) {
      throw Exception(data['detail'] ?? 'Run HTTP ${res.statusCode}');
    }
    return data;
  }

  static Future<Map<String, dynamic>> stopRun({
    http.Client? client,
    String? baseUrl,
  }) async {
    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/stop');
    final res = client != null
        ? await client.post(uri, headers: _jsonHeaders())
        : await http.post(uri, headers: _jsonHeaders()).timeout(const Duration(seconds: 10));
    final data = _decodeJson(res);
    if (res.statusCode >= 400) {
      throw Exception(data['detail'] ?? 'Stop HTTP ${res.statusCode}');
    }
    return data;
  }

  static Future<Map<String, dynamic>> applyEvaluation(
    int evalId, {
    Map<String, dynamic>? override,
    http.Client? client,
    String? baseUrl,
  }) async {
    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/evaluations/$evalId/apply');
    final body = jsonEncode(override != null ? {'override': override} : <String, dynamic>{});
    final res = client != null
        ? await client.post(uri, headers: _jsonHeaders(), body: body)
        : await http.post(uri, headers: _jsonHeaders(), body: body).timeout(const Duration(seconds: 15));
    final data = _decodeJson(res);
    if (res.statusCode >= 400) {
      throw Exception(data['detail'] ?? 'Apply HTTP ${res.statusCode}');
    }
    return data;
  }

  static Future<Map<String, dynamic>> undoEvaluation(
    int evalId, {
    http.Client? client,
    String? baseUrl,
  }) async {
    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/evaluations/$evalId/undo');
    final res = client != null
        ? await client.post(uri, headers: _jsonHeaders())
        : await http.post(uri, headers: _jsonHeaders()).timeout(const Duration(seconds: 15));
    final data = _decodeJson(res);
    if (res.statusCode >= 400) {
      throw Exception(data['detail'] ?? 'Undo HTTP ${res.statusCode}');
    }
    return data;
  }

  static Future<Map<String, dynamic>> dismissEvaluation(
    int evalId, {
    http.Client? client,
    String? baseUrl,
  }) async {
    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/evaluations/$evalId/dismiss');
    final res = client != null
        ? await client.post(uri, headers: _jsonHeaders())
        : await http.post(uri, headers: _jsonHeaders()).timeout(const Duration(seconds: 12));
    final data = _decodeJson(res);
    if (res.statusCode >= 400) {
      throw Exception(data['detail'] ?? 'Dismiss HTTP ${res.statusCode}');
    }
    return data;
  }

  static Future<Map<String, dynamic>> requeueEvaluation(
    int evalId, {
    http.Client? client,
    String? baseUrl,
  }) async {
    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/evaluations/$evalId/requeue');
    final res = client != null
        ? await client.post(uri, headers: _jsonHeaders())
        : await http.post(uri, headers: _jsonHeaders()).timeout(const Duration(seconds: 12));
    final data = _decodeJson(res);
    if (res.statusCode >= 400) {
      throw Exception(data['detail'] ?? 'Requeue HTTP ${res.statusCode}');
    }
    return data;
  }

  static Future<Map<String, dynamic>> batchApply({
    String moduleKey = '',
    double minConfidence = 0.88,
    int limit = 100,
    http.Client? client,
    String? baseUrl,
  }) async {
    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/evaluations/batch_apply');
    final body = jsonEncode({
      if (moduleKey.isNotEmpty) 'module_key': moduleKey,
      'min_confidence': minConfidence,
      'limit': limit,
    });
    final res = client != null
        ? await client.post(uri, headers: _jsonHeaders(), body: body)
        : await http.post(uri, headers: _jsonHeaders(), body: body).timeout(const Duration(seconds: 25));
    final data = _decodeJson(res);
    if (res.statusCode >= 400) {
      throw Exception(data['detail'] ?? 'BatchApply HTTP ${res.statusCode}');
    }
    return data;
  }

  static Future<Map<String, dynamic>> recheckLowClean({
    String moduleKey = '',
    bool autoApply = false,
    int maxCalls = 20,
    http.Client? client,
    String? baseUrl,
  }) async {
    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/recheck_low_clean');
    final body = jsonEncode({
      'module_key': moduleKey,
      'auto_apply': autoApply,
      'max_calls': maxCalls,
    });
    final res = client != null
        ? await client.post(uri, headers: _jsonHeaders(), body: body)
        : await http.post(uri, headers: _jsonHeaders(), body: body).timeout(const Duration(seconds: 30));
    final data = _decodeJson(res);
    if (res.statusCode >= 400) {
      throw Exception(data['detail'] ?? 'Recheck HTTP ${res.statusCode}');
    }
    return data;
  }

  static Future<Map<String, dynamic>> inspectOriginalWeb({
    String url = '',
    String folderName = '',
    bool runDecisionApi = true,
    bool autoSaveEval = true,
    http.Client? client,
    String? baseUrl,
  }) async {
    final uri = Uri.parse('${_resolveBaseUrl(baseUrl)}/api/decisions/web_inspect');
    final body = jsonEncode({
      'url': url,
      'folder_name': folderName,
      'run_decision_api': runDecisionApi,
      'auto_save_eval': autoSaveEval,
    });
    final res = client != null
        ? await client.post(uri, headers: _jsonHeaders(), body: body)
        : await http.post(uri, headers: _jsonHeaders(), body: body).timeout(const Duration(seconds: 35));
    final data = _decodeJson(res);
    if (res.statusCode >= 400) {
      throw Exception(data['detail'] ?? 'WebInspect HTTP ${res.statusCode}');
    }
    return data;
  }
}
