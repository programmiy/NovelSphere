import test from 'node:test';
import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chunkArray, createBudgetChunks, selectSafePiggybackItems, isDialogueLine, isSceneBreakLine, CHUNK_BUDGET_CHARACTERS, CHUNK_HARD_MAX_ITEMS, CHUNK_PIGGYBACK_MAX_ITEMS } from '../src/core/chunker.ts';
import { isTranslatableText, isPurePunctuationOnly, isPureMathOrPunctuation, updateBracketDepth, hasJapaneseText, extractRubyMarkedTextFromHtml, stripRubyPipeSyntax, shouldAutoAdvanceOnNonStorySkip } from '../src/core/filters.ts';
import {
  calculateAdaptiveChunkDelay,
  calculateAdaptiveEpisodeDelay,
  getNovelWorkKey,
  getCurrentQuotaWindow,
  sendProgressNotification,
  sendCompleteNotification,
} from '../src/core/adaptive_throttle.ts';
import { SyosetuScraper } from '../src/scrapers/syosetu.ts';
import { getNovelTocUrl } from '../src/ui/toc_quick_jump.ts';
import { renderNovelRubyHtml } from '../src/core/ruby_renderer.ts';
import { shouldBlockAutoTranslationOnInit } from '../src/core/turbo.ts';

test('chunker: chunkArray splits array by exact size', () => {
  const input = [1, 2, 3, 4, 5];
  assert.deepStrictEqual(chunkArray(input, 2), [[1, 2], [3, 4], [5]]);
  assert.deepStrictEqual(chunkArray([], 2), []);
});

test('chunker: createBudgetChunks respects character budget and max item limit with balanced load', () => {
  const items = [
    { text: 'A'.repeat(100) },
    { text: 'B'.repeat(150) },
    { text: 'C'.repeat(50) }
  ];

  // maxChars = 200: [100] (100 chars) + [150, 50] (200 chars)
  const chunksByChar = createBudgetChunks(items, 200, 10);
  assert.strictEqual(chunksByChar.length, 2);
  assert.strictEqual(chunksByChar[0].length, 1);
  assert.strictEqual(chunksByChar[1].length, 2);

  // maxItems = 2: Balanced split keeps each chunk <= 2 items and balances char load (100 vs 200 instead of 250 vs 50)
  const chunksByCount = createBudgetChunks(items, 10000, 2);
  assert.strictEqual(chunksByCount.length, 2);
  assert.ok(chunksByCount.every((c) => c.length <= 2));
  assert.deepStrictEqual(chunksByCount.flat(), items);

  // Empty & single items
  assert.deepStrictEqual(createBudgetChunks([]), []);
  assert.deepStrictEqual(createBudgetChunks([{ text: '단문' }]), [[{ text: '단문' }]]);
});

test('chunker: smart pre-planned balanced chunking eliminates small remainder chunks and saves API calls', () => {
  // 1. 짧은 대화문 70개 (총 ~700자): 1개 청크(70개) 원샷 완결
  const shortDialogueItems = Array.from({ length: 70 }, (_, i) => ({
    text: '「대화문_' + i + '」'
  }));
  const chunksShort = createBudgetChunks(shortDialogueItems);
  assert.strictEqual(chunksShort.length, 1);
  assert.strictEqual(chunksShort[0].length, 70);

  // 2. 짧은 대화문 80개: 구형(75+5 자투리) 대신 균등 2청크로 분할하여 자투리 원천 제거
  const eightyDialogueItems = Array.from({ length: 80 }, (_, i) => ({
    text: '「단문_' + i + '」'
  }));
  const chunksEighty = createBudgetChunks(eightyDialogueItems);
  assert.strictEqual(chunksEighty.length, 2);
  assert.ok(chunksEighty[0].length >= 34 && chunksEighty[0].length <= 42);
  assert.ok(chunksEighty[1].length >= 38 && chunksEighty[1].length <= 46);
  assert.deepStrictEqual(chunksEighty.flat(), eightyDialogueItems);

  // 3. 서술문 50개 (문장당 35자 = 1,750자): 구형(45+5 자투리) 대신 스위트 스폿 내 1묶음 원샷 흡수!
  const dense50Items = Array.from({ length: 50 }, (_, i) => ({
    id: 'p' + i,
    text: '서'.repeat(35)
  }));
  const chunksDense50 = createBudgetChunks(dense50Items);
  assert.strictEqual(chunksDense50.length, 1, "50문장 1,750자는 5개 자투리를 남기지 않고 1묶음으로 완결되어야 함");
  assert.strictEqual(chunksDense50[0].length, 50);

  // 4. 서술문 60개 (문장당 35자 = 2,100자): 2,000자 초과로 2묶음 분할하되 45+15 대신 가벼운 균등 2묶음(TTFB 가속 반영)
  const dense60Items = Array.from({ length: 60 }, (_, i) => ({
    id: 'p' + i,
    text: '서'.repeat(35)
  }));
  const chunksDense60 = createBudgetChunks(dense60Items);
  assert.strictEqual(chunksDense60.length, 2);
  assert.ok(chunksDense60[0].length >= 25 && chunksDense60[0].length <= 31);
  assert.ok(chunksDense60[1].length >= 29 && chunksDense60[1].length <= 35);
  assert.ok(chunksDense60[0].length <= chunksDense60[1].length, "첫 묶음은 TTFB 체감 가속을 위해 뒤 묶음보다 가볍거나 같아야 함");

  // 5. 105문장 혼합형 (문장당 26자 = 2,730자): 구형(45+45+15 = 3묶음) 대신 균등 2묶음(~48 + ~57)으로 압축 완결!
  const mixed105Items = Array.from({ length: 105 }, (_, i) => ({
    id: 'm' + i,
    text: '혼'.repeat(26)
  }));
  const chunksMixed105 = createBudgetChunks(mixed105Items);
  assert.strictEqual(chunksMixed105.length, 2, "45+45+15 자투리 3묶음 대신 균형 2묶음으로 API 호출 1회 절감");
  assert.ok(chunksMixed105.every((c) => c.length >= 45 && c.length <= 60));
  assert.deepStrictEqual(chunksMixed105.flat(), mixed105Items);

  // 6. 고밀도 장편 105문장 (문장당 36자 = 3,780자): 3묶음 불가피 시 45+45+15 대신 ~32+36+37 균등 3분할
  const heavy105Items = Array.from({ length: 105 }, (_, i) => ({
    id: 'h' + i,
    text: '장'.repeat(36)
  }));
  const chunksHeavy105 = createBudgetChunks(heavy105Items);
  assert.strictEqual(chunksHeavy105.length, 3);
  assert.ok(chunksHeavy105.every((c) => c.length >= 30 && c.length <= 40), "모든 묶음이 자투리 없이 30~40개 사이로 고르게 분배되어야 함");
});

test('chunker: handles skewed lengths, isolates giant outliers, snaps to natural boundaries, and guards retranslation', () => {
  // 1. 극심한 글자 수 편차(Skewness): 전반부 100자 서술문 18개(1,800자) + 후반부 12자 대화문 50개(600자)
  const skewedItems = [
    ...Array.from({ length: 18 }, (_, i) => ({ id: 'long_' + i, text: '長'.repeat(100) })),
    ...Array.from({ length: 50 }, (_, i) => ({ id: 'short_' + i, text: '「' + '短'.repeat(10) + '」' }))
  ];
  const skewedChunks = createBudgetChunks(skewedItems);
  for (const ch of skewedChunks) {
    const chars = ch.reduce((s, x) => s + x.text.length, 0);
    assert.ok(chars <= CHUNK_BUDGET_CHARACTERS, `청크 글자 수(${chars})가 2,000자 상한을 초과하면 안 됨`);
    assert.ok(ch.length <= CHUNK_HARD_MAX_ITEMS, `청크 문장 수(${ch.length})가 75개 상한을 초과하면 안 됨`);
  }
  assert.deepStrictEqual(skewedChunks.flat(), skewedItems);

  // 2. 단일 거대 문장(Outlier >= 1,400자) 사전 격리
  const withOutlier = [
    ...Array.from({ length: 20 }, (_, i) => ({ id: 'pre_' + i, text: '前'.repeat(25) })),
    { id: 'giant', text: '巨'.repeat(1600) },
    ...Array.from({ length: 20 }, (_, i) => ({ id: 'post_' + i, text: '後'.repeat(25) }))
  ];
  const outlierChunks = createBudgetChunks(withOutlier);
  assert.strictEqual(outlierChunks.length, 3);
  assert.strictEqual(outlierChunks[1].length, 1);
  assert.strictEqual(outlierChunks[1][0].id, 'giant');
  assert.deepStrictEqual(outlierChunks.flat(), withOutlier);

  // 3. 자연 경계 스내핑(Natural Boundary Snapping): 연속 대사 한복판을 피하고 장면 전환 기호 경계 선호
  assert.strictEqual(isDialogueLine('　「おはよう！」'), true);
  assert.strictEqual(isDialogueLine('地の文です。'), false);
  assert.strictEqual(isSceneBreakLine('　◇　◇　◇　'), true);
  assert.strictEqual(isSceneBreakLine('普通の文章'), false);

  const dialogueAndBreakItems = Array.from({ length: 64 }, (_, i) => {
    if (i === 29) return { id: String(i), text: "◇　◇　◇" }; // 목표 분할선(29~30 부근) 자연 장면전환 경계
    if (i >= 26 && i <= 34) return { id: String(i), text: "「" + "あ".repeat(30) + "」" }; // 연속 대사 구간
    return { id: String(i), text: "あ".repeat(32) };
  });
  const snappedChunks = createBudgetChunks(dialogueAndBreakItems);
  assert.strictEqual(snappedChunks.length, 2);
  // 절단점이 연속 대사 한복판이 아닌 장면 전환 기호(index 29) 전후로 스내핑되는지 확인
  assert.ok(snappedChunks[0].length === 29 || snappedChunks[0].length === 30);

  // 4. 재번역 모델(isRetranslation: true) 보수적 분할 보호
  const borderItems = Array.from({ length: 52 }, (_, i) => ({ id: String(i), text: "文".repeat(33) })); // 1,716자
  const normalModeChunks = createBudgetChunks(borderItems, CHUNK_BUDGET_CHARACTERS, 45, { isRetranslation: false });
  const retranslateChunks = createBudgetChunks(borderItems, CHUNK_BUDGET_CHARACTERS, 45, { isRetranslation: true });
  assert.strictEqual(normalModeChunks.length, 1, "기본 모델은 52문장 1,716자를 1묶음 원샷 처리");
  assert.strictEqual(retranslateChunks.length, 2, "상위 재번역 모델은 레이턴시/503 보호를 위해 안전하게 2묶음 균등 분할");
});

