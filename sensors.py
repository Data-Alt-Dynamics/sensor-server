# sensors.py - Sensor Reading Classes
import time
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Union
from dataclasses import dataclass
import asyncio
import struct

try:
    import RPi.GPIO as GPIO
except ImportError:
    print("RPi.GPIO not available - running in simulation mode")
    GPIO = None

try:
    import Adafruit_DHT
except ImportError:
    print("Adafruit_DHT library not available")
    Adafruit_DHT = None

try:
    import smbus2
except ImportError:
    print("smbus2 library not available")
    smbus2 = None

try:
    import spidev
except ImportError:
    print("SpiDev not available")
    spidev = None

try:
    import serial
except ImportError:
    print("PySerial not available")
    serial = None

try:
    import numpy as np
except ImportError:
    print("NumPy not available")
    np = None

from config import SENSOR_PINS, MAX_CONSECUTIVE_FAILURES, SPI_CONFIG, MCP3008_CHANNELS

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@dataclass
class SensorReading:
    sensor_type: str
    sensor_id: str
    asset_id: str
    zone_id: str
    timestamp: Optional[str]
    status: str
    consecutive_failures: int
    diagnostic_info: Dict[str, Any]
    message: Optional[str] = None

class BaseSensor:
    def __init__(self, sensor_type: str, config: Dict[str, Any]):
        self.sensor_type = sensor_type
        self.config = config
        self.consecutive_failures = 0
        self.connection_failures = 0
        self.start_time = time.time()
        self.last_successful_read = None
        self.is_connected = False
        
    def get_uptime_minutes(self) -> float:
        return (time.time() - self.start_time) / 60.0
    
    def get_diagnostic_info(self) -> Dict[str, Any]:
        return {
            "consecutive_failures": self.consecutive_failures,
            "connection_failures": self.connection_failures,
            "uptime_minutes": self.get_uptime_minutes()
        }
    
    def create_inactive_response(self, message: str = None) -> Dict[str, Any]:
        if message is None:
            message = f"No data - {self.consecutive_failures} consecutive failures"
        
        return {
            "sensor_type": self.sensor_type.lower(),
            "sensor_id": self.config["sensor_id"],
            "assetId": self.config["asset_id"],
            "zone_id": self.config["zone_id"],
            "timestamp": None,
            "status": "inactive",
            "consecutive_failures": self.consecutive_failures,
            "message": message,
            "diagnostic_info": self.get_diagnostic_info()
        }
    
    async def read(self) -> Dict[str, Any]:
        try:
            data = await self._read_sensor()
            if data is not None:
                self.consecutive_failures = 0
                self.last_successful_read = time.time()
                self.is_connected = True
                return self._format_response(data)
            else:
                self.consecutive_failures += 1
                if self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    self.is_connected = False
                return self.create_inactive_response()
        except Exception as e:
            logger.error(f"Error reading {self.sensor_type}: {e}")
            self.consecutive_failures += 1
            self.connection_failures += 1
            if self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                self.is_connected = False
            return self.create_inactive_response(f"Connection error: {str(e)}")
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        # To be implemented by subclasses
        raise NotImplementedError
    
    def _format_response(self, data: Dict[str, Any]) -> Dict[str, Any]:
        base_response = {
            "sensor_type": self.sensor_type.lower(),
            "sensor_id": self.config["sensor_id"],
            "assetId": self.config["asset_id"],
            "zone_id": self.config["zone_id"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "active",
            "consecutive_failures": self.consecutive_failures,
            "diagnostic_info": self.get_diagnostic_info()
        }
        base_response.update(data)
        return base_response

class DHT22Sensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("temperature_humidity", config)
        self.data_pin = config['data_pin']
        
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not Adafruit_DHT:
            return {
                "temperature_celsius": 22.5,  # Simulated data
                "humidity_percent": 45.0,
                "pin": self.data_pin,
                "simulated": True
            }
        
        try:
            humidity, temperature = Adafruit_DHT.read_retry(Adafruit_DHT.DHT22, self.data_pin)
            
            if temperature is not None and humidity is not None:
                return {
                    "temperature_celsius": round(temperature, 2),
                    "humidity_percent": round(humidity, 2),
                    "pin": self.data_pin,
                    "simulated": False
                }
        except Exception as e:
            logger.debug(f"DHT22 read error: {e}")
        
        return None

class MQ135Sensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("air_quality", config)
        self.digital_pin = config["digital_pin"]
        self.analog_pin = config.get("analog_pin")
        
        if GPIO:
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.digital_pin, GPIO.IN)
        
        self.warm_up_time = 20  # seconds
        self.start_time = time.time()
        
        # Initialize SPI for analog reading if available
        self.spi = None
        if spidev:
            try:
                self.spi = spidev.SpiDev()
                self.spi.open(SPI_CONFIG["bus"], SPI_CONFIG["device"])
                self.spi.max_speed_hz = SPI_CONFIG["max_speed_hz"]
            except Exception as e:
                logger.warning(f"Could not initialize SPI for MQ135: {e}")
    
    def read_adc_channel(self, channel):
        """Read analog value from MCP3008 ADC"""
        if not self.spi:
            return None
        
        try:
            # MCP3008 communication protocol
            adc = self.spi.xfer2([1, (8 + channel) << 4, 0])
            data = ((adc[1] & 3) << 8) + adc[2]
            return data
        except Exception as e:
            logger.error(f"ADC read error: {e}")
            return None
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        try:
            # Digital reading
            digital_value = 1  # Default for simulation
            if GPIO:
                digital_value = GPIO.input(self.digital_pin)
            
            # Analog reading via ADC
            analog_raw = None
            ppm_estimate = None
            
            if self.spi and "MQ135_ANALOG" in MCP3008_CHANNELS:
                analog_raw = self.read_adc_channel(MCP3008_CHANNELS["MQ135_ANALOG"])
                if analog_raw is not None:
                    # Convert to voltage (assuming 3.3V reference)
                    voltage = (analog_raw * 3.3) / 1024
                    # Simple PPM estimation (this is sensor-specific and needs calibration)
                    ppm_estimate = max(0, (voltage - 0.1) * 1000)  # Rough estimation
            
            warmed_up = (time.time() - self.start_time) > self.warm_up_time
            
            result = {
                "gas_detected": digital_value == 0,  # LOW means gas detected
                "digital_value": digital_value,
                "sensor_warmed_up": warmed_up,
                "pins": {
                    "digital": self.digital_pin,
                    "analog": self.analog_pin
                }
            }
            
            if analog_raw is not None:
                result.update({
                    "analog_raw": analog_raw,
                    "voltage": round((analog_raw * 3.3) / 1024, 2),
                    "ppm_estimate": round(ppm_estimate, 2) if ppm_estimate else None
                })
            else:
                result["note"] = "For PPM readings, connect to ADC (MCP3008)"
            
            return result
            
        except Exception as e:
            logger.error(f"MQ135 read error: {e}")
            return None

