%% import_roast_preset.m
% Reads a roast preset JSON file and exports a Simulink "From File" compatible .mat file.

jsonFile = 'preset-city-20g.json';
outMatFile = 'simulink_roast_preset.mat';

% 1. Read and decode JSON
rawText = fileread(jsonFile);
data = jsondecode(rawText);

% Display preset metadata for reference
fprintf('Preset Name : %s\n', data.name);
fprintf('Dose (g)    : %.2f\n', data.dose_g);
if isfield(data, 'metadata') && isfield(data.metadata, 'notes')
    fprintf('Notes       : %s\n', data.metadata.notes);
end

% 2. Extract time-series fields from 'points'
% jsondecode turns an array of objects with uniform fields into a struct array
points = data.points;

t = [points.time_s];        % Row 1: Time vector (1 x N)
inlet_c = [points.inlet_c]; % Signal 1: Inlet temperature in C (1 x N)
fan_pct = [points.fan_percent]; % Signal 2: Fan percentage (1 x N)

% Ensure row vectors and double precision
t = double(t(:)');
inlet_c = double(inlet_c(:)');
fan_pct = double(fan_pct(:)');

% 3. Build Simulink "From File" matrix: [time; signal1; signal2; ...]
simulinkData = [t; inlet_c; fan_pct]; %#ok<NASGU>

% Optional: keep metadata in the .mat file if needed for logging/scripts
presetMeta = rmfield(data, 'points'); %#ok<NASGU>

% 4. Save to .mat file
save(outMatFile, 'simulinkData', 'presetMeta');
save('Json_reader_data.mat', 'simulinkData');
fprintf('Saved %d time points to "%s" (variable: simulinkData).\n', numel(t), outMatFile);