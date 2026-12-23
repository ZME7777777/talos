import { Plus } from 'lucide-react';
import { useImperativeHandle, useLayoutEffect, useRef, useState, type Ref } from 'react';
import { randomId } from '../../api/client';
import type { AgentAttachment, AgentConversationAnnotation, AgentConversationReference, AgentWorkspaceReference } from '../../types';
import { AgentComposerInput, type ComposerSuggestion } from './AgentComposerInput';
import { ComposerResources, type PendingFile } from './ComposerResources';
import {
  CONVERSATION_REFERENCE_TRANSFER_TYPE, WORKSPACE_FILE_TRANSFER_TYPE, transferredConversationReference,
  transferredFiles, transferredWorkspacePaths, type ComposerHandle,
} from './agentComposerInputUtils';

export interface RewriteMessage {
  eventId: string;
  content: string;
  attachments: AgentAttachment[];
  references: AgentConversationReference[];
  workspaceReferences: AgentWorkspaceReference[];
  annotations: AgentConversationAnnotation[];
}

export interface WorkspacePickerTarget {
  selected: AgentWorkspaceReference[];
  apply: (items: AgentWorkspaceReference[]) => void;
}

export interface RewriteHandle {
  addAnnotation: (annotation: AgentConversationAnnotation) => void;
  drop: (transfer: DataTransfer) => void;
  addReference: (reference: AgentConversationReference) => void;
}

export interface RewriteOptions {
  editorRef: Ref<RewriteHandle>;
  suggestions: ComposerSuggestion[];
  upload?: (file: File, progress: (percent: number) => void) => Promise<AgentAttachment>;
  discard?: (path: string) => Promise<void>;
  imageUrl?: (item: AgentAttachment) => string | undefined;
  pickWorkspace?: (target: WorkspacePickerTarget) => void;
  manageCapabilities?: () => void;
  onDropEnd?: () => void;
  submit: (message: RewriteMessage) => void;
}

