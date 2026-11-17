# Handle knob input and edits for the roast profile builder.
from roast_profiles import RANGES, TEMPERATURE_STEP, create_profile

# Set how much each field changes per detent.
POINT_FIELDS = (
    ("time_s", 15),
    ("inlet_c", TEMPERATURE_STEP),
    ("fan_percent", 5),
)

def format_time(seconds):
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes:02}:{seconds:02}"


class ProfileBuilder:
    def __init__(self):
        # Start with a curve the user can edit.
        self.dose_g = 100
        self.points = [
            {"time_s": 0, "inlet_c": 150, "fan_percent": 60},
            {"time_s": 180, "inlet_c": 175, "fan_percent": 60},
            {"time_s": 360, "inlet_c": 190, "fan_percent": 60},
        ]
        self.selected = 0
        self.point_index = None
        self.point = None
        self.field = 0
        self.edit_start = None
        self.notice = None
        self.saved_name = None
        self.preview = False

    def rows(self):
        # Show either the profile overview or the fields for one point.
        if self.point is None:
            points = [
                (f"{index + 1:02}  {format_time(point['time_s'])}",
                 f"{point['inlet_c']:.1f} °C  ·  {point['fan_percent']}%")
                for index, point in enumerate(self.points)
            ]
            return [
                ("Dose", f"{self.dose_g} g"), *points,
                ("Add point", ""), ("Preview curve", ""), ("Save profile", ""),
            ]

        rows = [
            ("Time", format_time(self.point["time_s"])),
            ("Target inlet", f"{self.point['inlet_c']:.1f} °C"),
            ("Fan output", f"{self.point['fan_percent']}%"),
            ("Done", ""),
        ]
        # Keep the first point and require at least two points.
        if 0 < self.point_index < len(self.points) and len(self.points) > 2:
            rows.append(("Remove point", ""))
        return rows

    def handle(self, action):
        # Return False when the menu should close the builder.
        if self.saved_name:
            return action not in ("select", "back")
        if self.preview:
            if action in ("select", "back"):
                self.preview = False
            return True

        self.notice = None
        direction = {"next": 1, "previous": -1}.get(action, 0)
        if self.point is not None:
            self._handle_point(action, direction)
        elif self.edit_start is not None:
            # Change the dose by one gram or restore it on Back.
            if direction:
                low, high = RANGES["dose_g"]
                self.dose_g = max(low, min(high, self.dose_g + direction))
            else:
                if action == "back":
                    self.dose_g = self.edit_start
                self.edit_start = None
        elif direction:
            self.selected = (self.selected + direction) % len(self.rows())
        elif action == "back":
            return False
        elif self.selected == 0:
            self.edit_start = self.dose_g
        elif self.selected <= len(self.points):
            self.point_index = self.selected - 1
            # Edit a copy so Back can discard the changes.
            self.point = self.points[self.point_index].copy()
            self.field = 0
        elif self.selected == len(self.points) + 1:
            self._add_point()
        elif self.selected == len(self.points) + 2:
            self.preview = True
        else:
            try:
                self.saved_name = create_profile(self.dose_g, self.points)
            except (OSError, ValueError) as error:
                print(f"Profile save failed: {error}", flush=True)
                self.notice = "Could not save profile"
        return True

    def _add_point(self):
        time_s = self.points[-1]["time_s"]
        limit = RANGES["time_s"][1]
        if time_s == limit:
            self.notice = "Maximum time reached"
            return
        # Start the new point one minute after the last one when possible.
        self.point_index = len(self.points)
        self.point = {**self.points[-1], "time_s": min(limit, time_s + 60)}
        self.field = 0

    def _handle_point(self, action, direction):
        index = self.point_index
        if self.edit_start is not None:
            key, increment = POINT_FIELDS[self.field]
            if direction:
                low, high = RANGES[key]
                # Keep the edited time between its neighbors.
                if key == "time_s":
                    low = self.points[index - 1]["time_s"] + 1
                    if index + 1 < len(self.points):
                        high = self.points[index + 1]["time_s"] - 1
                self.point[key] = max(low, min(high, self.point[key] + direction * increment))
            else:
                if action == "back":
                    self.point[key] = self.edit_start
                self.edit_start = None
        elif direction:
            self.field = (self.field + direction) % len(self.rows())
        elif action == "back":
            self.point = None
        elif self.field == 0 and index == 0:
            # Lock the first point at the start of the roast.
            self.notice = "First point starts at 00:00"
        elif self.field < len(POINT_FIELDS):
            self.edit_start = self.point[POINT_FIELDS[self.field][0]]
        else:
            # Done saves the point. The other action removes it.
            if self.field == len(POINT_FIELDS):
                self.points[index:index + 1] = [self.point]
                self.selected = index + 1
            else:
                del self.points[index]
                self.selected = min(index + 1, len(self.points))
            self.point = None
