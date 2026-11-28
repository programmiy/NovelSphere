import { describe, expect, it } from 'vitest';
import { computeNextTwoStateScheme } from '../fx/theme.svelte';

describe('computeNextTwoStateScheme', () => {
  it('removes override (returns system) when target matches OS scheme', () => {
    expect(computeNextTwoStateScheme('light', 'dark')).toBe('system');
    expect(computeNextTwoStateScheme('dark', 'light')).toBe('system');
  });

  it('stores literal override when target differs from OS scheme', () => {
    expect(computeNextTwoStateScheme('dark', 'dark')).toBe('light');
    expect(computeNextTwoStateScheme('light', 'light')).toBe('dark');
  });
});
