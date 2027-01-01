# photoindex

The photo library's index: every file under `/mnt/storage/data/photos/library`
with its hashes, its main tags and its history, in one SQLite file
(`${VOLUMES_ROOT}/photoindex/index.db`). It only reads the library. Its
dashboard is at photos.homelab.lan. Later steps build on it: the offline
tagging journal and people (the plan: `photos/README.md`).

## Each night (03:00)

1. **Scan**: list every file and its stat, in seconds. Compared with the index,
   a file is new, changed (size, mtime, ctime or inode moved), moved (same
   inode at a new path), or gone. Nothing is read yet.
2. **Tags**: exiftool reads the tags of new and changed files: date and time
   zone, GPS and its precision, orientation and rotation, size, length, camera,
   Live Photo id, people (XMP PersonInImage and face regions). Sidecars
   (`.xmp`, `.aae`) are read too and linked to their photo, in any case
   (`a.jpg.xmp`, `a.JPG.XMP`, `a.xmp` when only one photo is called `a`).
3. **Hash**: two hashes of each new or changed file.
   - `blake3`, the whole file: exact copies and bit rot.
   - `data_md5`, exiftool's ImageDataHash of the picture or video data only,
     the hash photo-tools checks after every write: it stays the same when tags
     change, so it follows a photo through edits and moves.
4. **Scrub**: 15 GB of files not written since they were hashed are read again
   straight from the disk, the longest unchecked first (the whole library in
   about a month). See *Bit rot*.
5. **Fingerprints and faces** of every photo and video whose picture data is
   new (a tag edit or a move keeps them; see *Fingerprints and faces*).
6. **Duplicates**: the candidate pairs, rebuilt from the hashes and
   fingerprints in seconds. Nothing is ever deleted.
7. **Backup**: a consistent copy of the index in `backups/` (3 kept), which
   restic saves with the other volumes.

The first run starts as soon as the container starts and goes on until every
file is hashed and fingerprinted; then a card says "Photo library index
built". The library disk is on a USB 2 port (about 35 MB/s), so the first
hashing of 450 GB takes about 4 hours; on USB 3 it would be about 1. Runs stop between two files, so a restart only
loses the file being read.

## Safety

- The library is mounted read-only.
- A scan that would mark more than 20 % of the files as gone at once, or finds
  the library empty or unreadable, records nothing and sends one card (an
  unmounted disk must not look like a deleted library). Moves are matched
  first, so moving a whole theme is fine.
- Files are never forgotten: a deleted file keeps its row and hashes, so a
  copy of it that comes back is recognised.
- lab2 stays cool enough: at most 7 CPUs (one left for Frigate), the lowest normal disk
  priority, and work waits while lab2 is above 90 °C and goes on at 86 °C (the user's
  limit, raised from 85/82 on 2026-12-26; the i5-8350U is rated to 100 °C and throttles
  itself before that; lab2 has no battery). When work keeps stopping for heat (5 pauses
  in 10 minutes, half of that time waiting) a Discord card says so, at most every 2 hours.

## Edits from Dolphin

The photo tools (`photos/photo-tools`) say which files they just edited: `POST /api/v1/changes` with
`{"paths": [...]}` (relative to the library), with an API key that has only **Report edits**
(`docker exec photoindex admin add-key photo-tools --can changes`). photoindex reads those files again within
about a minute, as a night's run would: their rows, tags and data hashes, and their sidecars' (`changes.py`).

- One request per action (an action on a whole folder too); the queue waits for 10 s without a new request,
  at most 2 minutes, then reads everything queued at once, under the run's lock (never beside a run; a run
  empties the queue of what it read itself).
- A file edited again before it was read is read once, as it is then; a file edited while it is being read is
  read again afterwards.
- A turned photo (orientation or rotation changed): its faces are turned with it, so names and groups stay;
  its thumbnails and face pictures are made again; its fingerprint is made again at the next run. A date or a
  place changes no picture, so nothing else is redone. A file whose picture itself changed has its faces found
  again at the next run, the named ones kept.
- Paths the index doesn't know (new, moved, deleted) wait for the night's scan, which sees the whole library.
- `GET /api/v1/changes`: how many are waiting, and the last reading's counts.

## Fingerprints and faces

Chosen on 2026-12-26 by a benchmark of the library's own pictures (Dolphin's
thumbnails, nothing copied off lab2), allowing no false match among 19,900
pairs of different photos:

| What | Chosen | Result | Others tried |
|---|---|---|---|
| Copies | SSCD (Meta's copy detection), 512 numbers | 99.4 % of edited copies found; crops, turns, re-encodes | PDQ 84.9 %, PDQ with its 8 turned forms 97.9 % (kept too, 1 ms), pHash 83.5 %, dHash 81.7 % |
| Faces found | SCRFD-10G | 717 faces in 400 photos, the hard ones too | YuNet 681, more false ones |
| Who it is | ArcFace R50 (InsightFace buffalo_l, as Immich) | 97.9 % right person among 5, sisters told apart 61 % at 1 % false | Glint R100 the same at 7x the time, SFace 95.9 % |

- A **copy** needs two pieces of evidence: SSCD says it looks the same, and it
  was taken at the same second (or one of them has no date, as WhatsApp
  copies). Burst shots, 1 to 10 s apart, look the same to every method; they
  are **similar shots**. The same view at another time is a **look-alike**.
- **Videos**: one frame every max(5 s, length / 60), reached by seeking, at
  480 px. Every frame gets a fingerprint, so a cut or a joined video is found
  (**video-copy** when 60 % of the frames are in the other, **video-overlap**
  from 20 %). Faces are looked for on 8 frames spread over each video.
- Photos are decoded at 1280 px, turned as people see them; HEIC through
  pillow-heif. Faces keep their box and 5 landmarks (0-1 of the picture), so
  they can later be written as MWG regions.
- **Who is likely in a video** (`videopeople.py`): each frame's face is compared with every face named in the photos (filtered photos left out); the person of
  the most alike, at 60 % or more, is seen in that frame, and someone seen in 2 frames or more is likely in it.
  The person's page lists those videos (Likely in N videos: open one to check, untick, then Yes or Not in
  these), and the photo view of a video shows them (In it / Not). Yes says they are in it as by hand
  (`photo_people`, in the History, found by searching for them); Not keeps them from being suggested for it
  again (`video_marks`). Made again in the nightly run when a face was named, taken or added, and with
  Group again; 4 s on the library. Measured 2026-12-31: 737 of 1,612 videos, 31 people; of the 1,041 in a
  folder with named photos, 95 % name someone named in that folder's photos too. Not measured otherwise (no
  video was named to check against). Naming faces in photos does not teach the face model anything; the
  photo groups are made from the faces alone, and a group most of whose faces are named suggests the rest.
- **A video's faces, named in the viewer** (Faces in it, `GET/POST /videos/{id}/faces`): one row per person,
  the faces of different frames at least 45 % alike joined (two faces of one frame never: measured on 300
  videos, two people in one frame reach 50 % in 0.2 % of pairs), each face's picture cut from its own frame
  (`faces.crop`, once, kept). A row shows the 3 people named in the photos it is most like, from 40 %, with how
  alike: a guess to check by eye, never named by itself; old small videos (352 × 288) give 40-60 %. Naming a
  row names all its faces at once (`people.set_faces`, one change in the History): the video is then found
  with them and no longer suggested; Not family, Not a person here as for a photo's face. 5-40 ms a video on
  lab2 (the named faces kept in memory, read again after a change, 0.8 s).
- The three networks are in `${VOLUMES_ROOT}/photoindex/models` and are checked
  against their SHA-256 (in `docker-compose.yml`) before use. SSCD was turned
  into ONNX from Meta's TorchScript file, giving the same numbers (cosine 1.0);
  buffalo_l comes from Immich's copy on Hugging Face (`immich-app/buffalo_l`).

