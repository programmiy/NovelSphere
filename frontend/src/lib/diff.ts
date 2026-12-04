export interface DiffSegment {
  type: 'equal' | 'add' | 'del';
  text: string;
}

const MAX_LCS_TOKENS = 220;

function tokenizeForDiff(text: string): string[] {
  if (!text) return [];
  const rawTokens = text.match(/\s+|[^\s]+/g) ?? [text];
  // 공백이 거의 없는 긴 장문은 4자 단위 청크로 세분화해 단어 단위 비교 품질 확보
  const out: string[] = [];
  for (const tok of rawTokens) {
    if (tok.length > 12 && !/^\s+$/.test(tok)) {
      const chars = Array.from(tok);
      for (let i = 0; i < chars.length; i += 4) {
        out.push(chars.slice(i, i + 4).join(''));
      }
    } else {
      out.push(tok);
    }
  }
  return out;
}

function mergeSegments(raw: DiffSegment[]): DiffSegment[] {
  const merged: DiffSegment[] = [];
  for (const seg of raw) {
    if (!seg.text) continue;
    const prev = merged[merged.length - 1];
    if (prev && prev.type === seg.type) {
      prev.text += seg.text;
    } else {
      merged.push({ type: seg.type, text: seg.text });
    }
  }
  return merged;
}

/**
 * 재번역 또는 편집 전후 문자열을 토큰 단위 LCS로 비교해 인라인 Diff 세그먼트 배열을 반환합니다.
 * 토큰 수가 MAX_LCS_TOKENS를 초과하면 공통 접두/접미사 분할 폴백으로 O(N) 성능을 보장합니다.
 */
export function computeInlineDiff(before: string, after: string): DiffSegment[] {
  const aStr = before ?? '';
  const bStr = after ?? '';
  if (aStr === bStr) {
    return aStr ? [{ type: 'equal', text: aStr }] : [];
  }
  if (!aStr) return [{ type: 'add', text: bStr }];
  if (!bStr) return [{ type: 'del', text: aStr }];

  const a = tokenizeForDiff(aStr);
  const b = tokenizeForDiff(bStr);

  // 공통 접두사/접미사 트리밍
  let prefixLen = 0;
  const minLen = Math.min(a.length, b.length);
  while (prefixLen < minLen && a[prefixLen] === b[prefixLen]) {
    prefixLen++;
  }

  let suffixLen = 0;
  while (
    suffixLen < minLen - prefixLen &&
    a[a.length - 1 - suffixLen] === b[b.length - 1 - suffixLen]
  ) {
    suffixLen++;
  }

  const midA = a.slice(prefixLen, a.length - suffixLen);
  const midB = b.slice(prefixLen, b.length - suffixLen);

  const raw: DiffSegment[] = [];
  if (prefixLen > 0) {
    raw.push({ type: 'equal', text: a.slice(0, prefixLen).join('') });
  }

  if (midA.length === 0 && midB.length > 0) {
    raw.push({ type: 'add', text: midB.join('') });
  } else if (midB.length === 0 && midA.length > 0) {
    raw.push({ type: 'del', text: midA.join('') });
  } else if (midA.length > MAX_LCS_TOKENS || midB.length > MAX_LCS_TOKENS) {
    if (midA.length > 0) raw.push({ type: 'del', text: midA.join('') });
    if (midB.length > 0) raw.push({ type: 'add', text: midB.join('') });
  } else if (midA.length > 0 && midB.length > 0) {
    const m = midA.length;
    const n = midB.length;
    const dp: Uint16Array[] = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));

    for (let i = m - 1; i >= 0; i--) {
      for (let j = n - 1; j >= 0; j--) {
        if (midA[i] === midB[j]) {
          dp[i][j] = dp[i + 1][j + 1] + 1;
        } else {
          dp[i][j] = dp[i + 1][j] >= dp[i][j + 1] ? dp[i + 1][j] : dp[i][j + 1];
        }
      }
    }

    let i = 0;
    let j = 0;
    while (i < m && j < n) {
      if (midA[i] === midB[j]) {
        raw.push({ type: 'equal', text: midA[i] });
        i++;
        j++;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        raw.push({ type: 'del', text: midA[i] });
        i++;
      } else {
        raw.push({ type: 'add', text: midB[j] });
        j++;
      }
    }
    while (i < m) {
      raw.push({ type: 'del', text: midA[i++] });
    }
    while (j < n) {
      raw.push({ type: 'add', text: midB[j++] });
    }
  }

  if (suffixLen > 0) {
    raw.push({ type: 'equal', text: a.slice(a.length - suffixLen).join('') });
  }

  return mergeSegments(raw);
}
