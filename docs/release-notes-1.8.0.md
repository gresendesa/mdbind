# MdBind 1.8.0

A backup of the whole server: if its machine is lost, another one starts with the same projects, people, and history.

Nothing changes in the memories, in `mdb` for local files, or in the commands that agents use.

## New

- **Copy and restore:** `mdb serve backup create`, `check`, and `restore`. The server can stay on during the copy, and a
  restoration writes only to an empty folder and checks what it wrote.
- **Each hour, to S3:** a container in `deploy/backup`, with restic. The copies are encrypted before they leave the machine, and
  the old ones are removed. It comes with the scripts that prepare AWS and the file of credentials for your vault.
- **Warning:** the dashboard shows when the last copy is old, and `mdb serve backup status` says it in a terminal.

See [the guide to the backup](backup.md).

## Changed

- `mdb serve` records its options in `server.json`, in the data folder, so that a copy knows how to start the server again. It
  also creates the folder `backup/` there.
- A team server without any backup shows a warning to those who sign in to the dashboard. `--backup-warning 0` turns it off.

## Good to know

- The sign-in provider and the credentials of remote repositories are not in the copy.
- The data folder of 1.7.0 works without changes, and 1.7.0 opens it again.
