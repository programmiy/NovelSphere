<script lang="ts">
  import { apiGet, apiPost, type AppVersionInfo } from '../../lib/api';
  import { cyberDialog } from '../../lib/dialog';
  import { appStore } from '../../stores/app.svelte';
  import { toast } from '../../lib/toast.svelte';

  let dialogEl: HTMLDialogElement | undefined = $state();
  let info = $state<AppVersionInfo | null>(null);
  let versionInput = $state('');
  let buildInput = $state(1);
  let notesInput = $state('');
  let selectedFile = $state<File | null>(null);
  let uploadProgress = $state(0);
  let uploading = $state(false);
  let busy = $state(false);

  async function fetchInfo() {
    try {
      const data = await apiGet<AppVersionInfo>(`/api/app/version?t=${Date.now()}`);
      info = data;
      versionInput = data.base_version || '1.0.0';
      buildInput = data.build_number || 1;
      notesInput = data.release_notes || '';
    } catch (err) {
      toast.show(`앱 버전 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  }

  $effect(() => {
    const el = dialogEl;
    if (!el) return;
    if (appStore.appReleaseOpen && !el.open) {
      selectedFile = null;
      uploadProgress = 0;
      el.showModal();
      void fetchInfo();
    } else if (!appStore.appReleaseOpen && el.open) {
      el.close();
    }
  });

  async function bumpVersion() {
    busy = true;
    try {
      const data = await apiPost<AppVersionInfo>('/api/app/bump_version', {
        version: versionInput.trim(),
        build_number: buildInput + 1,
      });
      info = data;
      versionInput = data.base_version;
      buildInput = data.build_number;
      toast.show(`버전이 v${data.version} (Build #${data.build_number})로 갱신되었습니다.`, 'success');
    } catch (err) {
      toast.show(`버전 갱신 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      busy = false;
    }
  }

  async function saveNotes() {
    busy = true;
    try {
      await apiPost('/api/app/release_notes', { release_notes: notesInput.trim() });
      toast.show('릴리즈 노트가 저장되었습니다.', 'success');
    } catch (err) {
      toast.show(`저장 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      busy = false;
    }
  }

  async function broadcastUpdate() {
    busy = true;
    try {
      const res = await apiPost<{ version?: string }>('/api/app/broadcast_update');
      toast.show(`v${res.version || ''} OTA 업데이트 신호를 브로드캐스트했습니다.`, 'success');
    } catch (err) {
      toast.show(`브로드캐스트 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      busy = false;
    }
  }

  function onFileSelect(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const f = input.files?.[0];
    if (!f) return;
    if (!f.name.toLowerCase().endsWith('.apk')) {
      toast.show('.apk 파일만 업로드할 수 있습니다.', 'warning');
      return;
    }
    selectedFile = f;
  }

  function uploadApk() {
    if (!selectedFile || uploading) return;
    uploading = true;
    uploadProgress = 0;

    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/app/upload');
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');

    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable) {
        uploadProgress = Math.round((ev.loaded / ev.total) * 100);
      }
    };

    xhr.onload = () => {
      uploading = false;
      if (xhr.status >= 200 && xhr.status < 300) {
        uploadProgress = 100;
        selectedFile = null;
        toast.show('APK 바이너리가 성공적으로 업로드되었습니다!', 'success');
        void fetchInfo();
      } else {
        toast.show(`APK 업로드 실패 (HTTP ${xhr.status})`, 'error');
      }
    };

    xhr.onerror = () => {
      uploading = false;
      toast.show('APK 업로드 네트워크 오류', 'error');
    };

    xhr.send(selectedFile);
  }
</script>

<dialog
  bind:this={dialogEl}
  class="cyber-dialog"
  closedby="any"
  aria-labelledby="app-release-title"
  use:cyberDialog={{
    lightDismiss: true,
    onClose: () => {
      appStore.appReleaseOpen = false;
    },
  }}
>
  <header class="modal-head">
    <h1 id="app-release-title" class="font-hud">📱 모바일 앱 OTA 릴리즈 관리</h1>
    <button type="button" class="btn btn-xs btn-ghost" onclick={() => (appStore.appReleaseOpen = false)}>✕</button>
  </header>

  <div class="modal-body">
    {#if info}
      <div class="status-strip">
        <span class="cyber-badge badge-cyan">v{info.version}</span>
        <span class="cyber-badge badge-purple">Build #{info.build_number}</span>
        <span class="cyber-badge" class:badge-emerald={info.has_apk} class:badge-ruby={!info.has_apk}>
          {info.has_apk ? `APK 등록됨 (${(info.file_size / (1024 * 1024)).toFixed(1)} MB)` : 'APK 미등록'}
        </span>
        <button type="button" class="btn btn-xs btn-amber" disabled={busy} onclick={() => void broadcastUpdate()}>
          📡 업데이트 알림 전송
        </button>
      </div>
    {/if}

    <section class="rel-block">
      <h2 class="block-title font-hud">버전 &amp; 빌드 번호 범프</h2>
      <div class="bump-row">
        <input type="text" class="cyber-input font-mono" bind:value={versionInput} placeholder="1.8.8" />
        <input type="number" class="cyber-input font-mono" bind:value={buildInput} />
        <button type="button" class="btn btn-primary" disabled={busy} onclick={() => void bumpVersion()}>
          Build +1 범프
        </button>
      </div>
    </section>

    <section class="rel-block">
      <h2 class="block-title font-hud">릴리즈 노트</h2>
      <textarea class="cyber-textarea" rows={4} bind:value={notesInput} placeholder="변경 내역 입력..."></textarea>
      <div class="right-row">
        <button type="button" class="btn btn-sm btn-cyber" disabled={busy} onclick={() => void saveNotes()}>
          릴리즈 노트 저장
        </button>
      </div>
    </section>

    <section class="rel-block">
      <h2 class="block-title font-hud">APK 바이너리 업로드</h2>
      <div class="upload-row">
        <input type="file" accept=".apk" onchange={onFileSelect} />
        <button type="button" class="btn btn-sm btn-amber" disabled={!selectedFile || uploading} onclick={uploadApk}>
          {uploading ? `업로드 중 (${uploadProgress}%)` : 'APK 배포 업로드'}
        </button>
      </div>
      {#if uploading || uploadProgress > 0}
        <div class="prog-track">
          <div class="prog-fill" style:width={`${uploadProgress}%`}></div>
        </div>
      {/if}
    </section>
  </div>

  <footer class="modal-foot">
    <button type="button" class="btn" onclick={() => (appStore.appReleaseOpen = false)}>닫기</button>
  </footer>
</dialog>

<style>
  .modal-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 14px 18px;
    border-bottom: 1px solid var(--border-cyber);
    background: var(--surface-original);
  }

  .modal-head h1 {
    font-size: 16px;
    font-weight: 700;
  }

  .modal-body {
    padding: 18px;
    display: flex;
    flex-direction: column;
    gap: 16px;
    overflow-y: auto;
  }

  .status-strip {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .rel-block {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 12px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
  }

  .block-title {
    font-size: 12.5px;
    color: var(--text-muted);
  }

  .bump-row,
  .upload-row {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .bump-row .cyber-input {
    flex: 1;
    min-width: 110px;
  }

  .right-row {
    display: flex;
    justify-content: flex-end;
  }

  .prog-track {
    height: 6px;
    border-radius: 999px;
    background: var(--surface-original);
    overflow: hidden;
  }

  .prog-fill {
    height: 100%;
    background: var(--accent-cyan);
    transition: width 0.2s ease;
  }

  .modal-foot {
    padding: 12px 18px;
    border-top: 1px solid var(--border-subtle);
    display: flex;
    justify-content: flex-end;
  }
</style>