### Adding someone to the tree

The form (People → a person → Add to the tree) takes the names (letters only, written the usual way: each word
with a capital), woman or man, born and died as day, month and year with exactly, about, before or after, the
places (one the tree has, or a new one), what the family calls them (Gramps' nickname), work (an Occupation
event), a note, and any number of relations: child of one or two parents (by birth, adopted, step, foster),
father or mother of, husband or wife of (married, not married, civil union), brother or sister of. It is
checked in plain words first, with warnings (born before a parent, someone of that name already there, a
husband who would also be a brother), and added in one change, under the Gramps user photoindex.

Editing someone (People → a person, or the Family page → a person → Edit) is the same form, filled from Gramps,
with "In the family tree now": their parents, brothers and sisters, partners and children, from the copy of the
tree. Each but the brothers and sisters can be taken away there (`POST /api/v1/tree-unlink`, its plan shown first).

Two people at once: on Add the tree is copied again and planned again; a plan different from the one shown
is shown again instead of added. A family already in Gramps is changed with If-Match (Gramps answers 412 when
it changed meanwhile): read again and checked again once. Renaming a person here sends when the page read it
(expect); changed since in another tab, it is refused. SQLite writes go one at a time (BEGIN IMMEDIATE, WAL:
reading never waits).

### Someone twice, or someone to delete

On the Family page, a person → **Same person as…** makes two people of the tree one, with Gramps' own merge
(`POST /api/people/<kept>/merge/<removed>`, Gramps Web 26.12; the Editor role may): the one with more (relations,
a birth date, photos here) keeps its Gramps id; the name to keep is chosen, the other stays as another name of
theirs. Families that become the same (both children of one couple) are made one. A man and a woman, or a parent
and child, are refused. The photos follow: the faces of the removed one are linked to the kept one, or joined to
theirs (one change of the History). **Delete from the tree** deletes someone (`DELETE /api/people/<handle>`) and a
family left linking no one; their faces here stay named, unlinked. Both are planned first (`POST /api/v1/tree-merge`,
`/tree-delete`) and done only if the plan made again on a fresh copy is the one seen; Gramps keeps them in its
history.

### Named in photos, not in the tree yet

The Family page lists who is named on the People page but linked to no one in the tree (`GET
/api/v1/tree-missing`, notyet.py), each with who of the tree they may be, best first: the same name; the same
first name (as it sounds, in one word or two: Siomar, Si Omar) with no family name in the tree, with one
that looks alike, or another; a first name a letter apart, but not at the end (Oussama and Osama; Mounia and Mounir
are a woman and a man). Someone of the tree linked to photos already is not offered (that is a join, on People).
Nothing is linked from a guess: "It's them" shows the plan first (`POST /api/v1/tree-missing/link`), and when the
tree has only their first name it offers to write the family name of the name here in the tree too, ticked only
when it is a family name the tree has (Nora Hassan: Hassan may be her father). Linking is a change of the History
(Undo); the family name written in Gramps is undone in Gramps' Revisions. The Family search finds them too.

### Family names

One spelling for each family name (surnames.py, the "Family names" panel on People). It lists the family names
of the tree and of the names given here (the last part of a name, or a part starting with el, al, ben, bou, ait;
never the word after bnt or wld) and puts together the ones that look alike: the same once ou/u, w/u, y/i,
ch/sh, dj/j, q/k, doubled letters, a final e, spaces and el- are set aside, or a letter or two apart for long
names (El Ammrani, El Amrani). Short names must match exactly (Bennani and Benali stay apart). For each group:
the spelling to keep (`POST /api/v1/family-names/spelling`: names here in one change of the History, family names
in the tree person by person with If-Match), or "They are different names" (`family_names_distinct`). Names of
the tree in capitals (EL AMRANI, as imported) are written the usual way with `POST /api/v1/family-names/cases`.
The forms offer the tree's family names in their own list (TreeForm `Combo`, not a datalist: a datalist shows
only the names starting like what is typed, and nothing at all once the field holds one): all of them, most used
first, when the field is empty or holds one; else the ones that start like, contain or look like what is typed.
They say "The tree writes it …" for one that only looks like it.

### A face in the whole photo

In the photo view a click on a face opens what can be said of it: who it is (searched, or someone new;
this face only, or with its whole group), not them, **not a face** (a statue, a poster, the TV, an animal:
marked, out of the groups), or **not family** (a stranger in the background: kept as a face, given to no
one, out of the faces to name; a mark of its own, -2). The photo zooms (wheel, pinch, buttons; 2560 px
picture once zoomed). All of it in the history.

### The photo view, details and videos

- One layout on a phone and a computer: a bar on top (close, where it is in the list, what the arrows go
  through), the photo or video as big as the window allows with the arrows on it, then the name and folder,
  short facts (date, place, resolution, camera, faces, filter), the actions in one row (Place, Details, Add
  a face, Someone unseen, Strangers, Frames, Filter; a sideways scroll on a phone), and the panels.
- **Details** (`details.py`, `GET /files/{id}/details`): everything technical, read with exiftool (and
  ffprobe for a video), each with what it means: the file (format, size, dates, Live Photo); the picture
  or the video's frame (resolution as shown, megapixels, shape, how it is stored turned, colour profile
  and depth, HDR, compression); the camera (lens, focal length and its 35 mm equivalent, angle of view,
  aperture, shutter, ISO, flash, exposure, software); the video (length, frame rate, codec, dynamic range
  such as HLG or Dolby Vision, bit rate, sound); how it was held: the compass (GPSImgDirection), the tilt
  from the horizon (Apple's AccelerationVector: gravity in the phone's axes), the horizon's tilt, which
  camera. **How the camera saw it** draws it from the side (the height, the tilt, the view's top and bottom
  to where they meet the ground, a slider for the height, which no phone records: 1.5 m to start with) and
  from above (where it faced, how wide); the Place panel's map shows the same wedge.
