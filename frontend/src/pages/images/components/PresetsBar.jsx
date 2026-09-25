export default function PresetsBar({ activePreset, applyPreset }) {
  if (!activePreset.length) return null;
  return (
    <div className="img-tools-presets">
      <span className="lab">预设</span>
      {activePreset.map((p) => (
        <button
          key={p.label}
          type="button"
          className="img-tools-chip"
          onClick={() => applyPreset(p)}
        >
          {p.label}
        </button>
      ))}
    </div>
  );
}