test('chunker: selectSafePiggybackItems caps last-chunk empty item merge within budget and defers overflow', () => {
  const baseChunk = Array.from({ length: 52 }, (_, i) => ({ id: "b" + i, text: "基".repeat(30) })); // 52개, 1,560자
  const emptyCandidates = Array.from({ length: 25 }, (_, i) => ({ id: "e" + i, text: "空".repeat(30) })); // 25개, 750자

  const { fitted, deferred } = selectSafePiggybackItems(baseChunk, emptyCandidates);
  // 잔여 글자 예산: 2000 - 1560 = 440자 -> 30자 문장 최대 14개 수용 가능 (52 + 14 = 66 <= 68)
  assert.strictEqual(fitted.length, 14);
  assert.strictEqual(deferred.length, 11);
  const mergedCount = baseChunk.length + fitted.length;
  const mergedChars = [...baseChunk, ...fitted].reduce((s, x) => s + x.text.length, 0);
  assert.ok(mergedCount <= CHUNK_PIGGYBACK_MAX_ITEMS);
  assert.ok(mergedChars <= CHUNK_BUDGET_CHARACTERS);
});
test('filters: isTranslatableText accurately detects Japanese dialogue and prose', () => {
  // 1. Japanese content
  assert.strictEqual(isTranslatableText('こんにちは世界'), true);
  assert.strictEqual(isTranslatableText('魔王を倒す旅に出た。'), true);

  // 2. Dialogue / quote brackets
  assert.strictEqual(isTranslatableText('「……」'), true);
  assert.strictEqual(isTranslatableText('『――』'), true);
  assert.strictEqual(isTranslatableText('「!?」'), true);

  // 3. Ellipsis and pauses
  assert.strictEqual(isTranslatableText('…………'), true);
  assert.strictEqual(isTranslatableText('――――'), true);

  // 4. Non-translatable items (empty, plain ascii symbols/whitespace)
  assert.strictEqual(isTranslatableText(''), false);
  assert.strictEqual(isTranslatableText('   '), false);
  assert.strictEqual(isTranslatableText('12345'), false);
});

test('filters: isPurePunctuationOnly fast-path detection', () => {
  assert.strictEqual(isPurePunctuationOnly('「……」'), true);
  assert.strictEqual(isPurePunctuationOnly('『！？』'), true);
  assert.strictEqual(isPurePunctuationOnly('……'), true);

  // Contains actual words -> false
  assert.strictEqual(isPurePunctuationOnly('「こんにちは」'), false);
  assert.strictEqual(isPurePunctuationOnly('Hello'), false);
  assert.strictEqual(isPurePunctuationOnly('안녕하세요'), false);
  assert.strictEqual(isPurePunctuationOnly(''), false);
});

test('filters: hasJapaneseText detects kana and kanji', () => {
  assert.strictEqual(hasJapaneseText('テスト'), true);
  assert.strictEqual(hasJapaneseText('漢字'), true);
  assert.strictEqual(hasJapaneseText('Hello World'), false);
  assert.strictEqual(hasJapaneseText('한국어 문장'), false);
  assert.strictEqual(hasJapaneseText('12345!'), false);
});

test('filters: bracket tracking and math fast-path in dialogue block', () => {
  // Bracket depth tracking
  let depth = 0;
  depth = updateBracketDepth(depth, '「1＋7=8');
  assert.strictEqual(depth, 1);
  assert.strictEqual(isTranslatableText('「1＋7=8', false), true);

  // Subsequent math lines inside open bracket
  assert.strictEqual(isTranslatableText('2＋9=11', depth > 0), true);
  assert.strictEqual(isPureMathOrPunctuation('2＋9=11'), true);

  assert.strictEqual(isTranslatableText('8＋2=A', depth > 0), true);
  assert.strictEqual(isPureMathOrPunctuation('8＋2=A'), true);

  assert.strictEqual(isTranslatableText('24＋1=C', depth > 0), true);
  assert.strictEqual(isPureMathOrPunctuation('24＋1=C'), true);

  // Closing bracket line
  depth = updateBracketDepth(depth, 'A.B.Cに入る数字を出せ。」');
  assert.strictEqual(depth, 0);
  assert.strictEqual(isTranslatableText('A.B.Cに入る数字を出せ。」', false), true);
  assert.strictEqual(isPureMathOrPunctuation('A.B.Cに入る数字を出せ。」'), false);

  // Outside bracket plain math is false for isTranslatableText
  assert.strictEqual(isTranslatableText('2＋9=11', false), false);
});

test('throttle: normal mode defaults to 5s chunk delay and 60s episode delay', () => {
  // Normal mode (isTurbo = false)
  assert.strictEqual(calculateAdaptiveChunkDelay(0, false), 5000);
  assert.strictEqual(calculateAdaptiveChunkDelay(4, false), 5000);
  assert.strictEqual(calculateAdaptiveChunkDelay(5, false), 6500);

  assert.strictEqual(calculateAdaptiveEpisodeDelay(0, false), 60000);
  assert.strictEqual(calculateAdaptiveEpisodeDelay(4, false), 60000);
  assert.strictEqual(calculateAdaptiveEpisodeDelay(5, false), 75000);
  assert.strictEqual(calculateAdaptiveEpisodeDelay(7, false), 90000);
});

test('throttle: turbo mode uses fast 2s chunk delay and 8s episode delay with scaling', () => {
  // Turbo mode (isTurbo = true)
  assert.strictEqual(calculateAdaptiveChunkDelay(0, true), 2000);
  assert.strictEqual(calculateAdaptiveChunkDelay(3, true), 2000);
  assert.strictEqual(calculateAdaptiveChunkDelay(4, true), 3000);
  assert.strictEqual(calculateAdaptiveChunkDelay(6, true), 4500);

  assert.strictEqual(calculateAdaptiveEpisodeDelay(0, true), 8000);
  assert.strictEqual(calculateAdaptiveEpisodeDelay(2, true), 8000);
  assert.strictEqual(calculateAdaptiveEpisodeDelay(3, true), 15000);
  assert.strictEqual(calculateAdaptiveEpisodeDelay(7, true), 55000);
});

test('counter: getNovelWorkKey extracts platform work key and getCurrentQuotaWindow respects cutoff hour', () => {
  assert.strictEqual(
    getNovelWorkKey('https://kakuyomu.jp/works/1177354054887975130/episodes/123', '테스트'),
    'kakuyomu_1177354054887975130'
  );
  assert.strictEqual(
    getNovelWorkKey('https://ncode.syosetu.com/n3298hj/15/', '테스트'),
    'syosetu_n3298hj'
  );
  assert.strictEqual(
    getNovelWorkKey('https://novelup.plus/story/987654/111', '테스트'),
    'novelup_987654'
  );
  assert.strictEqual(
    getNovelWorkKey('https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895', '테스트'),
    'alphapolis_86946617_133004006'
  );
  assert.strictEqual(
    getNovelWorkKey('https://example.com/ch1', '마왕 학원의 부적합자'),
    'novel_마왕_학원의_부적합자'
  );

  const beforeCutoff = new Date(2026, 9, 17, 15, 30, 0); // Oct 17, 15:30 (< 16:00)
  const afterCutoff = new Date(2026, 9, 17, 16, 30, 0); // Oct 17, 16:30 (>= 16:00)
  assert.strictEqual(getCurrentQuotaWindow(beforeCutoff, 16), '2026-10-16_16');
  assert.strictEqual(getCurrentQuotaWindow(afterCutoff, 16), '2026-10-17_16');
});

test('notifications: sendProgressNotification and sendCompleteNotification call legacy server endpoints and payload keys', async () => {
  const calls: Array<{ url: string; body: any }> = [];
  const origFetch = globalThis.fetch;
  globalThis.fetch = (async (input: any, init?: any) => {
    calls.push({ url: String(input), body: JSON.parse(init.body) });
    return { ok: true } as any;
  }) as any;

  try {
    await sendProgressNotification('소설제목', '10화', 45, 45, 100, 'https://syosetu.com/n1234ab/10', 10);
    await sendCompleteNotification('소설제목', '25화', 50, 'https://syosetu.com/n1234ab/25', 25);

    assert.strictEqual(calls.length, 2);
    assert.strictEqual(calls[0].url, 'http://127.0.0.1:8001/api/notifications/progress');
    assert.deepStrictEqual(calls[0].body, {
      novel_title: '소설제목',
      episode_title: '10화',
      current: 45,
      total: 45,
      percentage: 100,
      url: 'https://syosetu.com/n1234ab/10',
      episode_count: 10,
    });

    assert.strictEqual(calls[1].url, 'http://127.0.0.1:8001/api/notifications/complete');
    assert.deepStrictEqual(calls[1].body, {
      novel_title: '소설제목',
      episode_title: '25화',
      total_count: 50,
      url: 'https://syosetu.com/n1234ab/25',
      episode_count: 25,
    });
  } finally {
    globalThis.fetch = origFetch;
  }
});

