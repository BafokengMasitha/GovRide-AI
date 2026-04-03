"""
gis_service/models.py
---------------------
All Pydantic models for the GIS/Terrain Service.

Design reference:
  "The GIS/Terrain Service provides lightweight terrain and route information
   required during trip allocation."

  Inputs:  destination (text/place name/district)
  Outputs: coordinates, road type, elevation gain, Terrain Difficulty Score,
           vehicle hint

Groups:
  - Request models  (inbound from Fleet Management)
  - Internal models (passed between engines)
  - Response models (returned to Fleet Management)
"""

from pydantic import BaseModel, Field
from typing import Optional
from enum import Enum


# ===========================================================================
# ENUMS
# ===========================================================================

class RoadType(str, Enum):
    """
    Broad classification of road surface at or near the destination.
    Derived from OpenStreetMap highway tags.
    """
    PAVED        = "paved"      # Tarmac/asphalt — motorway, trunk, primary, secondary
    GRAVEL       = "gravel"     # Compacted gravel — tertiary, unclassified
    DIRT         = "dirt"       # Unimproved earth — track, path
    OFFROAD      = "offroad"    # No formal road — cross-country
    UNKNOWN      = "unknown"    # Could not be determined


class TerrainType(str, Enum):
    """General landscape classification around the destination."""
    FLAT         = "flat"           # 0-100m elevation change
    HILLY        = "hilly"          # 100-300m elevation change
    MOUNTAINOUS  = "mountainous"    # 300-600m elevation change
    EXTREME      = "extreme"        # 600m+ elevation change
    URBAN        = "urban"          # Built-up area, flat or slight grade
    UNKNOWN      = "unknown"


class VehicleHint(str, Enum):
    """
    Vehicle suitability hint produced by the Vehicle Suitability
    Mapping Module and consumed by Fleet Management's Allocation Engine.
    """
    SEDAN_OK             = "sedan_ok"
    SUV_PREFERRED        = "suv_preferred"
    FOUR_BY_FOUR_REQUIRED = "4x4_required"
    SPECIALIST_REQUIRED  = "specialist_required"


# ===========================================================================
# REQUEST MODELS
# ===========================================================================

class TerrainRequest(BaseModel):
    """
    Sent by the Fleet Management Service to request terrain analysis
    for a trip destination.

    Design reference:
      "Fleet Management Service sends a destination location"
      "During active trips, GIS interprets GPS coordinates for live tracking"
    """
    trip_id:     str = Field(..., description="Unique ID of the trip being evaluated")
    destination: str = Field(
        ...,
        description=(
            "Human-readable destination: place name, district, or address. "
            "Examples: 'Thaba-Tseka District Hospital', 'Mokhotlong', "
            "'Maseru Central Hospital'"
        )
    )


class LiveTrackingRequest(BaseModel):
    """
    Sent during an active trip to interpret current GPS coordinates.

    Design reference:
      "During active trips, GIS interprets GPS coordinates for basic live tracking"
    """
    trip_id:   str
    latitude:  float = Field(..., ge=-90,  le=90)
    longitude: float = Field(..., ge=-180, le=180)


# ===========================================================================
# INTERNAL MODELS (passed between engines)
# ===========================================================================

class Coordinates(BaseModel):
    """GPS coordinates resolved from a destination string."""
    latitude:  float
    longitude: float
    place_name: Optional[str] = None    # Resolved place name from geocoder
    display_name: Optional[str] = None  # Full formatted address


class ElevationData(BaseModel):
    """Elevation information for a set of coordinates."""
    elevation_meters:      float   # Elevation at destination
    elevation_gain_meters: float   # Estimated elevation gain from Maseru (capital)
    terrain_type:          TerrainType


class RoadData(BaseModel):
    """Road surface and type information near the destination."""
    road_type:        RoadType
    highway_tag:      Optional[str] = None  # Raw OSM highway tag (e.g. "track", "primary")
    surface_tag:      Optional[str] = None  # Raw OSM surface tag (e.g. "unpaved", "asphalt")
    road_description: str = ""


class TerrainMetadata(BaseModel):
    """
    Full terrain characterisation computed by the Terrain Analysis Engine.
    Passed to the Vehicle Suitability Mapping Module.

    Design reference:
      "Computes a Terrain Difficulty Score"
      All terrain data is unified here before scoring.
    """
    coordinates:           Coordinates
    elevation:             ElevationData
    road:                  RoadData
    terrain_difficulty_score: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Numeric difficulty score 0.0 (flat urban) to 1.0 (extreme terrain)"
    )


# ===========================================================================
# RESPONSE MODELS (returned to Fleet Management)
# ===========================================================================

class TerrainResponse(BaseModel):
    """
    Full terrain analysis response returned to Fleet Management.

    Design reference:
      "GIS returns to Fleet Management:
         - Destination coordinates
         - Road type / roughness indicators
         - Elevation gain
         - Terrain Difficulty Score"
    """
    trip_id:                  str
    destination:              str

    # Coordinates
    latitude:                 float
    longitude:                float
    place_name:               Optional[str] = None

    # Terrain characteristics
    elevation_meters:         float
    elevation_gain_meters:    float
    terrain_type:             TerrainType
    road_type:                RoadType
    road_description:         str

    # Scoring output
    terrain_difficulty_score: float = Field(..., ge=0.0, le=1.0)
    vehicle_hint:             VehicleHint

    # Metadata
    data_source:              str = "OpenStreetMap + Open-Elevation"
    is_mock:                  bool = False   # True when using mock data


class LiveTrackingResponse(BaseModel):
    """
    Response for live GPS coordinate interpretation during an active trip.

    Design reference:
      "During active trips, GIS interprets GPS coordinates for basic live tracking"
    """
    trip_id:          str
    latitude:         float
    longitude:        float
    elevation_meters: Optional[float] = None
    road_type:        Optional[RoadType] = None
    nearest_place:    Optional[str] = None
    terrain_type:     Optional[TerrainType] = None


# ===========================================================================
# API REQUEST/RESPONSE SCHEMAS
# ===========================================================================

class BatchTerrainRequest(BaseModel):
    """Request terrain analysis for multiple trips at once."""
    requests: list[TerrainRequest]


class BatchTerrainResponse(BaseModel):
    """Batch terrain analysis results."""
    results: list[TerrainResponse]
    failed:  list[dict] = []   # {trip_id, destination, error}