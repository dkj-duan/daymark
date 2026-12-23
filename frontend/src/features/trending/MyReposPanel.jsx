import React, { useEffect, useState } from 'react';
import { Alert, App as AntApp, Button, Empty, Form, Input, Modal, Radio, Space, Spin, Tag } from 'antd';
import { GithubOutlined, PlusOutlined, ReloadOutlined, SearchOutlined, StarFilled } from '@ant-design/icons';
import { api } from '../../lib/api.js';
import RepoWorkspace from './RepoWorkspace.jsx';
import { REPOS_API } from './repoWorkspace.js';
import '../../styles/repo-workspace.css';

function preferenceKey(login, key) {
  return `vigil:github-workspace:${login}:${key}`;
}

function storedPins(login) {
  try {
    const ids = JSON.parse(localStorage.getItem(preferenceKey(login, 'pinned')) || '[]');
    return Array.isArray(ids) ? ids : [];
  } catch {
    return [];
  }
}

export default function MyReposPanel({ onAuth, authRevision, go }) {
  const { message } = AntApp.useApp();
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState(null);
  const [selected, setSelected] = useState(null);
  const [pins, setPins] = useState(null);
  const [filter, setFilter] = useState('');
  const [dialog, setDialog] = useState(null);
  const [editError, setEditError] = useState('');
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();

  const requestKey = `${revision}:${authRevision}`;
  const current = result?.key === requestKey ? result : null;
  const data = current?.data;
  const canWrite = Boolean(data && data.repo_access !== 'read_only');
  const publicOnly = data?.repo_access === 'public';
  const pinned = data ? (pins?.login === data.login ? pins.ids : storedPins(data.login)) : [];
  const selectedId = data && (selected?.login === data.login
    ? selected.id : localStorage.getItem(preferenceKey(data.login, 'last')));
  const matching = data?.items.find((item) => String(item.id) === selectedId);
  const active = matching || ((!selectedId || !current?.loading) && data?.items[0]);
  const needle = filter.trim().toLocaleLowerCase();
  const listed = (data?.items || []).filter((item) => (
    `${item.name} ${item.description} ${item.language}`.toLocaleLowerCase().includes(needle)
  )).sort((a, b) => Number(pinned.includes(String(b.id))) - Number(pinned.includes(String(a.id))));

  useEffect(() => {
    const controller = new AbortController();
    const items = new Map();
    const load = async () => {
      let login = '';
      try {
        let page = 1;
        let next;
        do {
          next = await api('GET', `${REPOS_API}?page=${page}&page_size=100`, undefined, { signal: controller.signal });
          if (controller.signal.aborted) return;
          if (login && next.login !== login) {
            setResult({ key: requestKey, error: 'GitHub 账号已变更，请重新刷新。' });
            return;
          }
          login = next.login;
          next.items.forEach((item) => items.set(item.id, item));
          setResult({ key: requestKey, loading: next.has_next, data: { ...next, items: [...items.values()] } });
          page += 1;
        } while (next.has_next);
      } catch (error) {
        if (!controller.signal.aborted) setResult((prev) => ({
          key: requestKey, loading: false, error: error.message, data: prev?.key === requestKey ? prev.data : null,
        }));
      }
    };
    load();
    return () => controller.abort();
  }, [requestKey]);

  const select = (repo, login) => {
    const id = String(repo.id);
    localStorage.setItem(preferenceKey(login, 'last'), id);
    setSelected({ login, id });
  };

  const togglePin = (repo) => {
    const id = String(repo.id);
    const ids = pinned.includes(id) ? pinned.filter((value) => value !== id) : [...pinned, id];
    localStorage.setItem(preferenceKey(data.login, 'pinned'), JSON.stringify(ids));
    setPins({ login: data.login, ids });
  };

  const openDialog = (kind, repo) => {
    form.resetFields();
    form.setFieldsValue(kind === 'create'
      ? { private: !publicOnly, name: '', description: '' }
      : { description: repo.description, homepage: repo.homepage });
    setEditError('');
    setDialog({ kind, repo, login: data.login });
  };

  const save = async (values) => {
    if (saving || !dialog) return;
    const { kind, repo, login } = dialog;
    const creating = kind === 'create';
    const changes = kind === 'archive' ? { archived: !repo.archived } : values;
    const fields = creating ? changes : { ...changes, name: repo.name, id: repo.id };
    setSaving(true);
    setEditError('');
    try {
      const saved = await api('POST', creating ? REPOS_API : `${REPOS_API}/update`, { ...fields, login });
      setDialog(null);
      if (creating) {
        setFilter('');
        select(saved, login);
        setRevision((n) => n + 1);
        message.success(`已新建 ${login}/${saved.name}`);
      } else {
        setResult((prev) => prev?.key === requestKey ? {
          ...prev,
          data: { ...prev.data, items: prev.data.items.map((item) => item.id === saved.id ? saved : item) },
        } : prev);
        message.success(kind === 'archive' ? (saved.archived ? '仓库已归档' : '仓库已恢复') : '仓库信息已保存');
      }
    } catch (error) {
      setEditError(error.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const archiving = dialog?.kind === 'archive';
  const creating = dialog?.kind === 'create';
  const action = dialog?.repo?.archived ? '恢复' : '归档';
  const subject = dialog?.repo && `${dialog.login}/${dialog.repo.name}`;

  return (
    <section className="trend-my-repos" aria-label="我的 GitHub 仓库" aria-busy={!current}>
      <div className="trend-toolbar card">
        <div className="trend-toolbar-row">
          {data && <Tag icon={<GithubOutlined />}>{data.login}</Tag>}
          <Space wrap className="trend-my-repo-toolbar-actions">
            <Button icon={<ReloadOutlined />} loading={!current || current.loading} onClick={() => setRevision((n) => n + 1)}>刷新</Button>
            <Button type="primary" icon={<PlusOutlined />} disabled={!canWrite} onClick={() => openDialog('create')}>新建仓库</Button>
          </Space>
        </div>
      </div>
      {!current && <div className="trend-my-repo-state"><Spin /></div>}
      {current?.error && (
        <Alert type="warning" showIcon message={current.error}
          action={<Button size="small" onClick={onAuth}>打开授权设置</Button>} />
      )}
      {data && (!canWrite || publicOnly) && (
        <Alert type="info" showIcon
          message={publicOnly ? '当前 Token 只能管理公开仓库。' : '当前 Token 仅有读取权限。'}
          action={<Button size="small" onClick={onAuth}>重新授权</Button>} />
      )}
      {data && (
        <div className="repo-work-layout">
          <aside className="repo-work-rail card">
            <Input allowClear prefix={<SearchOutlined />} aria-label="搜索个人仓库" placeholder="搜索仓库"
              value={filter} onChange={(e) => setFilter(e.target.value)} />
            <div className="repo-work-rail-list">
              {listed.map((repo) => <button type="button" key={repo.id}
                className={`repo-work-rail-item${repo.id === active?.id ? ' is-active' : ''}`}
                aria-current={repo.id === active?.id ? 'true' : undefined} onClick={() => select(repo, data.login)}>
                <span>{pinned.includes(String(repo.id)) && <StarFilled />} {repo.name}</span>
                <span className="repo-work-muted">{repo.archived ? '归档' : repo.private ? '私有' : '公开'}</span>
              </button>)}
              {!listed.length && !current.loading && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
                description={filter ? '没有匹配的仓库' : '暂无可见个人仓库'} />}
              {current.loading && <div className="repo-work-state"><Spin size="small" /></div>}
            </div>
          </aside>
          {active ? <RepoWorkspace key={`${data.login}:${active.id}`} repo={active} login={data.login}
            canWrite={canWrite && !(publicOnly && active.private)}
            pinned={pinned.includes(String(active.id))} togglePin={() => togglePin(active)}
            onEdit={(repo) => openDialog('edit', repo)} onArchive={(repo) => openDialog('archive', repo)} go={go} />
            : <Empty className="repo-work-state" image={Empty.PRESENTED_IMAGE_SIMPLE} description="请选择仓库" />}
        </div>
      )}
      <Modal open={Boolean(dialog)} forceRender
        title={archiving ? `${action} ${subject}` : creating ? `为 ${dialog.login} 新建仓库` : `编辑 ${subject || ''}`}
        okText={archiving ? action : creating ? '创建' : '保存'} cancelText="取消"
        okButtonProps={{ danger: archiving && !dialog?.repo?.archived }}
        confirmLoading={saving} closable={!saving} maskClosable={!saving} keyboard={!saving}
        onCancel={() => { if (!saving) setDialog(null); }}
        onOk={() => { if (archiving) save({}); else form.submit(); }}
      >
        {editError && <Alert className="trend-my-repo-form-error" type="error" showIcon message={editError} />}
        {archiving && <p>{dialog.repo.archived ? '恢复后，仓库将重新允许写入。' : '归档后，仓库将变为只读。可以在此恢复。'}</p>}
        <Form hidden={archiving} form={form} layout="vertical" onFinish={save}>
          {creating && (
            <>
              <Form.Item name="name" label="仓库名" rules={[{
                required: true, pattern: /^(?!\.{1,2}$)[A-Za-z0-9._-]{1,100}$/,
                message: '请输入字母、数字、点、下划线或连字符',
              }]}>
                <Input maxLength={100} />
              </Form.Item>
              <Form.Item name="private" label="可见性">
                <Radio.Group options={[
                  { value: true, label: '私有', disabled: publicOnly },
                  { value: false, label: '公开' },
                ]} />
              </Form.Item>
            </>
          )}
          <Form.Item name="description" label="描述">
            <Input.TextArea rows={3} maxLength={350} showCount />
          </Form.Item>
          {!creating && (
            <Form.Item name="homepage" label="主页链接">
              <Input maxLength={255} placeholder="https://example.com" />
            </Form.Item>
          )}
        </Form>
      </Modal>
    </section>
  );
}
