# Profile data shared by the on-device builder and the web editor.

import json
from datetime import date
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


PROFILE_DIR = Path(__file__).resolve().parent / "data" / "profiles"
PROFILE_ID = re.compile(r"[0-9]+g-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{2,}")
FIELDS = ("time_s", "inlet_c", "fan_percent")
TEMPERATURE_STEP = 0.5
RANGES = {
    "dose_g": (1, 999),
    "time_s": (0, 3599),
    "inlet_c": (0, 400),
    "fan_percent": (0, 100),
}


def validate_profile(name, dose_g, points):
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise ValueError("Use a name between 1 and 80 characters.")
    if not RANGES["dose_g"][0] <= dose_g <= RANGES["dose_g"][1]:
        raise ValueError("Dose must be between 1 and 999 g.")
    if len(points) < 2 or points[0]["time_s"] != 0:
        raise ValueError("Use at least two points and start at 0 seconds.")
    previous_time = -1
    for point in points:
        for field in FIELDS:
            low, high = RANGES[field]
            if not low <= point[field] <= high:
                raise ValueError("A point is outside the editor's input range.")
        if point["inlet_c"] % TEMPERATURE_STEP:
            raise ValueError("Use 0.5 °C increments for inlet temperature.")
        if point["time_s"] <= previous_time:
            raise ValueError("Point times must increase in order.")
        previous_time = point["time_s"]
    return {"name": name, "dose_g": dose_g, "points": points}


def read_profile(profile_id):
    if not PROFILE_ID.fullmatch(profile_id):
        raise FileNotFoundError(profile_id)
    return json.loads((PROFILE_DIR / f"{profile_id}.json").read_text(encoding="utf-8"))


def list_profiles():
    profiles = []
    for path in sorted(PROFILE_DIR.glob("*.json"), reverse=True):
        if PROFILE_ID.fullmatch(path.stem):
            profile = read_profile(path.stem)
            profiles.append((path.stem, profile["name"], profile["dose_g"]))
    return profiles


def _write_profile(path, profile, replace):
    # Publish the complete file at once so the other interface can read it safely.
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=PROFILE_DIR, delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(profile, output, indent=2)
            output.write("\n")
            output.close()
            if replace:
                temporary.replace(path)
            else:
                path.hardlink_to(temporary)
        finally:
            temporary.unlink(missing_ok=True)


def create_profile(dose_g, points):
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    prefix = f"{dose_g}g-{date.today().isoformat()}"
    number = 1
    while True:
        profile_id = f"{prefix}-{number:02}"
        profile = validate_profile(profile_id, dose_g, points)
        try:
            _write_profile(PROFILE_DIR / f"{profile_id}.json", profile, replace=False)
        except FileExistsError:
            number += 1
        else:
            return profile_id


def update_profile(profile_id, name, dose_g, points):
    if not PROFILE_ID.fullmatch(profile_id):
        raise FileNotFoundError(profile_id)
    profile = validate_profile(name, dose_g, points)
    _write_profile(PROFILE_DIR / f"{profile_id}.json", profile, replace=True)