- **Videos** play in the page. A browser is asked whether it plays the file as it is (its exact codecs:
  `play.codecs`, such as `hvc1.2.4.L120.B0` for an iPhone's HEVC Main 10): Safari plays iPhone videos as
  they are, with seeking (`GET /files/{id}/video`, byte ranges). Else a copy it can play is made on lab2
  (`play.py`, `POST /files/{id}/play`, then `play.mp4`): H.264 and AAC, the short side 1080 at most, 30
  frames a second at most (slow motion is stored as 120 a second of 4K: four times the work), the turn kept
  as a tag, the index at the start (faststart, so it starts at once and seeks). HLG (iPhones) has its
  colours converted only, being made for ordinary screens; PQ HDR is tone mapped. The coolest way first:
  decoded and encoded on the Intel graphics chip (VA-API, constant quality 28, about 11 Mbit/s at 1080p),
  shrunk and its colours mapped on the CPU in between (the free Intel driver can't scale); else all on the
  CPU (libx264, 2 threads), at nice 19. Tried on lab2 on iPhone HEVC HLG: 12 s of 4K took 11 s on the chip
  and 22 s on the CPU, which ran much hotter. Paused (SIGSTOP) above the heat gate and let go on below it,
  like the nightly run. The page shows how far along it is. Copies are kept in `cache/play` (20 GB at most,
  `PHOTOINDEX_PLAY_CACHE_GB`; the least recently watched go first) and named by the file's size and
  date, so a changed file gets a new one. The compose file gives the container `/dev/dri` (group
  `RENDER_GID` of the host profile) and the image has Intel's VA-API driver.
- Tips: an (i) beside a word opens what it means, on hover with a mouse and on a tap on a phone (`Tip.tsx`).
- The menu: on a narrow screen, one button with the page's name opens every page with what it is for.

### Who someone is, and the places photos show

- **Kinds** (`people.KINDS`, served at `/people-kinds`, so a new kind needs no page change): family (the
  family tree is theirs), friend, known figure (met, or seen in person; not someone on a screen: that is
  Not a person here). Friends and known figures are named in the photos like family, but never linked to
  the tree nor listed under Not in the tree yet. A person has a note (how and where met) and when met.
- **Ties** (`person_ties`, `people.TIES`): friend_of, to someone of the tree (its Gramps id, so it holds
  when photo groups are joined) or to a person here only. A family person's page lists their friends.
- **Places shown** (`shown.py`; tables `places`, `photo_places`): what a photo shows, said by people (the
  Eiffel Tower taken from a kilometre away), apart from where it was taken (the GPS). A place has a name,
  town and country, a note, and a point (lat, lon) kept for later, to suggest it for photos taken near
  it. The Places page searches them (name, town, country) and lists their photos. Written into the
  photos with the names (step 7) as IPTC Extension LocationShown (Sublocation, City, CountryName).
- **Known places** (`lookup.py`): Search known places asks Wikipedia (which corrects spelling: eifel finds
  the Eiffel Tower) and, for the one picked, Wikidata (its town, country and point); and OpenStreetMap's
  Nominatim for beaches, cafés, squares (one question a second at most, a few spellings: "el bahr beach",
  "elbahr beach", "elbahr"; roads and borders left out; names unlike what was typed left out). The one
  picked is shown to check (its name can be changed) before it is saved; it keeps its Wikidata id when it
  has one, so it is saved once. Only the words typed are sent, with the town and country if given;
  never a photo, its GPS or a name. Asked on a button only, answers kept an hour, pictures fetched through
  photoindex (the page loads its own pictures only). A new place's town and country are filled from the
  photo's GPS, worked out on lab2 from the border files (`/photos/{id}/where`).
- Every change of these is in the history (`people_changes`, which also keeps the photos and places a
  change touched), and can be undone; changes made before kinds existed still undo, keeping kinds as
  they are.

### Filtered photos, crowds, groups

- **Filtered photos** (`filtered.py`, table `photo_filter`): a filter or effect (outlines, colours, a
  changed face, as in Snapchat or Instagram). Found each night from the thumbnail (mostly dark, little
  colour, thin bright lines: a black frame or a night photo is not one) or said by hand in the photo
  view (Filtered photo / No filter; the hand wins). Their faces are named like any other, grouped only
  among themselves, carry a Filter tag, and are never used to suggest a name. A normal copy taken in the
  same second is paired with it under Duplicates, Filtered copies, to keep both or delete one. The mark
  is photoindex's only: no standard tag says it.
- **A face's group:** in the face panel, what is chosen (a name, Not family, Not a person here) is for
  only this face, or for it and the unnamed others of its group.
- **Strangers in the background…** (photo view): picks the unnamed faces at once (the small ones start
  picked, the big ones not; named faces never), a click on a face changes it, Confirm marks them Not
  family, as one history entry.

### Where a photo was taken, and what is near

- **Taken** (`taken.py`, table `gps_set`): the pin button in the photo view shows the point, how sure
  (GPSHPositioningError), where it came from (set here, then its sidecar, then the file's own tags), a
  map from lab2's tiles and every GPS tag as stored. Change it with a point of the map (tap it, then Put it
  here or Move the pin here; how sure follows the zoom), the pin dragged, or a place searched (a town is within 5 km); for one photo or with the photos of its folder
  that have none. Kept by photoindex (the dashboard counts it at once; history undoes it) and marked
  written once the file says the same; written into the files with the names (step 7) as EXIF GPS.
- **Shown is not taken:** what the photo shows is a place shown (above), written as IPTC LocationShown,
  its LocationId the Wikidata or OpenStreetMap address; where it was taken is IPTC LocationCreated.
- **Near where it was taken** (`nearby.py`): opening Place shown lists the known places within 500 m,
  from the points of interest of lab2's street map (read straight from detail.pmtiles, a few ms), and
  what the camera faced first (GPSImgDirection, within 45°). Wikipedia's articles near the point are
  added with the point rounded to about 1 km (2 km around, kept within 500 m of the real point on
  lab2, answers kept a day); `PHOTOINDEX_NEARBY_ONLINE=0` turns that off.

### Where, by its look

For a photo with no place (a camera with no GPS), **What is this place?** in Place, two ways, each only when
pressed:

- **Compare with the public photos of its town** (`lookalike.py`, on lab2): the town is the photo's own rough
  point, else the one its folder names (lab2's town list knows each town's other names: a folder TESTEVILLE
  finds Testville), else the pin. Wikimedia Commons is sent that point and nothing else; its geotagged photos
  round it (up to 500, the nearest first, at 330 px) are described once with SigLIP 2 and kept
  (`commons_pictures`, `commons_areas`, fetched again after 90 days), so the next photo of that town takes
  seconds. The photo and the folder's photos taken within 10 minutes of it (the same visit: the place from more
  sides) are compared with them; the most alike are grouped by where they were taken (within 75 m; places of
  the same name are one), each named from lab2's map (a landmark first) and Wikipedia's articles within 150 m
  (only the point sent). It is shown to check by eye: the public photos, how alike (a percentage) and where
  they were taken, never a word of how sure (see How good, below). Where there are more
  than 500 public photos, the page says how far they reach, and **Look round the pin** fetches round the pin.
  Each place found lists the names it may have, each with what it is and how far: the map's within 100 m (a
  landmark first), with the Wikipedia article of nearly the same name (Borj Testel and Borj El Testeli are one),
  then the articles no map name is. The name picked decides the kind (the map's: a fort is a landmark, castle
  or fort; an article alone, a landmark) and the note, about that place only: the article's first whole
  sentences and its link, else the public photo it was found by (never the mosque beside a street).
  **It's this one** opens, in that card, the name, the kind, the note (to change) and **Save**, puts the pin
  there and ticks the same visit's photos; a Save bar at the foot of the panel stays in view as well.
- **Search the web by image** (`byimage.py`): one's own browser sends the photo, one site a click, in a new
  tab: Google Lens and TinEye get it posted to their upload forms; for Yandex and Bing (whose pages upload by
  their own scripts) it is saved and their page opened, to drop it in. Always the photo as seen, 1600 px, no
  tag at all (no GPS, camera, date). photoindex itself sends it nowhere: the engines don't let a program
  search, and each click is one's own choice of who gets the photo.
- SigLIP 2 (google/siglip2-base-patch16-256, its picture half exported to ONNX: the same numbers to 0.99999)
  is in `models/siglip2_base_256_vision.onnx`, checked against `PHOTOINDEX_SHA_LOOKS`; loaded when first asked
  (800 MB, a second) and let go after 10 minutes unused; 0.25 s a picture on 4 threads; the fetch waits while
  lab2 is hot. Chosen over GeoCLIP, which put only 7 % of the library's folders within 25 km.
- How good, measured on lab2 (2026-12-31, 239 photos of the library whose place is known, in 6 towns, each
  with the other photos of its visit, leaving out the public photos taken within 150 m of it when scoring):
  only 17 % had any public photo taken within 150 m of theirs (homes, family, streets have none); of those,
  the first place shown was right (within 150 m) for 22 %. No cut-off of how alike, or of how far above the
  rest of the town, is right even half the time: at 88 % alike, 38 % right, said for 3 % of the photos. Old
  town centres full of like walls and gates (24 said, none right in three towns) do worst; a landmark seen
  from where the public take it does best. So no "likely" is said: it is a helper, the web's image search
  beside it.

### The Photos page (`#/photos`)

