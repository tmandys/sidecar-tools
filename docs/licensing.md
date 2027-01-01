# Licensing and distribution

Original sidecar-tools code is licensed under Apache-2.0. The root `LICENSE`
contains the full license text. This does not relicense third-party material.

## IPTC TechReference

The bundled `src/sidecar_tools/mappings/data/vendor/iptc-pmd-techreference_2025.1.json`
is IPTC Photo Metadata TechReference 2025.1, published by the International Press
Telecommunications Council (IPTC). Its release timestamp is
`2025-11-04T09:58:40+00:00`.

IPTC's [TechReference documentation](https://iptc.org/std/photometadata/documentation/techreference/)
explicitly states in "Key features" that the **data** is available for free under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
This covers redistribution and adaptations, including commercial use, with the
conditions in the [legal code](https://creativecommons.org/licenses/by/4.0/legalcode.en).
In particular, retain attribution, supplied copyright/license/disclaimer notices
and a source link, identify changes, and do not imply endorsement or impose
additional restrictions on the licensed material.

The repository retains the original JSON without changes. On 2027-01-01 it was
byte-for-byte identical to the [official download](https://iptc.org/std/photometadata/specification/iptc-pmd-techreference_2025.1.json):

```text
SHA-256 592c37b01fe02c7333cd7059a212bdceee13c1147ad7bcc6dbe996ba433128a8
```

Runtime conversion prefixes canonical IDs and produces Python objects; the
upstream helptext used for descriptions retains its provenance and CC BY 4.0
licensing. Those adaptations are documented in the root `NOTICE` and the package's
`mappings/data/NOTICE.md`. Keep the notices when redistributing the data or derived
descriptions. The application-specific mappings are not IPTC-certified.

## Python distributions

`pyproject.toml` uses SPDX expression `Apache-2.0 AND CC-BY-4.0` to describe the
combined distribution: Apache-2.0 code **and** separately licensed CC BY 4.0 data.
This is not a choice between two licenses for the code.

Setuptools 77 or newer supports the SPDX expression and `project.license-files`.
Both wheel and sdist include `LICENSE`, `NOTICE`, and `LICENSES/CC-BY-4.0.txt`.
In wheels, these live under `<distribution>.dist-info/licenses/`; the attribution
notice next to the mapping data is also included. The sdist retains their root
paths. Build from the sdist as well when checking a release.

The Apache text was obtained from https://www.apache.org/licenses/LICENSE-2.0.txt.
The bundled CC BY 4.0 text was obtained from the SPDX license text collection:
https://github.com/spdx/license-list-data/blob/main/text/CC-BY-4.0.txt.
The authoritative CC legal code is linked above.

This review covers the bundled IPTC reference and project licensing. Optional
dependencies retain their own licenses and are not vendored in these distributions.
