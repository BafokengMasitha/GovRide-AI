"""
tests/test_gis_service.py
--------------------------
Tests for the GIS/Terrain Service.

All tests use mock data (use_mock=True) by default so they run
without network access and don't hammer the free APIs.

Flow being tested:
  1. Models                                    (gis_service/models.py)
  2. Route request processor — geocoding       (route_request_processor.py)
  3. Terrain analysis engine — scoring         (terrain_analysis_engine.py)
  4. Vehicle suitability mapping module        (vehicle_suitability_mapping_module.py)
  5. Full pipeline — end to end                (all three engines together)
  6. API fallback behaviour                    (mock fallback when real APIs fail)
  7. GIS FastAPI endpoints                     (gis_api.py)
  8. Batch terrain requests                    (BatchTerrainRequest/Response)
  9. Live tracking                             (LiveTrackingRequest/Response)
 10. Fleet management integration              (trip_request_processor._get_gis_terrain_score)
 11. Models validation                         (gis_service/models.py field constraints)

Run from backend/:
  pytest tests/test_gis_service.py -v
"""

import pytest
from gis_service.models import (
    TerrainRequest,
    LiveTrackingRequest,
    Coordinates,
    RoadType,
    TerrainType,
    VehicleHint,
)
from gis_service.engines.route_request_processor import (
    resolve_coordinates,
    LESOTHO_LOCATIONS,
)
from gis_service.engines.terrain_analysis_engine import (  # type: ignore[attr-defined]
    analyse_terrain,
    _compute_difficulty_score,  # type: ignore[attr-defined]
    _classify_terrain,          # type: ignore[attr-defined]
    _get_mock_elevation,        # type: ignore[attr-defined]
    _get_mock_road_type,        # type: ignore[attr-defined]
    MASERU_ELEVATION_M,         # type: ignore[attr-defined]
    MAX_ELEVATION_GAIN_M,       # type: ignore[attr-defined]
    ROAD_DIFFICULTY,            # type: ignore[attr-defined]
)
from gis_service.engines.vehicle_suitability_mapping_module import (
    map_to_vehicle_hint,
    build_terrain_response,
    get_hint_description,
    TERRAIN_TO_HINT,
)
from gis_service.engines.terrain_analysis_engine import (  # type: ignore[attr-defined]
    _query_open_elevation,      # type: ignore[attr-defined]
    _query_overpass_road_type,  # type: ignore[attr-defined]
)
from gis_service.engines.route_request_processor import (
    _lookup_known_location,     # type: ignore[attr-defined]
    _validate_destination,      # type: ignore[attr-defined]
)
from gis_service.models import (
    TerrainMetadata,
    ElevationData,
    RoadData,
    BatchTerrainRequest,
    BatchTerrainResponse,
)
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient


# ===========================================================================
# STAGE 1 — ROUTE REQUEST PROCESSOR
# ===========================================================================

class TestRouteRequestProcessor:

    def test_known_lesotho_location_resolved_from_cache(self):
        """Known Lesotho locations should resolve from the cache without API call."""
        result = resolve_coordinates("Maseru")

        assert result["success"] is True
        assert result["source"] == "cache"
        assert result["coordinates"] is not None
        assert result["coordinates"].latitude == pytest.approx(-29.3167, abs=0.1)
        assert result["coordinates"].longitude == pytest.approx(27.4833, abs=0.1)

    def test_thaba_tseka_resolved_from_cache(self):
        """Thaba-Tseka should resolve correctly — key mountain destination."""
        result = resolve_coordinates("Thaba-Tseka")

        assert result["success"] is True
        assert result["source"] == "cache"
        assert result["coordinates"].latitude == pytest.approx(-29.52, abs=0.1)

    def test_partial_match_works(self):
        """
        'Thaba-Tseka District Hospital' should match 'thaba-tseka'
        in the cache via partial matching.
        """
        result = resolve_coordinates("Thaba-Tseka District Hospital")

        assert result["success"] is True
        assert result["coordinates"] is not None

    def test_mokhotlong_resolved_from_cache(self):
        """Mokhotlong — extreme terrain destination — should resolve."""
        result = resolve_coordinates("Mokhotlong")

        assert result["success"] is True
        assert result["coordinates"].latitude == pytest.approx(-29.28, abs=0.1)

    def test_case_insensitive_lookup(self):
        """Cache lookup should be case-insensitive."""
        result_lower = resolve_coordinates("maseru")
        result_upper = resolve_coordinates("MASERU")
        result_mixed = resolve_coordinates("Maseru")

        assert result_lower["success"] is True
        assert result_upper["success"] is True
        assert result_mixed["success"] is True
        assert result_lower["coordinates"].latitude == result_upper["coordinates"].latitude

    def test_empty_destination_fails_validation(self):
        """Empty destination should fail with a clear validation error."""
        result = resolve_coordinates("")

        assert result["success"] is False
        assert any("empty" in e.lower() for e in result["errors"])

    def test_too_short_destination_fails(self):
        """A destination under 3 characters should fail validation."""
        result = resolve_coordinates("ab")

        assert result["success"] is False
        assert any("too short" in e.lower() for e in result["errors"])

    def test_all_district_capitals_in_cache(self):
        """All 10 Lesotho district capitals should be in the cache."""
        districts = [
            "maseru", "thaba-tseka", "mokhotlong", "qacha's nek",
            "butha-buthe", "leribe", "mafeteng", "mohale's hoek",
            "quthing", "berea",
        ]
        for district in districts:
            assert district in LESOTHO_LOCATIONS, \
                f"District '{district}' missing from cache"

    def test_coordinates_have_valid_ranges(self):
        """All cached coordinates should be within valid lat/lon ranges."""
        for name, coords in LESOTHO_LOCATIONS.items():
            assert -90 <= coords.latitude <= 90, \
                f"Invalid latitude for {name}: {coords.latitude}"
            assert -180 <= coords.longitude <= 180, \
                f"Invalid longitude for {name}: {coords.longitude}"

    def test_lesotho_coordinates_in_correct_region(self):
        """All cached coordinates should be within Lesotho's bounding box."""
        # Lesotho: lat -30.7 to -28.6, lon 27.0 to 29.5
        for name, coords in LESOTHO_LOCATIONS.items():
            assert -30.7 <= coords.latitude <= -28.5, \
                f"{name} latitude {coords.latitude} outside Lesotho"
            assert 27.0 <= coords.longitude <= 29.5, \
                f"{name} longitude {coords.longitude} outside Lesotho"


