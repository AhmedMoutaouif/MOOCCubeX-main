
import json

# Chemin du dataset
course_file = "scripts/entities/course.json"

# 1. Charger les cours
courses = []

with open(course_file, "r", encoding="utf-8") as f:
    for line in f:
        if line.strip():
            courses.append(json.loads(line))

# 2. Extraire les vidéos associées aux cours
video_to_course = {}

for course in courses:
    course_id = course["id"]

    for resource in course.get("resource", []):
        video_id = resource.get("resource_id")

        if video_id and video_id.startswith("V_"):
            video_to_course[video_id] = course_id

# 3. Afficher les statistiques
print("\n===== DATASET ANALYSIS =====")
print("Nombre de cours :", len(courses))
print("Nombre de vidéos associées :", len(video_to_course))

# 4. Afficher quelques correspondances
print("\n===== EXAMPLES =====")

for video_id, course_id in list(video_to_course.items())[:10]:
    print(video_id, "->", course_id)
