
import json

COURSE_FILE = "scripts/entities/course.json"
USER_FILE = "scripts/entities/user.json"

# Charger les identifiants des cours
course_ids = set()

with open(COURSE_FILE, encoding="utf-8") as f:
    for line in f:
        if line.strip():
            course = json.loads(line)
            course_ids.add(course["id"])

# Tester la correspondance des identifiants
total = 0
matched = 0
examples = []

with open(USER_FILE, encoding="utf-8") as f:
    for line in f:
        if not line.strip():
            continue

        user = json.loads(line)

        orders = user.get("course_order", [])

        for course_order in orders:
            total += 1

            # Tester la correspondance avec C_...
            candidate = f"C_{course_order}"

            if candidate in course_ids:
                matched += 1

                if len(examples) < 10:
                    examples.append(candidate)

print("===== ENROLLMENT MAPPING =====")
print("Course IDs available:", len(course_ids))
print("Enrollment records:", total)
print("Matched IDs:", matched)

if total:
    print("Mapping coverage:", round(matched / total * 100, 2), "%")

print("Examples:", examples)