# ===========================================================================
# STAGE 2 — TERRAIN ANALYSIS ENGINE
# ===========================================================================

class TestTerrainAnalysisEngine:

    def _get_maseru_coords(self) -> Coordinates:
        return Coordinates(latitude=-29.3167, longitude=27.4833, place_name="Maseru")

    def _get_mokhotlong_coords(self) -> Coordinates:
        return Coordinates(latitude=-29.2833, longitude=29.0667, place_name="Mokhotlong")

    def _get_thaba_tseka_coords(self) -> Coordinates:
        return Coordinates(latitude=-29.5229, longitude=28.6054, place_name="Thaba-Tseka")

    # -----------------------------------------------------------------------
    # DIFFICULTY SCORE FORMULA
    # -----------------------------------------------------------------------

    def test_difficulty_score_range_is_valid(self):
        """Difficulty score must always be between 0.0 and 1.0."""
        for elevation_gain in [0, 100, 300, 600, 1500, 2000]:
            for road_type in RoadType:
                score = _compute_difficulty_score(elevation_gain, road_type)
                assert 0.0 <= score <= 1.0, \
                    f"Score {score} out of range for gain={elevation_gain}, road={road_type}"

    def test_maseru_has_low_difficulty(self):
        """
        Maseru (flat, paved) should have a low difficulty score.
        Elevation gain = 0, road = paved -> score ~ 0.05
        """
        score = _compute_difficulty_score(0, RoadType.PAVED)
        assert score < 0.15

    def test_mokhotlong_has_high_difficulty(self):
        """
        Mokhotlong (750m gain, dirt road) should have high difficulty.
        elevation_factor = 750/1500 = 0.5, road_factor = 0.7
        score = (0.5 * 0.5) + (0.7 * 0.5) = 0.60
        """
        elevation_gain = _get_mock_elevation("mokhotlong") - MASERU_ELEVATION_M
        score = _compute_difficulty_score(elevation_gain, RoadType.DIRT)
        assert score >= 0.55  # Should require 4x4

    def test_higher_elevation_gain_increases_score(self):
        """Higher elevation gain should produce a higher difficulty score."""
        score_low  = _compute_difficulty_score(100, RoadType.GRAVEL)
        score_high = _compute_difficulty_score(800, RoadType.GRAVEL)
        assert score_high > score_low

    def test_worse_road_increases_score(self):
        """Worse road type should produce a higher difficulty score."""
        score_paved   = _compute_difficulty_score(300, RoadType.PAVED)
        score_gravel  = _compute_difficulty_score(300, RoadType.GRAVEL)
        score_dirt    = _compute_difficulty_score(300, RoadType.DIRT)
        score_offroad = _compute_difficulty_score(300, RoadType.OFFROAD)

        assert score_paved < score_gravel < score_dirt < score_offroad

    def test_max_elevation_gain_capped_at_1(self):
        """Elevation gain beyond MAX_ELEVATION_GAIN_M should be capped at 1.0 factor."""
        score_at_max  = _compute_difficulty_score(MAX_ELEVATION_GAIN_M, RoadType.OFFROAD)
        score_beyond  = _compute_difficulty_score(MAX_ELEVATION_GAIN_M * 2, RoadType.OFFROAD)
        assert score_at_max == score_beyond == 1.0

    # -----------------------------------------------------------------------
    # TERRAIN CLASSIFICATION
    # -----------------------------------------------------------------------

    def test_maseru_classified_as_urban(self):
        """Maseru (low gain, paved) should be classified as urban."""
        terrain = _classify_terrain(MASERU_ELEVATION_M, 0, RoadType.PAVED)  # type: ignore[call-arg]
        assert terrain == TerrainType.URBAN

    def test_high_gain_classified_as_mountainous(self):
        """350m gain should be classified as mountainous."""
        terrain = _classify_terrain(1950, 350, RoadType.GRAVEL)  # type: ignore[call-arg]
        assert terrain == TerrainType.MOUNTAINOUS

    def test_extreme_gain_classified_as_extreme(self):
        """700m+ gain should be classified as extreme."""
        terrain = _classify_terrain(2300, 700, RoadType.DIRT)  # type: ignore[call-arg]
        assert terrain == TerrainType.EXTREME

    def test_small_gain_classified_as_flat(self):
        """50m gain should be classified as flat."""
        terrain = _classify_terrain(1650, 50, RoadType.GRAVEL)  # type: ignore[call-arg]
        assert terrain == TerrainType.FLAT

    # -----------------------------------------------------------------------
    # MOCK DATA
    # -----------------------------------------------------------------------

    def test_mock_elevation_maseru(self):
        """Maseru mock elevation should be at baseline (1600m)."""
        elevation = _get_mock_elevation("Maseru")
        assert elevation == MASERU_ELEVATION_M

    def test_mock_elevation_mokhotlong_higher_than_maseru(self):
        """Mokhotlong mock elevation should be higher than Maseru."""
        mokhotlong_elevation = _get_mock_elevation("Mokhotlong")
        assert mokhotlong_elevation > MASERU_ELEVATION_M

    def test_mock_road_maseru_is_paved(self):
        """Maseru mock road should be paved."""
        road = _get_mock_road_type("Maseru")
        assert road == RoadType.PAVED

    def test_mock_road_mokhotlong_is_dirt(self):
        """Mokhotlong mock road should be dirt — remote mountain district."""
        road = _get_mock_road_type("Mokhotlong")
        assert road == RoadType.DIRT

    # -----------------------------------------------------------------------
    # ANALYSE TERRAIN (full function)
    # -----------------------------------------------------------------------

    def test_analyse_terrain_maseru_returns_success(self):
        """analyse_terrain for Maseru should succeed with mock data."""
        result = analyse_terrain(self._get_maseru_coords(), use_mock=True)  # type: ignore[call-arg]

        assert result["success"] is True
        assert result["metadata"] is not None
        assert result["is_mock"] is True

    def test_analyse_terrain_produces_valid_score(self):
        """Terrain analysis should produce a score in valid range."""
        result = analyse_terrain(self._get_maseru_coords(), use_mock=True)  # type: ignore[call-arg]

        score = result["metadata"].terrain_difficulty_score
        assert 0.0 <= score <= 1.0

    def test_maseru_score_lower_than_mokhotlong(self):
        """
        Maseru (urban, paved) should have a lower difficulty score
        than Mokhotlong (mountain, dirt).
        """
        maseru_result     = analyse_terrain(self._get_maseru_coords(), use_mock=True)  # type: ignore[call-arg]
        mokhotlong_result = analyse_terrain(self._get_mokhotlong_coords(), use_mock=True)  # type: ignore[call-arg]

        maseru_score     = maseru_result["metadata"].terrain_difficulty_score
        mokhotlong_score = mokhotlong_result["metadata"].terrain_difficulty_score

        assert maseru_score < mokhotlong_score

    def test_maseru_terrain_type_is_urban(self):
        """Maseru should be classified as urban terrain."""
        result = analyse_terrain(self._get_maseru_coords(), use_mock=True)  # type: ignore[call-arg]
        assert result["metadata"].elevation.terrain_type == TerrainType.URBAN

    def test_metadata_has_all_required_fields(self):
        """TerrainMetadata should contain all required fields."""
        result = analyse_terrain(self._get_maseru_coords(), use_mock=True)  # type: ignore[call-arg]
        metadata = result["metadata"]

        assert metadata.coordinates is not None
        assert metadata.elevation is not None
        assert metadata.road is not None
        assert metadata.terrain_difficulty_score is not None
        assert metadata.elevation.elevation_meters > 0
        assert metadata.elevation.elevation_gain_meters >= 0
        assert metadata.road.road_type is not None


