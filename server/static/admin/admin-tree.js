/**
 * admin-tree.js
 * 3-Level hierarchy (Folder -> Episode -> Paragraph) rendering, Sortable, and table interactions.
 */

import { state, dom, escapeHtml, showToast, showCyberLoader, hideCyberLoader, getQuotaWindowStartMs, getCurrentDataSource, findTranslationById } from './admin-state.js?v=5.7';
import { handleTranslatedFocus } from './admin-dock.js?v=5.7';

let sortableInstances = [];

const _BOUTEN_PURE_RE = /^\s*[・·•丶﹅][・·•丶﹅\s]*$/;

function _splitGroupedBoutenBase(base, dotCount) {
    const chars = Array.from(base);
    if (chars.length <= dotCount || (/[가-힣]/.test(base) && chars.length <= dotCount + 1)) {
        return { prefix: '', emph: base };
    }
    return {
        prefix: chars.slice(0, chars.length - dotCount).join(''),
        emph: chars.slice(chars.length - dotCount).join(''),
    };
}

function _isLikelyNonRubyAnglePrefix(base) {
    if (!base) return true;
    const clean = String(base).trim();
    if (!clean) return true;
    if (/^(?:【[^【】]+】|\[[^\[\]]+\]|『[^『』]+』)$/.test(clean)) {
        return clean.length > 32;
    }
    if (clean.length > 16) return true;
    return /(?:에서의|에게서|으로부터|로부터|한테서|까지도|까지는|부터는|이라고|이라는|라며|라고)$/.test(clean);
}

