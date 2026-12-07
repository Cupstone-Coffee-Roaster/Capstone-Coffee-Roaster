function RoastProfileGeneratorV3 % Wrap the script in a function so that all sub-fucnctions (callbacks) share a workspace
clc
close all

% Creating a function that can generate a roast profile by clicking points

% Create a UI window
fig = uifigure('Name', 'Roast Profile Maker', 'Position', [100, 100, 1050, 560]);

% Create a 1 row 2 column grid layout that can be used for resizing
gl = uigridlayout(fig, [2 2]);
gl.RowHeight = {35, '1x'}; % Create a designated top layer for controls
gl.ColumnWidth = {'1x', '1.4x'}; % Widths for the table and the graph (graph is slightly larger)

% Create the ccontrol bar
ctrlbar = uigridlayout(gl, [1, 9]);
ctrlbar.Layout.Row = 1;
ctrlbar.Layout.Column = [1, 2];
ctrlbar.Padding = [0, 0, 0, 0];
ctrlbar.ColumnSpacing = 6;
ctrlbar.ColumnWidth = {'fit', 155, 'fit', 100, 'fit', 65, '1x', 'fit', 'fit', 'fit'};

uilabel(ctrlbar, 'Text', 'Click to Place Mode:');
ddMode = uidropdown(ctrlbar, 'Items', {'Temp (Left Axis)', 'Fan Speed (%) (Right Axis)'}, 'Value', 'Temp (Left Axis)', 'ValueChangedFcn', @onModeChange); % Add a dropdown menu

uilabel(ctrlbar, 'Text', 'Interp. Mode:');
ddInterp = uidropdown(ctrlbar, 'Items', {'linear', 'spline', 'previous'}, 'Value', 'linear', 'ValueChangedFcn', @(~, ~) updatePlot()); % Provide some interpolation options

uilabel(ctrlbar, 'Text', 'Units:');
ddUnits = uidropdown(ctrlbar, 'Items', {'F', 'C'}, 'Value', 'F', 'ValueChangedFcn', @onUnitChange);

uilabel(ctrlbar, 'Text', ' '); % Just a spacer

Importbtn = uibutton(ctrlbar, 'Text', 'Import JSON', 'ButtonPushedFcn', @importJSON);
Exportbtn = uibutton(ctrlbar, 'Text', 'Export JSON', 'ButtonPushedFcn', @exportJSON);
Clearbtn = uibutton(ctrlbar, 'Text', 'Clear All', 'ButtonPushedFcn', @clearData); % Create a ui button that clears all data

currentUnit = 'F';
maxTempLimit = 500; % F, switches to C when units are changed
rawData = zeros(0, 3); % Initialize a raw data tracker which will allow interpolation to be changed

% Create initial data and a table
Data_init = NaN(1, 3);
uitab = uitable(gl, 'Data', Data_init, 'ColumnName', {'Time', 'Temp', 'Fan Speed %'}, 'ColumnEditable', [true, true, true], 'CellEditCallback', @onTableEdit);
uitab.Layout.Row = 2;
uitab.Layout.Column = 1;

% Create the ui axes for the graph
uiax = uiaxes(gl);
uiax.Layout.Row = 2;
uiax.Layout.Column = 2;
title(uiax, 'Roast Profile (Left Click: Add Point | Right Click: Delete Point)')
xlabel(uiax, 'Time')
xlim(uiax, [0, 15]);
grid(uiax, 'on')

yyaxis(uiax, 'left')
ylabel(uiax, 'Temp')
ylim(uiax, [0, maxTempLimit]);
uiax.YColor = 'r';
hold(uiax, 'on')
hLineTemp = plot(uiax, NaN, NaN, '-r', 'DisplayName', 'Temp'); % To be faster than re-plotting every time, add an empty plot line object
hPtsTemp = plot(uiax, NaN, NaN, 'rx', 'HandleVisibility', 'off');

yyaxis(uiax, 'right')
ylabel(uiax, 'Fan Speed (%)')
uiax.YColor = 'b';
ylim(uiax, [0, 100]); % Limit the speed of the fan axis to 100% and put the floor at 0%
hold(uiax, 'on')
hLineSpeed = plot(uiax, NaN, NaN, '-b', 'DisplayName', 'Fan Speed');
hPtsSpeed = plot(uiax, NaN, NaN, 'bo', 'HandleVisibility', 'off');

% Set initial axis to temperature axis
yyaxis(uiax, 'left');
legend(uiax, [hLineTemp, hLineSpeed], 'Location', 'best');

