
import json
import csv
import os

USER_FILE = "scripts/entities/user.json"
OUTPUT_FILE = "data/processed/user-course-enrollments.csv"

os.makedirs("data/processed", exist_ok=True)

total = 0
matched = 0
unmatched = 0
invalid_dates = 0

with open(USER_FILE, "r", encoding="utf-8") as source, \
     open(OUTPUT_FILE, "w", newline="", encoding="utf-8") as output:

    writer = csv.writer(output)

    writer.writerow([
        "user_id",
        "course_id",
        "enroll_time"
    ])

    for line in source:
        if not line.strip():
            continue

        user = json.loads(line)

        user_id = user.get("id")
        courses = user.get("course_order", [])
        dates = user.get("enroll_time", [])

        # Vérifier la correspondance des deux listes
        if len(courses) != len(dates):
            invalid_dates += 1

        for course_num, enroll_time in zip(courses, dates):

            total += 1

            course_id = f"C_{course_num}"

            if not enroll_time:
                invalid_dates += 1
                continue

            # Vérification du format de date
            try:
                from datetime import datetime
                datetime.strptime(
                    enroll_time,
                    "%Y-%m-%d %H:%M:%S"
                )
            except ValueError:
                invalid_dates += 1
                continue

            writer.writerow([
                user_id,
                course_id,
                enroll_time
            ])

            matched += 1

print("\n===== ENROLLMENT DATASET =====")
print("Total enrollment records:", total)
print("Exported records:", matched)
print("Records with missing/invalid dates or length mismatch:", invalid_dates)
print("Output:", OUTPUT_FILE)
