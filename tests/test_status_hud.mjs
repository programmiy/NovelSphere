import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  computeStatusDiff,
  detectNumericDrift,
  detectStatusBlocks,
} from '../server/static/status_hud.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const fixturePath = path.resolve(__dirname, 'fixtures', 'status_window_vectors.json');
const vectors = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));

test('JS status_hud matches all block vectors', () => {
  for (const c of vectors.block_cases) {
    const blocks = detectStatusBlocks(c.rows);
    assert.equal(blocks.length, c.expected_blocks.length, `${c.name}: block count mismatch`);

    blocks.forEach((blk, idx) => {
      const exp = c.expected_blocks[idx];
      assert.equal(blk.framed, exp.framed, `${c.name}[${idx}].framed`);
      assert.equal(blk.kind, exp.kind, `${c.name}[${idx}].kind`);
      assert.equal(blk.entity_key, exp.entity_key, `${c.name}[${idx}].entity_key`);
      assert.equal(blk.start_pid, exp.start_pid, `${c.name}[${idx}].start_pid`);
      assert.equal(blk.end_pid, exp.end_pid, `${c.name}[${idx}].end_pid`);
      assert.equal(blk.rows.length, exp.row_count, `${c.name}[${idx}].row_count`);
      if (exp.chat_mode !== undefined) {
        assert.equal(blk.chat_mode, exp.chat_mode, `${c.name}[${idx}].chat_mode`);
      }

      for (const [sk, sv] of Object.entries(exp.expected_stats || {})) {
        assert.equal(blk.stats_map[sk], sv, `${c.name}[${idx}].stats_map[${sk}]`);
      }
      for (const lk of exp.list_keys_subset || []) {
        assert.ok(Object.hasOwn(blk.list_map, lk), `${c.name}[${idx}].list_map missing ${lk}`);
      }
    });
  }
});

test('JS status_hud matches all numeric drift vectors', () => {
  for (const c of vectors.numeric_drift_cases) {
    const res = detectNumericDrift(c.original, c.translated);
    assert.equal(res.has_drift, c.expected_has_drift, c.name);
    if (c.expected_original_numbers) {
      assert.deepEqual(res.original_numbers, c.expected_original_numbers, c.name);
    }
    if (c.expected_translated_numbers) {
      assert.deepEqual(res.translated_numbers, c.expected_translated_numbers, c.name);
    }
  }
});

test('JS status_hud matches all diff vectors', () => {
  for (const c of vectors.diff_cases) {
    const pb = detectStatusBlocks(c.prev_rows)[0];
    const cb = detectStatusBlocks(c.curr_rows)[0];
    const diff = computeStatusDiff(pb, cb, '제1화', 0);
    assert.equal(diff.has_previous, true);
    assert.equal(diff.has_changes, c.expected_has_changes);

    const byKey = new Map(diff.entries.map((e) => [e.key, e]));
    for (const expE of c.expected_entries) {
      const got = byKey.get(expE.key);
      assert.ok(got, `missing diff entry ${expE.key}`);
      assert.equal(got.kind, expE.kind);
      assert.equal(got.prev, expE.prev);
      assert.equal(got.curr, expE.curr);
      assert.equal(got.direction, expE.direction);
      if (expE.delta !== undefined) assert.equal(got.delta, expE.delta);
    }
    for (const sk of c.expected_added_skills || []) {
      assert.ok(diff.added_skills.includes(sk), `missing added skill ${sk}`);
    }
    for (const sk of c.expected_removed_skills || []) {
      assert.ok(diff.removed_skills.includes(sk), `missing removed skill ${sk}`);
    }
  }
});
