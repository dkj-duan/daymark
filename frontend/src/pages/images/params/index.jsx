import CompressParams from './CompressParams.jsx';
import FormatParams from './FormatParams.jsx';
import ResizeParams from './ResizeParams.jsx';
import WatermarkParams from './WatermarkParams.jsx';
import NowmParams from './NowmParams.jsx';
import CutoutParams from './CutoutParams.jsx';
import ObjectParams from './ObjectParams.jsx';
import RestoreParams from './RestoreParams.jsx';
import TransformParams from './TransformParams.jsx';
import AdjustParams from './AdjustParams.jsx';
import RoundedParams from './RoundedParams.jsx';
import PadParams from './PadParams.jsx';
import MergeParams from './MergeParams.jsx';
import PerlerParams from './PerlerParams.jsx';
import PixelateParams from './PixelateParams.jsx';

/* 参数面板：值 + onChange 下传，不自持 state */
export default function ParamsPanel(props) {
  const { tool } = props;
  switch (tool) {
    case 'compress':
      return <CompressParams {...props} />;
    case 'format':
      return <FormatParams {...props} />;
    case 'resize':
      return <ResizeParams {...props} />;
    case 'watermark':
      return <WatermarkParams {...props} />;
    case 'nowm':
      return <NowmParams {...props} />;
    case 'cutout':
      return <CutoutParams {...props} />;
    case 'object':
      return <ObjectParams {...props} />;
    case 'restore':
      return <RestoreParams {...props} />;
    case 'transform':
      return <TransformParams {...props} />;
    case 'adjust':
      return <AdjustParams {...props} />;
    case 'rounded':
      return <RoundedParams {...props} />;
    case 'pad':
      return <PadParams {...props} />;
    case 'perler':
      return <PerlerParams {...props} />;
    case 'pixelate':
      return <PixelateParams {...props} />;
    case 'merge_image':
    case 'merge_pdf':
    case 'merge_gif':
      return <MergeParams {...props} />;
    default:
      return null;
  }
}
