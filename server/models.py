
from datetime import datetime
from sqlalchemy import (Column, Integer, Float, Text, String, DateTime,
                        ForeignKey, UniqueConstraint, Index, BigInteger)
from sqlalchemy.orm import declarative_base

Base = declarative_base()

class Translation(Base):
    __tablename__ = 'translations'
    id = Column(Integer, primary_key=True, autoincrement=True)
    url = Column(Text, nullable=False)
    pid = Column(Text)
    original = Column(Text, nullable=False)
    translated = Column(Text)
    timestamp = Column(Integer, nullable=False)
    updated_at = Column(Integer, nullable=True)
    folderName = Column(Text)
    title = Column(Text)
    toc_sort_order = Column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint('url', 'pid', 'original', name='_url_pid_original_uc'),
        Index('ix_url', 'url'),
        Index('ix_folderName', 'folderName'),
        Index('ix_title', 'title'),
        Index('ix_folder_title', 'folderName', 'title'),
        Index('ix_folder_url', 'folderName', 'url'),
        Index('ix_translations_timestamp', 'timestamp'),
        Index('ix_translations_updated_at', 'updated_at'),
    )

class DeletedRecord(Base):
    """
    모바일/외부 클라이언트 증분 동기화용 삭제 장부 (Tombstone).
    PC에서 소설, 회차, 또는 번역이 삭제될 때 기록되어 클라이언트에 삭제를 전파합니다.
    """
    __tablename__ = 'deleted_records'
    id = Column(Integer, primary_key=True, autoincrement=True)
    entity_type = Column(String(32), nullable=False, index=True)  # 'chapter', 'novel', 'translation'
    entity_id = Column(String(512), nullable=False)               # URL, folderName, or ID
    parent_scope = Column(String(256), nullable=True)            # folderName (for chapters)
    deleted_at = Column(Integer, nullable=False, index=True)

class ExcludedSentence(Base):
    __tablename__ = 'excluded_sentences'
    id = Column(Integer, primary_key=True, autoincrement=True)
    url = Column(Text, nullable=False)
    original = Column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint('url', 'original', name='_url_original_uc'),
        Index('ix_excluded_url_original', 'url', 'original'),
    )

class PinnedBook(Base):
    __tablename__ = 'pinned_books'
    folderName = Column(Text, primary_key=True)

class Tag(Base):
    __tablename__ = 'tags'
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(Text, nullable=False, unique=True)

class BookTag(Base):
    __tablename__ = 'book_tags'
    book_folderName = Column(Text, primary_key=True)
    tag_id = Column(Integer, ForeignKey('tags.id', ondelete='CASCADE'), primary_key=True)

class BookActivity(Base):
    __tablename__ = 'book_activity'
    folderName = Column(Text, primary_key=True)
    last_read_timestamp = Column(Integer)
    last_read_pid = Column(Text)
    last_read_chapter_title = Column(Text)
    is_completed = Column(Integer, default=0)
    is_visible = Column(Integer, default=1)
    is_bookmarked = Column(Integer, default=0)
    notes = Column(Text)
    summary = Column(Text)
    summary_source_url = Column(Text)
    watch_updates = Column(Integer, default=0)
    auto_enqueue = Column(Integer, default=0)
    overview_url = Column(Text, nullable=True)
    last_checked_at = Column(Integer, nullable=True)
    remote_episode_count = Column(Integer, nullable=True)
    new_episodes_count = Column(Integer, default=0)
    missing_episodes_count = Column(Integer, default=0)
    revised_episodes_count = Column(Integer, default=0)
    takedown_alert = Column(Integer, default=0)

    __table_args__ = (
        Index('ix_book_activity_is_visible', 'is_visible'),
    )


class ReadingLog(Base):
    __tablename__ = 'reading_logs'
    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(Text, nullable=False)
    read_seconds = Column(Integer, default=0)
    pages_count = Column(Integer, default=0)
    book_title = Column(Text, nullable=False, default='')
    chapter_title = Column(Text, nullable=True)
    created_at = Column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint('date', 'book_title', name='uq_reading_logs_date_book'),
        Index('ix_reading_logs_date', 'date'),
    )

class AppliedUrl(Base):
    __tablename__ = 'applied_urls'
    url = Column(Text, primary_key=True)

class UrlMetadata(Base):
    __tablename__ = 'url_metadata'
    url = Column(Text, primary_key=True)
    sort_order = Column(Integer)
    # New column to be added
    first_accessed_at = Column(BigInteger)

    __table_args__ = (
        Index('ix_url_metadata_sort_order', 'sort_order'),
    )

