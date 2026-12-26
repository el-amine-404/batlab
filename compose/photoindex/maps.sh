#!/bin/sh
# The dashboard's street map (README.md, The map): lab2's own copy of Protomaps'
# OpenStreetMap build, so no outside server sees where the map is looked at.
#   world.pmtiles   the whole world down to towns (zoom 9), 1.6 GB
#   detail.pmtiles  street level in the countries with photos, about 13 GB
#   assets/         the map's fonts and icons (protomaps/basemaps-assets)
# Run on lab2: sh compose/photoindex/maps.sh [build date, such as 20261226]
# It only downloads whole countries' boxes, never a photo's place.
set -eu
OUT=${PHOTOINDEX_MAPS:-/mnt/docker-volumes/photoindex/maps}
TOOLS=${PHOTOINDEX_MAP_TOOLS:-$HOME/maps-tools}
BUILD=${1:-$(curl -sSf https://build-metadata.protomaps.dev/builds.json | python3 -c 'import json,sys; print(json.load(sys.stdin)[-1]["key"])')}
PMTILES=1.31.2
PMTILES_SHA=3ed7dbf4ec2e6dfe5e25b6f70d1ffc932729f93c86db353bf514dd71010a312f
ASSETS=028c18f713baecad011301ff7a69acc39bcc2ae7
ASSETS_SHA=57e40e8c512bd8042d0a3a251f19d0d1c8523ad963c666c3c6643bada4dc92d0
mkdir -p "$TOOLS" "$OUT/assets"
cd "$TOOLS"
if [ ! -x pmtiles ]; then
  curl -sSfLO "https://github.com/protomaps/go-pmtiles/releases/download/v$PMTILES/go-pmtiles_${PMTILES}_Linux_x86_64.tar.gz"
  echo "$PMTILES_SHA  go-pmtiles_${PMTILES}_Linux_x86_64.tar.gz" | sha256sum -c
  tar xzf "go-pmtiles_${PMTILES}_Linux_x86_64.tar.gz" pmtiles
fi
# Morocco with the south, France, Belgium, Spain, northern Algeria.
cat > detail.geojson <<'JSON'
{"type":"Feature","properties":{},"geometry":{"type":"MultiPolygon","coordinates":[
[[[-17.2,20.7],[-0.9,20.7],[-0.9,36.0],[-17.2,36.0],[-17.2,20.7]]],
[[[-5.3,41.3],[9.7,41.3],[9.7,51.2],[-5.3,51.2],[-5.3,41.3]]],
[[[2.5,49.4],[6.5,49.4],[6.5,51.6],[2.5,51.6],[2.5,49.4]]],
[[[-9.4,35.9],[3.4,35.9],[3.4,43.8],[-9.4,43.8],[-9.4,35.9]]],
[[[-2.3,34.0],[8.7,34.0],[8.7,37.2],[-2.3,37.2],[-2.3,34.0]]]]}}
JSON
SOURCE="https://build.protomaps.com/$BUILD"
nice -n 15 ./pmtiles extract "$SOURCE" "$OUT/world.part" --maxzoom=9 && mv "$OUT/world.part" "$OUT/world.pmtiles"
nice -n 15 ./pmtiles extract "$SOURCE" "$OUT/detail.part" --region=detail.geojson && mv "$OUT/detail.part" "$OUT/detail.pmtiles"
curl -sSfL -o assets.tar.gz "https://codeload.github.com/protomaps/basemaps-assets/tar.gz/$ASSETS"
echo "$ASSETS_SHA  assets.tar.gz" | sha256sum -c
tar xzf assets.tar.gz -C "$OUT/assets" --strip-components=1 --wildcards \
  "*/fonts/Noto Sans Regular" "*/fonts/Noto Sans Medium" "*/fonts/Noto Sans Italic" "*/fonts/OFL.txt" "*/sprites/v4"
echo "map $BUILD in $OUT"
