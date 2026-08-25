#!/usr/bin/env python3
"""Generate the frozen ECMWF IFS open-data test assets for cedarkit-test-data.

What it does
------------
1. Downloads one IFS HRES 0.25° forecast step from ECMWF open data
   (CC-BY-4.0) via the ``ecmwf-opendata`` client — surface parameters
   (``levtype=sfc``) and pressure-level parameters (``levtype=pl``).
2. Produces two release assets, using only the ecCodes **Python** API
   for all GRIB2 processing (no cdo / grib_copy / grib_ls):

   - ``ifs_eastasia_<date><time>_f<step>.grib2``
     East-Asia subset: surface parameters 2t/2d/10u/10v/msl/tp plus
     pressure-level gh/t at 500 hPa and t/u/v at 850 hPa, domain
     0–60N, 60–150E. Domain cropping is index math on the regular
     lat/lon grid (see ``crop_message``). For read/plot examples.
   - ``ifs_global_<date><time>_f<step>.grib2``
     Global field, parameter 2t only. For regrid/area operator
     examples.

3. Prints the sha256 of each asset.

The run date/time/step are **pinned below**: ECMWF open data only keeps
the last few run cycles, so an asset must be generated once and frozen
into a GitHub release. To regenerate, update the pinned constants, run
this script, tag the commit and create the release (see README).

Requirements: ``ecmwf-opendata``, ``eccodes`` and ``numpy`` (pip). The
ecCodes Python package needs the ecCodes shared library on the system
(e.g. ``apt install libeccodes0`` or conda). No dependency on reki, cdo
or the ecCodes CLI tools.
"""

import argparse
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import eccodes

# ---------------------------------------------------------------------------
# Pinned data semantics — edit these when regenerating a dataset, then tag.
# ---------------------------------------------------------------------------
DATE = 20260818        # run date, YYYYMMDD
TIME = 0               # run time, UTC hour (0 or 12)
STEP = 24              # forecast step in hours
PARAMS = ["2t", "2d", "10u", "10v", "msl", "tp"]  # east-asia surface params
PL_PARAMS_LEVELS = {                             # east-asia pressure-level
    "gh": [500],                                 # params: shortName -> levels
    "t": [500, 850],
    "u": [850],
    "v": [850],
}
GLOBAL_PARAMS = {"2t"}                           # global-asset params
EASTASIA_BBOX = (60.0, 150.0, 0.0, 60.0)         # lonmin, lonmax, latmin, latmax

TYPE = "fc"
STREAM = "oper"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def asset_name(domain: str, date: int, time: int, step: int) -> str:
    return f"ifs_{domain}_{date}{time:02d}_f{step:03d}.grib2"


def iter_messages(path: Path):
    """Yield (gid, keys-dict) for each GRIB message in *path*.

    The caller must call ``eccodes.codes_release(gid)`` when done with
    each message id.
    """
    with path.open("rb") as f:
        while True:
            gid = eccodes.codes_grib_new_from_file(f)
            if gid is None:
                return
            yield gid


def download(client, target: Path, levtype: str, param,
             date: int, time: int, step: int,
             levelist: list[int] | None = None) -> None:
    print(f"downloading levtype={levtype} param={param} -> {target}")
    request = dict(
        date=date, time=time, step=step,
        stream=STREAM, type=TYPE, levtype=levtype, param=param,
        target=str(target),
    )
    if levelist is not None:
        request["levelist"] = levelist
    client.retrieve(**request)


def crop_message(gid, lonmin: float, lonmax: float,
                 latmin: float, latmax: float) -> None:
    """Crop a regular_ll GRIB message in place to the given bbox.

    Mirrors the geometry ``cdo sellonlatbox`` produced for earlier
    assets: latitude keeps the source scan order (decreasing from
    latmax to latmin), longitude runs eastward from lonmin to lonmax.
    """
    if eccodes.codes_get(gid, "gridType") != "regular_ll":
        raise ValueError("crop only supports regular_ll grids")

    ni = eccodes.codes_get(gid, "Ni")
    nj = eccodes.codes_get(gid, "Nj")
    # Note: the plain GRIB2 geography keys are coded in microdegrees;
    # use the scaled ``*InDegrees`` variants for both get and set.
    lat_first = eccodes.codes_get(gid, "latitudeOfFirstGridPointInDegrees")
    lon_first = eccodes.codes_get(gid, "longitudeOfFirstGridPointInDegrees")
    di = eccodes.codes_get(gid, "iDirectionIncrementInDegrees")
    dj = eccodes.codes_get(gid, "jDirectionIncrementInDegrees")

    # Latitudes decrease from lat_first (90 -> -90 for IFS): row j has
    # latitude lat_first - j*dj.
    j0 = round((lat_first - latmax) / dj)
    j1 = round((lat_first - latmin) / dj)
    # Longitudes increase eastward from lon_first, wrapping at 360:
    # column i has longitude (lon_first + i*di) mod 360.
    i0 = round(((lonmin - lon_first) % 360.0) / di)
    ni_out = round((lonmax - lonmin) / di) + 1
    nj_out = j1 - j0 + 1
    if not (0 <= j0 <= j1 < nj and ni_out <= ni):
        raise ValueError(
            f"bbox {(lonmin, lonmax, latmin, latmax)} outside grid "
            f"({ni}x{nj} from ({lon_first}, {lat_first}))"
        )

    cols = (i0 + np.arange(ni_out)) % ni
    values = eccodes.codes_get_values(gid).reshape(nj, ni)
    subset = values[j0:j1 + 1, :][:, cols]

    eccodes.codes_set(gid, "Ni", ni_out)
    eccodes.codes_set(gid, "Nj", nj_out)
    eccodes.codes_set(gid, "latitudeOfFirstGridPointInDegrees", latmax)
    eccodes.codes_set(gid, "latitudeOfLastGridPointInDegrees", latmin)
    eccodes.codes_set(gid, "longitudeOfFirstGridPointInDegrees", lonmin)
    eccodes.codes_set(gid, "longitudeOfLastGridPointInDegrees", lonmax)
    eccodes.codes_set_values(gid, subset.ravel())