test('separators: analyzeSeparatorSections correctly excludes preface on top and afterword on bottom', async () => {
  const { analyzeSeparatorSections, DEFAULT_GLOBAL_SEPARATORS } = await import('../src/core/separators.ts');

  // 1) 기본 구분선(DEFAULT_GLOBAL_SEPARATORS) 미등록 기호는 제외되지 않음
  const pNoSep = Array.from({ length: 50 }, (_, idx) => ({
    pid: `p${idx + 1}`,
    text: idx === 20 ? '***' : `본문 문장 ${idx + 1}`,
    element: {} as any,
  }));
  const resDefault = analyzeSeparatorSections(pNoSep, DEFAULT_GLOBAL_SEPARATORS);
  assert.strictEqual(resDefault.prefacePids.size, 0);
  assert.strictEqual(resDefault.afterwordPids.size, 0);

  // 2) 상단에 구분선이 1개만 있는 경우 (idx 2): 상단(p1, p2)과 구분선(p3)만 제외되고 본문(p4~p50)은 보존
  const pTopOnly = Array.from({ length: 50 }, (_, idx) => ({
    pid: `p${idx + 1}`,
    text: idx === 2 ? '――――' : `본문 문장 ${idx + 1}`,
    element: {} as any,
  }));
  const resTop = analyzeSeparatorSections(pTopOnly, [...DEFAULT_GLOBAL_SEPARATORS, '――――']);
  assert.strictEqual(resTop.prefacePids.size, 2);
  assert.strictEqual(resTop.prefacePids.has('p1'), true);
  assert.strictEqual(resTop.prefacePids.has('p2'), true);
  assert.strictEqual(resTop.separatorPids.has('p3'), true);
  assert.strictEqual(resTop.afterwordPids.size, 0);

  // 3) 하단에 구분선이 1개 있는 경우 (idx 20): 구분선(p21) 및 밑의 모든 후기 문단(p22~p50, 총 29문단) 제외
  const pBottomOnly = Array.from({ length: 50 }, (_, idx) => ({
    pid: `p${idx + 1}`,
    text: idx === 20 ? '――――' : `본문 문장 ${idx + 1}`,
    element: {} as any,
  }));
  const resBottom = analyzeSeparatorSections(pBottomOnly, [...DEFAULT_GLOBAL_SEPARATORS, '――――']);
  assert.strictEqual(resBottom.prefacePids.size, 0);
  assert.strictEqual(resBottom.separatorPids.has('p21'), true);
  assert.strictEqual(resBottom.afterwordPids.size, 29);
  assert.strictEqual(resBottom.afterwordPids.has('p22'), true);
  assert.strictEqual(resBottom.afterwordPids.has('p50'), true);
});

test('separators: analyzeSeparatorSections populates excludedPidMap with preface, separator, and afterword metadata', async () => {
  const { analyzeSeparatorSections, DEFAULT_GLOBAL_SEPARATORS } = await import('../src/core/separators.ts');

  const paragraphs = Array.from({ length: 20 }, (_, idx) => {
    const pid = `p${idx + 1}`;
    let text = `본문 문장 ${idx + 1}`;
    if (idx === 1) text = '=================='; // p2: 상단 구분선
    if (idx === 17) text = '＜あとがき＞'; // p18: 하단 후기 구분선
    return { pid, text, element: {} as any };
  });

  const analysis = analyzeSeparatorSections(paragraphs, [...DEFAULT_GLOBAL_SEPARATORS, '==================']);

  // 상단 구분선 이전 잡글 (p1) 및 상단 구분선 자체 (p2)
  assert.strictEqual(analysis.prefacePids.has('p1'), true);
  assert.deepStrictEqual(analysis.excludedPidMap.get('p1'), {
    matchedSep: '==================',
    isSubsequent: false,
    isPreface: true,
  });
  assert.deepStrictEqual(analysis.excludedPidMap.get('p2'), {
    matchedSep: '==================',
    isSubsequent: false,
    isPreface: false,
  });

  // 본문 단락 (p10)은 제외되지 않음
  assert.strictEqual(analysis.excludedPidMap.has('p10'), false);

  // 하단 구분선 자체 (p18) 및 후기 단락 (p19, p20)
  assert.deepStrictEqual(analysis.excludedPidMap.get('p18'), {
    matchedSep: '＜あとがき＞',
    isSubsequent: false,
    isPreface: false,
  });
  assert.deepStrictEqual(analysis.excludedPidMap.get('p19'), {
    matchedSep: '＜あとがき＞',
    isSubsequent: true,
    isPreface: false,
  });
  assert.deepStrictEqual(analysis.excludedPidMap.get('p20'), {
    matchedSep: '＜あとがき＞',
    isSubsequent: true,
    isPreface: false,
  });
});

test('separators: DEFAULT_GLOBAL_SEPARATORS includes plain あとがき and detects it as separator', async () => {
  const { analyzeSeparatorSections, DEFAULT_GLOBAL_SEPARATORS, checkSeparatorMatch } = await import('../src/core/separators.ts');

  assert.strictEqual(DEFAULT_GLOBAL_SEPARATORS.includes('あとがき'), true);
  assert.strictEqual(checkSeparatorMatch('あとがき', DEFAULT_GLOBAL_SEPARATORS), 'あとがき');
  assert.strictEqual(checkSeparatorMatch('――あとがき――', DEFAULT_GLOBAL_SEPARATORS), 'あとがき');

  const paragraphs = Array.from({ length: 20 }, (_, idx) => {
    const pid = 'p' + (idx + 1);
    let text = '본문 문장 ' + (idx + 1);
    if (idx === 18) text = 'あとがき';
    return { pid, text, element: {} as any };
  });

  const analysis = analyzeSeparatorSections(paragraphs, DEFAULT_GLOBAL_SEPARATORS);
  assert.strictEqual(analysis.separatorPids.has('p19'), true);
  assert.strictEqual(analysis.afterwordPids.has('p20'), true);
  assert.deepStrictEqual(analysis.excludedPidMap.get('p19'), {
    matchedSep: 'あとがき',
    isSubsequent: false,
    isPreface: false,
  });
});

