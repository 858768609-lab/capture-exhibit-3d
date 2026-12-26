"""Package a self-contained GLB and a photographic preview into a single offline HTML page."""

import argparse
import base64
import gzip
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import struct
import tempfile
from urllib.parse import quote, urlsplit


ASSETS = Path(__file__).resolve().parents[1] / "assets"


def read_glb(path):
    data = path.read_bytes()
    if len(data) < 28:
        raise ValueError("The GLB is too short.")
    magic, version, size, json_size, tag = struct.unpack_from("<4sIIII", data)
    if magic != b"glTF" or version != 2 or size != len(data) or tag != 0x4E4F534A:
        raise ValueError("Expected a valid GLB 2.0 with an embedded JSON chunk.")
    document = json.loads(data[20:20 + json_size])
    for resource in document.get("buffers", []) + document.get("images", []):
        uri = resource.get("uri")
        if uri and not uri.startswith("data:"):
            raise ValueError(f"The GLB references an external resource: {uri}")
    optional_decoders = {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_texture_basisu"}
    unsupported = optional_decoders.intersection(document.get("extensionsRequired", []))
    if unsupported:
        raise ValueError("Export with ordinary mesh buffers and PNG/JPEG/WebP textures: " + ", ".join(sorted(unsupported)))
    return data


def data_uri(preview):
    data = preview.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        raise ValueError("Use a PNG, JPEG, or WebP photograph or model render as the preview.")
    return "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")


def vector(value, field, direction=False):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{field} must contain three coordinates.")
    numbers = [float(x) for x in value]
    if not all(math.isfinite(x) for x in numbers) or direction and math.hypot(*numbers) == 0:
        raise ValueError(f"Invalid vector in {field}.")
    return numbers


def view_up(value, direction):
    up = vector(value, "up", True)
    # A parallel up vector cannot establish a screen orientation for this view.
    up_length, direction_length = math.hypot(*up), math.hypot(*direction)
    cosine = sum((u / up_length) * (d / direction_length) for u, d in zip(up, direction))
    if abs(cosine) >= 1 - 1e-12:
        raise ValueError("Camera up must not be parallel to its viewing direction.")
    return up


def prepare_views(views):
    """Use GLB world coordinates, with a direction/frame width or a calibrated eye/horizontal FOV."""
    if not isinstance(views, list):
        raise ValueError("Views must be a JSON array.")
    checked = []
    for v in views:
        if not str(v["name"]).strip():
            raise ValueError("Each view needs a label.")
        view = {"name": str(v["name"]), "at": vector(v["at"], "at")}
        if "eye" in v:
            view["eye"] = vector(v["eye"], "eye")
            direction = vector([eye - at for eye, at in zip(view["eye"], view["at"])], "eye minus at", True)
            hfov = float(v["hfov"])
            if not 0 < hfov < 180:
                raise ValueError("Horizontal field of view must be between 0 and 180 degrees.")
            view["hfov"] = hfov
        else:
            direction = view["dir"] = vector(v["dir"], "dir", True)
            width = float(v["width"])
            if not math.isfinite(width) or width <= 0:
                raise ValueError("Each direction-based view needs a positive width.")
            view["width"] = width
        if "up" in v:
            view["up"] = view_up(v["up"], direction)
        checked.append(view)
    if checked:
        checked.insert(1, {"name": "整件", "whole": True})
    return checked


def evidence_url(value, output):
    if not value:
        return ""
    value = str(value)
    if urlsplit(value).scheme.lower() in {"http", "https"}:
        return value
    path = Path(value).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Local evidence must be a file.")
    try:
        return quote(Path(os.path.relpath(path, output.parent)).as_posix(), safe="/")
    except ValueError:  # Separate Windows volumes cannot share a relative path.
        return path.as_uri()


def build(*, glb, preview, output, exhibit_id, name, source="", brand="3D 展件",
          version="实拍模型", front=(0.85, 0.57, 1), front_up=None, views=None, evidence="", evidence_label="实拍对照"):
    model, preview, output = Path(glb).resolve(), Path(preview).resolve(), Path(output).resolve()
    if output.suffix.lower() != ".html" or output in (model, preview):
        raise ValueError("Choose a separate .html file as the output.")
    if not str(exhibit_id).strip() or not str(name).strip():
        raise ValueError("Both exhibit id and display name are required.")
    raw = read_glb(model)
    digest = hashlib.sha256(raw).hexdigest()
    config = {"id": str(exhibit_id), "name": str(name), "source": str(source or ""), "filename": model.name,
              "front": vector(front, "front", True), "views": prepare_views(views if views is not None else []),
              "proof": evidence_url(evidence, output), "proofLabel": str(evidence_label), "sha256": digest}
    if front_up is not None:
        config["frontUp"] = view_up(front_up, config["front"])
    def javascript(filename):
        return re.sub(r"</script", r"<\\/script", (ASSETS / filename).read_text("utf-8"), flags=re.I)

    title = " · ".join(text for text in (str(name), str(version)) if text)
    parts = {"BRAND": html.escape(str(brand)), "VERSION": html.escape(str(version)),
             "NAME": html.escape(str(name)), "TITLE": html.escape(title),
             "DESCRIPTION": html.escape(str(name) + "，可旋转和缩放查看表面纹理。"),
             "CATALOG": json.dumps(config, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"),
             "GLB": base64.b64encode(gzip.compress(raw, compresslevel=6, mtime=0)).decode("ascii"),
             "PREVIEW": data_uri(preview), "RUNTIME": javascript("viewer-runtime.min.js"),
             "APP": javascript("exhibit-viewpoints.js") + "\n" + javascript("viewer-app.js")}
    template = (ASSETS / "viewer.html").read_text("utf-8")
    if set(re.findall(r"@@([A-Z]+)@@", template)) != set(parts):
        raise ValueError("The template and packaging fields do not match.")
    page = re.sub(r"@@([A-Z]+)@@", lambda match: parts[match[1]], template)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=output.parent,
                                     prefix=output.name+".", suffix=".tmp", delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(page)
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("glb", "preview", "output"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--id", required=True, dest="exhibit_id")
    parser.add_argument("--name", required=True)
    parser.add_argument("--source", default="", help="Original photo or video label.")
    parser.add_argument("--brand", default="3D 展件")
    parser.add_argument("--version", default="实拍模型")
    parser.add_argument("--front", nargs=3, type=float, default=[.85,.57,1], metavar=("X","Y","Z"))
    parser.add_argument("--front-up", nargs=3, type=float, metavar=("X","Y","Z"), help="Screen up in GLB world coordinates for the whole view.")
    parser.add_argument("--views", type=Path, help="UTF-8 JSON list with name and at, plus dir/width or eye/hfov. Both forms accept an up vector.")
    parser.add_argument("--evidence", help="Existing local file or HTTP(S) URL, opened only on explicit click.")
    parser.add_argument("--evidence-label", default="实拍对照")
    args = vars(parser.parse_args())
    path = args.pop("views")
    args["views"] = json.loads(path.read_text("utf-8-sig")) if path else []
    print(f'{args["output"]}\nGLB SHA-256 {build(**args)}')


if __name__ == "__main__":
    main()
