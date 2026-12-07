import 'sentence.dart';

enum StatusBlockKind { status, appraisal, profile, quest, thread, chat, letter }

enum StatusRowType {
  border,
  header,
  section,
  kv,
  continuation,
  postHeader,
  replyAnchor,
  message,
  system,
  salutation,
  body,
  signature,
}

class StatusKvPair {
  final String key;
  final String value;

  const StatusKvPair({
    required this.key,
    required this.value,
  });
}

class NumericDriftInfo {
  final bool hasDrift;
  final List<String> originalNumbers;
  final List<String> translatedNumbers;

  const NumericDriftInfo({
    required this.hasDrift,
    this.originalNumbers = const [],
    this.translatedNumbers = const [],
  });
}

class StatusWindowRow {
  final Sentence sentence;
  final StatusRowType rowType;
  final List<StatusKvPair> pairs;
  final String? listKey;
  final String? sectionName;
  final String speaker;
  final String timestampLabel;
  final String postNo;
  final String replyTo;
  final NumericDriftInfo drift;

  const StatusWindowRow({
    required this.sentence,
    required this.rowType,
    this.pairs = const [],
    this.listKey,
    this.sectionName,
    this.speaker = '',
    this.timestampLabel = '',
    this.postNo = '',
    this.replyTo = '',
    this.drift = const NumericDriftInfo(hasDrift: false),
  });
}

class StatusWindowBlock {
  final int blockIndex;
  final int startIdx;
  final int endIdx;
  final bool framed;
  final StatusBlockKind kind;
  final String chatMode;
  final String title;
  final String entityLabel;
  final String entityKey;
  final List<StatusWindowRow> rows;
  final List<Sentence> sentences;
  final int driftCount;
  final Map<String, String> statsMap;
  final Map<String, List<String>> listMap;

  const StatusWindowBlock({
    required this.blockIndex,
    required this.startIdx,
    required this.endIdx,
    required this.framed,
    required this.kind,
    this.chatMode = '',
    required this.title,
    required this.entityLabel,
    required this.entityKey,
    required this.rows,
    required this.sentences,
    required this.driftCount,
    required this.statsMap,
    required this.listMap,
  });

  String? get firstPid {
    for (final s in sentences) {
      if (s.pid != null && s.pid!.isNotEmpty) return s.pid;
    }
    return null;
  }

  List<String> get pids =>
      sentences.map((s) => s.pid ?? '').where((p) => p.isNotEmpty).toList();

  bool containsPid(String upperPid) {
    if (upperPid.isEmpty) return false;
    for (final s in sentences) {
      final p = s.pid?.trim().toUpperCase();
      if (p == upperPid) return true;
    }
    return false;
  }

  String get blockKey {
    final fp = firstPid;
    if (fp != null && fp.isNotEmpty) return fp;
    return 'blk_$blockIndex';
  }
}

class StatusDiffEntry {
  final String key;
  final String kind; // 'numeric' | 'rank' | 'text' | 'added'
  final String prev;
  final String curr;
  final num? delta;
  final String direction; // 'up' | 'down' | 'changed'

  const StatusDiffEntry({
    required this.key,
    required this.kind,
    required this.prev,
    required this.curr,
    this.delta,
    required this.direction,
  });
}

class StatusDiffListItem {
  final String category;
  final String item;

  const StatusDiffListItem({
    required this.category,
    required this.item,
  });
}

class StatusWindowDiff {
  final bool hasPrevious;
  final bool hasChanges;
  final String prevChapterTitle;
  final int? prevChapterIndex;
  final List<StatusDiffEntry> entries;
  final List<String> addedSkills;
  final List<String> removedSkills;
  final List<StatusDiffListItem> addedItems;
  final List<StatusDiffListItem> removedItems;

  const StatusWindowDiff({
    this.hasPrevious = false,
    this.hasChanges = false,
    this.prevChapterTitle = '',
    this.prevChapterIndex,
    this.entries = const [],
    this.addedSkills = const [],
    this.removedSkills = const [],
    this.addedItems = const [],
    this.removedItems = const [],
  });
}