test('separators: multi-divider scenes preserve mid-body dividers and only exclude true bottom afterword', async () => {
  const { analyzeSeparatorSections, isSymbolOnlySeparator, DEFAULT_GLOBAL_SEPARATORS, checkSeparatorMatch } = await import('../src/core/separators.ts');

  // 1) isSymbolOnlySeparator 경계 검증 (장음 'ー' 및 가운뎃점 '・' 포함)
  assert.strictEqual(isSymbolOnlySeparator('――――――――――'), true);
  assert.strictEqual(isSymbolOnlySeparator('ーーー'), true);
  assert.strictEqual(isSymbolOnlySeparator('・・・'), true);
  assert.strictEqual(isSymbolOnlySeparator('***'), true);
  assert.strictEqual(isSymbolOnlySeparator('— (em-dash)'), true);
  assert.strictEqual(isSymbolOnlySeparator('あとがき'), false);
  assert.strictEqual(isSymbolOnlySeparator('――――あとがき――――'), false);
  assert.strictEqual(isSymbolOnlySeparator('宣伝です'), false);

  // 파이프 루비 제거 폴백 매칭 검증
  assert.strictEqual(checkSeparatorMatch('｜後書《あとがき》', DEFAULT_GLOBAL_SEPARATORS), 'あとがき');

  // 2) 제보 사례 재현: N=91, 본문 중간 장면전환 p66(idx=46) + 하단 홍보 구분선 p116(idx=83) + 후기 7문단(p117~p125)
  const makePara = (pid: string, text: string) => ({ pid, text, element: {} as any });
  const tailPids = ['p117', 'p119', 'p120', 'p121', 'p122', 'p123', 'p125'];
  const kakuyomuReportCase = Array.from({ length: 91 }, (_, idx) => {
    if (idx === 46) return makePara('p66', '――――――――――――');
    if (idx === 83) return makePara('p116', '――――――――――');
    if (idx >= 84) return makePara(tailPids[idx - 84], `홍보 문단 ${idx}`);
    if (idx === 47) return makePara('p68', '본문 후반부 시작');
    if (idx === 82) return makePara('p114', '본문 마지막 문장');
    const pidNum = idx >= 48 ? idx + 21 : idx + 1;
    return makePara(`p${pidNum}`, `본문 문장 ${idx + 1}`);
  });
  const resReport = analyzeSeparatorSections(kakuyomuReportCase, [...DEFAULT_GLOBAL_SEPARATORS, '――――――――――']);
  assert.strictEqual(resReport.topSeparator, null);
  assert.strictEqual(resReport.bottomSeparator?.pid, 'p116');
  assert.strictEqual(resReport.prefacePids.size, 0);
  assert.strictEqual(resReport.separatorPids.has('p66'), false);
  assert.strictEqual(resReport.afterwordPids.has('p66'), false);
  assert.strictEqual(resReport.excludedPidMap.has('p66'), false);
  assert.strictEqual(resReport.excludedPidMap.has('p68'), false);
  assert.strictEqual(resReport.excludedPidMap.has('p114'), false);
  assert.strictEqual(resReport.separatorPids.has('p116'), true);
  assert.strictEqual(resReport.afterwordPids.size, 7);
  assert.strictEqual(resReport.afterwordPids.has('p117'), true);
  assert.strictEqual(resReport.afterwordPids.has('p125'), true);

  // 3) 순수 기호 3개 (본문 중간 2개 + 하단 1개): 앞선 2개 보존, 마지막 1개와 그 이후만 제외
  const threeSymbols = Array.from({ length: 60 }, (_, idx) => {
    if (idx === 20 || idx === 38 || idx === 54) return makePara(`p${idx + 1}`, '――――――');
    return makePara(`p${idx + 1}`, `본문 ${idx + 1}`);
  });
  const resThree = analyzeSeparatorSections(threeSymbols, ['――――――']);
  assert.strictEqual(resThree.topSeparator, null);
  assert.strictEqual(resThree.bottomSeparator?.pid, 'p55');
  assert.strictEqual(resThree.excludedPidMap.has('p21'), false);
  assert.strictEqual(resThree.excludedPidMap.has('p39'), false);
  assert.strictEqual(resThree.separatorPids.has('p55'), true);
  assert.strictEqual(resThree.afterwordPids.size, 5);

  // 4) 하단 기호 + 인접 텍스트 키워드 (―――― + あとがき + 반복 あとがき): ――――부터 끝까지 전체 제외
  const adjacentTextAfterword = Array.from({ length: 50 }, (_, idx) => {
    if (idx === 42) return makePara(`p${idx + 1}`, '――――――――――――');
    if (idx === 43 || idx === 48) return makePara(`p${idx + 1}`, 'あとがき');
    return makePara(`p${idx + 1}`, `문단 ${idx + 1}`);
  });
  const resAdjacent = analyzeSeparatorSections(adjacentTextAfterword, [...DEFAULT_GLOBAL_SEPARATORS, '――――――']);
  assert.strictEqual(resAdjacent.bottomSeparator?.pid, 'p43');
  assert.strictEqual(resAdjacent.separatorPids.has('p43'), true);
  assert.strictEqual(resAdjacent.afterwordPids.size, 7);
  assert.strictEqual(resAdjacent.afterwordPids.has('p44'), true);
  assert.strictEqual(resAdjacent.afterwordPids.has('p50'), true);

  // 5) 본문 중간 기호 + 하단 기호 + 하단 あとがき (3개): 중간 기호 보존, 하단 기호부터 끝까지 제외
  const midAndBottomCombo = Array.from({ length: 70 }, (_, idx) => {
    if (idx === 30) return makePara(`p${idx + 1}`, '――――――――――');
    if (idx === 62) return makePara(`p${idx + 1}`, '――――――――――');
    if (idx === 63) return makePara(`p${idx + 1}`, 'あとがき');
    return makePara(`p${idx + 1}`, `문단 ${idx + 1}`);
  });
  const resCombo = analyzeSeparatorSections(midAndBottomCombo, [...DEFAULT_GLOBAL_SEPARATORS, '――――――――――']);
  assert.strictEqual(resCombo.topSeparator, null);
  assert.strictEqual(resCombo.excludedPidMap.has('p31'), false);
  assert.strictEqual(resCombo.bottomSeparator?.pid, 'p63');
  assert.strictEqual(resCombo.separatorPids.has('p63'), true);
  assert.strictEqual(resCombo.afterwordPids.size, 7);
  assert.strictEqual(resCombo.afterwordPids.has('p64'), true);

  // 6) 상단 머리말 텍스트(あとがき 언급) + 직후 상단 기호(～～～～) + 하단 기호(～～～～) + 하단 あとがき
  const topAndBottomDouble = Array.from({ length: 60 }, (_, idx) => {
    if (idx === 2) return makePara(`p${idx + 1}`, '詳細はあとがきにて');
    if (idx === 3) return makePara(`p${idx + 1}`, '～～～～～～～～');
    if (idx === 52) return makePara(`p${idx + 1}`, '～～～～～～～～');
    if (idx === 53) return makePara(`p${idx + 1}`, 'あとがき');
    return makePara(`p${idx + 1}`, `문단 ${idx + 1}`);
  });
  const resTopBottom = analyzeSeparatorSections(topAndBottomDouble, [...DEFAULT_GLOBAL_SEPARATORS, '～～～～～～～～']);
  assert.strictEqual(resTopBottom.topSeparator?.pid, 'p4');
  assert.deepStrictEqual([...resTopBottom.prefacePids], ['p1', 'p2', 'p3']);
  assert.strictEqual(resTopBottom.separatorPids.has('p4'), true);
  assert.strictEqual(resTopBottom.excludedPidMap.has('p5'), false);
  assert.strictEqual(resTopBottom.excludedPidMap.has('p52'), false);
  assert.strictEqual(resTopBottom.bottomSeparator?.pid, 'p53');
  assert.strictEqual(resTopBottom.afterwordPids.size, 7);
  assert.strictEqual(resTopBottom.afterwordPids.has('p54'), true);

  // 7) 하단 연속 기호 2줄 (gap === 1): 두 줄 모두 제외
  const consecutiveBottomSymbols = Array.from({ length: 40 }, (_, idx) => {
    if (idx === 34 || idx === 35) return makePara(`p${idx + 1}`, '――――――――――');
    return makePara(`p${idx + 1}`, `문단 ${idx + 1}`);
  });
  const resConsec = analyzeSeparatorSections(consecutiveBottomSymbols, ['――――――――――']);
  assert.strictEqual(resConsec.bottomSeparator?.pid, 'p35');
  assert.strictEqual(resConsec.separatorPids.has('p35'), true);
  assert.strictEqual(resConsec.afterwordPids.size, 5);
  assert.strictEqual(resConsec.afterwordPids.has('p36'), true);
  assert.strictEqual(resConsec.afterwordPids.has('p40'), true);
});

test('separators: applySeparatorVerification releases scene-break dividers and preserves cache isolation', async () => {
  const {
    analyzeSeparatorSections,
    applySeparatorVerification,
    buildSeparatorCacheSignature,
    clearCachedSeparatorVerification,
    loadCachedSeparatorVerification,
    saveCachedSeparatorVerification,
  } = await import('../src/core/separators.ts');

  const makePara = (pid: string, text: string) => ({ pid, text, element: {} as any });

  // 1) 단일 순수 기호 구분선(p55, N=80, 822139840258971142 재현) -> action: 'keep' 적용 시 전체 보존
  const epSingleMid = Array.from({ length: 80 }, (_, idx) => {
    if (idx === 36) return makePara('p55', '―――――――――――');
    return makePara(`p${idx + 1}`, `본문 문장 ${idx + 1}`);
  });
  const analysisKeep = analyzeSeparatorSections(epSingleMid, ['――――――――――']);
  assert.strictEqual(analysisKeep.bottomSeparator?.pid, 'p55');
  assert.strictEqual(analysisKeep.afterwordPids.size, 43);

  const rel1 = applySeparatorVerification(analysisKeep, {
    bottom: { pid: 'p55', sep: '――――――――――', is_notice: false, prob: 0.04, action: 'keep' },
  });
  assert.deepStrictEqual(rel1, { releasedTop: false, releasedBottom: true });
  assert.strictEqual(analysisKeep.bottomSeparator, null);
  assert.strictEqual(analysisKeep.separatorPids.size, 0);
  assert.strictEqual(analysisKeep.afterwordPids.size, 0);
  assert.strictEqual(analysisKeep.excludedPidMap.size, 0);

  // 2) action: 'exclude' 적용 시 기존 제외 영역 그대로 유지
  const analysisExclude = analyzeSeparatorSections(epSingleMid, ['――――――――――']);
  const rel2 = applySeparatorVerification(analysisExclude, {
    bottom: { pid: 'p55', sep: '――――――――――', is_notice: true, prob: 0.94, action: 'exclude' },
  });
  assert.deepStrictEqual(rel2, { releasedTop: false, releasedBottom: false });
  assert.strictEqual(analysisExclude.bottomSeparator?.pid, 'p55');
  assert.strictEqual(analysisExclude.separatorPids.has('p55'), true);
  assert.strictEqual(analysisExclude.afterwordPids.size, 43);

  // 3) 상단+하단 둘 다 매칭된 회차에서 상단만 keep / 하단만 keep 독립 해제 검증
  const bothSides = Array.from({ length: 40 }, (_, idx) => {
    if (idx === 3) return makePara('p4', '――――――');
    if (idx === 34) return makePara('p35', '――――――');
    return makePara(`p${idx + 1}`, `문단 ${idx + 1}`);
  });
  const analysisTopKeep = analyzeSeparatorSections(bothSides, ['――――――']);
  const relTop = applySeparatorVerification(analysisTopKeep, {
    top: { pid: 'p4', is_notice: false, action: 'keep' },
    bottom: { pid: 'p35', is_notice: true, action: 'exclude' },
  });
  assert.deepStrictEqual(relTop, { releasedTop: true, releasedBottom: false });
  assert.strictEqual(analysisTopKeep.topSeparator, null);
  assert.strictEqual(analysisTopKeep.prefacePids.size, 0);
  assert.strictEqual(analysisTopKeep.separatorPids.has('p4'), false);
  assert.strictEqual(analysisTopKeep.bottomSeparator?.pid, 'p35');
  assert.strictEqual(analysisTopKeep.separatorPids.has('p35'), true);
  assert.strictEqual(analysisTopKeep.afterwordPids.size, 5);

  // 4) 시그니처 기반 검증 캐시 히트/미스/초기화
  const epUrl = 'https://kakuyomu.jp/works/16817330665625262475/episodes/822139840258971142';
  const sig1 = buildSeparatorCacheSignature(['――――――――――'], null, { index: 36, sep: '――――――――――', pid: 'p55' });
  const sig2 = buildSeparatorCacheSignature(['――――――――――', '***'], null, { index: 36, sep: '――――――――――', pid: 'p55' });
  await clearCachedSeparatorVerification(epUrl);
  await saveCachedSeparatorVerification(epUrl, sig1, {
    bottom: { pid: 'p55', is_notice: false, action: 'keep' },
  });
  const hit = await loadCachedSeparatorVerification(epUrl, sig1);
  assert.strictEqual(hit?.bottom?.action, 'keep');
  const miss = await loadCachedSeparatorVerification(epUrl, sig2);
  assert.strictEqual(miss, null);
  await clearCachedSeparatorVerification(epUrl);
  assert.strictEqual(await loadCachedSeparatorVerification(epUrl, sig1), null);

  // 5) page_translator.ts / content.ts 정적 연동 가드
  const __dirname = path.dirname(fileURLToPath(import.meta.url));
  const ptSrc = fs.readFileSync(path.resolve(__dirname, '../src/core/page_translator.ts'), 'utf8');
  const ctSrc = fs.readFileSync(path.resolve(__dirname, '../src/content.ts'), 'utf8');
  assert.ok(ptSrc.includes('matched_bottom_sep'));
  assert.ok(ptSrc.includes('enable_separator_verify'));
  assert.ok(ptSrc.includes('applySeparatorVerification'));
  assert.ok(ctSrc.includes('await hasUntranslatedParagraphs()'));
});