# ===========================================================================
# STAGE 3 — VEHICLE SUITABILITY MAPPING MODULE
# ===========================================================================

class TestVehicleSuitabilityMappingModule:

    # -----------------------------------------------------------------------
    # HINT MAPPING — BOUNDARY TESTS
    # Same thresholds as fleet management vehicle_suitability_module
    # -----------------------------------------------------------------------

    def test_score_0_maps_to_sedan_ok(self):
        assert map_to_vehicle_hint(0.0) == VehicleHint.SEDAN_OK

    def test_score_0_29_maps_to_sedan_ok(self):
        assert map_to_vehicle_hint(0.29) == VehicleHint.SEDAN_OK

    def test_score_0_30_maps_to_suv_preferred(self):
        assert map_to_vehicle_hint(0.30) == VehicleHint.SUV_PREFERRED

    def test_score_0_54_maps_to_suv_preferred(self):
        assert map_to_vehicle_hint(0.54) == VehicleHint.SUV_PREFERRED

    def test_score_0_55_maps_to_4x4_required(self):
        assert map_to_vehicle_hint(0.55) == VehicleHint.FOUR_BY_FOUR_REQUIRED

    def test_score_0_79_maps_to_4x4_required(self):
        assert map_to_vehicle_hint(0.79) == VehicleHint.FOUR_BY_FOUR_REQUIRED

    def test_score_0_80_maps_to_specialist(self):
        assert map_to_vehicle_hint(0.80) == VehicleHint.SPECIALIST_REQUIRED

    def test_score_1_0_maps_to_specialist(self):
        assert map_to_vehicle_hint(1.0) == VehicleHint.SPECIALIST_REQUIRED

    def test_all_hints_have_descriptions(self):
        """Every VehicleHint should have a non-empty description."""
        for hint in VehicleHint:
            description = get_hint_description(hint)
            assert description
            assert len(description) > 10

    # -----------------------------------------------------------------------
    # TERRAIN RESPONSE BUILDING
    # -----------------------------------------------------------------------

    def test_build_terrain_response_structure(self):
        """
        build_terrain_response should produce a complete TerrainResponse
        with all required fields.
        """
        from gis_service.models import (
            TerrainMetadata, ElevationData, RoadData
        )

        metadata = TerrainMetadata(
            coordinates=Coordinates(
                latitude=-29.3167,
                longitude=27.4833,
                place_name="Maseru"
            ),
            elevation=ElevationData(
                elevation_meters=1600.0,
                elevation_gain_meters=0.0,
                terrain_type=TerrainType.URBAN,
            ),
            road=RoadData(
                road_type=RoadType.PAVED,
                road_description="Paved road",
            ),
            terrain_difficulty_score=0.05,
        )

        response = build_terrain_response(
            trip_id="TR-TEST01",
            destination="Maseru Central",
            metadata=metadata,
            is_mock=True,
        )

        assert response.trip_id == "TR-TEST01"
        assert response.destination == "Maseru Central"
        assert response.latitude == -29.3167
        assert response.longitude == 27.4833
        assert response.terrain_difficulty_score == 0.05
        assert response.vehicle_hint == VehicleHint.SEDAN_OK
        assert response.is_mock is True

    def test_response_vehicle_hint_consistent_with_score(self):
        """
        The vehicle hint in the response must be consistent with the
        terrain difficulty score — same thresholds as fleet management.
        """
        from gis_service.models import (
            TerrainMetadata, ElevationData, RoadData
        )

        test_cases = [
            (0.10, VehicleHint.SEDAN_OK),
            (0.40, VehicleHint.SUV_PREFERRED),
            (0.70, VehicleHint.FOUR_BY_FOUR_REQUIRED),
            (0.90, VehicleHint.SPECIALIST_REQUIRED),
        ]

        for score, expected_hint in test_cases:
            metadata = TerrainMetadata(
                coordinates=Coordinates(latitude=-29.3167, longitude=27.4833),
                elevation=ElevationData(
                    elevation_meters=1600.0,
                    elevation_gain_meters=0.0,
                    terrain_type=TerrainType.URBAN,
                ),
                road=RoadData(
                    road_type=RoadType.PAVED,
                    road_description="",
                ),
                terrain_difficulty_score=score,
            )
            response = build_terrain_response("TR-001", "Test", metadata)
            assert response.vehicle_hint == expected_hint, \
                f"Score {score} should map to {expected_hint}, got {response.vehicle_hint}"


