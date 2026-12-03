import pynvml

try:
    pynvml.nvmlInit()

    gpu_count = pynvml.nvmlDeviceGetCount()
    print("Number of NVIDIA GPUs:", gpu_count)

    for i in range(gpu_count):
        handle = pynvml.nvmlDeviceGetHandleByIndex(i)

        name = pynvml.nvmlDeviceGetName(handle)
        utilization = pynvml.nvmlDeviceGetUtilizationRates(handle)
        temperature = pynvml.nvmlDeviceGetTemperature(
            handle, pynvml.NVML_TEMPERATURE_GPU
        )
        memory = pynvml.nvmlDeviceGetMemoryInfo(handle)

        print("\nGPU Name:", name)
        print("GPU Usage:", utilization.gpu, "%")
        print("GPU Memory Usage:", round(memory.used / 1024**2), "MB")
        print("GPU Memory Total:", round(memory.total / 1024**2), "MB")
        print("GPU Temperature:", temperature, "°C")

    pynvml.nvmlShutdown()

except pynvml.NVMLError as error:
    print("NVIDIA GPU Error:", error)