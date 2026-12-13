/* AI 消除 / 抠图画笔：涂抹掩膜 → LaMa 重建 / U²-Net 并集与差集 */
// 掩膜画布（原图分辨率）上的通用笔画重放：display=半透明红（消除）/绿（抠图保留），
// mask=黑白（仅消除工具用）。baseImage 打底时先画它（抠图 AI 识别区），
// 橡皮笔画用 destination-out 同时挖穿底图与已涂笔画。
export function replayStrokes(ctx, strokes, mode, tool, baseImage) {
  // 叠层透明度压低，原图细节仍可辨（约 38%）
  const paint = mode === 'mask' ? '#ffffff'
    : (tool === 'cutout' ? 'rgba(82,196,26,0.38)' : 'rgba(255,59,48,0.38)');
  const erase = mode === 'mask' ? '#000000' : null;
  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  if (mode === 'mask') {
    ctx.fillStyle = '#000000';
    ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  } else if (baseImage) {
    ctx.drawImage(baseImage, 0, 0, ctx.canvas.width, ctx.canvas.height);
  }
  for (const s of strokes) {
    if (!s.points.length) continue;
    ctx.globalCompositeOperation = 'source-over';
    if (mode === 'display' && s.erase) {
      ctx.globalCompositeOperation = 'destination-out';
      ctx.strokeStyle = 'rgba(0,0,0,1)';
    } else {
      ctx.strokeStyle = s.erase ? erase : paint;
    }
    ctx.lineWidth = s.size;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.beginPath();
    ctx.moveTo(s.points[0][0], s.points[0][1]);
    for (let i = 1; i < s.points.length; i += 1) {
      ctx.lineTo(s.points[i][0], s.points[i][1]);
    }
    if (s.points.length === 1) {
      // 单点点击也要留下圆点
      ctx.arc(s.points[0][0], s.points[0][1], s.size / 2, 0, Math.PI * 2);
      ctx.fillStyle = ctx.strokeStyle;
      ctx.fill();
    } else {
      ctx.stroke();
    }
  }
  ctx.globalCompositeOperation = 'source-over';
}