- `browse.py`, `GET /library/files`: every photo and video with what is known of it, filtered by facets:
  the place and how sure (exact, about 1, 5 or 50 km, none), who said it (the camera, a photo tool's
  sidecar, set here), the date (exact moment, no time zone, set by hand, none), the faces (none, all named,
  some to name), a filter, maybe turned, a place shown; and a folder, words of the path, people who are
  all in it, a year. Values of one facet are OR, facets are AND, and each value's count is what the other
  facets leave, so a count says what a click gives. The filters are in the address
  (`#/photos?place=none&folder=…`): the Health page's folders to fix, and the scales in the photo view's
  Where panel, link there.
- In memory: a pass over the dashboard's snapshot (a minute old at most) and Extras (faces, names,
  filters, places shown), made again only when one of those changed: about 0.1 s for 25,000 files.
- **Maybe turned** is a guess from the faces: most of a photo's good faces lie sideways or upside down
  (the eyes-to-mouth line, more than 65°). People lying down give it too, so it is a "maybe".
- Labels chooses what each photo shows (place, date, faces, people, turned, filter, camera, size,
  folder), kept in the browser; Pictures or List.
- Laid out like a good shop's list: on a computer the filters are at the side, a group each, ticked boxes
  with their counts; on a phone a Filters button (with how many are on) beside the order opens them in a
  sheet from the bottom, with Clear all and Show N files. The filters on are chips over the photos, each
  taken away with its ×. A computer has pages; a phone has Load more under the photos.

### Events (`#/events`)

The outings (`events.py`, `GET /events`, `GET /events/{id}`): in each folder (never across two: the folders are
sorted by hand), the photos and videos in time order, a new event where 6 hours pass with nothing taken, 3 files
or more. Measured on the library (2027-01-01): 1,163 events; of the 239 folders named with one day, 236 are one
event (3 h: 92.9 %, 8 h: 99.6 % but evenings joined to next mornings in the phones' dumps); a trip's folder comes
apart into its days, a phone's dump into its outings. Named after the folder (520), the saved place most of it
was taken at (59), its town (66), who is in it when nothing else says (about 470), else its theme. Each has a
cover (the photo with the most people named), who was there with their age, and, with GPS (298), its stops on a
map in time order with the distance (67 with two stops or more). Listed the latest first, by year, found by words
of the name, the folder or who was there. All worked out in 1.2 s, kept until the index changes.

### Ages, from the family tree

A person linked to the tree with a birth date has an age in each photo with a date (`ages.py`): exact with a
full birth date (in months under 2), a range with only a year or a month ("11 or 12"). The viewer puts it by
their name on the face ("Karim, 12") and in its facts; Photos, with one person picked, shows the ages they
have in their photos with how many, to keep one (`GET /people/{key}/ages`, `/library/files?people=p12&age=12`);
the Overview shows what was taken on this day in the years before, with who was there and how old
(`GET /this-day`, the page's date; each year opens on Photos with `day=`). A photo that shows someone before
they were born is a sure mistake (a wrong date, or a parent named as their child): To do lists them. On the
library (2027-01-01): 18 people with a birth date (14 full), an age in 13,707 files, 4 files before a birth;
a day of the year has photos on 364 of 366 days (33 at the median).

### Videos learn from videos

A face named in a video (Faces in it, in the viewer) is then used for the other videos too: their faces are
compared with the faces named in photos and in videos, and a guess that comes from a video says "like a video"
(a face in a video, as small and as blurred, looks more like the same person in another video than in a photo).
The list of videos someone is likely in is made again 20 s after a naming (5 s on lab2), not only at night. The
photos' own suggestions stay on the faces named in photos. `photoindex measure-videos` measures it: each video with
named faces guessed without its own names, from the photos only and from the photos and the other videos. On
2027-01-01 no face was named in a video yet, so there is nothing to measure: run it once a few videos are named.

### Write into the files, before it runs (`#/write`)

Step 7 itself waits to be asked for. This page says what it will do (`writeplan.py`, `GET /write-plan`; it
writes nothing): how many files change and how (the names of the people in them, XMP PersonInImage; where they
were taken, EXIF GPS and IPTC LocationCreated; the places they show; dates; turns; moves and the trash emptied,
on lab2), folder by folder, the most changed first, and each file of a folder with what goes into it
(`GET /write-plan/folder`). Before it runs, what to look at: moves onto a file of the same name and files edited
since they were read (step 7 waits for those), places more than 150 m from the file's own GPS and dates on
another day than the file's own (they replace them), names not written until they are sure (with a * or a word
for the relation), files that can't hold tags (AVI, MKV, BMP…), and, to know, the files' own GPS moved to a
place's exact point and Immich seeing moved files as new. On the library (2027-01-01): 15,375 files, 14,687 with
names, 2,093 places, 469 moves, 13 turns; 3 names in 246 files held back. 0.9 s, kept until the index changes.

### To do (`#/todo`)

Everything left, in one list (`todo.py`, `GET /todo`), the quickest and surest first: Quick and sure (one press
does many: the dates and places Fill the gaps is sure of, the same photo saved twice, the trash), Needs your eye
(the biggest groups of faces of no one, with their faces; the videos someone named is likely in, the person with
the most first; places where many photos were taken; people to link to the tree; probable copies), Takes a while
(places to check one by one, bursts, look-alikes, folders where no photo has a place). Each says how many, what
it gives, how far the library is with it and how far once done (Faces named: 88 % → 93 %), and opens the page
where it is done. How far the library is heads the page (dated, with a place, faces named, people in the tree);
the Overview shows the first three. Only counts, from what each page keeps: 0.5 s, kept until the index changes.

### Fill the gaps (`#/fill`)

The dates and places missing, worked out from what is round each file (`gaps.py`, `GET /gaps`), by how sure,
each saying why. Every rule was tried on the files whose date or GPS is known, as if it were not (2027-01-01):

| Fills | From | Tried | Level |
|---|---|---|---|
| Date | the file name with a time (`2013-01-28_15h-48m-50s`, `IMG_20130128_154850`) | 24,016 of 24,016 the same to 2 s | Sure |
| Date | the file name with a day only (`IMG-20130128-WA0001`), set at noon | 692 of 692 the same day | Sure |
| Date | every other dated photo of its folder on one day (2 or more), noon | 99.6 % the right day | Very likely |
| Date | the folder's name, noon | 60 % the same day, 98 % within a week | Check each |
| Place | the photos of its folder just before and after, 200 m apart at most, a day at most | 99.5 % within 150 m | Sure |
| Place | a photo of its folder 10 minutes away at most | 97 % within 150 m | Very likely |
| Place | the nearest photo of its folder, a day away at most | 55-83 % within 150 m | Check each |

The place given is that photo's point (one set to a place of one's own gives that place); only an exact one is
passed on (not one set to a town). Left out, measured: other folders' photos at the same time (80 % km away),
the same phone in another folder (77 %), towns in folder names (almost none). On the library: 270 dates and
1,202 places (306 sure, 162 very likely, 734 to check) of 503 files with no date and 17,351 with no place; the
others are in folders where no photo has a place. Sure and very likely start ticked, Check each not; a folder's
places show on a map (a tap ticks a spot). Set (`POST /gaps/fill`) is one change in the History; a date filled
can bring a place (the file has a time then). Not these (`gap_dismissed`) keeps a suggestion from coming back.

### Whole folders with no place (`#/fill?tab=folders`, `folderplaces.py`)

The folders where no photo or video says where it was taken, each with its photos, what is known of where it was
and why, the likely ones first: one press sets the folder's files with no place (one change in the History, Undo
in the toast), Another place picks one of yours, Skip puts it last. Tried on the 122 folders whose photos all have
a place, their place hidden (2027-01-01):

