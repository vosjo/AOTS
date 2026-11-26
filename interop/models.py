from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from stars.models import Project


class InteropImportBatch(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='interop_imports')
    source = models.CharField(max_length=32, default='astra')
    filename = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=32, default='pending')
    summary = models.JSONField(default=dict, blank=True)
    warnings = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.source} import {self.pk} ({self.status})'


class InteropRecord(models.Model):
    SOURCE_ASTRA = 'astra'

    source = models.CharField(max_length=32)
    external_id = models.CharField(max_length=128)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    import_batch = models.ForeignKey(
        InteropImportBatch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='records',
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['source', 'external_id', 'content_type'],
                name='interop_record_unique_external',
            ),
        ]
        indexes = [
            models.Index(fields=['source', 'external_id']),
        ]

    def __str__(self):
        return f'{self.source}:{self.external_id} -> {self.content_type_id}:{self.object_id}'


class InteropSubFitRecord(models.Model):
    """Maps ASTRA fit UUIDs to HDF5 FITS/<fit_id> inside a container Analysis."""

    SOURCE_ASTRA = 'astra'

    source = models.CharField(max_length=32, default=SOURCE_ASTRA)
    external_id = models.CharField(max_length=128)
    analysis = models.ForeignKey(
        'analysis.Analysis',
        on_delete=models.CASCADE,
        related_name='interop_sub_fits',
    )
    fit_id = models.CharField(max_length=128)
    import_batch = models.ForeignKey(
        InteropImportBatch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sub_fit_records',
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['source', 'external_id'],
                name='interop_subfit_unique_external',
            ),
        ]
        indexes = [
            models.Index(fields=['source', 'external_id']),
        ]

    def __str__(self):
        return f'{self.source}:{self.external_id} -> {self.analysis_id}:{self.fit_id}'


def _original_blobs_path(instance, filename):
    return f'interop/originals/{filename}'


class InteropOriginal(models.Model):
    """
    The original external object (e.g. an ASTRA spectrum or RV curve) as imported.

    Export starts from it and overwrites what AOTS manages, so fields and binary
    arrays AOTS does not model (telluric fits, masks, flags, catalog values, …)
    survive a round trip. Binary arrays live in ``blobs`` (npz); ``payload``
    references them as {"__blob__": "<array name>"}.
    """

    SOURCE_ASTRA = 'astra'

    KIND_STAR = 'star'
    KIND_PHOTOMETRY = 'photometry'
    KIND_SPECTRUM = 'spectrum'
    KIND_SPECTRAL_FIT = 'spectral_fit'
    KIND_RV = 'rv'
    KIND_LIGHTCURVE = 'lightcurve'
    KIND_LC_FIT = 'lc_fit'
    KIND_SED_MODEL = 'sed_model'

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='interop_originals')
    source = models.CharField(max_length=32, default=SOURCE_ASTRA)
    kind = models.CharField(max_length=32)
    external_id = models.CharField(max_length=255)
    payload = models.JSONField(default=dict, blank=True)
    blobs = models.FileField(upload_to=_original_blobs_path, blank=True, default='')
    import_batch = models.ForeignKey(
        InteropImportBatch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='originals',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['project', 'source', 'kind', 'external_id'],
                name='interop_original_unique',
            ),
        ]

    def __str__(self):
        return f'{self.source}:{self.kind}:{self.external_id} (project {self.project_id})'


@receiver(post_delete, sender=InteropOriginal)
def _delete_original_blobs(sender, instance, **kwargs):
    if instance.blobs:
        instance.blobs.delete(save=False)
