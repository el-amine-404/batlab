import { useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { toast } from "sonner";

import { Failed, Loading, PageHeader } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, errorText, type Settings, type SettingsPatch } from "@/lib/api";
import { keys, useSettings } from "@/lib/queries";

type Numeric = "default_poll_minutes" | "keep_days" | "failing_after" | "backfill_posts";

const NUMBERS: { key: Numeric; label: string; help: string; min: number; max: number }[] = [
  { key: "default_poll_minutes", label: "Read a new feed every (minutes)", min: 15, max: 1440,
    help: "Unless the feed says otherwise. Reddit limits how often one address asks: every feed shares it." },
  { key: "backfill_posts", label: "History a new feed takes (posts)", min: 0, max: 1000,
    help: "From PullPush, Reddit's archive, a few days behind. 0 starts a feed with what is new." },
  { key: "keep_days", label: "Keep posts for (days)", min: 0, max: 3650,
    help: "Older posts are forgotten, and leave the feeds. 0 keeps them all." },
  { key: "failing_after", label: "A feed fails after (reads in a row)", min: 1, max: 50,
    help: "Then it is said to be failing (the notification), and again every 3 days until it works again." },
];

export default function GeneralPage() {
  const client = useQueryClient();
  const { data, error, isPending, refetch } = useSettings();
  const [form, setForm] = useState<Record<keyof Settings, string>>();
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState("");

  useEffect(() => {
    if (data) setForm(Object.fromEntries(Object.entries(data).map(([k, v]) => [k, String(v)])) as Record<keyof Settings, string>);
  }, [data]);

  if (isPending || (!error && !form)) return <Loading />;
  if (error || !form || !data) return <Failed error={error} retry={() => void refetch()} />;

  const save = async (event: FormEvent) => {
    event.preventDefault();
    // Only what changed: the rest keeps its value, even if another tab changed it meanwhile.
    const patch: SettingsPatch = {};
    for (const { key } of NUMBERS) if (Number(form[key]) !== data[key]) patch[key] = Number(form[key]);
    if (form.public_url.trim() !== data.public_url) patch.public_url = form.public_url.trim();
    if (link.trim()) patch.reddit_feed_link = link.trim();
    await send(patch);
  };

  // The rss file old.reddit downloads when its RSS button is tapped: its own address carries the key.
  const fromFile = async (file: File | undefined) => {
    if (!file) return;
    const text = (await file.slice(0, 200_000).text()).replaceAll("&amp;", "&");
    const feed = text.match(/[?&]feed=([0-9a-f]{16,64})/)?.[1];
    const user = text.match(/[?&]user=([A-Za-z0-9_-]{3,20})/)?.[1];
    if (!feed || !user) {
      return toast.error("This file has no private feed key. Hold the RSS button instead, Copy Link, and paste it.");
    }
    await send({ reddit_feed_link: `https://old.reddit.com/.rss?feed=${feed}&user=${user}` }, `Saved: subfeed reads Reddit as u/${user}`);
  };

  const send = async (patch: SettingsPatch, done = "Saved") => {
    if (!Object.keys(patch).length) return toast.info("Nothing changed.");
    setBusy(true);
    try {
      client.setQueryData(keys.settings, await api.saveSettings(patch));
      setLink("");
      toast.success(done);
    } catch (caught) {
      toast.error(errorText(caught, "Couldn't save the settings."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader eyebrow="Settings" title="General" description="How subfeed reads the feeds, and what it keeps." />
      <form onSubmit={save}>
        <Card className="flex flex-col gap-5 p-5">
          {NUMBERS.map(({ key, label, help, min, max }) => (
            <div key={key} className="flex flex-col gap-1.5">
              <Label htmlFor={key}>{label}</Label>
              <Input id={key} type="number" min={min} max={max} required value={form[key]} className="max-w-40"
                     onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
              <p className="text-xs text-muted-foreground">{help}</p>
            </div>
          ))}
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="public_url">The page's address</Label>
            <Input id="public_url" type="url" value={form.public_url} placeholder="http://subfeed.homelab.lan"
                   onChange={(e) => setForm({ ...form, public_url: e.target.value })} />
            <p className="text-xs text-muted-foreground">For links in messages. Empty: messages carry none.</p>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="reddit_feed_link">Reddit account</Label>
            {data.reddit_user && (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span>Reads Reddit as <strong>u/{data.reddit_user}</strong>.</span>
                <Button type="button" variant="secondary" size="sm" disabled={busy}
                        onClick={() => void send({ reddit_feed_link: "" }, "Removed: subfeed reads Reddit signed out")}>
                  Remove
                </Button>
              </div>
            )}
            <Input id="reddit_feed_link" type="password" autoComplete="off" value={link}
                   placeholder={data.reddit_user ? "Paste another link to change it" : "https://old.reddit.com/.rss?feed=…&user=…"}
                   onChange={(e) => setLink(e.target.value)} />
            <label className="text-sm">
              <span className="text-muted-foreground">Or the rss file Reddit downloaded: </span>
              <input type="file" accept=".rss,.xml,.txt,application/rss+xml,application/atom+xml,text/xml,*/*" disabled={busy}
                     className="text-sm file:mr-2 file:rounded-md file:border file:border-border file:bg-secondary file:px-3 file:py-1.5"
                     onChange={(e) => { void fromFile(e.target.files?.[0]); e.target.value = ""; }} />
            </label>
            <p className="text-xs text-muted-foreground">
              For subreddits Reddit shows only to people signed in. Open old.reddit.com/prefs/feeds signed in, copy any
              RSS link, paste it here. The account needs Show mature content on for 18+ subreddits. Kept secret: never shown again.
            </p>
          </div>
          <Button type="submit" className="self-start" disabled={busy}>{busy && <Loader2 className="animate-spin" />} Save</Button>
        </Card>
      </form>
    </>
  );
}
