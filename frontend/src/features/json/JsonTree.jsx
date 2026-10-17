/* JSON 树视图：懒加载 + 分块（每个容器先出 200 个孩子，剩余按需加载），
 * 这样百万节点的文档也能打开。支持键值搜索、复制路径/值、原始值就地编辑，
 * 以及从查询/Schema 错误「定位到树节点」。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Tooltip, Tree } from 'antd';
import {
  CopyOutlined, EditOutlined, SearchOutlined, SnippetsOutlined,
} from '@ant-design/icons';
import { getAtSegments, joinPath, parsePath, ROOT_PATH } from './core/path.js';
import { previewValue, typeOf } from './core/parse.js';

const CHILD_LIMIT = 200;
const SEARCH_LIMIT = 200;
const SEARCH_NODE_LIMIT = 300000;

const TYPE_LABEL = {
  string: 'str', number: 'num', boolean: 'bool', null: 'null', array: 'arr', object: 'obj',
};

function isContainer(value) {
  return value !== null && typeof value === 'object';
}

function makeNode(path, name, raw) {
  const container = isContainer(raw);
  return {
    key: path,
    path,
    name,
    raw,
    type: typeOf(raw),
    isLeaf: !container,
    total: Array.isArray(raw) ? raw.length
      : (container ? Object.keys(raw).length : 0),
  };
}

function childrenSlice(parentPath, value, start, limit = CHILD_LIMIT) {
  const keys = Array.isArray(value)
    ? Array.from({ length: value.length }, (_, i) => i)
    : Object.keys(value);
  const end = Math.min(keys.length, start + limit);
  const out = [];
  for (let i = start; i < end; i += 1) {
    const key = keys[i];
    out.push(makeNode(
      joinPath(parentPath, key),
      Array.isArray(value) ? `[${key}]` : String(key),
      value[key],
    ));
  }
  if (end < keys.length) {
    out.push({
      key: `${parentPath}::more::${end}`,
      more: true,
      parentPath,
      start: end,
      remaining: keys.length - end,
      isLeaf: true,
    });
  }
  return out;
}

function patchNode(nodes, key, patch) {
  return nodes.map((node) => {
    if (node.key === key) return { ...node, ...patch };
    if (node.children) return { ...node, children: patchNode(node.children, key, patch) };
    return node;
  });
}

function findNode(nodes, key) {
  for (const node of nodes) {
    if (node.key === key) return node;
    if (node.children) {
      const hit = findNode(node.children, key);
      if (hit) return hit;
    }
  }
  return null;
}

function searchTree(data, query, stats) {
  const q = query.trim().toLowerCase();
  if (!q) return { hits: [], error: null, truncated: false };
  if ((stats?.nodes || 0) > SEARCH_NODE_LIMIT) {
    return {
      hits: [],
      error: `文档节点超过 ${SEARCH_NODE_LIMIT.toLocaleString()}，已关闭全量搜索`,
      truncated: false,
    };
  }
  const hits = [];
  const stack = [{ value: data, path: ROOT_PATH, name: '$' }];
  let truncated = false;
  while (stack.length) {
    const cur = stack.pop();
    const type = typeOf(cur.value);
    const primitive = !isContainer(cur.value);
    const nameHit = cur.name.toLowerCase().includes(q);
    const valueHit = primitive && String(cur.value).toLowerCase().includes(q);
    if (nameHit || valueHit) {
      hits.push(cur);
      if (hits.length >= SEARCH_LIMIT) {
        truncated = true;
        break;
      }
    }
    if (isContainer(cur.value)) {
      const keys = Array.isArray(cur.value)
        ? Array.from({ length: cur.value.length }, (_, i) => i)
        : Object.keys(cur.value);
      for (let i = keys.length - 1; i >= 0; i -= 1) {
        const key = keys[i];
        stack.push({
          value: cur.value[key],
          path: joinPath(cur.path, key),
          name: Array.isArray(cur.value) ? `[${key}]` : String(key),
        });
      }
    }
  }
  return { hits, error: null, truncated };
}

/** 把某个展开路径上的分支按需补齐（数据刷新后保持展开状态）。 */
function ensurePathLoaded(root, path) {
  let cur = root;
  for (const seg of parsePath(path)) {
    if (!isContainer(cur.raw)) return;
    const childPath = joinPath(cur.path, seg);
    if (!cur.children) cur.children = childrenSlice(cur.path, cur.raw, 0);
    let child = cur.children.find((n) => n.key === childPath);
    if (!child) {
      const keys = Array.isArray(cur.raw)
        ? Array.from({ length: cur.raw.length }, (_, i) => i)
        : Object.keys(cur.raw);
      const idx = keys.findIndex((k) => String(k) === String(seg));
      if (idx < 0) return;
      cur.children = childrenSlice(cur.path, cur.raw, Math.floor(idx / CHILD_LIMIT) * CHILD_LIMIT);
      child = cur.children.find((n) => n.key === childPath);
    }
    if (!child) return;
    if (isContainer(child.raw)) child.children = child.children || childrenSlice(child.path, child.raw, 0);
    cur = child;
  }
}

