from pydantic import BaseModel
from typing import Optional


# Evenements implicites acceptes (un clic n'est PAS une satisfaction)
IMPLICIT_EVENT_TYPES = {"click", "view_time", "completion"}


class EventCreate(BaseModel):
    user_id: str
    course_id: Optional[str] = None
    event_type: str
    # Valeur associee : duree (secondes) pour view_time, 1 pour completion
    value: Optional[float] = None
