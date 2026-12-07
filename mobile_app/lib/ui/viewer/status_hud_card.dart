import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../models/sentence.dart';
import '../../models/status_window.dart';
import '../../services/font_helper.dart';
import '../themes/reader_themes.dart';
import 'novel_ruby_text.dart';

class StatusHudCard extends StatefulWidget {
  final StatusWindowBlock block;
  final StatusWindowDiff? diff;
  final ReaderThemeData theme;
  final bool isTablet;
  final bool isQuickHighlightMode;
  final String originalTextMode;
  final Set<String> expandedOriginalPids;
  final double fontSize;
  final double lineHeight;
  final String koreanFont;
  final String japaneseFont;
  final void Function(Offset globalPosition) onTapEmpty;
  final Future<void> Function(Sentence sentence) onToggleHighlight;
  final void Function(Sentence sentence) onSentenceLongPress;
  final void Function(Sentence sentence) onShowActionSheet;
  final Widget Function(Sentence sentence) rawSentenceBuilder;

  const StatusHudCard({
    super.key,
    required this.block,
    this.diff,
    required this.theme,
    required this.isTablet,
    required this.isQuickHighlightMode,
    required this.originalTextMode,
    required this.expandedOriginalPids,
    required this.fontSize,
    required this.lineHeight,
    required this.koreanFont,
    required this.japaneseFont,
    required this.onTapEmpty,
    required this.onToggleHighlight,
    required this.onSentenceLongPress,
    required this.onShowActionSheet,
    required this.rawSentenceBuilder,
  });

  @override
  State<StatusHudCard> createState() => _StatusHudCardState();
}

class _StatusHudCardState extends State<StatusHudCard> {
  bool _isExpanded = true;
  bool _showRaw = false;
  bool _showDiff = false;

