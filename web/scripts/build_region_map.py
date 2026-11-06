"""Карта субъектов РФ для выбора региона в кабинете: src/assets/russia-regions.json.

Запуск (один раз, когда меняются контуры), нужны numpy и shapely 2.1:
    python -X utf8 web/scripts/build_region_map.py regions.geojson new_regions.geojson regions.sql

- regions.geojson – 85 субъектов из OpenStreetMap, данные на 2021 год:
  https://github.com/hairymax/offline_russia_plotly/blob/main/data/russia_regions.geojson
  (собран из https://github.com/timurkanaz/Russia_geojson_OSM);
- new_regions.geojson – ДНР, ЛНР, Запорожская и Херсонская области из OpenStreetMap через Nominatim:
  https://nominatim.openstreetmap.org/lookup?osm_ids=R71973,R71971,R71980,R71022&format=geojson&polygon_geojson=1
- regions.sql – миграция со справочником regions (db/migrations/20261107000001_regions_scores_topics.sql):
  из нее берутся коды субъектов.

Данные © участники OpenStreetMap, лицензия ODbL 1.0. Подпись об этом показывается под картой.

Контуры переводятся в равновеликую коническую проекцию Альберса для России (центральный меридиан 100°,
параллели 52° и 64°), Чукотка за 180-м меридианом сдвигается на +360°. Упрощаются вместе (coverage_simplify):
общая граница соседей упрощается одинаково, щелей между регионами нет. Мелкие острова отбрасываются.
В файл идут код региона, его рамка, центр (точка внутри самой большой части, дальше всего от ее границ:
туда ставятся точки новостей на карте главной) и путь SVG.
"""

import json
import re
import sys
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon, shape
from shapely.ops import polylabel

WIDTH = 1000
# допуск упрощения и самый мелкий остров, в пикселях карты шириной WIDTH
TOLERANCE = 0.6
MIN_PART_AREA = 3.0
OUTPUT = Path(__file__).resolve().parents[1] / "src" / "assets" / "russia-regions.json"

LON0, LAT1, LAT2 = np.radians(100), np.radians(52), np.radians(64)
N = (np.sin(LAT1) + np.sin(LAT2)) / 2
C = np.cos(LAT1) ** 2 + 2 * N * np.sin(LAT1)

# названия в контурах OSM, которые не совпадают со справочником regions
ALIASES = {
    "кемеровская область": "кемеровская область - кузбасс",
    "донецкая область": "донецкая народная республика",
    "луганская область": "луганская народная республика",
}


def norm(name: str) -> str:
    name = re.sub(r"\s*[—–-]\s*", " - ", name.lower().replace("ё", "е")).strip()
    return ALIASES.get(name, name)


def albers(coords: np.ndarray) -> np.ndarray:
    lon, lat = coords[:, 0], coords[:, 1]
    lon = np.where(lon < 0, lon + 360, lon)
    rho = np.sqrt(C - 2 * N * np.sin(np.radians(lat))) / N
    theta = N * (np.radians(lon) - LON0)
    return np.column_stack([rho * np.sin(theta), -rho * np.cos(theta)])


def parts(geometry) -> list[Polygon]:
    if isinstance(geometry, Polygon):
        return [geometry]
    if isinstance(geometry, MultiPolygon):
        return list(geometry.geoms)
    return [part for item in getattr(geometry, "geoms", []) for part in parts(item)]


def svg_path(polygon: Polygon) -> str:
    rings = [polygon.exterior, *polygon.interiors]
    return "".join("M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in ring.coords[:-1]) + "Z" for ring in rings)


def main() -> None:
    old, new, sql = sys.argv[1:4]
    features = json.load(open(old, encoding="utf-8"))["features"]
    for feature in json.load(open(new, encoding="utf-8"))["features"]:
        feature["properties"]["region"] = feature["properties"]["display_name"].split(",")[0]
        features.append(feature)
    codes = {norm(name): code for code, name in re.findall(r"\('(\d\d)', '([^']+)', '[^']+'\)", Path(sql).read_text(encoding="utf-8"))}

    names, geometries = [], []
    for feature in features:
        name = norm(feature["properties"]["region"])
        if name not in codes:
            raise SystemExit(f"нет в справочнике regions: {feature['properties']['region']}")
        names.append(codes[name])
        # make_valid может вернуть набор из многоугольников и линий: остаются только многоугольники
        valid = shapely.make_valid(shapely.transform(shape(feature["geometry"]), albers))
        geometries.append(MultiPolygon(parts(valid)))
    missing = sorted(set(codes.values()) - set(names))
    if missing:
        raise SystemExit(f"нет контуров у регионов: {missing}")

    # в пиксели карты: шириной WIDTH, ось y вниз
    minx, miny, maxx, maxy = shapely.total_bounds(geometries)
    scale = WIDTH / (maxx - minx)
    height = round((maxy - miny) * scale)
    geometries = [
        shapely.transform(geometry, lambda xy: np.column_stack([(xy[:, 0] - minx) * scale, (maxy - xy[:, 1]) * scale]))
        for geometry in geometries
    ]
    try:
        simplified = shapely.coverage_simplify(geometries, TOLERANCE)
    except shapely.errors.GEOSException as exc:
        print(f"coverage_simplify не справился ({exc}), упрощаю регионы по отдельности")
        simplified = [shapely.simplify(geometry, TOLERANCE, preserve_topology=True) for geometry in geometries]

    regions, points = [], 0
    for code, geometry in zip(names, simplified):
        polygons = [polygon for polygon in parts(geometry) if not polygon.is_empty]
        largest = max(polygons, key=lambda polygon: polygon.area)
        kept = [polygon for polygon in polygons if polygon.area >= MIN_PART_AREA or polygon is largest]
        points += sum(len(polygon.exterior.coords) for polygon in kept)
        box = MultiPolygon(kept).bounds
        center = polylabel(largest, tolerance=0.5)
        regions.append({
            "code": code,
            "box": [round(value, 1) for value in box],
            "c": [round(center.x, 1), round(center.y, 1)],
            "area": round(sum(polygon.area for polygon in kept)),
            "d": "".join(svg_path(polygon) for polygon in kept),
        })
    # мелкие регионы рисуются поверх крупных: Москва поверх Московской области
    regions.sort(key=lambda region: -region["area"])
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps({"width": WIDTH, "height": height, "regions": regions}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"{len(regions)} регионов, {points} точек, {OUTPUT.stat().st_size // 1024} КБ: {OUTPUT}")


if __name__ == "__main__":
    main()
