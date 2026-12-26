/** What each kind of file in the library is, in a sentence, and where to read more. */
export const FORMATS: Record<string, { name: string; about: string; url: string }> = {
  JPG: { name: "JPEG", about: "The usual photo format since 1992: small files; a little quality is lost each time it is saved.", url: "https://en.wikipedia.org/wiki/JPEG" },
  HEIC: { name: "HEIF / HEIC", about: "Apple's photo format since iOS 11: about half a JPEG's size for the same quality. Live Photos keep their video beside it.", url: "https://en.wikipedia.org/wiki/High_Efficiency_Image_File_Format" },
  PNG: { name: "PNG", about: "Pictures kept without loss: mostly screenshots and images saved from apps.", url: "https://en.wikipedia.org/wiki/PNG" },
  GIF: { name: "GIF", about: "Small animations and old web pictures, 256 colours at most.", url: "https://en.wikipedia.org/wiki/GIF" },
  WEBP: { name: "WebP", about: "Google's web picture format, often from pictures saved from a browser.", url: "https://en.wikipedia.org/wiki/WebP" },
  DNG: { name: "DNG (raw)", about: "A camera's raw sensor data, before the phone turns it into a photo.", url: "https://en.wikipedia.org/wiki/Digital_Negative" },
  TIF: { name: "TIFF", about: "Large lossless pictures, mostly from scanners.", url: "https://en.wikipedia.org/wiki/TIFF" },
  TIFF: { name: "TIFF", about: "Large lossless pictures, mostly from scanners.", url: "https://en.wikipedia.org/wiki/TIFF" },
  BMP: { name: "BMP", about: "Old Windows pictures with no compression.", url: "https://en.wikipedia.org/wiki/BMP_file_format" },
  MP4: { name: "MP4", about: "The common video file: Android phones, WhatsApp and most cameras.", url: "https://en.wikipedia.org/wiki/MP4_file_format" },
  MOV: { name: "QuickTime", about: "Apple's video file: iPhone videos and the moving part of Live Photos.", url: "https://en.wikipedia.org/wiki/QuickTime_File_Format" },
  AVI: { name: "AVI", about: "An old Windows video file, from cameras of the 2000s.", url: "https://en.wikipedia.org/wiki/Audio_Video_Interleave" },
  "3GP": { name: "3GP", about: "Videos from phones of the 2000s, small and low resolution.", url: "https://en.wikipedia.org/wiki/3GP_and_3G2" },
  MKV: { name: "Matroska", about: "An open video file, mostly from downloads and screen recorders.", url: "https://en.wikipedia.org/wiki/Matroska" },
  M4V: { name: "M4V", about: "Apple's variant of MP4.", url: "https://en.wikipedia.org/wiki/M4V" },
  MTS: { name: "AVCHD", about: "Videos from camcorders.", url: "https://en.wikipedia.org/wiki/AVCHD" },
  WEBM: { name: "WebM", about: "An open web video file.", url: "https://en.wikipedia.org/wiki/WebM" },
  XMP: { name: "XMP sidecar", about: "Tags kept beside a photo, such as its date, place or people, so the photo itself is never rewritten. The photo tools and Immich write them.", url: "https://en.wikipedia.org/wiki/Extensible_Metadata_Platform" },
  AAE: { name: "Apple edits", about: "The edits made in Apple Photos, kept beside the original.", url: "https://en.wikipedia.org/wiki/Photos_(Apple)" },
  JSON: { name: "JSON", about: "Data kept beside photos, such as Google Takeout's dates and places.", url: "https://en.wikipedia.org/wiki/JSON" },
  TXT: { name: "Text", about: "Notes kept in the folders.", url: "https://en.wikipedia.org/wiki/Text_file" },
  MD: { name: "Markdown", about: "Notes with light formatting, such as a folder's README.", url: "https://en.wikipedia.org/wiki/Markdown" },
  MP3: { name: "MP3", about: "Sound files.", url: "https://en.wikipedia.org/wiki/MP3" },
};

export const KINDS: Record<string, string> = { photo: "Photo", video: "Video", sidecar: "Tags beside a photo", other: "Other" };
