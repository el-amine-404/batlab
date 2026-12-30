import "@/styles/device.css";
import { Camera, ExternalLink, Images } from "lucide-react";

import { Crumbs } from "@/components/Crumbs";
import { Problem, Skeleton } from "@/components/ui";
import { fmt, useData } from "@/lib/hooks";

type Device = {
  camera: string; name: string; page?: string; series?: boolean; brand?: string; about?: string; picture?: string | null; url?: string;
  specs: { label: string; value: string }[]; found: boolean; by_hand?: boolean; sources?: { label: string; url: string }[]; photos: number; videos: number; first: number | null; last: number | null; problem: string;
};

/** #/devices/<camera as the files say it>: what the camera or phone is, and what it took here. */
export function DevicePage({ path }: { path: string }) {
  const camera = decodeURIComponent(path.slice("#/devices/".length).split("?")[0]);
  const { data, error } = useData<Device>(`/devices/${encodeURIComponent(camera)}`, 86_400_000);
  const years = data?.first ? (data.first === data.last ? `in ${data.first}` : `from ${data.first} to ${data.last}`) : "";
  return (
    <main className="wrap">
      <section className="card device-page" aria-labelledby="device-h">
        <Crumbs items={[{ label: "Photos", href: "#/photos" }, { label: data?.name ?? camera }]} />
        {error && <Problem text={error} />}
        {!data && !error && <Skeleton height={260} />}
        {data && (
          <>
            <div className="device-head">
              <div className="device-pic">{data.picture ? <img src={data.picture} alt={data.name} /> : <Camera size={56} aria-hidden />}</div>
              <div>
                <h1 id="device-h">{data.name}</h1>
                {data.about && <p className="sub">{data.about}</p>}
                <p className="sub">The files call it <span className="mono">{data.camera}</span>.</p>
                <p className="device-took"><b>{fmt(data.photos)}</b> {data.photos === 1 ? "photo" : "photos"}{data.videos ? <> and <b>{fmt(data.videos)}</b> {data.videos === 1 ? "video" : "videos"}</> : null} here, {years}</p>
                <a className="btn primary small" href={`#/photos?camera=${encodeURIComponent(data.camera)}`}><Images size={15} aria-hidden />See all it took</a>
              </div>
            </div>
            {data.problem && <Problem text={`The specs couldn't be looked up just now: ${data.problem}`} />}
            {data.series && <p className="note">Wikipedia has no page on this model: the specs below are of the whole line ({data.page}), and may differ.</p>}
            {data.specs.length > 0 ? (
              <dl className="device-specs">
                {data.specs.map((s) => <div key={s.label}><dt>{s.label}</dt><dd>{s.value}</dd></div>)}
              </dl>
            ) : !data.problem && <p className="empty">No specs found for it{data.found ? " on its page" : ": Wikipedia has no page by that name"}.</p>}
            {data.by_hand && <p className="sub device-source">No list or Wikipedia page knows it: written here from {(data.sources ?? []).map((x, i) => <span key={x.url}>{i ? ", " : ""}<a href={x.url} target="_blank" rel="noopener noreferrer">{x.label}</a></span>)}.</p>}
            {!data.by_hand && data.url && <p className="sub device-source">From Wikipedia{data.page && data.page !== data.name ? ` (${data.page})` : ""}; the name as sold from Google&apos;s list of Android devices.
              {" "}<a href={data.url} target="_blank" rel="noopener noreferrer">Its page <ExternalLink size={12} aria-hidden /></a></p>}
          </>
        )}
      </section>
    </main>
  );
}
