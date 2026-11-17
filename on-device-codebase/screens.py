# This script redraws the current roast status overlay during the roast process. Unknown if we will need this yet.
from PIL import Image, ImageDraw


def draw_profile_builder(size, builder, fonts):
    frame = Image.new("RGB", size, "#fffdf9")
    draw = ImageDraw.Draw(frame)
    heading, body = fonts
    width, height = size
    ink, muted = "#201a16", "#695b50"

    if builder.saved_name:
        draw.text((14, 21), "Profile saved", font=heading, fill=ink)
        draw.text((14, 65), builder.saved_name, font=body, fill=ink)
        draw.text((14, 102), "Open Roast profiles on the\nweb dashboard to rename\nor refine the profile.", font=body, fill=muted)
        draw.text((14, height - 30), "Press or K0  ·  Back", font=body, fill=muted)
        return frame

    editing_point = builder.point is not None
    title = f"Point {builder.point_index + 1}" if editing_point else "Build a profile"
    draw.text((14, 19), title, font=heading, fill=ink)
    rows = builder.rows()
    selected = builder.field if editing_point else builder.selected
    editing_value = builder.edit_start is not None
    first = max(0, selected - 5)
    for index, (label, value) in enumerate(rows[first:first + 6], first):
        top = 56 + 35 * (index - first)
        active = index == selected
        color = "#fffdf9" if active else ink
        draw.rounded_rectangle(
            (12, top, width - 13, top + 29), radius=8,
            fill="#824527" if active else "#eae1d6",
        )
        draw.text((23, top + 15), label, font=body, fill=color, anchor="lm")
        if value:
            if active and editing_value:
                value = f"< {value} >"
            draw.text((width - 23, top + 15), value, font=body, fill=color, anchor="rm")

    hint = "Press to keep  ·  K0 undo" if editing_value else "Press to choose  ·  K0 back"
    if len(rows) > 6:
        draw.text((14, height - 52), f"{selected + 1} of {len(rows)}", font=body, fill=muted)
    draw.text((14, height - 28), builder.notice or hint, font=body, fill=muted)
    return frame
