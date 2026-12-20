import time
from thorcam_api import ThorCam

print("Opening camera...")

with ThorCam(poll_timeout_ms=10000) as cam:

    print("Camera information:")
    print(cam.info())

    print("\nTesting RAW acquisition...")
    start = time.time()

    raw = cam.capture(timeout_s=10)

    print("RAW successful")
    print("Shape:", raw.shape)
    print("Dtype:", raw.dtype)
    print("Time:", time.time() - start)

    print("\nWaiting 2 seconds...")
    time.sleep(2)

    print("\nTesting RGB acquisition...")
    start = time.time()

    rgb = cam.capture_rgb(timeout_s=10)

    print("RGB successful")
    print("Shape:", rgb.shape)
    print("Dtype:", rgb.dtype)
    print("Time:", time.time() - start)

print("\nTest completed.")