% Attach the click callbacks to the plot and axes objects
set([uiax, hLineTemp, hPtsTemp, hLineSpeed, hPtsSpeed], 'ButtonDownFcn', @onAxesClick);

% ----- UI Callback Functions -----
    function onUnitChange(src, ~)
        newUnit = src.Value;
        if strcmp(newUnit, currentUnit)
            return;
        end

        validT = ~isnan(rawData(:, 2));
        if strcmp(newUnit, 'C')
            rawData(validT, 2) = round((rawData(validT, 2) - 32) * 5/9, 1); % Convert to C
            maxTempLimit = 260;
        else
            rawData(validT, 2) = round((rawData(validT, 2) * 9/5) + 32, 1); % Convert from C to F
            maxTempLimit = 500;
        end

        currentUnit = newUnit;

        % Update all the labels, headers, and scaling
        uitab.ColumnName{2} = sprintf('Temp (%s)', currentUnit);
        yyaxis(uiax, 'left')
        ylabel(uiax, sprintf('Temp (%s)', currentUnit));
        ylim(uiax, [0, maxTempLimit]);

        % Restore the active axis to match dropdown
        onModeChange(ddMode, []);
        updatePlot();
    end

    function onTableEdit(~, event)
        % Manual edits get fed back into the rawData
        r = event.Indices(1);
        c = event.Indices(2);
        newVal = event.NewData;

        if r > size(rawData, 1)
            rawData(r, :) = [NaN, NaN, NaN];
        end
        rawData(r, c) = newVal;

        % Remove any completely blank rows from the table
        rawData = rawData(~all(isnan(rawData), 2), :);
        updatePlot();
    end

    function onModeChange(src, ~)
        if strcmp(src.Value, 'Temp (Left Axis)')
            yyaxis(uiax, 'left')
        else
            yyaxis(uiax, 'right')
        end
    end

    function onAxesClick(~, ~)
        if startsWith(ddMode.Value, 'Temp')
            yyaxis(uiax, 'left');
            isTempMode = true;
        else
            yyaxis(uiax, 'right');
            isTempMode = false;
        end

        pt = uiax.CurrentPoint; % Read current point
        tClick = pt(1, 1); % Round time to two decimal points
        yClick = pt(1, 2); % Round value to 1 decimal point

        % Set up right clicks an an alternate control option
        if strcmp(fig.SelectionType, 'alt')
            deleteNearestPoint(tClick, yClick, isTempMode);
            return
        end

        % Set up the left click mode
        tClick = round(tClick, 2);
        yClick = round(yClick, 1);

        existingRow = find(abs(rawData(:, 1) - tClick) < 10^-4, 1); % Check to see if a row already exists with this time (tolerance = 10^-4)

        if ~isempty(existingRow)
            targetRow = existingRow;
        else
            targetRow = size(rawData, 1) + 1;
            rawData(targetRow, :) = [tClick, NaN, NaN];
        end

        if isTempMode
            rawData(targetRow, 2) = min(max(yClick, 0), maxTempLimit);
        else
            rawData(targetRow, 3) = min(max(yClick, 0), 100);
        end

        updatePlot()
    end

    function deleteNearestPoint(tClick, yClick, isTempMode)
        if isempty(rawData)
            return
        end

        col = 2;
        yRange = maxTempLimit;
        if ~isTempMode
            col = 3;
            yRange = 100;
        end

        validIdx = find(~isnan(rawData(:, 1)) & ~isnan(rawData(:, col)));
        if isempty(validIdx)
            return
        end

        % Normalize the x and y distances wrt to the axis span so visual
        % closeness is accurate
        xSpan = diff(uiax.XLim);
        dx = (rawData(validIdx, 1) - tClick)/xSpan;
        dy = (rawData(validIdx, col) - yClick)/yRange;
        dists = hypot(dx, dy); % Find the distance of dx and dy (hypotenuse)

        [minDist, minPos] = min(dists);

        % Delte the point if the click was within 5% distance from a point
        % on the plot area
        if minDist < 0.05
            rowToClear = validIdx(minPos);
            rawData(rowToClear, col) = NaN;
            % Remove row entirely if temp and fan speed are both now NaN
            rawData = rawData(~(isnan(rawData(:, 2)) & isnan(rawData(:, 3))), :);
            updatePlot()
        end
    end


    function updatePlot()

        nonemptyrows = ~all(isnan(rawData), 2);
        rawData = rawData(nonemptyrows, :);

        % Sort rows by time
        [~, sortidx] = sort(rawData(:, 1), 'ascend', 'MissingPlacement', 'last');
        rawData = rawData(sortidx, :);

        % Extract valid points for temperature and fan speed

        validTemp = ~isnan(rawData(:, 1)) & ~isnan(rawData(:, 2));
        tTemp = rawData(validTemp, 1);
        yTemp = rawData(validTemp, 2);

        validSpeed = ~isnan(rawData(:, 1)) & ~isnan(rawData(:, 3));

        tSpeed = rawData(validSpeed, 1);
        ySpeed = rawData(validSpeed, 3);

        % Update the data markers on the plot
        hPtsTemp.XData = tTemp;
        hPtsTemp.YData = yTemp;

        hPtsSpeed.XData = tSpeed;
        hPtsSpeed.YData = ySpeed;

        % Update interpolated lines
        method = ddInterp.Value;

        [xLineT, yLineT] = computeInterp(tTemp, yTemp, method);
        hLineTemp.XData = xLineT;
        hLineTemp.YData = yLineT;

        [xLineS, yLineS] = computeInterp(tSpeed, ySpeed, method);
        hLineSpeed.XData = xLineS;
        hLineSpeed.YData = yLineS;

        % Build a display table and autofill missing values using the
        % selected interpolation method
        displayData = buildInterpolatedTable();
        displayData(end + 1, :) = [NaN, NaN, NaN];
        uitab.Data = displayData;

        % Expand the X-axis automatically if the user enters or clicks beyond
        % the current limit

        maxT = max([tTemp; tSpeed; 15]); % 15 is the default limit
        if maxT > uiax.XLim(2)
            xlim(uiax, [0, ceil(maxT)]);
        end
    end

    function [xq, yq] = computeInterp(x, y, method)

        % Removal of duplicated time stamps
        [xUnique, uniqueidx] = unique(x, 'last');
        yUnique = y(uniqueidx);

        if numel(xUnique) < 2
            xq = xUnique;
            yq = yUnique;
            return % Break out of the function here if this is true
        end

        % Generate 150 points to smooth out curves
        xq = linspace(min(xUnique), max(xUnique), 150);
        yq = interp1(xUnique, yUnique, xq, method);
    end

    function displayData = buildInterpolatedTable()
        displayData = rawData;
        if isempty(displayData)
            return
        end
        
        allTimes = displayData(:, 1);
        method = ddInterp.Value;

        validTemp = ~isnan(rawData(:, 1)) & ~isnan(rawData(:, 2));
        [tUnique, indexT] = unique(rawData(validTemp, 1), 'last');
        yTempVals = rawData(validTemp, 2);
        if numel(tUnique) >= 2
            missingT = isnan(displayData(:, 2)) & ~isnan(allTimes);
            interpTemp = interp1(tUnique, yTempVals(indexT), allTimes(missingT), method, 'extrap');
            displayData(missingT, 2) = round(min(max(interpTemp, 0), maxTempLimit), 1);
        end

        validSpeed = ~isnan(rawData(:, 1)) & ~isnan(rawData(:, 3));
        [sUnique, indexS] = unique(rawData(validSpeed, 1), 'last');
        ySpeedVals = rawData(validSpeed, 3);
        if numel(sUnique) >= 2
            missingS = isnan(displayData(:, 3)) & ~isnan(allTimes);
            interpSpeed = interp1(sUnique, ySpeedVals(indexS), allTimes(missingS), method, 'extrap');
            displayData(missingS, 3) = round(min(max(interpSpeed, 0), 100), 1);
        end
    end

    function importJSON(~,~)
        [file, path] = uigetfile('*.json', 'Select a Roast Profile JSON File');
        if isequal(file, 0) || isequal(path, 0)
            return
        end

        try
            rawText = fileread(fullfile(path, file));
            loadedData = jsondecode(rawText);

            % Ensure that the imported JSON has a points array
            if ~isfield(loadedData, 'points') || isempty(loadedData.points)
                uialert(fig, 'The selected JSON file does not contain valid roast profile points', 'Invalid File', 'Icon', 'error');
                return
            end

            pts = loadedData.points;
            numPts = numel(pts);
            newRaw = NaN(numPts, 3);

            % Check whether JSON uses the new schema (time_s / inlet_c) or legacy schema
            isNewSchema = isfield(pts, 'time_s') || isfield(pts, 'inlet_c');

            if isNewSchema
                % New schema stores temperatures in Celsius; switch UI to C
                currentUnit = 'C';
                ddUnits.Value = 'C';
                maxTempLimit = 260;
                uitab.ColumnName{2} = 'Temp (C)';
                yyaxis(uiax, 'left');
                ylabel(uiax, 'Temp (C)');
                ylim(uiax, [0, maxTempLimit]);
            elseif isfield(loadedData, 'units') && ismember(loadedData.units, {'F', 'C'})
                currentUnit = loadedData.units;
                ddUnits.Value = currentUnit;
                if strcmp(currentUnit, 'C')
                    maxTempLimit = 260;
                else
                    maxTempLimit = 500;
                end
                uitab.ColumnName{2} = sprintf('Temp (%s)', currentUnit);
                yyaxis(uiax, 'left');
                ylabel(uiax, sprintf('Temp (%s)', currentUnit));
                ylim(uiax, [0, maxTempLimit]);
            end

            % Restore interpolation mode if present in JSON import and valid
            if isfield(loadedData, 'interpolation') && ismember(loadedData.interpolation, ddInterp.Items)
                ddInterp.Value = loadedData.interpolation;
            end

            % Extract points into rawData (supports both new and legacy schemas)
            for k = 1:numPts
                if isfield(pts(k), 'time_s') && ~isempty(pts(k).time_s)
                    newRaw(k, 1) = round(pts(k).time_s / 60, 2); % Convert seconds back to minutes
                elseif isfield(pts(k), 'time') && ~isempty(pts(k).time)
                    newRaw(k, 1) = pts(k).time;
                end

                if isfield(pts(k), 'inlet_c') && ~isempty(pts(k).inlet_c)
                    newRaw(k, 2) = pts(k).inlet_c;
                elseif isfield(pts(k), 'temperature') && ~isempty(pts(k).temperature)
                    newRaw(k, 2) = pts(k).temperature;
                end

                if isfield(pts(k), 'fan_percent') && ~isempty(pts(k).fan_percent)
                    newRaw(k, 3) = pts(k).fan_percent;
                elseif isfield(pts(k), 'fan_speed_percent') && ~isempty(pts(k).fan_speed_percent)
                    newRaw(k, 3) = pts(k).fan_speed_percent;
                end
            end

            rawData = newRaw;

            % Reset X-axis to [0, 15] before updatePlot auto-expands if needed
            xlim(uiax, [0, 15]);
            onModeChange(ddMode, []);
            updatePlot();

            uialert(fig, sprintf('Loaded %d points from %s', numPts, file), 'Import Successful', 'Icon', 'success');

        catch ME
            uialert(fig, sprintf('Failed to read JSON file:\n%s', ME.message), 'Import Error', 'Icon', 'error');
        end
    end

    function exportJSON(~,~)
        exportRows = buildInterpolatedTable();
        if isempty(exportRows)
            uialert(fig, 'Add at least one point to export.', 'Nothing to export!')
            return
        end

        [file, path] = uiputfile('roast_profile.json', 'Save Roast Profile as JSON');
        if isequal(file, 0) || isequal(path, 0)
            return
        end

        % Convert time from minutes to seconds
        timeSeconds = round(exportRows(:, 1) * 60);

        % Ensure inlet_c is in Celsius regardless of current display units
        if strcmp(currentUnit, 'F')
            inletCelsius = round((exportRows(:, 2) - 32) * 5/9, 1);
        else
            inletCelsius = round(exportRows(:, 2), 1);
        end

        fanPercent = round(exportRows(:, 3), 1);

        % Build the points array of structs
        pointsStruct = struct('time_s', num2cell(timeSeconds), 'inlet_c', num2cell(inletCelsius),'fan_percent', num2cell(fanPercent));

        % Build the top-level profile structure matching the requested schema
        profileStruct = struct();
        profileStruct.name = sprintf('City %s 40 g', char(183));
        profileStruct.dose_g = 40;
        profileStruct.points = pointsStruct;

        % Build the metadata block
        metaStruct = struct();
        metaStruct.category = 'generic';
        metaStruct.roast_level = 'city';
        metaStruct.bean = '';
        metaStruct.notes = 'Light roast target, around the completion of first crack.';
        metaStruct.warnings = [];     
        metaStruct.generic = true;
        metaStruct.source_id = [];

        profileStruct.metadata = metaStruct;

        jsontext = jsonencode(profileStruct, 'PrettyPrint', true);
        jsontext = strrep(jsontext, '"warnings": null', '"warnings": []');
        fid = fopen(fullfile(path, file), 'w', 'n', 'UTF-8');
        fprintf(fid, '%s', jsontext);
        fclose(fid);

        uialert(fig, sprintf('Saved %d points to %s', size(exportRows, 1), file), 'Export Successful', 'Icon', 'success');
    end

    function clearData(~, ~)
        rawData = zeros(0, 3);
        uitab.Data = NaN(1, 3);
        xlim(uiax, [0, 15]); % Reset axes
        updatePlot();
    end
end