class NovelSeparatorSetting(Base):
    __tablename__ = 'novel_separator_settings'
    novel_title = Column(Text, primary_key=True)
    separators = Column(Text, nullable=False, default='[]') # JSON array of separator strings
    use_defaults = Column(Integer, default=1) # 1 if true, 0 if false
    updated_at = Column(BigInteger, nullable=True)

class TranslationTrash(Base):
    __tablename__ = 'translation_trash'
    id = Column(Integer, primary_key=True, autoincrement=True)
    original_translation_id = Column(Integer, nullable=True)
    url = Column(Text, nullable=False)
    pid = Column(Text)
    original = Column(Text, nullable=False)
    translated = Column(Text)
    timestamp = Column(Integer, nullable=False)
    folderName = Column(Text)
    title = Column(Text)
    toc_sort_order = Column(Integer, nullable=True)
    reason_category = Column(Text, nullable=True) # 'verbatim', 'paraphrased', 'other_lang'
    deleted_at = Column(BigInteger, nullable=False)
    cleanup_batch_id = Column(Text, nullable=True)

    __table_args__ = (
        Index('ix_trash_url', 'url'),
        Index('ix_trash_deleted_at', 'deleted_at'),
        Index('ix_trash_batch_id', 'cleanup_batch_id'),
    )

class CleanupNotification(Base):
    __tablename__ = 'cleanup_notifications'
    id = Column(Integer, primary_key=True, autoincrement=True)
    batch_id = Column(Text, nullable=False)
    novel_title = Column(Text, nullable=True)
    episode_title = Column(Text, nullable=True)
    url = Column(Text, nullable=False)
    deleted_count = Column(Integer, default=0)
    is_dismissed = Column(Integer, default=0) # 0: active, 1: dismissed
    created_at = Column(BigInteger, nullable=False)
    dismissed_at = Column(BigInteger, nullable=True)

    __table_args__ = (
        Index('ix_notif_batch_id', 'batch_id'),
        Index('ix_notif_is_dismissed', 'is_dismissed'),
        Index('ix_notif_created_at', 'created_at'),
    )

class CleanupQueuedItem(Base):
    __tablename__ = 'cleanup_queued_items'
    translation_id = Column(Integer, primary_key=True)
    queued_at = Column(BigInteger, nullable=False)

class AbnormalWhitelist(Base):
    __tablename__ = 'abnormal_whitelist'
    id = Column(Integer, primary_key=True, autoincrement=True)
    translation_id = Column(Integer, nullable=False, index=True)
    url = Column(Text, nullable=True)
    pid = Column(Text, nullable=True)
    created_at = Column(BigInteger, nullable=False)

    __table_args__ = (
        Index('ix_abnormal_wl_url_pid', 'url', 'pid'),
    )

class ApiCallLog(Base):
    __tablename__ = 'api_call_logs'
    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(Integer, nullable=False, index=True)
    model = Column(Text, nullable=True)
    status_code = Column(Integer, default=200)





class AiReviewQueue(Base):
    __tablename__ = 'ai_review_queue'
    id = Column(Integer, primary_key=True, autoincrement=True)
    translation_id = Column(Integer, ForeignKey('translations.id', ondelete='CASCADE'), nullable=False, unique=True)
    original_text = Column(Text, nullable=False)
    old_translated_text = Column(Text)
    ai_translated_text = Column(Text)
    status = Column(Text, nullable=False, default='pending_review') # pending_review, pending_reretranslate, approved, rejected
    model_used = Column(Text)
    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)

    __table_args__ = (
        Index('ix_ai_review_status', 'status'),
    )


class SystemTask(Base):
    __tablename__ = 'system_tasks'

    id = Column(String(64), primary_key=True)
    task_type = Column(String(64), nullable=False)
    status = Column(String(32), default="PENDING")  # PENDING, RUNNING, DONE, FAILED, CANCELLED, INTERRUPTED
    progress = Column(Integer, default=0)
    total_items = Column(Integer, default=0)
    processed_items = Column(Integer, default=0)
    result_data = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index('ix_system_tasks_status', 'status'),
        Index('ix_system_tasks_created_at', 'created_at'),
    )


class SpecialBatchQueue(Base):
    __tablename__ = 'special_batch_queue'

    id = Column(Integer, primary_key=True, autoincrement=True)
    batch_id = Column(String(64), index=True, nullable=False)
    url = Column(Text, index=True, nullable=False)
    folder_name = Column(Text, index=True, nullable=True, default=None)
    chapter_title = Column(Text, default="")
    chapter_index = Column(Integer, default=0)
    pid = Column(String(64), nullable=False)
    original_text = Column(Text, nullable=False)
    translated_text = Column(Text, nullable=False)
    status = Column(String(32), default="staged", index=True)  # staged, approved, skipped
    created_at = Column(BigInteger, nullable=False)
    promoted_at = Column(BigInteger, nullable=True)

    __table_args__ = (
        Index('ix_special_batch_folder_status', 'folder_name', 'status'),
        Index('ix_special_batch_url_pid', 'url', 'pid'),
    )

