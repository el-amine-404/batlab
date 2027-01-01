import "@/styles/lazyphotoview.css";
import { Suspense, lazy, useState, type ComponentProps } from "react";

import type * as ViewerModule from "@/components/PhotoView";

// The photo viewer is a big piece (zoom, faces, places, frames): fetched once the page is idle, or when a photo is
// first pointed at, not with the grid. Once here it is drawn directly: going through lazy() again would show the
// fallback, which React then keeps for at least 300 ms.
let ready: typeof ViewerModule | null = null;
let asking: Promise<typeof ViewerModule> | null = null;
const load = () => (asking ??= import("@/components/PhotoView").then((m) => (ready = m)));
const Viewer = lazy(() => load().then((m) => ({ default: m.PhotoView })));

/** Start fetching the viewer's code (once), e.g. when the mouse rests on a photo. */
export function preloadPhotoView() {
  void load();
}

/** Fetch the viewer once the page has nothing else to do (Safari has no requestIdleCallback: a short wait). */
export function preloadWhenIdle() {
  const w = window as Window & { requestIdleCallback?: (f: () => void, o?: { timeout: number }) => number };
  if (w.requestIdleCallback) w.requestIdleCallback(preloadPhotoView, { timeout: 4000 });
  else setTimeout(preloadPhotoView, 2500);
}

export function PhotoView(props: ComponentProps<typeof ViewerModule.PhotoView>) {
  // Chosen once, when it opens: switching from lazy() to the direct one later would make the viewer again (its
  // note, its open panels lost at the first change after the code came).
  const [direct] = useState(() => ready);
  if (direct) return <direct.PhotoView {...props} />;
  return (
    <Suspense fallback={<div className="lightbox" role="dialog" aria-modal="true" aria-label="The whole photo" aria-busy="true" />}>
      <Viewer {...props} />
    </Suspense>
  );
}
