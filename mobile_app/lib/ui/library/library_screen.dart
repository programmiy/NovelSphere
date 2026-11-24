import 'dart:async';
import 'dart:ui';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../../models/book.dart';
import '../../models/pending_upload.dart';
import '../../models/sentence_highlight.dart';
import '../../services/device_utils.dart';
import '../../services/local_db_service.dart';
import '../../services/preferences_service.dart';
import '../../services/remote_control_service.dart';
import '../../services/sync_service.dart';
import '../sync/pending_changes_sheet.dart';
import '../sync/sync_conflict_dialog.dart';
import '../themes/reader_themes.dart';
import '../themes/hyper_aesthetic_theme.dart';
import '../viewer/reader_screen.dart';
import '../glossary/glossary_screen.dart';
import '../glossary/character_fixer_screen.dart';
import '../ai_review/ai_review_screen.dart';
import '../settings/settings_screen.dart';
import '../review/review_center_screen.dart';
import '../../services/app_update_service.dart';
import '../../services/notification_service.dart';
import '../../services/status_dashboard_service.dart';
import 'notification_center_sheet.dart';
import '../remote/remote_control_screen.dart';

class LibraryScreen extends StatefulWidget {
  const LibraryScreen({super.key});

  @override
  State<LibraryScreen> createState() => _LibraryScreenState();
}

class _LibraryScreenState extends State<LibraryScreen> with WidgetsBindingObserver {
  int _currentNavIndex = 0; // 0: 일반 서재, 1: 검열 서재, 2: 찾아바꾸기, 3: 검수 센터, 4: 설정
  List<Book> _books = [];
  Book? _recentBook;
  bool _isLoading = true;
  Map<String, int> _highlightCounts = {};
  int _censoredCount = 0;

  bool get _isCensoredTab => _currentNavIndex == 1;

  String _filter = 'all'; // all, pinned, reading, unread, completed, hidden, marked
  String _sort = 'recent';
  String _searchQuery = '';
  bool _isGridView = true;

  bool _isTrustedWifi = false;
  bool _isServerOnline = false;
  bool _isSyncing = false;

  final TextEditingController _searchController = TextEditingController();
  Timer? _searchDebounce;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _isGridView = (PreferencesService.libraryViewMode == 'grid');
    _loadLibrary();
    _loadHighlightCounts();
    _checkNetworkAndServer(triggerAutoSync: true);
    NotificationService.fetchRecentNotifications();
    StatusDashboardService.enterForeground();

