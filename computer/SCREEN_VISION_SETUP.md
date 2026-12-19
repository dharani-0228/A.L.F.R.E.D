# ALFRED local screen OCR setup

ALFRED's screen text reader uses Tesseract OCR locally. The Python package
(`pytesseract`) is only a connector; the separate Tesseract OCR application
must also be installed on Windows.

## 1. Install the Python dependencies

From the ALFRED project folder, with its virtual environment active:

```powershell
python -m pip install -r requirements-desktop.txt
```

## 2. Install the Tesseract OCR application

Install the Windows Tesseract OCR application and include the English
(`eng`) language data. This is a separate installation from Python.

## 3. Tell ALFRED where Tesseract is

If Tesseract is installed in its usual location, run this in PowerShell:

```powershell
$env:TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
```

If it is installed somewhere else, change the path to the actual
`tesseract.exe` location. This command applies to the current PowerShell
window; it does not permanently change Windows settings.

## Privacy and limits

- OCR runs on the local computer through Tesseract.
- Screen captures are held in memory by ALFRED; this module does not save
  them or upload them to a cloud service.
- OCR reads visible text and approximate word positions. It does not yet
  understand what a button does, identify icons reliably, or decide what
  action to take.
- Text recognition can make mistakes. ALFRED should verify a target before
  clicking it.
