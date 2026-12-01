(() => {
    const panel = document.querySelector('#roast-panel');
    if (!panel) return;
    let busy = false, connectionError = '';
    const error = document.querySelector('#roast-error');
    function formatTemp(value) {
    return Number.isFinite(value) ? value.toFixed(1) : 'Unavailable';
    }
    function render(data) {
        panel.dataset.state = data.state;
        document.querySelector('#roast-state').textContent = data.state.toUpperCase();
        document.querySelector('#roast-message').textContent = data.message;
        const list = document.querySelector('#roast-values');
        list.replaceChildren();
        for (const [label, value] of Object.entries({
            'Outputs': data.hardware_ready ? 'Enabled' : 'Disabled for commissioning',
            Profile: data.profile_name, 'Stage': `${data.stage || 0}/${data.stages || 0}`,
            'Elapsed / profile (s)': `${data.elapsed_s || 0} / ${data.duration_s || 0}`,
            'Target inlet (°C)': formatTemp(data.target_inlet_c), 'Inlet (°C)': formatTemp(data.inlet_c),
            'Exhaust (°C)': formatTemp(data.exhaust_c), 'Estimated bean (°C, calibrated only)': formatTemp(data.estimated_bean_c),
            'Heater demand (%)': data.heater_duty_percent, 'Heater relay': data.heater_on ? 'ON' : 'OFF',
            'Fan command (%)': data.fan_percent, 'First crack markers (s)': (data.first_crack_s || []).join(', ') || 'None',
            'End time offset (s)': data.time_offset_s
        })) {
            const dt = document.createElement('dt'), dd = document.createElement('dd');
            dt.textContent = label; dd.textContent = value ?? 'Unavailable'; list.append(dt, dd);
        }
        const active = ['roasting', 'cooling', 'fault', 'estop'].includes(data.state);
        document.querySelector('#roast-select').disabled = active;
        panel.querySelector('[data-roast=start]').disabled = active || !data.hardware_ready || !data.profile_id;
        panel.querySelector('[data-roast=first_crack]').disabled = data.state !== 'roasting';
        panel.querySelector('[data-roast=stop]').disabled = !['roasting', 'cooling', 'fault'].includes(data.state);
        const estop = document.querySelector('#roast-estop');
        estop.textContent = data.state === 'estop' ? 'Reset E-Stop' : 'E-STOP';
        estop.dataset.roast = data.state === 'estop' ? 'reset' : 'estop';
    }
    async function request(data) {
        const response = await fetch('/api/roast', data ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)} : {cache: 'no-store'});
        const status = await response.json();
        if (!response.ok) throw new Error(status.error || status.message || 'Roast control unavailable.');
        render(status);
    }
    panel.querySelectorAll('[data-roast]').forEach(button => button.addEventListener('click', async () => {
        try { await request({action: button.dataset.roast}); error.textContent = ''; }
        catch (e) { error.textContent = e.message; }
    }));
    document.querySelector('#roast-select').addEventListener('click', async () => {
        try { await request({action: 'select', profile_id: document.querySelector('#roast-profile').value}); error.textContent = ''; }
        catch (e) { error.textContent = e.message; }
    });
    async function poll() {
        if (busy) return;
        busy = true;
        try {
            await request();
            if (error.textContent === connectionError) error.textContent = '';
            connectionError = '';
        }
        catch (e) {
            panel.dataset.state = 'disconnected';
            document.querySelector('#roast-state').textContent = 'DISCONNECTED';
            connectionError = `${e.message} Check the device display. Readouts may be stale.`;
            error.textContent = connectionError;
        }
        finally { busy = false; }
    }
    poll(); setInterval(poll, 1000);
})();
