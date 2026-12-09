"""Kernel-side value selection and transport for a host scratch execution."""

import base64
import hashlib
import io
import json
import sys
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from marimo_export.values import RepresentationTooLarge, Size, _json_bytes, represent

_ARROW = "application/vnd.apache.arrow.stream"


def _selected(value: Any, tokens: Sequence[str]) -> Any:
    for token in tokens:
        index = token.isascii() and token.isdecimal() and (token == "0" or token[0] != "0")
        if isinstance(value, Mapping):
            if token in value:
                value = value[token]
            elif index and int(token) in value:
                value = value[int(token)]
            else:
                raise KeyError(token)
        elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            if not index:
                raise KeyError(token)
            value = value[int(token)]
        elif token.isidentifier() and not token.startswith("_"):
            value = getattr(value, token)
        else:
            raise KeyError(token)
    return value


class _ArrowBuffer(io.BytesIO):
    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit
        self.exceeded = False

    def write(self, data: Any) -> int:
        if self.tell() + memoryview(data).nbytes > self.limit:
            self.exceeded = True
            raise ValueError("The Arrow stream exceeds the read limit.")
        return super().write(data)


def _arrow(value: Any, limit: int) -> bytes | None:
    polars = sys.modules.get("polars")
    sink = _ArrowBuffer(limit)
    try:
        if polars is not None and isinstance(value, polars.DataFrame):
            value.write_ipc_stream(sink, compression="uncompressed")
        else:
            pandas = sys.modules.get("pandas")
            if pandas is not None and isinstance(value, pandas.DataFrame):
                import pyarrow

                value = pyarrow.Table.from_pandas(value)
            arrow = sys.modules.get("pyarrow")
            if arrow is None or not isinstance(value, (arrow.Table, arrow.RecordBatch)):
                return None
            with arrow.ipc.new_stream(sink, value.schema) as writer:
                writer.write(value)
    except Exception:
        if sink.exceeded:
            raise OverflowError("The Arrow stream exceeds the read limit.") from None
        raise
    return sink.getvalue()


class _Envelope:
    def __init__(self, nonce: str, **fields: object):
        self.text = json.dumps({"read": nonce, **fields}, ensure_ascii=True, allow_nan=False)

    def _mime_(self) -> tuple[str, str]:
        return "application/json", self.text


def read_value(namespace: dict[str, Any], request: dict[str, Any]) -> Any:
    nonce = request["nonce"]
    try:
        value = _selected(namespace[request["name"]], request["tokens"])
    except (LookupError, AttributeError):
        return _Envelope(
            nonce, kind="error", code="not-found", message="Variable or pointer is missing."
        )
    except Exception as error:
        return _Envelope(nonce, kind="error", code="conflict", message=str(error))

    limit = request["limit"]
    reasons = []
    for mime in request["accept"] or ["*/*"]:
        if mime == "*/*":
            return value
        try:
            width = height = None
            if mime == _ARROW:
                data = _arrow(value, limit)
                if data is None:
                    continue
            elif mime == "application/x-npy" and (
                (np := sys.modules.get("numpy")) is not None and isinstance(value, np.ndarray)
            ):
                if value.nbytes > limit:
                    raise OverflowError("The array exceeds the read limit.")
                file = io.BytesIO()
                np.save(file, value, allow_pickle=False)
                data = file.getvalue()
            else:
                size = request["size"]
                size = None if size is None else Size(**size)
                if mime == "application/json":
                    # A host JSON read returns the value itself even when its type defines a
                    # different display representation for application/json.
                    data = _json_bytes(value)
                else:
                    rep = represent(value, (mime,), size=size)
                    data, width, height = rep.data, rep.width, rep.height
            if len(data) > limit:
                raise OverflowError("The representation exceeds the read limit.")
            start = request["start"]
            chunk = data[start : start + request["slice"]]
            return _Envelope(
                nonce,
                kind="bytes",
                mimetype=mime,
                size=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                start=start,
                data=base64.b64encode(chunk).decode("ascii"),
                width=width,
                height=height,
            )
        except (OverflowError, RepresentationTooLarge) as error:
            return _Envelope(nonce, kind="error", code="too-large", message=str(error))
        except Exception as error:
            reasons.append(str(error))
    return _Envelope(
        nonce,
        kind="error",
        code="conflict",
        message="The value has no accepted representation. " + " ".join(reasons),
    )
