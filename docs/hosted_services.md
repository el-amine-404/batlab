# Hosted Services

This document provides a summary of the self-hosted services configured in this homelab, along with links to their official documentation.

| Service          | Explanation                                                                                              | Official Documentation                                                   |
| :--------------- | :------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------- |
| **Caddy**        | A powerful, enterprise-ready open-source web server with automatic HTTPS certificates.                   | [caddyserver.com](https://caddyserver.com)                               |
| **AdGuard Home** | A network-wide DNS server for blocking ads/tracking and managing local domain resolution.                | [adguard.com/adguard-home.html](https://adguard.com/adguard-home.html)   |
| **Unbound**      | A validating, recursive, caching DNS resolver designed for high privacy and security.                    | [nlnetlabs.nl/projects/unbound/](https://nlnetlabs.nl/projects/unbound/) |
| **Homepage**     | A highly customizable, modern application dashboard with real-time docker container metrics.             | [gethomepage.dev](https://gethomepage.dev)                               |
| **Jellyfin**     | An open-source media system that lets you stream your movies, shows, and music to any device.            | [jellyfin.org](https://jellyfin.org)                                     |
| **Dispatcharr**  | An IPTV stream manager that feeds the iptv-org channels to Jellyfin Live TV, through the VPN.            | [dispatcharr.github.io](https://dispatcharr.github.io/Dispatcharr-Docs/) |
| **NodeCast TV**  | A web player for live TV on PCs and phones, fed by Dispatcharr's Xtream Codes API.                       | [github.com/technomancer702/nodecast-tv](https://github.com/technomancer702/nodecast-tv) |
| **qBittorrent**  | A lightweight, open-source BitTorrent download client with a clean web interface.                        | [qbittorrent.org](https://www.qbittorrent.org)                           |
| **Sonarr**       | A TV show collection manager that automates downloading and organizing Usenet and BitTorrent files.      | [sonarr.tv](https://sonarr.tv)                                           |
| **Radarr**       | A movie collection manager that automates downloading and organizing Usenet and BitTorrent files.        | [radarr.video](https://radarr.video)                                     |
| **Lidarr**       | A music collection manager that automates downloading and organizing Usenet and BitTorrent files.        | [lidarr.audio](https://lidarr.audio)                                     |
| **Aurral**       | Music requests and discovery, the Seerr of the music stack; also imports Spotify and YouTube Music playlists. | [docs.aurral.org](https://docs.aurral.org)                               |
| **Feishin**      | A better player for Navidrome in the browser (synced lyrics, queue, playlists); logs in with each user's Navidrome account. | [github.com/jeffvli/feishin](https://github.com/jeffvli/feishin)          |
| **Stanzarr**     | Lyrics for the music libraries: tracks every song's lyrics, fetches them from LRCLIB, AI sync on a GPU worker, lyrics editor. | private project (`~/stanzarr`) |
| **slskd**        | A Soulseek client with a web UI, run inside the VPN, for albums torrent sites do not carry.                | [github.com/slskd/slskd](https://github.com/slskd/slskd)                 |
| **Soularr**      | Hands Lidarr's missing albums to slskd and has Lidarr import what it finds.                                | [github.com/mrusse/soularr](https://github.com/mrusse/soularr)           |
| **songdrop**     | One page for pasted links: Spotify through spotDL, anything else yt-dlp knows; songs go to the music inbox.  | `compose/songdrop/app` (built here)                                |
| **clipseerr**    | The newest music videos to browse and watch; ask for the song (Aurral, else songdrop) or the video (videodrop, into Jellyfin). | `compose/clipseerr` (built here)                                         |
| **subfeed**      | Subreddits as feeds a program can read (JSON Feed, Atom, an API), with a page to manage them; clipseerr's Hot reads one. | `compose/subfeed` (built here)                                           |
| **videodrop**    | Videos for whoever asks: a link, the options and a destination; downloads with yt-dlp, a few at once, live progress, the file back. clipseerr's videos go through it. | `compose/videodrop` (built here)                                         |
| **musicguard**   | (custom) Checks every music file, keeps only audio and clean tags, adds lyrics, quarantines the rest.     | [docs/music.md](music.md)                                                |
| **Readarr**      | An ebook and audiobook manager that automates downloading and organizing Usenet and BitTorrent files.    | [readarr.com](https://readarr.com)                                       |
| **Prowlarr**     | An indexer manager and proxy that syncs torrent track and Usenet indexers with the Arr stack.            | [prowlarr.com](https://prowlarr.com)                                     |
| **Bazarr**       | A companion application that automatically searches, downloads, and manages subtitles for Sonarr/Radarr. | [bazarr.media](https://www.bazarr.media)                                 |
| **Recyclarr**    | A command-line tool that syncs custom quality profiles and formats from TRaSH Guides to Sonarr/Radarr.   | [recyclarr.dev](https://recyclarr.dev)                                   |
| **Frigate**      | A camera NVR in front of the Hikvision DVR: live view of the home cameras in the browser ([cameras](cameras.md)). | [frigate.video](https://frigate.video)                                   |
| **camclips**     | The cameras' recordings, from the DVR's disk: watched along a timeline or live, with photos and videos to save and share; keeps the DVR's clock on Morocco's ([cameras](cameras.md#watching-and-clips-camclips)). | `compose/camclips` (built here)                                          |
| **Uptime Kuma**  | A self-hosted status page and uptime monitoring tool with multi-channel alerting.                        | [uptime.kuma.pet](https://uptime.kuma.pet)                               |
| **Portainer**    | A lightweight management console for creating, updating, and viewing Docker containers.                  | [portainer.io](https://www.portainer.io)                                 |
| **Netdata**      | A real-time system monitoring agent for tracking CPU, memory, and container health metrics.              | [netdata.cloud](https://www.netdata.cloud)                               |
| **Gluetun**      | A lightweight, containerized VPN client for routing other container traffic securely through a VPN.      | [github.com/qdm12/gluetun](https://github.com/qdm12/gluetun)             |
| **Dozzle**       | A simple, real-time web-based log viewer for tracking active Docker container logs.                      | [dozzle.dev](https://dozzle.dev)                                         |
| **Gotenberg**    | A developer-friendly API for converting HTML, Markdown, and Office documents into PDFs.                  | [gotenberg.dev](https://gotenberg.dev)                                   |
| **File Browser** | A lightweight utility providing a web-based file management interface for your directories.              | [filebrowser.org](https://filebrowser.org)                               |
| **Gramps Web**   | The family tree: people, dates, places and photos, filled in from a browser; exports charts and GEDCOM. | [grampsweb.org](https://www.grampsweb.org) |
| **Homebox**      | An inventory of the things you own, with warranties, serial numbers and locations.                       | [homebox.software](https://homebox.software) |
| **Ollama**       | A local model runtime used by private AI services without sending prompts to a hosted model provider.     | [ollama.com](https://ollama.com)                                         |
| **Open WebUI**   | A private, multi-user chat interface connected to the local Ollama runtime.                               | [docs.openwebui.com](https://docs.openwebui.com)                         |
