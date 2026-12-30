/** The kinds of places of one's own, as the server describes them (GET /place-types): the form, the icons and
 * the groups are drawn from this, so a new kind needs nothing here. Names are made by the server too. */
import {
  BedDouble, Binoculars, Briefcase, Castle, Church, Coffee, Droplets, GraduationCap, Hospital, Hotel, House, HouseHeart, KeyRound, Landmark,
  MapPin, Mountain, PartyPopper, Route, School, Signpost, Store, Sun, Tent, TowerControl, TrainFront, TreeDeciduous, TreePalm, Trees, Trophy,
  Umbrella, Utensils, WavesHorizontal, Wheat, type LucideIcon,
} from "lucide-react";

import { request } from "@/lib/api";

export type Choice = { value: string; label: string; icon: string };
export type FieldSpec = { key: string; label: string; kind: "text" | "year" | "choice" | "people"; hint: string; fill: string; choices: Choice[] };
export type KindSpec = { key: string; label: string; group: string; icon: string; about: string; address: string[]; private: boolean; fields: FieldSpec[] };
export type Catalogue = { groups: { key: string; label: string }[]; address: { key: string; label: string }[]; kinds: KindSpec[] };
export type Details = Record<string, string>;

const ICONS: Record<string, LucideIcon> = {
  "house": House, "house-heart": HouseHeart, "bed-double": BedDouble, "hotel": Hotel, "key-round": KeyRound, "tent": Tent, "landmark": Landmark,
  "church": Church, "castle": Castle, "tower-control": TowerControl, "umbrella": Umbrella, "waves-horizontal": WavesHorizontal, "trees": Trees,
  "mountain": Mountain, "droplets": Droplets, "sun": Sun, "wheat": Wheat, "tree-deciduous": TreeDeciduous, "binoculars": Binoculars,
  "tree-palm": TreePalm, "signpost": Signpost, "route": Route, "store": Store, "utensils": Utensils, "coffee": Coffee, "party-popper": PartyPopper,
  "trophy": Trophy, "hospital": Hospital, "train-front": TrainFront, "school": School, "graduation-cap": GraduationCap, "briefcase": Briefcase,
  "map-pin": MapPin,
};

/** The icon of that name (a pin for one not known). */
export const iconOf = (name: string | undefined): LucideIcon => (name && ICONS[name]) || MapPin;

let kept: Promise<Catalogue> | null = null;
/** The catalogue, asked once a visit. */
export function catalogue(): Promise<Catalogue> {
  kept ??= request<Catalogue>("/place-types").catch((e) => { kept = null; throw e; });
  return kept;
}
