(() => {
    const form = document.querySelector('#debug-settings');
    if (!form) return;
    let revision = null, saving = false, polling = false, recording = false;
    const error = document.querySelector('#debug-error');
    const message = document.querySelector('#debug-save-state');
    function showError(text = '') { error.textContent = text; error.hidden = !text; }
    async function request(url, payload) {
        const response = await fetch(url, payload ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)} : {cache: 'no-store'});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || data.message || 'Request failed.');
        return data;
    }
    function updateSettings(info, fill = false) {
        if (fill) {
            for (const [key, value] of Object.entries(info.saved)) {
                const input = form.elements.namedItem(key);
                if (!input) continue;
                if (input.type === 'checkbox') input.checked = value;
                else input.value = value;
            }
            revision = info.revision;
            message.textContent = 'Saved values loaded. No unsaved changes.';
        } else if (revision && revision !== info.revision) {
            message.textContent = 'The saved file changed elsewhere. Reload saved settings before saving.';
        }
        form.querySelectorAll('fieldset').forEach(group => group.disabled = !info.editable || saving);
        document.querySelector('#debug-save').disabled = !info.editable || saving || !revision;
        const pending = document.querySelector('#debug-pending');
        pending.hidden = info.restart_pending.length === 0;
        pending.textContent = `Restart required for: ${info.restart_pending.join(', ')}. A new roast is blocked until restart or until you restore the active output settings.`;
        if (!info.editable) message.textContent = 'Settings locked during roasting, cooling, faults, or a latched E-STOP.';
        document.querySelector('#debug-sensors').disabled = !info.editable || saving;
        document.querySelector('#debug-sensors').textContent = `Sensors: ${info.sensors_enabled ? 'ON — turn off' : 'OFF — turn on'}`;
    }
    function updateReadouts(info, roast, log) {
        document.querySelector('.debug-status').dataset.state = roast.state;
        const estop = document.querySelector('#debug-estop');
        estop.textContent = roast.state === 'estop' ? 'Reset E-Stop' : 'E-STOP';
        estop.dataset.debugCommand = roast.state === 'estop' ? 'reset' : 'estop';
        const entries = {
            'Controller state': roast.state, 'Controller message': roast.message,
            'Output mode': info.simulated ? 'Simulated GPIO outputs' : roast.hardware_ready ? 'Physical outputs enabled' : 'Physical outputs disabled',
            'Worker thread': info.worker_alive ? 'Running' : 'Stopped',
            'Healthy sample age (s)': info.sample_age_s ?? 'No healthy pair of readings',
            'Filtered inlet / exhaust (°C)': `${roast.inlet_c ?? 'Unavailable'} / ${roast.exhaust_c ?? 'Unavailable'}`,
            'Raw inlet / exhaust (°C)': `${roast.raw_inlet_c ?? 'Unavailable'} / ${roast.raw_exhaust_c ?? 'Unavailable'}`,
            'Thermocouple recovery': roast.sensor_waiting ? 'Retrying; valid inlet controls PID, otherwise last duty holds' : 'Not waiting',
            'Inlet / exhaust reading age (s)': (roast.probe_age_s ?? []).map(age => age ?? 'No reading').join(' / '),
            'Cooling hold / minimum time remaining (s)': `${roast.cooling_hold_remaining_s ?? 0} / ${roast.cooling_min_remaining_s ?? 0}`,
            'Target inlet (°C)': roast.target_inlet_c,
            'Heater demand (%) / relay command': `${roast.heater_duty_percent} / ${roast.heater_on ? 'ON' : 'OFF'}`,
            'Fan command (%)': roast.fan_percent,
            'Estimated bean (°C)': roast.estimated_bean_c ?? 'Not calibrated / inactive',
            'Manual CSV': log.active ? `Recording · ${log.rows} rows` : 'Stopped',
        };
        const list = document.querySelector('#debug-readouts'); list.replaceChildren();
        for (const [label, value] of Object.entries(entries)) {
            const dt = document.createElement('dt'), dd = document.createElement('dd');
            dt.textContent = label; dd.textContent = value; list.append(dt, dd);
        }
        recording = log.active;
        document.querySelector('#debug-record').disabled = false;
        document.querySelector('#debug-record').textContent = recording ? 'Stop manual CSV' : 'Start manual CSV';
        document.querySelector('#debug-json').textContent = JSON.stringify({saved: info.saved, active: info.active, restart_pending: info.restart_pending, roast, recording: log}, null, 2);
        document.querySelector('#debug-connection').textContent = `Connected · updated ${new Date().toLocaleTimeString()}`;
    }
    async function refresh(fill = false) {
        if (polling) return;
        polling = true;
        try {
            const [info, roast, log] = await Promise.all([request('/api/roaster-settings'), request('/api/roast'), request('/api/recording')]);
            updateSettings(info, fill || revision === null);
            updateReadouts(info, roast, log);
        } catch (e) {
            showError(e.message);
            document.querySelector('#debug-connection').textContent = 'Disconnected — displayed values may be stale.';
            form.querySelectorAll('fieldset').forEach(group => group.disabled = true);
            document.querySelector('#debug-save').disabled = true;
            document.querySelector('#debug-sensors').disabled = true;
            document.querySelector('#debug-record').disabled = true;
        } finally { polling = false; }
    }
    form.addEventListener('input', () => { message.textContent = 'Unsaved changes.'; });
    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (saving) return;
        const settings = {};
        for (const input of form.querySelectorAll('input[name]')) settings[input.name] = input.type === 'checkbox' ? input.checked : input.valueAsNumber;
        saving = true;
        document.querySelector('#debug-save').disabled = true;
        try {
            const info = await request('/api/roaster-settings', {settings, revision});
            updateSettings(info, true);
            message.textContent = info.restart_pending.length ? 'Saved. Control settings applied; output setup changes need restart.' : 'Saved and applied to the idle controller.';
            showError();
        } catch (e) { showError(e.message); }
        finally { saving = false; await refresh(); }
    });
    document.querySelector('#debug-reload').addEventListener('click', () => { showError(); refresh(true); });
    document.querySelector('#debug-sensors').addEventListener('click', async () => {
        try { await request('/api/roaster-settings', {action: 'toggle_sensors'}); showError(); await refresh(); }
        catch (e) { showError(e.message); }
    });
    document.querySelector('#debug-record').addEventListener('click', async () => {
        try { await request('/api/recording', {action: recording ? 'stop' : 'start'}); showError(); await refresh(); }
        catch (e) { showError(e.message); }
    });
    document.querySelectorAll('[data-debug-command]').forEach(button => button.addEventListener('click', async () => {
        try { await request('/api/roast', {action: button.dataset.debugCommand}); showError(); await refresh(); }
        catch (e) { showError(e.message); }
    }));
    refresh(true); setInterval(() => refresh(), 2000);
})();
