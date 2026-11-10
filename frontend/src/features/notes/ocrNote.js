/** 截图与用户编辑后的识别原文一起交给服务端保存。 */
export function ocrNotePayload(image, text) {
  return { image: String(image || '').split(',')[1] || '', text: String(text || '') };
}
