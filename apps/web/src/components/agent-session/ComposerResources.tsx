import { FileText, Folder, Quote } from 'lucide-react';
import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react';
import type { AgentAttachment, AgentConversationAnnotation, AgentConversationReference, AgentWorkspaceReference } from '../../types';
import { annotationFileSelection, workspaceReferenceKey } from './conversation-composer';
import { FileTypeIcon } from '../FileTypeIcon';
import { useEscapeClose } from '../useEscapeClose';
import { ViewportPopover } from '../ViewportPopover';

function annotationFileDisplay(annotation: AgentConversationAnnotation): { filename: string; path: string; range: string } | undefined {
  const file = annotationFileSelection(annotation);
  if (!file) return undefined;
  const filename = file.path.split('/').filter(Boolean).at(-1) || file.path;
  const { start_line, start_column, end_line, end_column } = file.selection;
  return {
    filename,
    path: file.path,
    range: `${start_line}:${start_column}–${end_line}:${end_column}`,
  };
}

function annotationReferenceName(annotation: AgentConversationAnnotation, index: number, currentBindingId?: string): string {
  if (annotation.anchor_kind === 'CONVERSATION_TEXT'
    && annotation.anchor.source_binding_id !== currentBindingId
    && typeof annotation.anchor.conversation_title === 'string') return annotation.anchor.conversation_title;
  return annotationFileDisplay(annotation)?.filename ?? `会话引用 ${index + 1}`;
}

function ComposerAnnotationList({ annotations, currentBindingId, initialAnnotations, inline, onLocate, onRemove, onUpdate }: {
  annotations: AgentConversationAnnotation[];
  currentBindingId?: string;
  initialAnnotations: AgentConversationAnnotation[];
  inline?: boolean;
  onLocate: (annotation: AgentConversationAnnotation) => void;
  onRemove: (annotation: AgentConversationAnnotation) => void;
  onUpdate: (annotation: AgentConversationAnnotation, comment: string) => void;
}) {
  const cardRef = useRef<HTMLDivElement>(null);
  const previous = useRef(initialAnnotations);
  const rootRef = useRef<HTMLDivElement>(null);
  const [openedId, setOpenedId] = useState<string>();
  const [editingId, setEditingId] = useState<string>();
  const [comment, setComment] = useState('');
  useEffect(() => {
    const latest = annotations.at(-1);
    const added = latest && !previous.current.some(item => item.id === latest.id);
    previous.current = annotations;
    if (!latest || !added) return;
    setOpenedId(latest.id);
    setEditingId(latest.id);
    setComment(latest.comment);
  }, [annotations]);
  const opened = annotations.find(annotation => annotation.id === openedId);
  const openedIndex = opened ? annotations.findIndex(annotation => annotation.id === opened.id) : -1;
  const openedFile = opened ? annotationFileDisplay(opened) : undefined;
  const closeOpened = useCallback(() => {
    if (opened && editingId === opened.id) onUpdate(opened, comment);
    setEditingId(undefined);
    setOpenedId(undefined);
  }, [comment, editingId, onUpdate, opened]);
  const cancelOpened = useCallback(() => {
    setEditingId(undefined);
    setOpenedId(undefined);
  }, []);
  useEscapeClose(cancelOpened, Boolean(opened));
  useEffect(() => {
    if (!opened) return;
    const closeWhenPointerLeavesCard = (event: PointerEvent) => {
      if (event.target instanceof Node && !rootRef.current?.contains(event.target) && !cardRef.current?.contains(event.target)) closeOpened();
    };
    document.addEventListener('pointerdown', closeWhenPointerLeavesCard, true);
    return () => document.removeEventListener('pointerdown', closeWhenPointerLeavesCard, true);
  }, [closeOpened, opened]);
  if (!annotations.length) return null;
  const card = opened && <article className="agent-composer-annotation-card" role="dialog" aria-label={`${annotationReferenceName(opened, openedIndex, currentBindingId)} 详情`}>
      <header><span>{openedFile ? <FileText size={13}/> : <Quote size={13}/>}{annotationReferenceName(opened, openedIndex, currentBindingId)}</span><button type="button" aria-label="关闭引用并保存评论" onClick={closeOpened}>×</button></header>
      <small title={openedFile?.path}>{openedFile ? `文件内容 · ${openedFile.filename} · ${openedFile.range}` : '会话文本'}</small>
      {typeof opened.anchor.quote === 'string' && opened.anchor.quote && <blockquote>{opened.anchor.quote}</blockquote>}
      {editingId === opened.id ? <textarea className="agent-composer-annotation-comment" aria-label="编辑注释评论" placeholder="可选：写下你的评论…" value={comment} onChange={event => setComment(event.target.value)} onKeyDown={event => {
        if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
        event.preventDefault();
        closeOpened();
      }}/> : <button type="button" className="agent-composer-annotation-comment-display" title="双击编辑评论" onDoubleClick={() => { setComment(opened.comment); setEditingId(opened.id); }}>{opened.comment || '双击添加评论'}</button>}
      <footer><button type="button" onClick={() => { if (editingId === opened.id) onUpdate(opened, comment); onLocate(opened); }}>定位原文</button></footer>
    </article>;
  return <div ref={rootRef} className="agent-composer-annotations" aria-label={`已添加的引用 ${annotations.length} 条`}>
    {annotations.map((annotation, index) => {
      const file = annotationFileDisplay(annotation);
      const referenceName = annotationReferenceName(annotation, index, currentBindingId);
      return <span key={annotation.id} className="agent-conversation-reference">
        <button type="button" className="agent-attachment-open" title={file ? `${file.path} · ${file.range}` : '查看、定位或编辑评论'} aria-expanded={openedId === annotation.id} onClick={() => {
          if (openedId === annotation.id) { closeOpened(); return; }
          closeOpened();
          setComment(annotation.comment);
          setEditingId(undefined);
          setOpenedId(annotation.id);
        }}>{file ? <FileText size={14}/> : <Quote size={14}/>}<em>{file ? `${file.filename} · ${file.range}` : referenceName}</em></button>
        <button type="button" className="agent-attachment-remove" aria-label={`移除${referenceName}`} onClick={() => { setOpenedId(current => current === annotation.id ? undefined : current); setEditingId(current => current === annotation.id ? undefined : current); onRemove(annotation); }}>×</button>
      </span>;
    })}
    {card && inline
      ? <ViewportPopover ref={cardRef} anchor={() => rootRef.current?.querySelector('[aria-expanded="true"]')} placement="top" className="rewrite-annotation-popover">{card}</ViewportPopover>
      : card}
  </div>;
}

