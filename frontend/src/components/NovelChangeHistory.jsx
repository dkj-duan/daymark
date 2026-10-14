/* 本章正文改动历史：审计数据 → diff 查看 + 单条/全部回滚。
   手术刀每次 edit/insert/delete/revise_passage 都落 novel_tool_writes，
   这里把 before/after 压成最小改动块（公共前后缀），避免整章对照。 */
import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Empty, Modal, Spin, Tag, Tooltip } from 'antd';
import {
  HistoryOutlined, UndoOutlined, DeleteOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';

const TOOL_LABEL = {
  edit_text: '替换',
  insert_text: '插入',
  delete_text: '删除',
  set_body: '整章覆盖',
  revise_passage: '段落润色',
  register_foreshadow: '登记伏笔',
  update_character_state: '人物状态',
  upsert_lore: '设定写入',
  write_key_fact: '关键事实',
};

function fmtTime(ms) {
  if (!ms) return '';
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function fmtDelta(n) {
  if (n == null) return '';
  if (n === 0) return '±0';
  return n > 0 ? `+${n}` : `${n}`;
}

function HunkView({ hunk }) {
  if (!hunk) return <div className="fix-diff-body">（无正文快照）</div>;
  return (
    <div className="fix-diff-body">
      {hunk.prefix_clipped && <span className="nw-diff-clip">…</span>}
      {hunk.prefix}
      {hunk.del && <del>{hunk.del}</del>}
      {hunk.ins && <ins>{hunk.ins}</ins>}
      {hunk.suffix}
      {hunk.suffix_clipped && <span className="nw-diff-clip">…</span>}
      {!hunk.del && !hunk.ins && <span className="nw-diff-same">（内容相同）</span>}
    </div>
  );
}

export default function NovelChangeHistory({
  open, onClose, chapterId, chapterTitle, onChanged,
}) {
  const { message, modal } = AntApp.useApp();
  const [loading, setLoading] = useState(false);
  const [writes, setWrites] = useState([]);
  const [body, setBody] = useState('');
  const [selId, setSelId] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!chapterId) return;
    setLoading(true);
    try {
      const d = await api('GET', `/api/novels/chapters/${chapterId}/tool-writes`);
      const list = d.writes || [];
      setWrites(list);
      setBody(d.chapter?.body || '');
      setSelId((prev) => {
        if (prev && list.some((w) => w.tool_call_id === prev)) return prev;
        // 默认选最新一条（列表正序，取末尾）
        return list.length ? list[list.length - 1].tool_call_id : null;
      });
    } catch (e) {
      message.error(`加载改动历史失败：${e.message}`);
    } finally {
      setLoading(false);
    }
  }, [chapterId, message]);

  useEffect(() => {
    if (open) load();
  }, [open, load]);

  const sel = writes.find((w) => w.tool_call_id === selId) || null;
  const applied = writes.filter((w) => w.status === 'applied');
  // 单条回滚是 LIFO：只有「最新一条 applied」可直接撤，更早的要连同其后一起退
  const topApplied = applied.length ? applied[applied.length - 1] : null;
  const canRevertOne = !!(sel && sel.status === 'applied' && sel.target_kind === 'body');
  const isTop = !!(topApplied && sel && topApplied.tool_call_id === sel.tool_call_id);

  const revertOne = () => {
    if (!sel) return;
    modal.confirm({
      title: isTop ? '撤销这条改动？' : '撤销这条改动及其之后的所有改动？',
      content: isTop
        ? '正文将回到这条改动之前的样子。'
        : `这条不是最新改动。将回到这条之前，并一并作废其后 ${applied.filter((w) => w.id >= sel.id).length - 1} 条改动。`,
      okText: '撤销', cancelText: '再想想',
      okButtonProps: { danger: true },
      onOk: async () => {
        setBusy(true);
        try {
          const d = await api('POST',
            `/api/novels/chapters/${chapterId}/tool-writes/revert`,
            { tool_call_id: sel.tool_call_id });
          message.success(`已撤销 ${d.reverted || 1} 条改动`);
          onChanged?.(d.chapter);
          await load();
        } catch (e) {
          message.error(`撤销失败：${e.message}`);
        } finally {
          setBusy(false);
        }
      },
    });
  };

  const revertAll = () => {
    if (!applied.length) return;
    modal.confirm({
      title: '撤销本章全部工具改动？',
      content: `共 ${applied.length} 条已应用改动（含正文/设定/事实）将全部回滚。`,
      okText: '全部撤销', cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => {
        setBusy(true);
        try {
          const d = await api('POST',
            `/api/novels/chapters/${chapterId}/tool-writes/revert`, { all: true });
          message.success(`已撤销 ${d.reverted || 0} 条改动`);
          onChanged?.(d.chapter);
          await load();
        } catch (e) {
          message.error(`撤销失败：${e.message}`);
        } finally {
          setBusy(false);
        }
      },
    });
  };

  return (
    <Modal
      open={open}
      title={
        <span>
          <HistoryOutlined /> 正文改动历史
          {chapterTitle ? <span className="nw-chg-sub">《{chapterTitle}》</span> : null}
        </span>
      }
      width={920}
      onCancel={onClose}
      footer={[
        <Button key="close" onClick={onClose}>关闭</Button>,
        <Button key="all" danger icon={<DeleteOutlined />}
                disabled={busy || !applied.length} onClick={revertAll}>
          撤销全部
        </Button>,
        <Button key="one" danger icon={<UndoOutlined />}
                disabled={busy || !canRevertOne} onClick={revertOne}>
          {isTop ? '撤销此条' : '撤销此条及其后'}
        </Button>,
      ]}
    >
      <div className="nw-chg">
        <div className="nw-chg-list">
          <div className="nw-chg-list-head">
            共 {writes.length} 条 · 已应用 {applied.length}
          </div>
          {loading ? (
            <div className="nw-chg-loading"><Spin /></div>
          ) : writes.length === 0 ? (
            <Empty description="还没有工具改动" image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            <ul>
              {[...writes].reverse().map((w) => {
                const on = w.tool_call_id === selId;
                return (
                  <li key={w.tool_call_id}>
                    <button type="button"
                            className={`nw-chg-item${on ? ' on' : ''}`}
                            onClick={() => setSelId(w.tool_call_id)}>
                      <span className="nw-chg-item-top">
                        <Tag color={w.status === 'applied' ? 'green' : 'default'}>
                          {w.status === 'applied' ? '已应用' : '已撤销'}
                        </Tag>
                        <b>{TOOL_LABEL[w.tool_name] || w.tool_name}</b>
                        {w.delta_chars != null && (
                          <span className={`nw-chg-delta${w.delta_chars < 0 ? ' neg' : ''}`}>
                            {fmtDelta(w.delta_chars)}
                          </span>
                        )}
                      </span>
                      <span className="nw-chg-item-meta">{fmtTime(w.created_at)}</span>
                      {w.hunk?.del || w.hunk?.ins ? (
                        <span className="nw-chg-item-prev">
                          {w.hunk.del ? <del>{w.hunk.del.slice(0, 40)}</del> : null}
                          {w.hunk.ins ? <ins>{w.hunk.ins.slice(0, 40)}</ins> : null}
                        </span>
                      ) : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <div className="nw-chg-diff">
          <div className="nw-chg-diff-head">
            <span>改动内容</span>
            {sel && (
              <Tooltip title="正文在改动之后若被手动编辑过，回滚会以本条快照覆盖当前正文">
                <span className="nw-chg-diff-note">当前正文 {body.length} 字</span>
              </Tooltip>
            )}
          </div>
          {sel ? (
            <>
              <HunkView hunk={sel.hunk} />
              <div className="fix-diff-legend">
                <span><del>删除</del></span>
                <span><ins>新增</ins></span>
                {sel.run_id ? <span>来源 {sel.run_id}</span> : null}
              </div>
            </>
          ) : (
            <Empty description="选左侧一条查看差异"
                   image={Empty.PRESENTED_IMAGE_SIMPLE} />
          )}
          {!isTop && canRevertOne && (
            <div className="nw-chg-warn">
              这不是最新改动——撤销会把这条之后的改动一并作废，回到这条之前。
            </div>
          )}
        </div>
      </div>
    </Modal>
  );
}
