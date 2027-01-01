import React from 'react';
import { FileTextOutlined } from '@ant-design/icons';
import PageHead from '../../components/PageHead.jsx';
import { prefBool, prefNum, RAIL_DEFAULT, RAIL_MAX, RAIL_MIN } from './notePrefs.js';

export function NotesRailSkeleton({ announce = true }) {
  return (
    <div className="notes-rail-skel" role={announce ? 'status' : undefined} aria-label={announce ? '正在加载笔记列表' : undefined}>
      {[0, 1].map((g) => (
        <div key={g} aria-hidden="true" className="notes-skel-group">
          <div className="notes-skel-head">
            <span className="notes-skel-bar w-28" />
            <span className="notes-skel-pill" />
          </div>
          {[0, 1, 2].map((i) => (
            <div key={i} className="notes-skel-row">
              <div className="notes-skel-line">
                <span className={`notes-skel-bar ${i === 1 ? 'w-55' : 'w-72'}`} />
                <span className="notes-skel-bar w-16" />
              </div>
              <span className={`notes-skel-bar thin ${i === 2 ? 'w-48' : 'w-84'}`} />
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export function NoteEditorSkeleton({ announce = true }) {
  return (
    <div className="notes-full notes-editor-skel" role={announce ? 'status' : undefined}
      aria-label={announce ? '正在加载笔记正文' : undefined}>
      <div className="nf-top" aria-hidden="true">
        <span className="notes-skel-bar ne-skel-title" />
        <span className="notes-skel-bar ne-skel-actions" />
      </div>
      <div className="nf-metadata" aria-hidden="true">
        <span className="notes-skel-pill" />
        <span className="notes-skel-bar w-16" />
      </div>
      <div className="ne-skel-tools" aria-hidden="true">
        {[0, 1, 2, 3, 4].map((i) => <span key={i} className="notes-skel-pill" />)}
      </div>
      <div className="ne-skel-body" aria-hidden="true">
        {['w-84', 'w-72', 'w-84', 'w-48', 'w-72', 'w-55'].map((width, i) => (
          <span key={i} className={`notes-skel-bar ${width}`} />
        ))}
      </div>
      <div className="notes-statusbar" aria-hidden="true">
        <span className="notes-skel-bar w-28 thin" />
      </div>
    </div>
  );
}

export default function NotesSkeleton() {
  const railOpen = prefBool('vigil_notes_rail_open', true);
  const railWidth = prefNum('vigil_notes_rail_width', RAIL_DEFAULT, RAIL_MIN, RAIL_MAX);
  return (
    <div className="page-screen has-back-top" role="status" aria-label="正在加载笔记工作台">
      <div className="notes-page" aria-hidden="true">
        <PageHead className="fit-none" icon={<FileTextOutlined />} title="笔记"
          sub={<span className="notes-skel-bar notes-skel-count" />}
          acts={[78, 94, 68, 68, 68].map((width, i) => (
            <span key={i} className="notes-skel-bar notes-skel-action" style={{ width }} />
          ))}
        />
        <div className={`notes-split${railOpen ? '' : ' rail-closed'}`}
          style={{ '--notes-rail-w': `${railWidth}px` }}>
          <div className="notes-rail-slot">
            <div className="notes-rail">
              <div className="notes-rail-tools">
                <span className="notes-skel-bar notes-skel-search" />
                <span className="notes-skel-bar notes-skel-tabs" />
              </div>
              <NotesRailSkeleton announce={false} />
            </div>
          </div>
          <div className="notes-main"><NoteEditorSkeleton announce={false} /></div>
        </div>
      </div>
    </div>
  );
}