export interface PendingFile {
  id: string;
  file: File;
  previewUrl?: string;
  progress: number;
  state: 'uploading' | 'failed';
}

interface ComposerResourcesProps {
  bindingId?: string;
  inline?: boolean;
  attachments: AgentAttachment[];
  pending: PendingFile[];
  onRetry: (id: string) => void;
  onRemovePending: (id: string) => void;
  imageUrl?: (item: AgentAttachment) => string | undefined;
  onPreview?: (item: AgentAttachment) => void;
  onInsert: (value: string) => void;
  onRemoveAttachment: (item: AgentAttachment) => void;
  references: AgentConversationReference[];
  onOpenReference: (item: AgentConversationReference) => void;
  onRemoveReference: (index: number) => void;
  workspaceReferences: AgentWorkspaceReference[];
  onPreviewWorkspace?: (item: AgentWorkspaceReference) => void;
  onRemoveWorkspace: (item: AgentWorkspaceReference) => void;
  annotations: AgentConversationAnnotation[];
  onLocate: (annotation: AgentConversationAnnotation) => void;
  onRemoveAnnotation: (annotation: AgentConversationAnnotation) => void;
  onUpdate: (annotation: AgentConversationAnnotation, comment: string) => void;
}

export function ComposerResources({
  bindingId, inline, attachments, pending, onRetry, onRemovePending, imageUrl, onPreview, onInsert, onRemoveAttachment,
  references, onOpenReference, onRemoveReference, workspaceReferences, onPreviewWorkspace, onRemoveWorkspace,
  annotations, onLocate, onRemoveAnnotation, onUpdate,
}: ComposerResourcesProps) {
  const initialAnnotations = useRef(inline ? annotations : []);
  return <div className="agent-composer-attachments">
    {Boolean(attachments.length || pending.length || references.length || annotations.length) &&
      <div className="agent-attachments" aria-label="已添加的附件和会话引用">
        {attachments.map((item, index) => {
          const url = imageUrl?.(item);
          return <span key={item.path}>
            <button type="button" className="agent-attachment-open" title={`预览附件：${item.filename}`} onClick={() => onPreview?.(item)}>
              {url ? <img src={url} alt=""/> : <FileTypeIcon filename={item.filename} mimeType={item.mime_type} size={16}/>}<em>{item.filename}</em>
            </button>
            <button type="button" className="agent-attachment-alias" aria-label={`引用附件 ${index + 1}`} title={`插入 @附件${index + 1}`} onClick={() => onInsert(`@附件${index + 1}`)}>@</button>
            <button type="button" className="agent-attachment-remove" aria-label={`移除附件 ${item.filename}`} onClick={() => onRemoveAttachment(item)}>×</button>
          </span>;
        })}
        {pending.map(item => <span key={item.id} className={`agent-pending-attachment ${item.state}`} title={item.state === 'failed' ? '附件上传失败，请重试或删除。' : `正在上传 ${item.progress}%`}>
          <span className="agent-attachment-open">
            {item.previewUrl ? <img src={item.previewUrl} alt=""/> : <FileTypeIcon filename={item.file.name} mimeType={item.file.type} size={16}/>}
            <em>{item.file.name}</em>
            {item.state === 'uploading' && <small>{item.progress}%</small>}
            {item.state === 'failed' && <span className="agent-attachment-retry-overlay"><button type="button" onClick={() => onRetry(item.id)}>重试</button></span>}
          </span>
          {item.state === 'uploading' && <i className="agent-attachment-progress" style={{ '--upload-progress': `${item.progress}%` } as CSSProperties}/>}
          <button type="button" className="agent-attachment-remove" aria-label={`移除附件 ${item.file.name}`} onClick={() => onRemovePending(item.id)}>×</button>
        </span>)}
        {references.map((item, index) => <span key={`${item.source_binding_id}:${item.event_id}:${index}`} className="agent-conversation-reference">
          <button type="button" className="agent-attachment-open" title={`打开会话：${item.title ?? item.content}`} onClick={() => onOpenReference(item)}><Quote size={14}/><em>{item.title ?? item.content}</em></button>
          <button type="button" className="agent-attachment-remove" aria-label={`移除会话 ${item.title ?? item.content}`} onClick={() => onRemoveReference(index)}>×</button>
        </span>)}
        <ComposerAnnotationList initialAnnotations={initialAnnotations.current} inline={inline} annotations={annotations} currentBindingId={bindingId} onLocate={onLocate} onRemove={onRemoveAnnotation} onUpdate={onUpdate}/>
      </div>}
    {workspaceReferences.length > 0 && <div className="agent-attachments agent-workspace-references" aria-label="已添加的工作区引用">
      {workspaceReferences.map((item, index) => <span key={workspaceReferenceKey(item)} title={item.path}>
        <button type="button" className="agent-attachment-open" title={`预览本地引用：${item.display_name}`} onClick={() => onPreviewWorkspace?.(item)}>
          {item.kind === 'directory' ? <Folder size={16}/> : <FileTypeIcon filename={item.display_name} mimeType="text/plain" size={16}/>}<em>{item.display_name}</em>
        </button>
        <button type="button" className="agent-attachment-alias" aria-label={`引用本地文件 ${index + 1}`} title={`插入 @本地文件${index + 1}`} onClick={() => onInsert(`@本地文件${index + 1}`)}>@</button>
        <button type="button" className="agent-attachment-remove" aria-label={`移除工作区引用 ${item.display_name}`} onClick={() => onRemoveWorkspace(item)}>×</button>
      </span>)}
    </div>}
  </div>;
}