/** 构造一条「只展开到目标」的树：定位大数组里的第 5000 项也不用把前面全建出来。 */
function buildFocusedTree(data, path) {
  const root = makeNode(ROOT_PATH, '$', data);
  if (isContainer(data)) root.children = childrenSlice(ROOT_PATH, data, 0);
  let cur = root;
  const segments = parsePath(path);
  const ancestors = [ROOT_PATH];
  for (const seg of segments) {
    if (!isContainer(cur.raw)) break;
    const childPath = joinPath(cur.path, seg);
    let child = cur.children?.find((n) => n.key === childPath);
    if (!child) {
      const keys = Array.isArray(cur.raw)
        ? Array.from({ length: cur.raw.length }, (_, i) => i)
        : Object.keys(cur.raw);
      const idx = keys.findIndex((k) => String(k) === String(seg));
      if (idx < 0) break;
      const start = Math.floor(idx / CHILD_LIMIT) * CHILD_LIMIT;
      cur.children = childrenSlice(cur.path, cur.raw, start);
      child = cur.children.find((n) => n.key === childPath);
    }
    if (!child) break;
    if (isContainer(child.raw)) child.children = child.children || childrenSlice(child.path, child.raw, 0);
    ancestors.push(child.path);
    cur = child;
  }
  return { root, ancestors };
}

