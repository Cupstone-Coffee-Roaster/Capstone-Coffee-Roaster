# Profile data shared by the on-device builder and the web editor.

import json
import logging
from datetime import date
from math import isfinite
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


ROOT = Path(__file__).resolve().parents[1]
PROFILE_DIR = ROOT / "data" / "profiles"
PRESET_DIR = ROOT / "presets" / "roast-profiles"
PROFILE_ID = re.compile(r"[0-9]+g-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{2,}")
PRESET_ID = re.compile(r"preset-[a-z0-9]+(?:-[a-z0-9]+)*")
FIELDS = ("time_s", "inlet_c", "fan_percent")
TEMPERATURE_STEP = 0.5
RANGES = {
    "dose_g": (1, 999),
    "time_s": (0, 3599),
    "inlet_c": (0, 400),
    "fan_percent": (0, 100),
}
CATEGORIES = {"user": "User profile", "generic": "Generic preset", "curated": "Curated preset"}
ROAST_LEVELS = {
    "city": "City", "city_plus": "City+", "full_city": "Full City",
    "full_city_plus": "Full City+", "vienna": "Vienna",
}
VIENNA_WARNING = (
    "Vienna is recommended only for use in a well-ventilated area due to "
    "the increased fumes produced after second crack."
)


def validate_metadata(metadata=None):
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise ValueError("Profile metadata must be an object.")
    result = {
        "category": "user", "roast_level": "", "bean": "", "notes": "",
        "warnings": [], "generic": metadata.get("category") == "generic", "source_id": None, **metadata,
    }
    result.pop("example", None)
    if not isinstance(result["category"], str) or result["category"] not in CATEGORIES:
        raise ValueError("Choose a valid profile category.")
    if not isinstance(result["roast_level"], str) or (result["roast_level"] and result["roast_level"] not in ROAST_LEVELS):
        raise ValueError("Choose a valid roast level.")
    for field, limit in (("bean", 160), ("notes", 2000)):
        value = result[field]
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"Use at most {limit} characters for {field}.")
        result[field] = value.strip()
    if result["category"] == "curated" and not result["bean"]:
        raise ValueError("Identify the green coffee for a curated preset.")
    if not isinstance(result["generic"], bool):
        raise ValueError("The generic flag must be true or false.")
    warnings = result["warnings"]
    if not isinstance(warnings, list) or any(not isinstance(value, str) or len(value) > 500 for value in warnings):
        raise ValueError("Profile warnings must be short text entries.")
    result["warnings"] = list(dict.fromkeys(warnings))
    if result["roast_level"] == "vienna" and VIENNA_WARNING not in result["warnings"]:
        result["warnings"].append(VIENNA_WARNING)
    source = result["source_id"]
    if source is not None and (
        not isinstance(source, str) or not (PROFILE_ID.fullmatch(source) or PRESET_ID.fullmatch(source))
    ):
        raise ValueError("Invalid source profile.")
    return result


def validate_profile(name, dose_g, points, metadata=None):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise ValueError("Use a name between 1 and 80 characters.")
    if isinstance(dose_g, bool) or not isinstance(dose_g, (int, float)) or not isfinite(dose_g) or dose_g % 1:
        raise ValueError("Use a whole number of grams.")
    if not RANGES["dose_g"][0] <= dose_g <= RANGES["dose_g"][1]:
        raise ValueError("Dose must be between 1 and 999 g.")
    if not isinstance(points, list) or len(points) < 2:
        raise ValueError("Use at least two points.")
    previous_time = -1
    for point in points:
        if not isinstance(point, dict):
            raise ValueError("Each point must contain time, inlet temperature and fan output.")
        for field in FIELDS:
            value = point.get(field)
            low, high = RANGES[field]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or not low <= value <= high:
                raise ValueError("A point is outside the editor's input range.")
            if field != "inlet_c" and value % 1:
                raise ValueError("Use whole seconds and whole percentages for fan output.")
        if point["inlet_c"] % TEMPERATURE_STEP:
            raise ValueError("Use 0.5 °C increments for inlet temperature.")
        if point["time_s"] <= previous_time:
            raise ValueError("Point times must increase in order.")
        previous_time = point["time_s"]
    if points[0]["time_s"] != 0:
        raise ValueError("Start the first point at 0 seconds.")
    return {
        "name": name.strip(), "dose_g": int(dose_g), "points": points,
        "metadata": validate_metadata(metadata),
    }


def is_preset(profile_id):
    return isinstance(profile_id, str) and PRESET_ID.fullmatch(profile_id) is not None


def read_profile(profile_id):
    if is_preset(profile_id):
        directory = PRESET_DIR
    elif isinstance(profile_id, str) and PROFILE_ID.fullmatch(profile_id):
        directory = PROFILE_DIR
    else:
        raise FileNotFoundError(profile_id)
    profile = json.loads((directory / f"{profile_id}.json").read_text(encoding="utf-8"))
    return validate_profile(profile["name"], profile["dose_g"], profile["points"], profile.get("metadata"))


def profile_catalog():
    profiles = []
    for directory, pattern in ((PROFILE_DIR, PROFILE_ID), (PRESET_DIR, PRESET_ID)):
        for path in sorted(directory.glob("*.json"), reverse=False):
            if pattern.fullmatch(path.stem):
                try:
                    profile = read_profile(path.stem)
                except (OSError, ValueError, KeyError, TypeError):
                    logging.warning("Could not load roast profile %s", path.name)
                    continue
                profiles.append({"id": path.stem, "bundled": directory == PRESET_DIR, **profile})
    return profiles


def list_profiles():
    # Keep the tuple format used by existing callers.
    return [(profile["id"], profile["name"], profile["dose_g"]) for profile in profile_catalog()]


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


def _user_metadata(metadata):
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise ValueError("Profile metadata must be an object.")
    # Both builders save user profiles, including copies of presets.
    return {**metadata, "category": "user", "generic": False}


def create_profile(dose_g, points, name=None, metadata=None):
    profile = validate_profile("New profile" if name is None else name, dose_g, points, _user_metadata(metadata))
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    prefix = f"{profile['dose_g']}g-{date.today().isoformat()}"
    number = 1
    while True:
        profile_id = f"{prefix}-{number:02}"
        if name is None:
            profile["name"] = profile_id
        try:
            _write_profile(PROFILE_DIR / f"{profile_id}.json", profile, replace=False)
        except FileExistsError:
            number += 1
        else:
            return profile_id


def update_profile(profile_id, name, dose_g, points, metadata=None):
    if is_preset(profile_id):
        raise ValueError("Create a copy to customize a bundled preset.")
    existing = read_profile(profile_id)
    metadata = _user_metadata(existing["metadata"] if metadata is None else metadata)
    profile = validate_profile(name, dose_g, points, metadata)
    _write_profile(PROFILE_DIR / f"{profile_id}.json", profile, replace=True)
