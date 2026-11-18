// Keep a rolling browser session and draw every signal on the same time axis.
class SensorChart {
    constructor(canvas) {
        this.canvas = canvas;
        this.context = canvas.getContext("2d");
        this.series = new Map();
        this.rows = [];
        this.pausedRows = null;
        this.windowMs = 5 * 60 * 1000;
        this.cursor = null;
        this.lastTimestamp = null;
        this.colors = ["#824527", "#286b59", "#426a94", "#a36a19"];
        this.legend = document.getElementById("chart-legend");
        this.inspector = document.getElementById("chart-inspector");
        this.windowSelect = document.getElementById("chart-window");
        this.windowSelect.addEventListener("change", () => {
            this.windowMs = Number(this.windowSelect.value) * 60 * 1000;
            this.draw();
        });
        this.pause = document.getElementById("chart-pause");
        this.pause.addEventListener("click", () => {
            this.pausedRows = this.pausedRows ? null : this.rows.slice();
            this.pause.textContent = this.pausedRows ? "Resume live" : "Pause view";
            this.pause.setAttribute("aria-pressed", String(Boolean(this.pausedRows)));
            this.cursor = null;
            this.draw();
        });
        canvas.addEventListener("pointermove", event => {
            const bounds = canvas.getBoundingClientRect();
            this.cursor = event.clientX - bounds.left;
            this.draw();
        });
        canvas.addEventListener("pointerleave", () => {
            this.cursor = null;
            this.draw();
        });
        new ResizeObserver(() => this.draw()).observe(canvas);
    }

    addSeries(key, label, axis, color, step = false) {
        if (this.series.has(key)) {
            return;
        }
        const button = document.createElement("button");
        button.type = "button";
        button.className = "chart-series";
        button.style.setProperty("--series-color", color);
        button.setAttribute("aria-pressed", "true");
        const name = document.createElement("span");
        name.textContent = label;
        const value = document.createElement("strong");
        value.textContent = "—";
        button.append(name, value);
        const series = {key, label, axis, color, step, visible: true, button, value};
        button.addEventListener("click", () => {
            series.visible = !series.visible;
            button.setAttribute("aria-pressed", String(series.visible));
            this.draw();
        });
        this.legend.append(button);
        this.series.set(key, series);
    }

    addSample(sample, available = true) {
        const timestamp = available && Number.isFinite(sample.timestamp_ms) ? sample.timestamp_ms : Date.now();
        // Repeated HTTP polls can return the same hardware snapshot.
        if (available && timestamp === this.lastTimestamp) {
            if (!this.pausedRows) {
                this.draw();
            }
            return;
        }
        this.lastTimestamp = available ? timestamp : null;
        const values = {};
        const probes = sample.thermocouples ?? (Number.isFinite(sample.temperature_c) ? [sample] : []);
        probes.forEach((probe, index) => {
            const label = probe.name ?? "Thermocouple";
            const key = "temperature:" + (probe.name ?? index);
            this.addSeries(key, label, "temperature", this.colors[index % this.colors.length]);
            values[key] = available && sample.enabled !== false && !probe.error && Number.isFinite(probe.temperature_c)
                ? probe.temperature_c : null;
        });

        // Future payloads can supply these fields without changing the plotting loop.
        for (const [key, label, axis, color] of [
            ["fan_percent", "Fan", "percent", "#426a94"],
            ["heater_on", "Heater", "state", "#b46836"],
        ]) {
            if (Object.hasOwn(sample, key)) {
                this.addSeries(key, label, axis, color, true);
                const raw = sample[key];
                const valid = axis === "state" ? typeof raw === "boolean"
                    : Number.isFinite(raw) && raw >= 0 && raw <= 100;
                values[key] = available && valid ? (axis === "state" ? Number(raw) : raw) : null;
            }
        }
        this.rows.push({time: timestamp, values});
        const cutoff = Date.now() - 30 * 60 * 1000;
        // Bound memory even if the sensor publishes faster than once a second.
        this.rows = this.rows.filter(row => row.time >= cutoff).slice(-3600);
        if (!this.pausedRows) {
            this.draw();
        }
    }

    valueLabel(value, series) {
        if (!Number.isFinite(value)) {
            return "—";
        }
        if (series.axis === "state") {
            return value ? "On" : "Off";
        }
        if (series.axis === "percent") {
            return value.toFixed(0) + "%";
        }
        return (this.fahrenheit ? value * 9 / 5 + 32 : value).toFixed(1) + (this.fahrenheit ? " °F" : " °C");
    }

