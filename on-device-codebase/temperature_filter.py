# Smooth one temperature channel without mixing the two probes.


class TemperatureFilter:
    def __init__(self):
        self.reset()

    def reset(self):
        self.value = None
        self.variance = 0.0

    def update(self, measured, dt, process_variance, measurement_variance):
        # Start at the first real reading rather than warming up from zero.
        if self.value is None:
            self.value = measured
            self.variance = measurement_variance
            return self.value
        predicted_variance = self.variance + process_variance * dt
        gain = predicted_variance / (predicted_variance + measurement_variance)
        self.value += gain * (measured - self.value)
        self.variance = (1 - gain) * predicted_variance
        return self.value
