import { diffLines } from 'diff';
import type { OpenHandsConversationEvent } from '../../types';

export type FileChangeLineKind = 'context' | 'addition' | 'deletion';

export interface FileChangeLine {
  kind: FileChangeLineKind;
  text: string;
  oldLine?: number;
  newLine?: number;
}

export interface WorkspaceFileChange {
  id: string;
  path: string;
  before: string;
  after: string;
  additions: number;
  deletions: number;
  lines: FileChangeLine[];
  /** Only complete editor observations can serve as endpoints of a net diff. */
  snapshot?: { first: string; last: string };
  tooComplex?: boolean;
  contentUnavailable?: boolean;
}

function normalizedWorkspacePath(path: string): string {
  return path
    .replace(/\\/g, '/')
    .replace(/^\/runtime\/workspace\/project\/?/, '')
    .replace(/^\.\//, '')
    .replace(/^\/+/, '')
    .replace(/\/+$/, '');
}

/** Render an OpenHands event path relative to the active workspace scope. */
export function workspaceRelativePath(path: string, workingDirectory?: string | null): string {
  const candidate = normalizedWorkspacePath(path);
  const root = workingDirectory ? normalizedWorkspacePath(workingDirectory) : '';
  if (root && candidate === root) return '.';
  if (root && candidate.startsWith(`${root}/`)) return `./${candidate.slice(root.length + 1)}`;
  // OpenHands tool observations can be relative to the shared project root
  // while the active conversation is scoped to a user worktree.  Do not show
  // that implementation prefix in the conversation UI: the meaningful path
  // begins at the worktree contents (normally `repos/`).
  const pathSegments = candidate.split('/');
  if (pathSegments[0] === 'users' && pathSegments.length > 3) return `./${pathSegments.slice(3).join('/')}`;
  return candidate ? `./${candidate}` : '.';
}

/** Replace only the active workspace prefix in a tool command or result. */
export function workspaceRelativeText(value: string, workingDirectory?: string | null): string {
  const normalizedRoot = workingDirectory ? normalizedWorkspacePath(workingDirectory) : '';
  if (!normalizedRoot) return value;
  const prefixes = [
    workingDirectory?.replace(/\/+$/, ''),
    `/runtime/workspace/project/${normalizedRoot}`,
    `/${normalizedRoot}`,
  ].filter((prefix): prefix is string => Boolean(prefix));
  return prefixes.reduce((text, prefix) => text.split(prefix).join('.'), value);
}

type PendingPatch = { id: string; path: string; lines: FileChangeLine[] };
type PendingFileEdit = { id: string; path: string; before: string; after: string };

function detailString(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined;
}

function fileEditorActionChange(event: OpenHandsConversationEvent): PendingFileEdit | undefined {
  if (event.event_type !== 'TOOL_CALL' || event.payload.event_name !== 'FileEditorAction') return undefined;
  const details = event.payload.details ?? {};
  const command = String(details.command ?? '').toLowerCase();
  const path = detailString(details.path);
  if (!path || !['create', 'str_replace', 'insert'].includes(command)) return undefined;
  if (command === 'create') {
    const after = detailString(details.file_text);
    return after === undefined ? undefined : { id: event.id, path, before: '', after };
  }
  const after = detailString(details.new_content) ?? detailString(details.new_str);
  if (after === undefined) return undefined;
  return {
    id: event.id,
    path,
    before: command === 'str_replace' ? detailString(details.old_content) ?? detailString(details.old_str) ?? '' : '',
    after,
  };
}

function editableFileOperation(event: OpenHandsConversationEvent): boolean {
  if (event.event_type !== 'TOOL_RESULT' || event.payload.event_name !== 'FileEditorObservation') return false;
  const details = event.payload.details ?? {};
  if (details.is_error === true) return false;
  return ['create', 'str_replace', 'insert', 'undo_edit'].includes(String(details.command ?? '').toLowerCase());
}

function appliedPatchOperation(event: OpenHandsConversationEvent): boolean {
  if (event.event_type !== 'TOOL_RESULT' || event.payload.event_name !== 'ApplyPatchObservation') return false;
  return event.payload.details?.is_error !== true;
}

function terminalCommand(event: OpenHandsConversationEvent): string | undefined {
  if (event.event_type !== 'TOOL_CALL' || event.payload.event_name !== 'TerminalAction') return undefined;
  return detailString(event.payload.details?.command)?.trim();
}

function successfulTerminalOperation(event: OpenHandsConversationEvent): boolean {
  if (event.event_type !== 'TOOL_RESULT' || event.payload.event_name !== 'TerminalObservation') return false;
  const details = event.payload.details ?? {};
  return details.is_error !== true && details.exit_code === 0;
}

function shellPath(value: string): string | undefined {
  const path = value.trim();
  if (!path || /[\s|&;<>`$*?{}()[\]\\]/.test(path) || path === '-' || path.startsWith('-')) return undefined;
  if (path.split('/').includes('..')) return undefined;
  if (path.startsWith('/') && !path.startsWith('/runtime/workspace/project/')) return undefined;
  return path;
}

function terminalWritePaths(command: string): string[] {
  // Only recognize a single simple command. Shell compound commands and expansion
  // can write arbitrary locations, so they intentionally remain uncounted.
  if (/[|;&`$]/.test(command) || /\r|\n/.test(command)) return [];
  const redirect = /(?:^|\s)(?:\d?>>|\d?>)(?:\s*)([^\s]+)/g;
  const paths = new Set<string>();
  for (let match = redirect.exec(command); match; match = redirect.exec(command)) {
    const path = shellPath(match[1]);
    if (path) paths.add(path);
  }
  if (paths.size) return [...paths];

  const parts = command.trim().split(/\s+/);
  const name = parts[0];
  if (!['touch', 'rm', 'sed', 'cp', 'mv'].includes(name)) return [];
  if (name === 'sed') {
    const match = /^sed\s+-i\S*\s+(?:'[^']*'|"[^"]*"|[^\s]+)\s+([^\s]+)$/.exec(command);
    const path = match ? shellPath(match[1]) : undefined;
    return path ? [path] : [];
  }
  if (parts.length < 2 || parts.slice(1).some(part => part.startsWith('-'))) return [];
  const operands = parts.slice(1).map(shellPath);
  if (operands.some(path => !path)) return [];
  if (name === 'touch' || name === 'rm') return operands as string[];
  return operands.length === 2 ? [(operands as string[])[1]] : [];
}

export function fileChangeLines(beforeText: string, afterText: string): FileChangeLine[] {
  // Myers bounds work by edit distance, so distant small edits stay precise.
  const chunks = diffLines(beforeText, afterText, {
    stripTrailingCr: true,
    // A pure creation/deletion only traverses a single side.
    maxEditLength: beforeText && afterText ? 2_000 : Infinity,
  });
  if (!chunks) return [];
  const lines: FileChangeLine[] = [];
  let oldLine = 1;
  let newLine = 1;
  for (const chunk of chunks) {
    const texts = chunk.value.split('\n');
    if (texts.at(-1) === '') texts.pop();
    for (const text of texts) {
      if (chunk.added) lines.push({ kind: 'addition', text, newLine: newLine++ });
      else if (chunk.removed) lines.push({ kind: 'deletion', text, oldLine: oldLine++ });
      else lines.push({ kind: 'context', text, oldLine: oldLine++, newLine: newLine++ });
    }
  }
  return lines;
}

function patchChanges(event: OpenHandsConversationEvent): PendingPatch[] {
  if (event.event_type !== 'TOOL_CALL' || event.payload.event_name !== 'ApplyPatchAction') return [];
  const patch = detailString(event.payload.details?.patch);
  if (!patch) return [];
  const changes: PendingPatch[] = [];
  let current: PendingPatch | undefined;
  for (const rawLine of patch.replace(/\r\n/g, '\n').split('\n')) {
    const match = /^\*\*\* (?:Update|Add|Delete) File: (.+)$/.exec(rawLine);
    if (match) {
      current = { id: `${event.id}:${match[1]}`, path: match[1], lines: [] };
      changes.push(current);
      continue;
    }
    if (!current || rawLine.startsWith('***') || rawLine.startsWith('@@')) continue;
    if (rawLine.startsWith('+')) current.lines.push({ kind: 'addition', text: rawLine.slice(1) });
    else if (rawLine.startsWith('-')) current.lines.push({ kind: 'deletion', text: rawLine.slice(1) });
    else if (rawLine.startsWith(' ')) current.lines.push({ kind: 'context', text: rawLine.slice(1) });
  }
  return changes.filter(change => change.lines.some(line => line.kind !== 'context'));
}

function numberPatchLines(lines: FileChangeLine[]): FileChangeLine[] {
  let oldLine = 1;
  let newLine = 1;
  return lines.map(line => {
    if (line.kind === 'addition') return { ...line, newLine: newLine++ };
    if (line.kind === 'deletion') return { ...line, oldLine: oldLine++ };
    return { ...line, oldLine: oldLine++, newLine: newLine++ };
  });
}

export function changeFromSnapshot(change: PendingFileEdit): WorkspaceFileChange {
  const lines = fileChangeLines(change.before, change.after);
  return {
    ...change,
    ...(lines.length === 0 && change.before !== change.after ? { tooComplex: true, contentUnavailable: true } : {}),
    additions: lines.filter(line => line.kind === 'addition').length,
    deletions: lines.filter(line => line.kind === 'deletion').length,
    lines,
  };
}

function appendChange(changes: Map<string, WorkspaceFileChange>, change: WorkspaceFileChange) {
  const existing = changes.get(change.path);
  if (!existing) {
    changes.set(change.path, change);
    return;
  }
  if (existing.snapshot && change.snapshot) {
    // Wait until all observations have been seen to diff the two endpoints.
    changes.set(change.path, {
      ...change,
      id: existing.id,
      before: existing.before,
      snapshot: { first: existing.snapshot.first, last: change.snapshot.last },
      contentUnavailable: existing.contentUnavailable || change.contentUnavailable,
    });
    return;
  }
  if (change.contentUnavailable && !change.snapshot) return;
  if (existing.contentUnavailable && !existing.snapshot) {
    changes.set(change.path, { ...change, id: existing.id });
    return;
  }
  // Partial tool edits have no full-file coordinates. Never join their text to
  // an editor snapshot or interpret two disconnected edits as a replacement.
  if (existing.snapshot || change.snapshot) {
    changes.set(change.path, { ...terminalChange(existing.id, change.path), id: existing.id });
    return;
  }
  const lines: FileChangeLine[] = [...existing.lines, { kind: 'context', text: '⋯' }, ...change.lines];
  changes.set(change.path, {
    ...change,
    id: existing.id,
    before: existing.before,
    additions: existing.additions + change.additions,
    deletions: existing.deletions + change.deletions,
    lines,
  });
}

function terminalChange(id: string, path: string): WorkspaceFileChange {
  return {
    id: `${id}:${path}`,
    path,
    before: '',
    after: '',
    additions: 0,
    deletions: 0,
    lines: [],
    contentUnavailable: true,
  };
}

export function workspaceFileChanges(events: OpenHandsConversationEvent[]): WorkspaceFileChange[] {
  const patchActions = new Map<string, PendingPatch[]>();
  const fileEditorActions = new Map<string, PendingFileEdit>();
  const terminalActions = new Map<string, string>();
  const changesByPath = new Map<string, WorkspaceFileChange>();

  // Live frames and restored event windows are allowed to arrive out of order.
  // Index every action before matching successful observations, so a result that
  // precedes its action in this render is reconciled once both are available.
  for (const event of events) {
    const patches = patchChanges(event);
    if (patches.length) patchActions.set(event.id, patches);
    const fileEditorChange = fileEditorActionChange(event);
    if (fileEditorChange) {
      for (const id of [event.id, detailString(event.payload.action_id), detailString(event.payload.tool_call_id)]) {
        if (id) fileEditorActions.set(id, fileEditorChange);
      }
    }
    const command = terminalCommand(event);
    if (command) {
      for (const id of [event.id, detailString(event.payload.action_id), detailString(event.payload.tool_call_id)]) {
        if (id) terminalActions.set(id, command);
      }
    }
  }

  for (const event of events) {
    if (appliedPatchOperation(event)) {
      const actionId = detailString(event.payload.action_id);
      for (const patchChange of actionId ? patchActions.get(actionId) ?? [] : []) {
        const lines = numberPatchLines(patchChange.lines);
        appendChange(changesByPath, {
          id: patchChange.id,
          path: patchChange.path,
          before: lines.filter(line => line.kind !== 'addition').map(line => line.text).join('\n'),
          after: lines.filter(line => line.kind !== 'deletion').map(line => line.text).join('\n'),
          additions: lines.filter(line => line.kind === 'addition').length,
          deletions: lines.filter(line => line.kind === 'deletion').length,
          lines,
        });
      }
    }
    if (successfulTerminalOperation(event)) {
      const command = [detailString(event.payload.action_id), detailString(event.payload.tool_call_id), detailString(event.payload.parent_id)]
        .filter((id): id is string => Boolean(id))
        .map(id => terminalActions.get(id))
        .find((value): value is string => Boolean(value));
      if (command) terminalWritePaths(command).forEach(path => appendChange(changesByPath, terminalChange(event.id, path)));
    }
    if (!editableFileOperation(event)) continue;
    const details = event.payload.details ?? {};
    const path = detailString(details.path);
    const after = detailString(details.new_content);
    const before = details.command === 'create' ? '' : detailString(details.old_content);
    if (path && before !== undefined && after !== undefined) {
      const truncated = details.snapshot_truncated === true || (details.snapshot_truncated === undefined
        && (before.length >= 20_000 || after.length >= 20_000));
      appendChange(changesByPath, {
        id: event.id, path, before, after, lines: [], additions: 0, deletions: 0,
        snapshot: { first: event.id, last: event.id },
        contentUnavailable: truncated,
      });
      continue;
    }
    const actionId = detailString(event.payload.action_id);
    const toolCallId = detailString(event.payload.tool_call_id);
    const parentId = detailString(event.payload.parent_id);
    const actionChange = [actionId, toolCallId, parentId]
      .filter((id): id is string => Boolean(id))
      .map(id => fileEditorActions.get(id))
      .find((change): change is PendingFileEdit => Boolean(change));
    if (actionChange) appendChange(changesByPath, changeFromSnapshot(actionChange));
  }
  return [...changesByPath.values()].map(change => change.snapshot && !change.contentUnavailable
    ? changeFromSnapshot(change)
    : change).filter(change => (
    change.contentUnavailable || change.additions > 0 || change.deletions > 0
  ));
}
