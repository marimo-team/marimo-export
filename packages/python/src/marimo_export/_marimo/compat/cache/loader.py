"""Keep marimo's lazy-cache reads and writes inside the calling cell's store access."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from marimo._save.loaders.lazy import LazyLoader

from marimo_export._marimo.compat.cache.store import RecordingStore, run_with_cell_access

if TYPE_CHECKING:
    from marimo._save.signing import CacheSigner


class SequentialLazyLoader(LazyLoader):
    """marimo's lazy loader with blob reads on the calling thread.

    marimo reads an entry's blobs on worker threads. Reading them in order on
    the calling thread keeps the cell's store access in effect for every read
    and runs each deserializer on the kernel thread.
    """

    def __init__(self, name: str, **kwargs: Any) -> None:
        super().__init__(name=name, **kwargs)
        # marimo resolves the configured store and its trust policy before
        # recording begins. A later loader can reuse the same recording store.
        if not isinstance(self.store, RecordingStore):
            self.store = RecordingStore(self.store)

    def _dispatch_write(self, write_fn: Callable[[], None]) -> None:
        # marimo writes an entry on a new thread. Bind the saving cell's
        # store access so that thread's writes keep its namespace and record.
        super()._dispatch_write(run_with_cell_access(write_fn))

    def _read_blobs(
        self,
        unique_keys: set[str],
        ref_type_hints: dict[str, str | None],
        return_ref: str | None,
        return_type_hint: str | None,
        blob_hash_map: dict[str, str] | None = None,
        effective_signer: CacheSigner | None = None,
    ) -> dict[str, Any]:
        from marimo._save.loaders.lazy import (
            LOGGER,
            CacheSignatureError,
            _incomplete_cache_error,
        )

        unpickled: dict[str, Any] = {}
        signature_errors: list[CacheSignatureError] = []
        missing = False
        unreadable = False
        for key in unique_keys:
            try:
                data = self.store.get(key)
                if data:
                    unpickled[key] = self._deserialize_blob(
                        key,
                        data,
                        ref_type_hints,
                        return_ref,
                        return_type_hint,
                        blob_hash_map,
                        effective_signer,
                    )
                else:
                    missing = True
            except CacheSignatureError as error:
                signature_errors.append(error)
                missing = True
            except Exception as error:
                LOGGER.warning("Failed to deserialize blob %s: %s", key, error)
                unreadable = True
        if signature_errors:
            raise signature_errors[0]
        if missing:
            raise _incomplete_cache_error(effective_signer)
        if unreadable:
            raise FileNotFoundError("Incomplete cache: a blob could not be deserialized")
        return unpickled


__all__ = ["SequentialLazyLoader"]
