import subprocess


# Applications ALFRED is currently allowed to open.
# Add applications here only when you want to authorise them.
APPROVED_APPLICATIONS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "file explorer": "explorer.exe",
}


def open_application(application_name: str) -> str:
    """Open an application from ALFRED's approved application list."""

    if not isinstance(application_name, str) or not application_name.strip():
        return "Please provide an application name."

    name = application_name.strip().lower()
    executable = APPROVED_APPLICATIONS.get(name)

    if executable is None:
        return f"Sorry, {application_name} is not an approved application."

    try:
        # Passing a list (without shell=True) avoids interpreting the name
        # as a PowerShell or command-prompt command.
        subprocess.Popen([executable])
        return f"Opening {name}."

    except OSError as error:
        return f"Could not open {name}: {error}"
