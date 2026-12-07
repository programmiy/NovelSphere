import { detectStatusBlocks } from './status_hud.js?v=1.0';

document.addEventListener('DOMContentLoaded', async () => {
    // --- DOM Elements ---
    const bookTitleElement = document.getElementById('book-title');
    const chapterTitleElement = document.getElementById('chapter-title');
    const contentArea = document.getElementById('content-area');
    const bookContainer = document.getElementById('book-container');
    const viewerContainer = document.querySelector('.viewer-container');
    const pageIndicator = document.getElementById('page-indicator');
    const readingProgressBar = document.getElementById('reading-progress-bar');

    // Header buttons
    const tocBtn = document.getElementById('toc-btn');
    const readerSettingsBtn = document.getElementById('reader-settings-btn');
    const focusModeBtn = document.getElementById('focus-mode-btn');
    const nightModeBtn = document.getElementById('night-mode-btn');
    const shortcutHelpBtn = document.getElementById('shortcut-help-btn');

    // Navigation buttons
    const prevPageBtn = document.getElementById('prev-page-btn');
    const nextPageBtn = document.getElementById('next-page-btn');

    // Review Status Element & State
    const viewerReviewToggleBtn = document.getElementById('viewer-review-toggle-btn');
    let isCurrentChapterReviewed = false;
    let chapterUrlsMeta = [];
    let chapterHealthMap = new Map();

    // Sidebar Elements (TOC)
    const sidebar = document.getElementById('toc-sidebar');
    const closeSidebarBtn = document.getElementById('close-sidebar-btn');
    const tocList = document.getElementById('toc-list');
    const viewOriginalBtn = document.getElementById('view-original-btn');
    const tocSearchInput = document.getElementById('toc-search-input');
    const tocJumpInput = document.getElementById('toc-jump-input');
    const tocJumpBtn = document.getElementById('toc-jump-btn');
    const tocPrevChapterBtn = document.getElementById('toc-prev-chapter-btn');
    const tocNextChapterBtn = document.getElementById('toc-next-chapter-btn');
    const tocCurrentIndexLabel = document.getElementById('toc-current-index-label');

    // Settings Drawer Elements
    const settingsDrawer = document.getElementById('reader-settings-panel');
    const closeSettingsBtn = document.getElementById('close-settings-btn');
    const fontSizeSlider = document.getElementById('font-size-slider');
    const fontSizeVal = document.getElementById('font-size-val');
    const fontDecreaseBtn = document.getElementById('font-decrease-btn');
    const fontIncreaseBtn = document.getElementById('font-increase-btn');
    const toggleOriginalSwitch = document.getElementById('toggle-original-switch');
    const dialogueFocusBtn = document.getElementById('dialogue-focus-btn');
    const toggleDialogueFocusSwitch = document.getElementById('toggle-dialogue-focus-switch');
    const toggleStatusHudSwitch = document.getElementById('toggle-status-hud-switch');
    const toggleBookStatusHudDisableSwitch = document.getElementById('toggle-book-status-hud-disable-switch');
    const bookStatusHudSection = document.getElementById('book-status-hud-section');
    const ambientSoundBtn = document.getElementById('ambient-sound-btn');
    const ambientTrackStatus = document.getElementById('ambient-track-status');
    const ambientVolumeSlider = document.getElementById('ambient-volume-slider');
    const sfxVolumeSlider = document.getElementById('sfx-volume-slider');
    const sfxVolumeVal = document.getElementById('sfx-volume-val');

    // Shortcut Help Modal
    const shortcutModal = document.getElementById('shortcut-help-modal');
    const closeShortcutModalBtn = document.getElementById('close-shortcut-modal-btn');
    const closeShortcutBottomBtn = document.getElementById('close-shortcut-bottom-btn');

    // Dictionary & Corpus Study Drawer Elements
    const dictStudyBtn = document.getElementById('dict-study-btn');
    const handoffSendBtn = document.getElementById('handoff-send-btn');
    const dictSidebar = document.getElementById('dict-sidebar');
    const closeDictSidebarBtn = document.getElementById('close-dict-sidebar-btn');
    const dictSearchInput = document.getElementById('dict-search-input');
    const dictClearBtn = document.getElementById('dict-clear-btn');
    const dictSearchBtn = document.getElementById('dict-search-btn');
    const dictLinkNaver = document.getElementById('dict-link-naver');
    const dictLinkWeblio = document.getElementById('dict-link-weblio');
    const dictLinkJisho = document.getElementById('dict-link-jisho');
    const dictStatsContainer = document.getElementById('dict-stats-container');
    const dictStatsText = document.getElementById('dict-stats-text');
    const dictCandidatesWrap = document.getElementById('dict-candidates-wrap');
    const dictExamplesList = document.getElementById('dict-examples-list');
    const dictSelectionPill = document.getElementById('dict-selection-pill');

    // Overlay & Mobile Nav
    const overlay = document.getElementById('overlay');
    const mobileNavSetting = document.getElementById('mobile-nav-setting');

    // Illustration Lightbox
    const illuLightbox = document.getElementById('illustration-lightbox');
    const illuLightboxImg = document.getElementById('illu-lightbox-img');
    const illuLightboxCaption = document.getElementById('illu-lightbox-caption');
    const illuLightboxClose = document.getElementById('illu-lightbox-close');

    // --- State ---
    const urlParams = new URLSearchParams(window.location.search);
    const bookName = urlParams.get('book');
    const paramTitle = urlParams.get('title') || urlParams.get('url');

    let chapterTitles = [];
    let currentChapterIndex = -1;
    let currentChapterItems = [];
    let currentChapterIllustrations = [];
    let currentChapterFlowItems = [];
    let currentChapterDiffMap = new Map();
    let rawViewBlockKeys = new Set();
    let diffOpenBlockKeys = new Set();
    let collapsedBlockKeys = new Set();
    let pages = [];
    let currentPageInChapter = 0;
    let saveTimeout = null;

    // Dictionary & Editing State
    let activeEditingItem = null;
    let currentDictKeyword = '';

    // Preferences State
    let prefs = {
        theme: 'paper', // 'paper', 'white', 'sepia', 'dark', 'oled'
        font: 'batang',  // 'batang', 'myeongjo', 'pretendard', 'sans'
        fontSize: 18,
        lineHeight: 1.8,
        width: 840,
        mode: 'paging',  // 'paging', 'scroll'
        showOriginal: false,
        dialogueFocus: false,
        statusHud: true,
        disabledHudBooks: []
    };

    function isStatusHudActiveForBook() {
        if (!prefs.statusHud) return false;
        const disabled = Array.isArray(prefs.disabledHudBooks) ? prefs.disabledHudBooks : [];
        return !bookName || !disabled.includes(bookName);
    }

    // Touch State
    let touchStartX = 0;
    let touchStartY = 0;
    const isMobile = 'ontouchstart' in window || navigator.maxTouchPoints > 0;
    let mobileNavMode = 'both'; // 'both', 'tap', 'swipe'

    // --- Toast Function ---
    function showToast(message, duration = 2000) {
        let toast = document.getElementById('viewer-toast');
        if (!toast) {
            toast = document.createElement('div');
            toast.id = 'viewer-toast';
            toast.className = 'toast';
            document.body.appendChild(toast);
        }
        toast.textContent = message;
        toast.style.display = 'flex';
        clearTimeout(toast._timeout);
        toast._timeout = setTimeout(() => {
            toast.style.display = 'none';
        }, duration);
    }

    // --- Utilities ---
    function escapeHtml(text) {
        if (text === null || text === undefined) return '';
        const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' };
        return text.toString().replace(/[&<>"']/g, m => map[m]);
    }

    // --- Ruby & Bouten Parser (Publisher Style) ---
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
        const clean = base.trim();
        if (!clean) return true;
        if (/^(?:【[^【】]+】|\[[^\[\]]+\]|『[^『』]+』)$/.test(clean)) {
            return clean.length > 32;
        }
        if (clean.length > 16) return true;
        if (/(?:에서의|에게서|으로부터|로부터|한테서|까지도|까지는|부터는|이라고|이라는|라며|라고)$/.test(clean)) {
            return true;
        }
        return false;
    }

    function renderNovelRubyHtml(text) {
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

    // --- Preferences System ---
    function loadPreferences() {
        try {
            const saved = localStorage.getItem('lanovel_reader_prefs');
            if (saved) {
                const parsed = JSON.parse(saved);
                prefs = { ...prefs, ...parsed };
            }
            // Backward compatibility checks
            if (localStorage.getItem('nightMode') === 'true') {
                prefs.theme = 'dark';
            }
            if (localStorage.getItem('showOriginalText') === 'true') {
                prefs.showOriginal = true;
            }
            if (localStorage.getItem('lanovel_dialogue_focus') === 'true') {
                prefs.dialogueFocus = true;
            }
            const savedMobileNav = localStorage.getItem('mobileNavMode');
            if (savedMobileNav) {
                mobileNavMode = savedMobileNav;
                const radio = document.querySelector(`input[name="mobile-nav"][value="${savedMobileNav}"]`);
                if (radio) radio.checked = true;
            }
        } catch (e) {
            console.warn('Failed to load reader preferences:', e);
        }
        applyPreferences();
    }

    function savePreferences() {
        try {
            localStorage.setItem('lanovel_reader_prefs', JSON.stringify(prefs));
            localStorage.setItem('showOriginalText', prefs.showOriginal);
            localStorage.setItem('nightMode', prefs.theme === 'dark' || prefs.theme === 'oled');
            localStorage.setItem('lanovel_dialogue_focus', prefs.dialogueFocus ? 'true' : 'false');
        } catch (e) {
            console.warn('Failed to save reader preferences:', e);
        }
    }

    function applyPreferences() {
        // 1. Theme Class
        document.body.classList.remove('theme-paper', 'theme-white', 'theme-sepia', 'theme-dark', 'theme-oled', 'theme-amber', 'theme-steam', 'dark-mode');
        document.body.classList.add(`theme-${prefs.theme}`);
        if (prefs.theme === 'dark' || prefs.theme === 'oled' || prefs.theme === 'amber') {
            document.body.classList.add('dark-mode');
        }

        // Active Theme Chip
        document.querySelectorAll('.theme-chip').forEach(chip => {
            chip.classList.toggle('active', chip.dataset.theme === prefs.theme);
        });

        // 2. Font Family
        let fontValue = "var(--font-batang)";
        if (prefs.font === 'myeongjo') fontValue = "var(--font-myeongjo)";
        else if (prefs.font === 'pretendard') fontValue = "var(--font-pretendard)";
        else if (prefs.font === 'sans') fontValue = "var(--font-sans)";
        document.documentElement.style.setProperty('--reader-font', fontValue);

        document.querySelectorAll('.font-selector .segment-btn').forEach(btn => {
            btn.classList.toggle('active', btn.dataset.font === prefs.font);
        });

        // 3. Font Size
        document.documentElement.style.setProperty('--reader-font-size', `${prefs.fontSize}px`);
        if (fontSizeSlider) fontSizeSlider.value = prefs.fontSize;
        if (fontSizeVal) fontSizeVal.textContent = `${prefs.fontSize}px`;

        // 4. Line Height
        document.documentElement.style.setProperty('--reader-line-height', prefs.lineHeight);
        document.querySelectorAll('.line-height-selector .segment-btn').forEach(btn => {
            btn.classList.toggle('active', parseFloat(btn.dataset.lh) === prefs.lineHeight);
        });

        // 5. Container Max Width
        document.documentElement.style.setProperty('--viewer-max-width', `${prefs.width}px`);
        document.querySelectorAll('.width-selector .segment-btn').forEach(btn => {
            btn.classList.toggle('active', parseInt(btn.dataset.width, 10) === prefs.width);
        });

        // 6. Reading Mode
        document.body.classList.toggle('scroll-mode', prefs.mode === 'scroll');
        document.querySelectorAll('.view-mode-selector .segment-btn').forEach(btn => {
            btn.classList.toggle('active', btn.dataset.mode === prefs.mode);
        });

        // 7. Original Text Toggle
        if (toggleOriginalSwitch) toggleOriginalSwitch.checked = prefs.showOriginal;
        if (viewOriginalBtn) viewOriginalBtn.classList.toggle('active', prefs.showOriginal);

        // 8. Dialogue Focus Mode
        if (contentArea) contentArea.classList.toggle('dialogue-focus-mode', Boolean(prefs.dialogueFocus));
        if (dialogueFocusBtn) dialogueFocusBtn.classList.toggle('active', Boolean(prefs.dialogueFocus));
        if (toggleDialogueFocusSwitch) toggleDialogueFocusSwitch.checked = Boolean(prefs.dialogueFocus);

        // 8-1. Status HUD Mode
        if (toggleStatusHudSwitch) toggleStatusHudSwitch.checked = Boolean(prefs.statusHud);
        const disabledBooks = Array.isArray(prefs.disabledHudBooks) ? prefs.disabledHudBooks : [];
        const isBookHudDisabled = Boolean(bookName && disabledBooks.includes(bookName));
        if (toggleBookStatusHudDisableSwitch) {
            toggleBookStatusHudDisableSwitch.checked = isBookHudDisabled;
            toggleBookStatusHudDisableSwitch.disabled = !prefs.statusHud;
        }
        if (bookStatusHudSection) {
            bookStatusHudSection.style.display = bookName ? '' : 'none';
            bookStatusHudSection.style.opacity = prefs.statusHud ? '1' : '0.55';
        }

        updateHeaderIcons();
    }

    function toggleDialogueFocus() {
        prefs.dialogueFocus = !prefs.dialogueFocus;
        if (contentArea) contentArea.classList.toggle('dialogue-focus-mode', Boolean(prefs.dialogueFocus));
        if (dialogueFocusBtn) dialogueFocusBtn.classList.toggle('active', Boolean(prefs.dialogueFocus));
        if (toggleDialogueFocusSwitch) toggleDialogueFocusSwitch.checked = Boolean(prefs.dialogueFocus);
        savePreferences();
        showToast(prefs.dialogueFocus ? '대사 집중 모드 활성화 (캐릭터 대사 부각)' : '일반 독서 모드 복원');
        if (window.SteampunkSound) window.SteampunkSound.playSwitch();
    }

    function updateHeaderIcons() {
        const isDark = prefs.theme === 'dark' || prefs.theme === 'oled' || prefs.theme === 'amber';
        if (nightModeBtn) {
            nightModeBtn.innerHTML = `<span class="material-icons">${isDark ? 'light_mode' : 'dark_mode'}</span>`;
            nightModeBtn.classList.toggle('active', isDark);
        }
        if (focusModeBtn) {
            const isFocus = viewerContainer.classList.contains('focus-mode');
            focusModeBtn.innerHTML = `<span class="material-icons">${isFocus ? 'fullscreen_exit' : 'fullscreen'}</span>`;
            focusModeBtn.classList.toggle('active', isFocus);
        }
    }

    // --- Book Loading & Pagination ---
    async function loadBook() {
        if (!bookName) {
            contentArea.innerHTML = `
                <div style="text-align: center; padding: 40px;">
                    <span class="material-icons" style="font-size: 40px; color: var(--text-muted);">help_outline</span>
                    <p style="margin-top: 10px; font-weight: 600;">책 이름이 지정되지 않았습니다.</p>
                </div>
            `;
            bookTitleElement.textContent = '책을 찾을 수 없음';
            return;
        }

        bookTitleElement.textContent = bookName;

        try {
            // 1. Fetch user activity history
            const activityRes = await fetch(`/api/books/${encodeURIComponent(bookName)}/activity`);
            const activityData = activityRes.ok ? await activityRes.json() : {};

            // 2. Fetch chapter titles and metadata (including review completed status)
            const [chaptersRes, urlsRes] = await Promise.all([
                fetch(`/api/books/${encodeURIComponent(bookName)}/chapters?_t=${Date.now()}`, { cache: 'no-store' }),
                fetch(`/api/books/${encodeURIComponent(bookName)}/urls?_t=${Date.now()}`, { cache: 'no-store' })
            ]);
            if (!chaptersRes.ok) throw new Error(`챕터 목록 로딩 실패: ${chaptersRes.status}`);
            chapterTitles = await chaptersRes.json();
            chapterUrlsMeta = urlsRes.ok ? await urlsRes.json() : [];

            if (chapterTitles.length === 0) {
                contentArea.innerHTML = '<p style="text-align: center; padding: 40px;">표시할 챕터가 없습니다.</p>';
                return;
            }

            renderTocList();
            void fetchBookHealthAsync(bookName);

            // 3. Determine start chapter index and PID
            let startChapterIndex = 0;
            let startPid = null;

            if (paramTitle) {
                const foundParamIndex = chapterTitles.findIndex(t => t === paramTitle);
                if (foundParamIndex !== -1) {
                    startChapterIndex = foundParamIndex;
                    if (activityData.last_read_chapter_title === paramTitle && activityData.last_read_pid) {
                        startPid = activityData.last_read_pid;
                    }
                }
            } else if (activityData.last_read_chapter_title) {
                const foundActIndex = chapterTitles.findIndex(t => t === activityData.last_read_chapter_title);
                if (foundActIndex !== -1) {
                    startChapterIndex = foundActIndex;
                    startPid = activityData.last_read_pid;
                }
            } else if (activityData.last_read_pid) {
                startPid = activityData.last_read_pid;
            }

            await loadChapter(startChapterIndex, 'first', startPid);

        } catch (error) {
            console.error('Error loading book:', error);
            contentArea.innerHTML = `<p style="color: red; text-align: center; padding: 40px;">책을 불러오지 못했습니다: ${escapeHtml(error.message)}</p>`;
        }
    }

    // --- Nixie Tube Vacuum Display Renderer ---
    function createNixieTubeHtml(digit) {
        return `
            <div class="nixie-tube">
                <div class="nixie-glass-reflection"></div>
                <div class="nixie-mesh-grid"></div>
                <span class="nixie-digit-ghost">8</span>
                <span class="nixie-digit-glow">${escapeHtml(String(digit))}</span>
                <div class="nixie-socket-collar"></div>
            </div>
        `;
    }

    function renderNixiePageIndicator(current, total) {
        if (!total || total === 0) {
            return `
                <div class="nixie-tube-bank">
                    <div class="nixie-tube-group">${createNixieTubeHtml('0')}${createNixieTubeHtml('0')}</div>
                    <span class="nixie-colon-slash">/</span>
                    <div class="nixie-tube-group">${createNixieTubeHtml('0')}${createNixieTubeHtml('0')}</div>
                </div>
            `;
        }
        const curDigits = String(current).padStart(2, '0').split('');
        const totDigits = String(total).padStart(2, '0').split('');

        return `
            <div class="nixie-tube-bank">
                <div class="nixie-tube-group">
                    ${curDigits.map(d => createNixieTubeHtml(d)).join('')}
                </div>
                <span class="nixie-colon-slash">/</span>
                <div class="nixie-tube-group">
                    ${totDigits.map(d => createNixieTubeHtml(d)).join('')}
                </div>
            </div>
        `;
    }

    function updateHeaderNixie(chapterNum) {
        const dStr = String(chapterNum).padStart(3, '0');
        const el1 = document.getElementById('nixie-ch-d1');
        const el2 = document.getElementById('nixie-ch-d2');
        const el3 = document.getElementById('nixie-ch-d3');
        if (el1) el1.textContent = dStr[0];
        if (el2) el2.textContent = dStr[1];
        if (el3) el3.textContent = dStr[2];
    }

    async function loadChapter(chapterIndex, pagePosition = 'first', startPid = null) {
        if (chapterIndex < 0 || chapterIndex >= chapterTitles.length) return;

        currentChapterIndex = chapterIndex;
        const chapterTitle = chapterTitles[currentChapterIndex];

        chapterTitleElement.textContent = chapterTitle || `제 ${currentChapterIndex + 1}화`;
        updateHeaderNixie(currentChapterIndex + 1);
        if (tocCurrentIndexLabel) {
            tocCurrentIndexLabel.textContent = `${currentChapterIndex + 1} / ${chapterTitles.length} 화`;
        }

        contentArea.innerHTML = `
            <div style="text-align: center; padding: 60px 20px; color: var(--text-muted);">
                <span class="material-icons" style="font-size: 32px; animation: spin 1s linear infinite;">sync</span>
                <p style="margin-top: 12px; font-size: 15px;">'${escapeHtml(chapterTitle)}' 불러오는 중...</p>
            </div>
        `;

        updateActiveTocItem();

        try {
            const contentRes = await fetch(`/api/books/${encodeURIComponent(bookName)}/chapter?title=${encodeURIComponent(chapterTitle)}&_t=${Date.now()}`, { cache: 'no-store' });
            if (!contentRes.ok) throw new Error(`챕터 내용을 불러오지 못했습니다: ${contentRes.status}`);

            currentChapterItems = await contentRes.json();
            if (currentChapterItems.length === 0) {
                currentChapterIllustrations = [];
                currentChapterFlowItems = [];
                isCurrentChapterReviewed = false;
                updateReviewBadgeUI();
                contentArea.innerHTML = '<p style="text-align: center; padding: 40px;">이 챕터에 번역된 내용이 없습니다.</p>';
                return;
            }

            // 회차 본문 삽화 로드 (오프라인 PWA 캐시 호환을 위해 동적 _t 생략)
            const chapterUrl = currentChapterItems[0]?.url || '';
            try {
                const illuParams = new URLSearchParams({ book_name: bookName });
                if (chapterUrl) illuParams.set('chapter_url', chapterUrl);
                if (chapterTitle) illuParams.set('chapter_title', chapterTitle);
                const illuRes = await fetch(`/api/illustrations?${illuParams.toString()}`, { cache: 'no-cache' });
                currentChapterIllustrations = illuRes.ok ? await illuRes.json() : [];
            } catch (_) {
                currentChapterIllustrations = [];
            }
            const expectedIdx = currentChapterIndex;
            currentChapterDiffMap = new Map();
            rawViewBlockKeys = new Set();
            diffOpenBlockKeys = new Set();
            collapsedBlockKeys = new Set();
            currentChapterFlowItems = buildChapterFlowItems(currentChapterItems, currentChapterIllustrations);

            // 검수완료 상태 주입 및 헤더 뱃지 갱신
            isCurrentChapterReviewed = Boolean(currentChapterItems[0]?.is_reviewed);
            updateReviewBadgeUI();

            if (prefs.mode === 'scroll') {
                renderScrollMode(startPid);
            } else {
                await paginate();

                let pageIndexToShow = 0;
                if (startPid) {
                    const foundPage = pages.findIndex(page => page.some(item => itemMatchesPid(item, startPid)));
                    if (foundPage !== -1) pageIndexToShow = foundPage;
                } else if (pagePosition === 'last') {
                    pageIndexToShow = pages.length - 1;
                }

                renderPage(pageIndexToShow, true);
            }

            if (currentChapterFlowItems.some(it => it._isStatusBlock)) {
                fetchChapterStatusDiffs(chapterUrl, chapterTitle, expectedIdx);
            }

            updateProgress();

        } catch (error) {
            console.error(`Error loading chapter '${chapterTitle}':`, error);
            isCurrentChapterReviewed = false;
            updateReviewBadgeUI();
            contentArea.innerHTML = `<p style="color: red; text-align: center; padding: 40px;">챕터 로딩 실패: ${escapeHtml(error.message)}</p>`;
        }
    }

    // --- Review Status (검수완료) UI & Toggle Management ---
    function updateReviewBadgeUI() {
        if (!viewerReviewToggleBtn) return;
        viewerReviewToggleBtn.style.display = 'inline-flex';
        const iconEl = viewerReviewToggleBtn.querySelector('.review-badge-icon');
        const textEl = viewerReviewToggleBtn.querySelector('.review-badge-text');

        if (isCurrentChapterReviewed) {
            viewerReviewToggleBtn.className = 'viewer-review-badge is-reviewed';
            viewerReviewToggleBtn.title = '검수 완료 (클릭하여 잠금 해제)';
            if (iconEl) iconEl.textContent = 'check_circle';
            if (textEl) textEl.textContent = '검수완료';
        } else {
            viewerReviewToggleBtn.className = 'viewer-review-badge is-pending';
            viewerReviewToggleBtn.title = '검수 대기 (클릭하여 검수 완료 지정 및 잠금)';
            if (iconEl) iconEl.textContent = 'radio_button_unchecked';
            if (textEl) textEl.textContent = '검수대기';
        }
    }

    if (viewerReviewToggleBtn) {
        viewerReviewToggleBtn.addEventListener('click', async () => {
            const currentUrl = currentChapterItems[0]?.url || '';
            if (!currentUrl) {
                showToast('회차 정보를 찾을 수 없습니다.');
                return;
            }

            const willLock = !isCurrentChapterReviewed;
            const confirmMsg = willLock
                ? '이 회차를 [검수완료] 처리하시겠습니까?\n검수완료 시 원문 및 번역문 수정이 잠금 처리됩니다.'
                : '이 회차의 [검수완료]를 해제하시겠습니까?\n해제하면 다시 번역문 수정이 가능해집니다.';

            if (!confirm(confirmMsg)) return;

            try {
                const resp = await fetch('/api/chapters/review', {
                    method: 'PUT',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        url: currentUrl,
                        is_reviewed: willLock,
                        folder_name: bookName || ''
                    })
                });
                if (!resp.ok) throw new Error('회차 검수 상태 변경 실패');
                const data = await resp.json();

                isCurrentChapterReviewed = willLock;
                for (const item of currentChapterItems) {
                    item.is_reviewed = willLock;
                }
                updateReviewBadgeUI();

                // 챕터 메타 목록 동기화
                const cleanCurrent = currentUrl.replace(/\/+$/, '');
                const metaItem = chapterUrlsMeta.find(m => m.url === currentUrl || (m.url && m.url.replace(/\/+$/, '') === cleanCurrent));
                if (metaItem) metaItem.is_reviewed = willLock;
                renderTocList();

                // 뷰어 본문 재렌더링하여 편집 버튼 토글 반영
                if (prefs.mode === 'scroll') {
                    renderScrollMode();
                } else {
                    renderPage(currentPageInChapter, false);
                }

                if (data.book_promoted) {
                    showToast('🎉 모든 회차가 검수 완료되어 소설 전체가 검수완료 상태로 자동 승격되었습니다!', 4000);
                } else {
                    showToast(willLock ? '🔒 회차가 검수완료 처리되었습니다 (수정 잠금).' : '🔓 회차 검수완료가 해제되었습니다 (수정 가능).');
                }
            } catch (err) {
                console.error('Review toggle error:', err);
                alert(`검수 상태 변경 오류: ${err.message}`);
            }
        });
    }

    function itemMatchesPid(item, targetPid) {
        if (!item || !targetPid) return false;
        if (item.pid === targetPid) return true;
        if (item._isStatusBlock && Array.isArray(item.pids)) {
            return item.pids.includes(targetPid);
        }
        return false;
    }

    // --- Chapter Flow Assembly (Sentences + Inline Illustrations + Status HUD Blocks) ---
    function buildChapterFlowItems(sentences, illustrations) {
        const flow = [];
        const list = Array.isArray(illustrations) ? illustrations : [];
        const topList = [];
        const byPid = new Map();
        const endList = [];

        const existingPids = new Set(
            sentences.map(s => (s.pid || '').trim().toUpperCase()).filter(Boolean)
        );

        for (const illu of list) {
            const rawPid = (illu.after_pid || 'END').trim();
            const upperPid = rawPid.toUpperCase();
            if (upperPid === 'TOP') {
                topList.push({ ...illu, _isIllustration: true, pid: null });
            } else if (upperPid === 'END' || !existingPids.has(upperPid)) {
                endList.push({ ...illu, _isIllustration: true, pid: null });
            } else {
                if (!byPid.has(upperPid)) byPid.set(upperPid, []);
                byPid.get(upperPid).push({ ...illu, _isIllustration: true, pid: null });
            }
        }

        const blocks = isStatusHudActiveForBook() ? detectStatusBlocks(sentences) : [];
        const blockByStartIdx = new Map();
        for (const blk of blocks) {
            blockByStartIdx.set(blk.start_idx, blk);
        }

        flow.push(...topList);
        let idx = 0;
        while (idx < sentences.length) {
            const blk = blockByStartIdx.get(idx);
            if (blk) {
                const blockKey = blk.start_pid || `blk_${blk.block_index}`;
                flow.push({
                    _isStatusBlock: true,
                    _isIllustration: false,
                    _blockKey: blockKey,
                    block: blk,
                    pid: blk.start_pid || sentences[idx]?.pid || null,
                    pids: blk.pids || [],
                });
                for (let j = blk.start_idx; j <= blk.end_idx; j++) {
                    const key = (sentences[j]?.pid || '').trim().toUpperCase();
                    if (key && byPid.has(key)) {
                        flow.push(...byPid.get(key));
                    }
                }
                idx = blk.end_idx + 1;
                continue;
            }

            const sent = sentences[idx];
            flow.push({ ...sent, _isIllustration: false });
            const key = (sent.pid || '').trim().toUpperCase();
            if (key && byPid.has(key)) {
                flow.push(...byPid.get(key));
            }
            idx += 1;
        }
        flow.push(...endList);
        return flow;
    }

    async function fetchChapterStatusDiffs(chapterUrl, chapterTitle, expectedChapIdx) {
        if (!bookName) return;
        try {
            const params = new URLSearchParams({ chapter_only: 'true' });
            if (chapterUrl) params.set('up_to_url', chapterUrl);
            if (chapterTitle) params.set('up_to_title', chapterTitle);
            const res = await fetch(`/api/books/${encodeURIComponent(bookName)}/status-snapshots?${params.toString()}`, { cache: 'no-store' });
            if (!res.ok || expectedChapIdx !== currentChapterIndex) return;
            const data = await res.json();
            if (expectedChapIdx !== currentChapterIndex) return;

            const nextMap = new Map();
            for (const b of data.blocks || []) {
                const key = String(b.start_pid || `blk_${b.block_index}`);
                if (b.diff) nextMap.set(key, b.diff);
            }
            currentChapterDiffMap = nextMap;
            patchVisibleStatusDiffBadges();
        } catch (_) {
            // 오프라인/네트워크 오류 시 조용히 스킵 (로컬 HUD 렌더링 유지)
        }
    }

    function patchVisibleStatusDiffBadges() {
        contentArea.querySelectorAll('.status-hud-card').forEach(card => {
            const key = card.dataset.blockKey || '';
            const diff = currentChapterDiffMap.get(key);
            if (!diff || !diff.has_changes) return;

            const summary = card.querySelector('.status-hud-summary');
            if (summary && !summary.querySelector('.status-hud-diff-pill')) {
                const pill = document.createElement('span');
                pill.className = 'status-hud-diff-pill';
                pill.textContent = 'Δ 변화 있음';
                summary.appendChild(pill);
            }

            const footer = card.querySelector('.status-hud-footer');
            if (footer && !footer.querySelector('[data-hud-action="toggle-diff"]')) {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'status-hud-action-btn';
                btn.dataset.hudAction = 'toggle-diff';
                btn.dataset.blockKey = key;
                btn.setAttribute('aria-expanded', diffOpenBlockKeys.has(key) ? 'true' : 'false');
                btn.textContent = diffOpenBlockKeys.has(key) ? 'Δ 변화 닫기' : 'Δ 변화 보기';
                footer.prepend(btn);
            }
        });
    }

    function openIllustrationLightbox(imgUrl, caption) {
        if (!illuLightbox || !illuLightboxImg) return;
        illuLightboxImg.src = imgUrl;
        if (illuLightboxCaption) {
            illuLightboxCaption.textContent = caption || '';
            illuLightboxCaption.style.display = caption ? 'block' : 'none';
        }
        illuLightbox.style.display = 'flex';
    }

    function closeIllustrationLightbox() {
        if (!illuLightbox) return;
        illuLightbox.style.display = 'none';
        if (illuLightboxImg) illuLightboxImg.src = '';
    }

    // --- Continuous Scroll Mode Rendering ---
    function renderScrollMode(targetPid = null) {
        contentArea.innerHTML = currentChapterFlowItems.map(createFlowItemHtml).join('');
        const lenDigits = String(currentChapterItems.length).padStart(3, '0').split('');
        pageIndicator.innerHTML = `
            <div class="nixie-tube-bank scroll-indicator">
                <span class="nixie-mode-badge">SCRL</span>
                <div class="nixie-tube-group">
                    ${lenDigits.map(d => createNixieTubeHtml(d)).join('')}
                </div>
                <span class="nixie-mode-badge">PARAS</span>
            </div>
        `;
        contentArea.style.opacity = '1';
        
        if (targetPid) {
            requestAnimationFrame(() => {
                const targetEl = contentArea.querySelector(`[data-pid="${targetPid}"]`);
                if (targetEl) {
                    targetEl.scrollIntoView({ behavior: 'instant', block: 'start' });
                } else {
                    window.scrollTo({ top: 0, behavior: 'instant' });
                }
            });
        } else {
            window.scrollTo({ top: 0, behavior: 'instant' });
        }
        saveLastReadPosition();
    }

    // --- Paged Mode Pagination ---
    async function paginate() {
        return new Promise(resolve => {
            if (contentArea.offsetHeight === 0) {
                setTimeout(() => paginate().then(resolve), 100);
                return;
            }

            pages = [];
            let currentPageItems = [];
            const maxPageHeight = contentArea.clientHeight;

            const measurer = document.createElement('div');
            measurer.style.position = 'absolute';
            measurer.style.visibility = 'hidden';
            measurer.style.width = contentArea.clientWidth + 'px';
            measurer.style.padding = getComputedStyle(contentArea).padding;
            measurer.style.lineHeight = getComputedStyle(contentArea).lineHeight;
            measurer.style.fontSize = getComputedStyle(contentArea).fontSize;
            measurer.style.fontFamily = getComputedStyle(contentArea).fontFamily;
            document.body.appendChild(measurer);

            for (const item of currentChapterFlowItems) {
                const itemHtml = createFlowItemHtml(item);
                measurer.innerHTML += itemHtml;

                if (measurer.scrollHeight > maxPageHeight) {
                    if (currentPageItems.length > 0) {
                        pages.push(currentPageItems);
                    } else {
                        pages.push([item]);
                        measurer.innerHTML = '';
                        continue;
                    }
                    currentPageItems = [item];
                    measurer.innerHTML = createFlowItemHtml(item);
                } else {
                    currentPageItems.push(item);
                }
            }

            if (currentPageItems.length > 0) {
                pages.push(currentPageItems);
            }

            document.body.removeChild(measurer);
            resolve();
        });
    }

    function renderPage(pageIndex, isInitialLoad = false) {
        if (pageIndex < 0 || pageIndex >= pages.length) return;

        const navArrowLeft = document.getElementById('nav-arrow-left');
        const navArrowRight = document.getElementById('nav-arrow-right');
        if (navArrowLeft) navArrowLeft.style.opacity = '0';
        if (navArrowRight) navArrowRight.style.opacity = '0';

        const updateContent = () => {
            currentPageInChapter = pageIndex;
            const pageItems = pages[currentPageInChapter];
            if (!pageItems) return;

            contentArea.innerHTML = pageItems.map(createFlowItemHtml).join('');
            pageIndicator.innerHTML = renderNixiePageIndicator(currentPageInChapter + 1, pages.length);
            contentArea.style.opacity = '1';

            updateProgress();
            saveLastReadPosition();
        };

        if (isInitialLoad) {
            updateContent();
        } else {
            contentArea.style.opacity = '0';
            setTimeout(updateContent, 180);
        }
    }

    function isDialogueText(text, original) {
        if (!text) return false;
        const t = text.trim();
        if (/^[「『"']/.test(t)) return true;
        if (original && /^[「『]/.test(original.trim())) return true;
        if ((t.includes('「') && t.includes('」')) || (t.includes('『') && t.includes('』'))) return true;
        return false;
    }

    function formatDialogueText(text) {
        let html = renderNovelRubyHtml(text);
        html = html.replace(/([「『])|([」』])/g, (m, openQ, closeQ) => {
            if (openQ) return `<span class="dialogue-quote-mark">${openQ}</span>`;
            if (closeQ) return `<span class="dialogue-quote-mark">${closeQ}</span>`;
            return m;
        });
        return html;
    }

    function createFlowItemHtml(item) {
        if (item && item._isIllustration) {
            const w = item.width || 896;
            const h = item.height || 1152;
            const aspectStyle = `width: min(100%, ${w}px); aspect-ratio: ${w} / ${h}; max-height: 58vh; height: auto;`;
            const captionHtml = item.caption
                ? `<figcaption class="novel-illustration-caption">${escapeHtml(item.caption)}</figcaption>`
                : '';
            return `
                <figure class="novel-illustration-card" data-illu-id="${item.id}" data-img-url="${escapeHtml(item.image_url)}" data-caption="${escapeHtml(item.caption || '')}" title="클릭하여 크게 보기">
                    <img class="novel-illustration-img" src="${escapeHtml(item.image_url)}" alt="${escapeHtml(item.caption || '소설 삽화')}" style="${aspectStyle}" loading="lazy">
                    ${captionHtml}
                </figure>
            `;
        }
        if (item && item._isStatusBlock) {
            return createStatusBlockHtml(item);
        }
        return createItemHtml(item);
    }

    function renderDiffPanelHtml(diff) {
        if (!diff || !diff.has_changes) return '';
        const prevTitle = diff.prev_chapter_title ? `직전: ${escapeHtml(diff.prev_chapter_title)}` : '직전 스냅샷 대비';
        const rowsHtml = [];

        for (const e of diff.entries || []) {
            if (e.kind === 'numeric') {
                const sign = e.delta > 0 ? `+${e.delta}` : `${e.delta}`;
                const cls = e.direction === 'up' ? 'is-up' : 'is-down';
                rowsHtml.push(
                    `<span class="status-diff-chip ${cls}"><strong>${escapeHtml(e.key)}</strong> ${escapeHtml(e.prev)} → ${escapeHtml(e.curr)} <em>(${sign})</em></span>`
                );
            } else if (e.kind === 'rank') {
                const cls = e.direction === 'up' ? 'is-up' : 'is-down';
                const arrow = e.direction === 'up' ? '▲' : '▼';
                rowsHtml.push(
                    `<span class="status-diff-chip ${cls}"><strong>${escapeHtml(e.key)}</strong> ${escapeHtml(e.prev)} → ${escapeHtml(e.curr)} ${arrow}</span>`
                );
            } else if (e.kind === 'added') {
                rowsHtml.push(
                    `<span class="status-diff-chip is-up"><strong>+ ${escapeHtml(e.key)}</strong> ${escapeHtml(e.curr)}</span>`
                );
            } else {
                rowsHtml.push(
                    `<span class="status-diff-chip is-changed"><strong>${escapeHtml(e.key)}</strong> ${escapeHtml(e.prev)} → ${escapeHtml(e.curr)}</span>`
                );
            }
        }
        for (const it of diff.added_items || []) {
            rowsHtml.push(`<span class="status-diff-chip is-up">+ [${escapeHtml(it.category)}] ${escapeHtml(it.item)}</span>`);
        }
        for (const it of diff.removed_items || []) {
            rowsHtml.push(`<span class="status-diff-chip is-down">- [${escapeHtml(it.category)}] ${escapeHtml(it.item)}</span>`);
        }

        return `
            <div class="status-hud-diff-panel">
                <div class="status-hud-diff-meta">${prevTitle}</div>
                <div class="status-hud-diff-chips">${rowsHtml.join('')}</div>
            </div>
        `;
    }

    async function fetchBookHealthAsync(targetBook) {
        if (!targetBook) return;
        try {
            const res = await fetch(`/api/books/${encodeURIComponent(targetBook)}/health`, { cache: 'no-store' });
            if (!res.ok || targetBook !== bookName) return;
            const data = await res.json();
            if (targetBook !== bookName) return;
            const nextMap = new Map();
            for (const ch of data.chapters || []) {
                const key = String(ch.url || '').replace(/\/+$/, '');
                if (key) nextMap.set(key, ch);
                if (ch.title) nextMap.set(`title:${ch.title}`, ch);
            }
            chapterHealthMap = nextMap;
            patchTocHealthBars();
        } catch (_) {
            // 오프라인/오류 시 조용히 스킵
        }
    }

    function _lookupChapterHealth(meta, title) {
        if (!chapterHealthMap || chapterHealthMap.size === 0) return null;
        if (meta && meta.url) {
            const k = String(meta.url).replace(/\/+$/, '');
            if (chapterHealthMap.has(k)) return chapterHealthMap.get(k);
        }
        if (title && chapterHealthMap.has(`title:${title}`)) {
            return chapterHealthMap.get(`title:${title}`);
        }
        return null;
    }

    function patchTocHealthBars() {
        if (!tocList) return;
        tocList.querySelectorAll('.toc-item').forEach(el => {
            const idx = parseInt(el.dataset.index, 10);
            const title = chapterTitles[idx];
            const meta = chapterUrlsMeta[idx] || chapterUrlsMeta.find(m => m.title === title);
            const h = _lookupChapterHealth(meta, title);
            el.classList.remove('toc-health-good', 'toc-health-hdtrans', 'toc-health-warn', 'toc-health-bad');
            if (h && h.grade) {
                el.classList.add(`toc-health-${h.grade}`);
                el.title = `${title} · ${h.summary_tooltip || ''}`;
            }
        });
    }

    function createStatusRowHtml(row, block, isFirstHeader, chatSpeakerOrder) {
        const blockTitle = block.title;
        const kind = block.kind || 'status';
        const hasOriginal = Boolean(row.original);
        const display = (row.translated || '').trim() || (row.original || '').trim();
        const editBtnHtml = !isCurrentChapterReviewed
            ? `<button type="button" class="paragraph-edit-btn" title="단락 번역문 수정 (PC: 더블클릭 / 모바일: 길게 누르기)"><span class="material-icons" style="font-size: 16px;">edit</span></button>`
            : '';
        const origHtml = (prefs.showOriginal && hasOriginal)
            ? `<p class="original-text">${renderNovelRubyHtml(row.original)}</p>`
            : '';
        const drift = row.drift || { has_drift: false };
        const driftBadgeHtml = drift.has_drift
            ? `<span class="status-hud-drift-badge" title="원문 숫자(${escapeHtml((drift.original_numbers || []).join(', '))}) ≠ 번역 숫자(${escapeHtml((drift.translated_numbers || []).join(', '))})">⚠️ 수치 확인</span>`
            : '';

        let visualHtml = '';
        let extraRowClass = '';
        if (row.row_type === 'border') {
            return '';
        } else if (row.row_type === 'header') {
            if (isFirstHeader && display === blockTitle && !prefs.showOriginal && !drift.has_drift) {
                return '';
            }
            visualHtml = `<div class="status-hud-kv-view status-hud-subtitle">${renderNovelRubyHtml(display)}${driftBadgeHtml}</div>`;
        } else if (row.row_type === 'section') {
            const sec = row.section_name || display;
            if (kind === 'chat') {
                const spKey = String(row.speaker || sec).toLowerCase();
                const spIdx = chatSpeakerOrder && chatSpeakerOrder.has(spKey) ? chatSpeakerOrder.get(spKey) : 0;
                const alignClass = (block.chat_mode === 'dm' && spIdx % 2 === 1) ? ' is-chat-right' : ' is-chat-left';
                extraRowClass = ` status-hud-chat-speaker-row${alignClass}`;
                visualHtml = `<div class="status-hud-kv-view status-hud-chat-speaker-line"><span class="status-hud-chat-speaker">${renderNovelRubyHtml(sec)}</span>${driftBadgeHtml}</div>`;
            } else {
                visualHtml = `<div class="status-hud-kv-view status-hud-section-title">${renderNovelRubyHtml(sec)}${driftBadgeHtml}</div>`;
            }
        } else if (row.row_type === 'kv') {
            const pairsHtml = (row.pairs || []).map(p => {
                const kHtml = renderNovelRubyHtml(p.key || '');
                const vRaw = (p.value || '').trim();
                const vHtml = vRaw ? renderNovelRubyHtml(vRaw) : '<span class="status-hud-empty">—</span>';
                return `<div class="status-hud-kv-pair"><span class="status-hud-kv-key">${kHtml}</span><span class="status-hud-kv-val">${vHtml}</span></div>`;
            }).join('');
            visualHtml = `<div class="status-hud-kv-view status-hud-kv-grid">${pairsHtml}${driftBadgeHtml}</div>`;
        } else if (row.row_type === 'post_header') {
            const pno = row.post_no ? `<span class="status-hud-post-no">#${escapeHtml(row.post_no)}</span>` : '';
            const spk = row.speaker ? `<span class="status-hud-post-author">${renderNovelRubyHtml(row.speaker)}</span>` : renderNovelRubyHtml(display);
            visualHtml = `<div class="status-hud-kv-view status-hud-post-header">${pno}${spk}${driftBadgeHtml}</div>`;
        } else if (row.row_type === 'reply_anchor') {
            const rnum = row.reply_to ? `>>${escapeHtml(row.reply_to)}` : '';
            const bodyTxt = display.replace(/^(?:>>|＞＞|≫)\s*\d+(?:\s*[-~〜,]\s*\d+)*\s*/, '').trim();
            const anchorChip = rnum ? `<span class="status-hud-reply-chip">${rnum}</span>` : '';
            const bodySpan = bodyTxt ? `<span class="status-hud-reply-body">${renderNovelRubyHtml(bodyTxt)}</span>` : '';
            visualHtml = `<div class="status-hud-kv-view status-hud-reply-row">${anchorChip}${bodySpan}${driftBadgeHtml}</div>`;
        } else if (row.row_type === 'system') {
            const tsBadge = row.timestamp_label ? `<span class="status-hud-chat-time">${escapeHtml(row.timestamp_label)}</span>` : '';
            visualHtml = `<div class="status-hud-kv-view status-hud-system-pill"><span>${renderNovelRubyHtml(display)}</span>${tsBadge}${driftBadgeHtml}</div>`;
        } else if (row.row_type === 'message') {
            if (kind === 'chat') {
                const sp = row.speaker || '';
                const spKey = sp.toLowerCase();
                const spIdx = chatSpeakerOrder && chatSpeakerOrder.has(spKey) ? chatSpeakerOrder.get(spKey) : 0;
                const isRight = block.chat_mode === 'dm' && spIdx % 2 === 1;
                const tsBadge = row.timestamp_label ? `<span class="status-hud-chat-time">${escapeHtml(row.timestamp_label)}</span>` : '';
                if (block.chat_mode === 'dm') {
                    extraRowClass = isRight ? ' is-chat-right' : ' is-chat-left';
                    const bubbleTxt = display.replace(/\s*\d{1,2}:\d{2}\s*$/, '').trim();
                    visualHtml = `<div class="status-hud-kv-view status-hud-dm-wrap${isRight ? ' is-right' : ''}"><div class="status-hud-dm-bubble">${renderNovelRubyHtml(bubbleTxt || display)}</div>${tsBadge}${driftBadgeHtml}</div>`;
                } else {
                    const spBadge = sp ? `<span class="status-hud-stream-author">${renderNovelRubyHtml(sp)}</span>` : '';
                    visualHtml = `<div class="status-hud-kv-view status-hud-stream-line">${spBadge}<span class="status-hud-stream-msg">${renderNovelRubyHtml(display)}</span>${tsBadge}${driftBadgeHtml}</div>`;
                }
            } else {
                visualHtml = `<div class="status-hud-kv-view status-hud-thread-msg">${renderNovelRubyHtml(display)}${driftBadgeHtml}</div>`;
            }
        } else if (row.row_type === 'salutation') {
            visualHtml = `<div class="status-hud-kv-view status-hud-letter-salutation">${renderNovelRubyHtml(display)}${driftBadgeHtml}</div>`;
        } else if (row.row_type === 'body') {
            visualHtml = `<div class="status-hud-kv-view status-hud-letter-body">${renderNovelRubyHtml(display)}${driftBadgeHtml}</div>`;
        } else if (row.row_type === 'signature') {
            visualHtml = `<div class="status-hud-kv-view status-hud-letter-signature">${renderNovelRubyHtml(display)}${driftBadgeHtml}</div>`;
        } else {
            visualHtml = `<div class="status-hud-kv-view status-hud-cont-row"><span class="status-hud-skill-chip">${renderNovelRubyHtml(display)}</span>${driftBadgeHtml}</div>`;
        }

        return `
            <div class="translation-item status-hud-row status-hud-row-${escapeHtml(row.row_type)}${extraRowClass}" data-id="${row.id ?? ''}" data-pid="${escapeHtml(row.pid || '')}" data-original="${escapeHtml(row.original || '')}" data-raw-translated="${escapeHtml(row.translated || '')}">
                ${editBtnHtml}
                ${origHtml}
                ${visualHtml}
                <p class="translated-text status-hud-edit-target" hidden>${formatDialogueText(row.translated || '')}</p>
            </div>
        `;
    }

    function createStatusBlockHtml(item) {
        const block = item.block;
        const key = item._blockKey;
        const kind = block.kind || 'status';
        const chatMode = block.chat_mode || '';
        const badgeMap = {
            status: 'STATUS',
            appraisal: 'APPRAISAL',
            profile: 'PROFILE',
            quest: 'QUEST',
            thread: 'THREAD',
            chat: chatMode === 'dm' ? 'CHAT' : 'STREAM',
            letter: 'LETTER',
        };
        const badge = badgeMap[kind] || 'STATUS';
        const diff = currentChapterDiffMap.get(key);
        const isRaw = rawViewBlockKeys.has(key);
        const isDiffOpen = diffOpenBlockKeys.has(key);
        const isOpen = !collapsedBlockKeys.has(key);

        const chatSpeakerOrder = new Map();
        if (kind === 'chat') {
            for (const r of block.rows || []) {
                const sp = String(r.speaker || '').trim().toLowerCase();
                if (sp && !chatSpeakerOrder.has(sp)) {
                    chatSpeakerOrder.set(sp, chatSpeakerOrder.size);
                }
            }
        }

        const warnPill = block.drift_count > 0
            ? `<span class="status-hud-warn-pill" title="원문과 번역문 숫자가 다른 행이 있습니다">⚠️ 수치 ${block.drift_count}</span>`
            : '';
        const diffPill = diff && diff.has_changes
            ? `<span class="status-hud-diff-pill">Δ 변화 있음</span>`
            : '';

        let bodyHtml = '';
        if (isDiffOpen && diff && diff.has_changes) {
            bodyHtml += renderDiffPanelHtml(diff);
        }
        if (isRaw) {
            bodyHtml += (block.rows || []).map(r => {
                const matched = currentChapterItems.find(ci => (ci.id != null && ci.id === r.id) || (ci.pid && ci.pid === r.pid));
                return createItemHtml(matched || r);
            }).join('');
        } else {
            let sawFirstHeader = false;
            bodyHtml += (block.rows || []).map(r => {
                const firstHdr = r.row_type === 'header' && !sawFirstHeader;
                if (firstHdr) sawFirstHeader = true;
                return createStatusRowHtml(r, block, firstHdr, chatSpeakerOrder);
            }).join('');
        }

        const diffBtnHtml = diff && diff.has_changes
            ? `<button type="button" class="status-hud-action-btn" data-hud-action="toggle-diff" data-block-key="${escapeHtml(key)}" aria-expanded="${isDiffOpen ? 'true' : 'false'}">${isDiffOpen ? 'Δ 변화 닫기' : 'Δ 변화 보기'}</button>`
            : '';
        const rawBtnHtml = `<button type="button" class="status-hud-action-btn" data-hud-action="toggle-raw" data-block-key="${escapeHtml(key)}" aria-pressed="${isRaw ? 'true' : 'false'}">${isRaw ? 'HUD 보기' : '원문 보기'}</button>`;
        const chatModeClass = kind === 'chat' && chatMode ? ` status-hud-chat-${escapeHtml(chatMode)}` : '';

        return `
            <article class="status-hud-card status-hud-kind-${escapeHtml(kind)}${chatModeClass}" data-block-key="${escapeHtml(key)}" data-pid="${escapeHtml(item.pid || '')}">
                <details class="status-hud-details" data-block-key="${escapeHtml(key)}"${isOpen ? ' open' : ''}>
                    <summary class="status-hud-summary">
                        <span class="status-hud-badge">${badge}</span>
                        <span class="status-hud-title">${renderNovelRubyHtml(block.title)}</span>
                        ${warnPill}
                        ${diffPill}
                    </summary>
                    <div class="status-hud-body">${bodyHtml}</div>
                </details>
                <footer class="status-hud-footer">
                    ${diffBtnHtml}
                    ${rawBtnHtml}
                </footer>
            </article>
        `;
    }

    function createItemHtml(item) {
        const hasOriginal = Boolean(item.original);
        const isDialogue = isDialogueText(item.translated, item.original);
        const dialogueClass = isDialogue ? ' is-dialogue' : '';
        let itemHtml = `<div class="translation-item${dialogueClass}" data-id="${item.id}" data-pid="${item.pid}" data-original="${escapeHtml(item.original)}" data-raw-translated="${escapeHtml(item.translated)}">`;

        // Edit trigger button (PC hover) - 검수완료 시 수정 버튼 미노출
        if (!isCurrentChapterReviewed) {
            itemHtml += `<button class="paragraph-edit-btn" title="단락 번역문 수정 (PC: 더블클릭 / 모바일: 길게 누르기)"><span class="material-icons" style="font-size: 16px;">edit</span></button>`;
        }

        if (prefs.showOriginal && hasOriginal) {
            itemHtml += `<p class="original-text">${renderNovelRubyHtml(item.original)}</p>`;
        }
        itemHtml += `<p class="translated-text">${formatDialogueText(item.translated)}</p></div>`;
        return itemHtml;
    }

    function updateProgress() {
        if (!readingProgressBar) return;
        if (prefs.mode === 'scroll') {
            const scrollTop = window.scrollY || document.documentElement.scrollTop;
            const docHeight = document.documentElement.scrollHeight - window.innerHeight;
            const scrollPercent = docHeight > 0 ? (scrollTop / docHeight) * 100 : 0;
            readingProgressBar.style.width = `${Math.min(100, Math.max(0, scrollPercent))}%`;
        } else {
            if (pages.length > 0) {
                const pagePct = ((currentPageInChapter + 1) / pages.length) * 100;
                readingProgressBar.style.width = `${pagePct}%`;
            }
        }
    }

    window.addEventListener('scroll', () => {
        if (prefs.mode === 'scroll') {
            updateProgress();
            saveLastReadPosition();
        }
    });

    // --- Navigation ---
    function showPrevPage() {
        if (window.SteampunkSound) window.SteampunkSound.playLever();
        if (prefs.mode === 'scroll') {
            if (currentChapterIndex > 0) {
                loadChapter(currentChapterIndex - 1, 'first');
            } else {
                showToast('첫 번째 챕터입니다.');
            }
            return;
        }

        if (currentPageInChapter > 0) {
            renderPage(currentPageInChapter - 1);
        } else if (currentChapterIndex > 0) {
            loadChapter(currentChapterIndex - 1, 'last');
        } else {
            showToast('책의 첫 페이지입니다.');
        }
    }

    function showNextPage() {
        if (window.SteampunkSound) window.SteampunkSound.playLever();
        if (prefs.mode === 'scroll') {
            if (currentChapterIndex < chapterTitles.length - 1) {
                loadChapter(currentChapterIndex + 1, 'first');
            } else {
                showToast('마지막 챕터입니다.');
            }
            return;
        }

        if (currentPageInChapter < pages.length - 1) {
            renderPage(currentPageInChapter + 1);
        } else if (currentChapterIndex < chapterTitles.length - 1) {
            loadChapter(currentChapterIndex + 1, 'first');
        } else {
            showToast('책의 마지막 페이지입니다.');
        }
    }

    // --- Last Read Position Persistence ---
    function saveLastReadPosition() {
        clearTimeout(saveTimeout);
        saveTimeout = setTimeout(() => commitPosition(false), 1200);
    }

    window.addEventListener('pagehide', () => commitPosition(true));

    function commitPosition(useKeepalive) {
        if (!bookName) return;

        let firstPid = null;
        if (prefs.mode === 'scroll') {
            const items = contentArea.querySelectorAll('.translation-item');
            for (const item of items) {
                const rect = item.getBoundingClientRect();
                if (rect.bottom >= 80) { // 80px 헤더 여백 고려 상단에 걸친 첫 단락
                    firstPid = item.dataset.pid || null;
                    break;
                }
            }
            if (!firstPid && currentChapterItems.length > 0) {
                firstPid = currentChapterItems[0]?.pid || null;
            }
        } else {
            const firstSentence = pages[currentPageInChapter]?.find(it => !it._isIllustration && it.pid);
            firstPid = firstSentence?.pid || pages[currentPageInChapter]?.[0]?.pid || null;
        }

        const payload = {
            last_read_chapter_title: chapterTitles[currentChapterIndex] || null,
            last_read_pid: firstPid,
            last_read_timestamp: Math.floor(Date.now() / 1000)
        };

        fetch(`/api/books/${encodeURIComponent(bookName)}/activity`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
            keepalive: useKeepalive
        }).catch(error => console.warn('Failed to save last read position:', error));
    }

    // --- TOC Sidebar Management ---
    function renderTocList(filterQuery = '') {
        tocList.innerHTML = '';
        const q = filterQuery.toLowerCase().trim();

        chapterTitles.forEach((title, index) => {
            if (q && !title.toLowerCase().includes(q)) return;

            const meta = chapterUrlsMeta[index] || chapterUrlsMeta.find(m => m.title === title);
            const isChapReviewed = meta ? Boolean(meta.is_reviewed) : false;
            const illuCnt = meta ? (meta.illustration_count || 0) : 0;
            const health = _lookupChapterHealth(meta, title);
            const healthCls = health && health.grade ? ` toc-health-${health.grade}` : '';

            const div = document.createElement('div');
            div.className = `toc-item${healthCls} ${index === currentChapterIndex ? 'active' : ''}`;
            div.dataset.index = index;
            div.innerHTML = `
                <span class="toc-item-text">${index + 1}. ${escapeHtml(title || '(제목 없음)')}</span>
                ${illuCnt > 0 ? `<span class="toc-item-illu-pill font-typewriter" title="등록된 본문 삽화 ${illuCnt}장">🖼️ ${illuCnt}</span>` : ''}
                ${isChapReviewed ? '<span class="toc-item-review-pill font-typewriter" title="검수 완료된 회차">✅ 검수완료</span>' : ''}
            `;
            div.title = health && health.summary_tooltip ? `${title} · ${health.summary_tooltip}` : title;

            div.addEventListener('click', () => {
                loadChapter(index, 'first');
                closeSidebar();
            });
            tocList.appendChild(div);
        });

        updateActiveTocItem();
    }

    function updateActiveTocItem() {
        document.querySelectorAll('.toc-item').forEach(el => {
            const isCurr = parseInt(el.dataset.index, 10) === currentChapterIndex;
            el.classList.toggle('active', isCurr);
            if (isCurr && sidebar.classList.contains('open')) {
                el.scrollIntoView({ block: 'center', behavior: 'smooth' });
            }
        });
    }

    if (tocSearchInput) {
        tocSearchInput.addEventListener('input', (e) => {
            renderTocList(e.target.value);
        });
    }

    if (tocJumpBtn && tocJumpInput) {
        const executeJump = () => {
            const num = parseInt(tocJumpInput.value, 10);
            if (!isNaN(num) && num >= 1 && num <= chapterTitles.length) {
                loadChapter(num - 1, 'first');
                closeSidebar();
                tocJumpInput.value = '';
            } else {
                showToast(`1부터 ${chapterTitles.length} 사이의 회차 번호를 입력하세요.`);
            }
        };
        tocJumpBtn.addEventListener('click', executeJump);
        tocJumpInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') executeJump();
        });
    }

    if (tocPrevChapterBtn) {
        tocPrevChapterBtn.addEventListener('click', () => {
            if (currentChapterIndex > 0) {
                loadChapter(currentChapterIndex - 1, 'first');
            } else {
                showToast('첫 번째 챕터입니다.');
            }
        });
    }

    if (tocNextChapterBtn) {
        tocNextChapterBtn.addEventListener('click', () => {
            if (currentChapterIndex < chapterTitles.length - 1) {
                loadChapter(currentChapterIndex + 1, 'first');
            } else {
                showToast('마지막 챕터입니다.');
            }
        });
    }

    // --- Sidebar & Drawer Open/Close ---
    function openSidebar() {
        closeSettingsDrawer();
        closeDictDrawer();
        sidebar.classList.add('open');
        overlay.classList.add('visible');
        if (tocSearchInput) {
            tocSearchInput.value = '';
            renderTocList();
        }
        setTimeout(() => updateActiveTocItem(), 100);
    }

    function closeSidebar() {
        sidebar.classList.remove('open');
        if (!settingsDrawer.classList.contains('open') && !(dictSidebar && dictSidebar.classList.contains('open')) && !shortcutModal.style.display.includes('flex')) {
            overlay.classList.remove('visible');
        }
    }

    function openSettingsDrawer() {
        closeSidebar();
        closeDictDrawer();
        settingsDrawer.classList.add('open');
        overlay.classList.add('visible');
    }

    function closeSettingsDrawer() {
        settingsDrawer.classList.remove('open');
        if (!sidebar.classList.contains('open') && !(dictSidebar && dictSidebar.classList.contains('open')) && !shortcutModal.style.display.includes('flex')) {
            overlay.classList.remove('visible');
        }
    }

    function toggleFocusMode() {
        const isFocus = viewerContainer.classList.toggle('focus-mode');
        updateHeaderIcons();
        if (isFocus) {
            showToast('집중 모드 활성화 (F 키로 해제)');
        } else {
            showToast('집중 모드 해제');
        }
    }

    function openShortcutModal() {
        shortcutModal.style.display = 'flex';
        overlay.classList.add('visible');
    }

    function closeShortcutModal() {
        shortcutModal.style.display = 'none';
        if (!sidebar.classList.contains('open') && !settingsDrawer.classList.contains('open') && !(dictSidebar && dictSidebar.classList.contains('open'))) {
            overlay.classList.remove('visible');
        }
    }

    // --- Dictionary & Corpus Study Drawer ---
    function openDictDrawer(initialKeyword = '') {
        closeSidebar();
        closeSettingsDrawer();
        closeShortcutModal();
        hideSelectionPill();

        if (dictSidebar) dictSidebar.classList.add('open');
        overlay.classList.add('visible');

        const kw = (initialKeyword || '').trim();
        if (kw) {
            if (dictSearchInput) {
                dictSearchInput.value = kw;
                if (dictClearBtn) dictClearBtn.style.display = 'block';
            }
            executeDictSearch(kw);
        } else {
            setTimeout(() => {
                if (dictSearchInput) dictSearchInput.focus();
            }, 150);
        }
    }

    function closeDictDrawer() {
        if (dictSidebar) dictSidebar.classList.remove('open');
        if (!sidebar.classList.contains('open') && !settingsDrawer.classList.contains('open') && !shortcutModal.style.display.includes('flex')) {
            overlay.classList.remove('visible');
        }
    }

    function toggleDictDrawer() {
        if (dictSidebar && dictSidebar.classList.contains('open')) {
            closeDictDrawer();
        } else {
            const sel = window.getSelection().toString().trim();
            openDictDrawer(sel);
        }
    }

    function hideSelectionPill() {
        if (dictSelectionPill) {
            dictSelectionPill.style.display = 'none';
        }
    }

    function highlightKeyword(text, keyword) {
        if (!text || !keyword) return escapeHtml(text || '');
        const escapedText = escapeHtml(text);
        const escapedKw = escapeHtml(keyword).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        try {
            const regex = new RegExp(`(${escapedKw})`, 'gi');
            return escapedText.replace(regex, '<mark class="dict-highlight">$1</mark>');
        } catch {
            return escapedText;
        }
    }

    async function executeDictSearch(keyword) {
        const kw = (keyword || '').trim();
        currentDictKeyword = kw;

        if (!kw) {
            if (dictClearBtn) dictClearBtn.style.display = 'none';
            if (dictStatsContainer) dictStatsContainer.style.display = 'none';
            if (dictExamplesList) {
                dictExamplesList.innerHTML = `
                    <div class="dict-empty-guide">
                        <span class="material-icons" style="font-size: 40px; opacity: 0.35;">auto_stories</span>
                        <p>원문이나 번역문 단어를 드래그하거나<br>상단에 단어를 입력하여 검색하세요.</p>
                        <span class="sub-guide">34만 개 이상의 누적 번역 데이터에서 실제 소설 용례를 대조하고 네이버/Weblio/Jisho 사전과 연동할 수 있습니다.</span>
                    </div>
                `;
            }
            if (dictLinkNaver) dictLinkNaver.href = 'https://ja.dict.naver.com/';
            if (dictLinkWeblio) dictLinkWeblio.href = 'https://www.weblio.jp/';
            if (dictLinkJisho) dictLinkJisho.href = 'https://jisho.org/';
            return;
        }

        if (dictClearBtn) dictClearBtn.style.display = 'block';

        // Update direct dictionary links
        const encodedKw = encodeURIComponent(kw);
        if (dictLinkNaver) dictLinkNaver.href = `https://ja.dict.naver.com/#/search?range=all&q=${encodedKw}`;
        if (dictLinkWeblio) dictLinkWeblio.href = `https://www.weblio.jp/content/${encodedKw}`;
        if (dictLinkJisho) dictLinkJisho.href = `https://jisho.org/search/${encodedKw}`;

        // Show loading in list
        if (dictExamplesList) {
            dictExamplesList.innerHTML = `
                <div style="text-align: center; padding: 40px; color: var(--text-muted);">
                    <div style="display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border-color); border-top-color: var(--primary-color); border-radius: 50%; animation: spin 0.8s linear infinite;"></div>
                    <p style="margin-top: 12px; font-size: 13px;">누적 번역 DB 및 사전 연동 데이터 조회 중...</p>
                </div>
            `;
        }

        try {
            const url = `/api/dictionary/lookup?keyword=${encodedKw}&folder=${encodeURIComponent(bookName || '')}&limit=30`;
            const resp = await fetch(url);
            if (!resp.ok) throw new Error('사전 및 용례 조회 실패');
            const data = await resp.json();

            // Stats badge
            if (dictStatsContainer) {
                dictStatsContainer.style.display = 'flex';
                if (dictStatsText) {
                    dictStatsText.textContent = `누적 소설 DB ${data.total_occurrences}건 발견 (${data.frequency_level})`;
                }
                if (dictCandidatesWrap) {
                    dictCandidatesWrap.innerHTML = '';
                    if (data.candidate_terms && data.candidate_terms.length > 0) {
                        const label = document.createElement('span');
                        label.className = 'dict-candidate-label';
                        label.textContent = '주요 대응어:';
                        dictCandidatesWrap.appendChild(label);

                        data.candidate_terms.forEach(term => {
                            const chip = document.createElement('button');
                            chip.className = 'dict-candidate-chip';
                            chip.textContent = term;
                            chip.title = `'${term}' 키워드로 연쇄 탐색`;
                            chip.onclick = () => {
                                if (dictSearchInput) dictSearchInput.value = term;
                                executeDictSearch(term);
                            };
                            dictCandidatesWrap.appendChild(chip);
                        });
                    }
                }
            }

            // Render Examples
            if (!dictExamplesList) return;
            const examples = data.examples || [];
            if (examples.length === 0) {
                dictExamplesList.innerHTML = `
                    <div class="dict-empty-guide">
                        <span class="material-icons" style="font-size: 36px; opacity: 0.4;">search_off</span>
                        <p>'${escapeHtml(kw)}'에 대한 누적 소설 용례가 없습니다.</p>
                        <span class="sub-guide">상단 네이버/Weblio/Jisho 사전 버튼을 클릭하면 온라인 사전 전문 검색으로 바로 연결됩니다.</span>
                    </div>
                `;
                return;
            }

            dictExamplesList.innerHTML = '';
            examples.forEach(item => {
                const card = document.createElement('div');
                card.className = 'dict-example-card';

                const sourceTitle = item.folderName ? `${item.folderName} • ${item.title || ''}` : (item.title || '');
                const origHtml = highlightKeyword(item.original, kw);
                const transHtml = highlightKeyword(item.translated, kw);

                let actionsHtml = `<div class="dict-example-actions">`;
                if (activeEditingItem) {
                    actionsHtml += `<button class="dict-apply-btn" title="현재 수정 중인 단락에 이 번역 표현 삽입/반영">이 표현 반영</button>`;
                }
                actionsHtml += `<button class="dict-copy-btn" title="번역문 복사">복사</button></div>`;

                card.innerHTML = `
                    <div class="dict-example-meta">
                        <span class="dict-example-source" title="${escapeHtml(sourceTitle)}">
                            <span class="material-icons" style="font-size: 13px;">bookmark_border</span>
                            ${escapeHtml(sourceTitle)}
                        </span>
                    </div>
                    <div class="dict-example-orig">${origHtml}</div>
                    <div class="dict-example-trans">${transHtml}</div>
                    ${actionsHtml}
                `;

                // Apply button handler
                const applyBtn = card.querySelector('.dict-apply-btn');
                if (applyBtn) {
                    applyBtn.onclick = (e) => {
                        e.stopPropagation();
                        applyTranslationToActiveEditor(item.translated);
                    };
                }

                // Copy button handler
                const copyBtn = card.querySelector('.dict-copy-btn');
                if (copyBtn) {
                    copyBtn.onclick = (e) => {
                        e.stopPropagation();
                        navigator.clipboard.writeText(item.translated);
                        showToast('번역문이 클립보드에 복사되었습니다.');
                    };
                }

                dictExamplesList.appendChild(card);
            });

        } catch (err) {
            console.error('Dictionary search error:', err);
            if (dictExamplesList) {
                dictExamplesList.innerHTML = `
                    <div style="text-align: center; padding: 40px; color: #ef4444;">
                        <p style="font-size: 13px;">용례 검색 중 오류가 발생했습니다: ${escapeHtml(err.message)}</p>
                    </div>
                `;
            }
        }
    }

    function applyTranslationToActiveEditor(translatedText) {
        if (!activeEditingItem) {
            showToast('현재 수정 중인 단락이 없습니다.');
            return;
        }
        const translatedTextElement = activeEditingItem.querySelector('.translated-text');
        if (translatedTextElement) {
            translatedTextElement.textContent = translatedText;
            showToast('번역 표현이 수정창에 적용되었습니다.');
        }
    }

    function openDictDrawerForEditing(translationItem) {
        activeEditingItem = translationItem;
        const orig = translationItem.dataset.original || '';

        // Extract candidate keyword from selection or original
        let kw = window.getSelection().toString().trim();
        if (!kw && orig) {
            const kanjiMatch = orig.match(/[\u4e00-\u9faf]{2,}/);
            const katakanaMatch = orig.match(/[\u30a0-\u30ff]{2,}/);
            if (kanjiMatch) kw = kanjiMatch[0];
            else if (katakanaMatch) kw = katakanaMatch[0];
            else kw = orig.substring(0, Math.min(8, orig.length));
        }

        openDictDrawer(kw);
    }

    // --- Paragraph Inline Editing ---
    let currentGhostSuggestion = '';
    let ghostDebounceTimer = null;
    let toneDebounceTimer = null;

    function enableEditing(translationItem) {
        if (isCurrentChapterReviewed) {
            showToast('🔒 검수 완료된 회차입니다. 수정을 원하시면 상단 검수완료 뱃지를 눌러 해제해주세요.', 4000);
            return;
        }

        // Disable other editing items
        document.querySelectorAll('.editing').forEach(item => {
            if (item !== translationItem) disableEditing(item);
        });

        if (translationItem.classList.contains('editing')) return;

        translationItem.classList.add('editing');
        activeEditingItem = translationItem;
        const translatedTextElement = translationItem.querySelector('.translated-text');
        if (translatedTextElement && translatedTextElement.hasAttribute('hidden')) {
            translatedTextElement.removeAttribute('hidden');
        }
        
        // Find raw unparsed text from currentChapterItems or dataset so tags like 《...》 or (・) can be edited
        const itemId = parseInt(translationItem.dataset.id, 10);
        const sourceItem = currentChapterItems.find(i => i.id === itemId || i.pid === translationItem.dataset.pid);
        const originalRawText = sourceItem ? sourceItem.translated : (translationItem.dataset.rawTranslated || translatedTextElement.textContent);
        translationItem._originalRawText = originalRawText;

        translatedTextElement.textContent = originalRawText;
        translatedTextElement.contentEditable = 'true';
        translatedTextElement.focus();

        setTimeout(() => {
            translationItem.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }, 150);

        // Ghost Suggestion Bar
        let ghostBar = translationItem.querySelector('.corpus-ghost-bar');
        if (!ghostBar) {
            ghostBar = document.createElement('div');
            ghostBar.className = 'corpus-ghost-bar';
            ghostBar.style.display = 'none';
            ghostBar.innerHTML = `<span class="ghost-badge">Tab</span><span class="ghost-text"></span>`;
            translationItem.appendChild(ghostBar);
        }

        let actionBox = translationItem.querySelector('.inline-edit-actions');
        if (!actionBox) {
            actionBox = document.createElement('div');
            actionBox.className = 'inline-edit-actions';
            const isTouchUI = isMobile || window.innerWidth <= 768;
            actionBox.innerHTML = `
                <button class="btn btn-sm btn-outline corpus-ai-btn" title="34만 코퍼스 기반 로컬 AI 초안 생성">🤖 AI 초안</button>
                <button class="btn btn-sm btn-outline dict-lookup-btn" title="사전 및 누적 용례 대조">📖 사전·용례</button>
                <span class="corpus-tone-indicator" style="display:none;" title="어투 일치율 분석"></span>
                <button class="btn btn-sm btn-outline cancel-edit-btn">${isTouchUI ? '취소' : '취소 (Esc)'}</button>
                <button class="btn btn-sm btn-primary save-edit-btn">${isTouchUI ? '저장' : '저장 (Ctrl+Enter)'}</button>
            `;
            translationItem.appendChild(actionBox);

            actionBox.querySelector('.corpus-ai-btn').onclick = (e) => {
                e.stopPropagation();
                synthesizeWithCorpusAI(translationItem);
            };
            actionBox.querySelector('.dict-lookup-btn').onclick = (e) => {
                e.stopPropagation();
                openDictDrawerForEditing(translationItem);
            };
            actionBox.querySelector('.save-edit-btn').onclick = (e) => {
                e.stopPropagation();
                saveParagraphChanges(translationItem);
            };
            actionBox.querySelector('.cancel-edit-btn').onclick = (e) => {
                e.stopPropagation();
                disableEditing(translationItem, true);
            };
        }

        // Real-time Ghost Autocomplete & Tone Check on input
        translatedTextElement.oninput = () => {
            triggerGhostAutocomplete(translationItem);
            triggerToneCheck(translationItem);
        };

        translatedTextElement.onkeydown = (e) => {
            if (e.key === 'Tab' && currentGhostSuggestion) {
                e.preventDefault();
                insertGhostSuggestion(translatedTextElement);
                currentGhostSuggestion = '';
                const gBar = translationItem.querySelector('.corpus-ghost-bar');
                if (gBar) gBar.style.display = 'none';
                triggerToneCheck(translationItem);
            } else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                e.preventDefault();
                saveParagraphChanges(translationItem);
            } else if (e.key === 'Escape') {
                const gBar = translationItem.querySelector('.corpus-ghost-bar');
                if (gBar && gBar.style.display !== 'none') {
                    gBar.style.display = 'none';
                    currentGhostSuggestion = '';
                } else {
                    disableEditing(translationItem, true);
                }
            }
        };

        // Initial tone check
        triggerToneCheck(translationItem);
    }

    async function synthesizeWithCorpusAI(translationItem) {
        const originalText = translationItem.dataset.original;
        const translatedTextElement = translationItem.querySelector('.translated-text');
        const actionBox = translationItem.querySelector('.inline-edit-actions');
        const aiBtn = actionBox?.querySelector('.corpus-ai-btn');

        if (!originalText || !originalText.trim()) {
            showToast('원문 텍스트가 없습니다.');
            return;
        }

        const prevBtnText = aiBtn ? aiBtn.innerHTML : '🤖 AI 초안';
        if (aiBtn) {
            aiBtn.innerHTML = '🤖 합성 중...';
            aiBtn.disabled = true;
        }

        try {
            const resp = await fetch('/api/corpus-ai/synthesize', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    original: originalText,
                    folderName: bookName || ''
                })
            });
            if (!resp.ok) throw new Error('AI 초안 생성 실패');
            const data = await resp.json();

            if (data.synthesized_text) {
                translatedTextElement.textContent = data.synthesized_text;
                let tierMsg = '';
                if (data.tier_used === 'tier1_exact') tierMsg = '🎯 완전 일치 (100%)';
                else if (data.tier_used === 'tier1_template') tierMsg = `📋 템플릿 매칭 (${data.confidence}%)`;
                else tierMsg = `🧩 구문 합성 (${data.coverage_percent}% 커버)`;
                showToast(`코퍼스 AI 초안: ${tierMsg}`);
                triggerToneCheck(translationItem);
            } else {
                showToast('대응되는 코퍼스 데이터가 부족합니다.');
            }
        } catch (err) {
            console.error('Error synthesizing translation:', err);
            showToast('로컬 AI 초안 생성 중 오류가 발생했습니다.');
        } finally {
            if (aiBtn) {
                aiBtn.innerHTML = prevBtnText;
                aiBtn.disabled = false;
            }
        }
    }

    function triggerGhostAutocomplete(translationItem) {
        clearTimeout(ghostDebounceTimer);
        ghostDebounceTimer = setTimeout(async () => {
            const ghostBar = translationItem.querySelector('.corpus-ghost-bar');
            if (!ghostBar) return;

            const originalText = translationItem.dataset.original;
            const currentText = translationItem.querySelector('.translated-text')?.textContent || '';
            const trimmed = currentText.trim();

            if (!trimmed || trimmed.length < 2) {
                ghostBar.style.display = 'none';
                currentGhostSuggestion = '';
                return;
            }

            try {
                const url = `/api/corpus-ai/autocomplete?original=${encodeURIComponent(originalText || '')}&prefix=${encodeURIComponent(trimmed)}&folderName=${encodeURIComponent(bookName || '')}`;
                const resp = await fetch(url);
                if (!resp.ok) return;
                const data = await resp.json();

                if (data.suggestion && data.suggestion.trim()) {
                    currentGhostSuggestion = data.suggestion;
                    const ghostSpan = ghostBar.querySelector('.ghost-text');
                    if (ghostSpan) ghostSpan.textContent = data.suggestion;
                    ghostBar.style.display = 'inline-flex';
                } else {
                    ghostBar.style.display = 'none';
                    currentGhostSuggestion = '';
                }
            } catch (err) {
                ghostBar.style.display = 'none';
                currentGhostSuggestion = '';
            }
        }, 180);
    }

    function insertGhostSuggestion(element) {
        if (!currentGhostSuggestion) return;
        element.textContent += currentGhostSuggestion;
        const range = document.createRange();
        const sel = window.getSelection();
        range.selectNodeContents(element);
        range.collapse(false);
        sel.removeAllRanges();
        sel.addRange(range);
    }

    function triggerToneCheck(translationItem) {
        clearTimeout(toneDebounceTimer);
        toneDebounceTimer = setTimeout(async () => {
            const actionBox = translationItem.querySelector('.inline-edit-actions');
            if (!actionBox) return;
            const tonePill = actionBox.querySelector('.corpus-tone-indicator');
            if (!tonePill) return;

            const originalText = translationItem.dataset.original;
            const currentTranslated = translationItem.querySelector('.translated-text')?.textContent.trim();
            if (!originalText || !currentTranslated) {
                tonePill.style.display = 'none';
                return;
            }

            try {
                const resp = await fetch('/api/corpus-ai/style-check', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        original: originalText,
                        translated: currentTranslated,
                        folderName: bookName || ''
                    })
                });
                if (!resp.ok) return;
                const data = await resp.json();

                tonePill.style.display = 'inline-flex';
                tonePill.className = `corpus-tone-indicator tone-${data.color}`;
                tonePill.title = `${data.reason} (신뢰도: ${Math.round(data.score * 100)}%)`;

                if (data.color === 'green') {
                    tonePill.innerHTML = `🟢 ${Math.round(data.score * 100)}% 일치`;
                    tonePill.onclick = null;
                } else if (data.color === 'yellow') {
                    tonePill.innerHTML = `🟡 어투 참고`;
                    tonePill.onclick = null;
                } else if (data.color === 'red') {
                    tonePill.innerHTML = `🔴 추천: ~${data.recommended_ko_ending}`;
                    tonePill.title = `클릭 시 추천 어미(~${data.recommended_ko_ending})로 변경합니다.\n${data.reason}`;
                    tonePill.onclick = (e) => {
                        e.stopPropagation();
                        applyRecommendedEnding(translationItem, data.recommended_ko_ending);
                    };
                }
            } catch (err) {
                // ignore
            }
        }, 220);
    }

    function applyRecommendedEnding(translationItem, recEnding) {
        if (!recEnding) return;
        const textEl = translationItem.querySelector('.translated-text');
        if (!textEl) return;
        let cur = textEl.textContent.trim();
        const m = cur.match(/^(.*?)([가-힣]{1,3})([」』！？\.\…\s]*)$/);
        if (m) {
            textEl.textContent = m[1] + recEnding + m[3];
            showToast(`추천 어미(~${recEnding})가 적용되었습니다.`);
            triggerToneCheck(translationItem);
        }
    }

    function disableEditing(translationItem, revert = false) {
        translationItem.classList.remove('editing');
        if (activeEditingItem === translationItem) {
            activeEditingItem = null;
        }
        const translatedTextElement = translationItem.querySelector('.translated-text');
        if (translatedTextElement) {
            translatedTextElement.contentEditable = 'false';
            translatedTextElement.onkeydown = null;
            translatedTextElement.oninput = null;
            if (revert && translationItem._originalRawText !== undefined) {
                translatedTextElement.innerHTML = formatDialogueText(translationItem._originalRawText);
                const isDiag = isDialogueText(translationItem._originalRawText, translationItem.dataset.original);
                translationItem.classList.toggle('is-dialogue', isDiag);
            }
            if (translationItem.classList.contains('status-hud-row')) {
                translatedTextElement.setAttribute('hidden', '');
            }
        }
        const actionBox = translationItem.querySelector('.inline-edit-actions');
        if (actionBox) actionBox.remove();
        const ghostBar = translationItem.querySelector('.corpus-ghost-bar');
        if (ghostBar) ghostBar.remove();
        currentGhostSuggestion = '';
        delete translationItem._originalRawText;
    }

    async function saveParagraphChanges(translationItem) {
        const wasInsideStatusCard = Boolean(translationItem.closest('.status-hud-card'));
        const isStatusHudRow = translationItem.classList.contains('status-hud-row');
        const translatedTextElement = translationItem.querySelector('.translated-text');
        const newTranslatedText = translatedTextElement.textContent.trim();

        const itemData = {
            url: currentChapterItems[0]?.url || '',
            pid: translationItem.dataset.pid,
            original: translationItem.dataset.original,
            translated: newTranslatedText,
            timestamp: Math.floor(Date.now() / 1000),
            title: chapterTitles[currentChapterIndex] || ''
        };

        try {
            const response = await fetch('/translations/upsert', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify([itemData])
            });
            if (!response.ok) throw new Error('저장에 실패했습니다.');

            // Update local state before re-rendering
            const itemId = parseInt(translationItem.dataset.id, 10);
            const sourceItem = currentChapterItems.find(i => i.id === itemId || i.pid === itemData.pid);
            if (sourceItem) sourceItem.translated = newTranslatedText;
            translationItem.dataset.rawTranslated = newTranslatedText;

            disableEditing(translationItem);
            translatedTextElement.innerHTML = formatDialogueText(newTranslatedText);
            const isDiag = isDialogueText(newTranslatedText, itemData.original);
            translationItem.classList.toggle('is-dialogue', isDiag);
            if (isStatusHudRow) {
                translatedTextElement.setAttribute('hidden', '');
            }
            if (isStatusHudRow || wasInsideStatusCard) {
                currentChapterFlowItems = buildChapterFlowItems(currentChapterItems, currentChapterIllustrations);
                if (prefs.mode === 'scroll') {
                    const prevY = window.scrollY || document.documentElement.scrollTop || 0;
                    renderScrollMode();
                    requestAnimationFrame(() => window.scrollTo({ top: prevY, behavior: 'instant' }));
                } else {
                    await repaginateAndRender();
                }
                if (currentChapterFlowItems.some(it => it._isStatusBlock)) {
                    fetchChapterStatusDiffs(itemData.url, itemData.title, currentChapterIndex);
                }
            }
            showToast('번역문이 수정되었습니다.');

            // Background incremental sync with corpus_ai.db
            fetch('/api/corpus-ai/sync', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    original: itemData.original,
                    translated: newTranslatedText,
                    folderName: bookName || ''
                })
            }).catch(() => {});

        } catch (error) {
            console.error('Error saving changes:', error);
            alert('저장에 실패했습니다.');
        }
    }

    // --- Keyboard Navigation (Universal - Kakuyomu restriction removed!) ---
    function handleKeyPress(e) {
        // Ignore shortcuts when editing text or typing in inputs
        if (e.target.isContentEditable || e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') {
            return;
        }

        const key = e.key;

        // Navigation Keys
        if (key === 'ArrowLeft' || key === 'h' || key === 'H' || key === '[') {
            e.preventDefault();
            showPrevPage();
        } else if (key === 'ArrowRight' || key === 'l' || key === 'L' || key === ']') {
            e.preventDefault();
            showNextPage();
        } else if (key === 'PageDown' || (key === ' ' && !e.shiftKey)) {
            e.preventDefault();
            showNextPage();
        } else if (key === 'PageUp' || (key === ' ' && e.shiftKey)) {
            e.preventDefault();
            showPrevPage();
        } else if (key === 'o' || key === 'O' || key === 't' || key === 'T') {
            e.preventDefault();
            if (sidebar.classList.contains('open')) closeSidebar();
            else openSidebar();
        } else if (key === 's' || key === 'S') {
            e.preventDefault();
            if (settingsDrawer.classList.contains('open')) closeSettingsDrawer();
            else openSettingsDrawer();
        } else if (key === 'f' || key === 'F') {
            e.preventDefault();
            toggleFocusMode();
        } else if ((e.shiftKey && (key === 'd' || key === 'D')) || key === 'w' || key === 'W') {
            e.preventDefault();
            toggleDictDrawer();
        } else if (key === 'd' || key === 'D') {
            e.preventDefault();
            // Fast toggle between light (paper) and dark (dark)
            prefs.theme = (prefs.theme === 'dark' || prefs.theme === 'oled') ? 'paper' : 'dark';
            applyPreferences();
            savePreferences();
        } else if (key === 'c' || key === 'C') {
            e.preventDefault();
            toggleDialogueFocus();
        } else if (key === 'b' || key === 'B') {
            e.preventDefault();
            if (window.SteampunkSound) {
                const nextTrack = window.SteampunkSound.cycleAmbient();
                const labels = {
                    none: '배경음 꺼짐',
                    rain: '🌧️ 심야 빗소리 재생 중',
                    fireplace: '🪵 벽난로 장작 재생 중',
                    library: '📚 서재 앰비언트 재생 중'
                };
                showToast(labels[nextTrack] || '배경음 전환');
            }
        } else if (key === 'm' || key === 'M') {
            e.preventDefault();
            if (window.SteampunkSound) {
                const on = window.SteampunkSound.toggle();
                showToast(on ? '타자기 & 효과음 ON' : '타자기 & 효과음 OFF');
            }
        } else if (key === '+' || key === '=') {
            e.preventDefault();
            if (prefs.fontSize < 28) {
                prefs.fontSize += 1;
                applyPreferences();
                savePreferences();
                repaginateAndRender();
            }
        } else if (key === '-' || key === '_') {
            e.preventDefault();
            if (prefs.fontSize > 14) {
                prefs.fontSize -= 1;
                applyPreferences();
                savePreferences();
                repaginateAndRender();
            }
        } else if (key === '?') {
            e.preventDefault();
            openShortcutModal();
        } else if (key === 'Escape') {
            closeIllustrationLightbox();
            closeSidebar();
            closeSettingsDrawer();
            closeShortcutModal();
            closeDictDrawer();
            if (viewerContainer.classList.contains('focus-mode')) {
                toggleFocusMode();
            }
        }
    }

    async function repaginateAndRender() {
        if (prefs.mode === 'scroll') return;
        const topItemPid = pages[currentPageInChapter]?.[0]?.pid;
        await paginate();
        let newPageIndex = 0;
        if (topItemPid) {
            const foundPage = pages.findIndex(page => page.some(item => itemMatchesPid(item, topItemPid)));
            if (foundPage !== -1) newPageIndex = foundPage;
        }
        renderPage(newPageIndex, true);
    }

    // --- Touch & Click Handlers ---
    let longPressTimer = null;
    let isLongPressTriggered = false;
    let suppressNextClick = false;

    // Capture-phase click interceptor to suppress phantom clicks right after long-press or swipe
    document.addEventListener('click', (e) => {
        if (suppressNextClick) {
            e.stopPropagation();
            e.preventDefault();
        }
    }, true);

    function handleBookClick(e) {
        if (suppressNextClick) {
            suppressNextClick = false;
            return;
        }
        // Block page turning if an edit session is currently active
        if (document.querySelector('.translation-item.editing')) {
            return;
        }
        if (isMobile && mobileNavMode === 'swipe') return;
        if (!window.getSelection().isCollapsed || e.target.closest('.paragraph-edit-btn') || e.target.closest('.novel-illustration-card') || e.target.closest('.status-hud-summary') || e.target.closest('.status-hud-footer') || e.target.closest('.status-hud-action-btn') || e.target.closest('.status-hud-diff-panel')) {
            return;
        }

        const rect = bookContainer.getBoundingClientRect();
        const clickX = e.clientX - rect.left;
        const clickArea = clickX / rect.width;

        if (clickArea < 0.28) {
            showPrevPage();
        } else if (clickArea > 0.72) {
            showNextPage();
        }
    }

    // Touch Swipe & Mobile Long-Press (0.5s) to Edit
    bookContainer.addEventListener('touchstart', (e) => {
        if (e.touches.length !== 1) {
            clearTimeout(longPressTimer);
            longPressTimer = null;
            return;
        }

        touchStartX = e.touches[0].clientX;
        touchStartY = e.touches[0].clientY;
        isLongPressTriggered = false;

        // Long press detection for translation items on mobile/touch
        const item = e.target.closest('.translation-item');
        if (item && !item.classList.contains('editing') && !e.target.closest('.inline-edit-actions')) {
            longPressTimer = setTimeout(() => {
                isLongPressTriggered = true;
                if (navigator.vibrate) {
                    try { navigator.vibrate(50); } catch (_) {}
                }
                enableEditing(item);
                showToast('단락 번역문 수정 모드가 열렸습니다.');
            }, 500);
        } else {
            longPressTimer = null;
        }
    }, { passive: true });

    bookContainer.addEventListener('touchmove', (e) => {
        const currentX = e.touches[0].clientX;
        const currentY = e.touches[0].clientY;
        const deltaX = currentX - touchStartX;
        const deltaY = currentY - touchStartY;

        // Cancel long press if finger moved noticeably (scrolling or swiping)
        if (Math.abs(deltaX) > 8 || Math.abs(deltaY) > 8) {
            clearTimeout(longPressTimer);
            longPressTimer = null;
        }

        if (mobileNavMode === 'tap') return;
        if (Math.abs(deltaX) > Math.abs(deltaY)) {
            if (prefs.mode !== 'scroll') e.preventDefault();
        }
    }, { passive: false });

    bookContainer.addEventListener('touchend', (e) => {
        clearTimeout(longPressTimer);
        longPressTimer = null;

        if (isLongPressTriggered) {
            isLongPressTriggered = false;
            suppressNextClick = true;
            setTimeout(() => {
                suppressNextClick = false;
            }, 400);
            return;
        }

        if (mobileNavMode === 'tap') return;
        const touchEndX = e.changedTouches[0].clientX;
        const touchEndY = e.changedTouches[0].clientY;
        const deltaX = touchEndX - touchStartX;
        const deltaY = touchEndY - touchStartY;

        if (Math.abs(deltaX) > 50 && Math.abs(deltaY) < 60) {
            suppressNextClick = true;
            setTimeout(() => { suppressNextClick = false; }, 350);
            if (deltaX > 0) showPrevPage();
            else showNextPage();
        }
    }, { passive: true });

    bookContainer.addEventListener('touchcancel', () => {
        clearTimeout(longPressTimer);
        longPressTimer = null;
        isLongPressTriggered = false;
    }, { passive: true });

    // Prevent default context menu on long press or when editing
    bookContainer.addEventListener('contextmenu', (e) => {
        if (isLongPressTriggered || suppressNextClick) {
            e.preventDefault();
        }
    });

    // --- Event Listeners Setup ---
    document.addEventListener('keydown', handleKeyPress);
    bookContainer.addEventListener('click', handleBookClick);

    // Double click to edit paragraph (PC only: prevent accidental edits on mobile rapid taps)
    contentArea.addEventListener('dblclick', (e) => {
        if (isMobile || window.innerWidth <= 768) return;
        const item = e.target.closest('.translation-item');
        if (item) enableEditing(item);
    });

    // Hover edit button click & inline illustration lightbox & Status HUD actions
    contentArea.addEventListener('click', async (e) => {
        const hudBtn = e.target.closest('[data-hud-action]');
        if (hudBtn) {
            e.stopPropagation();
            const action = hudBtn.dataset.hudAction;
            const key = hudBtn.dataset.blockKey || '';
            const toggleCardInScroll = () => {
                const prevY = window.scrollY || document.documentElement.scrollTop || 0;
                renderScrollMode();
                requestAnimationFrame(() => window.scrollTo({ top: prevY, behavior: 'instant' }));
            };
            if (action === 'toggle-raw' && key) {
                if (rawViewBlockKeys.has(key)) rawViewBlockKeys.delete(key);
                else rawViewBlockKeys.add(key);
                if (prefs.mode === 'scroll') toggleCardInScroll();
                else await repaginateAndRender();
                return;
            }
            if (action === 'toggle-diff' && key) {
                if (diffOpenBlockKeys.has(key)) diffOpenBlockKeys.delete(key);
                else diffOpenBlockKeys.add(key);
                if (prefs.mode === 'scroll') toggleCardInScroll();
                else await repaginateAndRender();
                return;
            }
        }

        const illuCard = e.target.closest('.novel-illustration-card');
        if (illuCard) {
            e.stopPropagation();
            const imgUrl = illuCard.dataset.imgUrl || '';
            const caption = illuCard.dataset.caption || '';
            if (imgUrl) openIllustrationLightbox(imgUrl, caption);
            return;
        }

        const editBtn = e.target.closest('.paragraph-edit-btn');
        if (editBtn) {
            if (isMobile || window.innerWidth <= 768) return;
            e.stopPropagation();
            const item = editBtn.closest('.translation-item');
            if (item) enableEditing(item);
        }
    });

    if (illuLightboxClose) {
        illuLightboxClose.addEventListener('click', closeIllustrationLightbox);
    }
    if (illuLightbox) {
        illuLightbox.addEventListener('click', (e) => {
            if (e.target === illuLightbox) {
                closeIllustrationLightbox();
            }
        });
    }

    // Top Header Buttons
    tocBtn.addEventListener('click', openSidebar);
    readerSettingsBtn.addEventListener('click', openSettingsDrawer);
    if (dictStudyBtn) dictStudyBtn.addEventListener('click', toggleDictDrawer);
    if (handoffSendBtn) {
        handoffSendBtn.addEventListener('click', async () => {
            try {
                const chapterTitle = (chapterTitles && currentChapterIndex >= 0) ? (chapterTitles[currentChapterIndex] || '') : '';
                const chapterUrl = (currentChapterItems && currentChapterItems[0]?.url) ? currentChapterItems[0].url : '';
                let visiblePid = '';
                const paras = document.querySelectorAll('#content-area [data-pid]');
                for (const p of paras) {
                    const rect = p.getBoundingClientRect();
                    if (rect.bottom >= 60 && rect.top <= window.innerHeight * 0.6) {
                        visiblePid = p.getAttribute('data-pid') || '';
                        break;
                    }
                }
                const res = await fetch('/api/remote/handoff', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        book_name: bookName || '',
                        chapter_url: chapterUrl,
                        chapter_title: chapterTitle,
                        pid: visiblePid,
                        device_name: 'PC Web Viewer',
                        source: 'viewer',
                        open_on_pc: false
                    })
                });
                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                showToast('모바일로 현재 읽는 위치를 보냈습니다.');
            } catch (e) {
                showToast(`위치 전송 실패: ${e.message || e}`);
            }
        });
    }
    focusModeBtn.addEventListener('click', toggleFocusMode);
    nightModeBtn.addEventListener('click', () => {
        if (prefs.theme === 'amber') {
            prefs.theme = 'steam';
        } else if (prefs.theme === 'steam') {
            prefs.theme = 'amber';
        } else {
            prefs.theme = (prefs.theme === 'dark' || prefs.theme === 'oled') ? 'paper' : 'dark';
        }
        applyPreferences();
        savePreferences();
    });
    shortcutHelpBtn.addEventListener('click', openShortcutModal);

    // Dictionary Drawer Events
    if (closeDictSidebarBtn) closeDictSidebarBtn.addEventListener('click', closeDictDrawer);
    if (dictSearchBtn) {
        dictSearchBtn.addEventListener('click', () => {
            if (dictSearchInput) executeDictSearch(dictSearchInput.value);
        });
    }
    if (dictSearchInput) {
        dictSearchInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                executeDictSearch(dictSearchInput.value);
            }
        });
        dictSearchInput.addEventListener('input', () => {
            if (dictClearBtn) {
                dictClearBtn.style.display = dictSearchInput.value ? 'block' : 'none';
            }
        });
    }
    if (dictClearBtn) {
        dictClearBtn.addEventListener('click', () => {
            if (dictSearchInput) dictSearchInput.value = '';
            executeDictSearch('');
            if (dictSearchInput) dictSearchInput.focus();
        });
    }

    // Selection Pill Listener for Reading & Study
    document.addEventListener('mouseup', handleTextSelection);
    document.addEventListener('touchend', () => {
        setTimeout(handleTextSelection, 100);
    });

    function handleTextSelection(e) {
        if (e && e.target && e.target.closest('#dict-selection-pill')) return;

        const selection = window.getSelection();
        const selectedText = selection ? selection.toString().trim() : '';

        if (selectedText.length > 0 && selectedText.length <= 40) {
            const anchorNode = selection.anchorNode;
            const parentEl = anchorNode ? (anchorNode.nodeType === Node.ELEMENT_NODE ? anchorNode : anchorNode.parentElement) : null;
            const isInsideReader = parentEl && (
                parentEl.closest('#content-area') ||
                parentEl.closest('#dict-sidebar')
            );

            if (isInsideReader && dictSelectionPill) {
                try {
                    const range = selection.getRangeAt(0);
                    const rect = range.getBoundingClientRect();
                    if (rect.width > 0 && rect.height > 0) {
                        const top = Math.max(12, rect.top - 46);
                        const left = Math.max(10, Math.min(window.innerWidth - 150, rect.left + (rect.width / 2) - 50));

                        dictSelectionPill.style.top = `${top}px`;
                        dictSelectionPill.style.left = `${left}px`;
                        dictSelectionPill.style.display = 'flex';
                        dictSelectionPill.dataset.kw = selectedText;
                        const pillLabel = dictSelectionPill.querySelector('.pill-label');
                        if (pillLabel) {
                            const displayKw = selectedText.length > 8 ? selectedText.substring(0, 8) + '…' : selectedText;
                            pillLabel.textContent = `사전·용례 ('${displayKw}')`;
                        }
                        return;
                    }
                } catch {
                    // Ignore range get error
                }
            }
        }

        hideSelectionPill();
    }

    if (dictSelectionPill) {
        dictSelectionPill.addEventListener('click', (e) => {
            e.stopPropagation();
            const kw = dictSelectionPill.dataset.kw || '';
            hideSelectionPill();
            openDictDrawer(kw);
        });
    }

    // Paging Arrows & Buttons
    const navArrowLeft = document.getElementById('nav-arrow-left');
    const navArrowRight = document.getElementById('nav-arrow-right');
    if (navArrowLeft) navArrowLeft.addEventListener('click', showPrevPage);
    if (navArrowRight) navArrowRight.addEventListener('click', showNextPage);
    if (prevPageBtn) prevPageBtn.addEventListener('click', showPrevPage);
    if (nextPageBtn) nextPageBtn.addEventListener('click', showNextPage);

    // Sidebar and Modal Closes
    closeSidebarBtn.addEventListener('click', closeSidebar);
    closeSettingsBtn.addEventListener('click', closeSettingsDrawer);
    overlay.addEventListener('click', () => {
        closeSidebar();
        closeSettingsDrawer();
        closeShortcutModal();
        closeDictDrawer();
    });
    closeShortcutModalBtn.addEventListener('click', closeShortcutModal);
    closeShortcutBottomBtn.addEventListener('click', closeShortcutModal);

    // Reader Preferences Drawer Controls
    // 1. Theme Chips
    document.querySelectorAll('.theme-chip').forEach(chip => {
        chip.addEventListener('click', () => {
            prefs.theme = chip.dataset.theme;
            applyPreferences();
            savePreferences();
        });
    });

    // 2. Font Selector
    document.querySelectorAll('.font-selector .segment-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            prefs.font = btn.dataset.font;
            applyPreferences();
            savePreferences();
            repaginateAndRender();
        });
    });

    // 3. Font Size Slider & Stepper
    if (fontSizeSlider) {
        fontSizeSlider.addEventListener('input', (e) => {
            prefs.fontSize = parseInt(e.target.value, 10);
            applyPreferences();
            savePreferences();
            repaginateAndRender();
        });
    }
    if (fontDecreaseBtn) {
        fontDecreaseBtn.addEventListener('click', () => {
            if (prefs.fontSize > 14) {
                prefs.fontSize -= 1;
                applyPreferences();
                savePreferences();
                repaginateAndRender();
            }
        });
    }
    if (fontIncreaseBtn) {
        fontIncreaseBtn.addEventListener('click', () => {
            if (prefs.fontSize < 28) {
                prefs.fontSize += 1;
                applyPreferences();
                savePreferences();
                repaginateAndRender();
            }
        });
    }

    // 4. Line Height
    document.querySelectorAll('.line-height-selector .segment-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            prefs.lineHeight = parseFloat(btn.dataset.lh);
            applyPreferences();
            savePreferences();
            repaginateAndRender();
        });
    });

    // 5. Width
    document.querySelectorAll('.width-selector .segment-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            prefs.width = parseInt(btn.dataset.width, 10);
            applyPreferences();
            savePreferences();
            repaginateAndRender();
        });
    });

    // 6. View Mode (Paging vs Scroll)
    document.querySelectorAll('.view-mode-selector .segment-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            prefs.mode = btn.dataset.mode;
            applyPreferences();
            savePreferences();
            if (prefs.mode === 'scroll') {
                renderScrollMode();
            } else {
                repaginateAndRender();
            }
        });
    });

    // 7. Toggle Original View
    if (toggleOriginalSwitch) {
        toggleOriginalSwitch.addEventListener('change', async (e) => {
            prefs.showOriginal = e.target.checked;
            applyPreferences();
            savePreferences();
            if (prefs.mode === 'scroll') {
                renderScrollMode();
            } else {
                await repaginateAndRender();
            }
        });
    }

    if (viewOriginalBtn) {
        viewOriginalBtn.addEventListener('click', async () => {
            prefs.showOriginal = !prefs.showOriginal;
            applyPreferences();
            savePreferences();
            if (prefs.mode === 'scroll') {
                renderScrollMode();
            } else {
                await repaginateAndRender();
            }
        });
    }

    // Mobile Nav Setting
    if (mobileNavSetting) {
        mobileNavSetting.addEventListener('change', (e) => {
            if (e.target.name === 'mobile-nav') {
                mobileNavMode = e.target.value;
                localStorage.setItem('mobileNavMode', mobileNavMode);
            }
        });
    }

    // 8. Dialogue Focus Mode & Ambient Sound Controls
    if (dialogueFocusBtn) {
        dialogueFocusBtn.addEventListener('click', toggleDialogueFocus);
    }
    if (toggleDialogueFocusSwitch) {
        toggleDialogueFocusSwitch.addEventListener('change', toggleDialogueFocus);
    }

    contentArea.addEventListener('toggle', (e) => {
        const details = e.target;
        if (!(details instanceof HTMLDetailsElement) || !details.classList.contains('status-hud-details')) return;
        const key = details.dataset.blockKey || '';
        if (!key) return;
        if (details.open) collapsedBlockKeys.delete(key);
        else collapsedBlockKeys.add(key);
    }, { capture: true });

    async function rebuildAndRenderHudChange() {
        currentChapterFlowItems = buildChapterFlowItems(currentChapterItems, currentChapterIllustrations);
        if (prefs.mode === 'scroll') {
            renderScrollMode();
        } else {
            await repaginateAndRender();
        }
        if (currentChapterFlowItems.some(it => it._isStatusBlock)) {
            fetchChapterStatusDiffs(currentChapterItems[0]?.url || '', chapterTitles[currentChapterIndex] || '', currentChapterIndex);
        }
    }

    if (toggleStatusHudSwitch) {
        toggleStatusHudSwitch.addEventListener('change', async (e) => {
            prefs.statusHud = Boolean(e.target.checked);
            applyPreferences();
            savePreferences();
            await rebuildAndRenderHudChange();
            showToast(prefs.statusHud ? '상태창·감정 HUD 카드 활성화' : '상태창 HUD 카드 비활성화 (일반 문단)');
        });
    }

    if (toggleBookStatusHudDisableSwitch) {
        toggleBookStatusHudDisableSwitch.addEventListener('change', async (e) => {
            if (!bookName) return;
            const list = Array.isArray(prefs.disabledHudBooks) ? [...prefs.disabledHudBooks] : [];
            const idx = list.indexOf(bookName);
            if (e.target.checked && idx === -1) list.push(bookName);
            if (!e.target.checked && idx !== -1) list.splice(idx, 1);
            prefs.disabledHudBooks = list;
            applyPreferences();
            savePreferences();
            await rebuildAndRenderHudChange();
            showToast(e.target.checked ? `'${bookName}' 작품에서 HUD 끔` : `'${bookName}' 작품에서 HUD 켬`);
        });
    }

    function initAmbientSoundUI() {
        if (!window.SteampunkSound) return;

        // Ambient quick cycle button in header
        if (ambientSoundBtn) {
            ambientSoundBtn.addEventListener('click', () => {
                const nextTrack = window.SteampunkSound.cycleAmbient();
                const labels = {
                    none: '배경음 꺼짐',
                    rain: '🌧️ 심야 빗소리 재생 중',
                    fireplace: '🪵 벽난로 장작 재생 중',
                    library: '📚 서재 앰비언트 재생 중'
                };
                showToast(labels[nextTrack] || '배경음 전환');
                updateAmbientDrawerUI();
            });
        }

        // Ambient chips in drawer
        document.querySelectorAll('.ambient-chip').forEach(chip => {
            chip.addEventListener('click', () => {
                const track = chip.dataset.ambient;
                window.SteampunkSound.startAmbient(track, true);
                updateAmbientDrawerUI();
                const labels = {
                    none: '배경음 꺼짐',
                    rain: '🌧️ 심야 빗소리 재생 중',
                    fireplace: '🪵 벽난로 장작 재생 중',
                    library: '📚 서재 앰비언트 재생 중'
                };
                showToast(labels[track] || '배경음 설정');
            });
        });

        // Ambient volume slider
        if (ambientVolumeSlider) {
            ambientVolumeSlider.value = window.SteampunkSound.ambientVolume;
            ambientVolumeSlider.addEventListener('input', (e) => {
                window.SteampunkSound.setAmbientVolume(e.target.value);
            });
        }

        // SFX volume slider
        if (sfxVolumeSlider) {
            sfxVolumeSlider.value = window.SteampunkSound.sfxVolume;
            if (sfxVolumeVal) sfxVolumeVal.textContent = `${Math.round(window.SteampunkSound.sfxVolume * 100)}%`;
            sfxVolumeSlider.addEventListener('input', (e) => {
                window.SteampunkSound.setSfxVolume(e.target.value);
                if (sfxVolumeVal) sfxVolumeVal.textContent = `${Math.round(e.target.value * 100)}%`;
            });
        }

        window.addEventListener('lanovel:ambient-changed', updateAmbientDrawerUI);
        updateAmbientDrawerUI();
    }

    function updateAmbientDrawerUI() {
        if (!window.SteampunkSound) return;
        const currentTrack = window.SteampunkSound.getAmbientTrack();
        const labels = {
            none: '꺼짐',
            rain: '심야 빗소리',
            fireplace: '벽난로 장작',
            library: '서재 앰비언트'
        };
        if (ambientTrackStatus) {
            ambientTrackStatus.textContent = labels[currentTrack] || '꺼짐';
        }
        document.querySelectorAll('.ambient-chip').forEach(chip => {
            chip.classList.toggle('active', chip.dataset.ambient === currentTrack);
        });
        if (ambientSoundBtn) {
            ambientSoundBtn.classList.toggle('active', currentTrack !== 'none');
        }
    }

    // Window Resize Handling
    let resizeTimer;
    let lastWindowWidth = window.innerWidth;
    window.addEventListener('resize', () => {
        // 1. Never repaginate while an editing session is in progress (keyboard appearance triggers resize!)
        if (document.querySelector('.translation-item.editing')) {
            return;
        }

        // 2. On mobile devices, virtual keyboard or address bar toggle changes height only.
        // We only want to repaginate if viewport width actually changed (e.g. screen orientation change).
        if (window.innerWidth === lastWindowWidth) {
            return;
        }
        lastWindowWidth = window.innerWidth;

        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(() => {
            if (prefs.mode === 'paging') repaginateAndRender();
        }, 250);
    });

    // --- Start ---
    initAmbientSoundUI();
    loadPreferences();
    await loadBook();
});
