<script lang="ts">
  // A small colour picker of the app's own: the system's (GTK, Windows, macOS) differ per computer, open
  // as a separate window and don't follow the app's theme. Plain CSS gradients, no packages.
  let { value, onpreview, oncommit }: {
    value: string;
    /** While dragging, at most once per frame. */
    onpreview: (hex: string) => void;
    /** When a drag ends. */
    oncommit: (hex: string) => void;
  } = $props();

  function toHsv(hex: string): [number, number, number] {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
    let h = 0;
    if (d) h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return [(h * 60 + 360) % 360, max ? d / max : 0, max];
  }

  function toHex(h: number, s: number, v: number): string {
    const f = (n: number) => {
      const k = (n + h / 60) % 6;
      return Math.round(255 * (v - v * s * Math.max(0, Math.min(k, 4 - k, 1))));
    };
    return "#" + [f(5), f(3), f(1)].map((c) => c.toString(16).padStart(2, "0")).join("");
  }

  // svelte-ignore state_referenced_locally
  let [hue, sat, val] = $state(toHsv(value));
  let frame = 0;
  const current = () => toHex(hue, sat, val);

  // Typed hex codes and other outside changes move the handles, but not while dragging.
  let dragging = false;
  $effect(() => {
    if (!dragging && value !== current()) [hue, sat, val] = toHsv(value);
  });

  function preview() {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      onpreview(current());
    });
  }

  function drag(event: PointerEvent, update: (x: number, y: number) => void) {
    const target = event.currentTarget as HTMLElement;
    const box = target.getBoundingClientRect();
    const move = (e: PointerEvent) => {
      update(Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)), Math.min(1, Math.max(0, (e.clientY - box.top) / box.height)));
      preview();
    };
    const end = () => {
      target.removeEventListener("pointermove", move);
      target.removeEventListener("pointerup", end);
      target.removeEventListener("pointercancel", end);
      cancelAnimationFrame(frame);
      frame = 0;
      dragging = false;
      oncommit(current());
    };
    dragging = true;
    target.setPointerCapture(event.pointerId);
    target.addEventListener("pointermove", move);
    target.addEventListener("pointerup", end);
    target.addEventListener("pointercancel", end);
    move(event);
  }
</script>

<div class="picker">
  <div
    class="square" role="slider" aria-label="Saturation and brightness" aria-valuenow={Math.round(sat * 100)} tabindex="-1"
    style:--hue={hue} onpointerdown={(e) => drag(e, (x, y) => { sat = x; val = 1 - y; })}
  >
    <span class="handle" style:left="{sat * 100}%" style:top="{(1 - val) * 100}%"></span>
  </div>
  <div
    class="hue" role="slider" aria-label="Hue" aria-valuenow={Math.round(hue)} tabindex="-1"
    onpointerdown={(e) => drag(e, (x) => { hue = x * 359.9; })}
  >
    <span class="handle" style:left="{(hue / 360) * 100}%"></span>
  </div>
</div>

<style>
  .picker { display: grid; gap: 8px; padding: 4px 10px 8px; }
  .square {
    position: relative; height: 120px; border-radius: 6px; cursor: crosshair; touch-action: none;
    background: linear-gradient(to top, #000, transparent), linear-gradient(to right, #fff, hsl(var(--hue) 100% 50%));
  }
  .hue {
    position: relative; height: 14px; border-radius: 7px; cursor: ew-resize; touch-action: none;
    background: linear-gradient(to right, #f00, #ff0, #0f0, #0ff, #00f, #f0f, #f00);
  }
  .handle {
    position: absolute; width: 14px; height: 14px; border-radius: 50%; border: 2px solid #fff;
    box-shadow: 0 0 0 1px rgb(0 0 0 / 0.45); transform: translate(-50%, -50%); pointer-events: none;
  }
  .hue .handle { top: 50%; }
</style>
