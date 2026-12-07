"""
Keep imported ASTRA objects so export can write back what AOTS does not model.

Import stores each object (minus sub-objects that are stored on their own) as an
InteropOriginal; blob indices become {"__blob__": name} with the arrays in an
npz file. Export overlays the AOTS entry on the original: AOTS values win, the
rest (telluric fits, masks, flags, catalog values, ids, …) comes back unchanged.
"""

from __future__ import annotations

import io
import json
import uuid
from typing import Any

import numpy as np
from django.core.files.base import ContentFile

from interop.blob_pool import BlobPool, BlobReader
from interop.models import InteropOriginal

# ASTRA blobs holding bytes (uint8); all other "b_*" blobs hold doubles.
BYTE_BLOBS = frozenset({'b_ignore', 'b_scale', 'b_uflag', 'b_fidx'})
_BLOB = '__blob__'


def _is_blob_key(key: str | None) -> bool:
    return bool(key) and key.startswith('b_')


def _capture_blob(index: Any, reader: BlobReader, arrays: dict, key: str) -> Any:
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        return index
    if key in BYTE_BLOBS:
        data = np.frombuffer(reader.get_bytes(index), dtype=np.uint8)
    else:
        data = np.asarray(reader.get_doubles(index), dtype=float)
    name = f'a{len(arrays)}'
    arrays[name] = data
    return {_BLOB: name}


def _capture(value: Any, reader: BlobReader, arrays: dict, key: str | None = None) -> Any:
    if isinstance(value, dict):
        return {k: _capture(v, reader, arrays, k) for k, v in value.items()}
    if isinstance(value, list):
        if _is_blob_key(key):   # a list of blob indices, e.g. SED b_compFlux
            return [_capture_blob(v, reader, arrays, key) for v in value]
        return [_capture(v, reader, arrays) for v in value]
    if _is_blob_key(key):
        return _capture_blob(value, reader, arrays, key)
    return value


def store_original(
    *,
    project,
    kind: str,
    external_id: str,
    obj: dict,
    reader: BlobReader,
    batch=None,
    exclude: tuple[str, ...] = (),
) -> InteropOriginal:
    """Store (or replace) the original of one imported object."""
    arrays: dict[str, np.ndarray] = {}
    payload = _capture({k: v for k, v in obj.items() if k not in exclude}, reader, arrays)
    record, _ = InteropOriginal.objects.get_or_create(
        project=project, source=InteropOriginal.SOURCE_ASTRA, kind=kind, external_id=external_id,
    )
    record.payload = payload
    record.import_batch = batch
    if record.blobs:
        record.blobs.delete(save=False)
    if arrays:
        buffer = io.BytesIO()
        np.savez_compressed(buffer, **arrays)
        record.blobs.save(f'{uuid.uuid4().hex}.npz', ContentFile(buffer.getvalue()), save=False)
    record.save()
    return record


class Original:
    """An imported object ready to be merged into an export entry."""

    def __init__(self, record: InteropOriginal):
        self.payload: dict = record.payload or {}
        self._record = record
        self._arrays = None

    def _array(self, name: str) -> np.ndarray:
        if self._arrays is None:
            with self._record.blobs.open('rb') as fh:
                with np.load(fh) as npz:
                    self._arrays = {key: npz[key] for key in npz.files}
        return self._arrays[name]

    def restore(self, value: Any, bp: BlobPool, key: str | None = None) -> Any:
        """Payload value with its blobs added to ``bp`` (indices into the new pool)."""
        if isinstance(value, dict):
            if set(value) == {_BLOB}:
                data = self._array(value[_BLOB])
                if key in BYTE_BLOBS:
                    return bp.add_bytes(data.astype(np.uint8).tobytes())
                return bp.add_doubles(list(map(float, data)))
            return {k: self.restore(v, bp, k) for k, v in value.items()}
        if isinstance(value, list):
            return [self.restore(v, bp, key) for v in value]
        return value

    def merge(
        self,
        entry: dict,
        bp: BlobPool,
        *,
        prefer_original: tuple[str, ...] = (),
        skip: tuple[str, ...] = (),
    ) -> dict:
        """
        ``entry`` on top of the original. AOTS values win, except for
        ``prefer_original`` keys (AOTS only has placeholders for them, e.g. ids).
        ``skip`` keys of the original are left out (handled by the caller).
        """
        result = {}
        for key, value in self.payload.items():
            if key in skip or (key in entry and key not in prefer_original):
                continue
            result[key] = self.restore(value, bp, key)
        for key, value in entry.items():
            if key in prefer_original and key in self.payload:
                if isinstance(value, dict) and isinstance(result.get(key), dict):
                    result[key] = {**value, **result[key]}
                continue
            result[key] = value
        return result


