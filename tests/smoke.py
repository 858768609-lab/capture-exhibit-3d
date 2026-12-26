"""Exercise the CLI tools using a synthetic, calibrated square in a temporary directory."""
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def run_test(root, blender):
    def run(script, *args):
        subprocess.run([sys.executable, SCRIPTS / script, *args], cwd=root, check=True)

    def save(name, value):
        (root / name).write_text(json.dumps(value), encoding="utf-8")

    def load(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    # Pixel-space corners are (16,16) and (80,80). Winding faces the camera.
    v = np.array([[-1, -1, 0], [-1, 1, 0], [1, 1, 0], [1, -1, 0]], dtype="f4")
    f = np.array([[0, 1, 2], [0, 2, 3]], dtype="i4")
    np.savez(root / "mesh.npz", v=v, f=f)
    np.savez(root / "atlas.npz", corners=(v[f, :2] + 1) / 2)
    save("camera.json", dict(width=96, height=96, R=np.eye(3).tolist(), t=[0, 0, 2],
                             K=[[64, 0, 48], [0, 64, 48], [0, 0, 1]]))
    mask = np.zeros((96, 96), dtype="uint8")
    mask[16:81, 16:81] = 255
    Image.fromarray(mask).save(root / "mask.png")
    rgb = np.zeros((96, 96, 3), dtype="uint8")
    rgb[16:81, 16:81] = [160, 85, 38]
    rgb[32:40, 32:40] = [25, 75, 200]
    Image.fromarray(rgb).save(root / "photo.png")
    spec = dict(geometry="mesh.npz", uv="atlas.npz", uv_origin="top")
    save("views.json", dict(**spec, depth_tolerance=0.002, views=[
        dict(camera="camera.json", photo="photo.png", valid="mask.png")]))
    run("check_silhouette.py", "--mesh", "mesh.npz", "--camera", "camera.json",
        "--observed", "mask.png", "--out", "edges")
    assert load("edges/scores.json")["iou"] == 1.0
    run("bake_registered.py", "views.json", "--out", "bake", "--size", "64")
    baked = np.array(Image.open(root / "bake/color.png"))
    assert np.allclose(baked[19, 19], [25, 75, 200], atol=1)
    assert np.allclose(baked[45, 45], [160, 85, 38], atol=1)
    run("surface_coverage.py", "--mesh", "mesh.npz", "--uv", "atlas.npz",
        "--uv-origin", "top", "--confidence", "bake/registered.png", "--out", "coverage.json")
    assert load("coverage.json")["mean_registered_photo_weight"] > 0.9
    if not blender:
        print("Core checks passed. Provide --blender to include export and viewer checks.")
        return

    def bpy(script, *args):
        subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1",
                        "-P", SCRIPTS / script, "--", *args], cwd=root, check=True)

    save("surface.json", dict(**spec, name="Square", materials=[
        dict(name="Sample", base_color="bake/color.png")]))
    bpy("package_surface.py", "surface.json", "--out", "export")
    for ext in ("blend", "glb"):
        model = f"export/Square.{ext}"
        bpy("review_model.py", model, "--out", ext)
        report = load(f"{ext}/review.json")
        assert report["triangles"] == 2 and report["images"]
        assert report["sha256"] == hashlib.sha256((root / model).read_bytes()).hexdigest()
    run("build_offline_viewer.py", "--glb", "export/Square.glb", "--preview", "photo.png",
        "--output", "viewer.html", "--id", "demo", "--name", "Square")
    html = (root / "viewer.html").read_text(encoding="utf-8")
    encoded = re.search(r'<script id="modelData"[^>]*>([^<]+)</script>', html)[1]
    assert gzip.decompress(base64.b64decode(encoded)) == (root / "export/Square.glb").read_bytes()
    print("Core, Blender and HTML packaging checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", help="Blender executable name or absolute path")
    with TemporaryDirectory() as folder:
        run_test(Path(folder), parser.parse_args().blender)
