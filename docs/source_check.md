# Source check

The source check applies to external text pools, supplied source trees, and saved-pilot derivatives. It matches original file SHA-256 values and HTTP(S) addresses. Keep those identities with the text. Use the separate protected-text and lineage checks for copied text and derivatives.

## Modes and private settings

- **Required** when any of `HDOCSYNGEN_SOURCE_CHECK`, `HDOCSYNGEN_RESTRICTED_EVAL`, `HDOCSYNGEN_OFFICIAL`, or `HDOCSYNGEN_RELEASE` is set. Missing settings, missing or changed files, missing source identities, or any nonzero matcher exit stop the build. Saved-pilot derivatives also require a checked parent.
- **Unchecked** with all four settings unset. The build can run locally and marks its manifest or report `"reservation_check": "not run"`.

Set `HDOCSYNGEN_SOURCE_CHECK` to a private JSON settings file. Paths are resolved from `HDOCSYNGEN_RESTRICTED_EVAL` when relative. Use absolute paths to run without that root setting.

```json
{
  "schema": "hdocsyngen_source_check_config.v1",
  "matcher": {"path": "<matcher path>", "sha256": "<expected SHA-256>"},
  "list": {"path": "<list path>", "sha256": "<expected SHA-256>"}
}
```

The checker verifies both file digests, then invokes the matcher in isolated Python with `check LIST MANIFEST`. It sends only source identity metadata and discards matcher diagnostics. The private files and their pins stay outside hdocsyngen.

## Release and publish

Use required mode for release builds. Before staging, packaging for publication, or uploading, run the release preflight on the completed manifests for the outputs you are publishing. It exits nonzero for unchecked, unmarked, unreadable, or missing manifests.

```sh
python -m hdocsyngen.input_reservation verify OUTPUT_DIR [OUTPUT_DIR ...]
```

For commands that emit their JSON report on stdout, save it and pass the report path to `verify`. Use the file roster and hashes in the checked manifest to select the files for upload.
