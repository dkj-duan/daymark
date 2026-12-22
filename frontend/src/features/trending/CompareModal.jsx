import React, { useEffect, useState } from 'react';
import { Button, Modal, Spin, message } from 'antd';
import { CopyOutlined, DeleteOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { HistoryChart } from './Sparkline.jsx';
import { fmtDelta, fmtStars } from './langColors.js';

export default function CompareModal({ open, repos, onClose, onRemove }) {
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState(null);

  useEffect(() => {
    if (!open || !repos?.length) {
      setData(null);
      return;
    }
    let alive = true;
    setLoading(true);
    api('POST', '/api/trending/compare', { repos })
      .then((res) => { if (alive) setData(res); })
      .catch((e) => { if (alive) message.error(e.message || '加载对比数据失败'); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [open, repos]);

  const copyMd = async () => {
    if (!data?.series?.length) return;
    const rows = [
      '| 仓库 | 最新星标 | 记录区间增量 | 采样天数 |',
      '| --- | ---: | ---: | ---: |',
      ...data.series.map((s) => (
        `| [${s.repo}](https://github.com/${s.repo}) | ${s.latest_stars.toLocaleString()} | ${fmtDelta(s.gain)} | ${(s.points || []).length} |`
      )),
    ];
    try {
      await navigator.clipboard.writeText(rows.join('\n'));
      message.success('已复制对比表格（Markdown）');
    } catch {
      message.error('复制失败');
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      width={720}
      title={`星标趋势对比（${repos?.length || 0}/4）`}
      footer={(
        <>
          <Button icon={<CopyOutlined />} onClick={copyMd} disabled={!data?.series?.length}>
            复制 Markdown
          </Button>
          <Button type="primary" onClick={onClose}>关闭</Button>
        </>
      )}
    >
      {loading ? (
        <div style={{ padding: 48, textAlign: 'center' }}><Spin /></div>
      ) : (
        <>
          <HistoryChart dates={data?.dates || []} series={data?.series || []} height={260} />
          {!!data?.series?.length && (
            <table className="trd-hist-table" style={{ marginTop: 14 }}>
              <thead>
                <tr><th>仓库</th><th>最新星标</th><th>区间增量</th><th>采样点</th><th /></tr>
              </thead>
              <tbody>
                {data.series.map((s) => (
                  <tr key={s.repo}>
                    <td>
                      <a href={`https://github.com/${s.repo}`} target="_blank" rel="noreferrer">{s.repo}</a>
                    </td>
                    <td>{fmtStars(s.latest_stars)}</td>
                    <td style={{ color: s.gain >= 0 ? 'var(--green)' : 'var(--red)' }}>{fmtDelta(s.gain)}</td>
                    <td>{(s.points || []).length} 天</td>
                    <td style={{ textAlign: 'right' }}>
                      <Button size="small" type="text" icon={<DeleteOutlined />} onClick={() => onRemove?.(s.repo)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </Modal>
  );
}