class NovelQueueItem(Base):
    """다음에 번역할 소설 목록 (소설 개요 페이지 URL 1개 = 1행)"""
    __tablename__ = 'novel_queue_items'

    id = Column(Integer, primary_key=True, autoincrement=True)
    url = Column(Text, nullable=False, unique=True)          # 정규화된 개요 페이지 URL
    site = Column(String(32), nullable=False)                # kakuyomu / ncode / nocturne
    title = Column(Text, default="")
    position = Column(Integer, nullable=False, default=0)    # 작은 값이 먼저
    status = Column(String(16), nullable=False, default="pending", index=True)  # pending, running, done, failed
    fail_reason = Column(Text, default="")
    attempts = Column(Integer, default=0)                    # 시작 URL 계산/접속 실패 누적 횟수
    next_attempt_at = Column(BigInteger, nullable=True)      # 다음 재시도 시각(epoch 초)
    start_url = Column(Text, default="")                     # 마지막으로 계산된 시작 회차 URL
    created_at = Column(BigInteger, nullable=False)
    started_at = Column(BigInteger, nullable=True)
    finished_at = Column(BigInteger, nullable=True)


class NovelQueueEvent(Base):
    """목록 진행 이력 (리모컨 '최근 이슈' 표시용)"""
    __tablename__ = 'novel_queue_events'

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts = Column(BigInteger, nullable=False, index=True)
    kind = Column(String(24), nullable=False)   # novel_done, novel_start, failed, skipped, cinderella, list_done, halted
    message = Column(Text, nullable=False)
    item_id = Column(Integer, nullable=True)


class RemoteSetting(Base):
    """원격 제어/목록 설정 key-value (예: cinderella, queue_running)"""
    __tablename__ = 'remote_settings'

    key = Column(String(64), primary_key=True)
    value = Column(Text, nullable=False, default="")


class ManualTranslationNovel(Base):
    """
    검열 회피/수동 번역용 원문 보관 소설 목록.
    - 원문 수집기(Collector)로 수집되었거나 수동 번역으로 지정된 소설.
    - translations 테이블의 빈 번역(translated='') 레코드가 빈칸 감지기/복원센터에 의해
      삭제되거나 이상치로 감지되지 않도록 안전하게 화이트리스트 처리합니다.
    """
    __tablename__ = 'manual_translation_novels'

    id = Column(Integer, primary_key=True, autoincrement=True)
    folderName = Column(Text, nullable=False, unique=True, index=True)
    source_url = Column(Text, nullable=True)
    created_at = Column(BigInteger, nullable=False)
    is_completed = Column(Integer, nullable=False, default=0)


class SentenceHighlight(Base):
    """
    태블릿/모바일 독서 중 어색한 번역문 하이라이트(수정 대기 마킹).
    - 독서 흐름을 깨지 않고 태블릿에서 원문 대조 후 콕 찍어둔 단락을 보관.
    - PC 관리자(admin)나 폰에서 바로 조회하여 키보드로 신속 수정.
    - 수정 완료 시 자동으로 is_resolved = 1 처리.
    """
    __tablename__ = 'sentence_highlights'

    id = Column(Integer, primary_key=True, autoincrement=True)
    book_name = Column(Text, nullable=False, index=True)
    chapter_title = Column(Text, nullable=False)
    url = Column(Text, nullable=False, index=True)
    pid = Column(Text, nullable=False, index=True)
    original = Column(Text, nullable=False)
    translated = Column(Text, nullable=False)
    note = Column(Text, nullable=True)
    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=True)
    is_resolved = Column(Integer, nullable=False, default=0, index=True)

    __table_args__ = (
        UniqueConstraint('url', 'pid', name='uq_sentence_highlight_url_pid'),
    )