| Guess | How | Tried |
|---|---|---|
| Your place | the folder's name has your place's name (its town part left out) | |
| The folders beside it, within 1 km | the middle of the photos with a place in the other folders of its parent | within 1 km 9 times in 10 (63) |
| Its town | a whole folder name that is a town (a date or number before it left out), in the country of a folder above | within 15 km 94 % (63); set as about 5 km |
| Beside it, spread over a town | as above, spread 1 to 10 km | within 5 km 86 %: to look at |
| Your home then | your home with its years (From, Until), for a folder of life at home from those years | untried (photos at home carry no GPS): to look at |
| The same day | photos taken the same days in other folders, within 1 km | about half: to look at |

A word of a name alone (Ain, Dar…) found towns 1,600 km away and is not used. On the library: 216 folders (7,181
files) very likely, 119 (2,905) to look at, 273 (5,249, most of life at home) with no clue until the homes have
their years, which the page asks for at the top.

### Search by what photos show

Typing in the Photos page's search box offers, after the names, "Photos that show …" with its count: the photos
and videos whose look is close to the words (`words.py`, `GET /search/shows`, then `look=` on `/library/files`),
the closest first ("Best match"), with every other filter (a person, a folder, a year) on top. All on lab2: each
file is described once by SigLIP 2's picture half (768 numbers, table `looks`) from its small picture, in the
nightly run for new or changed files; the words by its text half (`siglip2_base_256_text.onnx`, exported
2027-01-01, the same numbers as the original to 0.99999994; 1.1 GB, loaded when the search box is first used and
let go after 10 minutes unused). A search costs 5 ms for 25,000 files once the words are described (0.2 s).

How alike counts, measured by eye on 3,232 of the library's photos and 14 searches (2027-01-01):

| How alike (cosine) | Show what was asked | |
|---|---|---|
| 0.10 and more | nearly all (wedding 10 of 10, beach 10 of 10, cake 8 of 8, baby 10 of 10) | shown |
| 0.08 to 0.10 | about 3 in 4 (cake 7 of 8, car 8 of 10, wedding 7 of 10, baby 5 of 10) | shown |
| 0.065 to 0.08 | about 4 in 10 | with "Show less alike ones too" |

French works as well as English ("la plage" found more beaches than "a beach with the sea"), Arabic a little
less well. Words for what no photo shows still bring the closest look-alikes ("snow": white clouds).

The library's photos were first described on the laptop from its own 256 px thumbnails (Dolphin's, matched to the
files by name and size: 25,284 of 25,285), as SigLIP 2 reads 256 px: the same photos described there and on lab2
are 0.94 alike (0.88 at least), a search's scores 0.005 apart. Videos (Dolphin shows another frame) and new files
are described on lab2.

### Fixing many at once, turning, folders, devices

- **Picking** (Photos page): the box on a photo picks it, Shift picks every one between, X picks the one under the
  pointer; "Pick these" / "Pick all N" (every page: `/library/files?limit=0` gives only the ids). Picked ones are
  kept in the browser (`photos:picked`), through pages, filters, back and reload. The bar at the bottom sets
  for all of them: the place (`POST /files/place`), the date, one for all or each moved (`/files/date`), a turn
  (`/files/turn`), people said to be in them with no box round a face (`/files/people`); "Only these" shows them
  alone. Each is one change in the History. Dates, turns and people are kept in `date_set`, `turn_set` and
  `photo_people` and written into the files in step 7 (`GET /fixes-to-write`).
- **Turning**: ↺ ↻ on each photo (R, Shift+R), or Turn in the photo view, which shows the four ways. Shown at once
  (the thumbnail is turned, `?turn=`), the faces' boxes too; only the orientation tag changes, in step 7. Details
  shows a photo's orientation tag and a video's rotation tag.
- **Folders**: the folder tree in the Photos sidebar (`/library/folders?under=`); the folder in the photo view
  opens it.
- **Devices** (`#/devices/<camera>`): the name as sold from Google's list of Android devices
  (supported_devices.csv, fetched once a month), the picture and specs from its Wikipedia page; only the device's
  name is sent, and the answer is kept 90 days (`devices`). GSMArena was tried: it refuses automatic requests.
- **Where**: the search box takes a place, a town, one of your places, coordinates (decimal or degrees minutes
  seconds) or a map link (Google `@`/`!3d!4d`/`q=`, OpenStreetMap, Apple, `geo:`). A short link
  (maps.app.goo.gl) is opened once at Google, and says so when it can't be read or there is no internet. Your
  places (`saved_places`, "Save as one of my places") and the map on lab2 (names in French, English and
  Arabic, Arabic compared on its consonants: nour finds النور) are searched first, round the town typed
  last; Wikipedia and OpenStreetMap only when nothing is found here, or when asked, so a saved place's name
  never leaves lab2.
- **Video copies ahead**: each night the videos no browser can play as stored (HEVC, 10-bit, MOV, AVI: about
  1,270, 11.6 h) get their copy, newest first, 150 minutes a night (`PHOTOINDEX_PLAY_PREP_MINUTES`), in
  cache/play (75 GB at most, `PHOTOINDEX_PLAY_CACHE_GB`), never in the library; stopped at 85% of that space.
- **Faces**: when the box finds no face, it is tried again larger and less strictly; "Keep my box as the face"
  keeps it anyway (source `box`). Draw several boxes, then name each; "Find more faces" lists the less sure ones
  in the whole photo (and its quarters) to add one by one or all.

### A tap on a map shows, it never changes

Every map (the Overview's, a place's, a spot with no name yet, the place editor, an event's route, Fill, the
photo view's) works the same way (`lib/mapPoint.ts`): a tap opens a small card at that point with its
coordinates (latitude, longitude, 6 decimals) and Copy, plus what that map can do there: See its photos on a
point of photos, Move the pin here on a map that has a pin. The pin moves only by that button or by a drag;
a moved pin says by how much, with Put it back, and nothing is kept until Save. The Overview's photos open in
the viewer, with Copy for the spot's coordinates; on a phone a spot chosen scrolls its photos into view (Back to
the map goes up), and the map's credits start folded. Changing a saved place keeps its photos on its map: its
own where their files say (green) and those near it set to no place (orange), each point opening its photos.

### Satellite, and your places

- **Map / Satellite** on every map (remembered on each device; lab2's own map until Satellite is picked).
  Satellite pictures are Esri World Imagery, asked by lab2 (`satellite.py`, `GET /satellite/{z}/{x}/{y}.jpg`):
  the page loads nothing from elsewhere (its Content-Security-Policy stays `'self'`), Esri gets no cookie, page
  address or browser details, only which squares are looked at, from lab2's address. Squares are kept a week
  in `config/cache/satellite` (300 MB at most, the least recently seen go first); 6 asked at once at most.
  Online only: without internet on lab2 the squares stay empty. The names, roads' names and borders over the
  pictures come from lab2's own map.
- **Setting photos to one of your places** (a map circle's Set them to a place, a spot's Or add them to one of
  your places): a list of your places, the nearest first with how far each is, a search over all their names,
  and A new place, here; a pick sets nothing, the button beside it says what it will do. Done, the map is read
  again (its circles move at once) and a message at the foot of the page has Undo. The photos ticked are the
  ones set, as the page showed them, even if the list there changed since. Their GPS tags stay as they are:
  the point set is kept beside them, and step 7 writes only the point and how sure.
- **A place on its map** (the map in a place's row in `#/my-places`, in view with its dashed ring as the row opens,
  `GET /saved-places/{id}/around`): its pin and the 150 m round it; the photos near it set to no place as
  numbered points, one per point their GPS says (to about a metre); its own photos at the point their files
  say, not the place's (a cloud of them beside the pin says the pin is wrong; those over 1 km off are counted
  and left out of the first view); your other places within 600 m, named. A tap on a numbered point picks it
  (again: unpicks it); the photos of the points picked are listed under the map, each opens in the photo view,
  and are set to the place, or to A new place at these points (at their middle, weighted by photos). The pin
  dragged offers to move the place there, with how far.
