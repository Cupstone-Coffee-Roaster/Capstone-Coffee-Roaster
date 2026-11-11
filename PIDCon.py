# Creating a custom PID controller class
import time
class PIDCon:
    def __init__(controller, kp, ki, kd, refpt=0.00, out_lim=(None, None)):
        controller.kp = kp
        controller.ki = ki
        controller.kd = kd
        controller.refpt = refpt
        controller.out_lim = out_lim

        controller.integral = 0.00
        controller.prev_err = 0.00
        controller.prev_time = None

    def update(controller, curr_val):
        # Calculate PID output based on current process varaibles
        now = time.time()
        if controller.prev_time is None:
            controller.prev_time = now
            return 0.0
        dt = now - controller.prev_time
        if dt <= 0:
            return 0.0 # This is in here to prevent division by 0

        # Calculate the error signal
        error = controller.refpt - curr_val

        # Calculate proportional term
        p_val = controller.kp * error

        # Calculate integral term
        controller.integral += error * dt # This is to included a limit on windup
        i_val = controller.ki * controller.integral

        # Calculate derivative term
        derivative = (error - controller.prev_err)/dt
        d_val = controller.kd * derivative

        # Calculate the total output
        output = p_val + i_val + d_val

        # Limit the output if output limits are defined
        min_limit, max_limit = controller.out_lim
        if max_limit is not None and output > max_limit:
            output = max_limit
            # Constrain the integral term to prevent runaway windup
            controller.integral -= error * dt
        elif min_limit is not None and output < min_limit:
            output = min_limit
            # Constrain the integral term
            controller.integral -= error * dt

        # Save the state for the next iteration
        controller.prev_err = error
        controller.prev_time = now

        return output