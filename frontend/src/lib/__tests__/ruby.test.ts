import { describe, expect, it } from 'vitest';
import { escapeHtml, renderHighlightedRubyHtml, renderNovelRubyHtml } from '../ruby';

describe('renderNovelRubyHtml', () => {
  it('escapes untrusted HTML while preserving plain text', () => {
    expect(escapeHtml('<script>alert(1)</script>')).toBe('&lt;script&gt;alert(1)&lt;/script&gt;');
    expect(renderNovelRubyHtml('<img src=x onerror=alert(1)>')).toBe(
      '&lt;img src=x onerror=alert(1)&gt;'
    );
  });

  it('renders pipe + angle ruby syntax into top <ruby>', () => {
    const html = renderNovelRubyHtml('｜魔法《마법》을 쓴다');
    expect(html).toContain('<ruby class="novel-ruby">');
    expect(html).toContain('<rt>마법</rt>');
  });

  it('renders bouten emphasis dots into span.novel-bouten', () => {
    const html = renderNovelRubyHtml('그(・)것(・)은');
    expect(html).toContain('<span class="novel-bouten">그<rp>(・)</rp></span>');
  });

  it('does not parse non-ruby Korean particle prefixes as ruby', () => {
    const html = renderNovelRubyHtml('교실에서의《수업》');
    expect(html).not.toContain('<ruby');
    expect(html).toContain('교실에서의《수업》');
  });
});

describe('renderHighlightedRubyHtml', () => {
  it('highlights search query outside html tags, <rt>, and <rp>', () => {
    const html = renderHighlightedRubyHtml('｜魔法《마법》과 novel-ruby 마법', 'novel');
    expect(html).toContain('class="novel-ruby"');
    expect(html).toContain('<mark class="search-mark">novel</mark>-ruby');

    const rubyBaseMatch = renderHighlightedRubyHtml('｜魔法《마법》의 魔法', '魔法');
    expect(rubyBaseMatch).toContain('<mark class="search-mark">魔法</mark><rp>《</rp><rt>마법</rt>');
    expect(rubyBaseMatch).toContain('의 <mark class="search-mark">魔法</mark>');
  });

  it('does not highlight inside <rt> furigana text', () => {
    const html = renderHighlightedRubyHtml('｜漢字《かんじ》', 'かんじ');
    expect(html).toBe(
      '<ruby class="novel-ruby"><rp>｜</rp>漢字<rp>《</rp><rt>かんじ</rt><rp>》</rp></ruby>'
    );
  });

  it('keeps XSS payloads safely escaped during highlight', () => {
    const html = renderHighlightedRubyHtml('text <script>alert(1)</script>', '<script>');
    expect(html).not.toContain('<script>');
    expect(html).toContain('<mark class="search-mark">&lt;script&gt;</mark>');
  });
});