- **A place moved takes its photos**: moved on its map or with Move it or change it, each photo set to it gets
  the new point (one change in the History per 5,000 photos; the move of the place itself is not undone there).
- **Your places** (`#/my-places`): rename, add a note, move on the map (in Satellite too), take a name from
  lab2's map (what it names within 150 m, with the town), forget. Export as photo-tools' `places.tsv` (name,
  latitude, longitude, metres, note, private or public; tab-separated; photo-tools reads the first four) or
  JSON; import either: a preview first, a place of the same name gets the file's point, note and flag.
- **Better names online** (on a place, when asked): OpenStreetMap's address and the named thing there
  (Nominatim reverse) and Wikipedia's articles within 300 m with their French, Arabic and English names
  (Wikidata labels), `lookup.around`: only the point is sent. "See it on Google Maps" opens Google in the
  browser to look by eye; nothing of Google's is kept (its terms forbid keeping its names).
- **Public or private**: a place of one's own is public (a square, a beach) or private (a home; the default
  when its name says so: house, maison, dar, villa, بيت…). Step 7 writes IPTC LocationCreated with City and
  CountryName from the point, and Sublocation, the place's name, only when it is public (`taken.to_write`,
  in `GET /fixes-to-write` as `places`). A photo set from a place remembers which (`gps_set.saved_id`), so a
  rename or a flag changed later is what gets written; a place forgotten since, or an older choice whose name
  says it is a home, gives no name. The point itself (EXIF GPS) is written either way.

### Speed

The Photos page answers from memory: the index's rows (`dashboard.Snapshot`, about 1 s for 25,000 files) are
read once and kept until the index changes (`dashboard.Cache`: the database and WAL files' size and time). An
edit by hand (a place, a date, a turn, people, an undo) is read into it at once, only those files' rows (a few
ms); any other change (the nightly run, a sidecar written by Dolphin) makes a new one aside, at most once a
minute, while the old one answers. The list's work (each file's filter values, each order) is done once per
snapshot (`browse._Table`, made aside too; after an edit only the edited files are worked out again) and the
last 48 questions' answers are kept, so paging, Load more and back cost nothing. The faces' turn (from their
landmarks) is worked out once per face. Measured on lab2: a page of the list 10 ms (was 200 ms, and 2.7 s
once a minute), the names for the Photos page 10 ms (`/people/names`; the whole `/people` was 0.5 s). In the
page, a pick redraws only the card picked (memoized cards), and cards off the screen are not laid out
(`content-visibility`).

### How the camera saw it, in 3D

A photo's Details draw the scene in 3D (`Scene3D.tsx`, on a canvas, no library): drag to turn it round,
pinch or scroll to come nearer, or jump to Side, Above, Behind or From the ground. It turns by itself until
touched (not when the system asks for less motion).

- **Angles**, from the photo's tags: the angle of view from the 35 mm equivalent focal length
  (2 × arctan(36 ÷ 2f) across), the tilt and the horizon from Apple's AccelerationVector (where gravity
  points inside the phone), the facing from the compass (GPSImgDirection).
- **People** (`scene.py`, `GET /files/{id}/scene`): each face's distance from its size, f × 6.3 cm ÷ the
  eyes' distance in pixels (or × 13.6 cm ÷ the box's width when it is turned: the face finder's box is 2.15
  times the eyes' distance, measured on the library), f being the focal length in pixels; then placed by its
  direction in the picture and the tilt. About ±20%; children look farther than they are.
- **The camera's height**, which no phone records: from the faces (eyes at 1.2 m sitting, 1.6 m standing,
  each person's posture can be changed), else 1.5 m; or set by hand. The ground distances follow
  (height ÷ tan(angle below the horizon)). The floor in the depth image was tried and left out: portraits
  don't show it, and a table or the sky passed for it.
