# main.py - FastAPI Server for Sensor Readings
import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, List, Any
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import uvicorn

from config import SENSOR_PINS, API_CONFIG, UPDATE_INTERVALS
from sensors import (
    DHT22Sensor, MQ135Sensor, BH1750Sensor, LDRSensor,
    DustSensor, VibrationSensor, RadarSensor, UltrasonicSensor
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Global sensor instances
sensors = {}
sensor_data_cache = {}
background_tasks_running = False

def initialize_sensors():
    """Initialize all sensors based on configuration"""
    global sensors
    
    sensor_classes = {
        "DHT22": DHT22Sensor,
        "MQ135": MQ135Sensor,
        "BH1750": BH1750Sensor,
        "LDR": LDRSensor,
        "GP2Y1010AU0F": DustSensor,
        "PIEZO_VIBRATION": VibrationSensor,
        "HLK_LD2420": RadarSensor,
        "HC_SR04": UltrasonicSensor
    }
    
    for sensor_name, sensor_config in SENSOR_PINS.items():
        if sensor_name in sensor_classes:
            try:
                sensor_instance = sensor_classes[sensor_name](sensor_config)
                sensors[sensor_name] = sensor_instance
                logger.info(f"Initialized {sensor_name} sensor")
            except Exception as e:
                logger.error(f"Failed to initialize {sensor_name}: {e}")
        else:
            logger.warning(f"No sensor class found for {sensor_name}")

async def read_sensor_data():
    """Background task to continuously read sensor data"""
    global sensor_data_cache, background_tasks_running
    
    while background_tasks_running:
        for sensor_name, sensor in sensors.items():
            try:
                data = await sensor.read()
                sensor_data_cache[sensor_name] = data
                logger.debug(f"Updated {sensor_name} data: {data['status']}")
            except Exception as e:
                logger.error(f"Error reading {sensor_name}: {e}")
                # Create error response
                sensor_data_cache[sensor_name] = sensor.create_inactive_response(
                    f"Read error: {str(e)}"
                )
        
        # Wait before next reading cycle
        await asyncio.sleep(min(UPDATE_INTERVALS.values()))

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifespan"""
    global background_tasks_running
    
    # Startup
    logger.info("Starting sensor monitoring system...")
    initialize_sensors()
    
    # Start background task for continuous sensor reading
    background_tasks_running = True
    sensor_task = asyncio.create_task(read_sensor_data())
    
    # Wait a moment for initial readings
    await asyncio.sleep(2)
    
    yield
    
    # Shutdown
    logger.info("Shutting down sensor monitoring system...")
    background_tasks_running = False
    sensor_task.cancel()
    try:
        await sensor_task
    except asyncio.CancelledError:
        pass

# Create FastAPI app with lifespan management
app = FastAPI(
    title="Raspberry Pi Sensor API",
    description="FastAPI server for reading various sensor data from Raspberry Pi",
    version="1.0.0",
    lifespan=lifespan
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
async def root():
    """Root endpoint with API information"""
    return {
        "message": "Raspberry Pi Sensor API",
        "version": "1.0.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "available_endpoints": [
            "/sensors",
            "/sensors/{sensor_name}",
            "/health",
            "/docs"
        ]
    }

@app.get("/sensors")
async def get_all_sensors():
    """Get readings from all sensors in the specified format"""
    global sensor_data_cache
    
    # If no cached data, try to read immediately
    if not sensor_data_cache:
        for sensor_name, sensor in sensors.items():
            try:
                data = await sensor.read()
                sensor_data_cache[sensor_name] = data
            except Exception as e:
                logger.error(f"Error reading {sensor_name}: {e}")
                sensor_data_cache[sensor_name] = sensor.create_inactive_response(
                    f"Read error: {str(e)}"
                )
    
    # Convert cached data to list format
    sensor_list = list(sensor_data_cache.values())
    
    return {
        "data": sensor_list,
        "shouldSubscribe": "true"
    }

@app.get("/sensors/{sensor_name}")
async def get_sensor_reading(sensor_name: str):
    """Get reading from a specific sensor"""
    sensor_name_upper = sensor_name.upper()
    
    if sensor_name_upper not in sensors:
        raise HTTPException(
            status_code=404, 
            detail=f"Sensor '{sensor_name}' not found. Available sensors: {list(sensors.keys())}"
        )
    
    try:
        sensor = sensors[sensor_name_upper]
        data = await sensor.read()
        return data
    except Exception as e:
        logger.error(f"Error reading {sensor_name}: {e}")
        raise HTTPException(status_code=500, detail=f"Error reading sensor: {str(e)}")

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    sensor_status = {}
    active_sensors = 0
    total_sensors = len(sensors)
    
    for sensor_name, sensor in sensors.items():
        is_connected = getattr(sensor, 'is_connected', False)
        sensor_status[sensor_name] = {
            "connected": is_connected,
            "consecutive_failures": sensor.consecutive_failures,
            "uptime_minutes": sensor.get_uptime_minutes()
        }
        if is_connected:
            active_sensors += 1
    
    return {
        "status": "healthy" if active_sensors > 0 else "degraded",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sensors": {
            "total": total_sensors,
            "active": active_sensors,
            "inactive": total_sensors - active_sensors
        },
        "sensor_details": sensor_status
    }

@app.get("/config")
async def get_configuration():
    """Get current sensor configuration"""
    return {
        "sensor_pins": SENSOR_PINS,
        "update_intervals": UPDATE_INTERVALS,
        "api_config": API_CONFIG
    }

@app.post("/sensors/{sensor_name}/reset")
async def reset_sensor(sensor_name: str):
    """Reset sensor failure counters"""
    sensor_name_upper = sensor_name.upper()
    
    if sensor_name_upper not in sensors:
        raise HTTPException(
            status_code=404, 
            detail=f"Sensor '{sensor_name}' not found"
        )
    
    sensor = sensors[sensor_name_upper]
    sensor.consecutive_failures = 0
    sensor.connection_failures = 0
    
    return {
        "message": f"Reset {sensor_name} failure counters",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    """Global exception handler"""
    logger.error(f"Unhandled exception: {exc}")
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "message": str(exc),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    )

if __name__ == "__main__":
    logger.info("Starting Raspberry Pi Sensor API Server...")
    uvicorn.run(
        "main:app",
        host=API_CONFIG["host"],
        port=API_CONFIG["port"],
        reload=API_CONFIG["debug"],
        log_level="info"
    )