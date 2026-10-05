import React from 'react';
import {
  AudioOutlined, CameraOutlined, ColumnHeightOutlined, CompressOutlined,
  FileImageOutlined, FormatPainterOutlined, GiftOutlined, PictureOutlined,
  ScissorOutlined, SwapOutlined, VideoCameraOutlined,
} from '@ant-design/icons';

export const MAX_SRCS = 20;
export const ACCEPT = '.mp4,.mov,.webm,.mkv,.avi,.m4v,.mp3,.m4a,.aac,.wav,.flac,.opus,.ogg,.wma,video/*,audio/*';
export const FRAME_COUNT = 12;

export const TOOLS = [
  { key: 'compress', label: '视频压缩', icon: <CompressOutlined /> },
  { key: 'trim', label: '时长截取', icon: <ScissorOutlined /> },
  { key: 'crop', label: '画面裁剪', icon: <PictureOutlined /> },
  { key: 'format', label: '格式转换', icon: <FormatPainterOutlined /> },
  { key: 'resize', label: '修改尺寸', icon: <ColumnHeightOutlined /> },
  { key: 'transform', label: '旋转/翻转', icon: <SwapOutlined /> },
  { key: 'cover', label: '视频封面', icon: <FileImageOutlined /> },
  { key: 'gif', label: '转为动图', icon: <GiftOutlined /> },
  { key: 'merge', label: '视频合并', icon: <VideoCameraOutlined /> },
  { key: 'audio', label: '音频提取', icon: <AudioOutlined />, audioOk: true },
  { key: 'frames', label: '帧提取', icon: <CameraOutlined /> },
];

export const CROP_RATIOS = [
  { key: 'free', label: '自由', value: null },
  { key: '1:1', label: '1:1', value: 1 },
  { key: '4:3', label: '4:3', value: 4 / 3 },
  { key: '16:9', label: '16:9', value: 16 / 9 },
  { key: '9:16', label: '9:16', value: 9 / 16 },
];

export const PRESETS = {
  compress: [
    { label: '轻量 28', apply: { crf: 28 } },
    { label: '标准 23', apply: { crf: 23 } },
    { label: '清晰 18', apply: { crf: 18 } },
  ],
  format: [
    { label: '→ MP4', apply: { fmt: 'mp4' } },
    { label: '→ WebM', apply: { fmt: 'webm' } },
    { label: '→ MKV', apply: { fmt: 'mkv' } },
  ],
  resize: [
    { label: '50%', apply: { resizeScale: 50 } },
    { label: '75%', apply: { resizeScale: 75 } },
    { label: '100%', apply: { resizeScale: 100 } },
  ],
};
