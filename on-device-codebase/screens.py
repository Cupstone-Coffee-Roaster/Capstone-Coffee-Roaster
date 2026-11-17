# Draw the profile builder and its preview on the TFT.
from math import floor

from PIL import Image, ImageDraw
from profile_builder import format_time


def draw_profile_preview(frame, draw, builder, fonts):
    heading, body = fonts
    ink, muted = "#201a16", "#695b50"
    grid, border = "#ece3d9", "#ddd0c2"
    coffee, fan = "#824527", "#286b59"
    left, top, right, bottom = 46, 112, frame.width - 46, 253
    duration = builder.points[-1]["time_s"]
    temperatures = [point["inlet_c"] for point in builder.points]
    low = max(0, min(temperatures) - 3)
    high = min(400, max(temperatures) + 3)
    # Choose four evenly spaced temperature intervals that fit the curve.
    for step in (5, 10, 15, 20, 25, 30, 40, 50, 75, 100):
        minimum = max(0, min(step * floor(low / step), 400 - 4 * step))
        if minimum + 4 * step >= high:
            break

    draw.text((14, 16), "Profile preview", font=heading, fill=ink)
    draw.text((14, 43), f"{builder.dose_g} g batch", font=body, fill=muted)
    draw.rounded_rectangle((8, 70, frame.width - 9, 305), radius=13, fill="white", outline=border)
    draw.line((21, 89, 33, 89), fill=coffee, width=2)
    draw.ellipse((25, 87, 29, 91), fill=coffee)
    draw.text((40, 89), "Inlet °C", font=body, fill=coffee, anchor="lm")
    draw.line((146, 89, 150, 89), fill=fan, width=2)
    draw.line((154, 89, 158, 89), fill=fan, width=2)
    draw.text((166, 89), "Fan %", font=body, fill=fan, anchor="lm")

    # Show temperature on the left and fan percentage on the right.
    for tick in range(5):
        y = round(bottom - tick * (bottom - top) / 4)
        draw.line((left, y, right, y), fill=border if tick == 0 else grid)
        draw.text((left - 7, y), str(minimum + tick * step), font=body, fill=coffee, anchor="rm")
        draw.text((right + 7, y), str(tick * 25), font=body, fill=fan, anchor="lm")

    def x_at(seconds):
        return left + (right - left) * seconds / duration

    times = (0, duration // 2, duration) if duration > 1 else (0, duration)
    for seconds in times:
        x = round(x_at(seconds))
        draw.line((x, top, x, bottom), fill=grid)
        draw.text((x, 273), format_time(seconds), font=body, fill=ink, anchor="mm")
    draw.text((frame.width // 2, 292), "Elapsed time", font=body, fill=muted, anchor="mm")

    # Smooth the chart artwork while leaving the labels at native TFT resolution.
    scale = 4
    artwork = Image.new("RGBA", (frame.width * scale, frame.height * scale))
    plot = ImageDraw.Draw(artwork)

    def coordinates(field, axis_min, span):
        return [
            (round(x_at(point["time_s"]) * scale),
             round((bottom - (point[field] - axis_min) * (bottom - top) / span) * scale))
            for point in builder.points
        ]

    # Connect the inlet targets and mark each profile point.
    inlet = coordinates("inlet_c", minimum, 4 * step)
    plot.polygon(
        [(inlet[0][0], bottom * scale), *inlet, (inlet[-1][0], bottom * scale)],
        fill=(130, 69, 39, 23),
    )
    plot.line(inlet, fill=coffee, width=3 * scale, joint="curve")
    for x, y in inlet:
        radius = 3 * scale
        plot.ellipse((x - radius, y - radius, x + radius, y + radius),
                     fill=coffee, outline="white", width=scale)

    # Hold each fan setting until the next point.
    fan_points = coordinates("fan_percent", 0, 100)
    for (x0, y0), (x1, y1) in zip(fan_points, fan_points[1:]):
        for x in range(x0, x1, 9 * scale):
            plot.line((x, y0, min(x + 5 * scale, x1), y0), fill=fan, width=2 * scale)
        if y0 != y1:
            plot.line((x1, y0, x1, y1), fill=fan, width=2 * scale)

    artwork = artwork.resize(frame.size, Image.Resampling.LANCZOS)
    frame.paste(artwork, (0, 0), artwork)


def draw_profile_builder(size, builder, fonts):
    frame = Image.new("RGB", size, "#fffdf9")
    draw = ImageDraw.Draw(frame)
    heading, body = fonts
    width, height = size
    ink, muted = "#201a16", "#695b50"

    # Show the save confirmation or preview in place of the editor.
    if builder.saved_name:
        draw.text((14, 21), "Profile saved", font=heading, fill=ink)
        draw.text((14, 65), builder.saved_name, font=body, fill=ink)
        draw.text((14, 102), "Open Roast profiles on the\nweb dashboard to rename\nor refine the profile.", font=body, fill=muted)
        return frame
    if builder.preview:
        draw_profile_preview(frame, draw, builder, fonts)
        return frame

    editing_point = builder.point is not None
    title = f"Point {builder.point_index + 1}" if editing_point else "Build a profile"
    draw.text((14, 19), title, font=heading, fill=ink)
    rows = builder.rows()
    selected = builder.field if editing_point else builder.selected
    editing_value = builder.edit_start is not None
    # Keep the selected row visible in the seven-row window.
    first = max(0, selected - 6)
    for index, (label, value) in enumerate(rows[first:first + 7], first):
        top = 53 + 34 * (index - first)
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

    if builder.notice:
        draw.text((14, height - 25), builder.notice, font=body, fill=muted)
    elif len(rows) > 7:
        draw.text((14, height - 25), f"{selected + 1} of {len(rows)}", font=body, fill=muted)
    return frame
