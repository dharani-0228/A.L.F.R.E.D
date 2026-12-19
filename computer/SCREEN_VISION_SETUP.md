# ALFRED local screen understanding setup

ALFRED's screen reader uses Tesseract OCR to recognise visible text locally.
The Python package (`pytesseract`) is only a connector; the separate
Tesseract OCR application must also be installed on Windows.

## 1. Install the Python dependencies

From the ALFRED project folder, with its virtual environment active:

```powershell
python -m pip install -r requirements-desktop.txt
```

## 2. Install Tesseract OCR

Install the Windows Tesseract OCR application and include English (`eng`)
language data.

## 3. Configure the executable path

If Tesseract is installed in its usual location, run this in PowerShell:

```powershell
$env:TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
```

Change the path if you installed it elsewhere. This setting applies only to
the current PowerShell window.

## What ALFRED can understand

- Recognise visible words and their confidence scores.
- Group words into readable lines and estimate each line's bounding box.
- Find a phrase such as `Save changes`, even when it contains multiple words.
- Read the whole screen or a selected rectangular region.
- Filter out low-confidence OCR results when needed.

The Python functions are in `computer/screen_vision.py`:
- `read_screen_text()` returns individual recognised words.
- `read_screen_layout()` returns words and grouped text lines.
- `find_text_on_screen("Save changes")` returns matching line locations.

## Privacy and safety

- OCR runs locally through Tesseract.
- Screenshots are held in memory; this module does not save them or upload them.
- OCR positions are estimates. Text near a button does not prove the button is
  clickable, and OCR can misread text.
- This module only identifies text. It does not click, type, or make decisions.
  A later action layer must verify the target and follow the user's instruction.

## Windows UI element inspection

ALFRED can also inspect Windows' built-in UI Automation metadata through
`pywinauto`. This can reveal control names, types, enabled state and screen
bounds in applications that expose accessible UI information.

Install the updated optional dependencies using the command above. No separate
Windows UI Automation service needs to be installed; this uses Windows'
accessibility interfaces.

Python examples:

```python
from computer.ui_inspection import list_windows, inspect_window

# Show visible window titles.
print(list_windows())

# Inspect the currently active window.
print(inspect_window())

# Inspect a specific window by its exact title (case-insensitive).
print(inspect_window("Calculator"))
```

Privacy and limitations:
- This feature reads UI metadata locally; it does not click or type.
- Editable-field names are redacted and password controls are skipped.
- It does not read the contents typed into fields.
- Some applications expose incomplete UI Automation information.
- Results are limited to a maximum number of controls to avoid huge output.
- A detected control is not automatically safe to activate. ALFRED must
  verify the target and obey the user's instruction before a later action.
