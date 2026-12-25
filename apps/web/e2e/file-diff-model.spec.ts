import { expect, test } from '@playwright/test';
import { diffInlineRanges, gitDiffIsLineEndingOnly, gitDiffLines, gitDiffPageLines, intralineDiff, splitDiffRows } from '../src/components/fileDiffModel';
import { fileChangeLines, workspaceFileChanges } from '../src/components/agent-session/fileChanges';
import type { OpenHandsConversationEvent } from '../src/types';

const changedText = (before: string, after: string) => {
  const ranges = intralineDiff(before, after);
  return {
    before: ranges.before.map(range => before.slice(range.start, range.end)),
    after: ranges.after.map(range => after.slice(range.start, range.end)),
  };
};

test('intraline edits isolate appended numbers, replacements, separate islands and whitespace', () => {
  expect(changedText('发布 1123', '发布 1123123')).toEqual({ before: [], after: ['123'] });
  expect(changedText("print('old')", "print('new')")).toEqual({ before: ['old'], after: ['new'] });
  expect(changedText('foo = 10; bar = 20;', 'foo = 90; bar = 30;')).toEqual({ before: ['1', '2'], after: ['9', '3'] });
  expect(changedText('  value\t', '    value ')).toEqual({ before: ['\t'], after: ['  ', ' '] });
  expect(changedText('remove this', '')).toEqual({ before: ['remove this'], after: [] });
  expect(changedText('same', 'same')).toEqual({ before: [], after: [] });
});

test('intraline offsets preserve Unicode characters and bound work on huge replacements', () => {
  expect(changedText('中文😀说明旧', '中文😁说明新')).toEqual({ before: ['😀', '旧'], after: ['😁', '新'] });
  expect(changedText(`prefix${'a'.repeat(20_000)}suffix`, `prefix${'b'.repeat(20_000)}suffix`)).toEqual({ before: ['a'.repeat(20_000)], after: ['b'.repeat(20_000)] });
});

test('intraline alignment excludes context, unpaired lines and separate Git hunks', () => {
  const lines = gitDiffLines('@@ -1,3 +1,3 @@\n same\n-old\n+new\n+extra\n@@ -10 +10 @@\n-unpaired\n@@ -20 +20 @@\n+separate\n');
  const ranges = diffInlineRanges(splitDiffRows(lines, (previous, next) => previous.hunk !== next.hunk));
  expect([...ranges.keys()]).toEqual([1, 2]);
  expect(ranges.get(1)).toEqual([{ start: 0, end: 3 }]);
  expect(ranges.get(2)).toEqual([{ start: 0, end: 3 }]);
});

test('identifies a full-file CRLF/LF normalization without hiding real edits', () => {
  const lineEndingOnly = gitDiffLines('@@ -1,2 +1,2 @@\n-one\r\n-two\r\n+one\n+two\n');
  expect(gitDiffIsLineEndingOnly(lineEndingOnly)).toBe(true);

  const withContentEdit = gitDiffLines('@@ -1,2 +1,2 @@\n-one\r\n-two\r\n+one\n+changed\n');
  expect(gitDiffIsLineEndingOnly(withContentEdit)).toBe(false);
});

function edit(id: string, before: string, after: string, truncated = false): OpenHandsConversationEvent {
  return { id, event_type: 'TOOL_RESULT', payload: { event_name: 'FileEditorObservation', details: {
    path: 'Demo.java', command: 'str_replace', old_content: before, new_content: after, snapshot_truncated: truncated,
  } } };
}

test('file review compares first and last snapshots once and removes reverted edits', () => {
  const first = edit('one', 'package demo;\na\n', 'package demo;\nb\n');
  const [file] = workspaceFileChanges([first, edit('two', 'package demo;\nb\n', 'package demo;\nc\n')]);
  expect(file.lines.map(line => line.text)).toEqual(['package demo;', 'a', 'c']);
  expect([file.additions, file.deletions]).toEqual([1, 1]);
  expect(workspaceFileChanges([first, edit('undo', 'package demo;\nb\n', 'package demo;\na\n')])).toEqual([]);
});

test('truncated observations retain the endpoint IDs even for identical previews', () => {
  const prefix = 'x'.repeat(20_000);
  const [file] = workspaceFileChanges([edit('first', prefix, prefix, true), edit('last', prefix, prefix, true)]);
  expect(file).toMatchObject({ snapshot: { first: 'first', last: 'last' }, contentUnavailable: true, lines: [] });
});

test('distant changes in a long file preserve intermediate lines', () => {
  const before = Array.from({ length: 500 }, (_, i) => String(i));
  const after = [...before];
  after[10] = 'changed';
  after[490] = 'changed';
  const lines = fileChangeLines(before.join('\n'), after.join('\n'));
  expect(lines.filter(line => line.kind !== 'context')).toHaveLength(4);
  expect(lines.find(line => line.oldLine === 300)).toMatchObject({ kind: 'context', newLine: 300 });
});

test('Git keeps increment and decrement operators inside hunks', () => {
  const lines = gitDiffLines('--- a/file\n+++ b/file\n@@ -1,2 +1,2 @@\n---counter;\n+++counter;\n next();\n');
  expect(lines.map(line => line.text)).toEqual(['--counter;', '++counter;', 'next();']);
  expect(lines[2]).toMatchObject({ oldLine: 2, newLine: 2 });
});

test('a continued Git replacement stays aligned across pages and real hunks stay distinct', () => {
  const lines = gitDiffPageLines([
    { diff: '@@ -1,2 +1,2 @@\n-a\n-b\n' },
    { diff: '@@ -3,0 +1,1 @@\n+c\n', continued_hunk: true },
    { diff: '@@ -3,0 +2,1 @@\n+d\n@@ -90 +90 @@\n-x\n+y\n', continued_hunk: true },
  ]);
  expect(lines).toEqual(gitDiffLines('@@ -1,2 +1,2 @@\n-a\n-b\n+c\n+d\n@@ -90 +90 @@\n-x\n+y\n'));
  expect(splitDiffRows(lines, (a, b) => a.hunk !== b.hunk)).toHaveLength(4);
});


test('a large replacement aligns every split row even across multiple page breaks', () => {
  const lines = gitDiffPageLines([
    { diff: '@@ -1,3200 +1,3200 @@\n' + '-old\n'.repeat(2600) },
    { diff: '@@ -2601,600 +1,2100 @@\n' + '-old\n'.repeat(600) + '+new\n'.repeat(2100), continued_hunk: true },
    { diff: '@@ -3201,0 +2101,1100 @@\n' + '+new\n'.repeat(1100), continued_hunk: true },
  ]);
  const rows = splitDiffRows(lines, (a, b) => a.hunk !== b.hunk);
  expect(rows).toHaveLength(3200);
  expect(rows.at(-1)?.before?.line.oldLine).toBe(3200);
  expect(rows.at(-1)?.after?.line.newLine).toBe(3200);
});
