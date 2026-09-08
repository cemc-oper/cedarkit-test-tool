# IFS documentation assets: v2026.9.1

This is a complete, self-contained release of frozen, modified ECMWF IFS Open Data from
2026-09-07. It publishes all five documentation assets and `manifest.json`; consumers can pin
only this release and must not combine assets or manifests across releases.

| Variant | File | IFS source and header coverage | Documentation use | SHA-256 / size |
|---|---|---|---|---|
| core | `ifs_eastasia_2026090712_f024.grib2` | `oper/fc`, 12Z, 11 GRIB2 messages; 2t/2d/10u/10v/msl/tp; gh/t at 500 hPa; t/u/v at 850 hPa; instant +24 h and tp accumulation 0–24 h; 361×241, 0–60N/60–150E | Basic discovery, selection, parameters, pressure levels, metadata, index and processing | `0f843b9a64d46cf793674db989bea8096bc3a61c8cdd2564001fdc39577e40f3` / 844,194 B |
| time | `ifs_time_docdomain_2026090712.grib2` | `oper/fc`, 12Z, 7 messages; 2t instant at 0/6/12/24 h; tp accumulations 0–6/12/24 h; 121×121, 20–50N/100–130E | Reference time, step, valid time and accumulated-field examples | `91f3a392c1c60304c52fbca5c23f1e30e7c4f450606a642aca5d237edf2ee639` / 112,509 B |
| ensemble | `ifs_ensemble_docdomain_2026090700.grib2` | 00Z, 42 messages: control `oper/fc` at 0/24 h plus PF 1–20 `enfo/pf` at 0/24 h; 121×121, 20–50N/100–130E | Control selection, member selection, member dimensions and ensemble statistics | `fc71c95b2f9a087d0d73e24642a145a4910f6f482eb0aae659c7a4ae477c7b78` / 698,575 B |
| layers | `ifs_layers_docdomain_2026090712.grib2` | `oper/fc`, 12Z, 2 messages; soil temperature (`sot`) at soilLayer 1/2 with native bounds 0–1 and 1–2 m; 121×121, 20–50N/100–130E | Layered-level and bounds-coordinate examples | `e5261c18f2cf2d8ebb69b703a02ee75db272a63caafa51b4b4d55155d167ad15` / 32,378 B |
| global | `ifs_global_2026090712_f024.grib2` | `oper/fc`, 12Z, 1 message; 2 m temperature at +24 h; 1440×721 global 0.25° grid | Global grid, regridding and area-operator examples | `5f9ab0fd6cc0a48eb744505ba889d4d0f3506d8a20c69ad9b8fed5cc6c491c3e` / 657,110 B |

The complete release is 2,344,766 B across its five GRIB2 assets. The four non-ensemble files
retain their v2026.9.0 content and checksums; the ensemble file is replaced. Its control
messages have native `dataType=fc` and no `number`; PF messages have `dataType=pf`,
`number=perturbationNumber`, and values 1–20.

`manifest.json` is a required release asset and the authoritative machine-readable inventory.
The files contain modified Copernicus Climate Change Service information 2026 and ECMWF IFS
Open Data, licensed under CC-BY-4.0. See `NOTICE` for attribution and disclaimer.
