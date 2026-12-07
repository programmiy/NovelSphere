<script lang="ts">
  import { onMount } from 'svelte';
  import {
    apiGet,
    apiPost,
    type DeltaApplyResponse,
    type DeltaDiffResponse,
    type IntegrityDriftItem,
    type IntegrityScanResponse,
    type IntegrityShiftEpisode,
    type IntegrityUndoBatch,
    type IntegrityUndoResponse,
    type RevisionAlertItem,
    type RevisionAlertsResponse,
    type ShiftApplyResponse,
    type ShiftPreviewResponse,
    type VerifyDriftResponse,
    type VerifyDriftResultItem,
  } from '../lib/api';
  import { confirmStore } from '../lib/confirm.svelte';
  import { cyberDialog } from '../lib/dialog';
  import { cyberSound } from '../lib/fx/sound';
  import { router } from '../lib/router.svelte';
  import { toast } from '../lib/toast.svelte';
  import { appStore } from '../stores/app.svelte';
  import { translationsStore } from '../stores/translations.svelte';

  type IntegrityTab = 'drift' | 'shift' | 'revisions';
  type SeverityFilter = 'all' | 'critical' | 'high' | 'medium';
  type DeltaEngine = 'hdtrans' | 'gemini' | 'raw_only';

  let activeTab = $state<IntegrityTab>('drift');
  let selectedFolder = $state('');
  let severityFilter = $state<SeverityFilter>('all');

  let scanLoading = $state(false);
  let scanData = $state<IntegrityScanResponse | null>(null);
  let scanError = $state('');

  let selectedDriftIds = $state<number[]>([]);
  let editTexts = $state<Record<number, string>>({});
  let savingDriftId = $state<number | null>(null);
  let verifyingDecisions = $state(false);
  let decisionResults = $state<Record<number, VerifyDriftResultItem>>({});
  let whitelistBusy = $state(false);

  let includeAcked = $state(false);
  let revisionsLoading = $state(false);
  let revisionsData = $state<RevisionAlertsResponse | null>(null);
  let revisionsError = $state('');
  let evacuatingFolder = $state<string | null>(null);
  let ackBusyKey = $state<string | null>(null);

  let undoBatches = $state<IntegrityUndoBatch[]>([]);
  let undoBusyId = $state<string | null>(null);

  // PID Shift preview dialog state
  let shiftDialogEl: HTMLDialogElement | undefined = $state();
  let shiftPreviewOpen = $state(false);
  let shiftLoading = $state(false);
  let shiftApplying = $state(false);
  let shiftError = $state('');
  let shiftTarget = $state<IntegrityShiftEpisode | null>(null);
  let shiftOffset = $state(1);
  let shiftStartIdx = $state(0);
  let shiftEndIdxStr = $state('');
  let shiftShowAllRows = $state(false);
  let shiftPreviewData = $state<ShiftPreviewResponse | null>(null);

  // Delta diff dialog state
  let diffDialogEl: HTMLDialogElement | undefined = $state();
  let diffOpen = $state(false);
  let diffLoading = $state(false);
  let diffApplying = $state(false);
  let diffError = $state('');
  let diffAlertItem = $state<RevisionAlertItem | null>(null);
  let diffData = $state<DeltaDiffResponse | null>(null);
  let diffEngine = $state<DeltaEngine>('hdtrans');
  let selectedHunkIndices = $state<number[]>([]);
  let deleteRemoved = $state(false);
  let updateTitle = $state(false);

  const driftRows = $derived(scanData?.drifts ?? []);
  const shiftedRows = $derived(scanData?.shifted_chapters ?? []);
  const selectedDriftSet = $derived(new Set(selectedDriftIds));
  const selectedHunkSet = $derived(new Set(selectedHunkIndices));

  const folderOptions = $derived.by(() => {
    const names = new Set<string>(translationsStore.folders.map((f) => f.name));
    if (selectedFolder) names.add(selectedFolder);
    for (const b of revisionsData?.book_alerts ?? []) {
      if (b.folderName) names.add(b.folderName);
    }
    return Array.from(names).sort((a, b) => a.localeCompare(b, 'ko'));
  });

  const editableDiffHunks = $derived(
    (diffData?.hunks ?? []).filter((h) => h.op === 'replace' || h.op === 'insert' || h.op === 'delete')
  );

  const visibleShiftRows = $derived.by(() => {
    const rows = shiftPreviewData?.preview_rows ?? [];
    return shiftShowAllRows ? rows : rows.slice(0, 120);
  });

  $effect(() => {
    const initTab = appStore.integrityInitialTab;
    const initFolder = appStore.integrityInitialFolder;
    let folderChanged = false;
    if (initTab) {
      activeTab = initTab;
      appStore.integrityInitialTab = null;
    }
    if (initFolder !== null) {
      if (selectedFolder !== initFolder) {
        selectedFolder = initFolder;
        folderChanged = true;
      }
      appStore.integrityInitialFolder = null;
    }
    if (folderChanged) {
      void reloadAll(false);
    }
  });

  $effect(() => {
    const el = shiftDialogEl;
    if (!el) return;
    if (shiftPreviewOpen && !el.open) el.showModal();
    else if (!shiftPreviewOpen && el.open) el.close();
  });

  $effect(() => {
    const el = diffDialogEl;
    if (!el) return;
    if (diffOpen && !el.open) el.showModal();
    else if (!diffOpen && el.open) el.close();
  });

  onMount(() => {
    if (translationsStore.folders.length === 0) {
      void translationsStore.loadTreeSummary();
    }
    void reloadAll(false);
  });

  function formatTs(ts?: number | null): string {
    if (!ts) return '-';
    const ms = ts > 1e12 ? ts : ts * 1000;
    return new Date(ms).toLocaleString('ko-KR');
  }

  function driftDraftText(item: IntegrityDriftItem): string {
    return editTexts[item.id] ?? item.translated;
  }

  function setDriftDraft(id: number, value: string) {
    editTexts = { ...editTexts, [id]: value };
  }

  async function reloadAll(refreshScan = false) {
    await Promise.all([loadScan(refreshScan), loadRevisions(), loadUndoBatches()]);
  }

  async function loadScan(forceRefresh = false) {
    scanLoading = true;
    scanError = '';
    try {
      const qs = new URLSearchParams();
      if (selectedFolder) qs.set('folder_name', selectedFolder);
      if (forceRefresh) qs.set('refresh', 'true');
      qs.set('severity', severityFilter);
      qs.set('limit', '200');
      const res = await apiGet<IntegrityScanResponse>(`/api/integrity/scan?${qs.toString()}`);
      scanData = res;
      const validIds = new Set(res.drifts.map((d) => d.id));
      selectedDriftIds = selectedDriftIds.filter((id) => validIds.has(id));
    } catch (err) {
      scanError = err instanceof Error ? err.message : String(err);
      toast.show(`무결성 스캔 실패: ${scanError}`, 'error');
    } finally {
      scanLoading = false;
    }
  }

  async function loadRevisions() {
    revisionsLoading = true;
    revisionsError = '';
    try {
      const qs = new URLSearchParams();
      if (selectedFolder) qs.set('folder_name', selectedFolder);
      if (includeAcked) qs.set('include_acked', 'true');
      const res = await apiGet<RevisionAlertsResponse>(`/api/revisions/alerts?${qs.toString()}`);
      revisionsData = res;
      appStore.revisionAlertCount = Number(res.summary?.total || 0);
    } catch (err) {
      revisionsError = err instanceof Error ? err.message : String(err);
      toast.show(`개고·삭제 경보 조회 실패: ${revisionsError}`, 'error');
    } finally {
      revisionsLoading = false;
    }
  }

  async function loadUndoBatches() {
    try {
      const res = await apiGet<{ batches?: IntegrityUndoBatch[] }>('/api/integrity/undo-batches?limit=20');
      undoBatches = res.batches ?? [];
    } catch {
      // silent
    }
  }

  function handleFolderChange(e: Event) {
    selectedFolder = (e.currentTarget as HTMLSelectElement).value;
    selectedDriftIds = [];
    void reloadAll(false);
  }

  function handleSeverityChange(next: SeverityFilter) {
    severityFilter = next;
    cyberSound.play('click');
    void loadScan(false);
  }

  function toggleDriftSelect(id: number) {
    if (selectedDriftSet.has(id)) {
      selectedDriftIds = selectedDriftIds.filter((x) => x !== id);
    } else {
      selectedDriftIds = [...selectedDriftIds, id];
    }
  }

  function selectTop20Drifts() {
    selectedDriftIds = driftRows.slice(0, 20).map((d) => d.id);
    cyberSound.play('click');
  }

  async function verifySelectedDecisions() {
    if (selectedDriftIds.length === 0) {
      toast.show('먼저 검증할 수치 오기 항목을 선택하세요.', 'warning');
      return;
    }
    if (selectedDriftIds.length > 20) {
      toast.show('Decisions 일괄 검증은 1회 최대 20건까지만 요청할 수 있습니다.', 'warning');
      return;
    }
    verifyingDecisions = true;
    try {
      const res = await apiPost<VerifyDriftResponse>('/api/integrity/verify-decisions', {
        translation_ids: selectedDriftIds,
      });
      const nextMap = { ...decisionResults };
      for (const r of res.results || []) {
        nextMap[r.translation_id] = r;
      }
      decisionResults = nextMap;
      toast.show(`Decisions 검증 완료 (${res.verified_count}건)`, 'success');
    } catch (err) {
      toast.show(`Decisions 검증 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      verifyingDecisions = false;
    }
  }

  async function saveDriftInline(item: IntegrityDriftItem) {
    const nextTranslated = driftDraftText(item);
    savingDriftId = item.id;
    try {
      await apiPost('/translations/upsert', [
        {
          url: item.url,
          pid: item.pid,
          original: item.original,
          translated: nextTranslated,
          folderName: item.folderName === '미분류' ? null : item.folderName,
          title: item.title,
        },
      ]);
      toast.show(`${item.pid} 번역문이 저장되었습니다.`, 'success');
      await loadScan(true);
    } catch (err) {
      toast.show(`저장 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      savingDriftId = null;
    }
  }

  async function whitelistDrifts(ids: number[]) {
    if (ids.length === 0) {
      toast.show('화이트리스트에 등록할 항목을 선택하세요.', 'warning');
      return;
    }
    whitelistBusy = true;
    try {
      await apiPost('/api/integrity/whitelist', { ids });
      toast.show(`${ids.length}건이 정상 예외(화이트리스트)에 등록되었습니다.`, 'success');
      selectedDriftIds = selectedDriftIds.filter((id) => !ids.includes(id));
      await Promise.all([loadScan(true), appStore.refreshTelemetry()]);
    } catch (err) {
      toast.show(`화이트리스트 등록 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      whitelistBusy = false;
    }
  }

  function jumpToEditor(folderName: string, url: string, pid: string) {
    cyberSound.play('click');
    translationsStore.pendingHighlightPid = pid;
    router.navigate('translations');
    void translationsStore.selectEpisode(folderName, url);
  }

  // PID Shift handlers
  async function openShiftPreview(item: IntegrityShiftEpisode, overrideOffset?: number) {
    const offset = overrideOffset ?? (item.recommended_offset || 1);
    shiftTarget = item;
    shiftOffset = offset;
    if (overrideOffset === undefined) {
      shiftStartIdx = item.start_idx ?? 0;
      shiftEndIdxStr = '';
      shiftShowAllRows = false;
    }
    shiftPreviewOpen = true;
    shiftLoading = true;
    shiftError = '';
    try {
      const qs = new URLSearchParams({
        folder_name: item.folderName,
        url: item.url,
        offset: String(offset),
      });
      shiftPreviewData = await apiGet<ShiftPreviewResponse>(`/api/integrity/shift/preview?${qs.toString()}`);
    } catch (err) {
      shiftError = err instanceof Error ? err.message : String(err);
      shiftPreviewData = null;
    } finally {
      shiftLoading = false;
    }
  }

  async function applyShiftFix() {
    if (!shiftTarget || shiftOffset === 0) return;
    if (shiftPreviewData?.is_reviewed) {
      toast.show('검수 완료 잠금된 회차는 정렬 복구를 적용할 수 없습니다.', 'warning');
      return;
    }
    const endParsed = shiftEndIdxStr.trim() === '' ? null : Number(shiftEndIdxStr.trim());
    const ok = await confirmStore.ask({
      title: 'PID 밀림 회전 복구 적용',
      message: `'${shiftTarget.title || shiftTarget.url}'의 [${shiftStartIdx}..${endParsed ?? '끝'}] 구간을 offset=${shiftOffset > 0 ? `+${shiftOffset}` : shiftOffset} 회전 복구하시겠습니까? (적용 후 1클릭 Undo 가능)`,
      confirmText: '정렬 복구 적용',
      danger: true,
    });
    if (!ok) return;

    shiftApplying = true;
    try {
      const res = await apiPost<ShiftApplyResponse>('/api/integrity/shift/apply', {
        folder_name: shiftTarget.folderName,
        url: shiftTarget.url,
        offset: shiftOffset,
        start_idx: shiftStartIdx,
        end_idx: Number.isFinite(endParsed as number) ? endParsed : null,
      });
      toast.show(`정렬 복구 완료 (${res.changed_count}행 수정 · ${res.batch_id})`, 'success');
      shiftPreviewOpen = false;
      await Promise.all([loadScan(true), loadUndoBatches()]);
    } catch (err) {
      toast.show(`정렬 복구 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      shiftApplying = false;
    }
  }

  // Revision Sentinel handlers
  async function evacuateFolder(folderName: string, overviewUrl?: string | null) {
    const ok = await confirmStore.ask({
      title: '긴급 0-RPD 원문 피난 수집',
      message: `'${folderName}'의 미수집 원문 회차를 0-RPD 원문 수집기로 즉시 백업합니다. (기본: 검열 서재 자동 편입 안 함)`,
      confirmText: '원문 피난 시작',
      danger: false,
    });
    if (!ok) return;

    evacuatingFolder = folderName;
    try {
      const res = await apiPost<{ message?: string; task_id?: string }>('/api/revisions/evacuate', {
        folder_name: folderName,
        overview_url: overviewUrl || undefined,
        register_manual: false,
      });
      toast.show(res.message || `'${folderName}' 긴급 0-RPD 원문 피난을 시작했습니다.`, 'success');
    } catch (err) {
      toast.show(`원문 피난 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      evacuatingFolder = null;
    }
  }

  async function ackAlerts(opts: { ids?: number[]; folder_name?: string }) {
    const key = opts.ids ? `id:${opts.ids.join(',')}` : `folder:${opts.folder_name || 'all'}`;
    ackBusyKey = key;
    try {
      await apiPost('/api/revisions/ack', opts);
      toast.show('경보 확인 처리되었습니다.', 'success');
      await Promise.all([loadRevisions(), appStore.refreshSummaryLight()]);
    } catch (err) {
      toast.show(`확인 처리 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      ackBusyKey = null;
    }
  }

  async function openDeltaDiff(item: RevisionAlertItem) {
    diffAlertItem = item;
    diffOpen = true;
    diffLoading = true;
    diffError = '';
    diffData = null;
    deleteRemoved = false;
    updateTitle = false;
    try {
      const res = await apiPost<DeltaDiffResponse>('/api/revisions/diff', {
        folder_name: item.folder_name,
        episode_url: item.episode_url,
      });
      diffData = res;
      diffEngine = res.hdtrans_available ? 'hdtrans' : 'gemini';
      updateTitle = Boolean(res.remote_title && res.remote_title !== res.local_title);
      selectedHunkIndices = res.hunks
        .filter((h) => h.op === 'replace' || h.op === 'insert' || h.op === 'delete')
        .map((h) => h.hunk_index);
    } catch (err) {
      diffError = err instanceof Error ? err.message : String(err);
    } finally {
      diffLoading = false;
    }
  }

  function toggleHunkIndex(hIdx: number) {
    if (selectedHunkSet.has(hIdx)) {
      selectedHunkIndices = selectedHunkIndices.filter((i) => i !== hIdx);
    } else {
      selectedHunkIndices = [...selectedHunkIndices, hIdx];
    }
  }

  function selectAllEditableHunks() {
    selectedHunkIndices = editableDiffHunks.map((h) => h.hunk_index);
  }

  function clearEditableHunks() {
    selectedHunkIndices = [];
  }

  async function applyDeltaDiff() {
    if (!diffAlertItem || !diffData) return;
    if (diffData.is_reviewed) {
      toast.show('검수 완료 잠금된 회차는 차분 반영을 실행할 수 없습니다.', 'warning');
      return;
    }
    const ok = await confirmStore.ask({
      title: '차분(Delta) 재번역 반영',
      message: `엔진 '${diffEngine}' 모드로 선택된 ${selectedHunkIndices.length}개 차분 Hunk를 반영하시겠습니까? (미변경 ${diffData.counts.equal}행 100% 보존 · Undo 지원)`,
      confirmText: '차분 반영 실행',
      danger: deleteRemoved,
    });
    if (!ok) return;

    diffApplying = true;
    try {
      const res = await apiPost<DeltaApplyResponse>('/api/revisions/apply-delta', {
        folder_name: diffAlertItem.folder_name,
        episode_url: diffAlertItem.episode_url,
        engine: diffEngine,
        selected_hunk_indices: selectedHunkIndices,
        delete_removed: deleteRemoved,
        update_title: updateTitle,
      });
      toast.show(
        `차분 반영 완료 (${res.engine} · 갱신 ${res.updated_count} / 추가 ${res.inserted_count} / 절감 ${res.saved_ratio_pct}%)`,
        'success'
      );
      diffOpen = false;
      await Promise.all([loadScan(true), loadRevisions(), loadUndoBatches(), appStore.refreshSummaryLight()]);
    } catch (err) {
      toast.show(`차분 반영 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      diffApplying = false;
    }
  }

  async function runUndoBatch(batch: IntegrityUndoBatch) {
    const ok = await confirmStore.ask({
      title: '무결성/차분 작업 1클릭 되돌리기',
      message: `배치 '${batch.summary}' (${batch.batch_id})를 적용 전 상태로 복원하시겠습니까?`,
      confirmText: '원복 실행',
      danger: true,
    });
    if (!ok) return;

    undoBusyId = batch.batch_id;
    try {
      const endpoint =
        batch.action_type === 'pid_shift'
          ? `/api/integrity/shift/undo/${encodeURIComponent(batch.batch_id)}`
          : `/api/revisions/undo/${encodeURIComponent(batch.batch_id)}`;
      const res = await apiPost<IntegrityUndoResponse>(endpoint);
      toast.show(`원복 완료 (${res.restored_count}행 복원 · ${res.batch_id})`, 'success');
      await Promise.all([loadScan(true), loadRevisions(), loadUndoBatches(), appStore.refreshSummaryLight()]);
    } catch (err) {
      toast.show(`되돌리기 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      undoBusyId = null;
    }
  }
</script>

<div class="integrity-page">
  <header class="cyber-panel int-header">
    <div class="title-block">
      <div class="title-row">
        <span class="material-icons title-icon">radar</span>
        <h1 class="font-hud">무결성 레이더 · 개고·삭제 감시</h1>
        <span class="cyber-badge badge-cyan">0-RPD SCANNER</span>
      </div>
      <div class="kpi-strip font-mono">
        {#if scanData}
          <span class="cyber-badge badge-blue">스캔 {scanData.scanned_rows.toLocaleString()}행 · {scanData.scanned_chapters}화 ({scanData.scan_ms}ms)</span>
          <span class="cyber-badge badge-ruby">치명 {scanData.summary.critical}</span>
          <span class="cyber-badge badge-amber">높음 {scanData.summary.high}</span>
          <span class="cyber-badge badge-cyan">중간 {scanData.summary.medium}</span>
          <span class="cyber-badge badge-purple">PID 밀림 {scanData.summary.shifted_episodes}화</span>
        {/if}
        {#if revisionsData}
          <span class="cyber-badge badge-ruby">삭제/개고 {revisionsData.summary.total}건</span>
        {/if}
      </div>
    </div>

    <div class="header-controls">
      <select class="cyber-select folder-select" value={selectedFolder} onchange={handleFolderChange} aria-label="작품 필터">
        <option value="">전체 서재 ({folderOptions.length}작품)</option>
        {#each folderOptions as fname (fname)}
          <option value={fname}>{fname}</option>
        {/each}
      </select>
      <button type="button" class="btn btn-sm btn-cyber" disabled={scanLoading || revisionsLoading} onclick={() => void reloadAll(true)}>
        <span class="material-icons ico-sm">refresh</span>
        {scanLoading ? '스캔 중...' : '강제 재스캔'}
      </button>
    </div>
  </header>

  {#if undoBatches.length > 0}
    <section class="cyber-panel undo-bar" aria-label="최근 무결성·차분 복구 Undo 이력">
      <div class="undo-title font-hud">
        <span class="material-icons ico-sm">history</span>
        최근 복구·차분 배치 ({undoBatches.length})
      </div>
      <div class="undo-list">
        {#each undoBatches.slice(0, 6) as batch (batch.batch_id)}
          <div class="undo-chip">
            <span class="cyber-badge {batch.action_type === 'pid_shift' ? 'badge-purple' : 'badge-amber'}">
              {batch.action_type === 'pid_shift' ? 'PID' : 'DELTA'}
            </span>
            <span class="undo-summary" title={`${batch.summary} (${formatTs(batch.created_at)})`}>
              {batch.summary}
            </span>
            <button
              type="button"
              class="btn btn-xs btn-danger"
              disabled={undoBusyId === batch.batch_id}
              onclick={() => void runUndoBatch(batch)}
            >
              {undoBusyId === batch.batch_id ? '복원 중...' : '1클릭 Undo'}
            </button>
          </div>
        {/each}
      </div>
    </section>
  {/if}

  <div class="tab-bar" role="tablist" aria-label="무결성 레이더 섹션">
    <button
      type="button"
      role="tab"
      aria-selected={activeTab === 'drift'}
      class="btn btn-sm {activeTab === 'drift' ? 'btn-primary' : 'btn-ghost'}"
      onclick={() => {
        cyberSound.play('click');
        activeTab = 'drift';
      }}
    >
      <span class="material-icons ico-sm">calculate</span>
      수치·단위 오기 ({scanData?.summary.total_drifts ?? 0})
    </button>
    <button
      type="button"
      role="tab"
      aria-selected={activeTab === 'shift'}
      class="btn btn-sm {activeTab === 'shift' ? 'btn-primary' : 'btn-ghost'}"
      onclick={() => {
        cyberSound.play('click');
        activeTab = 'shift';
      }}
    >
      <span class="material-icons ico-sm">swap_vert</span>
      PID 밀림 ({scanData?.summary.shifted_episodes ?? 0})
    </button>
    <button
      type="button"
      role="tab"
      aria-selected={activeTab === 'revisions'}
      class="btn btn-sm {activeTab === 'revisions' ? 'btn-primary' : 'btn-ghost'}"
      onclick={() => {
        cyberSound.play('click');
        activeTab = 'revisions';
      }}
    >
      <span class="material-icons ico-sm">sync_problem</span>
      개고·삭제 감시 ({revisionsData?.summary.total ?? 0})
    </button>
  </div>

  <section class="tab-body">
    {#if activeTab === 'drift'}
      <div class="cyber-panel toolbar-row">
        <div class="sev-filters">
          {#each [
            { k: 'all', lbl: '전체' },
            { k: 'critical', lbl: '치명' },
            { k: 'high', lbl: '높음' },
            { k: 'medium', lbl: '중간' },
          ] as opt (opt.k)}
            <button
              type="button"
              class="btn btn-xs {severityFilter === opt.k ? 'btn-cyber' : 'btn-ghost'}"
              onclick={() => handleSeverityChange(opt.k as SeverityFilter)}
            >
              {opt.lbl}
            </button>
          {/each}
          <span class="meta-note font-mono">
            표시 {driftRows.length} / {scanData?.filtered_total ?? 0}건
          </span>
        </div>

        <div class="bulk-actions">
          <button type="button" class="btn btn-xs" onclick={selectTop20Drifts} disabled={driftRows.length === 0}>
            상위 20건 선택
          </button>
          <button type="button" class="btn btn-xs btn-ghost" onclick={() => (selectedDriftIds = [])} disabled={selectedDriftIds.length === 0}>
            선택 해제 ({selectedDriftIds.length})
          </button>
          <button
            type="button"
            class="btn btn-xs btn-purple"
            disabled={verifyingDecisions || selectedDriftIds.length === 0 || selectedDriftIds.length > 20}
            onclick={() => void verifySelectedDecisions()}
          >
            {verifyingDecisions ? 'Decisions 검증 중...' : `🤖 선택 항목 Decisions 검증 (${selectedDriftIds.length}/20)`}
          </button>
          <button
            type="button"
            class="btn btn-xs btn-emerald"
            disabled={whitelistBusy || selectedDriftIds.length === 0}
            onclick={() => void whitelistDrifts(selectedDriftIds)}
          >
            선택 화이트리스트
          </button>
        </div>
      </div>

      {#if scanError}
        <div class="cyber-panel empty-msg error-text">{scanError}</div>
      {:else if scanLoading && !scanData}
        <div class="cyber-panel empty-msg">전 서재 수치·단위 오기를 스캔하고 있습니다...</div>
      {:else if driftRows.length === 0}
        <div class="cyber-panel empty-msg">탐지된 수치·단위 오기 의심 문단이 없습니다.</div>
      {:else}
        <div class="cards-stack">
          {#each driftRows as item (item.id)}
            {@const dec = decisionResults[item.id]}
            <article class="cyber-panel drift-card">
              <div class="drift-top">
                <label class="chk-wrap">
                  <input
                    type="checkbox"
                    checked={selectedDriftSet.has(item.id)}
                    onchange={() => toggleDriftSelect(item.id)}
                  />
                  <span class="cyber-badge {item.severity === 'critical' ? 'badge-ruby' : item.severity === 'high' ? 'badge-amber' : 'badge-cyan'}">
                    {item.severity.toUpperCase()} · {item.drift_type}
                  </span>
                </label>
                <span class="book-ref" title={item.url}>
                  <strong>{item.folderName}</strong> · {item.title} · <code class="font-mono">{item.pid}</code>
                </span>
                {#if dec}
                  <span class="cyber-badge {dec.verdict === 'confirmed_drift' ? 'badge-ruby' : dec.verdict === 'false_positive' ? 'badge-emerald' : 'badge-amber'}">
                    Decisions: {dec.verdict} ({Math.round(dec.confidence * 100)}%)
                  </span>
                {/if}
                <div class="row-actions">
                  <button type="button" class="btn btn-xs" onclick={() => jumpToEditor(item.folderName, item.url, item.pid)}>
                    편집기로 이동
                  </button>
                  <button
                    type="button"
                    class="btn btn-xs btn-emerald"
                    disabled={whitelistBusy}
                    onclick={() => void whitelistDrifts([item.id])}
                  >
                    화이트리스트
                  </button>
                </div>
              </div>

              <div class="drift-reason font-mono">
                {item.reason} · 원문 수치 [{item.original_numbers.join(', ')}] ↔ 번역 수치 [{item.translated_numbers.join(', ')}]
              </div>

              <div class="drift-compare">
                <div class="orig-box font-jp">{item.original}</div>
                <div class="edit-box">
                  <textarea
                    class="cyber-textarea"
                    rows="2"
                    value={driftDraftText(item)}
                    oninput={(e) => setDriftDraft(item.id, (e.currentTarget as HTMLTextAreaElement).value)}
                  ></textarea>
                  <button
                    type="button"
                    class="btn btn-xs btn-primary"
                    disabled={savingDriftId === item.id}
                    onclick={() => void saveDriftInline(item)}
                  >
                    {savingDriftId === item.id ? '저장 중...' : '저장'}
                  </button>
                </div>
              </div>
            </article>
          {/each}
        </div>
      {/if}
    {:else if activeTab === 'shift'}
      {#if shiftedRows.length === 0}
        <div class="cyber-panel empty-msg">PID 밀림이 의심되는 회차가 없습니다.</div>
      {:else}
        <div class="cyber-panel table-wrap">
          <table class="cyber-table">
            <thead>
              <tr>
                <th>작품 / 회차</th>
                <th>추천 Offset</th>
                <th>대사 일치율</th>
                <th>강한 불일치</th>
                <th>행 수 (시작 위치)</th>
                <th>작업</th>
              </tr>
            </thead>
            <tbody>
              {#each shiftedRows as ep (`${ep.folderName}::${ep.url}`)}
                <tr>
                  <td>
                    <div class="cell-main">{ep.title || ep.url}</div>
                    <div class="cell-sub font-mono">{ep.folderName} · {ep.url}</div>
                  </td>
                  <td>
                    <span class="cyber-badge badge-purple font-mono">
                      {ep.recommended_offset > 0 ? `+${ep.recommended_offset}` : ep.recommended_offset}칸
                    </span>
                  </td>
                  <td class="font-mono">
                    {Math.round((ep.base_dlg_acc || 0) * 100)}% → <strong>{Math.round((ep.best_dlg_acc || 0) * 100)}%</strong>
                  </td>
                  <td class="font-mono">{ep.strong_mismatches}행</td>
                  <td class="font-mono">{ep.total_rows}행 (idx {ep.start_idx})</td>
                  <td>
                    <div class="row-actions">
                      <button type="button" class="btn btn-xs btn-cyber" onclick={() => void openShiftPreview(ep)}>
                        좌우 대조 미리보기
                      </button>
                      <button type="button" class="btn btn-xs" onclick={() => jumpToEditor(ep.folderName, ep.url, 'p1')}>
                        편집기
                      </button>
                    </div>
                  </td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      {/if}
    {:else}
      <div class="cyber-panel toolbar-row">
        <div class="sev-filters">
          <label class="chk-wrap">
            <input
              type="checkbox"
              checked={includeAcked}
              onchange={(e) => {
                includeAcked = (e.currentTarget as HTMLInputElement).checked;
                void loadRevisions();
              }}
            />
            <span>확인 완료된 알림도 함께 보기</span>
          </label>
        </div>
        {#if revisionsData && revisionsData.items.length > 0}
          <button
            type="button"
            class="btn btn-xs btn-ghost"
            disabled={ackBusyKey !== null}
            onclick={() => void ackAlerts(selectedFolder ? { folder_name: selectedFolder } : { ids: revisionsData!.items.map((i) => i.id) })}
          >
            {selectedFolder ? `'${selectedFolder}' 전체 확인 처리` : '표시된 경보 전체 확인 처리'}
          </button>
        {/if}
      </div>

      {#if (revisionsData?.book_alerts ?? []).length > 0}
        <section class="book-alerts-grid">
          {#each revisionsData!.book_alerts as ba (ba.folderName)}
            <article class="cyber-panel book-alert-card">
              <div class="ba-head">
                <strong>{ba.folderName}</strong>
                <div class="ba-badges">
                  {#if Number(ba.takedown_alert || 0) === 1}
                    <span class="cyber-badge badge-ruby">404/410 삭제 경보</span>
                  {/if}
                  {#if (ba.missing_episodes_count || 0) > 0}
                    <span class="cyber-badge badge-ruby">누락 {ba.missing_episodes_count}화</span>
                  {/if}
                  {#if (ba.revised_episodes_count || 0) > 0}
                    <span class="cyber-badge badge-amber">개고 {ba.revised_episodes_count}화</span>
                  {/if}
                </div>
              </div>
              <div class="ba-meta font-mono">최근 감시: {formatTs(ba.last_checked_at)}</div>
              <div class="row-actions">
                <button
                  type="button"
                  class="btn btn-xs btn-danger"
                  disabled={evacuatingFolder === ba.folderName}
                  onclick={() => void evacuateFolder(ba.folderName, ba.overview_url)}
                >
                  {evacuatingFolder === ba.folderName ? '피난 요청 중...' : '🛡️ 긴급 0-RPD 원문 피난'}
                </button>
                <button
                  type="button"
                  class="btn btn-xs btn-ghost"
                  disabled={ackBusyKey === `folder:${ba.folderName}`}
                  onclick={() => void ackAlerts({ folder_name: ba.folderName })}
                >
                  작품 확인 처리
                </button>
              </div>
            </article>
          {/each}
        </section>
      {/if}

      {#if revisionsError}
        <div class="cyber-panel empty-msg error-text">{revisionsError}</div>
      {:else if revisionsLoading && !revisionsData}
        <div class="cyber-panel empty-msg">원격 개고·삭제 알림을 조회 중입니다...</div>
      {:else if (revisionsData?.items ?? []).length === 0}
        <div class="cyber-panel empty-msg">감지된 회차 개고·제목 변경·누락 경보가 없습니다.</div>
      {:else}
        <div class="cyber-panel table-wrap">
          <table class="cyber-table">
            <thead>
              <tr>
                <th>상태</th>
                <th>작품 / 원격 회차 제목</th>
                <th>감지 시각</th>
                <th>작업</th>
              </tr>
            </thead>
            <tbody>
              {#each revisionsData!.items as al (al.id)}
                <tr>
                  <td>
                    <span
                      class="cyber-badge {al.status === 'missing'
                        ? 'badge-ruby'
                        : al.status === 'revised'
                          ? 'badge-amber'
                          : al.status === 'title_changed'
                            ? 'badge-cyan'
                            : 'badge-emerald'}"
                    >
                      {al.status}
                    </span>
                  </td>
                  <td>
                    <div class="cell-main">
                      <strong>{al.folder_name}</strong> · {al.remote_title || al.episode_url}
                    </div>
                    <div class="cell-sub font-mono">
                      <a href={al.episode_url} target="_blank" rel="noopener noreferrer">{al.episode_url}</a>
                    </div>
                  </td>
                  <td class="font-mono">{formatTs(al.last_seen_at)}</td>
                  <td>
                    <div class="row-actions">
                      {#if al.status === 'revised' || al.status === 'title_changed'}
                        <button type="button" class="btn btn-xs btn-cyber" onclick={() => void openDeltaDiff(al)}>
                          차분 Diff 비교
                        </button>
                      {/if}
                      <button
                        type="button"
                        class="btn btn-xs btn-ghost"
                        disabled={ackBusyKey === `id:${al.id}`}
                        onclick={() => void ackAlerts({ ids: [al.id] })}
                      >
                        확인 처리
                      </button>
                    </div>
                  </td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      {/if}
    {/if}
  </section>
</div>

<!-- PID Shift Preview Native Dialog -->
<dialog
  bind:this={shiftDialogEl}
  class="cyber-dialog dialog-wide"
  use:cyberDialog={{
    lightDismiss: true,
    onClose: () => {
      shiftPreviewOpen = false;
    },
  }}
>
  <div class="dlg-head">
    <div>
      <h2 class="font-hud">PID 밀림 좌우 대조 미리보기</h2>
      {#if shiftTarget}
        <div class="cell-sub font-mono">{shiftTarget.folderName} · {shiftTarget.title || shiftTarget.url}</div>
      {/if}
    </div>
    <button type="button" class="btn btn-xs btn-ghost" onclick={() => (shiftPreviewOpen = false)}>닫기</button>
  </div>

  <div class="dlg-controls">
    <label class="inline-field">
      <span>Offset:</span>
      <select
        class="cyber-select compact-input"
        value={String(shiftOffset)}
        onchange={(e) => {
          const next = Number((e.currentTarget as HTMLSelectElement).value);
          if (shiftTarget) void openShiftPreview(shiftTarget, next);
        }}
      >
        {#each [-5, -4, -3, -2, -1, 1, 2, 3, 4, 5] as off (off)}
          <option value={String(off)}>{off > 0 ? `+${off}` : off}칸</option>
        {/each}
      </select>
    </label>
    <label class="inline-field">
      <span>시작 idx:</span>
      <input type="number" min="0" class="cyber-input compact-input" bind:value={shiftStartIdx} />
    </label>
    <label class="inline-field">
      <span>끝 idx (선택):</span>
      <input type="text" placeholder="끝까지" class="cyber-input compact-input" bind:value={shiftEndIdxStr} />
    </label>
    {#if shiftPreviewData?.is_reviewed}
      <span class="cyber-badge badge-ruby">🔒 검수 완료 잠금 회차 (수정 불가)</span>
    {/if}
  </div>

  {#if shiftPreviewData}
    <div class="stats-bar font-mono">
      <span>적용 전 대사일치: {Math.round(shiftPreviewData.before_stats.dlg_acc * 100)}% (평균유사 {shiftPreviewData.before_stats.avg_struct})</span>
      <span>→</span>
      <strong>적용 후 대사일치: {Math.round(shiftPreviewData.after_stats.dlg_acc * 100)}% (평균유사 {shiftPreviewData.after_stats.avg_struct})</strong>
      <span>· 전체 {shiftPreviewData.total_rows}행</span>
    </div>
  {/if}

  <div class="dlg-body">
    {#if shiftLoading}
      <div class="empty-msg">미리보기를 불러오는 중입니다...</div>
    {:else if shiftError}
      <div class="empty-msg error-text">{shiftError}</div>
    {:else if shiftPreviewData}
      <table class="cyber-table preview-table">
        <thead>
          <tr>
            <th># / PID</th>
            <th>일본어 원문</th>
            <th>적용 전 번역</th>
            <th>적용 후 번역 ({shiftOffset > 0 ? `+${shiftOffset}` : shiftOffset})</th>
          </tr>
        </thead>
        <tbody>
          {#each visibleShiftRows as r (r.id)}
            <tr class:is-changed={r.before_translated !== r.after_translated}>
              <td class="font-mono">{r.index}<br />{r.pid}</td>
              <td class="font-jp">{r.original}</td>
              <td>{r.before_translated}</td>
              <td class="after-col">{r.after_translated || '(빈 행)'}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      {#if !shiftShowAllRows && shiftPreviewData.preview_rows.length > 120}
        <div class="show-more-bar">
          <button type="button" class="btn btn-xs" onclick={() => (shiftShowAllRows = true)}>
            나머지 {shiftPreviewData.preview_rows.length - 120}행 모두 보기
          </button>
        </div>
      {/if}
    {/if}
  </div>

  <div class="dlg-foot">
    <button type="button" class="btn btn-sm btn-ghost" onclick={() => (shiftPreviewOpen = false)}>취소</button>
    <button
      type="button"
      class="btn btn-sm btn-danger"
      disabled={shiftApplying || shiftLoading || !shiftPreviewData || shiftPreviewData.is_reviewed}
      onclick={() => void applyShiftFix()}
    >
      {shiftApplying ? '적용 중...' : '정렬 복구 적용'}
    </button>
  </div>
</dialog>

<!-- Delta Diff & Retranslation Native Dialog -->
<dialog
  bind:this={diffDialogEl}
  class="cyber-dialog dialog-wide"
  use:cyberDialog={{
    lightDismiss: true,
    onClose: () => {
      diffOpen = false;
    },
  }}
>
  <div class="dlg-head">
    <div>
      <h2 class="font-hud">원격 개고 본문 차분(Delta) 비교 &amp; 재번역</h2>
      {#if diffAlertItem}
        <div class="cell-sub font-mono">{diffAlertItem.folder_name} · {diffData?.remote_title || diffAlertItem.remote_title}</div>
      {/if}
    </div>
    <button type="button" class="btn btn-xs btn-ghost" onclick={() => (diffOpen = false)}>닫기</button>
  </div>

  {#if diffLoading}
    <div class="dlg-body"><div class="empty-msg">원격 원문을 크롤링해 문단 Diff를 계산하고 있습니다 (0 RPD)...</div></div>
  {:else if diffError}
    <div class="dlg-body"><div class="empty-msg error-text">{diffError}</div></div>
  {:else if diffData}
    <div class="stats-bar font-mono">
      <span class="cyber-badge badge-emerald">동일 보존 {diffData.counts.equal}</span>
      <span class="cyber-badge badge-amber">수정 {diffData.counts.replace}</span>
      <span class="cyber-badge badge-cyan">신규 {diffData.counts.insert}</span>
      <span class="cyber-badge badge-ruby">삭제 {diffData.counts.delete}</span>
      <span>· 변경 원문 {diffData.changed_jp_chars}자 · 예상 RPD {diffData.estimated_rpd_calls} · <strong>{diffData.saved_ratio_pct}% 보존</strong></span>
      {#if diffData.is_reviewed}
        <span class="cyber-badge badge-ruby">🔒 검수 완료 잠금됨</span>
      {/if}
    </div>

    <div class="dlg-controls diff-controls">
      <div class="engine-group">
        <label class="chk-wrap">
          <input type="radio" name="delta_engine" value="hdtrans" disabled={!diffData.hdtrans_available} bind:group={diffEngine} />
          <span>hdTrans 로컬 (0 RPD){diffData.hdtrans_available ? '' : ' [미설치]'}</span>
        </label>
        <label class="chk-wrap">
          <input type="radio" name="delta_engine" value="gemini" bind:group={diffEngine} />
          <span>Gemini (예상 {diffData.estimated_rpd_calls} RPD)</span>
        </label>
        <label class="chk-wrap">
          <input type="radio" name="delta_engine" value="raw_only" bind:group={diffEngine} />
          <span>원문만 반영 (0 RPD)</span>
        </label>
      </div>

      <div class="diff-opts">
        <label class="chk-wrap">
          <input type="checkbox" bind:checked={deleteRemoved} />
          <span>원격 삭제 문단 휴지통 이동</span>
        </label>
        {#if diffData.remote_title && diffData.remote_title !== diffData.local_title}
          <label class="chk-wrap">
            <input type="checkbox" bind:checked={updateTitle} />
            <span>회차 제목도 원격 제목으로 업데이트</span>
          </label>
        {/if}
        <button type="button" class="btn btn-xs" onclick={selectAllEditableHunks}>변경 Hunk 전체선택</button>
        <button type="button" class="btn btn-xs btn-ghost" onclick={clearEditableHunks}>선택해제</button>
      </div>
    </div>

    <div class="dlg-body">
      {#if editableDiffHunks.length === 0}
        <div class="empty-msg">본문 문단은 완전히 동일합니다. (제목 변경 또는 PID 재정렬만 확인)</div>
      {:else}
        <div class="hunk-list">
          {#each editableDiffHunks as h (h.hunk_index)}
            <div class="hunk-card">
              <div class="hunk-head">
                <label class="chk-wrap">
                  <input
                    type="checkbox"
                    checked={selectedHunkSet.has(h.hunk_index)}
                    onchange={() => toggleHunkIndex(h.hunk_index)}
                  />
                  <span class="cyber-badge {h.op === 'replace' ? 'badge-amber' : h.op === 'insert' ? 'badge-cyan' : 'badge-ruby'}">
                    {h.op.toUpperCase()}
                  </span>
                </label>
                <span class="font-mono">
                  {h.local_pid || '(신규)'} → {h.remote_pid || '(삭제)'} · 유사도 {Math.round(h.similarity * 100)}%
                </span>
              </div>
              <div class="hunk-cols">
                <div>
                  <div class="col-lbl font-hud">로컬 기존 원문 / 번역</div>
                  <div class="orig-box font-jp">{h.local_original || '(없음)'}</div>
                  {#if h.local_translated}
                    <div class="trans-prev">{h.local_translated}</div>
                  {/if}
                </div>
                <div>
                  <div class="col-lbl font-hud">원격 개정 원문</div>
                  <div class="orig-box font-jp">{h.remote_original || '(원격에서 삭제됨)'}</div>
                </div>
              </div>
            </div>
          {/each}
        </div>
      {/if}

      <details class="equal-details">
        <summary>미변경 보존 문단 ({diffData.counts.equal}개) 펼치기 / 접기</summary>
        <div class="equal-list font-mono">
          {#each diffData.hunks.filter((h) => h.op === 'equal').slice(0, 100) as eh (eh.hunk_index)}
            <div class="equal-row">[{eh.local_pid}→{eh.remote_pid}] {eh.local_original}</div>
          {/each}
        </div>
      </details>
    </div>

    <div class="dlg-foot">
      <span class="meta-note font-mono">선택된 변경 Hunk: {selectedHunkIndices.length}개</span>
      <button type="button" class="btn btn-sm btn-ghost" onclick={() => (diffOpen = false)}>취소</button>
      <button
        type="button"
        class="btn btn-sm btn-primary"
        disabled={diffApplying || diffData.is_reviewed}
        onclick={() => void applyDeltaDiff()}
      >
        {diffApplying ? '차분 반영 중...' : '차분 반영 실행'}
      </button>
    </div>
  {/if}
</dialog>

<style>
  .integrity-page {
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding: 14px 18px 28px;
    height: 100%;
    overflow-y: auto;
  }

  .int-header {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 16px;
  }

  .title-block {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .title-row {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .title-row h1 {
    margin: 0;
    font-size: 16px;
    font-weight: 700;
  }

  .title-icon {
    color: var(--accent-cyan);
    font-size: 20px;
  }

  .ico-sm {
    font-size: 15px;
  }

  .kpi-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .header-controls {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .folder-select {
    width: 240px;
  }

  .undo-bar {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 10px 14px;
  }

  .undo-title {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--text-secondary);
  }

  .undo-list {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .undo-chip {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 4px 8px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
    max-width: 440px;
  }

  .undo-summary {
    font-size: 12px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .tab-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .tab-body {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .toolbar-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 10px 14px;
  }

  .sev-filters,
  .bulk-actions,
  .row-actions,
  .ba-badges,
  .engine-group,
  .diff-opts {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
  }

  .meta-note {
    font-size: 12px;
    color: var(--text-secondary);
  }

  .cards-stack {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .drift-card {
    padding: 11px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .drift-top {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }

  .drift-top .row-actions {
    margin-left: auto;
  }

  .book-ref {
    font-size: 13px;
    color: var(--text-primary);
  }

  .drift-reason {
    font-size: 12px;
    color: var(--accent-amber);
  }

  .drift-compare {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
    gap: 10px;
  }

  .orig-box {
    padding: 8px 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-original);
    border: 1px solid var(--border-subtle);
    font-size: 13px;
    white-space: pre-wrap;
    word-break: break-word;
  }

  .edit-box {
    display: flex;
    gap: 8px;
    align-items: flex-start;
  }

  .edit-box textarea {
    flex: 1;
    min-height: 54px;
  }

  .chk-wrap {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12.5px;
    cursor: pointer;
  }

  .table-wrap {
    overflow-x: auto;
    padding: 6px;
  }

  .cyber-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
  }

  .cyber-table th,
  .cyber-table td {
    text-align: left;
    padding: 9px 10px;
    border-bottom: 1px solid var(--border-subtle);
    vertical-align: top;
  }

  .cyber-table th {
    font-size: 11.5px;
    color: var(--text-secondary);
    font-family: var(--font-hud);
  }

  .cell-main {
    font-weight: 600;
  }

  .cell-sub {
    font-size: 11.5px;
    color: var(--text-secondary);
    word-break: break-all;
  }

  .book-alerts-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(310px, 1fr));
    gap: 10px;
  }

  .book-alert-card {
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .ba-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 8px;
  }

  .ba-meta {
    font-size: 11.5px;
    color: var(--text-secondary);
  }

  .empty-msg {
    padding: 26px 16px;
    text-align: center;
    font-size: 13px;
    color: var(--text-secondary);
  }

  .error-text {
    color: var(--accent-ruby);
  }

  /* Native Dialog layout */
  .dlg-head,
  .dlg-controls,
  .stats-bar,
  .dlg-foot {
    padding: 12px 16px;
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }

  .dlg-head h2 {
    margin: 0;
    font-size: 15px;
  }

  .dlg-foot {
    border-bottom: 0;
    border-top: 1px solid var(--border-subtle);
    justify-content: flex-end;
  }

  .dlg-controls,
  .stats-bar {
    justify-content: flex-start;
    font-size: 12.5px;
  }

  .inline-field {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12.5px;
  }

  .compact-input {
    width: 110px;
    padding: 4px 8px;
  }

  .dlg-body {
    padding: 12px 16px;
    overflow-y: auto;
    max-height: 60dvh;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .preview-table tr.is-changed {
    background: color-mix(in srgb, var(--accent-cyan) 7%, transparent);
  }

  .after-col {
    color: var(--accent-cyan);
  }

  .show-more-bar {
    display: flex;
    justify-content: center;
    padding: 8px 0;
  }

  .hunk-list {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .hunk-card {
    padding: 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .hunk-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
  }

  .hunk-cols {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }

  .col-lbl {
    font-size: 11px;
    color: var(--text-secondary);
    margin-bottom: 4px;
  }

  .trans-prev {
    margin-top: 6px;
    padding: 6px 8px;
    border-radius: var(--radius-sm);
    background: var(--surface-panel);
    font-size: 12.5px;
  }

  .equal-details {
    margin-top: 6px;
    padding: 8px 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    font-size: 12px;
  }

  .equal-list {
    margin-top: 8px;
    display: flex;
    flex-direction: column;
    gap: 4px;
    max-height: 220px;
    overflow-y: auto;
  }

  .equal-row {
    color: var(--text-secondary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  @media (max-width: 820px) {
    .drift-compare,
    .hunk-cols {
      grid-template-columns: 1fr;
    }
  }
</style>
