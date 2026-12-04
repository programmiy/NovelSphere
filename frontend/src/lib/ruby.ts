export const JAPANESE_REGEX = /[\u3040-\u309f\u30a0-\u30fa\u30fd-\u30ff\u4e00-\u9faf\u3400-\u4dbf]/;

const HTML_ESCAPE_MAP: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#039;',
};

export function escapeHtml(str: string | null | undefined): string {
  if (!str) return '';
  return String(str).replace(/[&<>"']/g, (ch) => HTML_ESCAPE_MAP[ch] ?? ch);
}

export function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

const BOUTEN_PURE_RE = /^\s*[・·•丶﹅][・·•丶﹅\s]*$/;

function splitGroupedBoutenBase(base: string, dotCount: number): { prefix: string; emph: string } {
  const chars = Array.from(base);
  if (chars.length <= dotCount || (/[가-힣]/.test(base) && chars.length <= dotCount + 1)) {
    return { prefix: '', emph: base };
  }
  return {
    prefix: chars.slice(0, chars.length - dotCount).join(''),
    emph: chars.slice(chars.length - dotCount).join(''),
  };
}

function isLikelyNonRubyAnglePrefix(base: string): boolean {
  if (!base) return true;
  const clean = String(base).trim();
  if (!clean) return true;
  if (/^(?:【[^【】]+】|\[[^\[\]]+\]|『[^『』]+』)$/.test(clean)) {
    return clean.length > 32;
  }
  if (clean.length > 16) return true;
  return /(?:에서의|에게서|으로부터|로부터|한테서|까지도|까지는|부터는|이라고|이라는|라며|라고)$/.test(clean);
}

/**
 * 6대 루비·방점 표기를 상단 <ruby>/<span class="novel-bouten"> HTML로 안전 변환합니다.
 * 모든 입력 세그먼트는 escapeHtml을 거쳐 XSS를 차단합니다.
 */
export function renderNovelRubyHtml(text: string | null | undefined): string {
  if (text === null || text === undefined) return '';
  const str = String(text);
  if (!str) return '';
  if (!/[・·•丶﹅《（(<]/.test(str)) {
    return escapeHtml(str);
  }

  const combinedRegex =
    /((?:[^\s(（]\s*[（(][・·•丶﹅][）)]\s*)+)|(?:((?:【[^|｜《》【】\r\n]{1,20}】|\[[^|｜《》\[\]\r\n]{1,20}\]|『[^|｜《》『』\r\n]{1,20}』|[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ・·]{1,20}))([（(][・·•丶﹅]{2,20}[）)]))|(?:[|｜]((?:【[^|｜《》【】\r\n]{1,40}?】?|\[[^|｜《》\[\]\r\n]{1,40}?\]?|『[^|｜《》『』\r\n]{1,40}?』?|「[^|｜《》「」\r\n]{1,40}?」?|[〈＜<][^|｜《》〈〉＜＞<>\r\n]{1,40}?[〉＞>]?|[（(][^|｜《》（）()\r\n]{1,40}?[）)]?|[^|｜《》\[\]【】「」『』()\r\n]{1,40}?))[ \t]*《([^《》\r\n]+)》)|(?:((?:【[^|｜《》【】\r\n]{1,30}】|\[[^|｜《》\[\]\r\n]{1,30}\]|『[^|｜《》『』\r\n]{1,30}』|(?:[가-힣]{1,10}의[ \t]+)?[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+(?:[・·][가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+)*))《([^《》\r\n]+)》)|(?:((?:【[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}】|『[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}』|[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10}(?:[の・][\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10})*))([（(])([\u3040-\u309F\u30A0-\u30FFー・]{1,24})([）)]))|(?:<ruby[^>]*>\s*(?:<rb[^>]*>)?([^<]+?)(?:<\/rb>)?\s*(?:<rp[^>]*>[^<]*<\/rp>\s*)?<rt[^>]*>([^<]+?)<\/rt>\s*(?:<rp[^>]*>[^<]*<\/rp>\s*)?<\/ruby>)/gi;
  const boutenCharRegex = /([^\s(（])\s*([（(][・·•丶﹅][）)])(\s*)/g;

  let result = '';
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = combinedRegex.exec(str)) !== null) {
    if (match.index > lastIndex) {
      result += escapeHtml(str.substring(lastIndex, match.index));
    }

    if (match[1]) {
      const boutenBlock = match[1];
      let bMatch: RegExpExecArray | null;
      boutenCharRegex.lastIndex = 0;
      while ((bMatch = boutenCharRegex.exec(boutenBlock)) !== null) {
        const ch = bMatch[1];
        const parenDot = bMatch[2];
        const trailingSpace = bMatch[3] || '';
        result += `<span class="novel-bouten">${escapeHtml(ch)}<rp>${escapeHtml(parenDot)}</rp></span>${escapeHtml(trailingSpace)}`;
      }
    } else if (match[2] && match[3]) {
      const dotCount = Array.from(match[3]).length - 2;
      const { prefix, emph } = splitGroupedBoutenBase(match[2], dotCount);
      result += `${escapeHtml(prefix)}<span class="novel-bouten">${escapeHtml(emph)}<rp>${escapeHtml(match[3])}</rp></span>`;
    } else if (match[4] && match[5]) {
      const base = match[4].trim();
      const rt = match[5].trim();
      if (BOUTEN_PURE_RE.test(match[5])) {
        result += `<span class="novel-bouten"><rp>｜</rp>${escapeHtml(base)}<rp>《${escapeHtml(rt)}》</rp></span>`;
      } else {
        result += `<ruby class="novel-ruby"><rp>｜</rp>${escapeHtml(base)}<rp>《</rp><rt>${escapeHtml(rt)}</rt><rp>》</rp></ruby>`;
      }
    } else if (match[6] && match[7]) {
      if (BOUTEN_PURE_RE.test(match[7])) {
        result += `<span class="novel-bouten">${escapeHtml(match[6])}<rp>《${escapeHtml(match[7])}》</rp></span>`;
      } else if (isLikelyNonRubyAnglePrefix(match[6])) {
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
      if (BOUTEN_PURE_RE.test(match[13])) {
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

/**
 * 6대 루비·방점을 안전 변환한 HTML에서 태그/<rt>/<rp> 내부를 건드리지 않고
 * 가시 텍스트 세그먼트에만 검색어 하이라이트(<mark class="search-mark">)를 적용합니다.
 */
export function renderHighlightedRubyHtml(
  text: string | null | undefined,
  query?: string | null
): string {
  const html = renderNovelRubyHtml(text);
  const q = (query ?? '').trim();
  if (!html || !q) return html;

  const escapedQ = escapeRegExp(escapeHtml(q));
  if (!escapedQ) return html;

  const matchRe = new RegExp(`(${escapedQ})`, 'gi');
  const parts = html.split(/(<rp>[^<]*<\/rp>|<rt>[^<]*<\/rt>|<[^>]+>)/gi);
  for (let i = 0; i < parts.length; i += 2) {
    if (parts[i]) {
      parts[i] = parts[i].replace(matchRe, '<mark class="search-mark">$1</mark>');
    }
  }
  return parts.join('');
}