# ===========================================================================
# STAGE 4 — FULL PIPELINE
# ===========================================================================

class TestFullGISPipeline:

    def _run_pipeline(self, destination: str) -> dict:
        """Helper — runs the full GIS pipeline for a destination."""
        coord_result = resolve_coordinates(destination)
        if not coord_result["success"]:
            return {"success": False, "errors": coord_result["errors"]}

        terrain_result = analyse_terrain(
            coord_result["coordinates"], use_mock=True  # type: ignore[call-arg]
        )
        if not terrain_result["success"]:
            return {"success": False, "errors": terrain_result["errors"]}

        response = build_terrain_response(
            trip_id="TR-TEST",
            destination=destination,
            metadata=terrain_result["metadata"],
            is_mock=terrain_result["is_mock"],
        )
        return {"success": True, "response": response}

    def test_maseru_full_pipeline(self):
        """Full pipeline for Maseru should produce sedan_ok hint."""
        result = self._run_pipeline("Maseru")

        assert result["success"] is True
        response = result["response"]
        assert response.vehicle_hint == VehicleHint.SEDAN_OK
        assert response.terrain_difficulty_score < 0.30

    def test_mokhotlong_full_pipeline(self):
        """Full pipeline for Mokhotlong should produce 4x4_required hint."""
        result = self._run_pipeline("Mokhotlong")

        assert result["success"] is True
        response = result["response"]
        assert response.vehicle_hint in [
            VehicleHint.FOUR_BY_FOUR_REQUIRED,
            VehicleHint.SPECIALIST_REQUIRED,
        ]

    def test_thaba_tseka_full_pipeline(self):
        """Full pipeline for Thaba-Tseka should produce at least suv_preferred."""
        result = self._run_pipeline("Thaba-Tseka District Hospital")

        assert result["success"] is True
        response = result["response"]
        assert response.vehicle_hint != VehicleHint.SEDAN_OK

    def test_pipeline_returns_valid_coordinates(self):
        """Pipeline should return valid GPS coordinates for all known locations."""
        destinations = ["Maseru", "Mokhotlong", "Leribe", "Mafeteng", "Quthing"]

        for destination in destinations:
            result = self._run_pipeline(destination)
            assert result["success"] is True, f"Pipeline failed for {destination}"
            response = result["response"]
            assert -90 <= response.latitude <= 90
            assert -180 <= response.longitude <= 180

    def test_pipeline_consistency_with_fleet_management(self):
        """
        GIS pipeline vehicle hints must be consistent with the
        fleet management vehicle_suitability_module thresholds.

        The GIS VehicleHint string values must match what fleet management
        expects in TripRequest.vehicle_hint.
        """
        # VehicleHint enum values must match fleet management VEHICLE_HINT_MAP keys
        from fleet_management.models import VEHICLE_HINT_MAP

        gis_hints = {hint.value for hint in VehicleHint}
        fleet_hints = set(VEHICLE_HINT_MAP.keys())

        assert gis_hints == fleet_hints, (
            f"GIS hints {gis_hints} don't match fleet management hints {fleet_hints}. "
            "Both services must use the same hint values."
        )

    def test_difficulty_score_drives_correct_vehicle_type_in_fleet(self):
        """
        Integration test: GIS terrain score for Mokhotlong should result in
        4x4_required hint which fleet management maps to FOUR_BY_FOUR vehicles only.
        """
        from fleet_management.models import VEHICLE_HINT_MAP

        result = self._run_pipeline("Mokhotlong")
        assert result["success"] is True

        vehicle_hint = result["response"].vehicle_hint.value
        acceptable_types = VEHICLE_HINT_MAP.get(vehicle_hint, [])

        # For 4x4_required or specialist_required, sedan should NOT be acceptable
        assert "sedan" not in acceptable_types, (
            f"Sedan should not be acceptable for Mokhotlong terrain "
            f"(hint: {vehicle_hint})"
        )

    def test_invalid_destination_fails_gracefully(self):
        """Unknown destination should fail with a clear error, not crash."""
        result = self._run_pipeline("")

        assert result["success"] is False
        assert "errors" in result