    // 백그라운드 안전 백업 완료 다운로드 시 서재 실시간 무새로고침 갱신 리스너
    SyncService.libraryRefreshNotifier.addListener(_onLibraryAutoRefreshed);
    SyncService.refreshUnpushedCount();
  }

  void _onLibraryAutoRefreshed() {
    if (mounted) {
      _loadLibrary();
      _loadHighlightCounts();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _checkNetworkAndServer(triggerAutoSync: true);
      _loadHighlightCounts();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    SyncService.libraryRefreshNotifier.removeListener(_onLibraryAutoRefreshed);
    _searchDebounce?.cancel();
    StatusDashboardService.enterBackground();
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _loadHighlightCounts() async {
    final counts = await LocalDbService.getHighlightCountsByBook();
    if (!mounted) return;
    setState(() => _highlightCounts = counts);
  }

  Future<void> _checkNetworkAndServer({bool triggerAutoSync = true}) async {
    final trusted = await SyncService.isConnectedToTrustedWifi();
    bool serverOnline = false;
    if (trusted) {
      serverOnline = await SyncService.pingServer();
      if (serverOnline && mounted) {
        RemoteControlService.fetchHandoff();
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) {
            AppUpdateService.checkForUpdate(silent: true, context: context);
          }
        });

        // [실행/포그라운드 복귀 시 자동 무음 증분 동기화]
        // PC 서버가 켜져 있으면 별도 터치 없이 자동으로 최신 챕터 및 수정사항을 당겨옵니다.
        if (triggerAutoSync && !SyncService.isSyncingNotifier.value) {
          SyncService.performIncrementalDownload(silent: true).then((result) {
            if (result.success && mounted) {
              _loadLibrary();
              _loadHighlightCounts();
            }
          }).catchError((e) {
            debugPrint('[AutoSync] 실행 시 자동 동기화 예외 (무시): $e');
          });
        }
      }
    }
    if (!mounted) return;
    setState(() {
      _isTrustedWifi = trusted;
      _isServerOnline = serverOnline;
    });
  }

  Future<void> _loadLibrary() async {
    setState(() => _isLoading = true);
    final isCensoredMode = _isCensoredTab;
    final books = await LocalDbService.getBooks(
      filter: _filter == 'marked' ? 'all' : _filter,
      query: _searchQuery,
      sort: _sort,
      censoredOnly: isCensoredMode,
    );
    final censoredCount = await LocalDbService.getCensoredBookCount();

    Book? recent;
    final scopedBooks = await LocalDbService.getBooks(
      filter: 'all',
      sort: 'recent',
      syncIntegrity: false,
      censoredOnly: isCensoredMode,
    );
    final readingBooks = scopedBooks.where((b) => (b.lastReadTimestamp ?? 0) > 0 && !b.isCompleted).toList();
    if (readingBooks.isNotEmpty) {
      recent = readingBooks.first;
    }

    if (!mounted) return;
    setState(() {
      _books = books;
      _recentBook = recent;
      _censoredCount = censoredCount;
      _isLoading = false;
    });
  }

  Future<void> _triggerQuickSync() async {
    _showSyncActionSheet(ReaderThemes.getTheme(PreferencesService.theme));
  }

  void _showSyncActionSheet(ReaderThemeData theme) {
    HapticFeedback.lightImpact();
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final summaryFuture = SyncService.inspectPendingChanges();

    showModalBottomSheet(
      context: context,
      backgroundColor: Colors.transparent,
      isScrollControlled: true,
      builder: (ctx) => Container(
        constraints: BoxConstraints(
          maxHeight: MediaQuery.of(ctx).size.height * 0.85,
        ),
        padding: const EdgeInsets.fromLTRB(20, 16, 20, 28),
        decoration: BoxDecoration(
          color: theme.surfaceColor,
          borderRadius: const BorderRadius.vertical(top: Radius.circular(24)),
          border: Border.all(color: theme.borderColor),
        ),
        child: SafeArea(
          top: false,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Center(
                  child: Container(
                    width: 36,
                    height: 4,
                    decoration: BoxDecoration(
                      color: theme.subTextColor.withOpacity(0.3),
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                ),
                const SizedBox(height: 16),
                Row(
                  children: [
                    Icon(Icons.sync_rounded, color: primary, size: 22),
                    const SizedBox(width: 8),
                    Text(
                      '동기화 스튜디오',
                      style: TextStyle(
                        color: theme.textColor,
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const Spacer(),
                    ValueListenableBuilder<int>(
                      valueListenable: SyncService.unpushedCountNotifier,
                      builder: (_, count, __) {
                        if (count <= 0) return const SizedBox.shrink();
                        return Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                          decoration: BoxDecoration(
                            color: Colors.amber.withOpacity(0.2),
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(color: Colors.amber.withOpacity(0.5)),
                          ),
                          child: Text(
                            '미업로드 $count건',
                            style: const TextStyle(color: Colors.amber, fontSize: 11, fontWeight: FontWeight.bold),
                          ),
                        );
                      },
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Text(
                  '안전 백업 스냅샷 기반 무음 자동 다운로드 & 명시적 수동 업로드 파이프라인',
                  style: TextStyle(color: theme.subTextColor, fontSize: 12),
                ),
                const SizedBox(height: 12),

                // 대기 중인 업로드 변경 내역 인라인 미리보기 카드
                FutureBuilder<PendingUploadSummary>(
                  future: summaryFuture,
                  builder: (_, snap) {
                    if (!snap.hasData) return const SizedBox.shrink();
                    final summary = snap.data!;
                    return _buildPendingUploadPreviewCard(ctx, summary, theme, primary);
                  },
                ),

                // 1. 최신 번역 다운로드
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: const Color(0xFF10B981).withOpacity(0.15),
                      shape: BoxShape.circle,
                    ),
                    child: const Icon(Icons.download_rounded, color: Color(0xFF10B981), size: 20),
                  ),
                  title: Text('최신 번역 다운로드 (PC ➔ 폰)', style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold)),
                  subtitle: Text('PC에서 확정된 새 회차 및 폴더 저장을 즉시 가져옵니다.', style: TextStyle(color: theme.subTextColor, fontSize: 12)),
                  onTap: () async {
                    Navigator.pop(ctx);
                    _runSyncTask(() => SyncService.performIncrementalDownload(ignoreWifiCheck: true));
                  },
                ),

                // 2. 모바일 변경사항 업로드
                ValueListenableBuilder<int>(
                  valueListenable: SyncService.unpushedCountNotifier,
                  builder: (_, unpushed, __) => ListTile(
                    contentPadding: EdgeInsets.zero,
                    leading: Container(
                      padding: const EdgeInsets.all(8),
                      decoration: BoxDecoration(
                        color: (unpushed > 0 ? Colors.amber : theme.subTextColor).withOpacity(0.15),
                        shape: BoxShape.circle,
                      ),
                      child: Icon(Icons.cloud_upload_rounded, color: unpushed > 0 ? Colors.amber : theme.subTextColor, size: 20),
                    ),
                    title: Text('모바일 변경사항 업로드 (폰 ➔ PC)', style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold)),
                    subtitle: Text(
                      unpushed > 0
                          ? '업로드 전 변경 내역을 확인한 뒤 PC로 반영합니다. ($unpushed건 대기)'
                          : '폰에서 수정한 단어, 독서 진도, 찾아바꾸기를 PC로 올립니다.',
                      style: TextStyle(color: theme.subTextColor, fontSize: 12),
                    ),
                    onTap: () async {
                      Navigator.pop(ctx);
                      await _confirmAndRunUploadTask(
                        theme: theme,
                        task: () => SyncService.performManualUpload(ignoreWifiCheck: true),
                      );
                    },
                  ),
                ),

                // 3. 양방향 일괄 동기화
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: primary.withOpacity(0.15),
                      shape: BoxShape.circle,
                    ),
                    child: Icon(Icons.sync_rounded, color: primary, size: 20),
                  ),
                  title: Text('양방향 일괄 동기화', style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold)),
                  subtitle: Text('업로드와 다운로드를 차례대로 순차 실행합니다.', style: TextStyle(color: theme.subTextColor, fontSize: 12)),
                  onTap: () async {
                    Navigator.pop(ctx);
                    await _confirmAndRunUploadTask(
                      theme: theme,
                      confirmButtonLabel: '업로드 후 동기화',
                      task: () => SyncService.performIncrementalSync(ignoreWifiCheck: true),
                    );
                  },
                ),

                const Divider(height: 16),

                // 4. 비상용 전체 시드 재구축
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: Colors.redAccent.withOpacity(0.15),
                      shape: BoxShape.circle,
                    ),
                    child: const Icon(Icons.restore_rounded, color: Colors.redAccent, size: 20),
                  ),
                  title: const Text('비상용: 30초 전체 서재 재구축 (시드팩)', style: TextStyle(color: Colors.redAccent, fontWeight: FontWeight.bold)),
                  subtitle: Text('DB를 완전 초기화하고 PC의 전체 압축 DB를 1방에 새로 받습니다.', style: TextStyle(color: theme.subTextColor, fontSize: 12)),
                  onTap: () async {
                    Navigator.pop(ctx);
                    _runSyncTask(() => SyncService.downloadFullSeed(ignoreWifiCheck: true));
                  },
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildPendingUploadPreviewCard(
    BuildContext sheetCtx,
    PendingUploadSummary summary,
    ReaderThemeData theme,
    Color primary,
  ) {
    final hasChanges = summary.isNotEmpty;
    final accent = hasChanges ? Colors.amber : const Color(0xFF10B981);

    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: accent.withOpacity(0.08),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: accent.withOpacity(0.32)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                hasChanges ? Icons.pending_actions_rounded : Icons.check_circle_outline_rounded,
                color: accent,
                size: 16,
              ),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  hasChanges
                      ? '업로드 예정: ${summary.briefSummaryText}'
                      : 'PC로 보낼 대기 변경사항 없음',
                  style: TextStyle(
                    color: theme.textColor,
                    fontSize: 12,
                    fontWeight: FontWeight.bold,
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              if (hasChanges)
                TextButton(
                  style: TextButton.styleFrom(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                    minimumSize: Size.zero,
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                  onPressed: () {
                    Navigator.pop(sheetCtx);
                    showPendingChangesSheet(
                      context,
                      summary: summary,
                      theme: theme,
                    );
                  },
                  child: Text(
                    '자세히 (${summary.logicalCount})',
                    style: TextStyle(
                      color: Colors.amber.shade700,
                      fontSize: 11.5,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
            ],
          ),
          if (hasChanges) ...[
            const SizedBox(height: 6),
            ...summary.items.take(3).map(
              (item) => Padding(
                padding: const EdgeInsets.only(top: 2),
                child: Text(
                  '• ${item.title} — ${item.subtitle}',
                  style: TextStyle(color: theme.subTextColor, fontSize: 11),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ),
            if (summary.items.length > 3)
              Padding(
                padding: const EdgeInsets.only(top: 2),
                child: Text(
                  '외 ${summary.items.length - 3}건 더 있음',
                  style: TextStyle(color: primary, fontSize: 11, fontWeight: FontWeight.w600),
                ),
              ),
          ] else if (summary.readingLogsCount > 0) ...[
            const SizedBox(height: 4),
            Text(
              '참고: 독서 잔디 기록 ${summary.readingLogsCount}건은 다음 업로드 시 함께 병합됩니다.',
              style: TextStyle(color: theme.subTextColor, fontSize: 11),
            ),
          ],
        ],
      ),
    );
  }

  Future<void> _confirmAndRunUploadTask({
    required ReaderThemeData theme,
    required Future<SyncResult> Function() task,
    String? confirmButtonLabel,
  }) async {
    final summary = await SyncService.inspectPendingChanges();
    if (!mounted) return;
    if (summary.isNotEmpty) {
      final confirmed = await showPendingChangesSheet(
        context,
        summary: summary,
        theme: theme,
        confirmUpload: true,
        confirmButtonLabel: confirmButtonLabel,
      );
      if (!confirmed || !mounted) return;
    }
    await _runSyncTask(task);
  }

  Future<void> _runSyncTask(Future<SyncResult> Function() task) async {
    if (_isSyncing) return;
    HapticFeedback.mediumImpact();
    setState(() => _isSyncing = true);

    try {
      final res = await task();
      if (!mounted) return;

      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(res.message, style: const TextStyle(fontWeight: FontWeight.bold)),
          backgroundColor: res.success ? const Color(0xFF10B981) : Colors.redAccent,
          behavior: SnackBarBehavior.floating,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        ),
      );
      if (res.success) {
        await _loadLibrary();
        await _loadHighlightCounts();
        await SyncService.refreshUnpushedCount();
      }
      if (res.conflicts.isNotEmpty && mounted) {
        final theme = ReaderThemes.getTheme(PreferencesService.theme);
        await SyncConflictDialog.show(
          context,
          res.conflicts,
          theme,
          onResolvedAll: () {
            _loadLibrary();
            SyncService.refreshUnpushedCount();
          },
        );
      }
    } finally {
      if (mounted) {
        setState(() => _isSyncing = false);
      }
    }
  }

  void _openReader(Book book) {
    HapticFeedback.lightImpact();
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => ReaderScreen(
          bookName: book.folderName,
          initialChapterTitle: book.lastReadChapterTitle,
        ),
      ),
    ).then((_) {
      _loadLibrary();
      _loadHighlightCounts();
      SyncService.refreshUnpushedCount();
    });
  }

  Future<void> _showBookHighlightsSheet(Book book) async {
    if (!DeviceUtils.isTablet(context)) return;
    final theme = ReaderThemes.getTheme(PreferencesService.theme);
    final List<SentenceHighlight> highlights = await LocalDbService.getHighlightsByBook(book.folderName, unresolvedOnly: true);

    if (!mounted) return;

    showModalBottomSheet(
      context: context,
      backgroundColor: Colors.transparent,
      isScrollControlled: true,
      builder: (ctx) {
        return Container(
          height: MediaQuery.of(context).size.height * 0.75,
          margin: const EdgeInsets.fromLTRB(16, 0, 16, 16),
          padding: const EdgeInsets.fromLTRB(20, 16, 20, 20),
          decoration: HyperAestheticTheme.glassBox(
            theme: theme,
            borderRadius: 24,
            opacity: 0.98,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Center(
                child: Container(
                  width: 40,
                  height: 4,
                  margin: const EdgeInsets.only(bottom: 16),
                  decoration: BoxDecoration(
                    color: theme.subTextColor.withOpacity(0.3),
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
              ),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.all(6),
                        decoration: BoxDecoration(
                          color: Colors.amber.withOpacity(0.18),
                          borderRadius: BorderRadius.circular(8),
                        ),
                        child: const Icon(Icons.edit_note_rounded, color: Colors.amber, size: 20),
                      ),
                      const SizedBox(width: 10),
                      Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            '수정 대기 마킹 목록',
                            style: TextStyle(
                              color: theme.textColor,
                              fontSize: 16,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          Text(
                            '${book.folderName} (${highlights.length}건)',
                            style: TextStyle(color: theme.subTextColor, fontSize: 12),
                          ),
                        ],
                      ),
                    ],
                  ),
                  IconButton(
                    icon: Icon(Icons.close_rounded, color: theme.subTextColor),
                    onPressed: () => Navigator.pop(ctx),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              const Divider(height: 1),
              const SizedBox(height: 12),
              if (highlights.isEmpty)
                Expanded(
                  child: Center(
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Icon(Icons.check_circle_outline_rounded, size: 48, color: theme.subTextColor.withOpacity(0.4)),
                        const SizedBox(height: 12),
                        Text(
                          '수정 대기 중인 마킹이 없습니다.',
                          style: TextStyle(color: theme.textColor, fontSize: 14),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          '뷰어에서 어색한 문장을 롱프레스하여 마킹해두면 여기에 모입니다.',
                          style: TextStyle(color: theme.subTextColor.withOpacity(0.7), fontSize: 11),
                        ),
                      ],
                    ),
                  ),
                )
              else
                Expanded(
                  child: ListView.separated(
                    itemCount: highlights.length,
                    separatorBuilder: (_, __) => const SizedBox(height: 10),
                    itemBuilder: (context, idx) {
                      final h = highlights[idx];
                      return InkWell(
                        onTap: () {
                          Navigator.pop(ctx);
                          Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => ReaderScreen(
                                bookName: book.folderName,
                                initialChapterTitle: h.chapterTitle,
                                initialPid: h.pid,
                              ),
                            ),
                          ).then((_) {
                            _loadLibrary();
                            _loadHighlightCounts();
                            SyncService.refreshUnpushedCount();
                          });
                        },
                        borderRadius: BorderRadius.circular(14),
                        child: Container(
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                            color: theme.surfaceColor.withOpacity(0.6),
                            borderRadius: BorderRadius.circular(14),
                            border: Border.all(
                              color: Colors.amber.withOpacity(0.35),
                              width: 1.0,
                            ),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Container(
                                    padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                    decoration: BoxDecoration(
                                      color: Colors.amber.withOpacity(0.2),
                                      borderRadius: BorderRadius.circular(6),
                                    ),
                                    child: Text(
                                      h.chapterTitle,
                                      style: TextStyle(
                                        color: Colors.amber.shade700,
                                        fontSize: 11,
                                        fontWeight: FontWeight.bold,
                                      ),
                                    ),
                                  ),
                                  const Spacer(),
                                  Text(
                                    '단락: ${h.pid}',
                                    style: TextStyle(color: theme.subTextColor, fontSize: 10),
                                  ),
                                  const SizedBox(width: 8),
                                  Icon(Icons.arrow_forward_ios_rounded, size: 12, color: theme.subTextColor),
                                ],
                              ),
                              const SizedBox(height: 8),
                              Text(
                                h.translated,
                                style: TextStyle(
                                  color: theme.textColor,
                                  fontSize: 13,
                                  height: 1.35,
                                  fontWeight: FontWeight.w500,
                                ),
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                              if (h.original.isNotEmpty) ...[
                                const SizedBox(height: 4),
                                Text(
                                  h.original,
                                  style: TextStyle(
                                    color: theme.originalTextColor,
                                    fontSize: 12,
                                    height: 1.3,
                                  ),
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ],
                            ],
                          ),
                        ),
                      );
                    },
                  ),
                ),
            ],
          ),
        );
      },
    );
  }

  void _showBookActionSheet(Book book, ReaderThemeData theme) {
    final isTablet = DeviceUtils.isTablet(context);
    HapticFeedback.heavyImpact();
    showModalBottomSheet(
      context: context,
      backgroundColor: Colors.transparent,
      isScrollControlled: true,
      builder: (ctx) => ClipRRect(
        borderRadius: const BorderRadius.vertical(top: Radius.circular(28)),
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 18, sigmaY: 18),
          child: Container(
          decoration: BoxDecoration(
            color: (theme.isDark ? theme.surfaceColor : Colors.white).withOpacity(0.88),
            borderRadius: const BorderRadius.vertical(top: Radius.circular(28)),
            border: Border.all(
              color: theme.isDark ? Colors.white12 : Colors.black12,
              width: 1.2,
            ),
          ),
          padding: const EdgeInsets.fromLTRB(20, 12, 20, 28),
          child: SafeArea(
            top: false,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                // 핸들 바
                Container(
                  width: 44,
                  height: 4.5,
                  margin: const EdgeInsets.only(bottom: 16),
                  decoration: BoxDecoration(
                    color: theme.subTextColor.withOpacity(0.35),
                    borderRadius: BorderRadius.circular(3),
                  ),
                ),
                Row(
                  children: [
                    Container(
                      width: 44,
                      height: 44,
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          colors: [
                            HyperAestheticTheme.getAmbientPrimary(theme),
                            HyperAestheticTheme.getAmbientSecondary(theme),
                          ],
                        ),
                        borderRadius: BorderRadius.circular(12),
                        boxShadow: [
                          BoxShadow(
                            color: HyperAestheticTheme.getAmbientPrimary(theme).withOpacity(0.35),
                            blurRadius: 10,
                            offset: const Offset(0, 4),
                          ),
                        ],
                      ),
                      child: const Icon(Icons.menu_book_rounded, color: Colors.white, size: 22),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            book.folderName,
                            style: TextStyle(
                              color: theme.textColor,
                              fontSize: 16,
                              fontWeight: FontWeight.bold,
                            ),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                          const SizedBox(height: 2),
                          Text(
                            '총 ${book.totalChapters}화 수록',
                            style: TextStyle(color: theme.subTextColor, fontSize: 12),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 16),
                Divider(color: theme.borderColor.withOpacity(0.5)),
                if (isTablet)
                  ListTile(
                    leading: Container(
                      padding: const EdgeInsets.all(9),
                      decoration: BoxDecoration(
                        color: Colors.amber.withOpacity(0.18),
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: const Icon(Icons.edit_note_rounded, color: Colors.amber, size: 20),
                    ),
                    title: Row(
                      children: [
                        Text(
                          '수정 대기 마킹 목록',
                          style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold, fontSize: 14),
                        ),
                        const SizedBox(width: 8),
                        if ((_highlightCounts[book.folderName] ?? 0) > 0)
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                            decoration: BoxDecoration(
                              color: Colors.amber.shade700,
                              borderRadius: BorderRadius.circular(10),
                            ),
                            child: Text(
                              '${_highlightCounts[book.folderName]}건',
                              style: const TextStyle(color: Colors.white, fontSize: 10, fontWeight: FontWeight.bold),
                            ),
                          ),
                      ],
                    ),
                    subtitle: Text(
                      '독서 중 콕 찍어둔 어색한 문장들을 모아보고 해당 단락으로 순간이동',
                      style: TextStyle(color: theme.subTextColor, fontSize: 11),
                    ),
                    onTap: () {
                      Navigator.pop(ctx);
                      _showBookHighlightsSheet(book);
                    },
                  ),
                ListTile(
                  leading: Container(
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: HyperAestheticTheme.getAmbientPrimary(theme).withOpacity(0.15),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(Icons.auto_fix_high_rounded, color: HyperAestheticTheme.getAmbientPrimary(theme), size: 20),
                  ),
                  title: Text(
                    '인명·고유명사 스마트 교정기',
                    style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold, fontSize: 14),
                  ),
                  subtitle: Text(
                    'PC 서버와 연동하여 오독 검수 및 실시간 Diff 교정',
                    style: TextStyle(color: theme.subTextColor, fontSize: 11),
                  ),
                  onTap: () {
                    Navigator.pop(ctx);
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => CharacterFixerScreen(initialFolderName: book.folderName),
                      ),
                    );
                  },
                ),
                ListTile(
                  leading: Container(
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: Colors.amber.withOpacity(0.18),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: const Icon(Icons.swipe_rounded, color: Colors.amber, size: 20),
                  ),
                  title: Text(
                    'AI 번역 검수 스튜디오',
                    style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold, fontSize: 14),
                  ),
                  subtitle: Text(
                    '이상 번역 슬라이드 승인/거절 & 2차 재재번역',
                    style: TextStyle(color: theme.subTextColor, fontSize: 11),
                  ),
                  onTap: () {
                    Navigator.pop(ctx);
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => const AiReviewScreen(),
                      ),
                    );
                  },
                ),
                ListTile(
                  leading: Container(
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: Colors.teal.withOpacity(0.16),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: const Icon(Icons.menu_book_outlined, color: Colors.teal, size: 20),
                  ),
                  title: Text(
                    'EPUB 3.0 내보내기 (PC 서버)',
                    style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold, fontSize: 14),
                  ),
                  subtitle: Text(
                    '루비·인라인 삽화가 포함된 표준 EPUB 파일 생성 및 저장',
                    style: TextStyle(color: theme.subTextColor, fontSize: 11),
                  ),
                  onTap: () async {
                    Navigator.pop(ctx);
                    ScaffoldMessenger.of(context).showSnackBar(
                      SnackBar(content: Text("'${book.folderName}' EPUB 생성 중...")),
                    );
                    try {
                      final savedPath = await SyncService.downloadBookEpub(book.folderName);
                      if (!mounted) return;
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text('EPUB 저장 완료: $savedPath')),
                      );
                    } catch (e) {
                      if (!mounted) return;
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(content: Text('EPUB 내보내기 실패: $e')),
                      );
                    }
                  },
                ),
                ListTile(
                  leading: Container(
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: (book.watchUpdates ? Colors.blue : theme.subTextColor).withOpacity(0.15),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(
                      book.watchUpdates ? Icons.notifications_active_rounded : Icons.notifications_none_rounded,
                      color: book.watchUpdates ? Colors.blue : theme.subTextColor,
                      size: 20,
                    ),
                  ),
                  title: Text(
                    book.watchUpdates ? '연재 신간 알림 구독 해제' : '연재 신간 알림 구독',
                    style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold, fontSize: 14),
                  ),
                  subtitle: Text(
                    book.newEpisodesCount > 0 ? '미번역 신간 ${book.newEpisodesCount}화 감지됨' : 'PC 서버가 12시간마다 신간을 확인합니다',
                    style: TextStyle(color: theme.subTextColor, fontSize: 11),
                  ),
                  onTap: () async {
                    Navigator.pop(ctx);
                    final nextVal = !book.watchUpdates;
                    final ok = await SyncService.updateBookWatchOnServer(book.folderName, nextVal);
                    if (!mounted) return;
                    ScaffoldMessenger.of(context).showSnackBar(
                      SnackBar(
                        content: Text(
                          ok
                              ? (nextVal ? '연재 신간 알림을 구독했습니다.' : '연재 신간 알림 구독을 해제했습니다.')
                              : 'PC 서버 연결 실패: 신간 구독 변경에 실패했습니다.',
                        ),
                      ),
                    );
                    if (ok) _loadLibrary();
                  },
                ),
                ListTile(
                  leading: Container(
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: (book.isPinned ? Colors.amber : theme.subTextColor).withOpacity(0.15),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(
                      book.isPinned ? Icons.star_rounded : Icons.star_border_rounded,
                      color: book.isPinned ? Colors.amber : theme.subTextColor,
                      size: 20,
                    ),
                  ),
                  title: Text(
                    book.isPinned ? '상단 고정 해제' : '상단 고정 등록',
                    style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold, fontSize: 14),
                  ),
                  onTap: () async {
                    Navigator.pop(ctx);
                    await LocalDbService.togglePinBook(book.folderName, book.isPinned);
                    _loadLibrary();
                  },
                ),
                ListTile(
                  leading: Container(
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: (book.isCompleted ? Colors.green : theme.subTextColor).withOpacity(0.15),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(
                      book.isCompleted ? Icons.check_circle_rounded : Icons.check_circle_outline_rounded,
                      color: book.isCompleted ? Colors.green : theme.subTextColor,
                      size: 20,
                    ),
                  ),
                  title: Text(
                    book.isCompleted ? '완독 취소 (읽는 중으로 변경)' : '완독 처리',
                    style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold, fontSize: 14),
                  ),
                  onTap: () async {
                    Navigator.pop(ctx);
                    await LocalDbService.toggleCompleteBook(book.folderName, book.isCompleted);
                    _loadLibrary();
                  },
                ),
                ListTile(
                  leading: Container(
                    padding: const EdgeInsets.all(9),
                    decoration: BoxDecoration(
                      color: (book.isVisible ? theme.subTextColor : Colors.purpleAccent).withOpacity(0.15),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(
                      book.isVisible ? Icons.archive_outlined : Icons.unarchive_outlined,
                      color: book.isVisible ? theme.subTextColor : Colors.purpleAccent,
                      size: 20,
                    ),
                  ),
                  title: Text(
                    book.isVisible ? '보관함으로 숨기기' : '서재로 다시 복원',
                    style: TextStyle(color: theme.textColor, fontWeight: FontWeight.bold, fontSize: 14),
                  ),
                  onTap: () async {
                    Navigator.pop(ctx);
                    await LocalDbService.toggleVisibilityBook(book.folderName, book.isVisible);
                    _loadLibrary();
                  },
                ),
              ],
            ),
          ),
        ),
      ),
    ),
  );
}

  List<Book> get _visibleBooks {
    if (_filter == 'marked') {
      return _books.where((b) => (_highlightCounts[b.folderName] ?? 0) > 0).toList();
    }
    return _books;
  }

  void _showUiModeSwitchSheet(ReaderThemeData theme) {
    HapticFeedback.selectionClick();
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final size = MediaQuery.of(context).size;
    final ratio = size.shortestSide > 0 ? (size.longestSide / size.shortestSide) : 1.0;

    showModalBottomSheet(
      context: context,
      backgroundColor: Colors.transparent,
      isScrollControlled: true,
      builder: (ctx) {
        final currentMode = DeviceUtils.uiModeNotifier.value;
        final options = [
          {
            'id': 'auto',
            'icon': Icons.auto_awesome_rounded,
            'title': '자동 감지 (권장)',
            'desc': '화면 크기·비율(화면 확대 대응)을 분석해 태블릿/폰 UI를 자동 전환합니다.',
          },
          {
            'id': 'tablet',
            'icon': Icons.tablet_android_rounded,
            'title': '태블릿 UI 고정 (탭 S8 · 마킹 활성)',
            'desc': '좌측 사이드 레일, 와이드 책장 서가, 뷰어 1-탭 형광펜 마킹을 항상 켭니다.',
          },
          {
            'id': 'phone',
            'icon': Icons.smartphone_rounded,
            'title': '바형 폰 UI 고정 (마킹 숨김)',
            'desc': '하단 플로팅 독과 컴팩트 서재를 사용하고 마킹 UI를 완전히 숨깁니다.',
          },
        ];

        return Container(
          margin: const EdgeInsets.all(16),
          padding: const EdgeInsets.fromLTRB(20, 14, 20, 22),
          decoration: HyperAestheticTheme.glassBox(
            theme: theme,
            borderRadius: 24,
            opacity: 0.98,
          ),
          child: SafeArea(
            top: false,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Center(
                  child: Container(
                    width: 40,
                    height: 4,
                    margin: const EdgeInsets.only(bottom: 14),
                    decoration: BoxDecoration(
                      color: theme.subTextColor.withOpacity(0.3),
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                ),
                Row(
                  children: [
                    Icon(Icons.devices_rounded, color: primary, size: 22),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        '화면 레이아웃 & 디바이스 모드',
                        style: TextStyle(
                          color: theme.textColor,
                          fontSize: 17,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 6),
                Text(
                  '감지 해상도 ${size.width.toInt()}×${size.height.toInt()}dp (비율 ${ratio.toStringAsFixed(2)}) · 현재: ${DeviceUtils.activeModeLabel(context)}',
                  style: TextStyle(color: theme.subTextColor, fontSize: 11.5),
                ),
                const SizedBox(height: 14),
                ...options.map((opt) {
                  final id = opt['id'] as String;
                  final selected = currentMode == id;
                  return Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: InkWell(
                      onTap: () async {
                        HapticFeedback.selectionClick();
                        await PreferencesService.setDeviceUiMode(id);
                        if (id == 'phone' && _filter == 'marked') {
                          _filter = 'all';
                        }
                        if (ctx.mounted) Navigator.pop(ctx);
                        if (mounted) setState(() {});
                      },
                      borderRadius: BorderRadius.circular(14),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                        decoration: BoxDecoration(
                          color: selected
                              ? primary.withOpacity(theme.isDark ? 0.18 : 0.1)
                              : theme.background.withOpacity(0.55),
                          borderRadius: BorderRadius.circular(14),
                          border: Border.all(
                            color: selected ? primary : theme.borderColor.withOpacity(0.75),
                            width: selected ? 1.4 : 1.0,
                          ),
                        ),
                        child: Row(
                          children: [
                            Icon(
                              opt['icon'] as IconData,
                              color: selected ? primary : theme.subTextColor,
                              size: 22,
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    opt['title'] as String,
                                    style: TextStyle(
                                      color: theme.textColor,
                                      fontSize: 13.5,
                                      fontWeight: FontWeight.bold,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    opt['desc'] as String,
                                    style: TextStyle(
                                      color: theme.subTextColor,
                                      fontSize: 11,
                                      height: 1.3,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            if (selected)
                              Icon(Icons.check_circle_rounded, color: primary, size: 20),
                          ],
                        ),
                      ),
                    ),
                  );
                }),
              ],
            ),
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<String>(
      valueListenable: DeviceUtils.uiModeNotifier,
      builder: (context, _, __) {
        final theme = ReaderThemes.getTheme(PreferencesService.theme);
        final isTablet = DeviceUtils.isTablet(context);
        final totalHighlights = _highlightCounts.values.fold<int>(0, (sum, cnt) => sum + cnt);

        final pages = [
          _buildLibraryView(theme),
          _buildLibraryView(theme),
          const GlossaryScreen(),
          const ReviewCenterScreen(),
          SettingsScreen(onThemeChanged: () => setState(() {})),
        ];

        return Scaffold(
          backgroundColor: theme.background,
          extendBody: !isTablet,
          body: HyperAmbientMeshBackground(
            theme: theme,
            child: isTablet
                ? Row(
                    children: [
                      _buildTabletSideNavRail(theme, totalHighlights),
                      Expanded(child: pages[_currentNavIndex]),
                    ],
                  )
                : pages[_currentNavIndex],
          ),
          bottomNavigationBar: isTablet ? null : _buildFloatingGlassNavDock(theme),
        );
      },
    );
  }

  /// ============================================================================
  /// 태블릿 전용 좌측 사이드 네비게이션 레일 (Tablet Side Rail / Expanded Drawer)
  /// ============================================================================
  Widget _buildTabletSideNavRail(ReaderThemeData theme, int totalHighlights) {
    final screenWidth = MediaQuery.of(context).size.width;
    final isExpanded = screenWidth >= 980;
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final secondary = HyperAestheticTheme.getAmbientSecondary(theme);

    final items = [
      {'icon': Icons.auto_stories_rounded, 'label': '전자책 서가', 'short': '서가'},
      {'icon': Icons.shield_rounded, 'label': '검열 서재', 'short': '검열'},
      {'icon': Icons.find_replace_rounded, 'label': '찾아바꾸기', 'short': '치환'},
      {'icon': Icons.fact_check_rounded, 'label': '검수 센터', 'short': '검수'},
      {'icon': Icons.settings_rounded, 'label': '설정', 'short': '설정'},
    ];

    return Container(
      width: isExpanded ? 216 : 88,
      decoration: BoxDecoration(
        color: theme.surfaceColor.withOpacity(theme.isDark ? 0.86 : 0.92),
        border: Border(
          right: BorderSide(color: theme.borderColor.withOpacity(0.85), width: 1.0),
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withOpacity(theme.isDark ? 0.25 : 0.05),
            blurRadius: 16,
            offset: const Offset(2, 0),
          ),
        ],
      ),
      child: SafeArea(
        right: false,
        child: Column(
          children: [
            // 상단 태블릿 브랜드 헤더 + UI 모드 전환 버튼
            Padding(
              padding: EdgeInsets.fromLTRB(isExpanded ? 16 : 8, 16, isExpanded ? 16 : 8, 12),
              child: InkWell(
                onTap: () => _showUiModeSwitchSheet(theme),
                borderRadius: BorderRadius.circular(14),
                child: Container(
                  padding: EdgeInsets.symmetric(horizontal: isExpanded ? 12 : 8, vertical: 10),
                  decoration: BoxDecoration(
                    color: primary.withOpacity(theme.isDark ? 0.14 : 0.08),
                    borderRadius: BorderRadius.circular(14),
                    border: Border.all(color: primary.withOpacity(0.32)),
                  ),
                  child: isExpanded
                      ? Row(
                          children: [
                            Container(
                              padding: const EdgeInsets.all(7),
                              decoration: BoxDecoration(
                                gradient: LinearGradient(colors: [primary, secondary]),
                                borderRadius: BorderRadius.circular(10),
                              ),
                              child: const Icon(Icons.tablet_android_rounded, color: Colors.white, size: 18),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    'LANOVEL',
                                    style: TextStyle(
                                      color: theme.textColor,
                                      fontSize: 14,
                                      fontWeight: FontWeight.w900,
                                      letterSpacing: 0.4,
                                    ),
                                  ),
                                  Text(
                                    'TAB S8 · E-READER',
                                    style: TextStyle(
                                      color: primary,
                                      fontSize: 9.5,
                                      fontWeight: FontWeight.bold,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            Icon(Icons.swap_horiz_rounded, color: primary, size: 16),
                          ],
                        )
                      : Column(
                          children: [
                            Container(
                              padding: const EdgeInsets.all(7),
                              decoration: BoxDecoration(
                                gradient: LinearGradient(colors: [primary, secondary]),
                                borderRadius: BorderRadius.circular(10),
                              ),
                              child: const Icon(Icons.tablet_android_rounded, color: Colors.white, size: 18),
                            ),
                            const SizedBox(height: 5),
                            Text(
                              'TAB',
                              style: TextStyle(
                                color: primary,
                                fontSize: 10,
                                fontWeight: FontWeight.w900,
                                letterSpacing: 0.4,
                              ),
                            ),
                          ],
                        ),
                ),
              ),
            ),

            Divider(height: 1, color: theme.borderColor.withOpacity(0.5)),

            // 중앙 5대 탭 네비게이션 (일반 서가 · 검열 서재 · 찾아바꾸기 · 검수 센터 · 설정)
            Expanded(
              child: SingleChildScrollView(
                padding: EdgeInsets.symmetric(horizontal: isExpanded ? 12 : 8, vertical: 12),
                child: Column(
                  children: List.generate(items.length, (idx) {
                    final isSelected = (_currentNavIndex == idx);
                    final isCensoredItem = idx == 1;
                    final itemColor = isCensoredItem ? Colors.redAccent : primary;
                    final item = items[idx];

                    return Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: InkWell(
                        onTap: () {
                          HapticFeedback.selectionClick();
                          final prevIdx = _currentNavIndex;
                          setState(() {
                            _currentNavIndex = idx;
                            if ((idx == 0 || idx == 1) && prevIdx != idx && (prevIdx == 0 || prevIdx == 1)) {
                              _filter = 'all';
                            }
                          });
                          if (idx == 0 || idx == 1) {
                            _loadLibrary();
                            _loadHighlightCounts();
                            SyncService.refreshUnpushedCount();
                          }
                        },
                        borderRadius: BorderRadius.circular(16),
                        child: AnimatedContainer(
                          duration: const Duration(milliseconds: 200),
                          width: double.infinity,
                          padding: EdgeInsets.symmetric(
                            horizontal: isExpanded ? 14 : 6,
                            vertical: isExpanded ? 12 : 10,
                          ),
                          decoration: BoxDecoration(
                            color: isSelected
                                ? itemColor.withOpacity(theme.isDark ? 0.22 : 0.12)
                                : Colors.transparent,
                            borderRadius: BorderRadius.circular(16),
                            border: isSelected
                                ? Border.all(color: itemColor.withOpacity(0.42), width: 1.1)
                                : null,
                          ),
                          child: isExpanded
                              ? Row(
                                  children: [
                                    Icon(
                                      item['icon'] as IconData,
                                      size: 21,
                                      color: isSelected
                                          ? itemColor
                                          : (isCensoredItem ? Colors.redAccent.withOpacity(0.75) : theme.subTextColor),
                                    ),
                                    const SizedBox(width: 12),
                                    Expanded(
                                      child: Text(
                                        item['label'] as String,
                                        style: TextStyle(
                                          color: isSelected ? itemColor : theme.textColor,
                                          fontSize: 13.5,
                                          fontWeight: isSelected ? FontWeight.bold : FontWeight.w500,
                                        ),
                                      ),
                                    ),
                                    if (idx == 0 && totalHighlights > 0)
                                      Container(
                                        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                        decoration: BoxDecoration(
                                          color: Colors.amber.withOpacity(0.2),
                                          borderRadius: BorderRadius.circular(8),
                                        ),
                                        child: Text(
                                          '$totalHighlights',
                                          style: TextStyle(
                                            color: Colors.amber.shade700,
                                            fontSize: 10,
                                            fontWeight: FontWeight.bold,
                                          ),
                                        ),
                                      ),
                                    if (isCensoredItem && _censoredCount > 0)
                                      Container(
                                        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                        decoration: BoxDecoration(
                                          color: Colors.redAccent.withOpacity(0.2),
                                          borderRadius: BorderRadius.circular(8),
                                        ),
                                        child: Text(
                                          '$_censoredCount',
                                          style: const TextStyle(
                                            color: Colors.redAccent,
                                            fontSize: 10,
                                            fontWeight: FontWeight.bold,
                                          ),
                                        ),
                                      ),
                                  ],
                                )
                              : Column(
                                  children: [
                                    Icon(
                                      item['icon'] as IconData,
                                      size: 22,
                                      color: isSelected
                                          ? itemColor
                                          : (isCensoredItem ? Colors.redAccent.withOpacity(0.75) : theme.subTextColor),
                                    ),
                                    const SizedBox(height: 4),
                                    Text(
                                      item['short'] as String,
                                      style: TextStyle(
                                        color: isSelected ? itemColor : theme.subTextColor,
                                        fontSize: 10.5,
                                        fontWeight: isSelected ? FontWeight.bold : FontWeight.w500,
                                      ),
                                    ),
                                  ],
                                ),
                        ),
                      ),
                    );
                  }),
                ),
              ),
            ),

            Divider(height: 1, color: theme.borderColor.withOpacity(0.5)),

            // 하단 태블릿 유틸리티 독 (마킹 요약 / 리모컨 / 알림 / 동기화)
            Padding(
              padding: EdgeInsets.fromLTRB(isExpanded ? 12 : 8, 10, isExpanded ? 12 : 8, 14),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (totalHighlights > 0) ...[
                    InkWell(
                      onTap: () {
                        HapticFeedback.selectionClick();
                        setState(() {
                          if (_currentNavIndex != 0 && _currentNavIndex != 1) {
                            _currentNavIndex = 0;
                          }
                          _filter = _filter == 'marked' ? 'all' : 'marked';
                        });
                      },
                      borderRadius: BorderRadius.circular(12),
                      child: Container(
                        width: double.infinity,
                        padding: EdgeInsets.symmetric(
                          horizontal: isExpanded ? 10 : 4,
                          vertical: 8,
                        ),
                        decoration: BoxDecoration(
                          color: Colors.amber.withOpacity(_filter == 'marked' ? 0.28 : 0.14),
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(
                            color: Colors.amber.withOpacity(_filter == 'marked' ? 0.85 : 0.4),
                          ),
                        ),
                        child: isExpanded
                            ? Row(
                                children: [
                                  const Icon(Icons.edit_note_rounded, color: Colors.amber, size: 17),
                                  const SizedBox(width: 6),
                                  Expanded(
                                    child: Text(
                                      '수정 대기 $totalHighlights건',
                                      style: const TextStyle(
                                        color: Colors.amber,
                                        fontSize: 11.5,
                                        fontWeight: FontWeight.bold,
                                      ),
                                    ),
                                  ),
                                ],
                              )
                            : Column(
                                children: [
                                  const Icon(Icons.edit_note_rounded, color: Colors.amber, size: 17),
                                  Text(
                                    '$totalHighlights건',
                                    style: const TextStyle(
                                      color: Colors.amber,
                                      fontSize: 10,
                                      fontWeight: FontWeight.bold,
                                    ),
                                  ),
                                ],
                              ),
                      ),
                    ),
                    const SizedBox(height: 8),
                  ],

                  if (isExpanded)
                    Row(
                      children: [
                        IconButton(
                          icon: Icon(Icons.settings_remote_rounded, color: primary, size: 20),
                          tooltip: '번역 리모컨',
                          onPressed: () {
                            HapticFeedback.lightImpact();
                            Navigator.push(context, MaterialPageRoute(builder: (_) => const RemoteControlScreen()));
                          },
                        ),
                        _buildNotificationBell(theme),
                        const Spacer(),
                        Flexible(
                          child: FittedBox(
                            fit: BoxFit.scaleDown,
                            child: _buildSyncStatusBadge(theme),
                          ),
                        ),
                      ],
                    )
                  else ...[
                    Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        IconButton(
                          icon: Icon(Icons.settings_remote_rounded, color: primary, size: 20),
                          tooltip: '번역 리모컨',
                          constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                          padding: EdgeInsets.zero,
                          onPressed: () {
                            HapticFeedback.lightImpact();
                            Navigator.push(context, MaterialPageRoute(builder: (_) => const RemoteControlScreen()));
                          },
                        ),
                        SizedBox(width: 36, height: 36, child: Center(child: _buildNotificationBell(theme))),
                      ],
                    ),
                    const SizedBox(height: 6),
                    FittedBox(
                      fit: BoxFit.scaleDown,
                      child: _buildSyncStatusBadge(theme),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// ============================================================================
  /// 정제된 하단 플로팅 네비게이션 독 (Refined Floating Navigation Dock)
  /// ============================================================================
  Widget _buildFloatingGlassNavDock(ReaderThemeData theme) {
    final items = [
      {'icon': Icons.menu_book_rounded, 'label': '서재'},
      {'icon': Icons.shield_rounded, 'label': '검열 서재'},
      {'icon': Icons.find_replace_rounded, 'label': '찾아바꾸기'},
      {'icon': Icons.fact_check_rounded, 'label': '검수 센터'},
      {'icon': Icons.settings_rounded, 'label': '설정'},
    ];

    final primary = HyperAestheticTheme.getAmbientPrimary(theme);

    return SafeArea(
      child: Container(
        margin: const EdgeInsets.fromLTRB(12, 0, 12, 12),
        height: 64,
        decoration: HyperAestheticTheme.glassBox(
          theme: theme,
          borderRadius: 32,
          opacity: 0.88,
          borderWidth: 1.0,
          glow: true,
          glowColor: (_isCensoredTab ? Colors.redAccent : primary).withOpacity(0.12),
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(32),
          child: BackdropFilter(
            filter: ImageFilter.blur(sigmaX: 16, sigmaY: 16),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceEvenly,
              children: List.generate(items.length, (idx) {
                final isSelected = (_currentNavIndex == idx);
                final isCensoredItem = idx == 1;
                final activeColor = isCensoredItem ? Colors.redAccent : primary;
                final item = items[idx];

                return InkWell(
                  onTap: () {
                    HapticFeedback.selectionClick();
                    final prevIdx = _currentNavIndex;
                    setState(() {
                      _currentNavIndex = idx;
                      if ((idx == 0 || idx == 1) && prevIdx != idx && (prevIdx == 0 || prevIdx == 1)) {
                        _filter = 'all';
                      }
                    });
                    if (idx == 0 || idx == 1) {
                      _loadLibrary();
                      _loadHighlightCounts();
                      SyncService.refreshUnpushedCount();
                    }
                  },
                  borderRadius: BorderRadius.circular(24),
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(minWidth: 46, minHeight: 48),
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 220),
                      curve: Curves.easeOutCubic,
                      padding: EdgeInsets.symmetric(
                        horizontal: isSelected ? 11 : 7,
                        vertical: 8,
                      ),
                      decoration: BoxDecoration(
                        color: isSelected
                            ? activeColor.withOpacity(theme.isDark ? 0.22 : 0.12)
                            : Colors.transparent,
                        borderRadius: BorderRadius.circular(20),
                        border: isSelected
                            ? Border.all(color: activeColor.withOpacity(0.4), width: 1.0)
                            : null,
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            item['icon'] as IconData,
                            size: 20,
                            color: isSelected
                                ? activeColor
                                : (isCensoredItem ? Colors.redAccent.withOpacity(0.75) : theme.subTextColor),
                          ),
                          if (isSelected) ...[
                            const SizedBox(width: 5),
                            Text(
                              item['label'] as String,
                              style: TextStyle(
                                color: activeColor,
                                fontSize: 11.5,
                                fontWeight: FontWeight.bold,
                                letterSpacing: -0.2,
                              ),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                );
              }),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildLibraryView(ReaderThemeData theme) {
    return DeviceUtils.isTablet(context)
        ? _buildTabletLibraryView(theme)
        : _buildPhoneLibraryView(theme);
  }

  /// ============================================================================
  /// 갤럭시 탭 S8 전용 와이드 전자책 서가 (Tablet E-Bookshelf View)
  /// ============================================================================
  Widget _buildTabletLibraryView(ReaderThemeData theme) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final screenWidth = MediaQuery.of(context).size.width;
    final railWidth = screenWidth >= 980 ? 216.0 : 88.0;
    final contentWidth = (screenWidth - railWidth).clamp(320.0, 2200.0);
    final cols = (contentWidth / 195).floor().clamp(2, 6);
    final totalHighlights = _highlightCounts.values.fold<int>(0, (sum, cnt) => sum + cnt);
    final books = _visibleBooks;

    return SafeArea(
      bottom: false,
      left: false,
      child: RefreshIndicator(
        onRefresh: () async {
          await _checkNetworkAndServer(triggerAutoSync: true);
          await _loadLibrary();
          await _loadHighlightCounts();
          await NotificationService.fetchRecentNotifications();
        },
        color: primary,
        child: CustomScrollView(
          physics: const BouncingScrollPhysics(),
          slivers: [
            // 1. 태블릿 2단 벤토 대시보드 (이어 읽기 데스크 + 마킹 & 동기화 스테이션)
            SliverToBoxAdapter(
              child: _buildTabletBentoDashboard(theme, totalHighlights),
            ),

            // 1.5 실시간 번역 진행 배너 + 핸드오프 이어읽기 배너
            SliverToBoxAdapter(
              child: _buildLiveTranslationBanner(theme),
            ),
            SliverToBoxAdapter(
              child: _buildHandoffBanner(theme),
            ),

            // 2. 태블릿 통합 컨트롤 바 (검색 · 정렬 · 그리드/와이드 리스트 토글)
            SliverToBoxAdapter(
              child: _buildTabletControlBar(theme, books.length),
            ),

            // 3. 태블릿 전용 필터 칩 (마킹 있음 포함)
            SliverToBoxAdapter(
              child: _buildTabletFilterChips(theme, totalHighlights),
            ),

            // 4. 태블릿 대형 전자책 서가 그리드 또는 2열 와이드 상세 리스트
            if (_isLoading)
              const SliverFillRemaining(
                child: Center(child: CircularProgressIndicator()),
              )
            else if (books.isEmpty)
              SliverFillRemaining(
                child: _buildEmptyState(theme),
              )
            else if (_isGridView)
              SliverPadding(
                padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 12),
                sliver: SliverGrid(
                  gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
                    crossAxisCount: cols,
                    childAspectRatio: 0.61,
                    crossAxisSpacing: 18,
                    mainAxisSpacing: 22,
                  ),
                  delegate: SliverChildBuilderDelegate(
                    (context, index) {
                      final book = books[index];
                      return _buildTabletBookCard(book, theme);
                    },
                    childCount: books.length,
                  ),
                ),
              )
            else
              _buildTabletWideListSliver(theme, books, contentWidth),

            // 하단 여백 (태블릿은 하단 플로팅 독이 없으므로 넉넉한 여백만 유지)
            const SliverToBoxAdapter(child: SizedBox(height: 36)),
          ],
        ),
      ),
    );
  }

  Widget _buildEmptyState(ReaderThemeData theme) {
    return Center(
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(
            Icons.auto_stories_outlined,
            size: 56,
            color: theme.subTextColor.withOpacity(0.4),
          ),
          const SizedBox(height: 14),
          Text(
            _isCensoredTab
                ? '검열 서재로 분류된 소설이 없습니다.'
                : '표시할 소설이 없습니다.',
            style: TextStyle(
              color: theme.subTextColor,
              fontSize: 15,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            _filter == 'marked'
                ? '수정 대기 마킹이 등록된 소설이 없습니다.'
                : (_isCensoredTab
                    ? '원문 수집기(Raw Collector)에서 수집한 검열 소설을 동기화하면 여기에 표시됩니다.'
                    : (_searchQuery.isNotEmpty
                        ? '검색어와 일치하는 소설이 없습니다.'
                        : 'PC에서 번역한 소설을 동기화하여 서재를 채워보세요.')),
            textAlign: TextAlign.center,
            style: TextStyle(
              color: theme.subTextColor.withOpacity(0.7),
              fontSize: 12,
            ),
          ),
        ],
      ),
    );
  }

  /// 태블릿 상단 2단 벤토 대시보드 (좌: 이어 읽기 데스크, 우: 마킹 & 동기화 스테이션)
  Widget _buildTabletBentoDashboard(ReaderThemeData theme, int totalHighlights) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final secondary = HyperAestheticTheme.getAmbientSecondary(theme);

    Widget buildRecentReadingDesk() {
      final recent = _recentBook;
      final recentHl = recent != null ? (_highlightCounts[recent.folderName] ?? 0) : 0;
      final progress = recent?.estimatedProgress ?? 0.0;

      return Container(
        padding: const EdgeInsets.all(18),
        decoration: HyperAestheticTheme.glassBox(
          theme: theme,
          borderRadius: 22,
        ),
        child: recent != null
            ? Row(
                children: [
                  // 양장본 커버 미니어처 + 책장 측면 입체감
                  Container(
                    width: 68,
                    height: 98,
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                        colors: [primary.withOpacity(0.94), secondary.withOpacity(0.92)],
                      ),
                      borderRadius: const BorderRadius.only(
                        topLeft: Radius.circular(6),
                        bottomLeft: Radius.circular(6),
                        topRight: Radius.circular(10),
                        bottomRight: Radius.circular(10),
                      ),
                      border: Border(
                        right: BorderSide(color: Colors.white.withOpacity(0.75), width: 3.5),
                      ),
                      boxShadow: [
                        BoxShadow(
                          color: Colors.black.withOpacity(theme.isDark ? 0.45 : 0.16),
                          blurRadius: 12,
                          offset: const Offset(3, 5),
                        ),
                      ],
                    ),
                    child: Stack(
                      children: [
                        Positioned(
                          left: 0,
                          top: 0,
                          bottom: 0,
                          width: 7,
                          child: Container(color: Colors.black.withOpacity(0.18)),
                        ),
                        const Center(
                          child: Icon(Icons.auto_stories_rounded, color: Colors.white, size: 28),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 16),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Row(
                          children: [
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                              decoration: BoxDecoration(
                                color: (_isCensoredTab ? Colors.redAccent : primary).withOpacity(0.15),
                                borderRadius: BorderRadius.circular(8),
                              ),
                              child: Text(
                                _isCensoredTab ? '🛡️ 검열 서재 · 이어 읽기' : '이어 읽기 데스크',
                                style: TextStyle(
                                  color: _isCensoredTab ? Colors.redAccent : primary,
                                  fontSize: 10.5,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                            ),
                            const SizedBox(width: 8),
                            Text(
                              '총 ${recent.totalChapters}화',
                              style: TextStyle(color: theme.subTextColor, fontSize: 11),
                            ),
                          ],
                        ),
                        const SizedBox(height: 6),
                        Text(
                          recent.folderName,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            color: theme.textColor,
                            fontSize: 16.5,
                            fontWeight: FontWeight.bold,
                            letterSpacing: -0.3,
                          ),
                        ),
                        const SizedBox(height: 3),
                        Text(
                          recent.lastReadChapterTitle ?? '첫 회차',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(color: theme.subTextColor, fontSize: 12),
                        ),
                        const SizedBox(height: 8),
                        Row(
                          children: [
                            Expanded(
                              child: ClipRRect(
                                borderRadius: BorderRadius.circular(4),
                                child: LinearProgressIndicator(
                                  value: progress,
                                  minHeight: 5,
                                  backgroundColor: theme.borderColor.withOpacity(0.45),
                                  valueColor: AlwaysStoppedAnimation<Color>(primary),
                                ),
                              ),
                            ),
                            const SizedBox(width: 8),
                            Text(
                              '${(progress * 100).toInt()}%',
                              style: TextStyle(
                                color: primary,
                                fontSize: 11,
                                fontWeight: FontWeight.bold,
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 10),
                        Wrap(
                          spacing: 8,
                          runSpacing: 6,
                          children: [
                            ElevatedButton.icon(
                              style: ElevatedButton.styleFrom(
                                backgroundColor: primary,
                                foregroundColor: Colors.white,
                                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                                minimumSize: const Size(0, 36),
                                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                              ),
                              onPressed: () => _openReader(recent),
                              icon: const Icon(Icons.menu_book_rounded, size: 16),
                              label: const Text('이어서 읽기', style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                            ),
                            if (recentHl > 0)
                              OutlinedButton.icon(
                                style: OutlinedButton.styleFrom(
                                  foregroundColor: Colors.amber.shade700,
                                  side: BorderSide(color: Colors.amber.withOpacity(0.6)),
                                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                                  minimumSize: const Size(0, 36),
                                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                                ),
                                onPressed: () => _showBookHighlightsSheet(recent),
                                icon: const Icon(Icons.edit_note_rounded, size: 16),
                                label: Text('마킹 $recentHl건', style: const TextStyle(fontSize: 12, fontWeight: FontWeight.bold)),
                              ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ],
              )
            : Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  Row(
                    children: [
                      Icon(Icons.auto_stories_rounded, color: primary, size: 22),
                      const SizedBox(width: 8),
                      Text(
                        'LANOVEL E-READER · TAB S8',
                        style: TextStyle(
                          color: theme.textColor,
                          fontSize: 16,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    _isCensoredTab
                        ? '🛡️ 검열 서재 ${_books.length}권 보관 중 · 아래 책장에서 읽을 작품을 선택하세요.'
                        : '소설 ${_books.length}권 보관 중 · 아래 책장에서 읽을 작품을 선택하세요.',
                    style: TextStyle(color: theme.subTextColor, fontSize: 12.5),
                  ),
                ],
              ),
      );
    }

    Widget buildMarkingAndSyncStation() {
      final isMarkedFilter = _filter == 'marked';
      return Container(
        padding: const EdgeInsets.all(18),
        decoration: HyperAestheticTheme.glassBox(
          theme: theme,
          borderRadius: 22,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Row(
              children: [
                Container(
                  padding: const EdgeInsets.all(7),
                  decoration: BoxDecoration(
                    color: Colors.amber.withOpacity(0.18),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: const Icon(Icons.edit_note_rounded, color: Colors.amber, size: 20),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '태블릿 마킹 & 동기화 스테이션',
                        style: TextStyle(
                          color: theme.textColor,
                          fontSize: 13.5,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      Text(
                        totalHighlights > 0
                            ? '총 $totalHighlights건 수정 대기 중'
                            : '등록된 수정 대기 마킹 없음',
                        style: TextStyle(
                          color: totalHighlights > 0 ? Colors.amber.shade700 : theme.subTextColor,
                          fontSize: 11.5,
                          fontWeight: totalHighlights > 0 ? FontWeight.bold : FontWeight.normal,
                        ),
                      ),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  decoration: BoxDecoration(
                    color: (_isServerOnline ? const Color(0xFF10B981) : Colors.grey).withOpacity(0.14),
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(
                      color: (_isServerOnline ? const Color(0xFF10B981) : Colors.grey).withOpacity(0.35),
                    ),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        _isServerOnline ? Icons.cloud_done_rounded : Icons.cloud_off_rounded,
                        color: _isServerOnline ? const Color(0xFF10B981) : Colors.grey,
                        size: 13,
                      ),
                      const SizedBox(width: 4),
                      Text(
                        _isServerOnline ? 'PC 연결' : '오프라인',
                        style: TextStyle(
                          color: _isServerOnline ? const Color(0xFF10B981) : Colors.grey,
                          fontSize: 10.5,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(
                      backgroundColor: isMarkedFilter ? Colors.amber.withOpacity(0.18) : null,
                      foregroundColor: isMarkedFilter ? Colors.amber.shade800 : theme.textColor,
                      side: BorderSide(
                        color: isMarkedFilter ? Colors.amber : theme.borderColor,
                      ),
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
                      minimumSize: const Size(0, 38),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                    ),
                    onPressed: () {
                      HapticFeedback.selectionClick();
                      setState(() {
                        _filter = isMarkedFilter ? 'all' : 'marked';
                      });
                    },
                    icon: const Icon(Icons.filter_alt_rounded, size: 16),
                    label: Text(
                      isMarkedFilter ? '전체 소설 보기' : '마킹된 소설만 보기',
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.bold),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                ValueListenableBuilder<int>(
                  valueListenable: SyncService.unpushedCountNotifier,
                  builder: (_, unpushed, __) => ElevatedButton.icon(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: unpushed > 0 ? Colors.amber.shade700 : primary,
                      foregroundColor: Colors.white,
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
                      minimumSize: const Size(0, 38),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                    ),
                    onPressed: _triggerQuickSync,
                    icon: Icon(
                      unpushed > 0 ? Icons.cloud_upload_rounded : Icons.sync_rounded,
                      size: 16,
                    ),
                    label: Text(
                      unpushed > 0 ? '동기화 ($unpushed)' : '동기화 스튜디오',
                      style: const TextStyle(fontSize: 11.5, fontWeight: FontWeight.bold),
                    ),
                  ),
                ),
              ],
            ),
          ],
        ),
      );
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(24, 16, 24, 8),
      child: LayoutBuilder(
        builder: (context, constraints) {
          if (constraints.maxWidth >= 700) {
            return IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Expanded(flex: 3, child: buildRecentReadingDesk()),
                  const SizedBox(width: 14),
                  Expanded(flex: 2, child: buildMarkingAndSyncStation()),
                ],
              ),
            );
          }
          return Column(
            children: [
              buildRecentReadingDesk(),
              const SizedBox(height: 12),
              buildMarkingAndSyncStation(),
            ],
          );
        },
      ),
    );
  }

  /// 태블릿 통합 컨트롤 바 (검색 · 작품 수 · 정렬 · 서가/리스트 전환)
  Widget _buildTabletControlBar(ReaderThemeData theme, int visibleCount) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 6),
      child: Row(
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
            decoration: BoxDecoration(
              color: primary.withOpacity(0.12),
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: primary.withOpacity(0.3)),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(Icons.collections_bookmark_rounded, size: 15, color: primary),
                const SizedBox(width: 6),
                Text(
                  '$visibleCount권',
                  style: TextStyle(color: primary, fontSize: 12, fontWeight: FontWeight.bold),
                ),
              ],
            ),
          ),
          const SizedBox(width: 10),
          Expanded(child: _buildSearchInputField(theme)),
          const SizedBox(width: 8),
          _buildSortPopupButton(theme),
          const SizedBox(width: 8),
          _buildViewModeToggleButton(theme),
        ],
      ),
    );
  }

  /// 태블릿 전용 필터 칩 ('🖊️ 마킹 있음' 포함)
  Widget _buildTabletFilterChips(ReaderThemeData theme, int totalHighlights) {
    final filters = [
      {'id': 'all', 'label': '전체'},
      {'id': 'marked', 'label': totalHighlights > 0 ? '🖊️ 마킹 있음 ($totalHighlights)' : '🖊️ 마킹 있음'},
      {'id': 'pinned', 'label': '⭐ 즐겨찾기'},
      {'id': 'reading', 'label': '📖 읽는 중'},
      {'id': 'unread', 'label': '미독'},
      {'id': 'completed', 'label': '완독'},
      {'id': 'hidden', 'label': '보관함'},
    ];

    final primary = HyperAestheticTheme.getAmbientPrimary(theme);

    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      physics: const BouncingScrollPhysics(),
      padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 6),
      child: Row(
        children: filters.map((f) {
          final id = f['id']!;
          final isSelected = (_filter == id);
          final isMarkedChip = id == 'marked';
          final activeColor = isMarkedChip ? Colors.amber.shade700 : primary;

          return Padding(
            padding: const EdgeInsets.only(right: 8),
            child: InkWell(
              onTap: () {
                HapticFeedback.selectionClick();
                setState(() => _filter = id);
                if (id != 'marked') {
                  _loadLibrary();
                }
              },
              borderRadius: BorderRadius.circular(18),
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 38),
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 180),
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                  decoration: BoxDecoration(
                    color: isSelected ? activeColor : theme.surfaceColor,
                    borderRadius: BorderRadius.circular(18),
                    border: Border.all(
                      color: isSelected
                          ? activeColor
                          : (isMarkedChip && totalHighlights > 0
                              ? Colors.amber.withOpacity(0.55)
                              : theme.borderColor.withOpacity(0.85)),
                      width: 1.0,
                    ),
                  ),
                  child: Text(
                    f['label']!,
                    style: TextStyle(
                      color: isSelected ? Colors.white : theme.textColor,
                      fontSize: 12,
                      fontWeight: isSelected ? FontWeight.bold : FontWeight.w500,
                    ),
                  ),
                ),
              ),
            ),
          );
        }).toList(),
      ),
    );
  }

  /// 태블릿 전용 실감형 양장본 책 카드 (책등 다중 음영 · 페이지 스택 · 진행률 바 · 마킹 퀵 버튼 · 책장 선반)
  Widget _buildTabletBookCard(Book book, ReaderThemeData theme) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final secondary = HyperAestheticTheme.getAmbientSecondary(theme);
    final hlCount = _highlightCounts[book.folderName] ?? 0;
    final progress = book.estimatedProgress;

    return Container(
      decoration: BoxDecoration(
        color: theme.surfaceColor,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(
          color: hlCount > 0 ? Colors.amber.withOpacity(0.6) : theme.borderColor.withOpacity(0.85),
          width: hlCount > 0 ? 1.4 : 1.1,
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withOpacity(theme.isDark ? 0.35 : 0.08),
            blurRadius: 14,
            offset: const Offset(0, 5),
          ),
        ],
      ),
      child: Material(
        color: Colors.transparent,
        borderRadius: BorderRadius.circular(18),
        child: InkWell(
          onTap: () => _openReader(book),
          onLongPress: () => _showBookActionSheet(book, theme),
          borderRadius: BorderRadius.circular(18),
          child: Padding(
            padding: const EdgeInsets.all(11),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                // 1. 입체 양장본 책 표지 (책등 + 우측 페이지 단면)
                Expanded(
                  child: Container(
                    width: double.infinity,
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                        colors: [
                          primary.withOpacity(0.92),
                          secondary.withOpacity(0.92),
                        ],
                      ),
                      borderRadius: const BorderRadius.only(
                        topLeft: Radius.circular(7),
                        bottomLeft: Radius.circular(7),
                        topRight: Radius.circular(14),
                        bottomRight: Radius.circular(14),
                      ),
                      border: Border(
                        top: BorderSide(color: Colors.white.withOpacity(0.28), width: 1),
                        left: BorderSide(color: Colors.white.withOpacity(0.22), width: 1),
                        right: BorderSide(color: Colors.white.withOpacity(0.82), width: 4),
                        bottom: BorderSide(color: Colors.white.withOpacity(0.6), width: 2),
                      ),
                      boxShadow: [
                        BoxShadow(
                          color: Colors.black.withOpacity(theme.isDark ? 0.45 : 0.16),
                          blurRadius: 10,
                          offset: const Offset(3, 5),
                        ),
                      ],
                    ),
                    child: Stack(
                      children: [
                        // 왼쪽 책등(Spine) 다중 음영 라인
                        Positioned(
                          left: 0,
                          top: 0,
                          bottom: 0,
                          width: 11,
                          child: Container(
                            decoration: BoxDecoration(
                              gradient: LinearGradient(
                                colors: [
                                  Colors.black.withOpacity(0.28),
                                  Colors.white.withOpacity(0.22),
                                  Colors.black.withOpacity(0.1),
                                ],
                              ),
                              borderRadius: const BorderRadius.horizontal(left: Radius.circular(6)),
                            ),
                          ),
                        ),
                        // 표지 중앙 타이포그래피
                        Padding(
                          padding: const EdgeInsets.fromLTRB(18, 22, 14, 18),
                          child: Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Icon(
                                Icons.auto_stories_rounded,
                                size: 34,
                                color: Colors.white.withOpacity(0.92),
                              ),
                              const SizedBox(height: 8),
                              Text(
                                book.folderName,
                                maxLines: 3,
                                overflow: TextOverflow.ellipsis,
                                textAlign: TextAlign.center,
                                style: const TextStyle(
                                  color: Colors.white,
                                  fontSize: 12.5,
                                  fontWeight: FontWeight.bold,
                                  height: 1.28,
                                  letterSpacing: -0.2,
                                  shadows: [
                                    Shadow(color: Colors.black45, blurRadius: 4, offset: Offset(0, 1)),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                        // 표지 하단 진행률 게이지 바
                        Positioned(
                          left: 12,
                          right: 6,
                          bottom: 6,
                          child: ClipRRect(
                            borderRadius: BorderRadius.circular(3),
                            child: LinearProgressIndicator(
                              value: progress,
                              minHeight: 3.5,
                              backgroundColor: Colors.black26,
                              valueColor: const AlwaysStoppedAnimation<Color>(Colors.white),
                            ),
                          ),
                        ),
                        // 검열 서재 분류 뱃지
                        if (book.isCensored)
                          Positioned(
                            bottom: 14,
                            left: 14,
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                              decoration: BoxDecoration(
                                color: Colors.red.shade800.withOpacity(0.92),
                                borderRadius: BorderRadius.circular(8),
                                border: Border.all(color: Colors.redAccent.shade100, width: 0.7),
                              ),
                              child: const Text(
                                '🛡️ 검열',
                                style: TextStyle(
                                  color: Colors.white,
                                  fontSize: 9.5,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                            ),
                          ),
                        if (book.newEpisodesCount > 0)
                          Positioned(
                            top: 8,
                            left: 14,
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                              decoration: BoxDecoration(
                                color: const Color(0xFF10B981),
                                borderRadius: BorderRadius.circular(8),
                              ),
                              child: Text(
                                'NEW +${book.newEpisodesCount}',
                                style: const TextStyle(
                                  color: Colors.white,
                                  fontSize: 9.5,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                            ),
                          ),
                        // 수정 대기 하이라이트 골드 뱃지 (탭 시 마킹 모아보기 시트 오픈)
                        if (hlCount > 0)
                          Positioned(
                            top: 6,
                            left: 14,
                            child: InkWell(
                              onTap: () => _showBookHighlightsSheet(book),
                              borderRadius: BorderRadius.circular(10),
                              child: Container(
                                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                                decoration: BoxDecoration(
                                  color: Colors.amber.shade800,
                                  borderRadius: BorderRadius.circular(10),
                                  boxShadow: [
                                    BoxShadow(
                                      color: Colors.black.withOpacity(0.4),
                                      blurRadius: 5,
                                      offset: const Offset(0, 2),
                                    ),
                                  ],
                                ),
                                child: Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    const Icon(Icons.edit_note_rounded, size: 13, color: Colors.white),
                                    const SizedBox(width: 3),
                                    Text(
                                      '$hlCount건 마킹',
                                      style: const TextStyle(
                                        color: Colors.white,
                                        fontSize: 10,
                                        fontWeight: FontWeight.bold,
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          ),
                        // 즐겨찾기 별 뱃지
                        Positioned(
                          top: 4,
                          right: 4,
                          child: InkWell(
                            onTap: () async {
                              HapticFeedback.selectionClick();
                              await LocalDbService.togglePinBook(book.folderName, book.isPinned);
                              _loadLibrary();
                            },
                            borderRadius: BorderRadius.circular(20),
                            child: Container(
                              width: 30,
                              height: 30,
                              alignment: Alignment.center,
                              decoration: BoxDecoration(
                                color: book.isPinned ? Colors.amber : Colors.black26,
                                shape: BoxShape.circle,
                              ),
                              child: Icon(
                                book.isPinned ? Icons.star_rounded : Icons.star_border_rounded,
                                size: 15,
                                color: book.isPinned ? Colors.black87 : Colors.white,
                              ),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 8),
                // 책장 선반 Ledge 하이라이트 바
                Container(
                  height: 3,
                  width: double.infinity,
                  margin: const EdgeInsets.only(bottom: 7),
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      colors: [
                        primary.withOpacity(0.35),
                        theme.borderColor.withOpacity(0.4),
                        Colors.transparent,
                      ],
                    ),
                    borderRadius: BorderRadius.circular(2),
                  ),
                ),
                // 소설 제목
                Text(
                  book.folderName,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    color: theme.textColor,
                    fontSize: 13.5,
                    fontWeight: FontWeight.bold,
                    letterSpacing: -0.3,
                  ),
                ),
                const SizedBox(height: 3),
                // 회차 정보 및 마킹 목록 퀵 버튼
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text(
                      '${book.totalChapters}화 · ${(progress * 100).toInt()}%',
                      style: TextStyle(color: theme.subTextColor, fontSize: 10.5, fontWeight: FontWeight.w500),
                    ),
                    if (hlCount > 0)
                      InkWell(
                        onTap: () => _showBookHighlightsSheet(book),
                        borderRadius: BorderRadius.circular(6),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                          child: Text(
                            '마킹 보기',
                            style: TextStyle(
                              color: Colors.amber.shade700,
                              fontSize: 10.5,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        ),
                      )
                    else if (book.isCompleted)
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1.5),
                        decoration: BoxDecoration(
                          color: const Color(0xFF10B981).withOpacity(0.16),
                          borderRadius: BorderRadius.circular(4),
                        ),
                        child: const Text(
                          '완결',
                          style: TextStyle(color: Color(0xFF10B981), fontSize: 9, fontWeight: FontWeight.bold),
                        ),
                      )
                    else if (book.lastReadChapterTitle != null)
                      Flexible(
                        child: Text(
                          book.lastReadChapterTitle!,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(color: primary, fontSize: 10, fontWeight: FontWeight.w500),
                        ),
                      ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  /// 태블릿 전용 와이드 1~2열 상세 리스트 슬리버
  Widget _buildTabletWideListSliver(ReaderThemeData theme, List<Book> books, double contentWidth) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final secondary = HyperAestheticTheme.getAmbientSecondary(theme);
    final listCols = contentWidth >= 820 ? 2 : 1;

    return SliverPadding(
      padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 10),
      sliver: SliverGrid(
        gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
          crossAxisCount: listCols,
          mainAxisExtent: 112,
          crossAxisSpacing: 14,
          mainAxisSpacing: 12,
        ),
        delegate: SliverChildBuilderDelegate(
          (context, index) {
            final book = books[index];
            final hlCount = _highlightCounts[book.folderName] ?? 0;
            final progress = book.estimatedProgress;

            return Container(
              decoration: BoxDecoration(
                color: theme.surfaceColor,
                borderRadius: BorderRadius.circular(18),
                border: Border.all(
                  color: hlCount > 0 ? Colors.amber.withOpacity(0.55) : theme.borderColor.withOpacity(0.85),
                  width: hlCount > 0 ? 1.3 : 1.0,
                ),
              ),
              child: Material(
                color: Colors.transparent,
                borderRadius: BorderRadius.circular(18),
                child: InkWell(
                  onTap: () => _openReader(book),
                  onLongPress: () => _showBookActionSheet(book, theme),
                  borderRadius: BorderRadius.circular(18),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                    child: Row(
                      children: [
                        Container(
                          width: 56,
                          height: 82,
                          decoration: BoxDecoration(
                            gradient: LinearGradient(
                              begin: Alignment.topLeft,
                              end: Alignment.bottomRight,
                              colors: [primary.withOpacity(0.9), secondary.withOpacity(0.9)],
                            ),
                            borderRadius: BorderRadius.circular(10),
                            border: Border(
                              right: BorderSide(color: Colors.white.withOpacity(0.75), width: 3),
                            ),
                          ),
                          child: const Center(
                            child: Icon(Icons.auto_stories_rounded, color: Colors.white, size: 22),
                          ),
                        ),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Row(
                                children: [
                                  if (book.isCensored) ...[
                                    Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                      margin: const EdgeInsets.only(right: 6),
                                      decoration: BoxDecoration(
                                        color: Colors.redAccent.withOpacity(0.16),
                                        borderRadius: BorderRadius.circular(6),
                                        border: Border.all(color: Colors.redAccent.withOpacity(0.45)),
                                      ),
                                      child: const Text(
                                        '🛡️ 검열',
                                        style: TextStyle(
                                          color: Colors.redAccent,
                                          fontSize: 9.5,
                                          fontWeight: FontWeight.bold,
                                        ),
                                      ),
                                    ),
                                  ],
                                  Expanded(
                                    child: Text(
                                      book.folderName,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: TextStyle(
                                        color: theme.textColor,
                                        fontSize: 14.5,
                                        fontWeight: FontWeight.bold,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 3),
                              Text(
                                book.lastReadChapterTitle != null
                                    ? '최근: ${book.lastReadChapterTitle} (총 ${book.totalChapters}화)'
                                    : '총 ${book.totalChapters}화',
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(color: theme.subTextColor, fontSize: 11.5),
                              ),
                              const SizedBox(height: 7),
                              Row(
                                children: [
                                  Expanded(
                                    child: ClipRRect(
                                      borderRadius: BorderRadius.circular(3),
                                      child: LinearProgressIndicator(
                                        value: progress,
                                        minHeight: 4,
                                        backgroundColor: theme.borderColor.withOpacity(0.4),
                                        valueColor: AlwaysStoppedAnimation<Color>(primary),
                                      ),
                                    ),
                                  ),
                                  const SizedBox(width: 8),
                                  Text(
                                    '${(progress * 100).toInt()}%',
                                    style: TextStyle(color: primary, fontSize: 10.5, fontWeight: FontWeight.bold),
                                  ),
                                ],
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(width: 10),
                        Column(
                          mainAxisAlignment: MainAxisAlignment.center,
                          crossAxisAlignment: CrossAxisAlignment.end,
                          children: [
                            if (hlCount > 0)
                              InkWell(
                                onTap: () => _showBookHighlightsSheet(book),
                                borderRadius: BorderRadius.circular(8),
                                child: Container(
                                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                                  decoration: BoxDecoration(
                                    color: Colors.amber.shade700,
                                    borderRadius: BorderRadius.circular(8),
                                  ),
                                  child: Text(
                                    '마킹 $hlCount건',
                                    style: const TextStyle(color: Colors.white, fontSize: 10.5, fontWeight: FontWeight.bold),
                                  ),
                                ),
                              ),
                            IconButton(
                              icon: Icon(
                                book.isPinned ? Icons.star_rounded : Icons.star_border_rounded,
                                color: book.isPinned ? Colors.amber : theme.subTextColor,
                                size: 20,
                              ),
                              constraints: const BoxConstraints(minWidth: 36, minHeight: 36),
                              padding: EdgeInsets.zero,
                              onPressed: () async {
                                HapticFeedback.selectionClick();
                                await LocalDbService.togglePinBook(book.folderName, book.isPinned);
                                _loadLibrary();
                              },
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            );
          },
          childCount: books.length,
        ),
      ),
    );
  }

  /// 스마트폰 전용 서재 뷰 (갤럭시 S24 울트라 등 세로형 컴팩트)
  Widget _buildPhoneLibraryView(ReaderThemeData theme) {
    return SafeArea(
      bottom: false,
      child: RefreshIndicator(
        onRefresh: () async {
          await _checkNetworkAndServer();
          await _loadLibrary();
          await NotificationService.fetchRecentNotifications();
        },
        color: HyperAestheticTheme.getAmbientPrimary(theme),
        child: CustomScrollView(
          physics: const BouncingScrollPhysics(),
          slivers: [
            // 1. 하이퍼 에스테틱 플로팅 글래스 헤더
            SliverToBoxAdapter(
              child: _buildHeaderHub(theme),
            ),

            // 2. 검색 & 뷰 모드 독
            SliverToBoxAdapter(
              child: _buildSearchAndModeDock(theme),
            ),

            // 2.5 실시간 번역 진행 배너 + 핸드오프 이어읽기 배너
            SliverToBoxAdapter(
              child: _buildLiveTranslationBanner(theme),
            ),
            SliverToBoxAdapter(
              child: _buildHandoffBanner(theme),
            ),

            // 3. Hero 앰비언트 쇼케이스 카드 (최근 읽던 소설)
            if (_recentBook != null && _searchQuery.isEmpty && _filter == 'all')
              SliverToBoxAdapter(
                child: _buildHeroContinueCard(theme, _recentBook!),
              ),

            // 4. 네온 글래스 필터 캡슐 바
            SliverToBoxAdapter(
              child: _buildFilterChips(theme),
            ),

            // 5. 책 목록 (그리드 vs 리스트)
            if (_isLoading)
              SliverFillRemaining(
                child: Center(
                  child: CircularProgressIndicator(
                    color: HyperAestheticTheme.getAmbientPrimary(theme),
                  ),
                ),
              )
            else if (_books.isEmpty)
              SliverFillRemaining(
                child: Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Icon(
                        _isCensoredTab ? Icons.shield_outlined : Icons.auto_stories_outlined,
                        size: 56,
                        color: theme.subTextColor.withOpacity(0.4),
                      ),
                      const SizedBox(height: 14),
                      Text(
                        _isCensoredTab ? '검열 서재로 분류된 소설이 없습니다.' : '표시할 소설이 없습니다.',
                        style: TextStyle(
                          color: theme.subTextColor,
                          fontSize: 15,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const SizedBox(height: 18),
                      HyperHapticPill(
                        theme: theme,
                        icon: const Icon(Icons.sync_rounded, color: Colors.white, size: 16),
                        label: '서버와 즉시 동기화',
                        isPrimary: true,
                        onTap: _triggerQuickSync,
                      ),
                    ],
                  ),
                ),
              )
            else if (_isGridView)
              _buildGridSliver(theme)
            else
              _buildListSliver(theme),

            // 플로팅 독 여백 확보
            const SliverPadding(
              padding: EdgeInsets.only(bottom: 100),
            ),
          ],
        ),
      ),
    );
  }

  /// ============================================================================
  /// 상단 헤더 허브 (Header Hub)
  /// ============================================================================
  Widget _buildHeaderHub(ReaderThemeData theme) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final secondary = HyperAestheticTheme.getAmbientSecondary(theme);

    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 12),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Expanded(
            child: Row(
              children: [
                // 정제된 엠블럼 아이콘
                Container(
                  width: 38,
                  height: 38,
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      colors: _isCensoredTab
                          ? [Colors.redAccent, Colors.deepOrangeAccent]
                          : [primary, secondary],
                    ),
                    borderRadius: BorderRadius.circular(12),
                    boxShadow: [
                      BoxShadow(
                        color: (_isCensoredTab ? Colors.redAccent : primary).withOpacity(0.25),
                        blurRadius: 8,
                        offset: const Offset(0, 2),
                      ),
                    ],
                  ),
                  child: Icon(
                    _isCensoredTab ? Icons.shield_rounded : Icons.local_library_rounded,
                    color: Colors.white,
                    size: 20,
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Flexible(
                            child: Text(
                              'LANOVEL',
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                color: theme.textColor,
                                fontSize: 19,
                                fontWeight: FontWeight.w900,
                                letterSpacing: -0.6,
                              ),
                            ),
                          ),
                          const SizedBox(width: 6),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                            decoration: BoxDecoration(
                              color: (_isCensoredTab ? Colors.redAccent : primary).withOpacity(0.14),
                              borderRadius: BorderRadius.circular(8),
                              border: Border.all(
                                color: (_isCensoredTab ? Colors.redAccent : primary).withOpacity(0.3),
                                width: 0.8,
                              ),
                            ),
                            child: Text(
                              '${_books.length}작품',
                              style: TextStyle(
                                color: _isCensoredTab ? Colors.redAccent : primary,
                                fontSize: 10,
                                fontWeight: FontWeight.bold,
                              ),
                            ),
                          ),
                        ],
                      ),
                      Text(
                        _isCensoredTab ? '🛡️ 검열 소설 별도 서재' : '독립 오프라인 전자책 서재',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          color: _isCensoredTab ? Colors.redAccent : theme.subTextColor,
                          fontSize: 11,
                          fontWeight: _isCensoredTab ? FontWeight.bold : FontWeight.w500,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),

          // 우측 컨트롤 그룹 (최소 안심 터치 타깃 & 좁은 폰 오버플로 방지)
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              IconButton(
                icon: Icon(Icons.tablet_mac_rounded, color: theme.subTextColor, size: 19),
                tooltip: 'UI 모드 전환 (폰/태블릿)',
                constraints: const BoxConstraints(minWidth: 32, minHeight: 38),
                padding: const EdgeInsets.all(4),
                onPressed: () => _showUiModeSwitchSheet(theme),
              ),
              IconButton(
                icon: Icon(Icons.settings_remote_rounded, color: primary, size: 20),
                tooltip: '번역 리모컨',
                constraints: const BoxConstraints(minWidth: 34, minHeight: 38),
                padding: const EdgeInsets.all(4),
                onPressed: () {
                  HapticFeedback.lightImpact();
                  Navigator.push(context, MaterialPageRoute(builder: (_) => const RemoteControlScreen()));
                },
              ),
              _buildNotificationBell(theme),
              const SizedBox(width: 2),
              _buildSyncStatusBadge(theme),
            ],
          ),
        ],
      ),
    );
  }

  /// ============================================================================
  /// 검색창 & 뷰 모드 토글 독 (Search & Mode Dock) 및 공용 컨트롤 헬퍼
  /// ============================================================================
  Widget _buildSearchInputField(ReaderThemeData theme) {
    return Container(
      height: 44,
      decoration: BoxDecoration(
        color: theme.surfaceColor,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(
          color: theme.borderColor.withOpacity(0.85),
          width: 1.0,
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withOpacity(theme.isDark ? 0.22 : 0.03),
            blurRadius: 8,
            offset: const Offset(0, 2),
          ),
        ],
      ),
      padding: const EdgeInsets.symmetric(horizontal: 12),
      child: TextField(
        controller: _searchController,
        style: TextStyle(color: theme.textColor, fontSize: 13, fontWeight: FontWeight.w500),
        decoration: InputDecoration(
          hintText: '장서 내 제목 또는 작가 검색...',
          hintStyle: TextStyle(
            color: theme.subTextColor.withOpacity(0.65),
            fontSize: 13,
          ),
          prefixIcon: Icon(Icons.search_rounded, size: 18, color: theme.subTextColor),
          prefixIconConstraints: const BoxConstraints(minWidth: 32, minHeight: 32),
          suffixIcon: _searchQuery.isNotEmpty
              ? IconButton(
                  icon: const Icon(Icons.clear_rounded, size: 16),
                  constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
                  onPressed: () {
                    _searchController.clear();
                    setState(() => _searchQuery = '');
                    _loadLibrary();
                  },
                )
              : null,
          border: InputBorder.none,
          contentPadding: const EdgeInsets.symmetric(vertical: 12),
        ),
        onChanged: (val) {
          setState(() => _searchQuery = val);
          _searchDebounce?.cancel();
          _searchDebounce = Timer(const Duration(milliseconds: 250), () {
            if (mounted) _loadLibrary();
          });
        },
      ),
    );
  }

  Widget _buildSortPopupButton(ReaderThemeData theme) {
    return Theme(
      data: Theme.of(context).copyWith(cardColor: theme.surfaceColor),
      child: PopupMenuButton<String>(
        tooltip: '정렬 기준',
        initialValue: _sort,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(14),
          side: BorderSide(color: theme.borderColor.withOpacity(0.85)),
        ),
        color: theme.surfaceColor,
        onSelected: (val) {
          HapticFeedback.selectionClick();
          setState(() => _sort = val);
          _loadLibrary();
        },
        child: Container(
          width: 44,
          height: 44,
          decoration: BoxDecoration(
            color: theme.surfaceColor,
            borderRadius: BorderRadius.circular(14),
            border: Border.all(
              color: theme.borderColor.withOpacity(0.85),
              width: 1.0,
            ),
            boxShadow: [
              BoxShadow(
                color: Colors.black.withOpacity(theme.isDark ? 0.22 : 0.03),
                blurRadius: 8,
                offset: const Offset(0, 2),
              ),
            ],
          ),
          child: Icon(
            Icons.sort_rounded,
            color: _sort != 'recent' ? HyperAestheticTheme.getAmbientPrimary(theme) : theme.textColor,
            size: 20,
          ),
        ),
        itemBuilder: (ctx) => [
          PopupMenuItem(
            value: 'recent',
            child: Row(
              children: [
                Icon(Icons.history_rounded, size: 18, color: _sort == 'recent' ? HyperAestheticTheme.getAmbientPrimary(theme) : theme.subTextColor),
                const SizedBox(width: 10),
                Text('최근 읽은 순', style: TextStyle(color: _sort == 'recent' ? HyperAestheticTheme.getAmbientPrimary(theme) : theme.textColor, fontWeight: _sort == 'recent' ? FontWeight.bold : FontWeight.normal, fontSize: 13)),
              ],
            ),
          ),
          PopupMenuItem(
            value: 'name',
            child: Row(
              children: [
                Icon(Icons.sort_by_alpha_rounded, size: 18, color: _sort == 'name' ? HyperAestheticTheme.getAmbientPrimary(theme) : theme.subTextColor),
                const SizedBox(width: 10),
                Text('가나다 이름순', style: TextStyle(color: _sort == 'name' ? HyperAestheticTheme.getAmbientPrimary(theme) : theme.textColor, fontWeight: _sort == 'name' ? FontWeight.bold : FontWeight.normal, fontSize: 13)),
              ],
            ),
          ),
          PopupMenuItem(
            value: 'chapters',
            child: Row(
              children: [
                Icon(Icons.format_list_numbered_rounded, size: 18, color: _sort == 'chapters' ? HyperAestheticTheme.getAmbientPrimary(theme) : theme.subTextColor),
                const SizedBox(width: 10),
                Text('회차 많은 순', style: TextStyle(color: _sort == 'chapters' ? HyperAestheticTheme.getAmbientPrimary(theme) : theme.textColor, fontWeight: _sort == 'chapters' ? FontWeight.bold : FontWeight.normal, fontSize: 13)),
              ],
            ),
          ),
          PopupMenuItem(
            value: 'pinned',
            child: Row(
              children: [
                Icon(Icons.star_rounded, size: 18, color: _sort == 'pinned' ? Colors.amber : theme.subTextColor),
                const SizedBox(width: 10),
                Text('즐겨찾기 우선', style: TextStyle(color: _sort == 'pinned' ? Colors.amber : theme.textColor, fontWeight: _sort == 'pinned' ? FontWeight.bold : FontWeight.normal, fontSize: 13)),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildViewModeToggleButton(ReaderThemeData theme) {
    return InkWell(
      onTap: () async {
        HapticFeedback.selectionClick();
        final next = !_isGridView;
        await PreferencesService.setLibraryViewMode(next ? 'grid' : 'list');
        setState(() => _isGridView = next);
      },
      borderRadius: BorderRadius.circular(14),
      child: Container(
        width: 44,
        height: 44,
        decoration: BoxDecoration(
          color: theme.surfaceColor,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(
            color: theme.borderColor.withOpacity(0.85),
            width: 1.0,
          ),
          boxShadow: [
            BoxShadow(
              color: Colors.black.withOpacity(theme.isDark ? 0.22 : 0.03),
              blurRadius: 8,
              offset: const Offset(0, 2),
            ),
          ],
        ),
        child: Icon(
          _isGridView ? Icons.view_list_rounded : Icons.grid_view_rounded,
          color: theme.textColor,
          size: 20,
        ),
      ),
    );
  }

  Widget _buildSearchAndModeDock(ReaderThemeData theme) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 4),
      child: Row(
        children: [
          Expanded(child: _buildSearchInputField(theme)),
          const SizedBox(width: 8),
          _buildSortPopupButton(theme),
          const SizedBox(width: 8),
          _buildViewModeToggleButton(theme),
        ],
      ),
    );
  }

  /// ============================================================================
  /// Hero 이어보기 쇼케이스 카드 (Hero Showcase Card)
  /// ============================================================================
  Widget _buildHeroContinueCard(ReaderThemeData theme, Book book) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final secondary = HyperAestheticTheme.getAmbientSecondary(theme);

    final progress = book.estimatedProgress;

    return Container(
      margin: const EdgeInsets.fromLTRB(20, 10, 20, 14),
      decoration: BoxDecoration(
        color: theme.surfaceColor,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(
          color: theme.borderColor.withOpacity(0.9),
          width: 1.0,
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withOpacity(theme.isDark ? 0.25 : 0.04),
            blurRadius: 10,
            offset: const Offset(0, 3),
          ),
        ],
      ),
      child: Material(
        color: Colors.transparent,
        borderRadius: BorderRadius.circular(20),
        child: InkWell(
          onTap: () => _openReader(book),
          borderRadius: BorderRadius.circular(20),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    // 북 자켓 프리뷰 (2:3 비율 미니어처)
                    Container(
                      width: 52,
                      height: 72,
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          begin: Alignment.topLeft,
                          end: Alignment.bottomRight,
                          colors: [
                            primary.withOpacity(0.9),
                            secondary.withOpacity(0.9),
                          ],
                        ),
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(
                          color: Colors.white.withOpacity(0.2),
                          width: 1.0,
                        ),
                        boxShadow: [
                          BoxShadow(
                            color: Colors.black.withOpacity(theme.isDark ? 0.35 : 0.12),
                            blurRadius: 8,
                            offset: const Offset(0, 3),
                          ),
                        ],
                      ),
                      child: Stack(
                        children: [
                          // 책 등표지(Spine) 제본 라인
                          Positioned(
                            left: 0,
                            top: 0,
                            bottom: 0,
                            width: 5,
                            child: Container(
                              decoration: BoxDecoration(
                                color: Colors.white.withOpacity(0.25),
                                borderRadius: const BorderRadius.horizontal(left: Radius.circular(9)),
                              ),
                            ),
                          ),
                          // 상단 림라이트
                          Positioned(
                            top: 0,
                            left: 0,
                            right: 0,
                            height: 1.5,
                            child: Container(
                              decoration: BoxDecoration(
                                gradient: LinearGradient(
                                  colors: [Colors.white.withOpacity(0.4), Colors.transparent],
                                ),
                              ),
                            ),
                          ),
                          const Center(
                            child: Icon(Icons.auto_stories_rounded, color: Colors.white, size: 24),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                                decoration: BoxDecoration(
                                  color: (book.isCensored ? Colors.redAccent : primary).withOpacity(0.14),
                                  borderRadius: BorderRadius.circular(6),
                                  border: Border.all(
                                    color: (book.isCensored ? Colors.redAccent : primary).withOpacity(0.3),
                                    width: 0.8,
                                  ),
                                ),
                                child: Text(
                                  book.isCensored ? '🛡️ 검열 서재' : '계속 읽기',
                                  style: TextStyle(
                                    color: book.isCensored ? Colors.redAccent : primary,
                                    fontSize: 10,
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                              ),
                              const SizedBox(width: 8),
                              Text(
                                '${book.totalChapters}화 수록',
                                style: TextStyle(color: theme.subTextColor, fontSize: 11, fontWeight: FontWeight.w500),
                              ),
                            ],
                          ),
                          const SizedBox(height: 5),
                          Text(
                            book.folderName,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              color: theme.textColor,
                              fontSize: 15,
                              fontWeight: FontWeight.bold,
                              letterSpacing: -0.3,
                            ),
                          ),
                          const SizedBox(height: 3),
                          Text(
                            book.lastReadChapterTitle ?? '첫 회차',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              color: theme.subTextColor,
                              fontSize: 12,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(width: 8),
                    // 정제된 프로그레스 링
                    HyperProgressRing(
                      progress: progress,
                      size: 44,
                      theme: theme,
                      centerWidget: Text(
                        '${(progress * 100).toInt()}%',
                        style: TextStyle(
                          color: primary,
                          fontSize: 10,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                SizedBox(
                  width: double.infinity,
                  child: HyperHapticPill(
                    theme: theme,
                    icon: const Icon(Icons.play_arrow_rounded, color: Colors.white, size: 18),
                    label: '이어서 읽기',
                    isPrimary: true,
                    height: 42,
                    onTap: () => _openReader(book),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  /// ============================================================================
  /// 정제된 필터 캡슐 바 (Filter Chips)
  /// ============================================================================
  Widget _buildFilterChips(ReaderThemeData theme) {
    final filters = [
      {'id': 'all', 'label': '전체'},
      {'id': 'pinned', 'label': '⭐ 즐겨찾기'},
      {'id': 'reading', 'label': '📖 읽는 중'},
      {'id': 'unread', 'label': '미독'},
      {'id': 'completed', 'label': '완독'},
      {'id': 'hidden', 'label': '보관함'},
    ];

    final primary = HyperAestheticTheme.getAmbientPrimary(theme);

    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      physics: const BouncingScrollPhysics(),
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
      child: Row(
        children: filters.map((f) {
          final id = f['id']!;
          final isSelected = (_filter == id);

          return Padding(
            padding: const EdgeInsets.only(right: 8),
            child: InkWell(
              onTap: () {
                HapticFeedback.selectionClick();
                setState(() => _filter = id);
                _loadLibrary();
              },
              borderRadius: BorderRadius.circular(18),
              child: ConstrainedBox(
                constraints: const BoxConstraints(minHeight: 38),
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 180),
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                  decoration: BoxDecoration(
                    color: isSelected ? primary : theme.surfaceColor,
                    borderRadius: BorderRadius.circular(18),
                    border: Border.all(
                      color: isSelected ? primary : theme.borderColor.withOpacity(0.85),
                      width: 1.0,
                    ),
                    boxShadow: [
                      if (isSelected)
                        BoxShadow(
                          color: primary.withOpacity(0.28),
                          blurRadius: 8,
                          offset: const Offset(0, 2),
                        )
                      else
                        BoxShadow(
                          color: Colors.black.withOpacity(theme.isDark ? 0.2 : 0.02),
                          blurRadius: 4,
                          offset: const Offset(0, 1),
                        ),
                    ],
                  ),
                  child: Text(
                    f['label']!,
                    style: TextStyle(
                      color: isSelected ? Colors.white : theme.textColor,
                      fontSize: 12,
                      fontWeight: isSelected ? FontWeight.bold : FontWeight.w500,
                    ),
                  ),
                ),
              ),
            ),
          );
        }).toList(),
      ),
    );
  }

  /// ============================================================================
  /// 모던 북 자켓 그리드 슬리버 (Modern Book Jacket Grid)
  /// ============================================================================
  Widget _buildGridSliver(ReaderThemeData theme) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final secondary = HyperAestheticTheme.getAmbientSecondary(theme);

    return SliverPadding(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
      sliver: SliverGrid(
        gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
          crossAxisCount: 2,
          childAspectRatio: 0.68,
          crossAxisSpacing: 14,
          mainAxisSpacing: 14,
        ),
        delegate: SliverChildBuilderDelegate(
          (context, index) {
            final book = _books[index];
            return Container(
              decoration: BoxDecoration(
                color: theme.surfaceColor,
                borderRadius: BorderRadius.circular(16),
                border: Border.all(
                  color: theme.borderColor.withOpacity(0.85),
                  width: 1.0,
                ),
                boxShadow: [
                  BoxShadow(
                    color: Colors.black.withOpacity(theme.isDark ? 0.25 : 0.04),
                    blurRadius: 10,
                    offset: const Offset(0, 3),
                  ),
                ],
              ),
              child: Material(
                color: Colors.transparent,
                borderRadius: BorderRadius.circular(16),
                child: InkWell(
                  onTap: () => _openReader(book),
                  onLongPress: () => _showBookActionSheet(book, theme),
                  borderRadius: BorderRadius.circular(16),
                  child: Padding(
                    padding: const EdgeInsets.all(10),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        // 상단 모던 북 자켓 커버 (2:3 비율)
                        Expanded(
                          child: Container(
                            width: double.infinity,
                            decoration: BoxDecoration(
                              gradient: LinearGradient(
                                begin: Alignment.topLeft,
                                end: Alignment.bottomRight,
                                colors: [
                                  primary.withOpacity(0.85),
                                  secondary.withOpacity(0.85),
                                ],
                              ),
                              borderRadius: BorderRadius.circular(12),
                              border: Border.all(
                                color: Colors.white.withOpacity(0.2),
                                width: 1.0,
                              ),
                              boxShadow: [
                                BoxShadow(
                                  color: Colors.black.withOpacity(theme.isDark ? 0.35 : 0.1),
                                  blurRadius: 8,
                                  offset: const Offset(0, 3),
                                ),
                              ],
                            ),
                            child: Stack(
                              children: [
                                // 왼쪽 등표지(Spine) 제본 라인
                                Positioned(
                                  left: 0,
                                  top: 0,
                                  bottom: 0,
                                  width: 6,
                                  child: Container(
                                    decoration: BoxDecoration(
                                      color: Colors.white.withOpacity(0.25),
                                      borderRadius: const BorderRadius.horizontal(left: Radius.circular(11)),
                                    ),
                                  ),
                                ),
                                // 상단 루미너리 림라이트
                                Positioned(
                                  top: 0,
                                  left: 0,
                                  right: 0,
                                  height: 1.5,
                                  child: Container(
                                    decoration: BoxDecoration(
                                      gradient: LinearGradient(
                                        colors: [Colors.white.withOpacity(0.35), Colors.transparent],
                                      ),
                                    ),
                                  ),
                                ),
                                Center(
                                  child: Icon(
                                    Icons.auto_stories_rounded,
                                    size: 34,
                                    color: Colors.white.withOpacity(0.9),
                                  ),
                                ),
                                if (book.isCensored)
                                  Positioned(
                                    top: 6,
                                    left: 10,
                                    child: Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                      decoration: BoxDecoration(
                                        color: Colors.red.shade800.withOpacity(0.92),
                                        borderRadius: BorderRadius.circular(8),
                                        border: Border.all(color: Colors.redAccent.shade100, width: 0.7),
                                      ),
                                      child: const Text(
                                        '🛡️ 검열',
                                        style: TextStyle(
                                          color: Colors.white,
                                          fontSize: 9,
                                          fontWeight: FontWeight.bold,
                                        ),
                                      ),
                                    ),
                                  ),
                                if (book.newEpisodesCount > 0)
                                  Positioned(
                                    bottom: 10,
                                    left: 10,
                                    child: Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                      decoration: BoxDecoration(
                                        color: const Color(0xFF10B981),
                                        borderRadius: BorderRadius.circular(8),
                                      ),
                                      child: Text(
                                        'NEW +${book.newEpisodesCount}',
                                        style: const TextStyle(
                                          color: Colors.white,
                                          fontSize: 9,
                                          fontWeight: FontWeight.bold,
                                        ),
                                      ),
                                    ),
                                  ),
                                // 즐겨찾기 별 뱃지 (안전한 터치 타깃)
                                Positioned(
                                  top: 4,
                                  right: 4,
                                  child: InkWell(
                                    onTap: () async {
                                      HapticFeedback.selectionClick();
                                      await LocalDbService.togglePinBook(book.folderName, book.isPinned);
                                      _loadLibrary();
                                    },
                                    borderRadius: BorderRadius.circular(20),
                                    child: Container(
                                      width: 32,
                                      height: 32,
                                      alignment: Alignment.center,
                                      decoration: BoxDecoration(
                                        color: book.isPinned ? Colors.amber : Colors.black26,
                                        shape: BoxShape.circle,
                                      ),
                                      child: Icon(
                                        book.isPinned ? Icons.star_rounded : Icons.star_border_rounded,
                                        size: 16,
                                        color: book.isPinned ? Colors.black87 : Colors.white,
                                      ),
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                        const SizedBox(height: 8),
                        Text(
                          book.folderName,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                            color: theme.textColor,
                            fontSize: 13,
                            fontWeight: FontWeight.bold,
                            letterSpacing: -0.3,
                          ),
                        ),
                        const SizedBox(height: 3),
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Text(
                              '총 ${book.totalChapters}화',
                              style: TextStyle(color: theme.subTextColor, fontSize: 11, fontWeight: FontWeight.w500),
                            ),
                            if (book.isCompleted)
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1.5),
                                decoration: BoxDecoration(
                                  color: const Color(0xFF10B981).withOpacity(0.16),
                                  borderRadius: BorderRadius.circular(4),
                                ),
                                child: const Text(
                                  '완결',
                                  style: TextStyle(color: Color(0xFF10B981), fontSize: 9, fontWeight: FontWeight.bold),
                                ),
                              ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            );
          },
          childCount: _books.length,
        ),
      ),
    );
  }

  /// ============================================================================
  /// 리스트형 책 슬리버 (Clean Surface Book List)
  /// ============================================================================
  Widget _buildListSliver(ReaderThemeData theme) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);
    final secondary = HyperAestheticTheme.getAmbientSecondary(theme);

    return SliverPadding(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
      sliver: SliverList(
        delegate: SliverChildBuilderDelegate(
          (context, index) {
            final book = _books[index];
            return Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Container(
                decoration: BoxDecoration(
                  color: theme.surfaceColor,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(
                    color: theme.borderColor.withOpacity(0.85),
                    width: 1.0,
                  ),
                  boxShadow: [
                    BoxShadow(
                      color: Colors.black.withOpacity(theme.isDark ? 0.22 : 0.03),
                      blurRadius: 8,
                      offset: const Offset(0, 2),
                    ),
                  ],
                ),
                child: Material(
                  color: Colors.transparent,
                  borderRadius: BorderRadius.circular(16),
                  child: InkWell(
                    onTap: () => _openReader(book),
                    onLongPress: () => _showBookActionSheet(book, theme),
                    borderRadius: BorderRadius.circular(16),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                      child: Row(
                        children: [
                          Container(
                            width: 44,
                            height: 56,
                            decoration: BoxDecoration(
                              gradient: LinearGradient(
                                begin: Alignment.topLeft,
                                end: Alignment.bottomRight,
                                colors: [primary.withOpacity(0.85), secondary.withOpacity(0.85)],
                              ),
                              borderRadius: BorderRadius.circular(8),
                              border: Border.all(color: Colors.white.withOpacity(0.2), width: 1.0),
                            ),
                            child: Stack(
                              children: [
                                Positioned(
                                  left: 0,
                                  top: 0,
                                  bottom: 0,
                                  width: 4,
                                  child: Container(
                                    decoration: BoxDecoration(
                                      color: Colors.white.withOpacity(0.25),
                                      borderRadius: const BorderRadius.horizontal(left: Radius.circular(7)),
                                    ),
                                  ),
                                ),
                                const Center(
                                  child: Icon(Icons.book_rounded, color: Colors.white, size: 20),
                                ),
                              ],
                            ),
                          ),
                          const SizedBox(width: 14),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    if (book.isPinned) ...[
                                      const Icon(Icons.star_rounded, color: Colors.amber, size: 16),
                                      const SizedBox(width: 4),
                                    ],
                                    if (book.isCensored) ...[
                                      Container(
                                        padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1.5),
                                        margin: const EdgeInsets.only(right: 5),
                                        decoration: BoxDecoration(
                                          color: Colors.redAccent.withOpacity(0.16),
                                          borderRadius: BorderRadius.circular(6),
                                          border: Border.all(color: Colors.redAccent.withOpacity(0.4)),
                                        ),
                                        child: const Text(
                                          '🛡️ 검열',
                                          style: TextStyle(
                                            color: Colors.redAccent,
                                            fontSize: 9,
                                            fontWeight: FontWeight.bold,
                                          ),
                                        ),
                                      ),
                                    ],
                                    Expanded(
                                      child: Text(
                                        book.folderName,
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                        style: TextStyle(
                                          color: theme.textColor,
                                          fontWeight: FontWeight.bold,
                                          fontSize: 14,
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 3),
                                Text(
                                  book.lastReadChapterTitle != null
                                      ? '읽던 곳: ${book.lastReadChapterTitle}'
                                      : '총 ${book.totalChapters}화',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(color: theme.subTextColor, fontSize: 11),
                                ),
                              ],
                            ),
                          ),
                          IconButton(
                            icon: Icon(
                              book.isPinned ? Icons.star_rounded : Icons.star_border_rounded,
                              color: book.isPinned ? Colors.amber : theme.subTextColor,
                            ),
                            constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
                            onPressed: () async {
                              HapticFeedback.selectionClick();
                              await LocalDbService.togglePinBook(book.folderName, book.isPinned);
                              _loadLibrary();
                            },
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            );
          },
          childCount: _books.length,
        ),
      ),
    );
  }

  /// ============================================================================
  /// PC ↔ 모바일 이어읽기 핸드오프 배너
  /// ============================================================================
  Widget _buildHandoffBanner(ReaderThemeData theme) {
    return ValueListenableBuilder<ReadingHandoff?>(
      valueListenable: RemoteControlService.activeHandoff,
      builder: (context, handoff, _) {
        if (handoff == null || handoff.bookName.isEmpty) {
          return const SizedBox.shrink();
        }
        final primary = HyperAestheticTheme.getAmbientPrimary(theme);
        final pidLabel = handoff.pid.isNotEmpty ? ' · ${handoff.pid}' : '';
        return Padding(
          padding: const EdgeInsets.fromLTRB(20, 4, 20, 6),
          child: Material(
            color: primary.withOpacity(0.12),
            borderRadius: BorderRadius.circular(14),
            child: InkWell(
              borderRadius: BorderRadius.circular(14),
              onTap: () {
                final targetBook = handoff.bookName;
                final targetChap = handoff.chapterTitle.isNotEmpty ? handoff.chapterTitle : null;
                final targetPid = handoff.pid.isNotEmpty ? handoff.pid : null;
                RemoteControlService.dismissHandoff();
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (_) => ReaderScreen(
                      bookName: targetBook,
                      initialChapterTitle: targetChap,
                      initialPid: targetPid,
                    ),
                  ),
                );
              },
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: primary.withOpacity(0.35)),
                ),
                child: Row(
                  children: [
                    Icon(Icons.devices_rounded, color: primary, size: 20),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            '${handoff.deviceName}에서 이어읽기 도착',
                            style: TextStyle(color: primary, fontSize: 11, fontWeight: FontWeight.bold),
                          ),
                          Text(
                            '${handoff.bookName}${handoff.chapterTitle.isNotEmpty ? " · ${handoff.chapterTitle}" : ""}$pidLabel',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(color: theme.textColor, fontSize: 12.5, fontWeight: FontWeight.w600),
                          ),
                        ],
                      ),
                    ),
                    IconButton(
                      icon: Icon(Icons.close_rounded, color: theme.subTextColor, size: 18),
                      constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                      padding: EdgeInsets.zero,
                      onPressed: RemoteControlService.dismissHandoff,
                    ),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }

  /// ============================================================================
  /// 실시간 번역 배너
  /// ============================================================================
  Widget _buildLiveTranslationBanner(ReaderThemeData theme) {
    return ValueListenableBuilder<DashboardStatusData?>(
      valueListenable: StatusDashboardService.currentStatus,
      builder: (context, status, _) {
        if (status == null || !status.isActive) return const SizedBox.shrink();

        final bookName = status.bookTitle ?? '번역 진행 중';
        final epName = status.currentEpisodeTitle ?? '';
        final progress = (status.percentage / 100.0).clamp(0.0, 1.0);
        final primary = HyperAestheticTheme.getAmbientPrimary(theme);

        return Material(
          color: Colors.transparent,
          child: InkWell(
            onTap: () {
              HapticFeedback.lightImpact();
              Navigator.push(
                context,
                MaterialPageRoute(builder: (_) => const RemoteControlScreen()),
              );
            },
            borderRadius: BorderRadius.circular(16),
            child: HyperGlassCard(
              theme: theme,
              margin: const EdgeInsets.fromLTRB(20, 6, 20, 10),
              borderRadius: 16,
              blur: 0,
              opacity: 1.0,
              glow: false,
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 8,
                        height: 8,
                        decoration: const BoxDecoration(
                          color: Color(0xFF10B981),
                          shape: BoxShape.circle,
                        ),
                      ),
                      const SizedBox(width: 8),
                      Text(
                        'PC 서버 실시간 번역 중',
                        style: TextStyle(
                          color: primary,
                          fontSize: 12,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      const SizedBox(width: 4),
                      Icon(Icons.open_in_new_rounded, size: 13, color: primary),
                  const Spacer(),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                    decoration: BoxDecoration(
                      color: const Color(0xFF10B981).withOpacity(0.15),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(
                      'API 쿼터 ${status.quotaPercentage.toStringAsFixed(1)}%',
                      style: const TextStyle(
                        color: Color(0xFF10B981),
                        fontSize: 11,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                '$bookName • $epName',
                style: TextStyle(
                  color: theme.textColor,
                  fontSize: 13,
                  fontWeight: FontWeight.bold,
                ),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
              const SizedBox(height: 8),
              ClipRRect(
                borderRadius: BorderRadius.circular(4),
                child: LinearProgressIndicator(
                  value: progress,
                  minHeight: 4,
                  backgroundColor: theme.borderColor.withOpacity(0.4),
                  valueColor: AlwaysStoppedAnimation<Color>(primary),
                ),
              ),
              const SizedBox(height: 6),
              Text(
                status.statusText,
                style: TextStyle(color: theme.subTextColor, fontSize: 11),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ],
          ),
        ),
      ),
    );
  },
    );
  }

  // 알림 센터 벨 (44dp 안심 터치 타깃)
  Widget _buildNotificationBell(ReaderThemeData theme) {
    return ValueListenableBuilder<int>(
      valueListenable: NotificationService.unreadCount,
      builder: (context, unread, _) {
        return InkWell(
          onTap: () {
            HapticFeedback.lightImpact();
            showModalBottomSheet(
              context: context,
              backgroundColor: Colors.transparent,
              isScrollControlled: true,
              builder: (_) => NotificationCenterSheet(
                theme: theme,
                onNotificationOpened: () => _loadLibrary(),
              ),
            );
          },
          borderRadius: BorderRadius.circular(20),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
            child: Center(
              child: Stack(
                clipBehavior: Clip.none,
                children: [
                  Icon(
                    unread > 0 ? Icons.notifications_active_rounded : Icons.notifications_none_rounded,
                    color: unread > 0 ? HyperAestheticTheme.getAmbientPrimary(theme) : theme.textColor,
                    size: 21,
                  ),
                  if (unread > 0)
                    Positioned(
                      top: -2,
                      right: -2,
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                        decoration: const BoxDecoration(
                          color: Colors.redAccent,
                          shape: BoxShape.circle,
                        ),
                        constraints: const BoxConstraints(minWidth: 14, minHeight: 14),
                        child: Text(
                          unread > 9 ? '9+' : '$unread',
                          textAlign: TextAlign.center,
                          style: const TextStyle(
                            color: Colors.white,
                            fontSize: 9,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  // 동기화 상태 뱃지
  Widget _buildSyncStatusBadge(ReaderThemeData theme) {
    final primary = HyperAestheticTheme.getAmbientPrimary(theme);

    if (_isSyncing) {
      return Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
        decoration: BoxDecoration(
          color: primary.withOpacity(0.18),
          borderRadius: BorderRadius.circular(16),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            SizedBox(
              width: 12,
              height: 12,
              child: CircularProgressIndicator(strokeWidth: 2, color: primary),
            ),
            const SizedBox(width: 6),
            Text('동기화 중', style: TextStyle(color: primary, fontSize: 11, fontWeight: FontWeight.bold)),
          ],
        ),
      );
    }

    if (_isTrustedWifi && _isServerOnline) {
      return ValueListenableBuilder<int>(
        valueListenable: SyncService.unpushedCountNotifier,
        builder: (_, unpushed, __) {
          final hasUnpushed = unpushed > 0;
          return GestureDetector(
            onTap: _triggerQuickSync,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
              decoration: BoxDecoration(
                color: (hasUnpushed ? Colors.amber : const Color(0xFF10B981)).withOpacity(0.14),
                borderRadius: BorderRadius.circular(16),
                border: Border.all(
                  color: (hasUnpushed ? Colors.amber : const Color(0xFF10B981)).withOpacity(0.4),
                ),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    hasUnpushed ? Icons.cloud_upload_rounded : Icons.sync_rounded,
                    color: hasUnpushed ? Colors.amber : const Color(0xFF10B981),
                    size: 14,
                  ),
                  const SizedBox(width: 4),
                  Text(
                    hasUnpushed ? '업로드 $unpushed건' : '동기화',
                    style: TextStyle(
                      color: hasUnpushed ? Colors.amber : const Color(0xFF10B981),
                      fontSize: 11,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ],
              ),
            ),
          );
        },
      );
    }

    return ValueListenableBuilder<int>(
      valueListenable: SyncService.unpushedCountNotifier,
      builder: (_, unpushed, __) {
        final hasUnpushed = unpushed > 0;
        return GestureDetector(
          onTap: _triggerQuickSync,
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
            decoration: BoxDecoration(
              color: hasUnpushed ? Colors.amber.withOpacity(0.12) : theme.surfaceColor,
              borderRadius: BorderRadius.circular(16),
              border: Border.all(
                color: hasUnpushed ? Colors.amber.withOpacity(0.45) : theme.borderColor,
              ),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(
                  Icons.cloud_off_rounded,
                  color: hasUnpushed ? Colors.amber : theme.subTextColor,
                  size: 13,
                ),
                const SizedBox(width: 4),
                Text(
                  hasUnpushed ? '오프라인 · 대기 $unpushed건' : '오프라인',
                  style: TextStyle(
                    color: hasUnpushed ? Colors.amber : theme.subTextColor,
                    fontSize: 11,
                    fontWeight: hasUnpushed ? FontWeight.bold : FontWeight.normal,
                  ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}