def load_original(project, kind: str, external_id: str | None) -> Original | None:
    if not external_id:
        return None
    record = InteropOriginal.objects.filter(
        project=project, source=InteropOriginal.SOURCE_ASTRA, kind=kind, external_id=external_id,
    ).first()
    return Original(record) if record is not None else None


def merge_with_original(
    entry: dict,
    project,
    kind: str,
    bp: BlobPool,
    *,
    external_id: str | None = None,
    prefer_original: tuple[str, ...] = (),
    skip: tuple[str, ...] = (),
) -> dict:
    """Shortcut: merge ``entry`` with its stored original, if there is one."""
    original = load_original(project, kind, external_id or entry.get('id'))
    if original is None:
        return entry
    return original.merge(entry, bp, prefer_original=prefer_original, skip=skip)


def rv_point_key(bjd: float, component: int) -> str:
    """Identity of an RV point across import and export (AOTS keeps no point ids)."""
    return f'{float(bjd):.6f}|{2 if int(component or 1) == 2 else 1}'


# Spectrum keys shown as provenance (ASTRA StarPackage spectrumToJson).
_ORIGIN_FIELDS = (
    ('origin', 'origin'), ('originId', 'origin_id'), ('isCoadd', 'is_coadd'),
    ('file', 'file'), ('modeKey', 'mode_key'), ('derivedKind', 'derived_kind'),
)


def spectrum_provenance(spectrum) -> dict | None:
    """Where ASTRA got an imported spectrum from (archive, file, mode), if known."""
    from django.contrib.contenttypes.models import ContentType

    from interop.models import InteropRecord

    external_id = InteropRecord.objects.filter(
        source=InteropRecord.SOURCE_ASTRA,
        content_type=ContentType.objects.get_for_model(spectrum),
        object_id=spectrum.pk,
    ).values_list('external_id', flat=True).first()
    original = load_original(spectrum.project, InteropOriginal.KIND_SPECTRUM, external_id)
    if original is None:
        return None
    payload = original.payload
    info = {target: payload[key] for key, target in _ORIGIN_FIELDS if payload.get(key) not in (None, '')}
    try:
        meta = json.loads(payload.get('originMeta') or '{}')
    except (TypeError, ValueError):
        meta = {}
    # Archive metadata varies per archive; only flat values are worth showing.
    info['meta'] = [
        [key, value] for key, value in (meta.items() if isinstance(meta, dict) else [])
        if isinstance(value, (str, int, float, bool)) and value != ''
    ]
    return info


def rv_point_spectra(analysis) -> dict[str, int]:
    """
    RV points ASTRA measured on an imported spectrum: rv_point_key -> AOTS
    spectrum pk (spectra deleted since are left out). Read from the RV original.
    """
    from django.contrib.contenttypes.models import ContentType

    from interop.models import InteropRecord
    from observations.models import Spectrum

    rv_id = InteropRecord.objects.filter(
        source=InteropRecord.SOURCE_ASTRA,
        content_type=ContentType.objects.get_for_model(analysis),
        object_id=analysis.pk,
    ).values_list('external_id', flat=True).first()
    original = load_original(analysis.project, InteropOriginal.KIND_RV, rv_id)
    if original is None:
        return {}
    by_key = {
        key: point['spectrumId']
        for key, point in (original.payload.get('points') or {}).items()
        if isinstance(point, dict) and point.get('spectrumId')
    }
    if not by_key:
        return {}
    spectrum_pks = dict(InteropRecord.objects.filter(
        source=InteropRecord.SOURCE_ASTRA,
        content_type=ContentType.objects.get_for_model(Spectrum),
        external_id__in=set(by_key.values()),
    ).values_list('external_id', 'object_id'))
    existing = set(Spectrum.objects.filter(
        project=analysis.project, pk__in=spectrum_pks.values(),
    ).values_list('pk', flat=True))
    return {key: spectrum_pks[sid] for key, sid in by_key.items() if spectrum_pks.get(sid) in existing}


def star_original_payload(star) -> dict:
    """The ASTRA star object a star was imported from ({} for stars not from ASTRA)."""
    from django.contrib.contenttypes.models import ContentType

    from interop.models import InteropRecord

    astra_id = InteropRecord.objects.filter(
        source=InteropRecord.SOURCE_ASTRA,
        content_type=ContentType.objects.get_for_model(star),
        object_id=star.pk,
    ).values_list('external_id', flat=True).first()
    original = load_original(star.project, InteropOriginal.KIND_STAR, astra_id)
    return original.payload if original is not None else {}
