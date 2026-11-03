% Creating a function that can generate a roast profile by clicking points

clear all
clc
close all

% Set some user options
user_choice = questdlg('Please select an option', 'Roast Profile Tool', 'Build New Profile', 'Import Profile', 'Cancel', 'Build New Profile');

if isempty(user_choice) || strcmp(user_choice, 'Cancel')
    disp('Operation Cancelled')
    return
end

if strcmp(user_choice, 'Build New Profile')
    build = true;
else
    build = false;
end


export_roast = true % Logical value to determine if the roast is exported or not

%% Launch the builder window

if build == true
    % Create a new figure and set up the grid
    figure();
    axis([0 15 0 500])
    grid on
    hold on
    title('Left Click to Place Points, Press Enter to Finish')
    xlabel('Time (min)')
    ylabel('Temp (F)')

    time = [];
    temp = [];
    h_points = plot(NaN, NaN, 'kx', 'MarkerSize', 6); % For clicked points
    h_spline = plot(NaN, NaN, 'r-', 'LineWidth', 1);

    % Loop for live drawing of the spline
    while true
        [x, y] = ginput(1); % Read a single click form user

        if isempty(x)
            break;
        end

        time = [time; x];
        temp = [temp; y];

        % Update visual marker positions
        set(h_points, 'XData', time, 'YData', temp);
        
        % Spline curve should update only if there are 2 or more points
        if length(time) > 1
            curve = 1:length(time);
            curve_interp = linspace(1, length(time), 100);
            time_interp = interp1(curve, time, curve_interp, 'spline');
            temp_interp = interp1(curve, temp, curve_interp, 'spline');

            set(h_spline, 'XData', time_interp, 'YData', temp_interp);
        end
    end
    hold off

    % Create a table of the times and temperatures to export the roast profile

    if export_roast == true && length(time) > 1
        c = 1:length(time);
        c_interp = linspace(1, length(time), 100);
        time_interp = interp1(c, time, c_interp, 'spline');
        temp_interp = interp1(c, temp, c_interp, 'spline');

        roast_data = [transpose(time_interp), transpose(temp_interp)];

        [filename, pathname] = uiputfile('.txt', 'Save your roast profile');
        

        if ischar(filename)
            full_path = fullfile(pathname, filename);
            writematrix(roast_data, full_path)

        else
            disp('Save cancelled');
        end
    elseif length(time) <= 1
        disp('Requires at least 2 points to save profile');
    end

else

    % Prompt user to select an existing roast profile
    try
        [file_to_read, path_to_read] = uigetfile('*.txt', "MultiSelect","off");
    catch
        error('Could not read file')
    end
    full_data_path = fullfile(path_to_read, file_to_read);

    try
        data = readmatrix(full_data_path);
    catch
        error('Could not read file. Please check the format');
    end

    % Create a new figure and set up the grid
    figure();
    axis([0 15 0 500])
    grid on
    hold on
    title(file_to_read)
    xlabel('Time (min)')
    ylabel('Temp (F)')

    plot(data(:, 1), data(:,2), '-b')
    hold off
end