def write_eastasia(sfc_file: Path, pl_file: Path, out_file: Path,
                   bbox) -> None:
    """Write the East-Asia asset: filtered + cropped messages from both
    the surface and pressure-level downloads."""
    lonmin, lonmax, latmin, latmax = bbox
    n = 0
    with out_file.open("wb") as fout:
        for path, is_pl in ((sfc_file, False), (pl_file, True)):
            for gid in iter_messages(path):
                try:
                    if is_pl:
                        short_name = eccodes.codes_get(gid, "shortName")
                        level = eccodes.codes_get(gid, "level")
                        if level not in PL_PARAMS_LEVELS.get(short_name, ()):
                            continue
                    crop_message(gid, lonmin, lonmax, latmin, latmax)
                    eccodes.codes_write(gid, fout)
                    n += 1
                finally:
                    eccodes.codes_release(gid)
    print(f"wrote {n} messages -> {out_file}")


def write_global(sfc_file: Path, out_file: Path) -> None:
    """Write the global asset: wanted surface params, full domain."""
    n = 0
    with out_file.open("wb") as fout:
        for gid in iter_messages(sfc_file):
            try:
                if eccodes.codes_get(gid, "shortName") in GLOBAL_PARAMS:
                    eccodes.codes_write(gid, fout)
                    n += 1
            finally:
                eccodes.codes_release(gid)
    print(f"wrote {n} messages -> {out_file}")


def read_run_date(path: Path) -> tuple[int, int]:
    """Return (run-date YYYYMMDD, run-time UTC hour) from a GRIB file."""
    for gid in iter_messages(path):
        try:
            run_date = eccodes.codes_get(gid, "dataDate")
            run_time = eccodes.codes_get(gid, "dataTime") // 100
            return run_date, run_time
        finally:
            eccodes.codes_release(gid)
    sys.exit(f"error: no GRIB messages found in {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--date", type=int, default=DATE,
        help="run date YYYYMMDD (negative N = N days ago, for probing only; "
             "pin the resolved date in this file afterwards)",
    )
    parser.add_argument("--time", type=int, default=TIME, choices=(0, 6, 12, 18))
    parser.add_argument("--step", type=int, default=STEP)
    parser.add_argument("--output-dir", type=Path, default=Path("build"))
    parser.add_argument(
        "--full-file", type=Path, default=None,
        help="reuse an already-downloaded surface (levtype=sfc) GRIB2 file "
             "instead of downloading (useful on flaky networks; must match "
             "the pinned run date/step)",
    )
    parser.add_argument(
        "--pl-file", type=Path, default=None,
        help="reuse an already-downloaded pressure-level (levtype=pl) GRIB2 "
             "file instead of downloading",
    )
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)

    from ecmwf.opendata import Client

    with tempfile.TemporaryDirectory() as tmp:
        sfc = Path(tmp) / "ifs_sfc.grib2"
        pl = Path(tmp) / "ifs_pl.grib2"

        if args.full_file is not None:
            print(f"reusing pre-downloaded sfc file: {args.full_file}")
            shutil.copy(args.full_file, sfc)
        else:
            download(Client(), sfc, "sfc", PARAMS,
                     date=args.date, time=args.time, step=args.step)

        if args.pl_file is not None:
            print(f"reusing pre-downloaded pl file: {args.pl_file}")
            shutil.copy(args.pl_file, pl)
        else:
            pl_levels = sorted({lv for levels in PL_PARAMS_LEVELS.values()
                                for lv in levels})
            download(Client(), pl, "pl", sorted(PL_PARAMS_LEVELS),
                     date=args.date, time=args.time, step=args.step,
                     levelist=pl_levels)

        # Resolve the actual run date for naming when probing with --date=-N.
        run_date, run_time = read_run_date(sfc)

        eastasia = args.output_dir / asset_name("eastasia", run_date, run_time, args.step)
        global_ = args.output_dir / asset_name("global", run_date, run_time, args.step)

        # East-Asia subset: filter params/levels and crop domain.
        write_eastasia(sfc, pl, eastasia, EASTASIA_BBOX)

        # Global asset: keep only the wanted parameters, full domain.
        write_global(sfc, global_)

    for asset in (eastasia, global_):
        print(f"{sha256(asset)}  {asset.name}  ({asset.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
