from pydantic import BaseModel, Field
from typing import Optional


class FeedbackCreate(BaseModel):
    user_id: str
    course_id: str
    rating: int = Field(ge=1, le=5)
    comment: Optional[str] = None