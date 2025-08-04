# config.py - Sensor Pin Configuration
from typing import Dict, Any

# GPIO Pin Configuration for all sensors
SENSOR_PINS = {
    # DHT22 Temperature & Humidity Sensor
    "DHT22": {
        "data_pin": 4,
        "sensor_id": "DHT22-01",
        "asset_id": "TEMP-HUM-01",
        "zone_id": "Zone-1"
    },
    
    # MQ135 Air Quality Sensor
    "MQ135": {
        "digital_pin": 25,
        "analog_pin": 26,  # For ADC connection
        "sensor_id": "MQ135-01",
        "asset_id": "AIR-QUALITY-01",
        "zone_id": "Zone-2"
    },
    
    # GY-302 BH1750 Light Intensity (I2C)
    "BH1750": {
        "i2c_address": 0x23,
        "sda_pin": 2,  # GPIO 2 (SDA)
        "scl_pin": 3,  # GPIO 3 (SCL)
        "sensor_id": "BH1750-01",
        "asset_id": "LIGHT-INTENSITY-01",
        "zone_id": "Zone-3"
    },
    
    # Digital LDR Module
    "LDR": {
        "digital_pin": 21,
        "analog_pin": 27,  # For ADC connection if available
        "sensor_id": "LDR-01",
        "asset_id": "LIGHT-SENSOR-01",
        "zone_id": "Zone-4"
    },
    
    # PM2.5 GP2Y1010AU0F Dust Sensor
    "GP2Y1010AU0F": {
        "led_pin": 7,      # LED control pin
        "analog_pin": 0,   # ADC channel (MCP3008)
        "sensor_id": "DUST-01",
        "asset_id": "DUST-SENSOR-01",
        "zone_id": "Zone-5"
    },
    
    # Grove Piezo Vibration Sensor
    "PIEZO_VIBRATION": {
        "digital_pin": 18,
        "analog_pin": 1,   # ADC channel if analog reading needed
        "sensor_id": "VIBRATION-01",
        "asset_id": "VIBRATION-SENSOR-01",
        "zone_id": "Zone-6"
    },
    
    # HLK-LD2420 Radar Motion Sensor (UART)
    "HLK_LD2420": {
        "uart_port": "/dev/ttyAMA0",
        "baud_rate": 256000,
        "tx_pin": 14,      # GPIO 14 (UART TX)
        "rx_pin": 15,      # GPIO 15 (UART RX)
        "sensor_id": "RADAR-01",
        "asset_id": "MOTION-RADAR-01",
        "zone_id": "Zone-7"
    },
    
    # HC-SR04 Ultrasonic Sensor
    "HC_SR04": {
        "trigger_pin": 23,
        "echo_pin": 24,
        "sensor_id": "ULTRASONIC-01",
        "asset_id": "DIST-SENSOR-01",
        "zone_id": "Zone-8"
    }
}

# I2C Configuration
I2C_BUS = 1  # I2C bus number (usually 1 on Raspberry Pi)

# SPI Configuration for MCP3008 ADC (if using analog sensors)
SPI_CONFIG = {
    "bus": 0,
    "device": 0,
    "max_speed_hz": 1000000
}

# MCP3008 ADC Pin mapping (if using for analog readings)
MCP3008_CHANNELS = {
    "GP2Y1010AU0F": 0,  # Dust sensor
    "PIEZO_ANALOG": 1,  # Piezo vibration analog
    "MQ135_ANALOG": 2,  # MQ135 analog output
    "LDR_ANALOG": 3,    # LDR analog output
}

# Sensor update intervals (seconds)
UPDATE_INTERVALS = {
    "DHT22": 2.0,
    "MQ135": 1.0,
    "BH1750": 1.0,
    "LDR": 0.5,
    "GP2Y1010AU0F": 1.0,
    "PIEZO_VIBRATION": 0.1,
    "HLK_LD2420": 0.5,
    "HC_SR04": 0.5
}

# Failure thresholds
MAX_CONSECUTIVE_FAILURES = 5
CONNECTION_TIMEOUT = 5.0  # seconds

# API Configuration
API_CONFIG = {
    "host": "0.0.0.0",
    "port": 8000,
    "debug": True
}