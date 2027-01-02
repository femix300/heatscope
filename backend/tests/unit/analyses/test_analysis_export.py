import csv
import io
import uuid
from datetime import UTC, date, datetime
from typing import Any

from app.modules.analyses.export import csv_safe, render_csv_export, render_json_export
from app.modules.analyses.service import AnalysisCellResult, AnalysisResult, AnalysisResults

ANALYSIS_ID = uuid.UUID("7c9e6679-7425-40de-944b-e07fc1f90ae7")


def make_results(name: str = "Ikeja heat check") -> AnalysisResults:
    now = datetime(2027, 1, 2, tzinfo=UTC)
    return AnalysisResults(
        analysis=AnalysisResult(
            id=ANALYSIS_ID,
            name=name,
            area_id=uuid.UUID("9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"),
            status="succeeded",
            stage="completed",
            data_mode="hybrid",
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 7),
            resolution_meters=500,
            retry_count=0,
            error_code=None,
            error_message=None,
            created_at=now,
            updated_at=now,
            started_at=now,
            completed_at=now,
        ),
        statistics={
            "meanCelsius": 31.5,
            "minCelsius": 27.0,
            "maxCelsius": 36.0,
            "cellCount": 1,
            "bandCounts": {"low": 0, "moderate": 1, "high": 0, "veryHigh": 0},
            "heatThresholds": {
                "moderateCelsius": 30.0,
                "highCelsius": 33.0,
                "veryHighCelsius": 36.0,
            },
        },
        provenance={
            "provider": "hybrid",
            "dataMode": "hybrid",
            "dataset": "Open-Meteo Historical Weather API (ERA5) + heatscope-synthetic-v1",
            "retrievedAt": "2027-01-02T00:00:00Z",
            "startDate": "2026-12-01",
            "endDate": "2026-12-07",
            "containsSynthetic": True,
            "sourceResolutionMeters": 25000,
            "syntheticSeed": 42,
            "syntheticVersion": 1,
            "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
            "cacheHit": False,
            "observationCount": 168,
        },
        cells=(
            AnalysisCellResult(
                cell_index=0,
                row=10,
                column=20,
                geometry={
                    "type": "Polygon",
                    "coordinates": [[[3.38, 6.44], [3.39, 6.44], [3.39, 6.45], [3.38, 6.44]]],
                },
                center_longitude=3.385,
                center_latitude=6.445,
                mean_celsius=31.5,
                min_celsius=27.0,
                max_celsius=36.0,
                heat_band="moderate",
                area_km2=0.25,
            ),
        ),
    )


def analysis_body(results: AnalysisResults) -> dict[str, Any]:
    return {
        "id": str(results.analysis.id),
        "name": results.analysis.name,
        "areaId": str(results.analysis.area_id),
        "status": "succeeded",
        "stage": "completed",
        "dataMode": "hybrid",
        "startDate": "2026-12-01",
        "endDate": "2026-12-07",
        "resolutionMeters": 500,
        "retryCount": 0,
        "errorCode": None,
        "errorMessage": None,
        "createdAt": "2027-01-02T00:00:00Z",
        "updatedAt": "2027-01-02T00:00:00Z",
        "startedAt": "2027-01-02T00:00:00Z",
        "completedAt": "2027-01-02T00:00:00Z",
    }


def test_csv_export_carries_context_columns_and_cells() -> None:
    rows = list(csv.reader(io.StringIO(render_csv_export(make_results()))))

    assert rows[0] == ["# HeatScope analysis export"]
    assert ["# analysisId", str(ANALYSIS_ID)] in rows
    assert ["# analysisName", "Ikeja heat check"] in rows
    assert ["# dataMode", "hybrid"] in rows
    assert ["# containsSynthetic", "true"] in rows
    assert ["# provenanceProvider", "hybrid"] in rows
    assert any(
        row[0] == "# provenanceDataset" and "Open-Meteo" in row[1] for row in rows if len(row) > 1
    )
    assert ["# provenanceAttribution", "Weather data by Open-Meteo.com (CC BY 4.0)"] in rows

    header_index = rows.index(
        [
            "cellIndex",
            "row",
            "column",
            "centerLongitude",
            "centerLatitude",
            "meanCelsius",
            "minCelsius",
            "maxCelsius",
            "heatBand",
            "containsSynthetic",
            "areaKm2",
        ]
    )
    assert rows[header_index + 1] == [
        "0",
        "10",
        "20",
        "3.385",
        "6.445",
        "31.5",
        "27.0",
        "36.0",
        "moderate",
        "true",
        "0.25",
    ]


def test_csv_export_neutralises_formula_injection() -> None:
    for dangerous in ("=2+5", "+2+5", "-2+5", "@SUM(A1:A9)", "\t=2+5", "\r=2+5"):
        assert csv_safe(dangerous) == f"'{dangerous}"
    assert csv_safe("Ikeja heat check") == "Ikeja heat check"

    rows = list(csv.reader(io.StringIO(render_csv_export(make_results(name="=cmd|' /C calc'!A0")))))
    assert ["# analysisName", "'=cmd|' /C calc'!A0"] in rows
    # No cell anywhere in the file starts with a formula trigger.
    for row in rows:
        for cell in row:
            assert not cell.startswith(("=", "+", "@"))


def test_json_export_is_the_document_not_the_envelope() -> None:
    results = make_results()
    body = render_json_export(results, analysis_body(results))

    assert set(body) == {"analysis", "statistics", "provenance", "cells"}
    assert body["analysis"]["id"] == str(ANALYSIS_ID)
    assert body["analysis"]["name"] == "Ikeja heat check"
    assert body["statistics"]["cellCount"] == 1
    assert body["provenance"]["containsSynthetic"] is True
    assert body["provenance"]["attribution"] == "Weather data by Open-Meteo.com (CC BY 4.0)"
    assert body["cells"] == [
        {
            "cellIndex": 0,
            "row": 10,
            "column": 20,
            "centerLongitude": 3.385,
            "centerLatitude": 6.445,
            "meanCelsius": 31.5,
            "minCelsius": 27.0,
            "maxCelsius": 36.0,
            "heatBand": "moderate",
            "containsSynthetic": True,
            "areaKm2": 0.25,
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[3.38, 6.44], [3.39, 6.44], [3.39, 6.45], [3.38, 6.44]]],
            },
        }
    ]
