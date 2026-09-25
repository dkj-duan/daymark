export default function BusyOverlay({ busy, busyLabel }) {
  if (!busy) return null;
  return (
    <div className="img-busy-overlay" role="status" aria-live="polite">
      <div className="img-busy-card">
        <div className="img-busy-ring" aria-hidden="true">
          <i /><i /><i />
        </div>
        <div className="img-busy-label">{busyLabel}</div>
        <div className="img-busy-sub">
          {busyLabel.startsWith('保存') || busyLabel === '已保存'
            ? '正在写入目标目录…'
            : busyLabel === '处理完成'
              ? '已完成'
              : busyLabel === '失败'
                ? '处理失败'
                : '正在处理图片，请稍候…'}
        </div>
        <div className="img-busy-bar"><span /></div>
      </div>
    </div>
  );
}