export function RewriteComposer({ initial, bindingId, options, busy, onCancel, onPreview, onOpenReference, onPreviewWorkspace, onLocate }: {
  initial: RewriteMessage;
  bindingId?: string;
  options: RewriteOptions;
  busy: boolean;
  onCancel: () => void;
  onPreview?: (item: AgentAttachment) => void;
  onOpenReference: (item: AgentConversationReference) => void;
  onPreviewWorkspace?: (item: AgentWorkspaceReference) => void;
  onLocate: (annotation: AgentConversationAnnotation) => void;
}) {
  const form = useRef<HTMLFormElement>(null);
  const input = useRef<ComposerHandle>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState(initial);
  const [pending, setPending] = useState<PendingFile[]>([]);
  const uploads = useRef(new Map<string, PendingFile>());
  // Only files uploaded by this edit can be discarded. History still owns the originals.
  const newFiles = useRef(new Set<string>());
  const discard = useRef(options.discard);
  const { content, attachments, references, workspaceReferences, annotations } = draft;
  const canSubmit = !busy && !pending.length && Boolean(
    content.trim() || attachments.length || references.length || workspaceReferences.length || annotations.length,
  );
  useLayoutEffect(() => {
    const element = form.current;
    if (!element) return;
    const viewport = element.closest<HTMLElement>('.conversation-surface');
    const textarea = element.querySelector('textarea');
    textarea?.focus({ preventScroll: true });
    textarea?.setSelectionRange(textarea.value.length, textarea.value.length);
    const reveal = () => {
      if (!viewport) return;
      const box = element.getBoundingClientRect();
      const bounds = viewport.getBoundingClientRect();
      if (box.bottom > bounds.bottom - 8) viewport.scrollTop += box.bottom - bounds.bottom + 8;
      else if (box.top < bounds.top + 8 && box.height + 16 <= bounds.height) viewport.scrollTop += box.top - bounds.top - 8;
    };
    reveal();
    const observer = new ResizeObserver(reveal);
    observer.observe(element);
    const active = uploads.current;
    const files = newFiles.current;
    const cleanup = discard.current;
    return () => {
      observer.disconnect();
      active.forEach(item => { if (item.previewUrl) URL.revokeObjectURL(item.previewUrl); });
      active.clear();
      files.forEach(path => void cleanup?.(path).catch(() => undefined));
      files.clear();
    };
  }, []);

  function removePending(id: string) {
    const item = uploads.current.get(id);
    if (item?.previewUrl) URL.revokeObjectURL(item.previewUrl);
    uploads.current.delete(id);
    setPending([...uploads.current.values()]);
  }
  async function upload(file: File) {
    if (!options.upload || busy) return;
    const id = randomId();
    const previewUrl = file.type.startsWith('image/') ? URL.createObjectURL(file) : undefined;
    const update = (progress: number, state: PendingFile['state'] = 'uploading') => {
      uploads.current.set(id, { id, file, previewUrl, progress, state });
      setPending([...uploads.current.values()]);
    };
    update(0);
    try {
      const added = await options.upload(file, progress => { if (uploads.current.has(id)) update(progress); });
      if (!uploads.current.has(id)) {
        void discard.current?.(added.path).catch(() => undefined);
        return;
      }
      removePending(id);
      newFiles.current.add(added.path);
      setDraft(current => ({ ...current, attachments: [...current.attachments, added] }));
    } catch {
      if (uploads.current.has(id)) update(100, 'failed');
    }
  }
  function drop(transfer: DataTransfer) {
    if (busy) return;
    const reference = transferredConversationReference(transfer);
    const paths = transferredWorkspacePaths(transfer);
    if (reference) setDraft(current => current.references.some(item => item.source_binding_id === reference.bindingId && !item.event_id)
      ? current : { ...current, references: [...current.references, {
        source_binding_id: reference.bindingId, event_id: '', kind: 'conversation', title: reference.title, content: reference.title,
      }] });
    if (paths.length) setDraft(current => ({
      ...current, workspaceReferences: [...current.workspaceReferences, ...paths.filter(path => !current.workspaceReferences.some(item => item.path === path))
        .map(path => ({ path, kind: 'file' as const, display_name: path.split('/').pop() || path }))],
    }));
    transferredFiles(transfer).forEach(upload);
  }
  useImperativeHandle(options.editorRef, () => ({
    addReference: item => {
      if (!busy) setDraft(current => ({ ...current, references: [...current.references, item] }));
    },
    addAnnotation: item => {
      if (busy) return;
      setDraft(current => ({ ...current, annotations: [...current.annotations, item] }));
      requestAnimationFrame(() => form.current?.scrollIntoView({ block: 'nearest' }));
    },
    drop,
  }));
  function submit() {
    if (!canSubmit || uploads.current.size) return;
    newFiles.current.clear();
    options.submit(draft);
  }
  const accepts = (transfer: DataTransfer) => transfer.types.some(value =>
    value === 'Files' || value === WORKSPACE_FILE_TRANSFER_TYPE || value === CONVERSATION_REFERENCE_TRANSFER_TYPE);
  return <form ref={form} className="agent-composer conversation-message-edit" onSubmit={event => { event.preventDefault(); submit(); }}
    onKeyDown={event => {
      if (event.defaultPrevented || event.key !== 'Escape' || event.nativeEvent.isComposing || event.keyCode === 229) return;
      event.preventDefault();
      event.stopPropagation();
      if (!busy) onCancel();
    }}
    onDragOver={event => { if (accepts(event.dataTransfer)) event.preventDefault(); }}
    onDrop={event => {
      if (!accepts(event.dataTransfer)) return;
      event.preventDefault();
      event.stopPropagation();
      options.onDropEnd?.();
      drop(event.dataTransfer);
    }}>
    <AgentComposerInput ref={input} ariaLabel="编辑已发送消息" inline initialDraft={initial.content}
      scope={initial.eventId} suggestions={options.suggestions} disabled={busy} placeholder="编辑已发送消息…"
      onDraftChange={(_, value) => setDraft(current => ({ ...current, content: value }))}
      onPaste={event => {
        const files = transferredFiles(event.clipboardData);
        if (!options.upload || !files.length) return;
        event.preventDefault();
        files.forEach(upload);
      }}
      onSubmit={submit} onDirectSubmit={submit} onManageCapabilities={options.manageCapabilities}
      onWorkspaceReferenceSelected={options.pickWorkspace && (() => options.pickWorkspace?.({
        selected: workspaceReferences,
        apply: items => setDraft(current => ({ ...current, workspaceReferences: items })),
      }))}/>
    <ComposerResources inline bindingId={bindingId} attachments={attachments} pending={pending}
      onRetry={id => { const item = uploads.current.get(id); if (item) { removePending(id); void upload(item.file); } }}
      onRemovePending={removePending} imageUrl={options.imageUrl} onPreview={onPreview}
      onInsert={value => input.current?.insert(value)}
      onRemoveAttachment={item => {
        if (newFiles.current.delete(item.path)) void discard.current?.(item.path).catch(() => undefined);
        setDraft(current => ({ ...current, attachments: current.attachments.filter(candidate => candidate !== item) }));
      }}
      references={references} onOpenReference={onOpenReference}
      onRemoveReference={index => setDraft(current => ({ ...current, references: current.references.filter((_, i) => index !== i) }))}
      workspaceReferences={workspaceReferences} onPreviewWorkspace={onPreviewWorkspace}
      onRemoveWorkspace={item => setDraft(current => ({ ...current, workspaceReferences: current.workspaceReferences.filter(candidate => candidate !== item) }))}
      annotations={annotations} onLocate={onLocate}
      onRemoveAnnotation={item => setDraft(current => ({ ...current, annotations: current.annotations.filter(candidate => candidate.id !== item.id) }))}
      onUpdate={(item, comment) => setDraft(current => ({ ...current, annotations: current.annotations.map(candidate => candidate.id === item.id ? { ...candidate, comment: comment.trim() } : candidate) }))}/>
    <footer>
      <div className="agent-composer-context">
        {options.upload && <><input ref={picker} aria-label="上传附件" type="file" multiple hidden onChange={event => {
          Array.from(event.currentTarget.files ?? []).forEach(upload);
          event.currentTarget.value = '';
        }}/><button type="button" aria-label="添加附件" disabled={busy} onClick={() => picker.current?.click()}><Plus size={17}/></button></>}
      </div>
      <div className="agent-composer-actions">
        <button type="button" disabled={busy} onClick={onCancel}>取消</button>
        <button type="submit" disabled={!canSubmit}>重新思考</button>
      </div>
    </footer>
  </form>;
}