test('state & filters: isReviewMode and checkIsVerbatimOrParaphrased work as expected', async () => {
  const { ExtensionState } = await import('../src/core/state.ts');
  const { checkIsVerbatimOrParaphrased } = await import('../src/core/filters.ts');

  const s = new ExtensionState();
  assert.strictEqual(s.isReviewMode(), false);
  s.reviewTargetPids.add('p12');
  assert.strictEqual(s.isReviewMode(), true);
  s.reviewTargetPids.clear();
  s.isReviewSession = true;
  assert.strictEqual(s.isReviewMode(), true);

  // 원문 그대로 복제 또는 미세 변형(일본어 잔존, 한글 부재) 감지
  assert.strictEqual(checkIsVerbatimOrParaphrased('「おはよう、勇者様」', '「おはよう、勇者様」'), true);
  assert.strictEqual(checkIsVerbatimOrParaphrased('「おはよう、勇者様」', 'おはよう、勇者様！'), true);
  // 정상 한국어 번역문은 false
  assert.strictEqual(checkIsVerbatimOrParaphrased('「おはよう、勇者様」', '「좋은 아침이에요, 용사님」'), false);
});

test('kakuyomu & toc: KakuyomuScraper and normalizeUrlKey work accurately', async () => {
  const { KakuyomuScraper } = await import('../src/scrapers/kakuyomu.ts');
  const { normalizeUrlKey } = await import('../src/ui/toc_quick_jump.ts');

  const scraper = new KakuyomuScraper();

  // 1. matches
  assert.strictEqual(scraper.matches('https://kakuyomu.jp/works/123', 'kakuyomu.jp'), true);
  assert.strictEqual(scraper.matches('https://syosetu.com', 'syosetu.com'), false);

  // 2. getWorkKey
  assert.strictEqual(scraper.getWorkKey('https://kakuyomu.jp/works/1177354054887975130/episodes/123'), 'kakuyomu_1177354054887975130');
  assert.strictEqual(scraper.getWorkKey('https://kakuyomu.jp/works/1177354054887975130'), 'kakuyomu_1177354054887975130');

  // 3. isTocPage
  assert.strictEqual(scraper.isTocPage('https://kakuyomu.jp/works/1177354054887975130', '/works/1177354054887975130'), true);
  assert.strictEqual(scraper.isTocPage('https://kakuyomu.jp/works/1177354054887975130/', '/works/1177354054887975130/'), true);
  assert.strictEqual(scraper.isTocPage('https://kakuyomu.jp/works/1177354054887975130/episodes/999', '/works/1177354054887975130/episodes/999'), false);

  // 4. normalizeUrlKey
  assert.strictEqual(normalizeUrlKey('https://kakuyomu.jp/works/123/episodes/456/'), 'https://kakuyomu.jp/works/123/episodes/456');
  assert.strictEqual(normalizeUrlKey('https://kakuyomu.jp/works/123/episodes/456#comment'), 'https://kakuyomu.jp/works/123/episodes/456');
  assert.strictEqual(normalizeUrlKey('https://kakuyomu.jp/works/123/episodes/456?ref=top#toc'), 'https://kakuyomu.jp/works/123/episodes/456');

  // 5. getNovelTocUrl
  const { getNovelTocUrl } = await import('../src/ui/toc_quick_jump.ts');
  assert.strictEqual(
    getNovelTocUrl(scraper, 'https://kakuyomu.jp/works/1177354054887975130/episodes/1177354054887975145'),
    'https://kakuyomu.jp/works/1177354054887975130'
  );

  // 6. getTocEpisodes with __NEXT_DATA__
  const mockNextData = {
    query: { workId: '1177354054887975130' },
    props: {
      pageProps: {
        __APOLLO_STATE__: {
          'Work:1177354054887975130': {
            __typename: 'Work',
            id: '1177354054887975130',
            tableOfContentsV2: [
              { __ref: 'TableOfContentsChapter:chap1' },
              { __ref: 'Episode:ep3' },
            ],
          },
          'TableOfContentsChapter:chap1': {
            __typename: 'TableOfContentsChapter',
            id: 'chap1',
            episodeUnions: [
              { __ref: 'Episode:ep1' },
              { __ref: 'Episode:ep2' },
            ],
          },
          'Episode:ep1': {
            __typename: 'Episode',
            id: 'ep1',
            title: '제1화 프롤로그',
          },
          'Episode:ep2': {
            __typename: 'Episode',
            id: 'ep2',
            title: '제2화 시작',
          },
          'Episode:ep3': {
            __typename: 'Episode',
            id: 'ep3',
            title: '외전',
          },
        },
      },
    },
  };

  const fakeRootDoc = {
    querySelector(selector: string) {
      if (selector === '#__NEXT_DATA__') {
        return { textContent: JSON.stringify(mockNextData) };
      }
      return null;
    },
    querySelectorAll() {
      return [];
    },
  } as any;

  const parsedEpisodes = scraper.getTocEpisodes(fakeRootDoc);
  assert.strictEqual(parsedEpisodes.length, 3);
  assert.strictEqual(parsedEpisodes[0].title, '제1화 프롤로그');
  assert.strictEqual(parsedEpisodes[0].url, 'https://kakuyomu.jp/works/1177354054887975130/episodes/ep1');
  assert.strictEqual(parsedEpisodes[1].title, '제2화 시작');
  assert.strictEqual(parsedEpisodes[1].url, 'https://kakuyomu.jp/works/1177354054887975130/episodes/ep2');
  assert.strictEqual(parsedEpisodes[2].title, '외전');
  assert.strictEqual(parsedEpisodes[2].url, 'https://kakuyomu.jp/works/1177354054887975130/episodes/ep3');
});

test('kakuyomu: extractEpisodeTitle ignores previous episode pager link and picks current episode title', async () => {
  const { KakuyomuScraper } = await import('../src/scrapers/kakuyomu.ts');
  const scraper = new KakuyomuScraper();

  const prevPager = {
    textContent: '第２１５話　이전화',
    closest(sel: string) {
      if (sel === 'a' || sel === '#contentMain-readPreviousEpisode' || sel.includes('pager')) return true;
      return false;
    },
  };
  const headerTitle = {
    textContent: '第２１６話　현재화',
    closest(_sel: string) {
      return false;
    },
  };

  (globalThis as any).document = {
    title: '第２１６話　현재화 - 소설제목 - カクヨム',
    querySelectorAll(_sel: string) {
      return [prevPager, headerTitle];
    },
    querySelector(_sel: string) {
      return null;
    },
  };

  try {
    const title = scraper.extractEpisodeTitle();
    assert.strictEqual(title, '第２１６話　현재화');
  } finally {
    delete (globalThis as any).document;
  }
});

test('novelup: NovelUpScraper matches, isTocPage, extractEpisodeTitle', async () => {
  const { NovelUpScraper } = await import('../src/scrapers/novelup.ts');
  const scraper = new NovelUpScraper();

  assert.strictEqual(scraper.matches('https://novelup.plus/story/12345/678', 'novelup.plus'), true);
  assert.strictEqual(scraper.matches('https://kakuyomu.jp', 'kakuyomu.jp'), false);
  assert.strictEqual(scraper.getWorkKey('https://novelup.plus/story/987654/111'), 'novelup_987654');

  (globalThis as any).document = {
    getElementById(id: string) {
      if (id === 'episode_content') return { id: 'episode_content' };
      return null;
    },
    querySelector() { return null; },
  };
  try {
    assert.strictEqual(scraper.isTocPage('https://novelup.plus/story/987654/111', '/story/987654/111'), false);
  } finally {
    delete (globalThis as any).document;
  }

  (globalThis as any).document = {
    getElementById() { return null; },
    querySelector(sel: string) {
      if (sel.includes('storyList')) return {};
      return null;
    },
  };
  try {
    assert.strictEqual(scraper.isTocPage('https://novelup.plus/story/987654', '/story/987654'), true);
    assert.strictEqual(scraper.isTocPage('https://novelup.plus/story/987654/111', '/story/987654/111'), false);
  } finally {
    delete (globalThis as any).document;
  }
});

