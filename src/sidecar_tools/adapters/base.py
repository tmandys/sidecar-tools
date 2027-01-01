"""Common application-facing operations, independent of sidecar syntax."""
from abc import ABC, abstractmethod
from ..metadata import Metadata


def validate_orientation(value):
    if type(value) is not int or not 1 <= value <= 8:
        raise ValueError("orientation must be a TIFF integer from 1 to 8")
    return value


class SidecarAdapter(ABC):
    """Uniform API; item_index selects a DOP virtual copy, or zero for XMP.

    Missing orientation returns None. Writes set absolute TIFF orientation;
    they do not rotate pixels or compose a relative rotation.
    """

    def _property_access(self, item_index):
        from ..properties import PropertyAccess
        from ..mappings import get_profile
        profile = self.profile or get_profile(self.profile_id, catalog=self.catalog)
        return PropertyAccess(self.document, profile, item_index=item_index, catalog=self.catalog)

    def get_prop(self, field_id, default=None, *, item_index=0):
        """Return default only for an absent field; undecodable values raise."""
        return self._property_access(item_index).get_prop(field_id, default)

    def set_prop(self, field_id, value, *, item_index=0):
        """Set a supported canonical field or explicit development operation."""
        self._property_access(item_index).set_prop(field_id, value)

    def prop_capabilities(self, field_id):
        return self._property_access(0).capabilities(field_id)

    @abstractmethod
    def read_metadata(self, *, item_index: int = 0) -> Metadata: ...

    @abstractmethod
    def write_metadata(self, metadata: Metadata, *, item_index: int = 0) -> None: ...

    @abstractmethod
    def read_orientation(self, *, item_index: int = 0) -> int | None: ...

    @abstractmethod
    def write_orientation(self, orientation: int, *, item_index: int = 0) -> None: ...

    @abstractmethod
    def write_invert(self, invert: bool, *, item_index: int = 0) -> None: ...

    @abstractmethod
    def read_invert(self, *, item_index: int = 0) -> bool | None: ...

    @abstractmethod
    def write_bw(self, bw: bool, *, item_index: int = 0) -> None: ...

    @abstractmethod
    def read_bw(self, *, item_index: int = 0) -> bool | None: ...
