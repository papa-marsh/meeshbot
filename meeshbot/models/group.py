from datetime import datetime

from oxyde import Field, Model


class GroupMeGroup(Model):
    id: str = Field(db_pk=True)
    name: str
    image_url: str | None = Field(default=None)
    created_at: datetime
    response_threshold: float = Field(default=50.0)

    class Meta:
        is_table = True
