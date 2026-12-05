from __future__ import annotations

from collections.abc import Mapping

from marimo_export._json import JsonObject, canonical_bytes, decode_json_object, json_object


class MarimoExportError(Exception):
    """Base class for errors exposed by marimo-export."""

    code: str = "marimo_export_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: Mapping[str, object] | None = None,
    ) -> None:
        if not isinstance(message, str) or not message:
            raise TypeError("error message must be a non-empty string")
        if code is not None:
            if not isinstance(code, str) or not code:
                raise TypeError("error code must be a non-empty string")
            self.code = code
        parsed_details = json_object(
            {} if details is None else details,
            "error.details",
        )
        self._details_bytes = canonical_bytes(parsed_details)
        super().__init__(message)

    @property
    def details(self) -> JsonObject:
        return decode_json_object(self._details_bytes, "error.details")

    def wire(self) -> JsonObject:
        error: JsonObject = {"code": self.code, "message": str(self)}
        details = self.details
        if details:
            error["details"] = details
        return error


class SpecError(MarimoExportError):
    """The recording plan or state space is invalid."""

    code = "spec_invalid"


class DeliveryError(MarimoExportError):
    """The recording directory could not be staged or published."""

    code = "delivery_failed"


class ExportCancelled(MarimoExportError):
    """`ExportOperation.cancel()` stopped the operation after its cleanup finished."""

    code = "cancelled"

    def __init__(self) -> None:
        super().__init__("The export operation was cancelled.")


__all__ = ["DeliveryError", "ExportCancelled", "MarimoExportError", "SpecError"]
