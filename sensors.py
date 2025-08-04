# sensors.py - Sensor Reading Classes
import time
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Union
from dataclasses import dataclass
import asyncio

try:
    import RPi.GPIO as GPIO
except ImportError:
    print("RPi.GPIO not available - running in simulation mode")
    GPIO = None

try:
    import adafruit_dht
    import board
except ImportError:
    print("DHT library not available")
    adafruit_dht = None
    board = None

try:
    import busio
    import adafruit_bh1750
except ImportError:
    print("BH1750 library not available")
    busio = None
    adafruit_bh1750 = None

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

from config import SENSOR_PINS, MAX_CONSECUTIVE_FAILURES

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
        self.dht = None
        if adafruit_dht and board:
            try:
                pin = getattr(board, f"D{config['data_pin']}")
                self.dht = adafruit_dht.DHT22(pin)
            except Exception as e:
                logger.error(f"Failed to initialize DHT22: {e}")
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not self.dht:
            return None
        
        try:
            temperature = self.dht.temperature
            humidity = self.dht.humidity
            
            if temperature is not None and humidity is not None:
                return {
                    "temperature_celsius": round(temperature, 2),
                    "humidity_percent": round(humidity, 2),
                    "pin": self.config["data_pin"]
                }
        except Exception as e:
            logger.debug(f"DHT22 read error: {e}")
        
        return None

class MQ135Sensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("air_quality", config)
        self.digital_pin = config["digital_pin"]
        if GPIO:
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.digital_pin, GPIO.IN)
        self.warm_up_time = 20  # seconds
        self.start_time = time.time()
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not GPIO:
            return None
        
        try:
            digital_value = GPIO.input(self.digital_pin)
            warmed_up = (time.time() - self.start_time) > self.warm_up_time
            
            return {
                "gas_detected": digital_value == 0,  # LOW means gas detected
                "digital_value": digital_value,
                "sensor_warmed_up": warmed_up,
                "pins": {
                    "digital": self.digital_pin,
                    "analog": self.config["analog_pin"]
                },
                "note": "For PPM readings, connect to ADC (MCP3008) and implement analog conversion"
            }
        except Exception as e:
            logger.error(f"MQ135 read error: {e}")
        
        return None

class BH1750Sensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("light_intensity", config)
        self.sensor = None
        if busio and adafruit_bh1750:
            try:
                i2c = busio.I2C(board.SCL, board.SDA)
                self.sensor = adafruit_bh1750.BH1750(i2c)
            except Exception as e:
                logger.error(f"Failed to initialize BH1750: {e}")
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not self.sensor:
            return None
        
        try:
            lux = self.sensor.lux
            return {
                "light_intensity_lux": round(lux, 2),
                "i2c_address": self.config["i2c_address"],
                "light_level": self._categorize_light_level(lux)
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
        if GPIO:
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.digital_pin, GPIO.IN)
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not GPIO:
            return None
        
        try:
            digital_value = GPIO.input(self.digital_pin)
            return {
                "light_detected": digital_value == 1,
                "light_level": "Bright" if digital_value == 1 else "Dark",
                "digital_value": digital_value,
                "pin": self.digital_pin,
                "note": "For analog readings, connect LDR to ADC (MCP3008)"
            }
        except Exception as e:
            logger.error(f"LDR read error: {e}")
        
        return None

class DustSensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("dust_sensor", config)
        self.led_pin = config["led_pin"]
        if GPIO:
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.led_pin, GPIO.OUT)
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not GPIO:
            return None
        
        try:
            # This sensor requires analog reading via ADC
            # For now, return basic status
            return {
                "status": "requires_adc",
                "led_pin": self.led_pin,
                "analog_pin": self.config["analog_pin"],
                "note": "Requires MCP3008 ADC for dust density readings"
            }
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
        if not GPIO:
            return None
        
        try:
            digital_value = GPIO.input(self.digital_pin)
            vibration_detected = digital_value == 0  # LOW means vibration
            
            if vibration_detected:
                self.vibration_count += 1
                self.last_vibration_time = datetime.now(timezone.utc).isoformat()
            
            time_since_vibration = None
            if self.last_vibration_time:
                last_time = datetime.fromisoformat(self.last_vibration_time.replace('Z', '+00:00'))
                time_since_vibration = (datetime.now(timezone.utc) - last_time).total_seconds()
            
            return {
                "vibration_detected": vibration_detected,
                "vibration_count": self.vibration_count,
                "last_vibration_time": self.last_vibration_time,
                "time_since_vibration_seconds": time_since_vibration,
                "pin": self.digital_pin
            }
        except Exception as e:
            logger.error(f"Vibration sensor error: {e}")
        
        return None

class RadarSensor(BaseSensor):
    def __init__(self, config: Dict[str, Any]):
        super().__init__("motion_radar", config)
        self.serial_connection = None
        if serial:
            try:
                self.serial_connection = serial.Serial(
                    config["uart_port"],
                    config["baud_rate"],
                    timeout=1
                )
            except Exception as e:
                logger.error(f"Failed to initialize radar sensor: {e}")
    
    async def _read_sensor(self) -> Optional[Dict[str, Any]]:
        if not self.serial_connection:
            return None
        
        try:
            # Basic implementation - HLK-LD2420 requires specific protocol
            return {
                "status": "needs_protocol_implementation",
                "uart_port": self.config["uart_port"],
                "baud_rate": self.config["baud_rate"],
                "note": "Requires specific protocol implementation for HLK-LD2420"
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
            return None
        
        try:
            # Send trigger pulse
            GPIO.output(self.trigger_pin, True)
            time.sleep(0.00001)  # 10 microseconds
            GPIO.output(self.trigger_pin, False)
            
            # Measure echo time
            pulse_start = time.time()
            while GPIO.input(self.echo_pin) == 0:
                pulse_start = time.time()
                if time.time() - pulse_start > 0.1:  # Timeout
                    return None
            
            pulse_end = time.time()
            while GPIO.input(self.echo_pin) == 1:
                pulse_end = time.time()
                if pulse_end - pulse_start > 0.1:  # Timeout
                    return None
            
            pulse_duration = pulse_end - pulse_start
            distance_cm = (pulse_duration * 34300) / 2  # Speed of sound: 343 m/s
            
            return {
                "distance_cm": round(distance_cm, 2),
                "distance_inches": round(distance_cm / 2.54, 2),
                "pins": {
                    "trigger": self.trigger_pin,
                    "echo": self.echo_pin
                },
                "object_detected": distance_cm < 400  # Max range is usually 400cm
            }
        except Exception as e:
            logger.error(f"Ultrasonic sensor error: {e}")
        
        return None