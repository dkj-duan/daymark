import React from 'react';
import {
  AudioOutlined, CameraOutlined, ColumnHeightOutlined, CompressOutlined,
  FileImageOutlined, FormatPainterOutlined, GiftOutlined, PictureOutlined,
  ScissorOutlined, SwapOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { MEDIA_TOOL_LABELS } from '../../features/media/toolLabels.js';

export const MAX_SRCS = 20;
export const ACCEPT = '.mp4,.mov,.webm,.mkv,.avi,.m4v,.mp3,.m4a,.aac,.wav,.flac,.opus,.ogg,.wma,video/*,audio/*';
export const FRAME_COUNT = 12;

export const TOOLS = [
  { key: 'compress', icon: <CompressOutlined /> },
  { key: 'trim', icon: <ScissorOutlined /> },
  { key: 'crop', icon: <PictureOutlined /> },
  { key: 'format', icon: <FormatPainterOutlined /> },
  { key: 'resize', icon: <ColumnHeightOutlined /> },
  { key: 'transform', icon: <SwapOutlined /> },
  { key: 'cover', icon: <FileImageOutlined /> },
  { key: 'gif', icon: <GiftOutlined /> },
  { key: 'merge', icon: <VideoCameraOutlined /> },
  { key: 'audio', icon: <AudioOutlined />, audioOk: true },
  { key: 'frames', icon: <CameraOutlined /> },
].map((tool) => ({ ...tool, label: MEDIA_TOOL_LABELS.video[tool.key] }));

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
