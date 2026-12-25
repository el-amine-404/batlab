/** hls.js without the parts camclips has no use for (subtitles, DRM): the same API, but the package gives it no types. */
declare module "hls.js/light" {
  export { default } from "hls.js";
}
