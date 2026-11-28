<script lang="ts">
  import { onMount } from 'svelte';
  import { translationsStore } from '../stores/translations.svelte';
  import NovelExplorerPane from '../components/translations/NovelExplorerPane.svelte';
  import EpisodeEditorPane from '../components/translations/EpisodeEditorPane.svelte';
  import BulkActionBar from '../components/translations/BulkActionBar.svelte';
  import SimilarDock from '../components/translations/SimilarDock.svelte';

  onMount(() => {
    if (Object.keys(translationsStore.treeFolders).length === 0 && !translationsStore.isLoadingTree) {
      void translationsStore.loadTreeSummary();
    }
  });
</script>

<div class="translations-workspace">
  <div class="master-detail-split">
    <NovelExplorerPane />
    <EpisodeEditorPane />
  </div>
  <BulkActionBar />
  <SimilarDock />
</div>

<style>
  .translations-workspace {
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 10px;
    overflow: hidden;
  }

  .master-detail-split {
    flex: 1;
    min-height: 0;
    display: flex;
    gap: 12px;
    overflow: hidden;
  }
</style>