# ===========================================================================
# STAGE 6 — MODELS VALIDATION
# ===========================================================================

class TestModels:

    def test_terrain_request_requires_trip_id_and_destination(self):
        """TerrainRequest must have trip_id and destination."""
        req = TerrainRequest(trip_id="TR-001", destination="Maseru")
        assert req.trip_id == "TR-001"
        assert req.destination == "Maseru"

    def test_live_tracking_request_validates_lat_range(self):
        """Latitude must be between -90 and 90."""
        with pytest.raises(Exception):
            LiveTrackingRequest(trip_id="TR-001", latitude=91.0, longitude=27.0)

    def test_live_tracking_request_validates_lon_range(self):
        """Longitude must be between -180 and 180."""
        with pytest.raises(Exception):
            LiveTrackingRequest(trip_id="TR-001", latitude=-29.3, longitude=181.0)

    def test_coordinates_model(self):
        """Coordinates model should store lat/lon and optional place name."""
        coords = Coordinates(
            latitude=-29.3167,
            longitude=27.4833,
            place_name="Maseru",
            display_name="Maseru, Lesotho",
        )
        assert coords.latitude == -29.3167
        assert coords.longitude == 27.4833
        assert coords.place_name == "Maseru"
        assert coords.display_name == "Maseru, Lesotho"

    def test_terrain_metadata_score_clamped_to_range(self):
        """TerrainMetadata terrain_difficulty_score must be 0.0-1.0."""
        with pytest.raises(Exception):
            TerrainMetadata(
                coordinates=Coordinates(latitude=-29.3, longitude=27.4),
                elevation=ElevationData(
                    elevation_meters=1600.0,
                    elevation_gain_meters=0.0,
                    terrain_type=TerrainType.URBAN,
                ),
                road=RoadData(road_type=RoadType.PAVED, road_description=""),
                terrain_difficulty_score=1.5,  # Invalid — above 1.0
            )

    def test_batch_terrain_request_holds_multiple_requests(self):
        """BatchTerrainRequest should hold a list of TerrainRequests."""
        batch = BatchTerrainRequest(requests=[
            TerrainRequest(trip_id="TR-001", destination="Maseru"),
            TerrainRequest(trip_id="TR-002", destination="Mokhotlong"),
        ])
        assert len(batch.requests) == 2
        assert batch.requests[0].trip_id == "TR-001"
        assert batch.requests[1].trip_id == "TR-002"

    def test_road_type_enum_values(self):
        """RoadType enum should have all expected values."""
        assert RoadType.PAVED.value    == "paved"
        assert RoadType.GRAVEL.value   == "gravel"
        assert RoadType.DIRT.value     == "dirt"
        assert RoadType.OFFROAD.value  == "offroad"
        assert RoadType.UNKNOWN.value  == "unknown"

    def test_vehicle_hint_enum_values(self):
        """VehicleHint enum values must match fleet management VEHICLE_HINT_MAP keys."""
        assert VehicleHint.SEDAN_OK.value              == "sedan_ok"
        assert VehicleHint.SUV_PREFERRED.value         == "suv_preferred"
        assert VehicleHint.FOUR_BY_FOUR_REQUIRED.value == "4x4_required"
        assert VehicleHint.SPECIALIST_REQUIRED.value   == "specialist_required"

    def test_terrain_type_enum_values(self):
        """TerrainType enum should have all expected values."""
        assert TerrainType.FLAT.value         == "flat"
        assert TerrainType.HILLY.value        == "hilly"
        assert TerrainType.MOUNTAINOUS.value  == "mountainous"
        assert TerrainType.EXTREME.value      == "extreme"
        assert TerrainType.URBAN.value        == "urban"


# ===========================================================================
# STAGE 7 — ROUTE REQUEST PROCESSOR (EXTENDED)
# ===========================================================================