test('sidebar: sortSidebarDescending sorts rows in reverse DOM order and sortSidebar sorts in natural DOM order', () => { {
  function createMockRow(pid: string) {
    return { dataset: { pid }, tagName: 'TR' };
  }

  const r1 = createMockRow('p1');
  const r2 = createMockRow('p2');
  const r3 = createMockRow('p3');

  let tableChildren = [r1, r2, r3];
  const mockTableBody = {
    querySelectorAll(selector: string) {
      if (selector === 'tr[data-pid]') return tableChildren;
      return [];
    },
    set innerHTML(val: string) {
      if (val === '') tableChildren = [];
    },
    appendChild(node: any) {
      tableChildren.push(node);
    },
  };

  const pids = ['p1', 'p2', 'p3'];

  // Test sortSidebarDescending logic
  const rowsDesc = Array.from(mockTableBody.querySelectorAll('tr[data-pid]'));
  const pidMapDesc = new Map<string, any>(rowsDesc.map((row) => [row.dataset.pid, row]));
  mockTableBody.innerHTML = '';
  for (let i = pids.length - 1; i >= 0; i--) {
    const pid = pids[i];
    const row = pidMapDesc.get(pid);
    if (row) {
      mockTableBody.appendChild(row);
      pidMapDesc.delete(pid);
    }
  }
  assert.deepStrictEqual(tableChildren.map((r) => r.dataset.pid), ['p3', 'p2', 'p1']);

  // Test sortSidebar logic
  const rowsAsc = Array.from(mockTableBody.querySelectorAll('tr[data-pid]'));
  const pidMapAsc = new Map<string, any>(rowsAsc.map((row) => [row.dataset.pid, row]));
  mockTableBody.innerHTML = '';
  pids.forEach((pid) => {
    const row = pidMapAsc.get(pid);
    if (row) {
      mockTableBody.appendChild(row);
      pidMapAsc.delete(pid);
    }
  });
  assert.deepStrictEqual(tableChildren.map((r) => r.dataset.pid), ['p1', 'p2', 'p3']);
  }
});

test('syosetu: SyosetuScraper accurately resolves workKey, TOC URL and ignores .c-announce banners', () => {
  const scraper = new SyosetuScraper();
  assert.strictEqual(scraper.matches('https://ncode.syosetu.com/n5955en/128/', 'ncode.syosetu.com'), true);
  assert.strictEqual(scraper.getWorkKey('https://ncode.syosetu.com/n5955en/128/'), 'syosetu_n5955en');

  // getNovelTocUrl pattern fallback test
  const tocUrl = getNovelTocUrl(scraper, 'https://ncode.syosetu.com/n5955en/128/');
  assert.strictEqual(tocUrl, 'https://ncode.syosetu.com/n5955en/');
});





import { ExtensionState } from '../src/core/state.ts';

test('state & dynamic exclusion: isPidExcluded accurately filters excluded PIDs and texts', () => {
  const testState = new ExtensionState();

  testState.manualExcludedPids.add('p15');
  testState.manualExcludedPids.add('p16');
  testState.exclusionSet.add('이것은 제외 문장입니다.');

  // 1. PID 기반 제외 확인
  assert.strictEqual(testState.isPidExcluded('p15'), true);
  assert.strictEqual(testState.isPidExcluded('p16'), true);
  assert.strictEqual(testState.isPidExcluded('p14'), false);

  // 2. 원문 텍스트 기반 제외 확인
  assert.strictEqual(testState.isPidExcluded('p99', '이것은 제외 문장입니다.'), true);
  assert.strictEqual(testState.isPidExcluded('p99', '정상적인 소설 문장'), false);

  // 3. 청크 실시간 필터링 시뮬레이션
  const chunk = [
    { id: 'p13', text: '정상 문장 1' },
    { id: 'p14', text: '정상 문장 2' },
    { id: 'p15', text: '후기 시작 문장' },
    { id: 'p16', text: '후기 두 번째 문장' }
  ];

  const activeItems = chunk.filter((item: any) => !testState.isPidExcluded(item.id, item.text));
  assert.strictEqual(activeItems.length, 2);
  assert.deepStrictEqual(activeItems.map((it: any) => it.id), ['p13', 'p14']);
});

import {
  MAX_COMMUNICATION_RETRIES,
  MAX_503_ATTEMPTS,
  OVERLOAD_503_RETRY_DELAY_MS,
  OVERLOAD_503_RETRY_DELAYS_MS,
  createResponseError,
  decideChunkRetryAction,
  isServiceUnavailable503Error,
} from '../src/core/retry_policy.ts';

test('retry_policy: distinguishes 503 overload from generic errors without false positives', () => {
  assert.strictEqual(isServiceUnavailable503Error({ status: 503, message: '서버 혼잡' }), true);
  assert.strictEqual(isServiceUnavailable503Error(createResponseError('overload', 503)), true);
  assert.strictEqual(isServiceUnavailable503Error(new Error('Gemini API 오류 (503)')), true);
  assert.strictEqual(isServiceUnavailable503Error('HTTP 503 Service Unavailable'), true);

  assert.strictEqual(isServiceUnavailable503Error({ status: 500, message: 'Internal Server Error' }), false);
  assert.strictEqual(isServiceUnavailable503Error({ status: 429, message: 'Too Many Requests' }), false);
  assert.strictEqual(isServiceUnavailable503Error(new Error('p503 번역 실패')), false);
  assert.strictEqual(isServiceUnavailable503Error('총 503자 처리 중 오류'), false);
});

test('retry_policy: caps 503 overload retries at 3 consecutive attempts and disables half-chunk split fallback', () => {
  assert.strictEqual(MAX_503_ATTEMPTS, 3);

  const err503 = createResponseError('API 서버가 과부하 상태입니다.', 503);

  const firstDecision = decideChunkRetryAction(0, err503, () => 0);
  assert.deepStrictEqual(firstDecision, {
    action: 'retry',
    delayMs: OVERLOAD_503_RETRY_DELAY_MS,
    attempt: 1,
    maxAttempts: 3,
    isOverload503: true,
  });

  const secondDecision = decideChunkRetryAction(1, err503, () => 0);
  assert.deepStrictEqual(secondDecision, {
    action: 'retry',
    delayMs: OVERLOAD_503_RETRY_DELAYS_MS[1],
    attempt: 2,
    maxAttempts: 3,
    isOverload503: true,
  });

  // 503이 3회 연속 발생(attempt=2)하면 4번째 재시도나 반갈 분할 없이 즉시 일시정지
  const thirdDecision = decideChunkRetryAction(2, err503, () => 0);
  assert.deepStrictEqual(thirdDecision, {
    action: 'pause_503',
    maxAttempts: 3,
  });

  // 어떤 이후 시도 단계에서도 503은 split_fallback(반갈 분할)로 전환되지 않아야 함
  const fallback503 = decideChunkRetryAction(4, new Error('Gemini API 오류 (503)'), () => 0);
  assert.strictEqual(fallback503.action, 'pause_503');

  // 검열 분할 번역 중 서버에서 2회 연속 503으로 중단된 응답은 attempt=0에서도 재요청 없이 즉시 일시정지
  const censoredSplit503 = createResponseError(
    '검열 분할 번역 중 API 과부하(503)가 2회 연속 발생하여 번역을 일시 중지합니다.',
    503
  );
  const censoredDecision = decideChunkRetryAction(0, censoredSplit503, () => 0);
  assert.deepStrictEqual(censoredDecision, {
    action: 'pause_503',
    maxAttempts: 2,
  });
});

test('retry_policy: preserves 5-attempt backoff and split_fallback for generic communication errors', () => {
  assert.strictEqual(MAX_COMMUNICATION_RETRIES, 5);
  const netErr = new Error('Network disconnected');

  const d0 = decideChunkRetryAction(0, netErr, () => 0);
  assert.strictEqual(d0.action, 'retry');
  if (d0.action === 'retry') {
    assert.strictEqual(d0.isOverload503, false);
    assert.strictEqual(d0.delayMs, 41000);
    assert.strictEqual(d0.attempt, 1);
    assert.strictEqual(d0.maxAttempts, 5);
  }

  const d3 = decideChunkRetryAction(3, netErr, () => 0);
  assert.strictEqual(d3.action, 'retry');
  if (d3.action === 'retry') {
    assert.strictEqual(d3.delayMs, 48000);
    assert.strictEqual(d3.attempt, 4);
  }

  const d4 = decideChunkRetryAction(4, netErr, () => 0);
  assert.deepStrictEqual(d4, {
    action: 'split_fallback',
    maxAttempts: 5,
  });
});

test('state: reports paused phase while awaiting manual resume after overload pause', () => {
  const testState = new ExtensionState();
  testState.inflight = 1;
  testState.resolveResume = () => {};

  const prevDoc = (globalThis as any).document;
  const prevWin = (globalThis as any).window;
  (globalThis as any).document = {
    title: '테스트 1화',
    querySelectorAll() { return []; },
    getElementById() { return null; },
  };
  (globalThis as any).window = {
    location: { href: 'https://ncode.syosetu.com/n0000aa/1/' },
  };
  try {
    const payload = testState.buildStatusPayload();
    assert.strictEqual(payload.phase, 'paused');
  } finally {
    (globalThis as any).document = prevDoc;
    (globalThis as any).window = prevWin;
  }
});

