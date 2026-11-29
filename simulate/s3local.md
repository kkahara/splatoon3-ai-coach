# Local 8774 site

Isolated public site. It does not read the repository `.env` and it does not use the Docker site on port 8770.

Docker Desktop has to be running:

```bash
open -a Docker
```

Backend container (Postgres on `127.0.0.1:55461`, plus the Mailpit inbox). Data is kept across restarts:

```bash
/private/tmp/s3local/s3local.sh db
```

Website, in a second terminal. This stays in the foreground:

```bash
/private/tmp/s3local/s3local.sh site
```

- Site: http://127.0.0.1:8774
- Mail: http://127.0.0.1:8028

Stop the database and Mailpit containers:

```bash
/private/tmp/s3local/s3local.sh stop
```
