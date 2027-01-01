import './MediaOutcomeRows.css';

function sizeLabel(bytes) {
  if (bytes == null) return '—';
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

export default function MediaOutcomeRows({ items = [], failed = [] }) {
  const rows = [...items, ...failed].map((item, index) => ({ ...item, key: index }));
  if (!rows.length) return null;
  return (
    <div className="media-outcomes" tabIndex={0} role="region" aria-label="逐文件处理结果">
      <table>
        <thead>
          <tr><th scope="col">源文件</th><th scope="col">原体积</th><th scope="col">导出体积</th><th scope="col">结果</th></tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <th scope="row" title={row.name}>{row.name}</th>
              <td>{sizeLabel(row.inputBytes)}</td>
              <td>{sizeLabel(row.outputBytes)}</td>
              <td>
                <span className={row.error ? 'media-outcome-failed' : 'media-outcome-saved'}>
                  {row.error ? '失败' : '成功'}
                </span>
                {row.error || row.outputName}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
