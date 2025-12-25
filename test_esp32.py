import serial
import time

try:
    ser = serial.Serial('/dev/ttyUSB0', 115200, timeout=1)
    print("Connected to ESP32!")
    time.sleep(2)
    
    for i in range(10):  # Read 10 samples
        if ser.in_waiting > 0:
            data = ser.readline().decode().strip()
            print(f"Raw sensor data: {data}")
        time.sleep(1)
        
except Exception as e:
    print(f"Error: {e}")
finally:
    if 'ser' in locals():
        ser.close()
