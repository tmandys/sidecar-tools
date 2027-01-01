# IPTC TechReference attribution

This package includes the unmodified IPTC Photo Metadata TechReference 2025.1
JSON in `vendor/iptc-pmd-techreference_2025.1.json`.

- Author/publisher: IPTC, the International Press Telecommunications Council.
- Copyright (c) 2025 IPTC, the International Press Telecommunications Council. All Rights Reserved.
- Source: https://iptc.org/std/photometadata/specification/iptc-pmd-techreference_2025.1.json
- Upstream release timestamp: `2025-11-04T09:58:40+00:00`.
- Documentation: https://iptc.org/std/photometadata/documentation/techreference/
- License: Creative Commons Attribution 4.0 International (CC BY 4.0).
- License text: https://creativecommons.org/licenses/by/4.0/legalcode

The TechReference documentation explicitly applies CC BY 4.0 to the data in
its "Key features" section, not just to the documentation itself. Redistribution
and adaptations, including commercial use, are permitted subject to attribution,
license/disclaimer retention and indication of changes; no endorsement is implied.
The data and derived IPTC helptext are not relicensed under the project's Apache
license. The full CC BY 4.0 text is included as `LICENSES/CC-BY-4.0.txt` in the
source distribution and in the wheel's `.dist-info/licenses/` directory.

Verified against the official source on 2027-01-01: byte-for-byte identical.
SHA-256: `592c37b01fe02c7333cd7059a212bdceee13c1147ad7bcc6dbe996ba433128a8`.

The upstream JSON is redistributed without changes. At runtime, sidecar-tools
transforms its definitions into Python objects, prefixes standard IDs with
`iptc.` or `iptc.struct.<structure>.`, and retains original reference paths.
The `description` field contains upstream `helptext` where available; its
provenance is recorded as `description_kind: helptext`. It is not presented
as a verbatim copy of the formal Definition row from the prose standard.
Application profiles and project-specific supplemental fields are separate
work, not IPTC-verified implementations or endorsements.
