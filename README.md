# Vector Studio

A small desktop app that turns a picture into a clean SVG:

**Open image → Remove background → Pick a mode → Convert to SVG → Export.**

## Run

```powershell
python -m pip install -r requirements.txt
python main.py
```

## Notes

- Supported input: PNG, JPG, JPEG, WEBP.
- Background removal runs locally with `rembg`. The first removal downloads the
  U2Net model once (about 176 MB), then it is cached for later runs.
- **Black & White** uses the threshold slider plus optional noise removal and
  edge smoothing.
- **Detail** controls how many small shapes VTracer keeps.
- SVG exports contain real `<path>` elements, never an embedded raster image.
- Drag and drop works when `tkinterdnd2` is installed.
