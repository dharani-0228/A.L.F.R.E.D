# ALFRED local screen understanding setup

ALFRED has three local screen-understanding layers:
- Tesseract OCR reads visible text and estimates its position.
- Windows UI Automation inspects accessible control metadata.
- OpenCV template matching locates known icons from reference images.

## 1. Install the Python dependencies

From the ALFRED project folder, with its virtual environment active:

```powershell
python -m pip install -r requirements-desktop.txt
```

## 2. Install Tesseract OCR

Install the Windows Tesseract OCR application and include English (`eng`)
language data. The Python package is only a connector; the Tesseract
application must also be installed.

If Tesseract is installed in its usual location, run this in PowerShell:

```powershell
$env:TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
```

Change the path if needed. This setting applies only to the current PowerShell
window.

## 3. Add reference icons for visual matching

Place small, clear reference images directly inside:

```text
computer/templates/
```

Supported formats are PNG, JPG, JPEG, and BMP; each file must be 5 MB or
smaller. Use a close crop of the icon, without large surrounding areas. For
example, a file named `save.png` can be searched for by its exact filename.

```python
from computer.visual_detection import find_template_on_screen

result = find_template_on_screen("save.png", threshold=0.88)
print(result)
```

To search only part of the display, provide a rectangle as
`(left, top, width, height)`:

```python
result = find_template_on_screen(
    "save.png",
    threshold=0.88,
    region=(0, 0, 900, 600),
)
print(result)
```

The result includes whether a match passed the threshold, its confidence,
and the estimated bounding box and centre coordinates. A threshold closer to
1.0 is stricter. Start around 0.88 and adjust only after testing.

Important limitations:
- This is reference-image matching, not general object or icon recognition.
- It works best when the on-screen icon looks very similar in size, colour,
  theme, and scale to the saved reference.
- It may miss icons after theme, DPI, resolution, or application changes.
- Repeated similar icons can produce ambiguous matches.
- A match is only a visual suggestion, not proof that clicking it is safe.
- This module does not click, type, save screenshots, or upload images.

## 4. OCR text recognition

The Python functions are in `computer/screen_vision.py`:
- `read_screen_text()` returns individual recognised words.
- `read_screen_layout()` returns words, grouped text lines, average OCR
  confidence, screenshot dimensions, and a combined text string.
- `read_screen_layout_from_image(image, psm=11)` analyses an image already
  captured by another local screen-reading step, avoiding a second capture.
- `find_text_on_screen("Save changes", region=(0, 0, 900, 600))` can limit OCR
  to a region when the relevant part of the display is known.
- `find_text_on_screen("Save changes")` returns matching line locations.

OCR runs locally through Tesseract. Screenshots are held in memory; this
module does not save or upload them. OCR can misread text and its positions
are estimates.

### ALFRED command-line screen commands

After installing the desktop dependencies and Tesseract, use these commands
inside ALFRED:

```text
read screen
find text Save changes
understand screen
```

- `read screen` prints recognised lines with their approximate screen
  coordinates and OCR confidence.
- `find text <phrase>` searches the recognised screen lines and reports
  matching positions.
- All three commands are read-only. They do not click, type, or submit anything.
- `understand screen` captures the screen once and reuses that image for local OCR and known-template matching. It also inspects the active window's accessible control metadata. Each layer reports independently if it is unavailable.
- The combined report checks up to 20 image templates in `computer/templates/` and shows only matches. It does not send the report or screenshot to an AI service.

### ALFRED command-line UI inspection

Use these commands in ALFRED after installing the desktop dependencies:

```text
list windows
inspect active window
inspect window Calculator
```

The first command lists visible titled windows. The other commands inspect
accessible control metadata in the active or named window. They can report
control types, names, enabled state, and approximate positions.

These commands are read-only. They do not click or type, and the inspection
module does not read editable-field contents or expose password controls.
Unnamed Pane/Group/Custom container nodes are hidden by default to reduce
noise. Use inspect_window(..., include_unnamed=True) when debugging the
complete accessibility tree. Some applications provide incomplete
accessibility metadata.

## 5. Windows UI Automation inspection

ALFRED can inspect Windows UI Automation metadata through `pywinauto`.
This can reveal control names, types, enabled state, and screen bounds in
applications that expose accessible information.

```python
from computer.ui_inspection import list_windows, inspect_window

print(list_windows())
print(inspect_window())
print(inspect_window("Calculator"))
```

Privacy and limitations:
- Inspection reads UI metadata locally; it does not click or type.
- Editable-field names are redacted and password controls are skipped.
- It does not read text typed into fields.
- Some applications expose incomplete UI Automation information.
- A detected control is not automatically safe to activate. ALFRED must
  verify the target and obey the user's instruction before a later action.