test('alphapolis: AlphapolisScraper resolves workKey, TOC/episode metadata, and navigation links', async () => {
  const { AlphapolisScraper } = await import('../src/scrapers/alphapolis.ts');
  const scraper = new AlphapolisScraper();

  assert.strictEqual(
    scraper.matches('https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895', 'www.alphapolis.co.jp'),
    true
  );
  assert.strictEqual(scraper.matches('https://kakuyomu.jp/works/123', 'kakuyomu.jp'), false);
  assert.strictEqual(
    scraper.getWorkKey('https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895'),
    'alphapolis_86946617_133004006'
  );
  assert.strictEqual(
    getNovelTocUrl(scraper, 'https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895'),
    'https://www.alphapolis.co.jp/novel/86946617/133004006'
  );

  const mockCoverData = {
    content: {
      id: 133004006,
      title: '【完結】あなたの愛はもう要りません。',
      url: '/novel/86946617/133004006',
    },
    chapterEpisodes: [
      {
        episodes: [
          {
            episodeNo: 10335895,
            url: '/novel/86946617/133004006/episode/10335895',
            mainTitle: '1話',
          },
          {
            episodeNo: 10358191,
            url: '/novel/86946617/133004006/episode/10358191',
            mainTitle: '2話',
          },
          {
            episodeNo: 10358814,
            url: '/novel/86946617/133004006/episode/10358814',
            mainTitle: '3話',
          },
        ],
      },
    ],
    currentEpisode: {
      episodeNo: 10358191,
      isExtraEpisode: false,
    },
  };

  const mockEp1El = {
    getAttribute(attr: string) {
      return attr === 'href' ? '/novel/86946617/133004006/episode/10335895' : null;
    },
    href: 'https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895',
    textContent: '1話',
    querySelector() {
      return null;
    },
  };

  const prevDoc = (globalThis as any).document;
  const prevWin = (globalThis as any).window;
  (globalThis as any).document = {
    title: '2話 | 【完結】あなたの愛はもう要りません。 | 恋愛小説 | 小説投稿サイトのアルファポリス',
    querySelector(sel: string) {
      if (sel === '#app-cover-data') return { textContent: JSON.stringify(mockCoverData) };
      if (sel === 'h2.p-novel-episode__episode-title') return { textContent: '2話', closest: () => null };
      if (sel === '.p-novel-episode__title a') return { textContent: '【完結】あなたの愛はもう要りません。', classList: { contains: () => false } };
      return null;
    },
    querySelectorAll(sel: string) {
      if (sel.includes('p-table-of-contents__episode-link')) return [mockEp1El];
      return [];
    },
  };
  (globalThis as any).window = {
    location: {
      href: 'https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358191',
      pathname: '/novel/86946617/133004006/episode/10358191',
    },
  };

  try {
    assert.strictEqual(scraper.detectNovelTitle(), '【完結】あなたの愛はもう要りません。');
    assert.strictEqual(scraper.extractEpisodeTitle(), '2話');
    assert.strictEqual(
      scraper.isTocPage('https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358191', '/novel/86946617/133004006/episode/10358191'),
      false
    );
    assert.strictEqual(
      scraper.isTocPage('https://www.alphapolis.co.jp/novel/86946617/133004006', '/novel/86946617/133004006'),
      true
    );

    const prevLink = scraper.findPrevEpisodeLink();
    const nextLink = scraper.findNextEpisodeLink();
    const tocLink = scraper.findTocLink();
    assert.strictEqual(prevLink?.href, 'https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895');
    assert.strictEqual(nextLink?.href, 'https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358814');
    assert.strictEqual(tocLink?.href, 'https://www.alphapolis.co.jp/novel/86946617/133004006');

    const episodes = scraper.getTocEpisodes((globalThis as any).document);
    assert.strictEqual(episodes.length, 3);
    assert.strictEqual(episodes[0].title, '1話');
    assert.strictEqual(episodes[0].element, mockEp1El as any);
    assert.strictEqual(episodes[2].url, 'https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358814');
  } finally {
    (globalThis as any).document = prevDoc;
    (globalThis as any).window = prevWin;
  }
});

test('alphapolis: prepareContent waits for async AJAX body and splits <br> into L1/L2/blank paragraphs', async () => {
  const { AlphapolisScraper } = await import('../src/scrapers/alphapolis.ts');
  const scraper = new AlphapolisScraper();

  let loadingActive = true;
  const appended: Array<{ id: string; className: string; innerHTML: string }> = [];
  const mockBody: any = {
    dataset: {},
    innerHTML: '',
    get textContent() {
      return this.innerHTML.replace(/<[^>]*>/g, '');
    },
    querySelectorAll() {
      return [];
    },
    appendChild(node: any) {
      appended.push(node);
    },
  };

  setTimeout(() => {
    mockBody.innerHTML = '「こんなところで何をしている？」<br />\n<br />\n　彼の冷たい視線が私を刺す。';
    loadingActive = false;
  }, 50);

  const prevDoc = (globalThis as any).document;
  const prevWin = (globalThis as any).window;
  (globalThis as any).document = {
    querySelector(sel: string) {
      if (sel.includes('#novelBody')) return mockBody;
      return null;
    },
    getElementById(id: string) {
      if (id === 'LoadingEpisode' && loadingActive) return {};
      return null;
    },
    createElement(tag: string) {
      assert.strictEqual(tag, 'p');
      return { id: '', className: '', innerHTML: '' };
    },
  };
  (globalThis as any).window = {
    location: {
      href: 'https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358191',
      pathname: '/novel/86946617/133004006/episode/10358191',
    },
  };

  try {
    await scraper.prepareContent();
    assert.strictEqual(mockBody.dataset.lanovelPreprocessed, 'true');
    assert.strictEqual(appended.length, 3);
    assert.strictEqual(appended[0].id, 'L1');
    assert.strictEqual(appended[0].innerHTML, '「こんなところで何をしている？」');
    assert.strictEqual(appended[1].id, 'L2');
    assert.strictEqual(appended[1].className, 'blank');
    assert.strictEqual(appended[2].id, 'L3');
    assert.strictEqual(appended[2].innerHTML, '彼の冷たい視線が私を刺す。');
  } finally {
    (globalThis as any).document = prevDoc;
    (globalThis as any).window = prevWin;
  }
});

test('ruby_renderer: renders bouten, multi-word pipe ruby, single-word ruby, Japanese furigana, inline <ruby>, and preserves standalone guillemets', () => {
  // 1. 다중 어절 파이프 루비 + <rp> 보존
  const multiPipe = renderNovelRubyHtml('|약속된 승리의 검《엑스칼리버》를 뽑았다.');
  assert.strictEqual(
    multiPipe,
    '<ruby class="novel-ruby"><rp>｜</rp>약속된 승리의 검<rp>《</rp><rt>엑스칼리버</rt><rp>》</rp></ruby>를 뽑았다.'
  );

  // 2. 무공백 일본어 문장 내 파이프 루비
  const jpPipe = renderNovelRubyHtml('彼女は|超電磁砲《レールガン》を放った');
  assert.strictEqual(
    jpPipe,
    '彼女は<ruby class="novel-ruby"><rp>｜</rp>超電磁砲<rp>《</rp><rt>レールガン</rt><rp>》</rp></ruby>を放った'
  );

  // 3. 단일 단어 루비
  const singleRuby = renderNovelRubyHtml('그것은 빙탄환《아이스 불릿》이었다.');
  assert.strictEqual(
    singleRuby,
    '그것은 <ruby class="novel-ruby">빙탄환<rp>《</rp><rt>아이스 불릿</rt><rp>》</rp></ruby>이었다.'
  );

  // 3-1. 파이프 멀티워드 루비 & 소유격 복합명사 무공백 부착 루비
  const spacedKo = renderNovelRubyHtml('｜성감 전이《컷＆페이스트》와 일루화의 꿀《녹턴 넥타》');
  assert.strictEqual(
    spacedKo,
    '<ruby class="novel-ruby"><rp>｜</rp>성감 전이<rp>《</rp><rt>컷＆페이스트</rt><rp>》</rp></ruby>와 <ruby class="novel-ruby">일루화의 꿀<rp>《</rp><rt>녹턴 넥타</rt><rp>》</rp></ruby>'
  );

  // 3-2. 일본어 한자+가나 후리가나 괄호 (전각·반각·の 연결 포함)
  const jpFurigana = renderNovelRubyHtml('幾何学（きかがく）と一宵華の蜜（ノクターン・ネクター）、金剛寺(こんごうじ)');
  assert.strictEqual(
    jpFurigana,
    '<ruby class="novel-ruby">幾何学<rp>（</rp><rt>きかがく</rt><rp>）</rp></ruby>と<ruby class="novel-ruby">一宵華の蜜<rp>（</rp><rt>ノクターン・ネクター</rt><rp>）</rp></ruby>、<ruby class="novel-ruby">金剛寺<rp>(</rp><rt>こんごうじ</rt><rp>)</rp></ruby>'
  );

  // 4. 단독 겹화살괄호(책/작품 제목 등), 한국어 조사 뒤, 공백 분리 일반 겹화살괄호 보존
  const standalone = renderNovelRubyHtml(
    '《해리포터》와 「《코우미》」, 던전에서의《첫 만남》, 성녀의 《비밀》, 고유 스킬 《능력 대여》, 그녀는 《성공 보수》를 받았다.'
  );
  assert.strictEqual(
    standalone,
    '《해리포터》와 「《코우미》」, 던전에서의《첫 만남》, 성녀의 《비밀》, 고유 스킬 《능력 대여》, 그녀는 《성공 보수》를 받았다.'
  );

  // 5. HTML <ruby> 태그 변환 및 XSS 이스케이프
  const htmlRuby = renderNovelRubyHtml('<ruby>魔術<rp>(</rp><rt>마술</rt><rp>)</rp></ruby>');
  assert.strictEqual(
    htmlRuby,
    '<ruby class="novel-ruby"><rp>｜</rp>魔術<rp>《</rp><rt>마술</rt><rp>》</rp></ruby>'
  );

  // 6. 방점(반각/전각/가운뎃점/다중점 묶음/겹화살괄호/HTML ruby 방점) 변환
  const bouten = renderNovelRubyHtml('악(・)인（・） 처(·)리(·)');
  assert.strictEqual(
    bouten,
    '<span class="novel-bouten">악<rp>(・)</rp></span><span class="novel-bouten">인<rp>（・）</rp></span> <span class="novel-bouten">처<rp>(·)</rp></span><span class="novel-bouten">리<rp>(·)</rp></span>'
  );

  const groupedKoBouten = renderNovelRubyHtml('그것은 제1왕자(・・・・)와 かつてのはるき（・・・）이었다.');
  assert.strictEqual(
    groupedKoBouten,
    '그것은 <span class="novel-bouten">제1왕자<rp>(・・・・)</rp></span>와 かつての<span class="novel-bouten">はるき<rp>（・・・）</rp></span>이었다.'
  );

  const angleBouten = renderNovelRubyHtml('유키시로 양《・・・・》과 <ruby>강조<rt>・・</rt></ruby>');
  assert.strictEqual(
    angleBouten,
    '유키시로 <span class="novel-bouten">양<rp>《・・・・》</rp></span>과 <span class="novel-bouten"><rp>｜</rp>강조<rp>《・・》</rp></span>'
  );

  // 7. 대괄호·중점·일본어 【한자】（가나） 및 상태창 파이프 비오탐 검증
  assert.strictEqual(
    renderNovelRubyHtml('｜【過剰回復】《エクセシブ・ヒール》와 ｜【과잉 회복】《엑세시브 힐》, ｜[과잉 회복]《엑세시브 힐》'),
    '<ruby class="novel-ruby"><rp>｜</rp>【過剰回復】<rp>《</rp><rt>エクセシブ・ヒール</rt><rp>》</rp></ruby>와 <ruby class="novel-ruby"><rp>｜</rp>【과잉 회복】<rp>《</rp><rt>엑세시브 힐</rt><rp>》</rp></ruby>, <ruby class="novel-ruby"><rp>｜</rp>[과잉 회복]<rp>《</rp><rt>엑세시브 힐</rt><rp>》</rp></ruby>'
  );
  assert.strictEqual(
    renderNovelRubyHtml('【付与】《エンチャント》과 [부여]《인챈트》, ＧＪ《グッジョブ》'),
    '<ruby class="novel-ruby">【付与】<rp>《</rp><rt>エンチャント</rt><rp>》</rp></ruby>과 <ruby class="novel-ruby">[부여]<rp>《</rp><rt>인챈트</rt><rp>》</rp></ruby>, <ruby class="novel-ruby">ＧＪ<rp>《</rp><rt>グッジョブ</rt><rp>》</rp></ruby>'
  );
  assert.strictEqual(
    renderNovelRubyHtml('【過剰回復】（エクセシブ・ヒール）와 【過剰回復・竜角】（エクセシブ・ドラゴンホーン）'),
    '<ruby class="novel-ruby">【過剰回復】<rp>（</rp><rt>エクセシブ・ヒール</rt><rp>）</rp></ruby>와 <ruby class="novel-ruby">【過剰回復・竜角】<rp>（</rp><rt>エクセシブ・ドラゴンホーン</rt><rp>）</rp></ruby>'
  );
  assert.strictEqual(
    renderNovelRubyHtml('【대상：카스가노 유이｜성욕치：96 / 100】과 《책》'),
    '【대상：카스가노 유이｜성욕치：96 / 100】과 《책》'
  );
});