export default function JsonTree({
  data, stats, editable = true, revealRequest = null, resetKey = 0, onEdit,
}) {
  const { message } = AntApp.useApp();
  const [treeData, setTreeData] = useState([]);
  const [expanded, setExpanded] = useState([ROOT_PATH]);
  const expandedRef = useRef([ROOT_PATH]);
  const firstDataRef = useRef(true);
  const lastResetRef = useRef(resetKey);
  const [selected, setSelected] = useState([]);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState(null);
  const [editing, setEditing] = useState(null);
  const editingRef = useRef(null);
  const [height, setHeight] = useState(360);
  const boxRef = useRef(null);
  const treeRef = useRef(null);

  const setEdit = useCallback((next) => {
    editingRef.current = next;
    setEditing(next);
  }, []);

  const setExpandedKeys = useCallback((keys) => {
    expandedRef.current = keys;
    setExpanded(keys);
  }, []);

  /* 重新按当前展开路径铺树：数据每拍更新时保留展开/选中，不再塌回根节点。 */
  useEffect(() => {
    if (data === undefined) {
      setTreeData([]);
      return;
    }
    let keys = expandedRef.current;
    // 首次拿到数据（或换了文档）时根节点必须展开；之后尊重用户的折叠状态。
    if (firstDataRef.current) {
      firstDataRef.current = false;
      keys = [ROOT_PATH];
      setExpandedKeys(keys);
    }
    const root = makeNode(ROOT_PATH, '$', data);
    if (isContainer(data)) root.children = childrenSlice(ROOT_PATH, data, 0);
    for (const key of keys) {
      if (key !== ROOT_PATH) ensurePathLoaded(root, key);
    }
    setTreeData([root]);
    setEdit(null);
  }, [data, setEdit, setExpandedKeys]);

  useEffect(() => {
    if (lastResetRef.current === resetKey) return;
    lastResetRef.current = resetKey;
    firstDataRef.current = true;
    setExpandedKeys([ROOT_PATH]);
    setSelected([]);
    setSearch(null);
    setQuery('');
    setEdit(null);
  }, [resetKey, setEdit, setExpandedKeys]);

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return undefined;
    const ro = new ResizeObserver(() => setHeight(Math.max(180, el.clientHeight)));
    ro.observe(el);
    setHeight(Math.max(180, el.clientHeight));
    return () => ro.disconnect();
  }, []);

  const loadData = useCallback((node) => {
    if (!isContainer(node.raw) || node.children) return Promise.resolve();
    setTreeData((prev) => patchNode(prev, node.key, {
      children: childrenSlice(node.path, node.raw, 0),
    }));
    return Promise.resolve();
  }, []);

  const loadMore = useCallback((node) => {
    const parent = findNode(treeData, node.parentPath);
    if (!parent || !isContainer(parent.raw)) return;
    const chunk = childrenSlice(parent.path, parent.raw, node.start);
    const kept = (parent.children || []).filter((n) => !n.more);
    setTreeData((prev) => patchNode(prev, parent.key, { children: [...kept, ...chunk] }));
  }, [treeData]);

  const focusPath = useCallback((path) => {
    if (!path || data === undefined) return;
    try {
      const focused = buildFocusedTree(data, path);
      setTreeData([focused.root]);
      setExpandedKeys(focused.ancestors);
      setSelected([path]);
      setTimeout(() => {
        try { treeRef.current?.scrollTo?.({ key: path, align: 'top' }); } catch { /* 树节点尚未渲染 */ }
      }, 30);
    } catch {
      message.warning('这个路径无法在树中定位');
    }
  }, [data, message, setExpandedKeys]);

  useEffect(() => {
    if (!revealRequest?.path) return;
    focusPath(revealRequest.path);
  }, [revealRequest, focusPath]);

  useEffect(() => {
    if (data === undefined) {
      setSearch(null);
      return undefined;
    }
    const timer = setTimeout(() => setSearch(query.trim() ? searchTree(data, query, stats) : null), 220);
    return () => clearTimeout(timer);
  }, [query, data, stats]);

  const copy = useCallback(async (text, label) => {
    try {
      await navigator.clipboard.writeText(text);
      message.success(label);
    } catch {
      message.warning('复制失败，请手动选择内容复制');
    }
  }, [message]);

  const beginEdit = useCallback((node) => {
    if (!editable) {
      message.info('JSONL 模式请在左侧编辑器里修改');
      return;
    }
    if (node.type === 'boolean') {
      onEdit?.(node.path, !node.raw);
      return;
    }
    if (node.type === 'null') {
      message.info('null 没有可就地编辑的值，请在源码里改成其它类型');
      return;
    }
    if (!['string', 'number'].includes(node.type)) return;
    setEdit({
      path: node.path, type: node.type, value: String(node.raw), original: String(node.raw),
    });
  }, [editable, message, onEdit, setEdit]);

  const commitEdit = useCallback((cancel = false) => {
    const cur = editingRef.current;
    if (!cur) return;
    editingRef.current = null;
    setEditing(null);
    if (cancel || cur.value === cur.original) return;
    if (cur.type === 'number') {
      const num = Number(cur.value);
      if (cur.value.trim() === '' || !Number.isFinite(num)) {
        message.error('请输入有效数字');
        return;
      }
      onEdit?.(cur.path, num);
    } else {
      onEdit?.(cur.path, cur.value);
    }
  }, [message, onEdit]);

  const titleRender = useCallback((node) => {
    if (node.more) {
      return (
        <button type="button" className="jt-more" onClick={(e) => { e.stopPropagation(); loadMore(node); }}>
          还有 {node.remaining.toLocaleString()} 项 · 加载更多
        </button>
      );
    }
    const editingThis = editing?.path === node.path;
    const primitive = !isContainer(node.raw);
    const valueText = primitive ? previewValue(node.raw, 96) : '';
    const countText = node.type === 'array' ? `[${node.total.toLocaleString()}]`
      : `{${node.total.toLocaleString()}}`;
    return (
      <span className={`jt-row t-${node.type}`}>
        <span className={`jt-name${node.path === '$' ? ' root' : ''}`}>{node.name}</span>
        <span className={`jt-type t-${node.type}`}>{TYPE_LABEL[node.type] || node.type}</span>
        {editingThis ? (
          <Input
            size="small"
            autoFocus
            className="jt-edit"
            value={editing.value}
            onClick={(e) => e.stopPropagation()}
            onChange={(e) => {
              const cur = editingRef.current;
              if (!cur) return;
              const next = { ...cur, value: e.target.value };
              editingRef.current = next;
              setEditing(next);
            }}
            onPressEnter={() => commitEdit(false)}
            onBlur={() => commitEdit(false)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.stopPropagation();
                commitEdit(true);
              }
            }}
          />
        ) : primitive ? (
          <span className={`jt-val t-${node.type}`}>{valueText}</span>
        ) : (
          <span className="jt-count">{countText}</span>
        )}
        <span className="jt-acts">
          <Tooltip title="复制路径">
            <Button type="text" size="small" icon={<CopyOutlined />}
              onClick={(e) => { e.stopPropagation(); copy(node.path, '已复制路径'); }} />
          </Tooltip>
          {primitive && !editingThis ? (
            <Tooltip title="复制值">
              <Button type="text" size="small" icon={<SnippetsOutlined />}
                onClick={(e) => { e.stopPropagation(); copy(String(node.raw), '已复制值'); }} />
            </Tooltip>
          ) : null}
          {primitive && editable && !editingThis ? (
            <Tooltip title={node.type === 'boolean' ? '切换布尔值' : '编辑值'}>
              <Button type="text" size="small" icon={<EditOutlined />}
                onClick={(e) => { e.stopPropagation(); beginEdit(node); }} />
            </Tooltip>
          ) : null}
        </span>
      </span>
    );
  }, [beginEdit, commitEdit, copy, editable, editing, loadMore]);

  if (data === undefined) {
    return <div className="jt-empty">先输入一段有效 JSON，这里会长出一棵可折叠的树。</div>;
  }

  return (
    <div className="jt">
      <div className="jt-searchbox">
        <Input
          allowClear
          prefix={<SearchOutlined />}
          placeholder="搜索键或值（最多 200 条）"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        {search ? (
          <div className="jt-results">
            {search.error ? <div className="jt-empty">{search.error}</div> : null}
            {!search.error && !search.hits.length ? <div className="jt-empty">没有匹配项</div> : null}
            {search.hits.map((hit) => (
              <button
                key={hit.path}
                type="button"
                className="jt-hit"
                onClick={() => { focusPath(hit.path); setSearch(null); setQuery(''); }}
              >
                <span className={`jt-hit-type t-${typeOf(hit.value)}`}>{TYPE_LABEL[typeOf(hit.value)] || typeOf(hit.value)}</span>
                <span className="jt-hit-path">{hit.path}</span>
                <span className="jt-hit-val">{previewValue(hit.value, 60)}</span>
              </button>
            ))}
            {search.truncated ? <div className="jt-empty">只显示前 {SEARCH_LIMIT} 条，请输入更具体的关键词</div> : null}
          </div>
        ) : null}
      </div>
      <div className="jt-tree" ref={boxRef}>
        <Tree
          ref={treeRef}
          treeData={treeData}
          blockNode
          virtual
          height={height}
          itemHeight={28}
          expandedKeys={expanded}
          selectedKeys={selected}
          loadData={loadData}
          onExpand={setExpandedKeys}
          onSelect={(keys) => setSelected(keys)}
          titleRender={titleRender}
        />
      </div>
    </div>
  );
}
