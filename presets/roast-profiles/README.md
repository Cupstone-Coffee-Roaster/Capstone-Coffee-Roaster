# Example roast presets

City, City+, Full City, Full City+ and Vienna each have a 20 g and 40 g example.
These are illustrative inlet-air curves for testing the profile builder. They
have not been validated on Cupstone. Their names describe intended outcomes,
not measured bean temperatures or guaranteed roast levels. Validate timing,
airflow, roast endpoint and your machine's limits before routine use.

Vienna is recommended only for use in a well-ventilated area due to the increased
fumes produced after second crack. This notice is stored with each Vienna preset
and carried into copies.

Bundled files stay in this directory. Customizing a preset creates a new profile
under `data/profiles`, leaving the bundled example available.

## JSON format

Profiles retain `name`, `dose_g` and `points`. Each point has `time_s`, `inlet_c`
and `fan_percent`. Time starts at zero and increases. Temperatures use 0.5 °C
steps; dose, seconds and fan percentages are whole numbers. Temperature ramps
between points in the preview; fan output holds until the next point.

The additional `metadata` object contains:

- `category`: `generic`, `curated` or `user`
- `roast_level`: `city`, `city_plus`, `full_city`, `full_city_plus`, `vienna` or an empty string
- `bean`: green coffee identification, required for curated presets
- `notes`: editable description
- `warnings`: notices retained when copying or editing
- `generic`: true for generic presets, false for user-created profiles
- `source_id`: the profile or preset copied, or null for a fresh profile

Generic presets describe a roast level. Curated presets are intended for
Cupstone Team recipes for a specific green coffee. User profiles are custom
recipes. Older profiles without metadata load as user profiles. On-device saves
also default to this category. Copying any profile defaults the new category to
user with `generic` set to false, preserving its source and warnings. Both
builders enforce the user category when saving. Legacy `example` fields are
removed when profiles are loaded and are omitted from subsequent saves.

The web editor saves recipes only. Selecting a roast-level label does not change
the curve, detect cracks or introduce a new roast-control algorithm.
