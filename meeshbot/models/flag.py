from datetime import datetime

from oxyde import Field, Model


class Flag(Model):
    key: str = Field(db_pk=True)
    value: bool
    expires_at: datetime | None = Field(default=None)
    updated_at: datetime

    class Meta:
        is_table = True