class BH1750Sensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("light_intensity", config)
        self.i2c_address = config["i2c_address"]
        self.bus = None
        
        if smbus2:
            try:
                self.bus = smbus2.SMBus(1)  # I2C bus 1
            except Exception as e:
                logger.error(f"Failed to initialize I2C for BH1750: {e}")
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not self.bus:
            # Return simulated data if I2C not available
            return {
                "light_intensity_lux": 150.5,
                "i2c_address": hex(self.i2c_address),
                "light_level": "Normal",
                "simulated": True
            }
        
        try:
            # BH1750 command to start measurement (One Time H-Resolution Mode)
            self.bus.write_byte(self.i2c_address, 0x20)
            time.sleep(0.2)  # Wait for measurement
            
            # Read 2 bytes of data
            data = self.bus.read_i2c_block_data(self.i2c_address, 0x00, 2)
            
            # Convert to lux
            lux = (data[0] << 8 | data[1]) / 1.2
            
            return {
                "light_intensity_lux": round(lux, 2),
                "i2c_address": hex(self.i2c_address),
                "light_level": self._categorize_light_level(lux),
                "simulated": False
            }
        except Exception as e:
            logger.error(f"BH1750 read error: {e}")
            return None
    
    def _categorize_light_level(self, lux: float) -> str:
        if lux < 1:
            return "Very Dark"
        elif lux < 10:
            return "Dark"
        elif lux < 100:
            return "Dim"
        elif lux < 1000:
            return "Normal"
        elif lux < 10000:
            return "Bright"
        else:
            return "Very Bright"

class LDRSensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("light_sensor", config)
        self.digital_pin = config["digital_pin"]
        self.analog_pin = config.get("analog_pin")
        
        if GPIO:
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.digital_pin, GPIO.IN)
        
        # Initialize SPI for analog reading if available
        self.spi = None
        if spidev:
            try:
                self.spi = spidev.SpiDev()
                self.spi.open(SPI_CONFIG["bus"], SPI_CONFIG["device"])
                self.spi.max_speed_hz = SPI_CONFIG["max_speed_hz"]
            except Exception as e:
                logger.warning(f"Could not initialize SPI for LDR: {e}")
    
    def read_adc_channel(self, channel):
        """Read analog value from MCP3008 ADC"""
        if not self.spi:
            return None
        
        try:
            adc = self.spi.xfer2([1, (8 + channel) << 4, 0])
            data = ((adc[1] & 3) << 8) + adc[2]
            return data
        except Exception as e:
            logger.error(f"ADC read error: {e}")
            return None
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        try:
            # Digital reading
            digital_value = 1  # Default for simulation
            if GPIO:
                digital_value = GPIO.input(self.digital_pin)
            
            result = {
                "light_detected": digital_value == 1,
                "light_level": "Bright" if digital_value == 1 else "Dark",
                "digital_value": digital_value,
                "pin": self.digital_pin
            }
            
            # Analog reading via ADC
            if self.spi and "LDR_ANALOG" in MCP3008_CHANNELS:
                analog_raw = self.read_adc_channel(MCP3008_CHANNELS["LDR_ANALOG"])
                if analog_raw is not None:
                    # Convert to percentage (0-100%)
                    light_percentage = (analog_raw / 1024) * 100
                    result.update({
                        "analog_raw": analog_raw,
                        "light_percentage": round(light_percentage, 2),
                        "analog_available": True
                    })
                else:
                    result["analog_available"] = False
            else:
                result["note"] = "For analog readings, connect LDR to ADC (MCP3008)"
            
            return result
            
        except Exception as e:
            logger.error(f"LDR read error: {e}")
            return None

class DustSensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("dust_sensor", config)
        self.led_pin = config["led_pin"]
        self.analog_pin = config.get("analog_pin", 0)
        
        if GPIO:
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.led_pin, GPIO.OUT)
        
        # Initialize SPI for analog reading
        self.spi = None
        if spidev:
            try:
                self.spi = spidev.SpiDev()
                self.spi.open(SPI_CONFIG["bus"], SPI_CONFIG["device"])
                self.spi.max_speed_hz = SPI_CONFIG["max_speed_hz"]
            except Exception as e:
                logger.warning(f"Could not initialize SPI for dust sensor: {e}")
    
    def read_adc_channel(self, channel):
        """Read analog value from MCP3008 ADC"""
        if not self.spi:
            return None
        
        try:
            adc = self.spi.xfer2([1, (8 + channel) << 4, 0])
            data = ((adc[1] & 3) << 8) + adc[2]
            return data
        except Exception as e:
            logger.error(f"ADC read error: {e}")
            return None
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not self.spi:
            return {
                "dust_density_mg_m3": 25.3,  # Simulated reading
                "voltage": 0.7,
                "led_pin": self.led_pin,
                "analog_pin": self.analog_pin,
                "air_quality": "Moderate",
                "simulated": True
            }
        
        try:
            # Turn on LED
            if GPIO:
                GPIO.output(self.led_pin, GPIO.HIGH)
            
            time.sleep(0.00028)  # 0.28ms delay
            
            # Read analog value
            analog_value = self.read_adc_channel(self.analog_pin)
            
            # Turn off LED  
            if GPIO:
                GPIO.output(self.led_pin, GPIO.LOW)
            
            if analog_value is not None:
                # Convert to voltage
                voltage = (analog_value * 3.3) / 1024
                
                # Convert to dust density (mg/m³)
                # This formula is specific to GP2Y1010AU0F
                if voltage >= 0.6:
                    dust_density = (voltage - 0.6) * 500  # Rough conversion
                else:
                    dust_density = 0
                
                # Categorize air quality
                if dust_density < 35:
                    air_quality = "Good"
                elif dust_density < 75:
                    air_quality = "Moderate"
                elif dust_density < 115:
                    air_quality = "Unhealthy for Sensitive"
                else:
                    air_quality = "Unhealthy"
                
                return {
                    "dust_density_mg_m3": round(dust_density, 2),
                    "voltage": round(voltage, 3),
                    "analog_raw": analog_value,
                    "led_pin": self.led_pin,
                    "analog_pin": self.analog_pin,
                    "air_quality": air_quality,
                    "simulated": False
                }
            else:
                return None
                
        except Exception as e:
            logger.error(f"Dust sensor error: {e}")
            return None

class VibrationSensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("vibration_sensor", config)
        self.digital_pin = config["digital_pin"]
        self.vibration_count = 0
        self.last_vibration_time = None
        
        if GPIO:
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.digital_pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        try:
            # Digital reading
            digital_value = 1  # Default for simulation
            if GPIO:
                digital_value = GPIO.input(self.digital_pin)
            
            vibration_detected = digital_value == 0  # LOW means vibration
            
            if vibration_detected:
                self.vibration_count += 1
                self.last_vibration_time = datetime.now(timezone.utc).isoformat()
            
            time_since_vibration = None
            if self.last_vibration_time:
                try:
                    last_time = datetime.fromisoformat(self.last_vibration_time.replace('Z', '+00:00'))
                    time_since_vibration = (datetime.now(timezone.utc) - last_time).total_seconds()
                except:
                    time_since_vibration = None
            
            return {
                "vibration_detected": vibration_detected,
                "vibration_count": self.vibration_count,
                "last_vibration_time": self.last_vibration_time,
                "time_since_vibration_seconds": time_since_vibration,
                "pin": self.digital_pin,
                "sensitivity": "High" if vibration_detected else "Normal"
            }
        except Exception as e:
            logger.error(f"Vibration sensor error: {e}")
            return None

class RadarSensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("motion_radar", config)
        self.uart_port = config["uart_port"]
        self.baud_rate = config["baud_rate"]
        self.serial_connection = None
        
        if serial:
            try:
                self.serial_connection = serial.Serial(
                    self.uart_port,
                    self.baud_rate,
                    timeout=1
                )
            except Exception as e:
                logger.warning(f"Could not initialize radar sensor: {e}")
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not self.serial_connection:
            # Return simulated data
            return {
                "motion_detected": False,
                "distance_cm": 0,
                "uart_port": self.uart_port,
                "baud_rate": self.baud_rate,
                "connection_status": "Simulated",
                "simulated": True
            }
        
        try:
            # Basic HLK-LD2420 protocol implementation
            # This is a simplified version - actual implementation depends on specific commands
            if self.serial_connection.in_waiting > 0:
                data = self.serial_connection.read(self.serial_connection.in_waiting)
                
                # Basic parsing (this needs to be customized for actual protocol)
                motion_detected = len(data) > 0
                
                return {
                    "motion_detected": motion_detected,
                    "raw_data_length": len(data),
                    "uart_port": self.uart_port,
                    "baud_rate": self.baud_rate,
                    "connection_status": "Connected",
                    "note": "Basic implementation - needs protocol-specific parsing",
                    "simulated": False
                }
            else:
                return {
                    "motion_detected": False,
                    "uart_port": self.uart_port,
                    "baud_rate": self.baud_rate,
                    "connection_status": "No Data",
                    "simulated": False
                }
        except Exception as e:
            logger.error(f"Radar sensor error: {e}")
            return None

class UltrasonicSensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("ultrasonic", config)
        self.trigger_pin = config["trigger_pin"]
        self.echo_pin = config["echo_pin"]
        
        if GPIO:
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.trigger_pin, GPIO.OUT)
            GPIO.setup(self.echo_pin, GPIO.IN)
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not GPIO:
            # Return simulated data
            return {
                "distance_cm": 15.7,
                "distance_inches": 6.18,
                "pins": {
                    "trigger": self.trigger_pin,
                    "echo": self.echo_pin
                },
                "object_detected": True,
                "simulated": True
            }
        
        try:
            # Ensure trigger is low
            GPIO.output(self.trigger_pin, False)
            time.sleep(0.1)
            
            # Send trigger pulse
            GPIO.output(self.trigger_pin, True)
            time.sleep(0.00001)  # 10 microseconds
            GPIO.output(self.trigger_pin, False)
            
            # Measure echo time with timeout
            pulse_start = time.time()
            timeout_start = time.time()
            
            while GPIO.input(self.echo_pin) == 0:
                pulse_start = time.time()
                if time.time() - timeout_start > 0.1:  # 100ms timeout
                    return None
            
            pulse_end = time.time()
            timeout_start = time.time()
            
            while GPIO.input(self.echo_pin) == 1:
                pulse_end = time.time()
                if time.time() - timeout_start > 0.1:  # 100ms timeout
                    return None
            
            pulse_duration = pulse_end - pulse_start
            distance_cm = (pulse_duration * 34300) / 2  # Speed of sound: 343 m/s
            
            # Validate reading (HC-SR04 range: 2-400cm)
            if distance_cm < 2 or distance_cm > 400:
                return None
            
            return {
                "distance_cm": round(distance_cm, 2),
                "distance_inches": round(distance_cm / 2.54, 2),
                "pins": {
                    "trigger": self.trigger_pin,
                    "echo": self.echo_pin
                },
                "object_detected": distance_cm < 400,
                "measurement_quality": "Good" if 2 <= distance_cm <= 400 else "Poor",
                "simulated": False
            }
        except Exception as e:
            logger.error(f"Ultrasonic sensor error: {e}")
            return None