class TestRouteRequestProcessorExtended:

    def test_validate_destination_empty_string(self):
        """Empty string should return an error."""
        errors = _validate_destination("")  # type: ignore[attr-defined]
        assert errors
        assert any("empty" in e.lower() for e in errors)

    def test_validate_destination_too_short(self):
        """Destination under 3 chars should return error."""
        errors = _validate_destination("ab")  # type: ignore[attr-defined]
        assert errors
        assert any("too short" in e.lower() for e in errors)

    def test_validate_destination_too_long(self):
        """Destination over 200 chars should return error."""
        errors = _validate_destination("x" * 201)  # type: ignore[attr-defined]
        assert errors
        assert any("too long" in e.lower() for e in errors)

    def test_validate_destination_valid(self):
        """Valid destination should return no errors."""
        errors = _validate_destination("Maseru")  # type: ignore[attr-defined]
        assert errors == []

    def test_lookup_known_location_exact_match(self):
        """Exact cache match should return correct coordinates."""
        coords = _lookup_known_location("maseru")  # type: ignore[attr-defined]
        assert coords is not None
        assert coords.latitude == pytest.approx(-29.3167, abs=0.1)

    def test_lookup_known_location_partial_match(self):
        """Partial match should work for hospital names."""
        coords = _lookup_known_location("Maseru Central Hospital")  # type: ignore[attr-defined]
        assert coords is not None

    def test_lookup_unknown_location_returns_none(self):
        """Completely unknown location should return None."""
        coords = _lookup_known_location("Completely Unknown Place XYZ123")  # type: ignore[attr-defined]
        assert coords is None

    def test_resolve_coordinates_unknown_destination_fails(self):
        """
        Destination not in cache and not in Nominatim
        should fail gracefully with an error message.
        """
        # Patch Nominatim to return None (simulate API failure)
        with patch(
            "gis_service.engines.route_request_processor._query_nominatim",
            return_value=None
        ):
            result = resolve_coordinates("DefinitelyNotARealPlace99999")
            assert result["success"] is False
            assert result["errors"]

    def test_resolve_coordinates_nominatim_fallback(self):
        """
        When destination is not in cache, Nominatim should be called.
        If it returns a result, that result should be used.
        """
        fake_coords = Coordinates(
            latitude=-29.5,
            longitude=27.8,
            place_name="Fake Place",
        )
        with patch(
            "gis_service.engines.route_request_processor._query_nominatim",
            return_value=fake_coords
        ):
            result = resolve_coordinates("Somewhere Unknown In Lesotho")
            assert result["success"] is True
            assert result["source"] == "nominatim"
            assert result["coordinates"].place_name == "Fake Place"

    def test_resolve_coordinates_cache_takes_priority_over_nominatim(self):
        """
        Cache should be checked before Nominatim.
        Nominatim should NOT be called for known locations.
        """
        with patch(
            "gis_service.engines.route_request_processor._query_nominatim",
        ) as mock_nominatim:
            resolve_coordinates("Maseru")
            mock_nominatim.assert_not_called()


# ===========================================================================
# STAGE 8 — TERRAIN ANALYSIS ENGINE (EXTENDED)
# ===========================================================================

class TestTerrainAnalysisEngineExtended:

    def _maseru_coords(self) -> Coordinates:
        return Coordinates(latitude=-29.3167, longitude=27.4833, place_name="Maseru")

    def test_analyse_terrain_falls_back_to_mock_when_elevation_api_fails(self):
        """
        When Open-Elevation API returns None (failure),
        analyse_terrain should fall back to mock data and succeed.
        """
        with patch(
            "gis_service.engines.terrain_analysis_engine._query_open_elevation",
            return_value=None
        ):
            result = analyse_terrain(  # type: ignore[call-arg]
                self._maseru_coords(),
                use_mock=False,
            )
            assert result["success"] is True
            assert result["is_mock"] is True

    def test_analyse_terrain_falls_back_to_mock_when_road_api_fails(self):
        """
        When Overpass API returns UNKNOWN road type,
        analyse_terrain should fall back to mock road data.
        """
        with patch(
            "gis_service.engines.terrain_analysis_engine._query_open_elevation",
            return_value=1600.0
        ):
            with patch(
                "gis_service.engines.terrain_analysis_engine._query_overpass_road_type",
                return_value=(RoadType.UNKNOWN, None, None)
            ):
                result = analyse_terrain(  # type: ignore[call-arg]
                    self._maseru_coords(),
                    use_mock=False,
                )
                assert result["success"] is True
                # Should have fallen back to mock road type
                assert result["metadata"].road.road_type != RoadType.UNKNOWN

    def test_analyse_terrain_uses_real_api_data_when_available(self):
        """
        When APIs return valid data, analyse_terrain should use it
        and mark is_mock=False.
        """
        with patch(
            "gis_service.engines.terrain_analysis_engine._query_open_elevation",
            return_value=1750.0
        ):
            with patch(
                "gis_service.engines.terrain_analysis_engine._query_overpass_road_type",
                return_value=(RoadType.PAVED, "primary", "asphalt")
            ):
                result = analyse_terrain(  # type: ignore[call-arg]
                    self._maseru_coords(),
                    use_mock=False,
                )
                assert result["success"] is True
                assert result["is_mock"] is False
                assert result["metadata"].elevation.elevation_meters == 1750.0
                assert result["metadata"].road.road_type == RoadType.PAVED
                assert result["metadata"].road.highway_tag == "primary"
                assert result["metadata"].road.surface_tag == "asphalt"

    def test_elevation_gain_computed_from_maseru_baseline(self):
        """Elevation gain should be destination elevation minus Maseru baseline."""
        result = analyse_terrain(  # type: ignore[call-arg]
            Coordinates(latitude=-29.28, longitude=29.07, place_name="Mokhotlong"),
            use_mock=True,
        )
        metadata = result["metadata"]
        expected_gain = metadata.elevation.elevation_meters - MASERU_ELEVATION_M  # type: ignore[attr-defined]
        assert metadata.elevation.elevation_gain_meters == pytest.approx(expected_gain, abs=1.0)

    def test_elevation_gain_never_negative(self):
        """Elevation gain should be 0 or positive — never negative."""
        # Quthing is below Maseru
        result = analyse_terrain(  # type: ignore[call-arg]
            Coordinates(latitude=-30.4, longitude=27.7, place_name="Quthing"),
            use_mock=True,
        )
        assert result["metadata"].elevation.elevation_gain_meters >= 0.0

    def test_road_data_includes_description(self):
        """RoadData should include a human-readable description."""
        result = analyse_terrain(  # type: ignore[call-arg]
            self._maseru_coords(), use_mock=True
        )
        assert result["metadata"].road.road_description != ""

    def test_all_lesotho_districts_produce_valid_scores(self):
        """
        Running the terrain engine for all district capitals
        should produce valid difficulty scores.
        """
        from gis_service.engines.route_request_processor import LESOTHO_LOCATIONS
        for name, coords in LESOTHO_LOCATIONS.items():
            result = analyse_terrain(coords, use_mock=True)  # type: ignore[call-arg]
            assert result["success"] is True, f"Failed for {name}"
            score = result["metadata"].terrain_difficulty_score
            assert 0.0 <= score <= 1.0, f"Score {score} out of range for {name}"


