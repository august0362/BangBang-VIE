"""Package the Garage portraits and halo for the standalone exhibition.

Run with Pillow installed: python tools/build_tank_showcase.py
"""

import json
from functools import cache
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
ENTRY = ROOT / "client/dist/entry"
CELL = 304
COLUMNS = 4
EXHIBITS = {
    10000019: [(103, "70dcff"), (10101, "f3bd57"), (10102, "be91ff"), (10687, "ff7762")],
    10000001: [(123, "ff895b"), (10121, "f2cc87"), (10123, "82edfe"), (10125, "758dff")],
    10000003: [(113, "78edc1"), (10111, "fc9ac5"), (10715, "83ddff"), (10699, "fbac74")],
    10000008: [(143, "ff646a"), (10141, "ed8bb7"), (144, "7ed4ff"), (145, "b197f5")],
    10000038: [(233, "ff9463"), (10181, "67ddff"), (234, "ffb06b"), (10380, "80f77d")],
    10000077: [(593, "82e8bb"), (10641, "ba82ff"), (10642, "eac076"), (595, "72deff")],
    10000049: [(343, "ffcc66"), (344, "86d4ff"), (10628, "ff8264"), (10629, "bba2ff")],
    10000056: [(393, "e6bd66"), (10602, "7de4ae"), (10625, "ff7e68"), (395, "79d5ff")],
    10000065: [(473, "74e7e6"), (10610, "83deaa"), (474, "af9cff"), (475, "ff9ac7")],
    10000104: [(826, "90d5ff"), (827, "eac478"), (828, "b799ff")],
    10000037: [(223, "9de581"), (224, "ffb574"), (225, "7edaff"), (10700, "bda1ff")],
    10000072: [(543, "b89bff"), (544, "72dfff"), (10670, "ffb278"), (10671, "f186b5")],
    10000042: [(273, "ffb666"), (274, "7cdaff"), (275, "ffde7c")],
    10000064: [(463, "83d8ff"), (10608, "ff775e"), (10646, "cd8bff")],
    10000087: [(691, "69dfff"), (693, "a5e1ff"), (10672, "ffca76"), (10673, "ff8261")],
}


def catalog(name):
    return json.loads((ASSETS / "html5" / f"{name}.json").read_text(encoding="utf-8"))


@cache
def source_image(url):
    with Image.open(ASSETS / url.lstrip("/")) as image:
        return image.convert("RGBA")


def frames_from_sequence(sequence, assets):
    images = []
    for frame in sequence["frames"]:
        canvas = Image.new("RGBA", (640, 640))
        if not frame.get("empty"):
            url = frame.get("url")
            if url is None:
                page = sequence["pages"][frame["page"]]
                url = assets[page["assetRef"]]["url"]
            x, y = frame["sx"], frame["sy"]
            image = source_image(url).crop((x, y, x + frame["w"], y + frame["h"]))
            canvas.alpha_composite(image, (160 + round(frame["offsetX"]), 160 + round(frame["offsetY"])))
        images.append(canvas)
    return images


def union_bounds(images):
    bounds = [bounds for image in images if (bounds := image.getbbox())]
    return (
        min(b[0] for b in bounds), min(b[1] for b in bounds),
        max(b[2] for b in bounds), max(b[3] for b in bounds),
    )


def write_sheet(portrait, assets, output):
    if animation := portrait.get("animation"):
        frames = frames_from_sequence(animation, assets)
        step = animation["frameMs"]
    else:
        frames = [source_image(portrait["asset"]["url"])]
        step = 1000
    box = union_bounds(frames)
    width, height = box[2] - box[0], box[3] - box[1]
    fit = (CELL - 10) / max(width, height)
    size = (round(width * fit), round(height * fit))
    unique = {}
    sequence = []
    for frame in frames:
        cropped = frame.crop(box)
        key = cropped.tobytes()
        if key not in unique:
            unique[key] = (len(unique), cropped.resize(size, Image.Resampling.LANCZOS))
        sequence.append(unique[key][0])

    sheet = Image.new("RGBA", (min(COLUMNS, len(unique)) * CELL, ((len(unique) - 1) // COLUMNS + 1) * CELL))
    for index, frame in unique.values():
        x = index % COLUMNS * CELL + (CELL - size[0]) // 2
        y = index // COLUMNS * CELL + (CELL - size[1]) // 2
        sheet.paste(frame, (x, y))
    sheet.save(output, lossless=len(unique) == 1, quality=91, method=4)
    return {"frames": sequence if len(unique) > 1 else [0], "step": step}


def write_halo(presentation, output):
    sequence = presentation["halos"]["5500005"]["surface"]
    frames = frames_from_sequence(sequence, {})
    bounds = union_bounds(frames)
    frames = [image.crop(bounds) for image in frames]
    frames[0].save(output / "halo.webp", save_all=True, append_images=frames[1:],
                   duration=round(sequence["frameMs"]), loop=0, quality=84)
    frames[0].save(output / "halo-still.webp", quality=88)


def main():
    original = catalog("m7_robo_ui_catalog")["portraits"]
    newer = catalog("m81335_skins_catalog")
    portraits = {**original, **newer["ui"]["portraits"]}
    garage = catalog("m8_garage_catalog")
    names = catalog("tank_catalog")
    item_lookup = {
        (skin["tankId"], skin["externalId"]): garage["items"][str(skin["itemId"])]["name"]
        for skin in garage["skins"] if skin["ready"]
    }
    for skin in newer["ui"]["skins"]:
        item = newer["ui"]["items"].get(str(skin["itemId"]))
        if item:
            item_lookup[(skin["tankId"], skin["externalId"])] = item["name"]
    output = ENTRY / "portraits-v1"
    output.mkdir(exist_ok=True)
    tanks = []
    for tank_id, choices in EXHIBITS.items():
        looks = []
        for index, (external_id, color) in enumerate(choices):
            source = portraits[str(external_id)]
            timing = write_sheet(source, newer["assets"], output / f"{external_id}.webp")
            name = "Nguyên bản" if index == 0 else item_lookup[(tank_id, external_id)]
            looks.append({"id": external_id, "name": name, "color": f"#{color}", **timing})
        tanks.append({"id": tank_id, "name": names[str(tank_id)]["name"], "looks": looks})

    manifest = {"cell": CELL, "columns": COLUMNS, "tanks": tanks}
    (output / "catalog.json").write_text(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    write_halo(catalog("m83_presentation_catalog"), output)
    stage = catalog("m8_ui_catalog")["assets"]["garage.tankStage"]["url"]
    source_image(stage).save(ENTRY / "garage-stage.webp", lossless=True)
    print(f"{len(tanks)} tanks, {sum(len(tank['looks']) for tank in tanks)} looks")


if __name__ == "__main__":
    main()