  @override
  void didUpdateWidget(covariant StatusHudCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.block.blockKey != widget.block.blockKey) {
      _isExpanded = true;
      _showRaw = false;
      _showDiff = false;
    }
  }

  Color _kindColor(ReaderThemeData theme) {
    switch (widget.block.kind) {
      case StatusBlockKind.appraisal:
        return theme.isDark ? const Color(0xFF38BDF8) : const Color(0xFF0F766E);
      case StatusBlockKind.profile:
        return theme.isDark ? const Color(0xFFA78BFA) : const Color(0xFF6D28D9);
      case StatusBlockKind.quest:
        return theme.isDark ? const Color(0xFFFBBF24) : const Color(0xFFB45309);
      case StatusBlockKind.thread:
        return theme.isDark ? const Color(0xFF38BDF8) : const Color(0xFF0284C7);
      case StatusBlockKind.chat:
        return theme.isDark ? const Color(0xFF34D399) : const Color(0xFF059669);
      case StatusBlockKind.letter:
        return theme.isDark ? const Color(0xFFC084FC) : const Color(0xFF6D28D9);
      case StatusBlockKind.status:
        return theme.accentColor;
    }
  }

  String _kindBadge() {
    switch (widget.block.kind) {
      case StatusBlockKind.appraisal:
        return 'APPRAISAL';
      case StatusBlockKind.profile:
        return 'PROFILE';
      case StatusBlockKind.quest:
        return 'QUEST';
      case StatusBlockKind.thread:
        return 'THREAD';
      case StatusBlockKind.chat:
        return widget.block.chatMode == 'dm' ? 'CHAT' : 'STREAM';
      case StatusBlockKind.letter:
        return 'LETTER';
      case StatusBlockKind.status:
        return 'STATUS';
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = widget.theme;
    final kindColor = _kindColor(theme);
    final diff = widget.diff;
    final hasDiffChanges = diff != null && diff.hasChanges;

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Container(
        decoration: BoxDecoration(
          color: theme.surfaceColor.withValues(alpha: theme.isDark ? 0.72 : 0.85),
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: theme.borderColor.withValues(alpha: 0.85)),
        ),
        clipBehavior: Clip.antiAlias,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            // 헤더 바 (접기/펼치기 + 종류 배지 + 제목 + 경고/변화 배지)
            InkWell(
              onTap: () => setState(() => _isExpanded = !_isExpanded),
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                decoration: BoxDecoration(
                  color: kindColor.withValues(alpha: theme.isDark ? 0.16 : 0.08),
                  border: Border(
                    left: BorderSide(color: kindColor, width: 4),
                    bottom: _isExpanded
                        ? BorderSide(color: theme.borderColor.withValues(alpha: 0.6))
                        : BorderSide.none,
                  ),
                ),
                child: Row(
                  children: [
                    Icon(
                      _isExpanded ? Icons.expand_more_rounded : Icons.chevron_right_rounded,
                      size: 20,
                      color: theme.textColor,
                    ),
                    const SizedBox(width: 6),
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                      decoration: BoxDecoration(
                        color: kindColor,
                        borderRadius: BorderRadius.circular(4),
                      ),
                      child: Text(
                        _kindBadge(),
                        style: TextStyle(
                          color: kindColor.computeLuminance() > 0.45 ? Colors.black : Colors.white,
                          fontSize: 10,
                          fontWeight: FontWeight.w800,
                          letterSpacing: 0.6,
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: NovelRubyText(
                        text: widget.block.title,
                        style: FontHelper.getKoreanStyle(
                          baseStyle: TextStyle(
                            color: theme.textColor,
                            fontSize: (widget.fontSize * 0.92).clamp(13.0, 22.0),
                            fontWeight: FontWeight.w700,
                            height: 1.35,
                          ),
                          fontName: widget.koreanFont,
                        ),
                      ),
                    ),
                    if (widget.block.driftCount > 0) ...[
                      const SizedBox(width: 6),
                      _buildMiniPill(
                        '⚠️ 수치 ${widget.block.driftCount}',
                        Colors.amber.shade700,
                        theme,
                      ),
                    ],
                    if (hasDiffChanges) ...[
                      const SizedBox(width: 6),
                      _buildMiniPill(
                        'Δ 변화',
                        theme.isDark ? const Color(0xFF34D399) : const Color(0xFF059669),
                        theme,
                      ),
                    ],
                  ],
                ),
              ),
            ),

            // 본문 영역 (접힘/펼침)
            if (_isExpanded)
              Padding(
                padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    if (_showDiff && hasDiffChanges) ...[
                      _buildDiffPanel(diff, theme),
                      const SizedBox(height: 10),
                    ],
                    if (_showRaw)
                      ...widget.block.sentences.map(widget.rawSentenceBuilder)
                    else
                      _buildStructuredRows(theme),
                  ],
                ),
              ),

            // 하단 액션 바 ([Δ 변화], [원문 보기])
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
              decoration: BoxDecoration(
                color: theme.background.withValues(alpha: theme.isDark ? 0.35 : 0.45),
                border: Border(top: BorderSide(color: theme.borderColor.withValues(alpha: 0.55))),
              ),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: [
                  if (hasDiffChanges) ...[
                    _buildFooterButton(
                      label: _showDiff ? 'Δ 변화 닫기' : 'Δ 변화 보기',
                      active: _showDiff,
                      theme: theme,
                      onTap: () => setState(() {
                        _isExpanded = true;
                        _showDiff = !_showDiff;
                      }),
                    ),
                    const SizedBox(width: 8),
                  ],
                  _buildFooterButton(
                    label: _showRaw ? 'HUD 보기' : '원문 보기',
                    active: _showRaw,
                    theme: theme,
                    onTap: () => setState(() {
                      _isExpanded = true;
                      _showRaw = !_showRaw;
                    }),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildMiniPill(String label, Color color, ReaderThemeData theme) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: color.withValues(alpha: 0.45), width: 0.8),
      ),
      child: Text(
        label,
        style: TextStyle(
          color: color,
          fontSize: 10.5,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }

  Widget _buildFooterButton({
    required String label,
    required bool active,
    required ReaderThemeData theme,
    required VoidCallback onTap,
  }) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(6),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(
          color: active ? theme.accentColor.withValues(alpha: 0.16) : theme.surfaceColor,
          borderRadius: BorderRadius.circular(6),
          border: Border.all(
            color: active ? theme.accentColor : theme.borderColor.withValues(alpha: 0.75),
          ),
        ),
        child: Text(
          label,
          style: TextStyle(
            color: active ? theme.accentColor : theme.textColor,
            fontSize: 11.5,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    );
  }

  Widget _buildDiffPanel(StatusWindowDiff diff, ReaderThemeData theme) {
    final upColor = theme.isDark ? const Color(0xFF34D399) : const Color(0xFF047857);
    final downColor = theme.isDark ? const Color(0xFFF87171) : const Color(0xFFDC2626);
    final changedColor = theme.isDark ? const Color(0xFFFBBF24) : const Color(0xFFB45309);

    final chips = <Widget>[];
    for (final e in diff.entries) {
      Color c;
      String label;
      if (e.kind == 'numeric') {
        c = e.direction == 'up' ? upColor : downColor;
        final d = e.delta ?? 0;
        final sign = d > 0 ? '+$d' : '$d';
        label = '${e.key}: ${e.prev} → ${e.curr} ($sign)';
      } else if (e.kind == 'rank') {
        c = e.direction == 'up' ? upColor : downColor;
        final arrow = e.direction == 'up' ? '▲' : '▼';
        label = '${e.key}: ${e.prev} → ${e.curr} $arrow';
      } else if (e.kind == 'added') {
        c = upColor;
        label = '+ ${e.key}: ${e.curr}';
      } else {
        c = changedColor;
        label = '${e.key}: ${e.prev} → ${e.curr}';
      }
      chips.add(_buildDiffChip(label, c));
    }
    for (final it in diff.addedItems) {
      chips.add(_buildDiffChip('+ [${it.category}] ${it.item}', upColor));
    }
    for (final it in diff.removedItems) {
      chips.add(_buildDiffChip('- [${it.category}] ${it.item}', downColor));
    }

    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: theme.background.withValues(alpha: theme.isDark ? 0.5 : 0.6),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: theme.borderColor.withValues(alpha: 0.7)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            diff.prevChapterTitle.isNotEmpty
                ? '직전: ${diff.prevChapterTitle}'
                : '직전 스냅샷 대비 변화',
            style: TextStyle(
              color: theme.subTextColor,
              fontSize: 11,
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 6),
          Wrap(spacing: 6, runSpacing: 6, children: chips),
        ],
      ),
    );
  }

  Widget _buildDiffChip(String text, Color color) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: color.withValues(alpha: 0.4)),
      ),
      child: Text(
        text,
        style: TextStyle(
          color: color,
          fontSize: 11.5,
          fontWeight: FontWeight.w600,
        ),
      ),
    );
  }

  Widget _buildStructuredRows(ReaderThemeData theme) {
    final chatSpeakerOrder = <String, int>{};
    if (widget.block.kind == StatusBlockKind.chat) {
      for (final r in widget.block.rows) {
        final sp = r.speaker.trim().toLowerCase();
        if (sp.isNotEmpty && !chatSpeakerOrder.containsKey(sp)) {
          chatSpeakerOrder[sp] = chatSpeakerOrder.length;
        }
      }
    }

    return LayoutBuilder(
      builder: (context, constraints) {
        final isWide = constraints.maxWidth >= 500;
        final children = <Widget>[];
        var sawFirstHeader = false;

        for (final row in widget.block.rows) {
          if (row.rowType == StatusRowType.border) continue;
          final s = row.sentence;
          final disp = s.translated.trim().isNotEmpty ? s.translated.trim() : s.original.trim();
          final isOriginalExpanded =
              (widget.originalTextMode == 'bilingual') ||
              (s.pid != null && widget.expandedOriginalPids.contains(s.pid));
          final isFirstHeader = row.rowType == StatusRowType.header && !sawFirstHeader;
          if (isFirstHeader) sawFirstHeader = true;

          if (isFirstHeader &&
              disp == widget.block.title &&
              !isOriginalExpanded &&
              !row.drift.hasDrift &&
              !(widget.isTablet && s.isHighlighted)) {
            continue;
          }

          children.add(_buildRowTile(row, theme, isWide, isOriginalExpanded, chatSpeakerOrder));
        }

        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: children,
        );
      },
    );
  }

  Widget _buildRowTile(
    StatusWindowRow row,
    ReaderThemeData theme,
    bool isWide,
    bool showOriginal,
    Map<String, int> chatSpeakerOrder,
  ) {
    final s = row.sentence;
    final isHl = widget.isTablet && s.isHighlighted;
    final baseFontSize = (widget.fontSize * 0.92).clamp(12.5, 22.0);
    final krStyle = FontHelper.getKoreanStyle(
      baseStyle: TextStyle(
        color: theme.textColor,
        fontSize: baseFontSize,
        height: (widget.lineHeight * 0.88).clamp(1.3, 1.85),
      ),
      fontName: widget.koreanFont,
    );

    final disp = s.translated.trim().isNotEmpty ? s.translated.trim() : s.original.trim();
    Widget body;
    if (row.rowType == StatusRowType.section) {
      final sec = row.sectionName ?? disp;
      if (widget.block.kind == StatusBlockKind.chat) {
        final spKey = (row.speaker.isNotEmpty ? row.speaker : sec).trim().toLowerCase();
        final spIdx = chatSpeakerOrder[spKey] ?? 0;
        final isRight = widget.block.chatMode == 'dm' && spIdx % 2 == 1;
        body = Align(
          alignment: isRight ? Alignment.centerRight : Alignment.centerLeft,
          child: Padding(
            padding: const EdgeInsets.only(top: 4),
            child: NovelRubyText(
              text: sec,
              style: krStyle.copyWith(
                fontSize: baseFontSize * 0.78,
                fontWeight: FontWeight.w700,
                color: theme.subTextColor,
              ),
            ),
          ),
        );
      } else {
        body = Container(
          margin: const EdgeInsets.only(top: 6, bottom: 2),
          padding: const EdgeInsets.only(bottom: 2),
          decoration: BoxDecoration(
            border: Border(
              bottom: BorderSide(color: theme.borderColor.withValues(alpha: 0.6)),
            ),
          ),
          child: NovelRubyText(
            text: sec,
            style: krStyle.copyWith(
              fontSize: baseFontSize * 0.9,
              fontWeight: FontWeight.w700,
              color: theme.accentColor,
            ),
          ),
        );
      }
    } else if (row.rowType == StatusRowType.header) {
      body = NovelRubyText(
        text: disp,
        style: krStyle.copyWith(fontWeight: FontWeight.w700),
      );
    } else if (row.rowType == StatusRowType.postHeader) {
      final threadColor = _kindColor(theme);
      body = Wrap(
        spacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          if (row.postNo.isNotEmpty)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
              decoration: BoxDecoration(
                color: threadColor.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(4),
              ),
              child: Text(
                '#${row.postNo}',
                style: TextStyle(
                  color: threadColor,
                  fontSize: baseFontSize * 0.82,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          NovelRubyText(
            text: row.speaker.isNotEmpty ? row.speaker : disp,
            style: krStyle.copyWith(fontSize: baseFontSize * 0.88, fontWeight: FontWeight.w700),
          ),
        ],
      );
    } else if (row.rowType == StatusRowType.replyAnchor) {
      final threadColor = _kindColor(theme);
      final bodyTxt = disp
          .replaceFirst(RegExp(r'^(?:>>|＞＞|≫)\s*\d+(?:\s*[-~〜,]\s*\d+)*\s*'), '')
          .trim();
      body = Padding(
        padding: const EdgeInsets.only(left: 6),
        child: Wrap(
          spacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            if (row.replyTo.isNotEmpty)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
                decoration: BoxDecoration(
                  color: threadColor.withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(4),
                ),
                child: Text(
                  '>>${row.replyTo}',
                  style: TextStyle(
                    color: threadColor,
                    fontSize: baseFontSize * 0.84,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
            if (bodyTxt.isNotEmpty) NovelRubyText(text: bodyTxt, style: krStyle),
          ],
        ),
      );
    } else if (row.rowType == StatusRowType.system) {
      body = Center(
        child: Container(
          margin: const EdgeInsets.symmetric(vertical: 2),
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
          decoration: BoxDecoration(
            color: theme.background.withValues(alpha: theme.isDark ? 0.45 : 0.65),
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: theme.borderColor.withValues(alpha: 0.6)),
          ),
          child: Text(
            row.timestampLabel.isNotEmpty ? '$disp  ${row.timestampLabel}' : disp,
            style: krStyle.copyWith(fontSize: baseFontSize * 0.8, color: theme.subTextColor),
          ),
        ),
      );
    } else if (row.rowType == StatusRowType.message) {
      if (widget.block.kind == StatusBlockKind.chat) {
        final chatColor = _kindColor(theme);
        final spKey = row.speaker.trim().toLowerCase();
        final spIdx = chatSpeakerOrder[spKey] ?? 0;
        final isRight = widget.block.chatMode == 'dm' && spIdx % 2 == 1;
        if (widget.block.chatMode == 'dm') {
          final bubbleTxt = disp.replaceFirst(RegExp(r'\s*\d{1,2}:\d{2}\s*$'), '').trim();
          body = Align(
            alignment: isRight ? Alignment.centerRight : Alignment.centerLeft,
            child: Wrap(
              crossAxisAlignment: WrapCrossAlignment.end,
              spacing: 6,
              children: [
                if (isRight && row.timestampLabel.isNotEmpty)
                  Text(
                    row.timestampLabel,
                    style: TextStyle(color: theme.subTextColor, fontSize: baseFontSize * 0.72),
                  ),
                Container(
                  constraints: BoxConstraints(maxWidth: isWide ? 420 : 280),
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                  decoration: BoxDecoration(
                    color: isRight
                        ? chatColor.withValues(alpha: theme.isDark ? 0.18 : 0.12)
                        : theme.background.withValues(alpha: theme.isDark ? 0.55 : 0.8),
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(
                      color: isRight
                          ? chatColor.withValues(alpha: 0.45)
                          : theme.borderColor.withValues(alpha: 0.7),
                    ),
                  ),
                  child: NovelRubyText(text: bubbleTxt.isNotEmpty ? bubbleTxt : disp, style: krStyle),
                ),
                if (!isRight && row.timestampLabel.isNotEmpty)
                  Text(
                    row.timestampLabel,
                    style: TextStyle(color: theme.subTextColor, fontSize: baseFontSize * 0.72),
                  ),
              ],
            ),
          );
        } else {
          body = Wrap(
            spacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              if (row.speaker.isNotEmpty)
                Text(
                  row.speaker,
                  style: krStyle.copyWith(
                    color: chatColor,
                    fontWeight: FontWeight.w700,
                    fontSize: baseFontSize * 0.88,
                  ),
                ),
              NovelRubyText(text: disp, style: krStyle),
            ],
          );
        }
      } else {
        body = Container(
          padding: const EdgeInsets.only(left: 10),
          decoration: BoxDecoration(
            border: Border(left: BorderSide(color: theme.borderColor.withValues(alpha: 0.6), width: 2)),
          ),
          child: NovelRubyText(text: disp, style: krStyle),
        );
      }
    } else if (row.rowType == StatusRowType.salutation) {
      body = Container(
        padding: const EdgeInsets.only(bottom: 4),
        decoration: BoxDecoration(
          border: Border(bottom: BorderSide(color: theme.borderColor.withValues(alpha: 0.55))),
        ),
        child: NovelRubyText(
          text: disp,
          style: krStyle.copyWith(fontWeight: FontWeight.w700, fontStyle: FontStyle.italic),
        ),
      );
    } else if (row.rowType == StatusRowType.body) {
      body = Padding(
        padding: const EdgeInsets.symmetric(vertical: 2, horizontal: 2),
        child: NovelRubyText(text: disp, style: krStyle),
      );
    } else if (row.rowType == StatusRowType.signature) {
      body = Align(
        alignment: Alignment.centerRight,
        child: NovelRubyText(
          text: disp,
          style: krStyle.copyWith(
            fontWeight: FontWeight.w600,
            fontStyle: FontStyle.italic,
            color: theme.subTextColor,
          ),
        ),
      );
    } else if (row.rowType == StatusRowType.kv) {
      final pairWidgets = row.pairs.map((p) {
        final pairContent = Wrap(
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: 5,
          children: [
            NovelRubyText(
              text: '${p.key}:',
              style: krStyle.copyWith(
                fontWeight: FontWeight.w700,
                color: theme.subTextColor,
              ),
            ),
            if (p.value.isNotEmpty)
              NovelRubyText(text: p.value, style: krStyle)
            else
              Text('—', style: krStyle.copyWith(color: theme.subTextColor)),
          ],
        );
        if (isWide && row.pairs.length >= 2) {
          return ConstrainedBox(
            constraints: const BoxConstraints(minWidth: 165),
            child: pairContent,
          );
        }
        return pairContent;
      }).toList();

      body = Wrap(
        spacing: 14,
        runSpacing: 4,
        children: pairWidgets,
      );
    } else {
      body = Padding(
        padding: const EdgeInsets.only(left: 4),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
          decoration: BoxDecoration(
            color: theme.background.withValues(alpha: theme.isDark ? 0.45 : 0.65),
            borderRadius: BorderRadius.circular(6),
            border: Border.all(color: theme.borderColor.withValues(alpha: 0.6)),
          ),
          child: NovelRubyText(
            text: disp,
            style: krStyle.copyWith(fontSize: baseFontSize * 0.92),
          ),
        ),
      );
    }

    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTapUp: (details) async {
        if (widget.isTablet && widget.isQuickHighlightMode) {
          HapticFeedback.selectionClick();
          await widget.onToggleHighlight(s);
          return;
        }
        widget.onTapEmpty(details.globalPosition);
      },
      onLongPress: () => widget.onSentenceLongPress(s),
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 2),
        padding: isHl
            ? const EdgeInsets.fromLTRB(8, 5, 6, 5)
            : const EdgeInsets.symmetric(vertical: 2, horizontal: 2),
        decoration: isHl
            ? BoxDecoration(
                color: Colors.amber.withValues(alpha: theme.isDark ? 0.16 : 0.22),
                borderRadius: BorderRadius.circular(6),
                border: Border(left: BorderSide(color: Colors.amber.shade600, width: 3)),
              )
            : null,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(child: body),
                if (widget.isTablet) ...[
                  const SizedBox(width: 6),
                  InkWell(
                    onTap: () => widget.onToggleHighlight(s),
                    borderRadius: BorderRadius.circular(6),
                    child: Container(
                      padding: const EdgeInsets.all(4),
                      decoration: BoxDecoration(
                        color: isHl ? Colors.amber.shade700 : theme.subTextColor.withValues(alpha: 0.08),
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: Icon(
                        isHl ? Icons.edit_note_rounded : Icons.bookmark_add_outlined,
                        size: 13,
                        color: isHl ? Colors.white : theme.subTextColor.withValues(alpha: 0.75),
                      ),
                    ),
                  ),
                ],
              ],
            ),
            if (row.drift.hasDrift)
              Padding(
                padding: const EdgeInsets.only(top: 3),
                child: _buildMiniPill(
                  '⚠️ 수치 확인 (${row.drift.originalNumbers.join(', ')} ≠ ${row.drift.translatedNumbers.join(', ')})',
                  Colors.amber.shade700,
                  theme,
                ),
              ),
            if (showOriginal && s.original.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(top: 5),
                child: Container(
                  padding: const EdgeInsets.fromLTRB(8, 6, 8, 6),
                  decoration: BoxDecoration(
                    color: theme.isDark
                        ? Colors.white.withValues(alpha: 0.04)
                        : Colors.black.withValues(alpha: 0.03),
                    borderRadius: BorderRadius.circular(6),
                    border: Border(
                      left: BorderSide(color: theme.accentColor.withValues(alpha: 0.55), width: 2),
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Text(
                            '日本語 原文',
                            style: TextStyle(
                              color: theme.accentColor,
                              fontSize: 9.5,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          const Spacer(),
                          InkWell(
                            onTap: () => widget.onShowActionSheet(s),
                            child: Icon(Icons.more_horiz_rounded, size: 15, color: theme.subTextColor),
                          ),
                        ],
                      ),
                      const SizedBox(height: 3),
                      NovelRubyText(
                        text: s.original,
                        style: FontHelper.getJapaneseStyle(
                          baseStyle: TextStyle(
                            color: theme.originalTextColor,
                            fontSize: widget.fontSize * 0.84,
                            height: 1.65,
                          ),
                          fontName: widget.japaneseFont,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