class NovelIllustration(Base):
    """
    소설 회차 본문 인라인 삽화 메타데이터 및 파일 경로 매핑.
    - 실제 이미지 바이너리는 settings.data_dir/illustrations/<book_slug>/ 아래에 저장.
    - after_pid: 'TOP'(회차 맨 위), 'L10'/'p15'(해당 단락 직후), 'END'(회차 맨 끝).
    """
    __tablename__ = 'novel_illustrations'

    id = Column(Integer, primary_key=True, autoincrement=True)
    book_name = Column(Text, nullable=False, index=True)
    chapter_url = Column(Text, nullable=False, index=True)
    chapter_title = Column(Text, nullable=False, default="")
    after_pid = Column(Text, nullable=False, default="END")
    sort_order = Column(Integer, nullable=False, default=0)
    caption = Column(Text, nullable=True)
    file_rel_path = Column(Text, nullable=False)
    mime_type = Column(String(64), nullable=False, default="image/png")
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    file_size = Column(Integer, nullable=True)
    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False, index=True)

    __table_args__ = (
        Index('ix_novel_illu_book_url', 'book_name', 'chapter_url'),
    )


class DecisionCallLog(Base):
    """
    Gemini Decisions API(gemini-decision-1) 전용 호출 및 토큰 사용량 이력.
    - 기존 번역 모델(500 RPD)과 독립적으로 일일 RPD(10,000), RPM(200), TPM(50,000)을 추적합니다.
    """
    __tablename__ = 'decision_call_logs'

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(Integer, nullable=False, index=True)
    module_key = Column(String(64), nullable=False, index=True)
    target_label = Column(Text, nullable=True)
    model = Column(String(64), nullable=False, default="gemini-decision-1")
    status_code = Column(Integer, nullable=False, default=200)
    input_tokens = Column(Integer, nullable=False, default=0)
    question_count = Column(Integer, nullable=False, default=0)
    items_processed = Column(Integer, nullable=False, default=0)
    hits_count = Column(Integer, nullable=False, default=0)
    latency_ms = Column(Integer, nullable=False, default=0)
    error_detail = Column(Text, nullable=True)
    summary_json = Column(Text, nullable=True)

    __table_args__ = (
        Index('ix_decision_log_mod_ts', 'module_key', 'timestamp'),
    )


class DecisionEvaluation(Base):
    """
    Gemini Decisions API 모듈별 판정 결과 영속 저장소.
    - 중복 API 호출 방지, 신뢰도 기반 필터링, 수동/자동 DB 반영(applied) 추적에 사용됩니다.
    """
    __tablename__ = 'decision_evaluations'

    id = Column(Integer, primary_key=True, autoincrement=True)
    module_key = Column(String(64), nullable=False, index=True)
    entity_key = Column(String(512), nullable=False, index=True)
    folder_name = Column(Text, nullable=True, index=True)
    target_url = Column(Text, nullable=True)
    verdict = Column(String(64), nullable=True)
    confidence = Column(Float, nullable=True)
    score = Column(Float, nullable=True)
    applied = Column(Integer, nullable=False, default=0, index=True)  # 0: 대기, 1: 반영됨, -1: 무시됨
    payload_json = Column(Text, nullable=True)
    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)

    __table_args__ = (
        UniqueConstraint('module_key', 'entity_key', name='uq_decision_mod_entity'),
        Index('ix_decision_eval_mod_applied', 'module_key', 'applied'),
    )


class RemoteTocSnapshot(Base):
    """원격 연재처 목차 스냅샷 (#7 개고·서적화 삭제 감지기)."""
    __tablename__ = 'remote_toc_snapshots'

    id = Column(Integer, primary_key=True, autoincrement=True)
    folder_name = Column(Text, nullable=False, index=True)
    episode_key = Column(Text, nullable=False)
    episode_url = Column(Text, nullable=False)
    remote_title = Column(Text, nullable=False, default="")
    remote_updated_at = Column(Text, nullable=True)
    is_revised = Column(Integer, nullable=False, default=0)
    status = Column(String(24), nullable=False, default="present", index=True)  # present, revised, title_changed, missing, archived_missing
    first_seen_at = Column(BigInteger, nullable=False)
    last_seen_at = Column(BigInteger, nullable=False)
    revision_ack_at = Column(BigInteger, nullable=True)

    __table_args__ = (
        UniqueConstraint('folder_name', 'episode_key', name='uq_remote_toc_folder_ep'),
        Index('ix_remote_toc_folder_status', 'folder_name', 'status'),
    )


class IntegrityUndoLog(Base):
    """PID 밀림 복구 및 차분(Delta) 재번역 1클릭 Undo 스냅샷 로그."""
    __tablename__ = 'integrity_undo_logs'

    batch_id = Column(String(64), primary_key=True)
    action_type = Column(String(32), nullable=False, index=True)  # pid_shift, delta_retranslate
    folder_name = Column(Text, nullable=False, index=True)
    chapter_url = Column(Text, nullable=False)
    summary = Column(Text, nullable=False, default="")
    snapshot_json = Column(Text, nullable=False)
    created_at = Column(BigInteger, nullable=False, index=True)
    undone_at = Column(BigInteger, nullable=True)


