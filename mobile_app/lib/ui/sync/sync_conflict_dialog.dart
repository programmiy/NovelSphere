import 'package:flutter/material.dart';
import '../../services/sync_service.dart';
import '../../services/text_diff_helper.dart';
import '../themes/reader_themes.dart';

/// PC와 모바일에서 동일 문단을 동시에 수정해 충돌이 발생했을 때 3-Way Diff로 해결하는 다이얼로그.
class SyncConflictDialog extends StatefulWidget {
  final List<SyncConflict> conflicts;
  final ReaderThemeData theme;
  final VoidCallback? onResolvedAll;

  const SyncConflictDialog({
    super.key,
    required this.conflicts,
    required this.theme,
    this.onResolvedAll,
  });

  static Future<void> show(
    BuildContext context,
    List<SyncConflict> conflicts,
    ReaderThemeData theme, {
    VoidCallback? onResolvedAll,
  }) async {
    if (conflicts.isEmpty) return;
    await showDialog(
      context: context,
      barrierDismissible: false,
      builder: (_) => SyncConflictDialog(
        conflicts: conflicts,
        theme: theme,
        onResolvedAll: onResolvedAll,
      ),
    );
  }

  @override
  State<SyncConflictDialog> createState() => _SyncConflictDialogState();
}

class _SyncConflictDialogState extends State<SyncConflictDialog> {
  late List<SyncConflict> _remaining;
  bool _isSaving = false;
  bool _isCustomEditing = false;
  final TextEditingController _customController = TextEditingController();

  @override
  void initState() {
    super.initState();
    _remaining = List<SyncConflict>.from(widget.conflicts);
    _syncController();
  }

  @override
  void dispose() {
    _customController.dispose();
    super.dispose();
  }

  void _syncController() {
    if (_remaining.isNotEmpty) {
      _customController.text = _remaining.first.mobileText;
      _isCustomEditing = false;
    }
  }

  Future<void> _resolveCurrent(String resolution) async {
    if (_remaining.isEmpty || _isSaving) return;
    setState(() => _isSaving = true);
    final current = _remaining.first;
    final ok = await SyncService.resolveSyncConflict(
      conflict: current,
      resolution: resolution,
      customText: resolution == 'custom' ? _customController.text.trim() : null,
    );
    if (!mounted) return;
    if (!ok) {
      setState(() => _isSaving = false);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('PC 서버 반영 실패: 네트워크 연결을 확인하세요.')),
      );
      return;
    }
    setState(() {
      _remaining.removeAt(0);
      _isSaving = false;
      _syncController();
    });
    if (_remaining.isEmpty) {
      widget.onResolvedAll?.call();
      Navigator.of(context).pop();
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = widget.theme;
    final c = _remaining.first;
    final diff = TextDiffHelper.computeDiff(c.serverText, c.mobileText);

    return AlertDialog(
      backgroundColor: theme.surfaceColor,
      title: Row(
        children: [
          const Icon(Icons.merge_type_rounded, color: Colors.orange),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              '편집 충돌 해결 (${widget.conflicts.length - _remaining.length + 1}/${widget.conflicts.length})',
              style: TextStyle(color: theme.textColor, fontSize: 16, fontWeight: FontWeight.bold),
            ),
          ),
        ],
      ),
      content: SizedBox(
        width: 520,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                '${c.folderName} · ${c.chapterTitle} (${c.pid})',
                style: TextStyle(color: theme.accentColor, fontSize: 12, fontWeight: FontWeight.w600),
              ),
              if (c.original.isNotEmpty) ...[
                const SizedBox(height: 8),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(
                    color: theme.background.withOpacity(0.6),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(
                    c.original,
                    style: TextStyle(color: theme.subTextColor, fontSize: 12),
                  ),
                ),
              ],
              const SizedBox(height: 10),
              Text('변경 차이 (PC본 vs 모바일본)', style: TextStyle(color: theme.textColor, fontSize: 12, fontWeight: FontWeight.bold)),
              const SizedBox(height: 4),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  border: Border.all(color: theme.borderColor),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: RichText(
                  text: TextSpan(
                    style: TextStyle(color: theme.textColor, fontSize: 13.5, height: 1.5),
                    children: diff.ops.map((op) {
                      if (op.type == DiffType.delete) {
                        return TextSpan(
                          text: op.text,
                          style: TextStyle(
                            backgroundColor: Colors.red.withOpacity(0.18),
                            color: Colors.redAccent,
                            decoration: TextDecoration.lineThrough,
                          ),
                        );
                      }
                      if (op.type == DiffType.insert) {
                        return TextSpan(
                          text: op.text,
                          style: TextStyle(
                            backgroundColor: Colors.green.withOpacity(0.18),
                            color: Colors.green.shade700,
                            fontWeight: FontWeight.w600,
                          ),
                        );
                      }
                      return TextSpan(text: op.text);
                    }).toList(),
                  ),
                ),
              ),
              const SizedBox(height: 10),
              Text('PC 서버 현재본:', style: TextStyle(color: theme.subTextColor, fontSize: 11)),
              Text(c.serverText, style: TextStyle(color: theme.textColor, fontSize: 13)),
              const SizedBox(height: 8),
              Text('내 모바일 수정본:', style: TextStyle(color: theme.subTextColor, fontSize: 11)),
              Text(c.mobileText, style: TextStyle(color: theme.textColor, fontSize: 13)),
              if (_isCustomEditing) ...[
                const SizedBox(height: 10),
                TextField(
                  controller: _customController,
                  maxLines: 4,
                  style: TextStyle(color: theme.textColor, fontSize: 13.5),
                  decoration: InputDecoration(
                    labelText: '직접 병합 텍스트',
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _isSaving ? null : () => Navigator.of(context).pop(),
          child: const Text('나중에'),
        ),
        OutlinedButton(
          onPressed: _isSaving ? null : () => _resolveCurrent('keep_pc'),
          child: const Text('PC본 채택'),
        ),
        if (!_isCustomEditing)
          OutlinedButton(
            onPressed: _isSaving ? null : () => setState(() => _isCustomEditing = true),
            child: const Text('직접 병합'),
          ),
        ElevatedButton(
          onPressed: _isSaving
              ? null
              : () => _resolveCurrent(_isCustomEditing ? 'custom' : 'keep_mobile'),
          child: Text(_isSaving
              ? '반영 중...'
              : (_isCustomEditing ? '병합본 반영' : '내 수정 강제 반영')),
        ),
      ],
    );
  }
}
