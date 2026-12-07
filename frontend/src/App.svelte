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
  import BookSettingsDrawer from './components/modals/BookSettingsDrawer.svelte';
  import ConfirmDialog from './components/modals/ConfirmDialog.svelte';

  import TranslationsView from './views/TranslationsView.svelte';
  import AnalyticsView from './views/AnalyticsView.svelte';
  import UnclassifiedView from './views/UnclassifiedView.svelte';
  import RestoreView from './views/RestoreView.svelte';
  import HighlightsView from './views/HighlightsView.svelte';
  import IntegrityView from './views/IntegrityView.svelte';

  onMount(() => {
    const dl = router.consumeInitialDeeplink();
    if (dl.openStats === 'decisions') {
      appStore.analyticsInitialSource = 'decisions';
      router.navigate('analytics');
    } else if (dl.openStats) {
      router.navigate('analytics');
    } else if (dl.restoreTab) {
      appStore.restoreInitialTab = dl.restoreTab;
      router.navigate('restore');
    }

    void appStore.refreshTelemetry();
    const treeReady =
      Object.keys(translationsStore.treeFolders).length === 0
        ? translationsStore.loadTreeSummary()
        : Promise.resolve();

    if (dl.folder || dl.search) {
      router.navigate('translations');
      void treeReady.then(() => translationsStore.applyDeeplink(dl.folder, dl.search));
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
      {:else if router.current === 'integrity'}
        <IntegrityView />
      {/if}
    </main>
  </div>
</div>

<CommandPalette />
<FindReplaceModal />
<AppReleaseModal />
<BookSettingsDrawer />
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
