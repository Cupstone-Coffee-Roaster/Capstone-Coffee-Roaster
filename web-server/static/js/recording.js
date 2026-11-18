(() => {
    const bar = document.querySelector(".recording-bar");
    const button = document.getElementById("recording-toggle");
    const label = document.getElementById("recording-status");
    const download = document.getElementById("recording-download");
    const error = document.getElementById("recording-error");
    let recording = null;
    let busy = false;
    let requestVersion = 0;
    let actionError = "";

    function render(state) {
        recording = state;
        button.disabled = busy;
        button.textContent = state.active ? "Stop recording" : "Start recording";
        button.setAttribute("aria-pressed", String(state.active));
        const seconds = Math.floor(state.elapsed_s);
        const duration = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
        label.textContent = state.active ? "Recording · " + duration + " · " + state.rows + " rows"
            : state.filename ? "Saved · " + state.rows + " rows" : "Not recording";
        download.hidden = !state.download_url;
        if (state.download_url) {
            download.href = state.download_url;
            download.setAttribute("aria-label", "Download " + state.filename);
        }
        error.textContent = state.error || actionError;
        error.hidden = !error.textContent;
    }

    async function request(action) {
        const version = ++requestVersion;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 5000);
        try {
            const options = {cache: "no-store", signal: controller.signal};
            if (action) {
                options.method = "POST";
                options.headers = {"Content-Type": "application/json"};
                options.body = JSON.stringify({action});
            }
            const response = await fetch(bar.dataset.recordingUrl, options);
            const state = await response.json();
            if (!response.ok) {
                throw new Error(state.error ?? "Recording request failed.");
            }
            if (version === requestVersion) {
                render(state);
            }
        } catch (failure) {
            if (version === requestVersion) {
                button.disabled = true;
                if (action) {
                    actionError = failure.message;
                }
                error.textContent = failure.message;
                error.hidden = false;
            }
        } finally {
            clearTimeout(timeout);
        }
    }

    button.addEventListener("click", async () => {
        if (busy || !recording) {
            return;
        }
        busy = true;
        actionError = "";
        button.disabled = true;
        await request(recording.active ? "stop" : "start");
        busy = false;
        // Refresh after the action so retries always use the server's state.
        await request();
    });

    async function refresh() {
        if (!busy) {
            await request();
        }
        setTimeout(refresh, 1000);
    }

    refresh();
})();
