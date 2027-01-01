"""Small, format-independent transfer model. None means absent, not delete."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Metadata:
    rating: int | None = None
    color_label: str | None = None

    def __post_init__(self) -> None:
        if self.rating is not None and (type(self.rating) is not int or not 0 <= self.rating <= 5):
            raise ValueError("Transfer rating must be an integer from 0 to 5")
        if self.color_label is not None and not isinstance(self.color_label, str):
            raise ValueError("Color label must be a string")