# ===========================================================================
# STAGE 9 — GIS API ENDPOINTS
# ===========================================================================

class TestGISAPI:
    """
    Tests for the GIS FastAPI endpoints.
    Uses FastAPI TestClient — no real HTTP requests, no network needed.
    """

    @pytest.fixture
    def client(self):
        from fastapi import FastAPI
        from gis_service.api.gis_api import router
        app = FastAPI()
        app.include_router(router)
        return TestClient(app)

    def test_health_endpoint_returns_200(self, client: TestClient):
        """GET /gis/health should return 200 and service info."""
        response = client.get("/gis/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "data_sources" in data

    def test_terrain_endpoint_returns_200_for_maseru(self, client: TestClient):
        """POST /gis/terrain should return 200 for a known destination."""
        response = client.post(
            "/gis/terrain?use_mock=true",
            json={"trip_id": "TR-001", "destination": "Maseru"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["trip_id"] == "TR-001"
        assert data["destination"] == "Maseru"
        assert "terrain_difficulty_score" in data
        assert "vehicle_hint" in data
        assert data["is_mock"] is True

    def test_terrain_endpoint_returns_correct_hint_for_mokhotlong(self, client: TestClient):
        """Mokhotlong should return 4x4_required or specialist_required hint."""
        response = client.post(
            "/gis/terrain?use_mock=true",
            json={"trip_id": "TR-002", "destination": "Mokhotlong"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["vehicle_hint"] in ["4x4_required", "specialist_required"]

    def test_terrain_endpoint_returns_422_for_empty_destination(self, client: TestClient):
        """Empty destination should return 422 Unprocessable Entity."""
        response = client.post(
            "/gis/terrain?use_mock=true",
            json={"trip_id": "TR-001", "destination": ""},
        )
        assert response.status_code == 422

    def test_terrain_endpoint_returns_422_for_unknown_destination(self, client: TestClient):
        """Unknown destination (not in cache, Nominatim returns nothing) returns 422."""
        with patch(
            "gis_service.engines.route_request_processor._query_nominatim",
            return_value=None
        ):
            response = client.post(
                "/gis/terrain?use_mock=true",
                json={"trip_id": "TR-001", "destination": "UnknownPlace99999"},
            )
            assert response.status_code == 422

    def test_batch_terrain_endpoint_returns_all_results(self, client: TestClient):
        """POST /gis/terrain/batch should return results for all valid requests."""
        response = client.post(
            "/gis/terrain/batch?use_mock=true",
            json={
                "requests": [
                    {"trip_id": "TR-001", "destination": "Maseru"},
                    {"trip_id": "TR-002", "destination": "Mokhotlong"},
                    {"trip_id": "TR-003", "destination": "Leribe"},
                ]
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert len(data["results"]) == 3
        assert data["failed"] == []

    def test_batch_terrain_partial_failure(self, client: TestClient):
        """
        In a batch request, failed destinations should appear in 'failed'
        without causing the whole batch to fail.
        """
        with patch(
            "gis_service.engines.route_request_processor._query_nominatim",
            return_value=None
        ):
            response = client.post(
                "/gis/terrain/batch?use_mock=true",
                json={
                    "requests": [
                        {"trip_id": "TR-001", "destination": "Maseru"},
                        {"trip_id": "TR-002", "destination": "UnknownPlace99999"},
                    ]
                },
            )
            assert response.status_code == 200
            data = response.json()
            assert len(data["results"]) == 1
            assert len(data["failed"]) == 1
            assert data["failed"][0]["trip_id"] == "TR-002"

    def test_live_tracking_endpoint_returns_200(self, client: TestClient):
        """POST /gis/live-tracking should return 200 with terrain context."""
        response = client.post(
            "/gis/live-tracking?use_mock=true",
            json={
                "trip_id": "TR-001",
                "latitude": -29.3167,
                "longitude": 27.4833,
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["trip_id"] == "TR-001"
        assert data["latitude"] == -29.3167
        assert data["longitude"] == 27.4833
        assert "elevation_meters" in data
        assert "road_type" in data
        assert "terrain_type" in data

    def test_live_tracking_rejects_invalid_coordinates(self, client: TestClient):
        """Live tracking should reject coordinates outside valid ranges."""
        response = client.post(
            "/gis/live-tracking?use_mock=true",
            json={
                "trip_id": "TR-001",
                "latitude": 95.0,   # Invalid
                "longitude": 27.4833,
            },
        )
        assert response.status_code == 422

    def test_coordinates_endpoint_returns_maseru(self, client: TestClient):
        """GET /gis/coordinates should return coordinates for Maseru."""
        response = client.get("/gis/coordinates?destination=Maseru")
        assert response.status_code == 200
        data = response.json()
        assert data["latitude"] == pytest.approx(-29.3167, abs=0.1)
        assert data["source"] == "cache"

    def test_coordinates_endpoint_returns_422_for_empty(self, client: TestClient):
        """GET /gis/coordinates with empty destination should return 422."""
        response = client.get("/gis/coordinates?destination=")
        assert response.status_code == 422

    def test_suitability_endpoint_sedan_ok(self, client: TestClient):
        """GET /gis/suitability with score 0.1 should return sedan_ok."""
        response = client.get("/gis/suitability?score=0.1")
        assert response.status_code == 200
        data = response.json()
        assert data["vehicle_hint"] == "sedan_ok"
        assert "description" in data

    def test_suitability_endpoint_4x4_required(self, client: TestClient):
        """GET /gis/suitability with score 0.7 should return 4x4_required."""
        response = client.get("/gis/suitability?score=0.7")
        assert response.status_code == 200
        data = response.json()
        assert data["vehicle_hint"] == "4x4_required"

    def test_suitability_endpoint_rejects_score_above_1(self, client: TestClient):
        """Suitability endpoint should reject scores above 1.0."""
        response = client.get("/gis/suitability?score=1.5")
        assert response.status_code == 422

    def test_suitability_endpoint_rejects_score_below_0(self, client: TestClient):
        """Suitability endpoint should reject scores below 0.0."""
        response = client.get("/gis/suitability?score=-0.1")
        assert response.status_code == 422


# ===========================================================================
# STAGE 10 — FLEET MANAGEMENT INTEGRATION
# ===========================================================================

class TestFleetManagementIntegration:
    """
    Tests for the integration between the GIS service and Fleet Management.
    Specifically tests _get_gis_terrain_score() in trip_request_processor.
    """

    def test_gis_terrain_score_called_on_trip_creation(self):
        """
        When a trip is created, the GIS pipeline should be called
        and the terrain_difficulty_score and vehicle_hint should be set.
        """
        from fleet_management.engines.trip_request_processor import create_trip_request
        from fleet_management.models import TripRequestIn
        from datetime import datetime, timedelta

        trip_data = TripRequestIn(
            user_id="U001",
            pickup_location="Ministry of Health, Maseru",
            destination="Maseru Central Hospital",
            trip_date=datetime.now() + timedelta(days=1),
            purpose="Medical consultation",
            passengers=2,
        )

        result = create_trip_request(trip_data)

        assert result["success"] is True
        trip = result["trip"]
        # GIS pipeline should have set these
        assert trip.terrain_difficulty_score is not None
        assert trip.vehicle_hint is not None

    def test_maseru_destination_gets_low_terrain_score(self):
        """
        A trip to Maseru should get a low terrain difficulty score
        (flat/urban terrain → sedan_ok hint).
        """
        from fleet_management.engines.trip_request_processor import create_trip_request
        from fleet_management.models import TripRequestIn
        from datetime import datetime, timedelta

        result = create_trip_request(TripRequestIn(
            user_id="U001",
            pickup_location="Government HQ",
            destination="Maseru Central Office",
            trip_date=datetime.now() + timedelta(days=1),
            purpose="Official business",
            passengers=1,
        ))

        assert result["success"] is True
        assert result["terrain_difficulty_score"] is not None
        assert result["terrain_difficulty_score"] < 0.30
        assert result["vehicle_hint"] == "sedan_ok"

    def test_mokhotlong_destination_gets_high_terrain_score(self):
        """
        A trip to Mokhotlong should get a high terrain difficulty score
        (mountain terrain → 4x4_required hint).
        """
        from fleet_management.engines.trip_request_processor import create_trip_request
        from fleet_management.models import TripRequestIn
        from datetime import datetime, timedelta

        result = create_trip_request(TripRequestIn(
            user_id="U001",
            pickup_location="Government HQ, Maseru",
            destination="Mokhotlong District Hospital",
            trip_date=datetime.now() + timedelta(days=1),
            purpose="Official inspection",
            passengers=1,
        ))

        assert result["success"] is True
        assert result["terrain_difficulty_score"] is not None
        assert result["terrain_difficulty_score"] >= 0.55
        assert result["vehicle_hint"] in ["4x4_required", "specialist_required"]

    def test_gis_failure_defaults_to_safe_score(self):
        """
        If the GIS pipeline fails completely, trip creation should still
        succeed with a safe default score of 0.25.
        """
        from fleet_management.engines.trip_request_processor import create_trip_request
        from fleet_management.models import TripRequestIn
        from datetime import datetime, timedelta

        with patch(
            "gis_service.engines.route_request_processor.resolve_coordinates",
            side_effect=Exception("GIS service unavailable")
        ):
            result = create_trip_request(TripRequestIn(
                user_id="U001",
                pickup_location="Government HQ",
                destination="Maseru Central Office",
                trip_date=datetime.now() + timedelta(days=1),
                purpose="Test trip",
                passengers=1,
            ))

            assert result["success"] is True
            # Should have fallen back to default score
            assert result["trip"].terrain_difficulty_score == pytest.approx(0.25, abs=0.01)

    def test_vehicle_hint_written_to_trip_request(self):
        """
        vehicle_hint on TripRequest should match what the GIS pipeline
        computed based on terrain difficulty score.
        """
        from fleet_management.engines.trip_request_processor import (
            create_trip_request, get_trip
        )
        from fleet_management.models import TripRequestIn
        from datetime import datetime, timedelta

        result = create_trip_request(TripRequestIn(
            user_id="U001",
            pickup_location="Ministry HQ",
            destination="Maseru Central Office",
            trip_date=datetime.now() + timedelta(days=1),
            purpose="Official business",
            passengers=1,
        ))

        trip = get_trip(result["trip"].request_id)
        assert trip is not None
        assert trip.vehicle_hint is not None

        # vehicle_hint must be a valid key in VEHICLE_HINT_MAP
        from fleet_management.models import VEHICLE_HINT_MAP
        assert trip.vehicle_hint in VEHICLE_HINT_MAP