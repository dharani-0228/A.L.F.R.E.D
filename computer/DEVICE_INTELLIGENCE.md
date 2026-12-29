# ALFRED Device Intelligence — Stage 1

## What this module does

Device Intelligence creates a local catalogue of accessible files, folders, and
installed applications. It is a catalogue of metadata, not a copy of the files.

For each file, ALFRED records the full path, name, extension, size, and
modification time. For folders, it records the full path and name. For
applications, it records the Start Menu shortcut or Windows registered app ID.

The catalogue is stored in data/device_index.db, using SQLite. The database
is local to this ALFRED installation and is covered by the repository's
data/ ignore rule.

## Beginner explanation

Think of a library:

- The scanner is the librarian who walks through the shelves.
- Each file or folder is one book or shelf location.
- The SQLite database is the library catalogue.
- Search reads the catalogue instead of walking the laptop again.

A filename is not a unique identity. Two items can both be called report.pdf,
so ALFRED keeps their full paths and metadata. A search can then show each
location, size, and modification time. This stage groups repeated names; it
does not claim that two files have identical contents. Content-hash comparison
can be added later as a separate, opt-in operation.

## Safety and coverage

This first version only reads filesystem metadata. It does not read document
contents, modify files, move files, rename files, or delete files. It does not
follow symbolic links or Windows junctions.

It reuses ALFRED's existing local-drive policy and protected-folder rules.
Windows system folders, Program Files, ProgramData, AppData, hidden folders,
development caches, and likely credential/secret names are excluded. The
current default drive discovery is limited to available fixed C: and D: drives;
removable, mapped, or other drive letters are not included yet.

If Windows denies access to part of a drive, the scan is marked partial. ALFRED
keeps older records for that root instead of assuming inaccessible files were
deleted. Deleted-path records are removed only after a successful complete scan
of their root.

The first scan can take a while because it has to visit the eligible folders.
Later scans update the same database. This stage does not yet run automatically
in the background; automatic incremental monitoring and voice/chat integration
are later stages.

## Run it from PowerShell

Run these commands from the ALFRED project folder with its virtual environment
activated:

    # Build or refresh the local catalogue
    python -m computer.device_index scan

    # See the number of indexed files, folders, and applications
    python -m computer.device_index status

    # Search for a filename or part of a path
    python -m computer.device_index search report.pdf

    # List all exact same-name files
    python -m computer.device_index same-name report.pdf --kind file

    # Group filenames that occur in multiple folders
    python -m computer.device_index duplicates --kind file

    # List or search installed applications
    python -m computer.device_index apps
    python -m computer.device_index apps "visual studio"

same-name and duplicates are useful when several files share a filename.
Use the full path shown in the result to identify the one you mean.

## What comes next

1. Connect this catalogue to ALFRED's shared command processor so typed and
   spoken requests can search it.
2. Add safe open/reveal actions that ask a question when results are ambiguous.
3. Add configurable scan roots for other internal drives and user-approved
   removable drives.
4. Add optional content-hash duplicate checking and a user-approved organizer.
