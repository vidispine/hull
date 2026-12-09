# Changelog

## [1.37.4]

CHANGES:

- the round trip verification of `hull_import.py` normalizes `serviceAccountName: default` on pods that had no ServiceAccount in the input, see the [import documentation](/hull/files/doc/import.md).

FIXES:

- fixed pods that stayed on the removed `default` ServiceAccount of a release upgraded from HULL 1.36 and failed to start with `error looking up service account`. Since 1.37.0 the `default` ServiceAccount is only rendered with `hull.config.general.createDefaultRbacTriplet: true`, and pods without a `serviceAccountName` got none rendered, so that Kubernetes would assign the namespace's own `default` ServiceAccount to them. That only works on new installations: Kubernetes restores a `serviceAccountName` that an upgrade leaves out from the deprecated `serviceAccount` field. HULL now renders `serviceAccountName: default` for these pods, which also repairs releases already upgraded to 1.37.0 to 1.37.3. A pod that only sets the deprecated `serviceAccount` field keeps it, and `hull.config.general.assignDefaultServiceAccountToPods: false` still renders no `serviceAccountName`, see the [configuration documentation](/hull/files/doc/API/hull_config.md).
