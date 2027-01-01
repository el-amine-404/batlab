import "@/styles/placestabs.css";
import { Camera, House, Landmark, Sparkles } from "lucide-react";

/** The top of Places: its two kinds as tabs, and one line saying what the open one is. */
export function PlacesTabs({ active, count, toName }: { active: "mine" | "found" | "homes" | "shown"; count?: number; toName?: number }) {
  return (
    <div className="places-top">
      <h1 id="places-h">Places</h1>
      <div className="places-tabs" role="tablist" aria-label="Places">
        <a role="tab" aria-selected={active === "mine"} href="#/my-places" className={active === "mine" ? "on" : undefined}>
          <Camera size={16} aria-hidden />Your places{active === "mine" && count !== undefined ? <span className="n">{count}</span> : null}</a>
        <a role="tab" aria-selected={active === "found"} href="#/my-places?tab=found" className={active === "found" ? "on" : undefined}>
          <Sparkles size={16} aria-hidden />To name{toName ? <span className="n">{toName}</span> : null}</a>
        <a role="tab" aria-selected={active === "homes"} href="#/my-places?tab=homes" className={active === "homes" ? "on" : undefined}>
          <House size={16} aria-hidden />Homes</a>
        <a role="tab" aria-selected={active === "shown"} href="#/places" className={active === "shown" ? "on" : undefined}>
          <Landmark size={16} aria-hidden />Shown in photos{active === "shown" && count !== undefined ? <span className="n">{count}</span> : null}</a>
      </div>
      <p className="places-kind-line">{active === "found"
        ? <>Spots your photos were taken at that none of your places is near, the most photos first. Name one to save it as a place: its photos are then set to its point, exactly.</>
        : active === "homes"
        ? <>The years you lived at each of your homes: the family folders of those years get that home as their guess. Two homes in one year give none.</>
        : active === "mine"
        ? <>Where the camera was: a home, a beach, a hotel. Saved once, then picked by name when setting a photo&apos;s place. A private one (a home) gives the photos only its town and country.</>
        : <>What a photo shows, wherever it was taken from: the Eiffel Tower seen from across the river. Set in a photo&apos;s &ldquo;What it shows&rdquo;.</>}</p>
    </div>
  );
}
