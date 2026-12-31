"""A made-up library at the real size for the load test: 25,000 files, real small JPEGs, GPS, faces, people."""
import os, random, sys
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "tests")]  # run from app/
from test_guard import big_library, FILES
from PIL import Image
from photoindex import db
S = sys.argv[1]  # an empty folder: config/ (index.db) and lib/ (the made-up photos) go in it
c = big_library(os.path.join(S, "config", "index.db"))
rnd = random.Random(7)
c.executemany("UPDATE meta SET gps_lat=?, gps_lon=?, width=1200, height=900 WHERE file_id=?",
              [(45 + rnd.random(), -7.5 + rnd.random(), i) for i in range(1, FILES + 1) if i % 5 < 3])
now = db.now()
c.executemany("INSERT INTO people (id, name, created, changed) VALUES (?, ?, ?, ?)",
              [(p, f"Test Person {p}", now, now) for p in range(1, 201)])
faces = []
for i in range(1, FILES + 1, 2):
    for k in range(rnd.choice([1, 1, 2, 3])):
        faces.append((i, 0.1 + k * 0.25, 0.2, 0.3 + k * 0.25, 0.5, 0.9, 120, rnd.randint(1, 200) if rnd.random() < 0.7 else None))
c.executemany("INSERT INTO faces (file_id, x1, y1, x2, y2, score, size_px, person_id) VALUES (?,?,?,?,?,?,?,?)", faces)
c.commit()
print("faces", len(faces))
for (fid, path, kind) in c.execute("SELECT id, path, kind FROM files"):
    full = os.path.join(S, "lib", path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if kind == "photo":
        Image.new("RGB", (1200, 900), ((fid * 37) % 256, (fid * 11) % 256, (fid * 3) % 256)).save(full, quality=80)
    else:
        open(full, "w").write("<x/>")
print("done")
