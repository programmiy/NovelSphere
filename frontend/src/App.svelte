<script lang="ts">
  import { onMount } from 'svelte';
  import { router } from './lib/router.svelte';
  import { appStore } from './stores/app.svelte';
  import { translationsStore } from './stores/translations.svelte';
  import ParticleCanvas from './lib/fx/ParticleCanvas.svelte';
  import CyberRail from './components/shell/CyberRail.svelte';
  import TelemetryHud from './components/shell/TelemetryHud.svelte';
  import ToastHost from './components/shell/ToastHost.svelte';
  import CommandPalette from './components/modals/CommandPalette.svelte';
  import FindReplaceModal from './components/modals/FindReplaceModal.svelte';
  import AppReleaseModal from './components/modals/AppReleaseModal.svelte';
  import ConfirmDialog from './components/modals/ConfirmDialog.svelte';

  import TranslationsView from './views/TranslationsView.svelte';
  import AnalyticsView from './views/AnalyticsView.svelte';
  import UnclassifiedView from './views/UnclassifiedView.svelte';
  import RestoreView from './views/RestoreView.svelte';
  import HighlightsView from './views/HighlightsView.svelte';

  onMount(() => {
    void appStore.refreshTelemetry();
    if (Object.keys(translationsStore.treeFolders).length === 0) {
      void translationsStore.loadTreeSummary();
    }
    const stopSse = appStore.startSse();
    return () => {
      stopSse?.();
    };
  });
</script>

<ParticleCanvas />

<div class="v2-app-shell">
  <CyberRail />

  <div class="v2-main-column">
    <TelemetryHud />

    <main class="v2-workspace">
      {#if router.current === 'translations'}
        <TranslationsView />
      {:else if router.current === 'analytics'}
        <AnalyticsView />
      {:else if router.current === 'unclassified'}
        <UnclassifiedView />
      {:else if router.current === 'restore'}
        <RestoreView />
      {:else if router.current === 'highlights'}
        <HighlightsView />
      {/if}
    </main>
  </div>
</div>

<CommandPalette />
<FindReplaceModal />
<AppReleaseModal />
<ConfirmDialog />
<ToastHost />

<style>
  .v2-app-shell {
    position: relative;
    z-index: 1;
    width: 100vw;
    height: 100dvh;
    display: flex;
    overflow: hidden;
  }

  .v2-main-column {
    flex: 1;
    min-width: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .v2-workspace {
    flex: 1;
    min-height: 0;
    padding: 12px 14px;
    overflow: hidden;
  }
</style>
