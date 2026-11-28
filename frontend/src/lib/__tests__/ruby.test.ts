import { describe, expect, it } from 'vitest';
import { escapeHtml, renderNovelRubyHtml } from '../ruby';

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
