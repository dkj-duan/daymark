import Particles from '../../../components/Particles.jsx';

export default function BusyOverlay({ busy, busyLabel }) {
  if (!busy) return null;
  return (
    <div className="img-busy-overlay" role="status" aria-live="polite">
      <div className="img-busy-card">
        {/* 等待动画：点阵聚成「照片」图标（相框+山与太阳），
            idle 让形状自己持续流动，不需要鼠标；指针也能推开 */}
        <div className="busy-pts" aria-hidden="true">
          <Particles shape="Photo" idle grain="Coarse" reach={70} force={40} />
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