    draw() {
        const ctx = this.context;
        const width = this.canvas.clientWidth;
        const height = this.canvas.clientHeight;
        if (!width || !height) {
            return;
        }
        const ratio = window.devicePixelRatio || 1;
        this.canvas.width = Math.round(width * ratio);
        this.canvas.height = Math.round(height * ratio);
        ctx.scale(ratio, ratio);
        const rows = this.pausedRows ?? this.rows;
        const end = this.pausedRows && rows.length ? rows[rows.length - 1].time : Date.now();
        const start = end - this.windowMs;
        const visible = [...this.series.values()].filter(series => series.visible);
        const hasRightAxis = visible.some(series => series.axis !== "temperature");
        const left = 48, top = 24, right = width - (hasRightAxis ? 48 : 12), bottom = height - 36;
        const points = rows.filter(row => row.time >= start && row.time <= end);
        const temperatures = [];
        for (const row of points) {
            for (const series of visible) {
                const value = row.values[series.key];
                if (series.axis === "temperature" && Number.isFinite(value)) {
                    temperatures.push(this.fahrenheit ? value * 9 / 5 + 32 : value);
                }
            }
        }
        const minimum = temperatures.length ? Math.min(...temperatures) : (this.fahrenheit ? 32 : 0);
        const maximum = temperatures.length ? Math.max(...temperatures) : (this.fahrenheit ? 212 : 100);
        const span = Math.max(20, maximum - minimum + 10);
        const roughStep = span / 4;
        const magnitude = 10 ** Math.floor(Math.log10(roughStep));
        const step = [1, 2, 5, 10].find(value => value * magnitude >= roughStep) * magnitude;
        const low = Math.floor((minimum - 5) / step) * step;
        const high = Math.max(low + step * 4, Math.ceil((maximum + 5) / step) * step);
        const xAt = time => left + (time - start) / this.windowMs * (right - left);
        const yAt = (value, series) => {
            if (series.axis !== "temperature") {
                const percent = series.axis === "state" ? value * 100 : value;
                return bottom - percent / 100 * (bottom - top);
            }
            const temperature = this.fahrenheit ? value * 9 / 5 + 32 : value;
            return bottom - (temperature - low) / (high - low) * (bottom - top);
        };

        ctx.font = '12px "League Spartan", sans-serif';
        ctx.lineWidth = 1;
        for (let tick = 0; tick <= 4; tick++) {
            const y = bottom - tick / 4 * (bottom - top);
            ctx.strokeStyle = "#ece3d9";
            ctx.beginPath();
            ctx.moveTo(left, y);
            ctx.lineTo(right, y);
            ctx.stroke();
            ctx.fillStyle = "#695b50";
            ctx.textAlign = "right";
            ctx.fillText((low + tick / 4 * (high - low)).toFixed(0), left - 10, y + 4);
            if (hasRightAxis) {
                ctx.textAlign = "left";
                ctx.fillText(String(tick * 25), right + 8, y + 4);
            }
        }
        ctx.fillStyle = "#695b50";
        ctx.textAlign = "left";
        ctx.fillText(this.fahrenheit ? "°F" : "°C", left, 12);
        if (hasRightAxis) {
            ctx.textAlign = "right";
            ctx.fillText("% / on–off", right, 12);
        }
        const ticks = width < 500 ? 2 : 4;
        for (let tick = 0; tick <= ticks; tick++) {
            const time = start + tick / ticks * this.windowMs;
            const label = new Date(time).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"});
            ctx.textAlign = tick === 0 ? "left" : tick === ticks ? "right" : "center";
            ctx.fillText(label, xAt(time), bottom + 24);
        }

        ctx.save();
        ctx.beginPath();
        ctx.rect(left, top - 2, right - left, bottom - top + 4);
        ctx.clip();
        for (const series of visible) {
            ctx.strokeStyle = series.color;
            ctx.lineWidth = 2.5;
            ctx.lineJoin = "round";
            ctx.setLineDash(series.step ? [5, 3] : []);
            ctx.beginPath();
            let previous = null;
            for (const row of points) {
                const value = row.values[series.key];
                // Leave a gap for missing readings or an interruption in sampling.
                if (!Number.isFinite(value)) {
                    previous = null;
                    continue;
                }
                const x = xAt(row.time), y = yAt(value, series);
                if (!previous || row.time - previous.time > 5000) {
                    ctx.moveTo(x, y);
                } else {
                    if (series.step) {
                        ctx.lineTo(x, previous.y);
                    }
                    ctx.lineTo(x, y);
                }
                previous = {time: row.time, y};
            }
            ctx.stroke();
            if (previous) {
                ctx.setLineDash([]);
                ctx.fillStyle = series.color;
                ctx.beginPath();
                ctx.arc(xAt(previous.time), previous.y, 3, 0, Math.PI * 2);
                ctx.fill();
            }
        }
        ctx.restore();
        ctx.setLineDash([]);

        const latest = rows[rows.length - 1];
        for (const series of this.series.values()) {
            series.value.textContent = this.valueLabel(latest?.values[series.key], series);
        }
        if (this.cursor !== null && points.length) {
            const target = start + Math.max(0, Math.min(1, (this.cursor - left) / (right - left))) * this.windowMs;
            const row = points.reduce((best, point) => Math.abs(point.time - target) < Math.abs(best.time - target) ? point : best);
            ctx.strokeStyle = "#b9a99a";
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(xAt(row.time), top);
            ctx.lineTo(xAt(row.time), bottom);
            ctx.stroke();
            if (this.inspector) {
                this.inspector.textContent = [
                    new Date(row.time).toLocaleTimeString(),
                    ...visible.map(series => series.label + " " + this.valueLabel(row.values[series.key], series)),
                ].join(" · ");
            }
        } else if (this.inspector) {
            this.inspector.textContent = this.pausedRows ? "View paused. Live readings continue below."
                : "Move across the graph to inspect a reading.";
        }
        const empty = document.getElementById("chart-empty");
        empty.textContent = this.series.size && !visible.length
            ? "Select a signal to view" : "Waiting for sensor readings";
        empty.hidden = points.some(row =>
            visible.some(series => Number.isFinite(row.values[series.key])));
    }
}
