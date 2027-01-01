# Synthetic XMP development recipes

These minimal packets are authored for sidecar-tools tests. They are not exported
application presets and do not depend on another project's files.

- `negative.xmp`: Camera Raw process 6.7, custom inverted master curve with points
  `(0,255)` and `(255,0)`, and identity red/green/blue curves.
- `negative-bw.xmp`: the same curve values plus saturation `-100`.

The packets intentionally omit application/toolkit identity and timestamps.
Tests compare property values, RDF array shape and point ordering independently
of the production recipe writer. Application interoperability remains covered
separately by application-produced and manual-test fixtures.
