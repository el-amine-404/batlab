// A person browsing photoindex, as the browser does it (calls recorded from headless Chromium); no changes made.
import http from "k6/http";
import { check, sleep, group } from "k6";
const BASE = __ENV.BASE || "http://localhost:8792";
const API = BASE + "/api/v1";
const VUS = parseInt(__ENV.VUS || "1");
export const options = {
  scenarios: { browse: { executor: "ramping-vus", startVUs: 0,
    stages: [{ duration: "15s", target: VUS }, { duration: __ENV.HOLD || "60s", target: VUS }, { duration: "5s", target: 0 }],
    gracefulRampDown: "10s" } },
  thresholds: { http_req_failed: ["rate<0.01"], "http_req_duration{kind:api}": ["p(95)<1000"] },
  summaryTrendStats: ["med", "p(95)", "p(99)", "max"],
};
export function setup() {
  const r = http.post(API + "/auth/login", JSON.stringify({ username: "test", password: __ENV.PASSWORD }),
    { headers: { "content-type": "application/json" } });
  return { cookie: r.cookies.photoindex_session[0].value };
}
const rnd = (n) => 1 + Math.floor(Math.random() * n);
const photo = () => { let i; do { i = rnd(25000); } while (i % 50 === 0); return i; };
function api(path, name) { return { method: "GET", url: API + path, params: { tags: { kind: "api", name } } }; }
function pic(path, name) { return { method: "GET", url: API + path, params: { tags: { kind: "pic", name }, headers: { accept: "image/webp,*/*" } } }; }
function go(list) {
  const rs = http.batch(list);
  rs.forEach((r) => check(r, { "status 200": (x) => x.status === 200 }));
  return rs;
}
export default function (data) {
  http.cookieJar().set(BASE, "photoindex_session", data.cookie);
  const shell = ["/auth/state", "/overview", "/coverage", "/job", "/heat"];
  group("home", () => { go([...shell, "/settings", "/fix/gps"].map((p) => api(p, p))); });
  sleep(2 + Math.random() * 3);
  group("photos grid", () => {
    go([...shell.map((p) => api(p, p)), api("/library/files?offset=0&limit=120", "/library/files"),
        api("/library/folders?under=", "/library/folders"), api("/people/names", "/people/names")]);
    go(Array.from({ length: 40 }, () => pic(`/files/${photo()}/thumb.jpg`, "thumb")));
    go(Array.from({ length: 6 }, () => pic(`/faces/${rnd(21000)}.jpg?v=2`, "face")));
  });
  sleep(3 + Math.random() * 4);
  group("scroll", () => {
    go([api("/library/files?offset=120&limit=120", "/library/files")]);
    go(Array.from({ length: 30 }, () => pic(`/files/${photo()}/thumb.jpg`, "thumb")));
  });
  for (let k = 0; k < 3; k++) {
    sleep(2 + Math.random() * 4);
    group("open a photo", () => {
      const id = photo();
      go([api(`/files/${id}/details`, "/files/:id/details"), api(`/photos/${id}/faces`, "/photos/:id/faces"),
          api(`/photos/${id}/where`, "/photos/:id/where"), pic(`/files/${id}/thumb.jpg?big=true`, "big")]);
    });
  }
  sleep(3 + Math.random() * 4);
  group("people", () => {
    go(["/people", "/people-tidy", "/family-names", "/maybes?limit=1"].map((p) => api(p, p)));
    go(Array.from({ length: 60 }, () => pic(`/faces/${rnd(21000)}.jpg?v=2`, "face")));
  });
  sleep(3 + Math.random() * 4);
  group("search", () => { go([api(`/library/files?q=IMG_0${rnd(240)}&offset=0&limit=120`, "/library/files?q")]); });
  sleep(3 + Math.random() * 4);
  group("map", () => { go([api("/places/spots", "/places/spots")]); });
  sleep(5 + Math.random() * 5);
}
