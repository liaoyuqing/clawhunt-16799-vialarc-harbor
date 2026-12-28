# Third-party components and licences

VialArc's own material (task text, legacy LIS, Elixir services, reference
solution, grading suite, seeds and documentation) is original work released
under Apache-2.0 (see `LICENSE`). It is synthetic and may be used for AI
training, evaluation, modification and redistribution.

The following unmodified third-party components are used. Container images
run as separate processes; their source is not copied into this repository.
Exact versions and digests are also recorded in `sbom.json`.

| Component | Version | Licence | Source | Digest (sha256) | Use |
| --- | --- | --- | --- | --- | --- |
| Elixir official image | 1.17.3 | Apache-2.0 | https://hub.docker.com/_/elixir | 230d6d952c8fbae32161c5306f1bb4b20114ead71a2eefef48d27c14665c653a | main runtime |
| PHP official image | 8.1-cli | PHP-3.01 | https://hub.docker.com/_/php | 76e563191d1ade120313a8736df24154d21da5155c0756f147c0b01bd19d9087 | legacy LIS runtime |
| MySQL official image | 8.0.40 | GPL-2.0-only | https://hub.docker.com/_/mysql | d58ac93387f644e4e040c636b8f50494e78e5afc27ca0a87348b2f577da2b7ff | legacy database (separate container) |
| PostgreSQL official image | 16.10-bookworm | PostgreSQL | https://hub.docker.com/_/postgres | 38471f330eb885e04de130b768d6db4e10469e2311879c7e5c699f6d2d8a1c74 | target database |
| postgrex (Hex) | 0.23.1 | Apache-2.0 | https://hex.pm/packages/postgrex | lock checksum 1b818b4441a44fc96fb3490e218cd7198b47d0dd65d822083767d259b7185104 | PostgreSQL driver |
| db_connection (Hex) | 2.10.3 | Apache-2.0 | https://hex.pm/packages/db_connection | lock checksum 9d641d9cb56ed7cd03d0f5520b64f023f8c9a2531944991c952aa38e8afd5405 | connection pooling |
| decimal (Hex) | 3.2.1 | Apache-2.0 | https://hex.pm/packages/decimal | lock checksum 32ac83ab7c5e4d6f023886f95c68679d867d688fda3b3ce943f1c02b7397773a | numeric support |
| jason (Hex) | 1.4.5 | Apache-2.0 | https://hex.pm/packages/jason | lock checksum 2e3a008590b0b8d7388c20293e9dcc9cf3e5d642fd2a114e4cbbb52e595d940a | JSON codec |
| telemetry (Hex) | 1.4.3 | Apache-2.0 | https://hex.pm/packages/telemetry | lock checksum d0333fa869361e6833d6ff8e806ff4d8553fe1332fcce0af86c7381951a1dc2f | metrics hooks |

The main image additionally installs Debian bookworm packages (python3,
python3-psycopg2, postgresql-client, default-mysql-client, ca-certificates);
their licence texts are shipped under `/usr/share/doc` inside the image. The
MySQL image is GPL-2.0; it is invoked as an independent container and is not
linked with, nor redistributed as part of, the Apache-2.0 source in this
repository.

No third-party source code was copied or modified for the task logic. No
real patient data, PHI, production data, live credentials or unlicensed
content is included. The legacy seed rows (`SYN-P-*`, `L-*`, `VLA*`) and all
grading fixtures are synthetic and reproducible from the SQL files in this
repository.
