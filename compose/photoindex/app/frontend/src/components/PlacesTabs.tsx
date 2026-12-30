import "@/styles/placestabs.css";
import { Camera, Landmark } from "lucide-react";

/** The top of Places: its two kinds as tabs, and what each is, side by side, so the difference is plain. */
export function PlacesTabs({ active, count }: { active: "mine" | "shown"; count?: number }) {
  return (
    <div className="places-top">
      <h1 id="places-h">Places</h1>
      <div className="places-tabs" role="tablist" aria-label="The two kinds of places">
        <a role="tab" aria-selected={active === "mine"} href="#/my-places" className={active === "mine" ? "on" : undefined}>
          <Camera size={16} aria-hidden />Where taken: your places{active === "mine" && count !== undefined ? <span className="n">{count}</span> : null}</a>
        <a role="tab" aria-selected={active === "shown"} href="#/places" className={active === "shown" ? "on" : undefined}>
          <Landmark size={16} aria-hidden />Shown in photos{active === "shown" && count !== undefined ? <span className="n">{count}</span> : null}</a>
      </div>
      <div className="places-kinds">
        <div className={`places-kind${active === "mine" ? " on" : ""}`}>
          <b><Camera size={14} aria-hidden /> Where taken</b>
          <span>Where the camera was: a home, a park, a beach. Saved here once, then picked by name when setting a photo&apos;s Place
            (its GPS). A private one (a home) gives the photos only its town and country.</span>
        </div>
        <div className={`places-kind${active === "shown" ? " on" : ""}`}>
          <b><Landmark size={14} aria-hidden /> Shown in photos</b>
          <span>What a photo shows, wherever it was taken from: the Eiffel Tower seen from across the river. Said in a photo&apos;s
            &ldquo;What it shows&rdquo;; goes into the photos as the place shown.</span>
        </div>
      </div>
    </div>
  );
}