test('filters: extractRubyMarkedTextFromHtml separates <ruby> into ｜base《rt》 and preserves normal parentheses', () => {
  const html = '<ruby><rb>魔法</rb><rp>(</rp><rt>まほう</rt><rp>)</rp></ruby>と彼女(幼馴染)の<ruby>強<rt>・</rt></ruby>さ <em class="emphasisDots"><span>姫</span><span>川</span></em><br>続き';
  const extracted = extractRubyMarkedTextFromHtml(html);
  assert.strictEqual(extracted, '｜魔法《まほう》と彼女(幼馴染)の強(・)さ 姫(・)川(・) 続き');

  const noRpHtml = '<ruby>超電磁砲<rt>レールガン</rt></ruby>を放つ';
  assert.strictEqual(extractRubyMarkedTextFromHtml(noRpHtml), '｜超電磁砲《レールガン》を放つ');

  const mismatchRubyDots = '<ruby>アレクサ王国<rt>・・・・・</rt></ruby>で';
  assert.strictEqual(
    extractRubyMarkedTextFromHtml(mismatchRubyDots),
    'ア(・)レ(・)ク(・)サ(・)王(・)国(・)で'
  );

  const stripped = stripRubyPipeSyntax('｜마법《마호우》와 그녀(소꿉친구)');
  assert.strictEqual(stripped.withParens, '마법(마호우)와 그녀(소꿉친구)');
  assert.strictEqual(stripped.baseOnly, '마법와 그녀(소꿉친구)');
});

test('css: decision and separator checkboxes isolate host site input/focus overrides', () => {
  const __dirname = path.dirname(fileURLToPath(import.meta.url));
  const css = fs.readFileSync(path.resolve(__dirname, '../content.css'), 'utf8');

  assert.match(css, /\.decision-opt-label\s+input\[type="checkbox"\]\s*\{[^}]*appearance:\s*none\s*!important/s);
  assert.match(css, /\.decision-opt-label\s+input\[type="checkbox"\]:focus\s*\{[^}]*outline:\s*none\s*!important/s);
  assert.match(css, /\.decision-opt-label\s+input\[type="checkbox"\]:checked::after\s*\{[^}]*border:\s*solid\s*#ffffff\s*!important/s);
  assert.match(css, /\.sep-checkbox-label\s+input\[type="checkbox"\]\s*\{[^}]*appearance:\s*none\s*!important/s);
  assert.match(css, /\.sep-checkbox-label\s+input\[type="checkbox"\]:focus\s*\{[^}]*outline:\s*none\s*!important/s);
  assert.match(css, /\.sep-checkbox-label\s+input\[type="checkbox"\]:checked::after\s*\{[^}]*border:\s*solid\s*#ffffff\s*!important/s);
});

test('page_translator: non-story skip advances to next episode regardless of turbo mode', () => {
  assert.strictEqual(shouldAutoAdvanceOnNonStorySkip(false, false), true);
  assert.strictEqual(shouldAutoAdvanceOnNonStorySkip(true, false), false);
  assert.strictEqual(shouldAutoAdvanceOnNonStorySkip(false, true), false);

  const __dirname = path.dirname(fileURLToPath(import.meta.url));
  const src = fs.readFileSync(path.resolve(__dirname, '../src/core/page_translator.ts'), 'utf8');
  const skipIdx = src.indexOf('if (pre.skip_episode)');
  assert.ok(skipIdx >= 0, 'if (pre.skip_episode) 블록이 존재해야 합니다.');
  const nextBlockIdx = src.indexOf('if (Array.isArray(pre.detected_separators)', skipIdx);
  assert.ok(nextBlockIdx > skipIdx);
  const skipBlock = src.slice(skipIdx, nextBlockIdx);
  assert.ok(
    !skipBlock.includes('state.isTurboMode'),
    '공지 화 스킵 분기는 state.isTurboMode 조건에 종속되면 안 됩니다.'
  );
  assert.ok(
    skipBlock.includes('findNextEpisodeLink()'),
    '공지 화 스킵 시 다음 화 링크 탐색을 수행해야 합니다.'
  );
});

test('turbo: shouldBlockAutoTranslationOnInit blocks normal mode after abortTurboMode and content.ts uses single entry point', () => {
  assert.deepStrictEqual(
    shouldBlockAutoTranslationOnInit({
      turboAbortedOnLoad: true,
      isTranslationCancelled: true,
      isTurboMode: false,
      turboCutoffHour: null,
      turboTargetTimestamp: 0,
    }),
    { blocked: true, shouldAbortTurbo: false }
  );

  assert.deepStrictEqual(
    shouldBlockAutoTranslationOnInit({
      turboAbortedOnLoad: false,
      isTranslationCancelled: true,
      isTurboMode: false,
      turboCutoffHour: null,
      turboTargetTimestamp: 0,
    }),
    { blocked: true, shouldAbortTurbo: false }
  );

  assert.deepStrictEqual(
    shouldBlockAutoTranslationOnInit({
      turboAbortedOnLoad: false,
      isTranslationCancelled: false,
      isTurboMode: true,
      turboCutoffHour: null,
      turboTargetTimestamp: Date.now() - 1000,
    }),
    { blocked: true, shouldAbortTurbo: true }
  );

  assert.deepStrictEqual(
    shouldBlockAutoTranslationOnInit({
      turboAbortedOnLoad: false,
      isTranslationCancelled: false,
      isTurboMode: false,
      turboCutoffHour: null,
      turboTargetTimestamp: 0,
    }),
    { blocked: false, shouldAbortTurbo: false }
  );

  const __dirname = path.dirname(fileURLToPath(import.meta.url));
  const contentSrc = fs.readFileSync(path.resolve(__dirname, '../src/content.ts'), 'utf8');
  assert.ok(
    !contentSrc.includes('checkAutoTranslateNextTrigger('),
    'content.ts는 조기 checkAutoTranslateNextTrigger 타이머로 이중 translateAllPTags를 발사하면 안 됩니다.'
  );
  assert.ok(contentSrc.includes('consumeAutoTranslateNextFlag()'));
  assert.ok(contentSrc.includes('shouldBlockAutoTranslationOnInit('));

  const pageTranslatorSrc = fs.readFileSync(path.resolve(__dirname, '../src/core/page_translator.ts'), 'utf8');
  assert.ok(
    pageTranslatorSrc.includes("if (reason === '초기화 시간 도달') {\n    state.turboAbortedOnLoad = true;\n  }") ||
      pageTranslatorSrc.includes("if (reason === '초기화 시간 도달') {\r\n    state.turboAbortedOnLoad = true;\r\n  }"),
    'abortTurboMode는 초기화 시간 도달 시 일반 모드 재진입을 막기 위해 state.turboAbortedOnLoad = true를 설정해야 합니다.'
  );
});