export function renderNovelRubyHtml(text) {
    if (text === null || text === undefined) return '';
    const str = String(text);
    if (!str) return '';
    if (!/[・·•丶﹅《（(<]/.test(str)) {
        return escapeHtml(str);
    }

    const combinedRegex = /((?:[^\s(（]\s*[（(][・·•丶﹅][）)]\s*)+)|(?:((?:【[^|｜《》【】\r\n]{1,20}】|\[[^|｜《》\[\]\r\n]{1,20}\]|『[^|｜《》『』\r\n]{1,20}』|[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ・·]{1,20}))([（(][・·•丶﹅]{2,20}[）)]))|(?:[|｜]((?:【[^|｜《》【】\r\n]{1,40}?】?|\[[^|｜《》\[\]\r\n]{1,40}?\]?|『[^|｜《》『』\r\n]{1,40}?』?|「[^|｜《》「」\r\n]{1,40}?」?|[〈＜<][^|｜《》〈〉＜＞<>\r\n]{1,40}?[〉＞>]?|[（(][^|｜《》（）()\r\n]{1,40}?[）)]?|[^|｜《》\[\]【】「」『』()\r\n]{1,40}?))[ \t]*《([^《》\r\n]+)》)|(?:((?:【[^|｜《》【】\r\n]{1,30}】|\[[^|｜《》\[\]\r\n]{1,30}\]|『[^|｜《》『』\r\n]{1,30}』|(?:[가-힣]{1,10}의[ \t]+)?[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+(?:[・·][가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+)*))《([^《》\r\n]+)》)|(?:((?:【[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}】|『[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}』|[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10}(?:[の・][\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10})*))([（(])([\u3040-\u309F\u30A0-\u30FFー・]{1,24})([）)]))|(?:<ruby[^>]*>\s*(?:<rb[^>]*>)?([^<]+?)(?:<\/rb>)?\s*(?:<rp[^>]*>[^<]*<\/rp>\s*)?<rt[^>]*>([^<]+?)<\/rt>\s*(?:<rp[^>]*>[^<]*<\/rp>\s*)?<\/ruby>)/gi;
    const boutenCharRegex = /([^\s(（])\s*([（(][・·•丶﹅][）)])(\s*)/g;

    let result = '';
    let lastIndex = 0;
    let match;

    while ((match = combinedRegex.exec(str)) !== null) {
        if (match.index > lastIndex) {
            result += escapeHtml(str.substring(lastIndex, match.index));
        }

        if (match[1]) {
            const boutenBlock = match[1];
            let bMatch;
            boutenCharRegex.lastIndex = 0;
            while ((bMatch = boutenCharRegex.exec(boutenBlock)) !== null) {
                const char = bMatch[1];
                const parenDot = bMatch[2];
                const trailingSpace = bMatch[3] || '';
                result += `<span class="novel-bouten">${escapeHtml(char)}<rp>${escapeHtml(parenDot)}</rp></span>${escapeHtml(trailingSpace)}`;
            }
        } else if (match[2] && match[3]) {
            const dotCount = Array.from(match[3]).length - 2;
            const { prefix, emph } = _splitGroupedBoutenBase(match[2], dotCount);
            result += `${escapeHtml(prefix)}<span class="novel-bouten">${escapeHtml(emph)}<rp>${escapeHtml(match[3])}</rp></span>`;
        } else if (match[4] && match[5]) {
            const base = match[4].trim();
            const rt = match[5].trim();
            if (_BOUTEN_PURE_RE.test(match[5])) {
                result += `<span class="novel-bouten"><rp>｜</rp>${escapeHtml(base)}<rp>《${escapeHtml(rt)}》</rp></span>`;
            } else {
                result += `<ruby class="novel-ruby"><rp>｜</rp>${escapeHtml(base)}<rp>《</rp><rt>${escapeHtml(rt)}</rt><rp>》</rp></ruby>`;
            }
        } else if (match[6] && match[7]) {
            if (_BOUTEN_PURE_RE.test(match[7])) {
                result += `<span class="novel-bouten">${escapeHtml(match[6])}<rp>《${escapeHtml(match[7])}》</rp></span>`;
            } else if (_isLikelyNonRubyAnglePrefix(match[6])) {
                result += escapeHtml(match[0]);
            } else {
                result += `<ruby class="novel-ruby">${escapeHtml(match[6])}<rp>《</rp><rt>${escapeHtml(match[7])}</rt><rp>》</rp></ruby>`;
            }
        } else if (match[8] && match[10]) {
            if (!/[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]/.test(match[8]) || !/[\u3040-\u309F\u30A0-\u30FF]/.test(match[10])) {
                result += escapeHtml(match[0]);
            } else {
                result += `<ruby class="novel-ruby">${escapeHtml(match[8])}<rp>${escapeHtml(match[9])}</rp><rt>${escapeHtml(match[10])}</rt><rp>${escapeHtml(match[11])}</rp></ruby>`;
            }
        } else if (match[12] && match[13]) {
            const base = match[12].trim();
            const rt = match[13].trim();
            if (_BOUTEN_PURE_RE.test(match[13])) {
                result += `<span class="novel-bouten"><rp>｜</rp>${escapeHtml(base)}<rp>《${escapeHtml(rt)}》</rp></span>`;
            } else {
                result += `<ruby class="novel-ruby"><rp>｜</rp>${escapeHtml(base)}<rp>《</rp><rt>${escapeHtml(rt)}</rt><rp>》</rp></ruby>`;
            }
        }

        lastIndex = combinedRegex.lastIndex;
    }

    if (lastIndex < str.length) {
        result += escapeHtml(str.substring(lastIndex));
    }

    return result;
}

// Listen for stats update events
window.addEventListener('lanovel:update-stats', () => {
    updateStatistics(state.groupedTranslations);
});

window.addEventListener('lanovel:refresh-grouped', () => {
    loadAndRenderGrouped();
});

async function loadAndRenderGrouped() {
    if (state.isLoading) return;
    state.isLoading = true;
    showCyberLoader();
    dom.historyContainer.innerHTML = '';
    state.selectedIds.clear();
    updateBulkActionPanel();

    try {
        // 3-Tier 지연 로딩: 전체 160만+ 문장 JSON 대신 ~2~3MB 폴더·회차 요약 트리만 즉시 로드
        const [summaryRes, foldersRes] = await Promise.all([
            fetch(`/api/admin/tree_summary?t=${Date.now()}`),
            fetch(`/folders?t=${Date.now()}`)
        ]);

        if (!summaryRes.ok) throw new Error(`Server error (tree_summary): ${summaryRes.statusText}`);
        if (!foldersRes.ok) throw new Error(`Server error (folders): ${foldersRes.statusText}`);
        
        const summaryData = await summaryRes.json();
        state.allFolders = await foldersRes.json();

        state.appliedUrlsSet = new Set(summaryData._applied_urls || []);
        state.groupedTranslations = summaryData.folders || {};
        state.treeStats = summaryData.stats || null;
        state.searchGroupedTranslations = null;
        state.loadedFolders = new Set();

        // Load auto-start setting
        const autoStartRes = await fetch('/api/settings/autostart');
        if (autoStartRes.ok) {
            const autoStartData = await autoStartRes.json();
            dom.autoStartCheckbox.checked = autoStartData.autostart;
        } else {
            console.error("Failed to load auto-start setting.");
        }

        // NOTE: state.translationStatuses logic is removed
        state.translationStatuses = {};

        // Load quota & status summary for accurate daily stats (4 PM/5 PM reset)
        try {
            const summaryNotifRes = await fetch('/api/notifications/summary');
            if (summaryNotifRes.ok) {
                state.latestQuotaSummary = await summaryNotifRes.json();
            }
        } catch (e) {
            console.warn("Quota summary fetch failed:", e);
        }

        const selectedFolder = dom.folderFilterDropdown ? dom.folderFilterDropdown.value : '';
        if (state.currentSearch) {
            await searchGroupedTranslationsOnServer(state.currentSearch, selectedFolder);
        } else {
            renderGroupedHistory(state.groupedTranslations, selectedFolder);
        }
        populateFolderDropdowns(state.allFolders);
        updateStatistics(state.groupedTranslations);
        window.dispatchEvent(new CustomEvent('lanovel:check-unclassified'));
        
    } catch (error) {
        console.error("Failed to load data:", error);
        showToast("데이터 로딩 실패. 서버가 실행중인지 확인하세요.", "error");
    } finally {
        state.isLoading = false;
        await hideCyberLoader();
        dom.emptyState.style.display = Object.keys(state.groupedTranslations).length === 0 ? 'block' : 'none';
        updateBulkActionPanel();
    }
}

function updateStatistics(groupedData) {
    let totalCount = 0;
    let todayCount = 0;
    let todayEpisodes = 0;
    let totalLength = 0;
    let totalEpisodes = 0;
    let totalBooks = 0;
    
    const quotaWindowStartMs = getQuotaWindowStartMs(state.latestQuotaSummary);

    if (!state.isFindingEmpty && !state.isCleanupQueue && state.treeStats) {
        totalBooks = Number(state.treeStats.total_books || 0);
        totalEpisodes = Number(state.treeStats.total_episodes || 0);
        totalCount = Number(state.treeStats.total_count || 0);
        totalLength = Number(state.treeStats.total_length || 0);
    } else {
        const folders = Object.keys(groupedData || {});
        totalBooks = folders.length;
        for (const folderName in groupedData) {
            const urlGroups = groupedData[folderName];
            if (Array.isArray(urlGroups)) {
                totalEpisodes += urlGroups.length;
                for (const urlGroup of urlGroups) {
                    if (Array.isArray(urlGroup.items)) {
                        const items = urlGroup.items;
                        let hasTodayItem = false;
                        for (const item of items) {
                            totalCount++;
                            totalLength += item.translated ? item.translated.length : 0;
                            if ((item.timestamp * 1000) >= quotaWindowStartMs) {
                                todayCount++;
                                hasTodayItem = true;
                            }
                        }
                        if (hasTodayItem) {
                            todayEpisodes++;
                        }
                    } else {
                        totalCount += Number(urlGroup.item_count || 0);
                    }
                }
            }
        }
    }

    // 서버(/api/notifications/summary)에서 제공하는 미분류 포함 전체 DB 기준 오늘 실적이 있다면 최우선 적용
    if (state.latestQuotaSummary && typeof state.latestQuotaSummary.today_episodes_count === 'number') {
        todayEpisodes = state.latestQuotaSummary.today_episodes_count;
    }
    if (state.latestQuotaSummary && typeof state.latestQuotaSummary.today_translations_count === 'number') {
        todayCount = state.latestQuotaSummary.today_translations_count;
    }

    const avgLength = totalCount > 0 ? Math.round(totalLength / totalCount) : 0;

    const statTotalBooksEl = document.getElementById('statTotalBooks');
    if (statTotalBooksEl) statTotalBooksEl.textContent = totalBooks.toLocaleString();

    const statTotalEpisodesEl = document.getElementById('statTotalEpisodes');
    if (statTotalEpisodesEl) statTotalEpisodesEl.textContent = totalEpisodes.toLocaleString();

    const statTotalCharsEl = document.getElementById('statTotalChars');
    if (statTotalCharsEl) statTotalCharsEl.textContent = totalLength.toLocaleString();

    const totalCountEl = document.getElementById('totalCount');
    if (totalCountEl) totalCountEl.textContent = totalCount.toLocaleString();

    const todayEpisodesStatEl = document.getElementById('todayEpisodesStat');
    if (todayEpisodesStatEl) todayEpisodesStatEl.textContent = `${todayEpisodes.toLocaleString()}화`;

    const todayCountEl = document.getElementById('todayCount');
    if (todayCountEl) todayCountEl.textContent = todayCount.toLocaleString();

    const avgLengthEl = document.getElementById('avgLength');
    if (avgLengthEl) avgLengthEl.textContent = avgLength.toLocaleString();

    const currentResetHour = state.latestQuotaSummary ? (state.latestQuotaSummary.quota_reset_hour || 16) : 16;
    const currentResetHourStr = currentResetHour > 12 ? `오후 ${currentResetHour - 12}시` : `${currentResetHour}시`;
    const todayStatItem = document.getElementById('todayStatItem');
    if (todayStatItem) {
        todayStatItem.title = `오늘 번역된 회차(페이지) 및 문단 수 (API 리셋 기준: 매일 ${currentResetHourStr} 초기화)`;
    }
    const todayCountLabel = document.getElementById('todayCountLabel');
    if (todayCountLabel) {
        todayCountLabel.innerHTML = `오늘 번역 (<span id="todayCount">${todayCount.toLocaleString()}</span>문단) <span style="font-size: 11px; opacity: 0.85; font-weight: normal;">(${currentResetHourStr} 리셋)</span>`;
    }

    // API 쿼터 통계 갱신
    if (state.latestQuotaSummary) {
        const apiQuotaCountEl = document.getElementById('apiQuotaCount');
        const apiQuotaLabelEl = document.getElementById('apiQuotaLabel');
        const apiQuotaStatItem = document.getElementById('apiQuotaStatItem');
        const calls = state.latestQuotaSummary.api_calls_today || 0;
        const limit = state.latestQuotaSummary.api_quota_limit || 500;
        // 0호출 시 0.0% 강제 보장 및 quota_percentage 우선 참조
        let pct = 0;
        if (calls > 0) {
            if (typeof state.latestQuotaSummary.quota_percentage === 'number') {
                pct = state.latestQuotaSummary.quota_percentage;
            } else if (typeof state.latestQuotaSummary.percentage === 'number') {
                pct = state.latestQuotaSummary.percentage;
            } else {
                pct = Number(((calls / limit) * 100).toFixed(1));
            }
        }
        const resetHour = state.latestQuotaSummary.quota_reset_hour || 16;
        
        if (apiQuotaCountEl) {
            apiQuotaCountEl.textContent = `${calls} / ${limit}`;
        }
        if (apiQuotaLabelEl) {
            apiQuotaLabelEl.textContent = `API 쿼터 (${pct}%)`;
        }
        if (apiQuotaStatItem) {
            apiQuotaStatItem.title = `오늘 Gemini API 쿼터 사용량: ${calls} / ${limit}회 (${pct}%)\n매일 오후 ${resetHour > 12 ? resetHour - 12 : resetHour}시(KST) 초기화\n클릭하여 매일 RPD 이력 보기`;
            if (pct >= 90) {
                apiQuotaStatItem.style.borderColor = 'rgba(239, 68, 68, 0.7)';
            } else if (pct >= 70) {
                apiQuotaStatItem.style.borderColor = 'rgba(245, 158, 11, 0.7)';
            } else {
                apiQuotaStatItem.style.borderColor = '';
            }
        }

        const apiQuotaMiniFill = document.getElementById('apiQuotaMiniFill');
        if (apiQuotaMiniFill) {
            apiQuotaMiniFill.style.width = `${Math.min(100, Math.max(0, pct))}%`;
            if (pct >= 90) apiQuotaMiniFill.style.background = 'linear-gradient(90deg, #ef4444, #f87171)';
            else if (pct >= 70) apiQuotaMiniFill.style.background = 'linear-gradient(90deg, #f59e0b, #fbbf24)';
            else apiQuotaMiniFill.style.background = 'linear-gradient(90deg, #0284c7, #38bdf8)';
        }
    }
}


function populateFolderDropdowns(folders) {
    const folderFilterDropdown = dom.folderFilterDropdown || document.getElementById('folderFilterDropdown');

    if (dom.moveSelectedToFolderDropdown) {
        dom.moveSelectedToFolderDropdown.innerHTML = '<option value="">폴더로 이동...</option>';
        folders.forEach(folder => {
            const option = `<option value="${escapeHtml(folder.name)}">${escapeHtml(folder.name)}</option>`;
            dom.moveSelectedToFolderDropdown.insertAdjacentHTML('beforeend', option);
        });
    }

    if (dom.folderFilterDropdown) {
        const currentValue = dom.folderFilterDropdown.value; // Preserve selection
        dom.folderFilterDropdown.innerHTML = '<option value="">📁 모든 폴더</option>';
        folders.forEach(folder => {
            const censorLabel = folder.is_censored ? ' [🛡️검열]' : '';
            const option = `<option value="${escapeHtml(folder.name)}">${escapeHtml(folder.name)}${censorLabel}</option>`;
            dom.folderFilterDropdown.insertAdjacentHTML('beforeend', option);
        });
        dom.folderFilterDropdown.value = currentValue; // Restore selection if possible
    }
}



function renderGroupedHistory(dataToRender, selectedFolder = '') {
    dom.historyContainer.innerHTML = '';
    const fragment = document.createDocumentFragment();
    const normalFragment = document.createDocumentFragment();
    const censoredFragment = document.createDocumentFragment();
    sortableInstances = []; // Clear instances on re-render
    const normalMatchedFolders = [];
    const censoredMatchedFolders = [];
    const censoredFolderSet = new Set(
        (state.allFolders || []).filter(f => f.is_censored).map(f => f.name)
    );

    let folderNames = Array.from(new Set([...state.allFolders.map(f => f.name), ...Object.keys(dataToRender)])).sort();

    if (selectedFolder && selectedFolder !== '__all__') {
        folderNames = folderNames.filter(f => f === selectedFolder);
    }

    let censoredNovelCount = 0;
    let censoredEpisodeCount = 0;
    let censoredParagraphCount = 0;
    let censoredMatchNovels = 0;
    let censoredMatchParagraphs = 0;

    for (const folderName of folderNames) {
        const urlGroups = dataToRender[folderName] || []; // This is now an array of urlGroup objects
        const folderContainer = document.createElement('div');
        folderContainer.className = 'history-folder-group';
        folderContainer.dataset.folderName = folderName;

        let urlGroupsHtml = '';
        let totalTranslationsInFolder = 0;
        let validEpisodeCount = 0;

        for (const urlGroup of urlGroups) {
            const url = urlGroup.url;
            let matchCount = 0;
            let title = urlGroup.title || url;

            if (Array.isArray(urlGroup.items)) {
                const translations = urlGroup.items;
                const filteredTranslations = translations.filter(t => {
                    const matchesSearch = !state.currentSearch ||
                        (t.original && t.original.toLowerCase().includes(state.currentSearch)) ||
                        (t.translated && t.translated.toLowerCase().includes(state.currentSearch));
                    if (!matchesSearch) return false;

                    if (state.isFindingEmpty && state.currentAbnormalFilter !== 'all') {
                        return t.category === state.currentAbnormalFilter;
                    }
                    return true;
                });
                matchCount = filteredTranslations.length;
                if (matchCount > 0 && filteredTranslations[0]?.title) {
                    title = filteredTranslations[0].title;
                }
            } else {
                matchCount = Number(urlGroup.item_count || 0);
            }

            if (matchCount === 0) continue;

            validEpisodeCount++;
            totalTranslationsInFolder += matchCount;
            const isApplied = state.appliedUrlsSet.has(url.split('#')[0].replace(/\/$/, ''));

            // [성능 최적화 1순위: 검색 시에도 회차 내부 테이블은 지연 로딩(Lazy Loading) 유지]
            // 검색 시 수만 개 DOM 요소(테이블 행/버튼 7종/입력창)가 한 번에 폭발 생성되어
            // 브라우저가 수 초간 프리징(Stutter & Lag)되던 구조적 결함을 원천 제거합니다.
            // 회차 아코디언은 기본 접힘(isUrlGroupCollapsed = true)을 유지하며,
            // 사용자가 특정 회차를 클릭할 때만 renderUrlGroupContent()가 0.01초 내에 즉시 렌더링합니다.
            const isUrlGroupCollapsed = true;
            const groupItemsHtml = '';

            urlGroupsHtml += `
                <div class="list-group fade-in" data-url="${escapeHtml(url)}" data-folder-name="${escapeHtml(folderName)}">
                    <div class="list-group-header">
                        <span class="list-group-toggle ${isUrlGroupCollapsed ? 'collapsed' : ''} material-icons">${isUrlGroupCollapsed ? 'chevron_right' : 'expand_more'}</span>
                        <div class="list-group-title-container">
                            <h3 class="list-group-title">${escapeHtml(title)}</h3>
                            <span class="episode-count-badge ${state.currentSearch ? 'search-match' : ''}">${matchCount}개 단락${state.currentSearch ? ' 일치' : ''}</span>
                        </div>
                        <div class="list-group-actions">
                            <a href="${url}" target="lanovel_novel_reader" class="btn btn-outline btn-sm ext-link-btn" title="소설 원본 웹페이지 열기">🔗 원본 ↗</a>
                            <button class="btn btn-outline btn-sm edit-title-btn" data-url="${escapeHtml(url)}" title="회차 제목 수정">✏️ 수정</button>
                            <button class="btn btn-secondary btn-sm btn-apply ${isApplied ? 'applied' : ''}" data-url="${escapeHtml(url)}">${isApplied ? '적용 해제' : '적용'}</button>
                            <label class="checkbox-container select-all-label">
                                <input type="checkbox" class="group-select-all-checkbox">
                                <span class="checkmark"></span>
                                전체 선택
                            </label>
                        </div>
                    </div>
                    <div class="list-group-content ${isUrlGroupCollapsed ? 'collapsed' : ''}">
                        ${groupItemsHtml ? `
                        <table class="history-table">
                            <thead>
                                <tr>
                                    <th style="width: 44px; text-align: center;">선택</th>
                                    <th style="width: 75px;">PID</th>
                                    <th style="width: 42%;">원문 (일본어)</th>
                                    <th style="width: 42%;">번역 (한국어)</th>
                                    <th style="width: 150px; text-align: center;">관리</th>
                                </tr>
                            </thead>
                            <tbody>${groupItemsHtml}</tbody>
                        </table>
                        ` : ''}
                    </div>
                </div>
            `;
        }

        if ((state.isFindingEmpty || state.isCleanupQueue) && totalTranslationsInFolder === 0) {
            continue;
        }

        // [사용자 요구사항] 검색 시에도 소설 폴더를 자동으로 펼치지 않고 접힘(isFolderCollapsed = true) 상태를 강제 유지하여 렉을 방지.
        // 회차 목록을 펼치는 대신, 검색 결과가 있는 소설 헤더에 네온 표시등(novel-match-lamp)을 띄워 사용자가 직접 펼치도록 유도합니다.
        const isFolderCollapsed = !(selectedFolder && selectedFolder !== '__all__');

        const hasSearchMatches = Boolean(state.currentSearch && totalTranslationsInFolder > 0);
        const isSearchNoMatch = Boolean(state.currentSearch && totalTranslationsInFolder === 0);

        const folderMeta = state.allFolders && state.allFolders.find(f => f.name === folderName);
        const isCensored = Boolean((folderMeta && folderMeta.is_censored) || censoredFolderSet.has(folderName));

        if (hasSearchMatches) {
            folderContainer.classList.add('has-search-matches');
            const matchEntry = {
                folderName: folderName,
                element: folderContainer,
                matchCount: totalTranslationsInFolder,
                episodeCount: validEpisodeCount
            };
            if (isCensored) {
                censoredMatchedFolders.push(matchEntry);
                censoredMatchNovels++;
                censoredMatchParagraphs += totalTranslationsInFolder;
            } else {
                normalMatchedFolders.push(matchEntry);
            }
        } else if (isSearchNoMatch) {
            folderContainer.classList.add('no-search-matches');
        }

        const matchLampHtml = hasSearchMatches ? `
            <span class="novel-match-lamp" title="${validEpisodeCount}개 회차에서 ${totalTranslationsInFolder.toLocaleString()}개 일치 단락 발견">
                <span class="match-pulse-dot"></span>
                <span class="match-lamp-text">일치 ${totalTranslationsInFolder.toLocaleString()}단락 (${validEpisodeCount}화)</span>
            </span>
        ` : '';

        const statsBadgeHtml = hasSearchMatches ? `
            <span class="folder-stats-badge search-match">${validEpisodeCount}개 회차 / ${totalTranslationsInFolder.toLocaleString()}개 단락</span>
        ` : `
            <span class="folder-stats-badge">${validEpisodeCount}개 회차 / ${totalTranslationsInFolder.toLocaleString()}개 단락</span>
        `;

        const censoredBadgeHtml = isCensored
            ? '<span class="folder-censorship-badge" title="원문 수집기(Raw Collector) 검열 소설 (모든 통계 제외 · 검열 서재 표시)">🛡️ 검열</span>'
            : '';

        const realUrlGroups = (state.groupedTranslations && state.groupedTranslations[folderName]) || [];
        const realEpisodeCount = Math.max(
            realUrlGroups.length,
            Number((folderMeta && folderMeta.chapter_count) || 0)
        );
        const realItemCount = realUrlGroups.reduce(
            (sum, g) => sum + (Array.isArray(g.items) ? g.items.length : Number(g.item_count || 0)),
            0
        );
        const folderManageBtnsHtml = (!state.isFindingEmpty && !state.isCleanupQueue)
            ? `
                    <button type="button" class="btn btn-outline btn-sm edit-folder-name-btn" data-folder-name="${escapeHtml(folderName)}" title="폴더 이름 변경">✏️ 이름 변경</button>
                    <button type="button" class="btn btn-danger btn-sm delete-folder-btn" data-folder-name="${escapeHtml(folderName)}" data-episode-count="${realEpisodeCount}" data-item-count="${realItemCount}" title="폴더 삭제">🗑️ 폴더 삭제</button>
              `
            : '';

        folderContainer.innerHTML = `
            <div class="folder-group-header">
                <span class="folder-group-toggle material-icons ${isFolderCollapsed ? 'collapsed' : ''}">expand_more</span>
                <div class="folder-title-wrapper">
                    <h2 class="folder-group-title">${escapeHtml(folderName)}</h2>
                    ${censoredBadgeHtml}
                    ${matchLampHtml}
                    ${statsBadgeHtml}
                </div>
                <div class="list-group-actions">
                    <button class="btn btn-outline btn-sm toggle-all-episodes-btn" title="이 소설의 모든 회차를 한 번에 펼치거나 접습니다.">모든 회차 펼치기</button>
                    ${folderManageBtnsHtml}
                    <label class="checkbox-container select-all-label">
                        <input type="checkbox" class="folder-select-all-checkbox">
                        <span class="checkmark"></span>
                        폴더 전체 선택
                    </label>
                </div>
            </div>
            <div class="folder-group-content ${isFolderCollapsed ? 'collapsed' : ''}">
                ${urlGroupsHtml || '<div class="empty-folder-notice">번역된 회차가 없습니다.</div>'}
            </div>
        `;

        if (isCensored) {
            censoredNovelCount++;
            censoredEpisodeCount += validEpisodeCount;
            censoredParagraphCount += totalTranslationsInFolder;
            censoredFragment.appendChild(folderContainer);
        } else {
            normalFragment.appendChild(folderContainer);
        }
    }

    if (censoredNovelCount > 0) {
        const hasDirectlySelectedCensored = Boolean(
            selectedFolder && selectedFolder !== '__all__' && censoredFolderSet.has(selectedFolder)
        );
        const isExpanded = Boolean(state.isCensoredSectionExpanded || hasDirectlySelectedCensored);
        const censoredMatchLampHtml = censoredMatchNovels > 0 ? `
            <span class="novel-match-lamp" title="검열 소설 ${censoredMatchNovels}개 작품에서 ${censoredMatchParagraphs.toLocaleString()}개 일치 단락 발견">
                <span class="match-pulse-dot"></span>
                <span class="match-lamp-text">일치 ${censoredMatchParagraphs.toLocaleString()}단락 (${censoredMatchNovels}작품)</span>
            </span>
        ` : '';

        const masterSection = document.createElement('div');
        masterSection.className = 'censored-novels-master-section';
        masterSection.innerHTML = `
            <div class="censored-novels-toggle-bar" role="button" tabindex="0" aria-expanded="${isExpanded ? 'true' : 'false'}" title="클릭하여 검열 소설 목록 보기 ON/OFF 전환">
                <div class="censored-bar-left">
                    <span class="censored-toggle-arrow material-icons ${isExpanded ? '' : 'collapsed'}">${isExpanded ? 'expand_more' : 'chevron_right'}</span>
                    <span class="censored-bar-title">🛡️ 검열 소설 보관함</span>
                    <span class="censored-bar-count-badge">${censoredNovelCount.toLocaleString()}작품 · ${censoredEpisodeCount.toLocaleString()}화 · ${censoredParagraphCount.toLocaleString()}단락</span>
                    ${censoredMatchLampHtml}
                </div>
                <span class="censored-bar-toggle-pill ${isExpanded ? 'is-on' : 'is-off'}">${isExpanded ? 'ON · 목록 접기 ▲' : 'OFF · 목록 펼치기 ▼'}</span>
            </div>
            <div class="censored-novels-group-body ${isExpanded ? '' : 'collapsed'}"></div>
        `;
        masterSection.querySelector('.censored-novels-group-body').appendChild(censoredFragment);
        fragment.appendChild(masterSection);
    }

    fragment.appendChild(normalFragment);
    dom.historyContainer.appendChild(fragment);
    updateSearchJumpUI([...censoredMatchedFolders, ...normalMatchedFolders]);
}

function updateSearchJumpUI(matchedFolders = []) {
    state.matchedFolders = matchedFolders;
    state.currentMatchFolderIndex = matchedFolders.length > 0 ? 0 : -1;

    const wrapper = dom.searchBox ? dom.searchBox.closest('.search-input-wrapper') : null;
    const jumpControls = document.getElementById('searchJumpControls');
    const matchCountBadge = document.getElementById('searchMatchCountBadge');
    const jumpFirstBtn = document.getElementById('jumpFirstNovelBtn');

    if (!jumpControls) return;

    if (!state.currentSearch) {
        jumpControls.style.display = 'none';
        if (wrapper) wrapper.classList.remove('has-jump-controls');
        return;
    }

    jumpControls.style.display = 'flex';
    if (wrapper) wrapper.classList.add('has-jump-controls');

    if (matchedFolders.length > 0) {
        if (matchCountBadge) {
            matchCountBadge.textContent = `${matchedFolders.length}개 소설 일치`;
            matchCountBadge.className = 'search-match-count-badge has-matches';
        }
        if (jumpFirstBtn) {
            jumpFirstBtn.disabled = false;
            jumpFirstBtn.style.opacity = '1';
            jumpFirstBtn.title = `첫 번째 일치 소설(${matchedFolders[0].folderName})로 빠른 이동 (Enter)`;
        }
    } else {
        if (matchCountBadge) {
            matchCountBadge.textContent = '일치 소설 없음';
            matchCountBadge.className = 'search-match-count-badge no-matches';
        }
        if (jumpFirstBtn) {
            jumpFirstBtn.disabled = true;
            jumpFirstBtn.style.opacity = '0.4';
            jumpFirstBtn.title = '일치하는 소설이 없습니다';
        }
    }
}

function setCensoredSectionExpanded(masterSection, willExpand) {
    if (!masterSection) return;
    const toggleBar = masterSection.querySelector('.censored-novels-toggle-bar');
    const body = masterSection.querySelector('.censored-novels-group-body');
    const arrow = masterSection.querySelector('.censored-toggle-arrow');
    const pill = masterSection.querySelector('.censored-bar-toggle-pill');

    state.isCensoredSectionExpanded = Boolean(willExpand);

    if (body) {
        body.classList.toggle('collapsed', !willExpand);
    }
    if (toggleBar) {
        toggleBar.setAttribute('aria-expanded', willExpand ? 'true' : 'false');
    }
    if (arrow) {
        arrow.classList.toggle('collapsed', !willExpand);
        arrow.textContent = willExpand ? 'expand_more' : 'chevron_right';
    }
    if (pill) {
        pill.classList.toggle('is-on', willExpand);
        pill.classList.toggle('is-off', !willExpand);
        pill.textContent = willExpand ? 'ON · 목록 접기 ▲' : 'OFF · 목록 펼치기 ▼';
    }
}

function jumpToMatchingNovel(targetIndex = 0) {
    const matched = state.matchedFolders || [];
    if (!matched || matched.length === 0) {
        showToast("일치하는 소설이 없습니다.", "info");
        return;
    }

    let nextIndex = 0;
    if (targetIndex === 'next') {
        const cur = (typeof state.currentMatchFolderIndex === 'number' && state.currentMatchFolderIndex >= 0)
            ? state.currentMatchFolderIndex : -1;
        nextIndex = (cur + 1) % matched.length;
    } else if (targetIndex === 'prev') {
        const cur = (typeof state.currentMatchFolderIndex === 'number' && state.currentMatchFolderIndex >= 0)
            ? state.currentMatchFolderIndex : 0;
        nextIndex = (cur - 1 + matched.length) % matched.length;
    } else if (typeof targetIndex === 'number') {
        nextIndex = Math.max(0, Math.min(targetIndex, matched.length - 1));
    }

    state.currentMatchFolderIndex = nextIndex;
    const targetFolder = matched[nextIndex];
    if (!targetFolder || !targetFolder.element) return;

    // 이동 대상 소설이 접힌 검열 소설 보관함 내부에 있다면 자동으로 펼침
    const parentBody = targetFolder.element.closest('.censored-novels-group-body.collapsed');
    if (parentBody) {
        setCensoredSectionExpanded(parentBody.closest('.censored-novels-master-section'), true);
    }

    // 검색 점프 시에도 폴더를 자동 전개하지 않고 접힌 채로 헤더 하이라이트 안내 (렉 방지)

    // 부드럽게 스크롤 이동
    targetFolder.element.scrollIntoView({ behavior: 'smooth', block: 'start' });

    // 헤더에 네온 펄스 애니메이션 부여
    const header = targetFolder.element.querySelector('.folder-group-header');
    if (header) {
        header.classList.remove('jump-highlight');
        void header.offsetWidth; // Trigger reflow
        header.classList.add('jump-highlight');
        setTimeout(() => header.classList.remove('jump-highlight'), 1800);
    }

    // 뱃지 텍스트 갱신 (예: 1/3 (소설명))
    const matchCountBadge = document.getElementById('searchMatchCountBadge');
    if (matchCountBadge && matched.length > 1) {
        matchCountBadge.textContent = `${nextIndex + 1}/${matched.length} (${targetFolder.folderName})`;
    }
}

async function ensureEpisodeItemsLoaded(folderName, url, urlGroup = null) {
    if (urlGroup && Array.isArray(urlGroup.items)) {
        return urlGroup.items;
    }
    const baseGroups = (state.groupedTranslations && state.groupedTranslations[folderName]) || [];
    const baseMatch = baseGroups.find(g => g.url === url);
    if (baseMatch && Array.isArray(baseMatch.items)) {
        if (urlGroup) urlGroup.items = baseMatch.items;
        return baseMatch.items;
    }

    const params = new URLSearchParams({ url, t: String(Date.now()) });
    if (folderName) params.set('folder', folderName);
    const res = await fetch(`/api/admin/episode_items?${params.toString()}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const items = Array.isArray(data.items) ? data.items : [];
    if (urlGroup) urlGroup.items = items;
    if (baseMatch) baseMatch.items = items;
    return items;
}

async function ensureFolderLoaded(folderName) {
    if (!folderName) return;
    const baseGroups = (state.groupedTranslations && state.groupedTranslations[folderName]) || [];
    const allLoaded = baseGroups.length > 0 && baseGroups.every(g => Array.isArray(g.items));
    if (state.loadedFolders && state.loadedFolders.has(folderName) && allLoaded) {
        return;
    }

    const res = await fetch(`/translations_by_folder?folder=${encodeURIComponent(folderName)}&t=${Date.now()}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const fetchedGroups = Array.isArray(data[folderName]) ? data[folderName] : [];
    const itemsByUrl = new Map(fetchedGroups.map(g => [g.url, g.items || []]));

    if (Array.isArray(state.groupedTranslations[folderName])) {
        state.groupedTranslations[folderName].forEach(g => {
            if (itemsByUrl.has(g.url)) g.items = itemsByUrl.get(g.url);
            else if (!Array.isArray(g.items)) g.items = [];
        });
    } else {
        state.groupedTranslations[folderName] = fetchedGroups;
    }

    if (state.searchGroupedTranslations && Array.isArray(state.searchGroupedTranslations[folderName])) {
        state.searchGroupedTranslations[folderName].forEach(g => {
            if (itemsByUrl.has(g.url)) g.items = itemsByUrl.get(g.url);
            else if (!Array.isArray(g.items)) g.items = [];
        });
    }

    if (state.loadedFolders) state.loadedFolders.add(folderName);
}

async function searchGroupedTranslationsOnServer(query, selectedFolder = '') {
    const cleanQ = (query || '').trim();
    if (!cleanQ) {
        state.searchGroupedTranslations = null;
        renderGroupedHistory(state.groupedTranslations, selectedFolder);
        return;
    }

    const params = new URLSearchParams({ search: cleanQ, t: String(Date.now()) });
    if (selectedFolder && selectedFolder !== '__all__') {
        params.set('folder', selectedFolder);
    }

    try {
        const res = await fetch(`/api/admin/tree_summary?${params.toString()}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        const matchedFolders = data.folders || {};

        // 이미 로드된 회차 items가 있으면 즉시 연결
        for (const fn in matchedFolders) {
            const baseList = (state.groupedTranslations && state.groupedTranslations[fn]) || [];
            const baseMap = new Map(baseList.filter(g => Array.isArray(g.items)).map(g => [g.url, g.items]));
            for (const ug of matchedFolders[fn]) {
                if (baseMap.has(ug.url)) {
                    ug.items = baseMap.get(ug.url);
                }
            }
        }
        state.searchGroupedTranslations = matchedFolders;
        renderGroupedHistory(state.searchGroupedTranslations, selectedFolder);
    } catch (err) {
        console.error('Server search failed:', err);
        showToast(`검색 실패: ${err.message}`, 'error');
    }
}

async function renderUrlGroupContent(listGroupEl) {
    const contentEl = listGroupEl.querySelector('.list-group-content');
    if (!contentEl || contentEl.querySelector('.history-table')) return; // Already rendered
    if (contentEl.dataset.loading === '1') return;

    const url = listGroupEl.dataset.url;
    const folderName = listGroupEl.dataset.folderName;
    const currentDataSource = getCurrentDataSource();
    const urlGroups = (currentDataSource && currentDataSource[folderName]) || [];
    const urlGroup = urlGroups.find(g => g.url === url);
    if (!urlGroup) return;

    if (!Array.isArray(urlGroup.items)) {
        contentEl.dataset.loading = '1';
        contentEl.innerHTML = `<div style="padding: 14px 18px; color: var(--text-muted, #888); font-size: 13px;">⏳ 단락 불러오는 중...</div>`;
        try {
            await ensureEpisodeItemsLoaded(folderName, url, urlGroup);
        } catch (err) {
            console.error('Failed to load episode items:', err);
            contentEl.innerHTML = `<div style="padding: 14px 18px; color: #ef4444; font-size: 13px;">⚠️ 단락 로딩 실패: ${escapeHtml(err.message)}</div>`;
            delete contentEl.dataset.loading;
            return;
        }
        delete contentEl.dataset.loading;
    }

    let items = (urlGroup.items || []).slice();
    if (state.currentSearch) {
        items = items.filter(t => 
            (t.original && t.original.toLowerCase().includes(state.currentSearch)) || 
            (t.translated && t.translated.toLowerCase().includes(state.currentSearch))
        );
    }
    if (state.isFindingEmpty && state.currentAbnormalFilter !== 'all') {
        items = items.filter(t => t.category === state.currentAbnormalFilter);
    }
    items.sort((a, b) => (a.pid || '').localeCompare(b.pid || '', undefined, { numeric: true, sensitivity: 'base' }));

    const itemsHtml = items.map(t => renderItem(t, url)).join('');
    contentEl.innerHTML = `
        <table class="history-table">
            <thead>
                <tr>
                    <th style="width: 44px; text-align: center;">선택</th>
                    <th style="width: 75px;">PID</th>
                    <th style="width: 42%;">원문 (일본어)</th>
                    <th style="width: 42%;">번역 (한국어)</th>
                    <th style="width: 150px; text-align: center;">관리</th>
                </tr>
            </thead>
            <tbody>${itemsHtml}</tbody>
        </table>
    `;
}

function renderItem(t, groupUrl = '') {
    const rawUrl = t.url || groupUrl || '';
    const targetUrl = rawUrl ? (rawUrl.split('#')[0] + '#' + (t.pid || '')) : '#';
    const date = new Date(t.timestamp * 1000);
    const dateStr = date.toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short' });
    const isChecked = state.selectedIds.has(t.id);

    let badgeHtml = '';
    if (state.isFindingEmpty && t.category) {
        const badgeClass = t.category === 'partial_untranslated' ? 'badge-partial' : 'badge-other-lang';
        const label = t.category_label || (t.category === 'partial_untranslated' ? '일부 미번역' : '다른 언어로 번역');
        let queuedBadge = '';
        if (t.is_queued_for_cleanup) {
            queuedBadge = ' <span class="category-badge badge-moved" title="원문 정리 섹션으로 이동된 상태입니다.">정리 대기</span>';
        }
        badgeHtml = `<div class="badge-wrapper"><span class="category-badge ${badgeClass}">${escapeHtml(label)}</span>${queuedBadge}</div>`;
    } else if (state.isCleanupQueue && t.category) {
        let badgeClass = 'badge-verbatim';
        if (t.category === 'paraphrased_jp' || t.category === 'paraphrased_zh') badgeClass = 'badge-paraphrased';
        else if (t.category === 'moved') badgeClass = 'badge-moved';
        badgeHtml = `<div class="badge-wrapper"><span class="category-badge ${badgeClass}">${escapeHtml(t.category_label || t.category)}</span></div>`;
    }

    const kwList = Array.isArray(t.untranslated_keywords) ? t.untranslated_keywords.join(',') : '';

    // 미번역 키워드 칩 (이상번역 모드 + partial_untranslated 또는 other_language 카테고리)
    let keywordChipsHtml = '';
    if (state.isFindingEmpty && (t.category === 'partial_untranslated' || t.category === 'other_language') && Array.isArray(t.untranslated_keywords) && t.untranslated_keywords.length > 0) {
        const chips = t.untranslated_keywords.map(kw =>
            `<button class="keyword-chip" data-keyword="${escapeHtml(kw)}" data-folder="${escapeHtml(t.folderName || '')}" title="'${escapeHtml(kw)}'을(를) 찾아 바꾸기">🔍 ${escapeHtml(kw)}</button>`
        ).join('');
        keywordChipsHtml = `<div class="keyword-chips-container">${chips}</div>`;
    }

    return `
        <tr class="history-item" data-id="${t.id}">
            <td class="item-checkbox-cell">
                <input type="checkbox" class="item-checkbox" data-id="${t.id}" ${isChecked ? 'checked' : ''}>
            </td>
            <td class="item-pid-cell">
                ${targetUrl !== '#' ? `
                <a href="${escapeHtml(targetUrl)}" target="lanovel_novel_reader" class="pid-badge" title="클릭 시 원본 소설 단락으로 이동" style="text-decoration: none; cursor: pointer;">${escapeHtml(t.pid)}</a>
                ` : `<span class="pid-badge">${escapeHtml(t.pid)}</span>`}
            </td>
            <td class="item-original-cell">
                <div class="original-cell-container">
                    <div class="text-content original-text" title="클릭 또는 드래그하여 원문을 복사할 수 있습니다.">${renderNovelRubyHtml(t.original)}</div>
                    <div class="original-actions" style="display: flex; gap: 6px; align-items: center; flex-wrap: wrap;">
                        <button class="btn btn-sm btn-copy-orig copy-orig-btn" title="원문 일본어 복사" data-original="${escapeHtml(t.original)}">
                            📋 원문 복사
                        </button>
                        ${targetUrl !== '#' ? `
                        <a href="${escapeHtml(targetUrl)}" target="lanovel_novel_reader" class="btn btn-sm btn-outline ext-link-btn" title="원본 소설의 해당 단락으로 즉시 이동" style="text-decoration: none; display: inline-flex; align-items: center; gap: 3px; font-size: 11.5px; padding: 2px 7px;">
                            🔗 원본 ↗
                        </a>
                        ` : ''}
                    </div>
                </div>
            </td>
            <td class="item-translated-cell">
                <div class="translated-cell-container">
                    ${badgeHtml}
                    ${keywordChipsHtml}
                    <div class="text-content translated-text" contenteditable="true" data-id="${t.id}" data-folder="${escapeHtml(t.folderName || '')}" data-keywords="${escapeHtml(kwList)}" data-original="${escapeHtml(t.original)}">${renderNovelRubyHtml(t.translated)}</div>
                    <div class="translated-actions">
                        <span class="edit-status-hint">✏️ 수정 가능</span>
                        <button class="btn btn-sm btn-save-inline save-item-btn" title="번역 수정 내용 저장">
                            💾 저장
                        </button>
                    </div>
                </div>
            </td>
            <td class="item-actions-container">
                <div class="item-date">${dateStr}</div>
                <div class="action-btn-clusters">
                    <!-- 1. AI 재번역 및 이상 제외 클러스터 (작업) -->
                    <div class="action-cluster work-cluster">
                        <button class="btn btn-sm btn-action retranslate-item-btn" title="고성능 AI 모델로 재번역">🔄 AI 재번역</button>
                        ${state.isFindingEmpty ? `
                            <button class="btn btn-sm btn-action-whitelist whitelist-item-btn" title="이 단락은 의도된 원문/외국어(일본어/영어/스페인어 등) 표기이므로 이상번역 찾기에서 제외합니다." data-id="${t.id}">🛡️ 이상 제외</button>
                        ` : ''}
                    </div>
                    <!-- 분리선: 오클릭 방지를 위한 시각적/물리적 격리 -->
                    <div class="action-divider"></div>
                    <!-- 2. 관리/위험 클러스터 (제외, 삭제) -->
                    <div class="action-cluster danger-cluster">
                        <button class="btn btn-sm btn-action-danger exclude-btn" title="번역에서 영구 제외">❌ 제외</button>
                        <button class="btn btn-sm btn-action-danger delete-btn" title="이 번역 항목 삭제">🗑️ 삭제</button>
                    </div>
                </div>
            </td>
        </tr>
    `;
}



async function createFolder() {
    const newName = dom.newFolderNameInput.value.trim();
    if (!newName) {
        showToast('폴더 이름을 입력하세요.', 'error');
        return;
    }

    try {
        const response = await fetch('/api/folders', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ folder_name: newName })
        });

        const result = await response.json();

        if (!response.ok) {
            throw new Error(result.message || `Server error: ${response.status}`);
        }

        showToast(result.message, 'success');
        dom.newFolderNameInput.value = '';
        
        // Fetch the updated folder list and repopulate the dropdown.
        const foldersRes = await fetch(`/folders?t=${Date.now()}`);
        if (foldersRes.ok) {
            state.allFolders = await foldersRes.json();
            populateFolderDropdowns(state.allFolders);
        }
        
        loadAndRenderGrouped(); // Reload all data to show the new folder
    } catch (error) {
        console.error("Failed to create folder:", error);
        showToast(`폴더 생성 실패: ${error.message}`, 'error');
    }
}

async function handleCheckboxChange(e) {
    const target = e.target;
    if (!target.matches('input[type="checkbox"]')) return;

    const currentData = getCurrentDataSource();

    if (target.classList.contains('folder-select-all-checkbox')) {
        const folderGroup = target.closest('.history-folder-group');
        if (!folderGroup) return;

        const folderName = folderGroup.dataset.folderName || folderGroup.querySelector('.folder-group-title')?.textContent?.split(' (')[0]?.trim() || '';
        let urlGroups = currentData[folderName] || [];
        if (!state.isFindingEmpty && !state.isCleanupQueue && urlGroups.some(ug => !Array.isArray(ug.items))) {
            target.disabled = true;
            try {
                await ensureFolderLoaded(folderName);
                urlGroups = getCurrentDataSource()[folderName] || [];
            } catch (err) {
                console.error('Folder load failed for select-all:', err);
                showToast('폴더 단락 불러오기 실패', 'error');
                target.checked = !target.checked;
                target.disabled = false;
                return;
            }
            target.disabled = false;
        }
        for (const ug of urlGroups) {
            for (const item of ug.items || []) {
                if (state.currentSearch) {
                    const m = (item.original && item.original.toLowerCase().includes(state.currentSearch)) ||
                        (item.translated && item.translated.toLowerCase().includes(state.currentSearch));
                    if (!m) continue;
                }
                if (target.checked) {
                    state.selectedIds.add(item.id);
                } else {
                    state.selectedIds.delete(item.id);
                }
            }
        }

        const groupCheckboxes = folderGroup.querySelectorAll('.group-select-all-checkbox');
        groupCheckboxes.forEach(cb => {
            cb.checked = target.checked;
        });

        const itemCheckboxes = folderGroup.querySelectorAll('.item-checkbox');
        itemCheckboxes.forEach(cb => {
            cb.checked = target.checked;
        });
    } else if (target.classList.contains('group-select-all-checkbox')) {
        const urlGroup = target.closest('.list-group');
        if (!urlGroup) return;

        const url = urlGroup.dataset.url;
        const folderName = urlGroup.dataset.folderName;
        const urlGroups = currentData[folderName] || [];
        const foundGroup = urlGroups.find(g => g.url === url);
        if (foundGroup) {
            if (!Array.isArray(foundGroup.items)) {
                target.disabled = true;
                try {
                    await ensureEpisodeItemsLoaded(folderName, url, foundGroup);
                } catch (err) {
                    console.error('Episode load failed for select-all:', err);
                    showToast('회차 단락 불러오기 실패', 'error');
                    target.checked = !target.checked;
                    target.disabled = false;
                    return;
                }
                target.disabled = false;
            }
            for (const item of foundGroup.items || []) {
                if (state.currentSearch) {
                    const m = (item.original && item.original.toLowerCase().includes(state.currentSearch)) ||
                        (item.translated && item.translated.toLowerCase().includes(state.currentSearch));
                    if (!m) continue;
                }
                if (target.checked) {
                    state.selectedIds.add(item.id);
                } else {
                    state.selectedIds.delete(item.id);
                }
            }
        }
        
        const itemCheckboxes = urlGroup.querySelectorAll('.item-checkbox');
        itemCheckboxes.forEach(cb => {
            cb.checked = target.checked;
        });
    } else if (target.classList.contains('item-checkbox')) {
        const id = parseInt(target.dataset.id);
        if (target.checked) {
            state.selectedIds.add(id);
        } else {
            state.selectedIds.delete(id);
        }
    }

    updateBulkActionPanel();
}



async function handleHistoryClick(e) {
    const target = e.target;

    // Ignore clicks on checkboxes, they are handled by a different listener
    if (target.matches('input[type="checkbox"]')) {
        return;
    }

    // 0. Handle Censored Novels Section Master Toggle Bar (ON/OFF)
    const censoredToggleBar = target.closest('.censored-novels-toggle-bar');
    if (censoredToggleBar) {
        const masterSection = censoredToggleBar.closest('.censored-novels-master-section');
        const body = masterSection?.querySelector('.censored-novels-group-body');
        const willExpand = body ? body.classList.contains('collapsed') : !state.isCensoredSectionExpanded;
        setCensoredSectionExpanded(masterSection, willExpand);
        return;
    }

    // 1. Handle Folder Name Edit & Folder Delete
    const editFolderBtn = target.closest('.edit-folder-name-btn');
    if (editFolderBtn) {
        e.stopPropagation();
        const oldFolderName = editFolderBtn.dataset.folderName;
        const newFolderName = prompt(`'${oldFolderName}' 폴더의 새 이름을 입력하세요:`, oldFolderName);
        if (newFolderName && newFolderName.trim() !== '' && newFolderName.trim() !== oldFolderName) {
            renameFolder(oldFolderName, newFolderName.trim());
        }
        return; // Action handled
    }

    const deleteFolderBtn = target.closest('.delete-folder-btn');
    if (deleteFolderBtn) {
        e.stopPropagation();
        const targetFolderName = deleteFolderBtn.dataset.folderName;
        const epCount = Number(deleteFolderBtn.dataset.episodeCount || 0);
        const itemCount = Number(deleteFolderBtn.dataset.itemCount || 0);
        await deleteFolder(targetFolderName, epCount, itemCount);
        return; // Action handled
    }

    // 2. Handle URL-level actions (Title Edit, Apply, Episode toggle)
    const urlHeader = target.closest('.list-group-header');
    if (urlHeader) {
        if (target.closest('.edit-title-btn')) {
            const btn = target.closest('.edit-title-btn');
            const url = btn.dataset.url;
            const titleElement = urlHeader.querySelector('.list-group-title');
            const currentTitle = titleElement ? titleElement.textContent : '';
            const newTitle = prompt("새 회차 제목을 입력하세요:", currentTitle);
            if (newTitle && newTitle !== currentTitle) {
                if (titleElement) titleElement.textContent = newTitle;
                try {
                    await fetch('/translations/url_title', {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ url: url, title: newTitle })
                    });
                    showToast('회차 제목이 수정되었습니다.', 'success');
                } catch (error) {
                    showToast('제목 수정에 실패했습니다.', 'error');
                    if (titleElement) titleElement.textContent = currentTitle;
                }
            }
            return; // Action handled
        }

        if (target.closest('.btn-apply')) {
            const btn = target.closest('.btn-apply');
            const url = btn.dataset.url;
            toggleApplyStatus(url, btn); // Pass button for optimistic UI update
            return; // Action handled
        }

        if (target.closest('.ext-link-btn')) {
            // Let the browser open the external novel link naturally in new tab
            return;
        }

        if (target.closest('.group-select-all-checkbox') || target.closest('.checkbox-container')) {
            return; // Handled by change listener
        }

        // 미분류 소설 보관함(드로어) 내부의 회차 토글은 renderUnclassifiedEpisodes 자체 핸들러가 처리
        if (urlHeader.closest('#unclassifiedEpisodeListContainer')) {
            return;
        }

        // Clicking anywhere else in the episode header (title, chevron, or row background) toggles the episode
        const listGroupEl = urlHeader.closest('.list-group');
        const contentEl = urlHeader.nextElementSibling;
        const isExpanding = contentEl.classList.contains('collapsed');

        if (isExpanding) {
            contentEl.classList.remove('collapsed');
            const icon = urlHeader.querySelector('.list-group-toggle');
            if (icon) {
                icon.classList.remove('collapsed');
                icon.textContent = 'expand_more';
            }
            await renderUrlGroupContent(listGroupEl);
        } else {
            contentEl.classList.add('collapsed');
            const icon = urlHeader.querySelector('.list-group-toggle');
            if (icon) {
                icon.classList.add('collapsed');
                icon.textContent = 'chevron_right';
            }
        }
        return;
    }

    // 3. Handle Item-level actions (Save, Copy, Exclude, Delete)
    const itemRow = target.closest('.history-item');
    if (itemRow) {
        const id = parseInt(itemRow.dataset.id);

        // 원문 복사 버튼 처리 (원문 텍스트 복사 및 시각 피드백)
        const copyOrigBtn = target.closest('.copy-orig-btn') || (target.classList.contains('copy-btn') ? target : null);
        if (copyOrigBtn) {
            const originalText = copyOrigBtn.dataset.original || itemRow.querySelector('.original-text')?.textContent;
            if (originalText) {
                navigator.clipboard.writeText(originalText);
                showToast('원문이 클립보드에 복사되었습니다.', 'success');
                const origHtml = copyOrigBtn.innerHTML;
                copyOrigBtn.innerHTML = '✅ 복사 완료!';
                copyOrigBtn.classList.add('copied');
                setTimeout(() => {
                    copyOrigBtn.innerHTML = origHtml;
                    copyOrigBtn.classList.remove('copied');
                }, 1500);
            }
            return;
        }

        const whitelistBtn = target.closest('.whitelist-item-btn');
        if (whitelistBtn) {
            try {
                const res = await fetch('/translations/abnormal_whitelist/add', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ ids: [id] })
                });
                if (!res.ok) throw new Error('서버 응답 오류');
                itemRow.style.transition = 'opacity 0.25s, transform 0.25s';
                itemRow.style.opacity = '0';
                itemRow.style.transform = 'translateX(20px)';
                setTimeout(() => itemRow.remove(), 250);
                showToast('해당 단락이 이상번역 검사에서 제외되었습니다.', 'success');
                window.dispatchEvent(new CustomEvent('lanovel:refresh-notifications'));
            } catch (err) {
                console.error('이상번역 제외 실패:', err);
                showToast(`이상번역 제외 실패: ${err.message}`, 'error');
            }
            return;
        }

        const deleteBtn = target.closest('.delete-btn');
        if (deleteBtn) {
            if (!confirm('이 번역을 삭제하시겠습니까?')) return;
            try {
                const response = await fetch(`/translations/delete`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ ids: [id] })
                });
                const result = await response.json().catch(() => ({}));
                if (!response.ok) {
                    throw new Error(result.detail || `Server error: ${response.status}`);
                }
                itemRow.remove();
                showToast('삭제되었습니다.', 'success');
            } catch (error) {
                console.error('Failed to delete translation:', error);
                showToast(`삭제 실패: ${error.message}`, 'error');
            }
            return;
        }

        const excludeBtn = target.closest('.exclude-btn');
        if (excludeBtn) {
            if (!confirm('이 문장을 번역에서 영구적으로 제외하시겠습니까?')) return;
            try {
                const response = await fetch(`/translations/exclude`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ ids: [id] })
                });
                if (!response.ok) throw new Error('Server responded with an error');
                itemRow.remove();
                showToast('문장이 제외되고 삭제되었습니다.', 'success');
            } catch (error) {
                console.error('Failed to exclude translation:', error);
                showToast('문장 제외에 실패했습니다.', 'error');
            }
            return;
        }

        const retransBtn = target.closest('.retranslate-item-btn');
        if (retransBtn) {
            const originalItem = findTranslationById(id);
            if (!originalItem) {
                showToast('오류: 재번역할 항목을 찾을 수 없습니다.', 'error');
                return;
            }
            if (!confirm(`이 문장을 고성능 모델로 재번역하시겠습니까?\n\n원문: ${originalItem.original}`)) return;

            const translatedCell = itemRow.querySelector('.translated-text');
            const prevText = translatedCell.textContent;
            retransBtn.disabled = true;
            translatedCell.textContent = '⏳ 고성능 모델로 재번역 중...';

            try {
                const response = await fetch('/translate', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        items: [{ id: String(originalItem.pid || id), text: originalItem.original }],
                        url: originalItem.url || '',
                        is_retranslation: true
                    })
                });

                if (!response.ok) {
                    const errData = await response.json().catch(() => ({ detail: `HTTP ${response.status}` }));
                    throw new Error(errData.detail || '재번역 API 호출 실패');
                }

                const data = await response.json();
                if (data.translations && data.translations.length > 0) {
                    const newTranslated = data.translations[0].translated;
                    translatedCell.innerHTML = renderNovelRubyHtml(newTranslated);

                    // DB 저장
                    const updatedItemPayload = {
                        ...originalItem,
                        translated: newTranslated,
                        timestamp: Math.floor(Date.now() / 1000)
                    };
                    delete updatedItemPayload.id;

                    await fetch('/translations/upsert', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify([updatedItemPayload])
                    });

                    originalItem.translated = newTranslated;
                    originalItem.timestamp = updatedItemPayload.timestamp;

                    const dateElement = itemRow.querySelector('.item-date');
                    if (dateElement) {
                        const date = new Date(updatedItemPayload.timestamp * 1000);
                        dateElement.textContent = date.toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short' });
                    }
                    showToast('고성능 모델로 재번역 및 저장되었습니다.', 'success');
                } else {
                    throw new Error('재번역 결과를 받지 못했습니다.');
                }
            } catch (error) {
                console.error('재번역 실패:', error);
                translatedCell.textContent = prevText;
                showToast(`재번역 실패: ${error.message}`, 'error');
            } finally {
                retransBtn.disabled = false;
            }
            return;
        }

        const saveBtn = target.closest('.save-item-btn');
        if (saveBtn) {
            const newTranslatedText = itemRow.querySelector('.translated-text').textContent;
            const originalItem = findTranslationById(id);
            if (!originalItem) {
                showToast('오류: 저장할 원본 항목을 찾을 수 없습니다.', 'error');
                return;
            }
            const rowFolder = itemRow.closest('.folder-group')?.dataset?.folder || itemRow.querySelector('.translated-text')?.dataset?.folder;
            const effectiveFolder = (originalItem.folderName && originalItem.folderName !== '미분류' && originalItem.folderName !== 'Unknown') ? originalItem.folderName : (rowFolder && rowFolder !== '미분류' ? rowFolder : null);
            const updatedItemPayload = {
                ...originalItem,
                folderName: effectiveFolder || originalItem.folderName,
                translated: newTranslatedText,
                timestamp: originalItem.timestamp || Math.floor(Date.now() / 1000)
            };
            delete updatedItemPayload.id;
            try {
                const response = await fetch('/translations/upsert', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify([updatedItemPayload])
                });
                if (!response.ok) {
                    const errorData = await response.json();
                    throw new Error(`Server error: ${response.status} - ${errorData.detail || 'Unknown error'}`);
                }
                showToast('저장되었습니다.');
                originalItem.translated = newTranslatedText;
                originalItem.timestamp = updatedItemPayload.timestamp;
                const dateElement = itemRow.querySelector('.item-date');
                if(dateElement) {
                     const date = new Date(updatedItemPayload.timestamp * 1000);
                     dateElement.textContent = date.toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short' });
                }
            } catch (error) {
                console.error('Failed to save translation:', error);
                showToast(`저장 실패: ${error.message}`, 'error');
            }
            return;
        }
        return; // Action handled
    }

    // 4. Handle Folder expand/collapse & Toggle All Episodes
    const folderHeader = target.closest('.folder-group-header');
    if (folderHeader) {
        if (target.closest('.folder-select-all-checkbox') || target.closest('.checkbox-container')) {
            return; // Handled by change listener
        }

        // Toggle all episodes button in this folder
        const toggleAllBtn = target.closest('.toggle-all-episodes-btn');
        if (toggleAllBtn) {
            const folderGroup = folderHeader.closest('.history-folder-group');
            const folderName = folderGroup?.dataset?.folderName || '';
            const folderContent = folderHeader.nextElementSibling;
            if (folderContent.classList.contains('collapsed')) {
                folderContent.classList.remove('collapsed');
                folderHeader.querySelector('.folder-group-toggle')?.classList.remove('collapsed');
            }
            const isExpandingAll = toggleAllBtn.textContent.includes('펼치기');
            if (isExpandingAll && !state.isFindingEmpty && !state.isCleanupQueue && folderName) {
                toggleAllBtn.disabled = true;
                toggleAllBtn.textContent = '⏳ 불러오는 중...';
                try {
                    await ensureFolderLoaded(folderName);
                } catch (err) {
                    console.error('Failed to load folder for expand all:', err);
                    showToast('폴더 단락 로딩 실패', 'error');
                    toggleAllBtn.disabled = false;
                    toggleAllBtn.textContent = '모든 회차 펼치기';
                    return;
                }
                toggleAllBtn.disabled = false;
            }
            const listGroups = folderContent.querySelectorAll('.list-group');
            for (const lg of listGroups) {
                const content = lg.querySelector('.list-group-content');
                const toggle = lg.querySelector('.list-group-toggle');
                if (isExpandingAll) {
                    content?.classList.remove('collapsed');
                    if (toggle) {
                        toggle.classList.remove('collapsed');
                        toggle.textContent = 'expand_more';
                    }
                    await renderUrlGroupContent(lg);
                } else {
                    content?.classList.add('collapsed');
                    if (toggle) {
                        toggle.classList.add('collapsed');
                        toggle.textContent = 'chevron_right';
                    }
                }
            }
            toggleAllBtn.textContent = isExpandingAll ? '모든 회차 접기' : '모든 회차 펼치기';
            return;
        }

        // Toggle novel folder
        const folderContent = folderHeader.nextElementSibling;
        const toggle = folderHeader.querySelector('.folder-group-toggle');
        const isExpanding = folderContent.classList.contains('collapsed');
        if (isExpanding) {
            folderContent.classList.remove('collapsed');
            if (toggle) toggle.classList.remove('collapsed');
        } else {
            folderContent.classList.add('collapsed');
            if (toggle) toggle.classList.add('collapsed');
        }
        return;
    }
}
async function toggleApplyStatus(url, button) {
    const cleanUrl = url.split('#')[0].replace(/\/$/, '');
    const shouldApply = !button.classList.contains('applied');

    try {
        const response = await fetch('/api/urls/apply', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: cleanUrl, apply: shouldApply })
        });

        if (!response.ok) {
            throw new Error(`Server error: ${response.statusText}`);
        }

        // Update UI optimistically
        if (shouldApply) {
            state.appliedUrlsSet.add(cleanUrl);
            button.textContent = '해제';
            button.classList.add('applied');
        } else {
            state.appliedUrlsSet.delete(cleanUrl);
            button.textContent = '적용';
            button.classList.remove('applied');
        }
        showToast(shouldApply ? '적용 설정 완료' : '적용 설정 해제', 'success');

    } catch (error) {
        console.error('Failed to toggle apply status:', error);
        showToast('상태 변경에 실패했습니다.', 'error');
    }
}

function updateBulkActionPanel() {
    const hasSelection = state.selectedIds.size > 0;

    if (hasSelection) {
        dom.bulkActionsPanel.style.display = 'flex';
        dom.selectionCount.textContent = `${state.selectedIds.size}개 선택됨`;
    } else {
        dom.bulkActionsPanel.style.display = 'none';
    }

    if (dom.bulkWhitelistAbnormalBtn) {
        dom.bulkWhitelistAbnormalBtn.style.display = (hasSelection && state.isFindingEmpty) ? 'inline-flex' : 'none';
    }
    if (dom.bulkMoveToCleanupBtn) {
        dom.bulkMoveToCleanupBtn.style.display = (hasSelection && state.isFindingEmpty) ? 'inline-flex' : 'none';
    }

    if (dom.deleteSelectedBtn) dom.deleteSelectedBtn.disabled = !hasSelection;
    if (dom.moveSelectedToFolderDropdown) dom.moveSelectedToFolderDropdown.disabled = !hasSelection;
    if (dom.retranslateSelectedBtn) dom.retranslateSelectedBtn.disabled = !hasSelection;
    if (dom.copySelectedOriginalBtn) dom.copySelectedOriginalBtn.disabled = !hasSelection;
    if (dom.bulkFindReplaceBtn) dom.bulkFindReplaceBtn.disabled = !hasSelection;
    if (dom.excludeSelectedBtn) dom.excludeSelectedBtn.disabled = !hasSelection;
}

function deselectAll() {
    state.selectedIds.clear();
    const checkboxes = dom.historyContainer.querySelectorAll('input[type="checkbox"]');
    checkboxes.forEach(cb => { cb.checked = false; });
    updateBulkActionPanel();
    showToast('선택이 해제되었습니다.', 'info');
}

function copySelectedOriginals() {
    if (state.selectedIds.size === 0) return;
    const originals = [];
    for (const id of state.selectedIds) {
        const item = findTranslationById(id);
        if (item && item.original) {
            originals.push(item.original);
        }
    }
    if (originals.length === 0) {
        showToast('복사할 원문이 없습니다.', 'error');
        return;
    }
    const text = originals.join('\n\n');
    navigator.clipboard.writeText(text);
    showToast(`선택한 ${originals.length}개 단락의 원문이 클립보드에 복사되었습니다.`, 'success');
}

async function excludeSelectedTranslations() {
    if (state.selectedIds.size === 0) return;
    const count = state.selectedIds.size;
    if (!confirm(`선택한 ${count}개 문장을 번역에서 영구적으로 제외하시겠습니까?\n(제외된 문장은 삭제되며, 이후 웹페이지 번역 시에도 자동으로 건너뜁니다.)`)) return;

    try {
        const response = await fetch('/translations/exclude', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ids: Array.from(state.selectedIds) })
        });
        if (!response.ok) throw new Error('서버 응답 오류');
        showToast(`${count}개의 문장이 제외되고 삭제되었습니다.`, 'success');
        state.selectedIds.clear();
        if (state.isFindingEmpty) {
            window.dispatchEvent(new CustomEvent('lanovel:refresh-abnormal'));
        } else if (state.isCleanupQueue) {
            window.dispatchEvent(new CustomEvent('lanovel:refresh-cleanup'));
        } else {
            loadAndRenderGrouped();
        }
    } catch (err) {
        console.error('문장 일괄 제외 실패:', err);
        showToast(`문장 제외 실패: ${err.message}`, 'error');
    }
}

async function retranslateSelectedTranslations() {
    if (state.selectedIds.size === 0) return;
    const count = state.selectedIds.size;
    if (!confirm(`선택한 ${count}개의 단락을 고성능 AI 모델로 일괄 재번역하시겠습니까?`)) return;

    const itemsToRetranslate = [];
    for (const id of state.selectedIds) {
        const item = findTranslationById(id);
        if (item && item.original) {
            itemsToRetranslate.push(item);
        }
    }

    if (itemsToRetranslate.length === 0) {
        showToast('재번역할 문장을 찾을 수 없습니다.', 'error');
        return;
    }

    showToast(`${count}개 단락 재번역을 시작합니다...`, 'info');
    if (dom.retranslateSelectedBtn) dom.retranslateSelectedBtn.disabled = true;

    const CHUNK_SIZE = 10;
    let successCount = 0;
    let failCount = 0;

    try {
        for (let i = 0; i < itemsToRetranslate.length; i += CHUNK_SIZE) {
            const chunk = itemsToRetranslate.slice(i, i + CHUNK_SIZE);
            const reqPayload = {
                items: chunk.map(it => ({ id: String(it.pid || it.id), text: it.original })),
                url: chunk[0].url || '',
                is_retranslation: true
            };

            try {
                const res = await fetch('/translate', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(reqPayload)
                });

                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                const data = await res.json();
                const translations = data.translations || [];

                const upsertPayload = [];
                const now = Math.floor(Date.now() / 1000);

                for (const t of translations) {
                    const matched = chunk.find(it => String(it.pid || it.id) === String(t.id));
                    if (matched) {
                        matched.translated = t.translated;
                        matched.timestamp = now;

                        const p = { ...matched, translated: t.translated, timestamp: now };
                        delete p.id;
                        upsertPayload.push(p);
                        successCount++;
                    }
                }

                if (upsertPayload.length > 0) {
                    await fetch('/translations/upsert', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(upsertPayload)
                    });
                }
            } catch (err) {
                console.error('청크 재번역 실패:', err);
                failCount += chunk.length;
            }
        }

        showToast(`재번역 완료: ${successCount}건 성공${failCount > 0 ? `, ${failCount}건 실패` : ''}`, successCount > 0 ? 'success' : 'error');
        state.selectedIds.clear();
        if (state.isFindingEmpty) {
            window.dispatchEvent(new CustomEvent('lanovel:refresh-abnormal'));
        } else if (state.isCleanupQueue) {
            window.dispatchEvent(new CustomEvent('lanovel:refresh-cleanup'));
        } else {
            loadAndRenderGrouped();
        }
    } finally {
        if (dom.retranslateSelectedBtn) dom.retranslateSelectedBtn.disabled = false;
    }
}

function getTranslationsList(selectedOnly = false) {
    const list = [];
    const source = state.isFindingEmpty ? state.rawAbnormalData : (state.isCleanupQueue ? state.rawCleanupData : state.groupedTranslations);
    if (!source) return list;

    for (const folderName in source) {
        if (folderName.startsWith('_')) continue;
        const groups = source[folderName];
        if (!Array.isArray(groups)) continue;
        for (const grp of groups) {
            for (const item of (grp.items || [])) {
                if (!selectedOnly || state.selectedIds.has(item.id)) {
                    list.push({
                        ...item,
                        folderName: item.folderName || folderName,
                        title: item.title || grp.title || grp.url
                    });
                }
            }
        }
    }
    return list;
}

async function deleteSelectedTranslations() {
    if (state.selectedIds.size === 0 || !confirm(`정말로 ${state.selectedIds.size}개의 번역을 삭제하시겠습니까?`)) return;
    
    const idsToDelete = Array.from(state.selectedIds);
    try {
        const response = await fetch(`/translations/delete`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ids: idsToDelete })
        });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(result.detail || `Server error: ${response.status}`);
        }
        showToast(`${idsToDelete.length}개의 항목이 삭제되었습니다.`, 'success');
        state.selectedIds.clear();
        loadAndRenderGrouped();
    } catch (error) {
        console.error('Failed to delete selected translations:', error);
        showToast(`삭제 실패: ${error.message}`, 'error');
    }
}

async function moveSelectedTranslationsToFolder(event) {
    if (state.selectedIds.size === 0) return;
    const newFolderName = event.target.value;
    if (newFolderName === "") return;

    const idsToMove = Array.from(state.selectedIds);
    const folderForAPI = newFolderName === "__no_folder__" ? null : newFolderName;

    if (!confirm(`${idsToMove.length}개의 항목을 '${newFolderName}' 폴더로 이동하시겠습니까?`)) return;

    await fetch('/translations/move', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: idsToMove, folder_name: folderForAPI }) });
    showToast(`${idsToMove.length}개의 항목이 이동되었습니다.`, 'success');
    state.selectedIds.clear();
    loadAndRenderGrouped();
}

async function renameFolder(oldName, newName) {
    try {
        const response = await fetch(`/api/folders/${encodeURIComponent(oldName)}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ new_name: newName })
        });

        const result = await response.json();

        if (!response.ok) {
            throw new Error(result.detail || `Server error: ${response.status}`);
        }

        showToast(result.message, 'success');
        loadAndRenderGrouped(); // Reload data to show changes
    } catch (error) {
        console.error("Failed to rename folder:", error);
        showToast(`폴더 이름 변경 실패: ${error.message}`, 'error');
    }
}

async function deleteFolder(folderName, epCount = 0, itemCount = 0) {
    if (!folderName) return;
    const isEmpty = Number(epCount) === 0 && Number(itemCount) === 0;
    const confirmMsg = isEmpty
        ? `'${folderName}' 빈 폴더를 삭제하시겠습니까?\n(서재·고정·태그 등 폴더 메타데이터가 함께 정리됩니다.)`
        : `'${folderName}' 폴더에는 ${Number(epCount).toLocaleString()}개 회차(${Number(itemCount).toLocaleString()}개 단락)가 남아 있습니다.\n폴더와 내부 번역 데이터를 모두 영구 삭제하시겠습니까?\n(번역을 보존하려면 먼저 다른 폴더로 이동해 비운 뒤 삭제하세요.)`;
    if (!confirm(confirmMsg)) return;

    const mode = isEmpty ? 'empty_only' : 'delete_all';
    try {
        const response = await fetch(`/api/folders/${encodeURIComponent(folderName)}?mode=${mode}`, {
            method: 'DELETE',
        });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(result.detail || result.message || `Server error: ${response.status}`);
        }
        showToast(result.message || `폴더 '${folderName}'이(가) 삭제되었습니다.`, 'success');
        if (dom.folderFilterDropdown && dom.folderFilterDropdown.value === folderName) {
            dom.folderFilterDropdown.value = '';
        }
        await loadAndRenderGrouped();
    } catch (error) {
        console.error("Failed to delete folder:", error);
        showToast(`폴더 삭제 실패: ${error.message}`, 'error');
    }
}


export function refreshActiveView() {
    if (state.isFindingEmpty) {
        window.dispatchEvent(new CustomEvent('lanovel:refresh-abnormal'));
    } else if (state.isCleanupQueue) {
        window.dispatchEvent(new CustomEvent('lanovel:refresh-cleanup'));
    } else {
        loadAndRenderGrouped();
    }
}

export {
    loadAndRenderGrouped,
    updateStatistics,
    populateFolderDropdowns,
    renderGroupedHistory,
    renderUrlGroupContent,
    renderItem,
    handleCheckboxChange,
    handleHistoryClick,
    toggleApplyStatus,
    updateBulkActionPanel,
    deselectAll,
    copySelectedOriginals,
    excludeSelectedTranslations,
    retranslateSelectedTranslations,
    deleteSelectedTranslations,
    moveSelectedTranslationsToFolder,
    renameFolder,
    deleteFolder,
    createFolder,
    updateSearchJumpUI,
    jumpToMatchingNovel,
    searchGroupedTranslationsOnServer,
    ensureEpisodeItemsLoaded,
    ensureFolderLoaded
};
