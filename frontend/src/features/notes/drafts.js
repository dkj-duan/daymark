/** 未落库草稿按笔记隔离；只在确认对应快照已保存后清除。 */
import { isSameNoteSnapshot } from './saveSnapshot.js';

const PREFIX = 'vigil_note_draft_v1:';

export function readDraft(storage, uid) {
  const raw = storage.getItem(PREFIX + uid);
  if (!raw) return null;
  const draft = JSON.parse(raw);
  if (!draft || !draft.snapshot || typeof draft.snapshot.body !== 'string') {
    throw new Error('草稿格式无效');
  }
  return draft;
}

export function writeDraft(storage, uid, snapshot, base) {
  storage.setItem(PREFIX + uid, JSON.stringify({ snapshot, base, savedAt: Date.now() }));
}

export function clearDraft(storage, uid, snapshot = null) {
  const draft = readDraft(storage, uid);
  if (!draft || (snapshot && !isSameNoteSnapshot(draft.snapshot, snapshot))) return false;
  storage.removeItem(PREFIX + uid);
  return true;
}

export function draftMatchesBase(draft, note) {
  return !!draft.base && ['rev', 'rev_at', 'device_id'].every((key) => draft.base[key] === note[key]);
}
