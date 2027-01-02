import csv
import io
from typing import Any

from app.modules.analyses.schemas import AnalysisExportResponse
from app.modules.analyses.service import AnalysisResults

CSV_COLUMNS = (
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
)

# A spreadsheet evaluates a cell starting with one of these as a formula;
# analysis names and provenance strings are user/provider controlled, so
# they are neutralised before they reach a CSV cell.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: str) -> str:
    if value.startswith(_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def _bool_text(value: bool) -> str:
    return "true" if value else "false"


def render_json_export(results: AnalysisResults, analysis_body: dict[str, Any]) -> dict[str, Any]:
    contains_synthetic = bool(results.provenance.get("containsSynthetic"))
    return AnalysisExportResponse(
        analysis=analysis_body,
        statistics=results.statistics,
        provenance=results.provenance,
        cells=[
            {
                "cellIndex": cell.cell_index,
                "row": cell.row,
                "column": cell.column,
                "centerLongitude": cell.center_longitude,
                "centerLatitude": cell.center_latitude,
                "meanCelsius": cell.mean_celsius,
                "minCelsius": cell.min_celsius,
                "maxCelsius": cell.max_celsius,
                "heatBand": cell.heat_band,
                "containsSynthetic": contains_synthetic,
                "areaKm2": cell.area_km2,
                "geometry": cell.geometry,
            }
            for cell in results.cells
        ],
    ).model_dump(by_alias=True, mode="json")


def render_csv_export(results: AnalysisResults) -> str:
    provenance = results.provenance
    contains_synthetic = bool(provenance.get("containsSynthetic"))
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    # Comment rows carry the context a bare cell table would lose: which
    # analysis this is, whether any of it is synthetic, and where the data
    # came from. Synthetic labelling travels with the file, not just the UI.
    writer.writerow(["# HeatScope analysis export"])
    writer.writerow(["# analysisId", str(results.analysis.id)])
    writer.writerow(["# analysisName", csv_safe(results.analysis.name)])
    writer.writerow(["# dataMode", csv_safe(str(results.analysis.data_mode))])
    writer.writerow(["# containsSynthetic", _bool_text(contains_synthetic)])
    writer.writerow(["# provenanceProvider", csv_safe(str(provenance.get("provider") or ""))])
    writer.writerow(["# provenanceDataset", csv_safe(str(provenance.get("dataset") or ""))])
    writer.writerow(["# provenanceAttribution", csv_safe(str(provenance.get("attribution") or ""))])
    writer.writerow([])
    writer.writerow(CSV_COLUMNS)
    for cell in results.cells:
        writer.writerow(
            [
                cell.cell_index,
                cell.row,
                cell.column,
                cell.center_longitude,
                cell.center_latitude,
                cell.mean_celsius,
                cell.min_celsius,
                cell.max_celsius,
                csv_safe(cell.heat_band),
                _bool_text(contains_synthetic),
                cell.area_km2,
            ]
        )
    return output.getvalue()
