(() => {
    const form = document.querySelector('#profile-form');
    if (!form) return;
    const points = document.querySelector('#profile-points');
    const canvas = document.querySelector('#profile-chart');
    const warning = document.querySelector('#vienna-warning');
    const inheritedWarning = !warning.hidden;
    const source = document.querySelector('#profile-source');
    const rows = () => [...points.querySelectorAll('.profile-point')];
    const timeLabel = seconds => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
    function updateSource() {
        if (!source) return;
        const useTemplate = document.querySelector('[name=base]:checked').value === 'template';
        source.disabled = !useTemplate;
        document.querySelector('#profile-source-picker').hidden = !useTemplate;
    }
    document.querySelectorAll('[name=base]').forEach(input => input.addEventListener('change', updateSource));
    updateSource();
    function draw() {
        warning.hidden = !inheritedWarning && document.querySelector('#roast-level').value !== 'vienna';
        const data = rows().map((row, index, all) => {
            row.querySelector('.point-number').textContent = index + 1;
            row.querySelector('.remove-point').disabled = index === 0 || all.length <= 2;
            const time = row.querySelector('[name=time_s]');
            time.readOnly = index === 0;
            const values = ['time_s', 'inlet_c', 'fan_percent'].map(name => row.querySelector(`[name=${name}]`).valueAsNumber);
            time.setCustomValidity(index && values[0] <= all[index - 1].querySelector('[name=time_s]').valueAsNumber ? 'Each time must be later than the previous point.' : '');
            return values;
        });
        const valid = data.length >= 2 && [...points.querySelectorAll('input')].every(input => input.validity.valid) && data.every(row => row.every(Number.isFinite));
        const width = canvas.clientWidth, height = 290, ratio = window.devicePixelRatio || 1;
        canvas.width = width * ratio; canvas.height = height * ratio;
        const ctx = canvas.getContext('2d'); ctx.scale(ratio, ratio);
        ctx.clearRect(0, 0, width, height);
        document.querySelector('#preview-status').textContent = valid ? 'Live preview · targets over elapsed time' : 'Enter valid points in increasing time order to preview the curve.';
        document.querySelector('#profile-duration').textContent = valid ? timeLabel(data.at(-1)[0]) : '';
        if (!valid || width < 100) return;
        const left = 39, right = width - 35, top = 22, bottom = height - 35;
        const duration = data.at(-1)[0];
        const maxTemp = Math.max(50, Math.ceil(Math.max(...data.map(p => p[1])) / 50) * 50);
        const x = t => left + t / duration * (right - left);
        const y = (v, max) => bottom - v / max * (bottom - top);
        ctx.font = '12px sans-serif';
        for (let i = 0; i <= 4; i++) {
            const yy = y(i, 4);
            ctx.strokeStyle = '#eae1d6'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(left, yy); ctx.lineTo(right, yy); ctx.stroke();
            ctx.fillStyle = '#824527'; ctx.textAlign = 'right'; ctx.fillText(String(maxTemp * i / 4), left - 7, yy + 4);
            ctx.fillStyle = '#347b74'; ctx.textAlign = 'left'; ctx.fillText(String(i * 25), right + 7, yy + 4);
            ctx.fillStyle = '#695b50'; ctx.textAlign = 'center'; ctx.fillText(timeLabel(Math.round(duration * i / 4)), x(duration * i / 4), bottom + 23);
        }
        ctx.save(); ctx.beginPath(); ctx.rect(left, top - 2, right - left, bottom - top + 4); ctx.clip();
        ctx.strokeStyle = '#347b74'; ctx.lineWidth = 2; ctx.setLineDash([5, 4]); ctx.beginPath();
        data.forEach((p, i) => { if (!i) ctx.moveTo(x(p[0]), y(p[2], 100)); else { ctx.lineTo(x(p[0]), y(data[i - 1][2], 100)); ctx.lineTo(x(p[0]), y(p[2], 100)); } }); ctx.stroke();
        ctx.setLineDash([]); ctx.strokeStyle = '#824527'; ctx.lineWidth = 3; ctx.beginPath();
        data.forEach((p, i) => i ? ctx.lineTo(x(p[0]), y(p[1], maxTemp)) : ctx.moveTo(x(p[0]), y(p[1], maxTemp))); ctx.stroke();
        data.forEach(p => { ctx.beginPath(); ctx.arc(x(p[0]), y(p[1], maxTemp), 3.5, 0, Math.PI * 2); ctx.fillStyle = '#824527'; ctx.fill(); });
        ctx.restore();
    }
    document.querySelector('#add-point').addEventListener('click', () => {
        const last = rows().at(-1);
        const time = last.querySelector('[name=time_s]').valueAsNumber;
        if (!Number.isFinite(time) || time >= 3599) { last.querySelector('[name=time_s]').reportValidity(); return; }
        const fragment = document.querySelector('#point-template').content.cloneNode(true);
        for (const name of ['inlet_c', 'fan_percent']) fragment.querySelector(`[name=${name}]`).value = last.querySelector(`[name=${name}]`).value;
        fragment.querySelector('[name=time_s]').value = Math.min(3599, time + 60);
        points.append(fragment); draw(); rows().at(-1).querySelector('input').focus();
    });
    points.addEventListener('click', event => {
        if (event.target.matches('.remove-point') && !event.target.disabled) { event.target.closest('.profile-point').remove(); draw(); }
    });
    form.addEventListener('input', draw);
    new ResizeObserver(draw).observe(canvas);
    draw();
})();
