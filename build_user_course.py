
import json
import sqlite3
import csv
import os

COURSE_FILE = "scripts/entities/course.json"
USER_VIDEO_FILE = "scripts/relations/user-video.json"
VIDEO_CCID_FILE = "scripts/relations/video_id-ccid.txt"

DB_FILE = "user_course.db"
OUTPUT_FILE = "user-course-interactions.csv"

# ==========================================
# 1. VIDEO ID -> CCID
# ==========================================

video_to_ccid = {}

with open(VIDEO_CCID_FILE, encoding="utf-8") as f:
    for line in f:
        parts = line.split()
        if len(parts) >= 2:
            video_to_ccid[parts[0]] = parts[1]

print("Video mappings:", len(video_to_ccid))

# ==========================================
# 2. CCID -> COURSE ID
# ==========================================

ccid_to_courses = {}

with open(COURSE_FILE, encoding="utf-8") as f:
    for line in f:
        if not line.strip():
            continue

        course = json.loads(line)
        course_id = course["id"]

        for resource in course.get("resource", []):
            video_id = resource.get("resource_id")

            if video_id and video_id.startswith("V_"):
                ccid = video_to_ccid.get(video_id)

                if ccid:
                    ccid_to_courses.setdefault(ccid, set()).add(course_id)

print("CCIDs linked to courses:", len(ccid_to_courses))

# ==========================================
# 3. INITIALISER SQLITE
# ==========================================

if os.path.exists(DB_FILE):
    os.remove(DB_FILE)

conn = sqlite3.connect(DB_FILE)

conn.execute("""
CREATE TABLE interactions (
    user_id TEXT,
    course_id TEXT,
    interaction_count INTEGER DEFAULT 0,
    watch_seconds REAL DEFAULT 0,
    PRIMARY KEY (user_id, course_id)
)
""")

upsert_sql = """
INSERT INTO interactions
(user_id, course_id, interaction_count, watch_seconds)
VALUES (?, ?, ?, ?)
ON CONFLICT(user_id, course_id)
DO UPDATE SET
interaction_count =
    interaction_count + excluded.interaction_count,
watch_seconds =
    watch_seconds + excluded.watch_seconds
"""

# ==========================================
# 4. TRAITER LES INTERACTIONS
# ==========================================

batch = []
processed = 0
matched = 0

with open(USER_VIDEO_FILE, encoding="utf-8") as f:

    for line in f:
        if not line.strip():
            continue

        record = json.loads(line)
        user_id = record["user_id"]

        for item in record.get("seq", []):

            video_id = item.get("video_id")
            ccid = video_to_ccid.get(video_id)

            if not ccid:
                continue

            course_ids = ccid_to_courses.get(ccid, set())

            if not course_ids:
                continue

            segments = item.get("segment", [])

            watch_seconds = sum(
                max(0, s.get("end_point", 0) -
                    s.get("start_point", 0))
                for s in segments
            )

            for course_id in course_ids:
                batch.append((
                    user_id,
                    course_id,
                    1,
                    watch_seconds
                ))

            matched += 1

        processed += 1

        if len(batch) >= 10000:
            conn.executemany(upsert_sql, batch)
            conn.commit()
            batch.clear()

        if processed % 10000 == 0:
            print("Users processed:", processed)

# Dernier lot
if batch:
    conn.executemany(upsert_sql, batch)
    conn.commit()

# ==========================================
# 5. EXPORT CSV
# ==========================================

with open(OUTPUT_FILE, "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f)

    writer.writerow([
        "user_id",
        "course_id",
        "interaction_count",
        "watch_seconds"
    ])

    cursor = conn.execute("""
        SELECT user_id, course_id,
               interaction_count, watch_seconds
        FROM interactions
    """)

    while True:
        rows = cursor.fetchmany(10000)
        if not rows:
            break
        writer.writerows(rows)

# ==========================================
# 6. STATISTIQUES
# ==========================================

total_pairs = conn.execute(
    "SELECT COUNT(*) FROM interactions"
).fetchone()[0]

unique_users = conn.execute(
    "SELECT COUNT(DISTINCT user_id) FROM interactions"
).fetchone()[0]

unique_courses = conn.execute(
    "SELECT COUNT(DISTINCT course_id) FROM interactions"
).fetchone()[0]

print("\n========== FINAL DATASET ==========")
print("Matched video events:", matched)
print("Unique user-course pairs:", total_pairs)
print("Unique users:", unique_users)
print("Unique courses:", unique_courses)
print("CSV generated:", OUTPUT_FILE)

conn.close()
