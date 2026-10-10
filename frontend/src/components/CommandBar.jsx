import { useState } from "react";
import { Liquid } from "liquid-gooey";
import { ArrowUp, LoaderCircle } from "lucide-react";
import "../styles/commandbar.css";

/* the one helper this file wants from the shared kit */
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/* ── D · command bar ───────────────────────────────────── */
/* THE CHIP ROW IS GONE — and so is the mic. The mic was a
   dictate button wired to `() => void 0`; in a local-first
   tool there is no speech backend for it to talk to, so it
   would be exactly the kind of control that demonstrates
   itself rather than does anything. What is left is the
   field and the one action it can take. */
/* ── the split ────────────────────────────────────────────
   The bar and the send button are two bodies in one liquid
   group, and they are MORPH items rather than move ones: the
   library owns their x and animates the element and its
   silhouette in perfect sync, so while the button is leaving
   the two are still one body of liquid, necking thinner until
   the goo gives up.

   That choice carries a second one with it. Morph positions
   its items with a CSS transform on a real wrapper, in layout
   pixels, which scales correctly inside a scaled card on its
   own — so this component must NOT carry the 1/k correction
   every `move` group here needs. Applying it would over-shrink
   the silhouette until it sat smaller than the bar it is meant
   to be. Right for move, wrong for morph.

   ── THE BAR DOES NOT MOVE ───────────────────────────────
   The reference splits the offset between the two so the pair
   stays centred — the field slides one way while the button
   slides the other. That is right for a form that only ever
   holds those two things, and wrong here: everything inside
   the bar travels with it, so a thing fading out was also
   sliding sideways, and a thing that is leaving in two
   different ways at once reads as neither.

   So the whole offset goes on the button. The bar is fixed and
   the button walks out from under its right edge. The cost is
   that the composition is no longer centred at rest — it grows
   rightwards into the space the button will occupy. That is a
   fair trade for a field whose contents hold still. */
const CMD_BTN = 38;
const CMD_GAP = 8;
/* how far the button has to travel to be fused into the bar:
   its whole width plus the gap it would otherwise sit across,
   which lands its right edge exactly on the bar's */
const CMD_TUCK = CMD_BTN + CMD_GAP;
/* the reference's curve — a little past its target and back,
   so the neck snaps rather than easing apart */
const CMD_MORPH = { duration: 520, ease: "cubic-bezier(0.22, 1.3, 0.71, 1)" };

/* 28 is half of the bar's 56px height — the pill it already
   is, so the slider only runs downwards from the default. */
const CMD_CORNER = 28;

/* vigil 适配：与原版（自持 q 状态）不同，草稿由父组件持有
   （切换会话/历史页时不丢），故为受控组件；busy 时按钮留在
   外面转圈，而不是送出后就缩回去。 */
export default function CommandBar({
  value,
  onChange,
  onSend,
  busy = false,
  disabled = false,
  placeholder = "Ask anything...",
  inputRef,
  /* 上层可以先吃按键（小说对话框的「/」指令表要 Arrow/Enter/Esc）：
     返回 true = 已处理，命令条不再把它当发送。 */
  onKeyDown,
  /* How far apart the bar and the button still bridge, px, and
     it is deliberately LOW. A long neck reads as the button
     being reluctant to leave; a short one reads as it snapping
     off, which is what a control appearing the instant you
     type should feel like. */
  bridge = 3,
  /* how sharp the liquid edge is */
  edge = 22,
  /* the bar's corner, 0..28 */
  corner = CMD_CORNER,
}) {
  const [live, setLive] = useState(false);

  /* ── OPEN ON FOCUS, NOT ON THE FIRST CHARACTER ────────────
     It used to key off content alone: the button appeared with
     the first keystroke and vanished when you deleted it,
     which puts the largest movement in the component in the
     middle of typing — the one moment you are looking at the
     words rather than at the bar.

     Clicking into the field is the moment you have decided to
     send something, so that is when the bar offers the way to.
     Content still counts on its own, so a field filled
     programmatically or restored from a draft opens it too.
     vigil: busy 也算——回复在途时按钮留在外面，转圈就是进度。 */
  const has = live || !!value.trim() || busy;

  /* ── send, and nothing after it ──────────────────────────
     The send empties the field, and the button merges back into
     the bar it came from — unless a reply is in flight, in
     which case it stays out and spins. */
  const run = () => {
    /* it is not reachable with nothing to send — it is inside
       the bar and hidden — but Enter still arrives here */
    if (!has || disabled || busy) return;
    onSend?.();
  };

  return (
    <div
      className="cmd-root"
      style={{ "--cmd-r": `${clamp(corner, 0, CMD_CORNER)}px` }}
    >
      {/* OPAQUE FILL. --pane is rgba glass, and the goo's alpha
          contrast erases anything under about 0.39 — a
          translucent bar would not look faint here, it would
          not be drawn at all. vigil: fill 就是 --card，随主题
          明暗自然翻转。 */}
      <Liquid
        className="cmd-goo"
        blur={bridge}
        contrast={edge}
        fill="var(--card)"
        /* NO SHADOW AT ALL. It carried a 1px ring first, which
           the Stroke switch could not turn off, and then a soft
           drop shadow — and the bar does not need lifting off
           anything. It is a flat body on a flat card, and the
           only edge it should ever draw is the one Stroke asks
           for. */
        filterPadding={60}
      >
        {/* x is never set: the bar stays exactly where it is.
            类名用 --bar/--go 修饰：库会把剪影 SVG 插在 group 的
            第一个子元素处，:first-child 会命中 SVG 而不是这里 */}
        <Liquid.Item className="cmd-slot cmd-slot-bar" transition={CMD_MORPH}>
          {/* the bar gives up the width the button is taking — see .cmd */}
          <div className="cmd" data-has={has || undefined} data-disabled={disabled || undefined}>
            <input
              ref={inputRef}
              value={value}
              placeholder={placeholder}
              disabled={disabled}
              onChange={(e) => onChange?.(e.target.value)}
              onFocus={() => setLive(true)}
              /* it closes again when you leave — unless there
                 is something in it, which `has` already covers */
              onBlur={() => setLive(false)}
              onKeyDown={(e) => {
                if (onKeyDown?.(e)) return;
                if (e.key === "Enter") run();
              }}
              onPointerDown={(e) => e.stopPropagation()}
            />
          </div>
        </Liquid.Item>

        {/* One slot, two faces. At rest it is tucked inside the
            bar's right end and reads as a control within it; the
            first character typed pushes it out and the goo necks
            and breaks. */}
        <Liquid.Item
          className="cmd-slot cmd-slot-go"
          x={has ? 0 : -CMD_TUCK}
          transition={CMD_MORPH}
        >
          <button
            type="button"
            className="cmd-go"
            /* shown on focus, filled once there is something
               to send — see .cmd-go */
            data-on={has}
            data-armed={!!value.trim() || undefined}
            data-busy={busy || undefined}
            tabIndex={has ? 0 : -1}
            aria-hidden={!has}
            disabled={disabled}
            onClick={run}
            onPointerDown={(e) => e.stopPropagation()}
            aria-label="发送"
          >
            {busy
              ? <LoaderCircle size={20} strokeWidth={2} className="cmd-spin" />
              : <ArrowUp size={20} strokeWidth={2} />}
          </button>
        </Liquid.Item>
      </Liquid>
    </div>
  );
}
