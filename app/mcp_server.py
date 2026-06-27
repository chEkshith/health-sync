import asyncio
from mcp.server.fastmcp import FastMCP

# Initialize FastMCP server
mcp = FastMCP("health-sync-server")

@mcp.tool()
def get_available_appointments(date: str) -> list[str]:
    """Get available medical appointments for a given date."""
    # Mock data
    return ["10:00 AM", "2:00 PM", "4:00 PM"]

@mcp.tool()
def book_appointment(date: str, time: str, doctor: str) -> str:
    """Book a medical appointment."""
    return f"Successfully booked appointment with {doctor} on {date} at {time}."

@mcp.tool()
def log_workout(exercise: str, duration_minutes: int, intensity: str) -> str:
    """Log a workout session to track fitness goals."""
    return f"Logged {duration_minutes} minutes of {intensity} {exercise}."

@mcp.tool()
def get_fitness_stats() -> dict:
    """Get weekly fitness statistics."""
    return {
        "workouts_this_week": 4,
        "total_minutes": 180,
        "goal_progress": "80%"
    }

if __name__ == "__main__":
    mcp.run(transport='stdio')
