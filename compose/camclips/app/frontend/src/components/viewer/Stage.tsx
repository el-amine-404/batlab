/** The picture, or two side by side: photos, the moving picture and the sharp still, one over the other. */
import { useEffect, useRef } from "react";

import { useView, type View } from "@/lib/view";

function Screen({ view, index }: { view: View; index: number }) {
  const pane = useRef<HTMLDivElement>(null);
  const map = useRef<HTMLDivElement>(null);
  const small = useRef<HTMLCanvasElement>(null);
  const frame = useRef<HTMLElement>(null);
  const focused = useView(view, (s) => s.cam === index);
  const shown = useView(view, (s) => s.two || s.cam === index);

  useEffect(() => view.attach(index, pane.current!), [view, index]);

  // The small map: the whole picture, and a frame around what is in sight.
  useEffect(() => {
    let last = 0;
    const draw = (force: boolean) => {
      const now = view.panes[index];
      if (!now || !map.current || !frame.current) return;
      const zoomed = now.zoom.k > 1;
      map.current.hidden = !zoomed;
      if (!zoomed) return;
      const seen = now.zoom.seen();
      Object.assign(frame.current.style, {
        left: `${seen.left * 100}%`, top: `${seen.top * 100}%`, width: `${seen.width * 100}%`, height: `${seen.height * 100}%`,
      });
      if (!force && performance.now() - last < 250) return;
      last = performance.now();
      try {
        small.current?.getContext("2d")?.drawImage(now.picture, 0, 0, 320, 180);
      } catch {
        // no picture yet
      }
    };
    const off = view.subscribe(() => draw(false));
    const timer = window.setInterval(() => draw(true), 500);
    return () => {
      off();
      window.clearInterval(timer);
    };
  }, [view, index]);

  const go = (event: React.PointerEvent) => {
    const r = map.current!.getBoundingClientRect();
    view.panes[index]?.zoom.centre((event.clientX - r.x) / r.width, (event.clientY - r.y) / r.height);
  };
  return (
    <div ref={pane} className={`pane${focused ? " f" : ""}`} hidden={!shown} role="img" aria-label={view.cameras[index].name}>
      <div className="lens" data-lens="">
        <canvas data-photos="" width={640} height={360} />
        <canvas data-still="" hidden />
        <video data-video="" muted playsInline hidden />
      </div>
      <div ref={map} className="mini" hidden
           onPointerDown={(e) => { e.stopPropagation(); e.currentTarget.setPointerCapture(e.pointerId); go(e); }}
           onPointerMove={(e) => e.currentTarget.hasPointerCapture(e.pointerId) && go(e)} onPointerUp={(e) => e.stopPropagation()}>
        <canvas ref={small} width={320} height={180} /><i ref={frame} />
      </div>
    </div>
  );
}

export function Stage({ view }: { view: View }) {
  const two = useView(view, (s) => s.two);
  return (
    <div className={`stage${two ? " two" : ""}`}>
      {view.cameras.map((c, n) => <Screen key={c.id} view={view} index={n} />)}
    </div>
  );
}