- **Depth**: recent iPhone HEIC photos keep a depth image (HEIF depth, as disparity; Apple marks it
  "relative"). It is read with pillow-heif, made small (128 px), scaled to the faces' distances, the sky
  (Apple's sky matte) left out, and drawn as points in the photo's colours; tap one for its distance.

### Where someone is known from (organizations)

- `circles.py`, tables `circles`, `circle_members`, `circle_different`: organizations, as circles: a school
  or class, a workplace, a club, a neighbourhood or building (one per place lived). A circle can be part of
  another (a class of a school, an office of a company; `parent_id`): everyone in its parts is in it too. A
  known one has its Wikidata id, so it is there once: Find it on Wikidata (when adding one, or Change for
  an admin) searches Wikidata with only the name typed, abbreviations and other names too (NASA finds the
  National Aeronautics and Space Administration, Q23548). The one picked fills its name (chosen
  among its labels and Wikipedia titles), short name, other names, what it is, website and logo (a small
  Wikimedia picture, through photoindex), all checked before saving; its headquarters' town is offered,
  the town kept being where the person was. Search and names alike use every name it goes by.
- A person is in one with a role (classmate, student, teacher, coworker, manager, neighbour, member) and
  dates, a year (2008) or a month (2008-09), as many times as it was true: a classmate, later a coworker,
  is two lines, so no new kind of person is needed. A start with no end is now, shown first on their page
  (Now: coworker at Acme), with who was there at the same time (the same organization or its parts, dates
  that overlap). Kind (family, friend, known figure) stays apart; ties between two people are friend of
  and met through. The words follow schema.org (alumniOf, worksFor, memberOf, subOrganization, knows).
- **Organizations page** (`#/circles`): every one, searched and by kind; tick some and give a period (2015
  to 2018, months too) to list who was there at some point in it (`/circles/period`). `#/circles/<id>`:
  one, what it is part of, its parts, everyone in it.
- **Kept clean:** a circle is picked from those there first; a new one of a name alike (no case, accents
  or Inc./Groupe; one within the other; or near) is shown before it is made (`/circles/alike`); the same
  Wikidata id, or the same name, kind, town and parent, is that one. Anyone signed in may add one; only
  admins rename, merge (the people and parts go to the one kept), delete, and see Maybe the same (names
  alike, the same kind and town), where two can also be said to be different. All in the history.
- **Morocco's official school lists** (`schools.py`, table `official_schools`): the Ministry of Education
  (MENPS) publishes every private school and every public primary, middle (collège) and high school
  (lycée qualifiant), and the CPGE and BTS classes, on data.gov.ma (ODbL): name and address in French and
  Arabic, commune, province, region; about 18,500. lab2 fetches them an hour after a start when they are
  a month old (the newest .xlsx of each dataset, read with the standard library; a list that can't be had
  is kept as it was and tried again the next day). A new school's name is looked up in them as it is
  typed (`/circles/official`: every word, French or Arabic, spellings alike such as Massira and
  Masira, Groupe scolaire and École left out, the town typed first); This one fills the official name,
  the town, the Arabic name and the address, and keeps the entry (`official`). Businesses have OMPIC's
  trade register, which is a search site rather than a list to keep: Wikidata is used for them.
- **The public universities** too (the Ministry of Higher Education's list on data.gov.ma: each faculty and
  school, its abbreviation such as ENSA or FST, its university, town and address; about 170), searched by
  name or abbreviation. Private higher education (HEM, EMSI…) is in no open list: it is added as new, and
  may be on Wikidata.
- **Adding one is one search**: as the name is typed, a town at its end is understood (`/circles/split`:
  EMSI casablanca is EMSI, in Casablanca, with the town spelt as the lists have it), and the results come in groups:
  already here, the Ministries' lists, where their photos were taken, and a new one with the name and town
  filled in. Their photos (`orghints.py`, `/people/{key}/org-hints`): the map's schools, universities and
  workplaces within 150 m of where photos of them were taken on two days or more, the places named in
  their photos, and the towns they were in, most days first, to pick the town. Worked out on lab2 from the
  index and the map; nothing is asked of another server.

### On the web (links)

- `links.py`, table `person_links`: someone's Instagram, Facebook, LinkedIn, X, TikTok, YouTube, GitHub,
  WhatsApp, Telegram, Snapchat, Threads, Pinterest or own site, in their order. What each is, and the name
  in it (@name), is worked out from the address when it is saved; the page draws the logo (Simple Icons,
  CC0, built in; LinkedIn, whose logo isn't in such sets, an "in"). Nothing is asked of those sites: a link
  opens in a new tab when clicked. schema.org's sameAs. In the history.
  A pasted address is checked on lab2 first (`GET /links/check`: the site and the name in it, a warning
  when it has no name, such as instagram.com alone); Add keeps it at once, and the x takes one away at
  once: each is a History change, so there is no second Save to forget.

### Faces the finder missed

The finder keeps a face from 50 % sure. Faces turned aside or half behind someone often score less (a
cheek pressed to another face: 37 %), and are added by people, in the photo view (People → a face →
see the whole photo), with `addfaces.py`:

- **Add a face**: a box drawn roughly round it. The box and a third around it are looked at again, made
  bigger, from 20 % sure; the face whose middle is in the box, nearest its middle, is shown (framed, with
  its picture and how sure) with the named people it looks like, before it is kept. Nothing like a face:
  nothing kept. Over a face already there (overlapping 40 %, the finder's own line): that one, not a copy.
- **Someone, face not visible** (back turned, too blurred): a box and a name. No face description, so
  never grouped; it counts as them being in the photo.
- **Maybe a face?** (People → Maybe a face?): what the finder saw from 30 % to 50 % sure, not over a face
  there, kept aside in `face_maybes` with a small picture each, to say face or not; answers can be
  changed. Looked for one folder at a time: `photoindex maybe "<start of the path>"` (about 3.4 s a photo
  on 2 CPUs; 128 wedding photos gave 71, about a quarter real faces, mostly small or blurred).

Added faces keep `faces.source` (hand, maybe, unseen), are grouped whatever their score, stay when the
photo is read again, and are in the history: undone, or taken off with the × on their box, they are marked
not a face (kept, not shown). A face marked not a face isn't shown on the photo any more.

### History and undo

Every change to people (name, join, take faces out, not a face, put aside, link to the tree) is kept in
`people_changes`: the rows it touched (people, the faces' person, the marks) before and after, packed. Undo
(People → History, or the note after each change) puts the before back, only while those rows are as the
change left them; a newer change to the same people is undone first. An undo is a change too (Redo). A join
of 6,500 faces keeps about 32 KB; the last 2,000 changes are kept. What was added in Gramps Web is not undone
here: Gramps keeps its own history.

Joining two people who both have a name asks first (the API answers 428 until `sure: true`).

## Family tree

Gramps Web (compose/grampsweb) is the one place family facts live; photoindex reads it and adds to it as its own
Gramps user, `photoindex` (role Editor, password `PHOTOINDEX_GRAMPS_PASSWORD` in compose/.env). Every change it
makes shows under that name in Gramps Web's Revisions, where it can be undone.

- **The copy** (tree.py): people, families and notes, copied into `tree_people` and `tree_families` at start and
  every 5 minutes (or "Copy again" on the Family page). A problem is kept and shown; the last copy stays.
- **Linking**: a group of faces is linked to a person of the tree by their Gramps id (`people.gramps_id`). The
  linked person is named as the tree names them, and their card shows what tells namesakes apart ("born 1994 ·
  son of Karim"). Two people of one name are allowed only when each is linked to their own person in the tree;
  one person of the tree is linked to one group (linking a second joins them).
- **Adding someone** (`POST /api/v1/tree-add`): first name, family name, man or woman, born (a year or a date), and
  child, parent, spouse or brother or sister of someone (or no one yet). It is planned first in plain words, and
  done only when confirmed. A relation is never guessed: when the person has two families the page asks which,
  and a parent's place already taken is refused. The person (with their birth) and a new family go to Gramps in
  one change (`POST /api/objects/`); joining a family already there is a second change to that family.
- **Names not final**: a `*` (spelling not sure) or a digit (3amti, l7ala9: a word for the relation, for now) is
  shown with a mark, and such names will not be written into the photos.
- **Family page** (`#/tree`), two views:
  - **Everyone** (the default; TreeCanvas.tsx, React Flow, its own layout): each generation a row (a child one
    row under their parents, a couple on one row); a couple side by side, their children in a row under them,
    oldest first, each child's family under that child, so branches never cross; someone married in beside their
    partner. A dot for each family (a heart when married); people linked to no one in rows under it.
    "Generations" shows bands with each one's number and birth years; "Tidy up" puts cards moved by hand back
    (moved cards otherwise stay where they were put when the tree is read again). Clicking someone
    names the lines from where they stand (mother, father, sister, adopted son, wife…) and fades the others;
    "Name every line" names them all. **Edit** puts a knob under each card: a line dragged from it to someone else
    opens "Link two people" (what one is to the other, guessed from where they stand, then checked with
    `POST /api/v1/tree-link` and saved only when confirmed, as the form does: the plan made again under the lock
    must be the one seen). Dragged to an empty spot, it opens the add form with that relation filled in. The same
    is in the side panel ("Link to someone in the tree", "Add someone new related to them"), for a phone or a
    keyboard. In Edit, clicking a line takes it away (`POST /api/v1/tree-unlink`: that person out of that family,
    said first, saved when confirmed; a family left linking no one is deleted; nobody is deleted). Linking a child
    who already has parents warns that they will be the child of both. A family with children and a parent not
    known shows "Father not known" (or mother) in that place, with "Add him": no nameless person is made in
    Gramps. A click on an empty spot, or Escape, unselects. Cards moved by hand go back at the next copy.
  - **Around one person**: family-chart (d3), the person in the middle and their close family.
  The copy keeps each family's kind (`tree_families.rel`: Married…) and how each child is theirs (`kinds`:
  Adopted…), for the names of the lines, and each person's "also called" (Gramps' nickname, `tree_people.nick`)
  and whether they died, a date known or not (`died`). The side panel says them apart: Parents (by birth),
  Raised by (foster; or Adopted by, Step-parent), Brothers and sisters (by birth), Children, Raised. What tells
  namesakes apart starts with the nickname ("called Nono Saghir"), then birth and parents; someone with
  neither is told by their children, those they raised, their partner, or a brother or sister.
  - Families married across generations (a man and the aunt of his brother's wife) can't all keep "a couple on
    one row": then a child is only under their parents, and parents come down to just above their children,
    a couple side by side where that still holds. Only a real loop (someone their own grandparent) is reported.
- **As a text file** (treefile.py; "As a text file" on the Family page; `GET /api/v1/tree-file`, `POST
  /api/v1/tree-file/check`, `POST /api/v1/tree-file/apply`): everyone and every family, one block each, read
  straight from Gramps, with a comment at the top saying every line it can have (given, surname, sex, nickname,
  born, died, work, note; father, mother, type, married, divorced, child with birth, adopted, stepchild or
  foster). Changed in the page or in any editor and loaded back, it is checked first: every change in plain
  words with its line, problems with their line (an unknown id, a date it can't read, a word it doesn't know,
  someone twice, a child who is also a parent, someone their own ancestor), and warnings (a new person with the
  name of someone already there, someone a child by birth of two families). New people are `person new:<word>`,
  new families `family new`. What the file leaves out is left as it is: a person or family not in it, a line not
  in a block, a family with no child line (`child: none` takes them all out). Nobody is deleted and no death taken
  away from here. Apply reads Gramps again and plans again: if it is not the plan that was checked, nothing is
  written; each person and family is changed with If-Match. Marriages and divorces are family events in Gramps.
- **Gramps' types go as their words**: an event's kind (`"Death"`), a family's (`"Married"`), how a child is
  theirs (`"Foster"`), as Gramps Web 26 gives them back. The `{"_class": "EventType", "string": …}` shape is
  taken without a word and kept as the default (Birth, Unknown): until 2026-12-28 the form's deaths, works,
  "married" and "adopted" were lost so (none had been used on the real tree).

A group nobody is named for opens on **Who is this?**, two steps: first who they are (Family, A friend or
someone known, A known figure, Not family: in the background, Not sure yet), then only what that answer needs:
the name and the family tree; whose friend (the people most often said to be friends' first, or a search of the
tree and of everyone named) and the name if it is known, else kept as `Karim's friend (name not known)` (a name
not final, numbered from the second); the name; all the group's faces marked not family at once (they stay on
their photos and are not asked again; History undoes it); or put aside.

Not sure who a group is: "Not sure who" puts it aside (marks on its faces, `face_marks.person_id = -1`), under a
list at the bottom of People, and it stays aside when the faces are grouped again. Under each face, the whole
photo opens with every face found framed and named.

Faces turned more than 30° (lying down, upside down) are cut upright, by the line from the eyes to the mouth, as the
recognition already does (the eyes alone say nothing of a face seen from the side); crops cut before were thrown
away once (setting `face_crops` = 3) to be cut again.

## Moving photos to another folder

Photos → pick some → **Move**: find the folder by any of its words (the last used come first), and if wanted
name a new folder inside it. lab2 checks first and refuses, moving nothing, when a file of the same name is
there or goes there, two picked have the same name, a name can't be a folder's (`/ \ : * ? " < > |`, a dot
or space at its ends, `..`), it's deeper than 8, or it isn't inside one of the library's themes.

A move is kept in `move_set` (the library stays mounted read-only): the photos show in the new folder at
once (the folder tree, the filters, a "→" on their folder label), and the History undoes it. Moving one back
to the folder it is in on disk takes its move away. Step 7 does the moves on lab2 (`GET /fixes-to-write` →
`moves`: each file, where it goes, and its sidecars: .xmp, .aae, .json of the same name), never over a file.
Immich sees a moved file as a new one: its albums and faces for that file are lost.

## Bit rot

A file counts as rotten only on two pieces of evidence: two reads from the
disk (page cache dropped) that agree with each other and not with the stored
hash, while its stamp (size, mtime, ctime, inode) shows it was never written.
ctime moves on every write and cannot be set back, so a tool that keeps the
modification time cannot fool it. Two reads that disagree are reported as
unstable reads. Both go to `#alerts` with the files and what to check.

## Commands

    docker exec photoindex photoindex status    # the numbers, as JSON
    docker exec photoindex photoindex run       # one run now (waits for none: refused while one runs)
    docker exec photoindex photoindex borders   # after changing the border files
    docker exec photoindex nice -n 15 photoindex people   # group the faces again and find who is in each video
    docker exec photoindex nice -n 15 photoindex maybe "01 Family/2020 Holidays/"   # the maybe faces of a folder
    docker logs photoindex

## The dashboard

`http://photos.homelab.lan` (Caddy: home network and Tailscale only). The
library's totals, how complete the index is (hash, date, GPS, fingerprint,
faces, damage check) with what to fix by folder, a map, a timeline, a
calendar, formats, folders, cameras, the clearest faces and the damage
check. A strip at the top shows the build while one runs.

- **Sign-in**: batlab's accounts (`batlab_common/accounts.py`), in their own
  file, `/config/accounts.db`. The first account, an admin, is made on the
  page with the setup code in the log, or:

      docker exec photoindex admin setup-code
      docker exec photoindex admin users
      docker exec -it photoindex admin reset-password <user name>
      docker exec photoindex admin add-key homepage

- **Numbers** (`dashboard.py`) come from the index alone, worked out at most
  once a minute. A place's precision is GPSHPositioningError (Apple:
  LocationAccuracyHorizontal), as the photo tools write it: from 1 km it is
  approximate. A sidecar's date and place win over the file's.
- **To fix**: the files with no date, or no exact place, by folder, as CSV
  or JSON (`/api/v1/fix/{date,gps}/export.json`) for the offline app.
- **Place names**: the nearest town of 15,000 people or more, from
  GeoNames' `cities15000` (CC BY 4.0, in `photoindex/data`), worked out
  here: no outside service sees a place.
- **The map**: MapLibre on lab2's own copy of Protomaps' OpenStreetMap
  build, in `/config/maps` (`maps.sh` fetches it): the world down to towns
  (1.6 GB) and street level in the countries with photos (about 13 GB). Only
  whole countries' boxes are downloaded, so Protomaps never learns a place;
  looking at the map asks lab2 alone. Places within about 10 m are one dot;
  dots gather into numbered circles until zoomed in, and an approximate
  place is an orange circle as big as its precision. A click shows the
  newest photos taken there (thumbnails cut once, kept in
  `/config/cache/thumbs`). To add a country, add its box to `maps.sh` and
  run it again. lab2 serves each tile at its own address, which the browser
  keeps for a week.
- **Borders**: clicking a top place draws its town's border, dashed, and
  its region's, faint, and flies to fit the town. The shapes are in
  `/config/maps/borders` as `<country>-city.geojson` and
  `<country>-region.geojson`; `photoindex borders` puts them in
  `borders.sqlite`, where a click looks up one area. France (communes, and
  Paris's arrondissements), Spain, Belgium and Algeria come from
  [geoBoundaries](https://www.geoboundaries.org) (simplified files, levels
  ADM5, ADM3, ADM4, ADM3 and ADM1). Morocco's communes aren't there, so
  they come from Geofabrik's OpenStreetMap extract through
  `tools/osm_areas.py`: levels 8 (communes) and 4 (regions), simplified to
  about 30 m, with the royal palace quarters (Touarga, Méchouar-Kasba…) made
  part of their city. Only whole countries are downloaded. Places are
  named by the commune they are in; outside these countries, by the
  nearest town of 15,000 people (GeoNames), which can put a village under
  a city 60 km away.
- **Heat**: the chip in the top bar shows lab2's temperature over the last
  12 hours (read every 30 s, kept in memory) and where work waited.
- **Charts**: each one can be drawn another way (bars, donut, tiles, line,
  area); the choice is kept in the browser.
- **Faces**: each crop is cut from its photo the first time it is shown, and
  kept in `/config/cache/faces`.
- **API**: `/api/v1/…`, its reference at `/docs`; only `/api/v1/health` is
  open.

The page (`app/frontend`): React, Vite and ECharts, built in the image.
`npm run dev` in `app/frontend` against a running photoindex
(`PHOTOINDEX_API=http://host:8080`).

## Tables

- `files`: one row per file ever seen; `present = 0` once gone.
- `meta`: the main tags in columns, and every tag read in `tags` (JSON).
- `events`: new, changed, moved, gone, data-changed, rot, unstable, unreadable.
- `runs`: each run's phase, progress and counts.
- `pictures`: per photo or video, the data_md5 its fingerprints and faces were
  made from (or the error).
- `fingerprints`: PDQ, its 8 forms and SSCD per picture (`t` = -1 for a photo,
  the second in a video). Vectors are float16.
- `faces`: box, landmarks, score, size and ArcFace vector; `person_id` later.
- `similar`: candidate pairs: exact, same-picture, copy, similar-shot,
  look-alike, video-copy, video-overlap, filtered-copy.
- `photo_filter`, `gps_set`, `circles`, `circle_members`, `circle_different`, `person_links`, `official_schools`, `video_likely`, `video_marks`, `gap_dismissed`: above.
- `looks`: per photo or video, SigLIP 2's description (768 float16, of length 1) and the data_md5 it was made from (search by what photos show).
