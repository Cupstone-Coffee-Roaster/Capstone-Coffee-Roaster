const panel = document.querySelector(".sensor-panel");
const status = panel.querySelector(".status") ?? document.getElementById("telemetry-status");
const cards = panel.querySelectorAll(".temperature");
const toggle = document.getElementById("temperature-toggle");
const temperatureRanges = new Map();
const chartCanvas = document.getElementById("sensor-chart");
const sensorChart = chartCanvas ? new SensorChart(chartCanvas) : null;
let lastSampleTimestamp;
let readingsStale = false;
let lastSampleChange = performance.now();
let sample = JSON.parse(panel.dataset.sensorSample);
let showFahrenheit = false;

function formatTemperature(celsius, fahrenheit = showFahrenheit) {
    if (!Number.isFinite(celsius)) {
        return "—";
    }
    const value = fahrenheit ? celsius * 9 / 5 + 32 : celsius;
    return value.toFixed(1) + (fahrenheit ? " °F" : " °C");
}

function renderReadings() {
    const probes = sample.thermocouples ?? [sample];
    const enabled = sample.enabled !== false;
    cards.forEach((card, index) => {
        const probe = probes[index] ?? {};
        const celsius = enabled && !probe.error ? probe.temperature_c : undefined;
        const value = showFahrenheit && Number.isFinite(celsius) ? celsius * 9 / 5 + 32 : celsius;
        card.querySelector(".temperature-value").textContent =
            Number.isFinite(value) ? value.toFixed(1) : "—";
        card.querySelector(".temperature-unit").textContent = showFahrenheit ? "°F" : "°C";
        const error = card.querySelector(".sensor-error");
        error.textContent = enabled ? probe.error ?? "" : "";
        error.hidden = !error.textContent;

        const details = card.querySelector(".sensor-metrics");
        if (details) {
            const range = temperatureRanges.get(probe.name ?? index);
            details.querySelector(".alternate-unit-label").textContent = showFahrenheit ? "Celsius" : "Fahrenheit";
            details.querySelector(".alternate-value").textContent = formatTemperature(celsius, !showFahrenheit);
            details.querySelector(".minimum-value").textContent = formatTemperature(range?.min);
            details.querySelector(".maximum-value").textContent = formatTemperature(range?.max);
            card.querySelector(".probe-status").textContent = !enabled ? "Sensor off"
                : probe.error ? "Sensor unavailable"
                : readingsStale ? "Reading stale"
                : Number.isFinite(celsius) ? "Reading available" : "Awaiting data";
        }
    });

    const difference = document.getElementById("temperature-difference");
    if (difference) {
        const inlet = probes.find(probe => probe.name?.toLowerCase() === "inlet");
        const exhaust = probes.find(probe => ["exhaust", "outlet"].includes(probe.name?.toLowerCase()));
        const valid = enabled && inlet && exhaust && !inlet.error && !exhaust.error
            && Number.isFinite(inlet.temperature_c) && Number.isFinite(exhaust.temperature_c);
        const delta = valid ? (inlet.temperature_c - exhaust.temperature_c) * (showFahrenheit ? 9 / 5 : 1) : undefined;
        difference.textContent = Number.isFinite(delta)
            ? delta.toFixed(1) + (showFahrenheit ? " °F" : " °C") : "—";
    }
}

toggle.addEventListener("click", () => {
    showFahrenheit = !showFahrenheit;
    renderReadings();
    if (sensorChart) {
        sensorChart.fahrenheit = showFahrenheit;
        sensorChart.draw();
    }
});

async function updateReadings() {
    const started = performance.now();
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 2000);
    let message;
    try {
        const response = await fetch(panel.dataset.sensorUrl, {
            cache: "no-store", signal: controller.signal,
        });
        if (!response.ok) {
            throw new Error("Sensor request failed");
        }
        sample = await response.json();
        const probes = sample.thermocouples ?? [sample];
        const timestamp = sample.timestamp_ms;
        const hasTimestamp = Number.isFinite(timestamp);
        if (timestamp !== lastSampleTimestamp) {
            lastSampleTimestamp = timestamp;
            lastSampleChange = performance.now();
        }
        const unchangedFor = (performance.now() - lastSampleChange) / 1000;
        const age = hasTimestamp ? Math.max(0, (Date.now() - timestamp) / 1000) : 0;
        const stale = sample.enabled !== false && hasTimestamp && (age > 5 || unchangedFor > 5);
        readingsStale = stale;
        if (sensorChart) {
            sensorChart.addSample(sample, !stale);
            document.getElementById("sensor-sampled").textContent = hasTimestamp
                ? new Date(timestamp).toLocaleTimeString() : "Timestamp unavailable";
            document.getElementById("sample-age").textContent = hasTimestamp
                ? age.toFixed(1) + " s" : "—";
            document.getElementById("request-latency").textContent = Math.round(performance.now() - started) + " ms";
            document.getElementById("sensor-payload").textContent = JSON.stringify(sample, null, 2);
        }
        if (sample.enabled === false) {
            message = "Sensors off";
        } else {
            for (const [index, probe] of probes.entries()) {
                if (!probe.error && Number.isFinite(probe.temperature_c)) {
                    const key = probe.name ?? index;
                    const prior = temperatureRanges.get(key);
                    temperatureRanges.set(key, {
                        min: Math.min(prior?.min ?? probe.temperature_c, probe.temperature_c),
                        max: Math.max(prior?.max ?? probe.temperature_c, probe.temperature_c),
                    });
                }
            }
            message = stale ? "Readings stale" : probes.some(probe => probe.error) ? "Sensor unavailable"
                : probes.some(probe => Number.isFinite(probe.temperature_c)) ? "Reading available" : "Awaiting data";
        }
        const updated = document.getElementById("sensor-updated");
        if (updated) {
            updated.textContent = new Date().toLocaleTimeString();
        }
    } catch {
        sample = {};
        readingsStale = false;
        message = "Update unavailable";
        if (sensorChart) {
            sensorChart.addSample(sample, false);
            document.getElementById("sample-age").textContent = "Unavailable";
            document.getElementById("request-latency").textContent = "Failed";
            document.getElementById("sensor-payload").textContent = "Connection unavailable";
        }
        const updated = document.getElementById("sensor-updated");
        if (updated) {
            updated.textContent = "Connection unavailable";
        }
    } finally {
        clearTimeout(timeout);
    }

    renderReadings();
    status.textContent = message;
    status.classList.toggle("status-ready", message === "Reading available");
    status.classList.toggle("status-waiting", message !== "Reading available");
    setTimeout(updateReadings, Math.max(0, 1000 - (performance.now() - started)));
}

renderReadings();
updateReadings();
