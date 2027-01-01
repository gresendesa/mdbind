# Backup of a Memory Server

If the machine of the server is lost, a copy brings back the same projects, people, and history on another one. You can
make copies by hand, or let a container send one to S3 each hour.

## What a copy has

| In the copy | Not in the copy |
| --- | --- |
| Projects, with their whole history, and who created each one | Search indexes: they are built again |
| Members, and tokens as digests: the tokens that people have go on working | Passwords and keys of the remote repositories: the restoration says which ones are missing |
| Addresses of the remote repositories, and templates of the administrator | The sign-in provider, such as Keycloak: it needs a backup of its own |
| Options of `mdb serve`, recorded each time that it starts (since 1.8.0) | Files that MdBind does not know: the copy warns about each one |

A copy has names, emails, and every memory, and is not encrypted. Keep it private. In the container, restic encrypts it
before it leaves the machine.

## By hand

```bash
mdb serve backup create --data ~/.mdb-server --out ~/copy   # the server can stay on
mdb serve backup check ~/copy                               # can it be restored?
mdb serve backup restore ~/copy --data ~/new-server         # only to an empty folder
```

The copy is complete or does not exist. If one project is damaged, the command says which one and copies nothing.

Do not copy the data folder with `cp` or `rsync` while the server is on: a write in the middle can leave a project without
part of its history.

## Each hour, to S3

The container is in [`deploy/backup`](../deploy/backup), in the repository of MdBind. It needs Docker with Compose, and a
copy of the repository. It reads the data folder without changing it, and opens no port.

1. **The place and the access.** With an administrator profile of the AWS CLI:

   ```bash
   cd deploy/backup
   AWS_PROFILE=bootstrap AWS_REGION=us-east-1 ENVIRONMENT=production ./aws-setup.sh plan   # changes nothing
   ./aws-setup.sh create   # with the same settings: a private bucket, and a user that reaches only its folder
   ./aws-setup.sh key      # the key of that user, in secrets/
   ./credentials-bundle.sh password   # the password of the copies, in secrets/
   ```

2. **The settings.** Copy `.env.example` to `.env`, and write the data folder and the address that `plan` showed.
   With the usual Docker, `BACKUP_USER` is the owner of the data folder, such as `1000:1000`. With rootless Docker, leave `0:0`.

3. **The bundle.** One file with all that opens the copies. **Without it, a lost machine means lost copies.**

   ```bash
   ./credentials-bundle.sh create ~/bundle.txt   # keep it in a vault, and then delete the file
   ```

4. **Start.** `init` is only for the first time.

   ```bash
   docker compose build
   docker compose run --rm backup init
   docker compose run --rm backup once
   docker compose up -d
   ```

| Setting in `.env` | Default |
| --- | --- |
| `BACKUP_INTERVAL_SECONDS`, and `BACKUP_RETRY_SECONDS` after a failure | 3600, 300 |
| `RESTIC_KEEP_HOURLY`, `_DAILY`, `_WEEKLY`, `_MONTHLY`: how many copies stay | 24, 7, 4, 12 |

To see the copies: `docker compose run --rm backup list`. To read the repository and the last copy whole: `... backup check`.

## When the last copy is old

Each page of the dashboard warns when the last copy has more than 6 hours, and, in a team server, when there is none.
`mdb serve --backup-warning 48` changes the limit, and `0` turns it off. In a terminal:

```bash
mdb serve backup status --data ~/.mdb-server   # ends with 1 when the copy is old
docker compose logs --tail 50                  # why, in deploy/backup
```

If you copy with another program, write the moment of each good copy, and the dashboard will know it:
`date -u +%FT%TZ > ~/.mdb-server/backup/last-success`.

## On a new machine

1. Install Docker and the same version of MdBind, or a newer one, and get a copy of its repository.
2. Bring the bundle from the vault, and create the folder of the new server:

   ```bash
   cd deploy/backup
   mkdir -p ~/new-server/backup
   ./credentials-bundle.sh install ~/bundle.txt ~/new-server
   docker compose build
   docker compose run --rm -v ~/new-server:/restore backup restore
   ```

   `restore` takes the last copy. For an older one, write its ID after it; `list` shows them.
3. Start the server with the command that the restoration shows, and with the folder of this machine after `--data`.
4. Install again the credentials that it says are missing. Start the sign-in provider and the address of the server.
5. Start the copies again with `docker compose up -d`, **only when the old server no longer runs**: both would write in the
   same place.

**Try this before you need it**, and then again from time to time. A copy that was never restored is only a hope.

If a project has a [remote repository](../README.md), it may have work that is newer than the copy. The server then
reports that they diverged, and overwrites nothing. In this case, recover that project with `mdb serve remote clone`.

## Good to know

- What was written after the last copy is lost: up to one hour.
- Whoever controls the machine of the server can delete the copies. The bucket keeps what was deleted for 90 days, and only
  the administrator of AWS can bring it back or remove it.
- The container never creates the repository by itself. If it says that the repository does not open, check the address first.
