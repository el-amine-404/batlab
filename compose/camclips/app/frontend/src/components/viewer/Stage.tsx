/** The picture, or two side by side: photos, the moving picture and the sharp still, one over the other. */
import { useEffect, useRef } from "react";
import { type ReactZoomPanPinchContentRef, TransformComponent, TransformWrapper } from "react-zoom-pan-pinch";
import "react-zoom-pan-pinch/dist/styles.css";

import { useView, type View } from "@/lib/view";
import { calm, MAX_ZOOM } from "@/lib/zoom";

/** A second tap within this long is a double one: it zooms instead of playing (ms). */
const DOUBLE = 240;

function Screen({ view, index }: { view: View; index: number }) {
  const pane = useRef<HTMLDivElement>(null);
  const lib = useRef<ReactZoomPanPinchContentRef>(null);
  const zoomed = useView(view, () => (view.panes[index]?.zoom.k ?? 1) > 1);
  const map = useRef<HTMLDivElement>(null);
  const small = useRef<HTMLCanvasElement>(null);
  const frame = useRef<HTMLElement>(null);
  const focused = useView(view, (s) => s.cam === index);
  const shown = useView(view, (s) => s.two || s.cam === index);

  useEffect(() => view.attach(index, pane.current!, lib.current!), [view, index]);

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

  // One tap plays or pauses, two zoom. The first tap on the other camera only chooses it.
  const chose = useRef(false);
  const tap = useRef(0);
  const click = (event: React.MouseEvent) => {
    if (tap.current) {
      window.clearTimeout(tap.current);
      tap.current = 0;
      const zoom = view.panes[index]?.zoom;
      zoom?.glide(zoom.k > 1 ? 1 : 3, event.clientX, event.clientY);
      return;
    }
    const only = chose.current;
    tap.current = window.setTimeout(() => {
      tap.current = 0;
      if (!only) view.toggle();
    }, DOUBLE);
  };
  useEffect(() => () => window.clearTimeout(tap.current), []);

  return (
    <div ref={pane} className={`pane${focused ? " f" : ""}`} hidden={!shown} role="img" aria-label={view.cameras[index].name}
         onPointerDownCapture={() => (chose.current = view.focus(index))} onWheelCapture={() => view.focus(index)} onClick={click}>
      <TransformWrapper ref={lib} minScale={1} maxScale={MAX_ZOOM} centerOnInit centerZoomedOut
                        doubleClick={{ disabled: true }} zoomAnimation={{ disabled: true }}
                        // At rest a finger scrolls the page; zoomed in, it moves the picture.
                        panning={{ disabled: !zoomed, velocityDisabled: calm }}
                        onTransform={() => { const now = view.panes[index]; if (now) view.zoomed(now); }}>
        <TransformComponent wrapperClass="glass" contentClass="lens" disableStyleInjection>
          <canvas data-photos="" width={640} height={360} />
          <canvas data-still="" hidden />
          <video data-video="" muted playsInline hidden />
        </TransformComponent>
      </TransformWrapper>
      <div ref={map} className="mini" hidden onClick={(e) => e.stopPropagation()}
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
