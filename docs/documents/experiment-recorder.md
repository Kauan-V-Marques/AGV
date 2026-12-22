# Operation recorder and experiment sessions

The research behind this AGV asks whether augmented-reality overlays help a remote operator drive
more safely and with less effort. Answering that needs **objective data from every run**, recorded
the same way for every participant and condition. The operation recorder (`pc_agv/registro/`) does
that on the AGV itself, with no extra hardware and no manual note-taking.

## What is recorded

A background thread (`agv-registro`) samples the shared state **5 times per second**
(`AGV_REGISTRO_HZ`) and writes the samples in batches (one SQLite transaction per second) to
`logs/registro.db`:

| Field | Source |
|---|---|
| `modo`, `velocidade`, `direcao`, `fonte` | Command actually sent to the Arduino (`active_*`) and who generated it (operator, autopilot, IA, correction, watchdog) |
| `folga_frente_m` | Kinect clearance in front of the AGV |
| `folga_lidar_m` | Smallest of the 8 RPLIDAR sector clearances (only when the laser is online) |
| `folga_min_m` | Smallest of the two: the distance to the closest obstacle |
| `fps_rgb`, `kinect_ok`, `lidar_ok`, `arduino_ok` | Health of the video and of each component |

## Events

A pure, unit-tested detector (`registro/eventos.py`) turns the samples into events:

| Event | Rule |
|---|---|
| `quase_colisao` / `quase_colisao_fim` | Clearance below the near-miss threshold (`AGV_REGISTRO_QUASE_COLISAO_M`, default 0.35 m, the dashboard's "danger" level); the episode ends only above threshold + 0.10 m (hysteresis), and its end carries the duration and the minimum clearance |
| `modo` | Driving mode changed |
| `correcao` | In IA mode the operator took over |
| `parada` | Emergency stop (reported by the route itself, so a single-tick stop is never missed) |
| `kinect_perdido` / `kinect_recuperado`, `arduino_erro` / `arduino_ok` | Technical failures, kept apart from the operator's performance as the protocol requires |
| `sessao_inicio` / `sessao_fim` | Session boundaries |

## Sessions and metrics

A session is one participant in one condition. Participants are identified **only by an anonymous
code** (`P01`, `piloto-2`...; the API rejects anything else), so no personal data enters the database.
Only one session can be open at a time (enforced by a partial unique index).

When a session is listed or closed, `registro/metricas.py` computes:

| Metric | Meaning |
|---|---|
| `duracao_s`, `tempo_por_modo_s` | Task time and time spent in manual / auto / IA |
| `quase_colisoes`, `tempo_em_quase_colisao_s`, `folga_minima_m`, `folga_media_m` | Safety: how often and how long the AGV got too close, and how close |
| `paradas_emergencia`, `correcoes_ia`, `trocas_de_modo` | Interventions |
| `reversoes_direcao_por_min` | Steering reversals per minute (sign changes of the steering command above 15%), an objective proxy of control workload used in teleoperation studies |
| `velocidade_media_pct`, `tempo_parado_pct` | Driving pace |
| `falhas_kinect`, `falhas_arduino` | Technical failures during the run |

`GET /api/registro/comparacao` groups the finished sessions by condition and returns n, mean,
standard deviation, minimum and maximum of each metric: the descriptive table of the experiment
report (e.g. `com_ra` vs `sem_ra`). Metrics that are undefined in a session (no clearance reading at
all) are left out of that metric's sample instead of counted as zero.

## API

| Method | Route | Description |
|---|---|---|
| GET | `/api/registro/status` | Recorder status: database, rate, samples/events written, open session, current clearance and near-miss state |
| GET | `/api/registro/eventos?limite=100&tipo=` | Most recent events |
| GET / POST | `/api/registro/sessoes?condicao=` | List sessions with their metrics / start one (`{"participante": "P01", "condicao": "com_ra", "observacao": ""}`, 201; 409 when one is already open) |
| GET | `/api/registro/sessoes/<id>` | Session, metrics and event timeline |
| POST | `/api/registro/sessoes/<id>/encerrar` | Close the open session and return its metrics |
| POST | `/api/registro/sessoes/<id>/apagar` | Delete a finished session with its samples and events |
| GET | `/api/registro/sessoes/<id>/amostras.csv` | Raw samples as CSV (streamed in batches), with a `t_relativo_s` column ready for plotting |
| GET | `/api/registro/comparacao` | Descriptive statistics per condition |

```bash
curl -X POST localhost:5000/api/registro/sessoes -H 'Content-Type: application/json' \
  -d '{"participante": "P01", "condicao": "com_ra", "observacao": "percurso A"}'
# ... the participant drives the course ...
curl -X POST localhost:5000/api/registro/sessoes/1/encerrar
curl -OJ localhost:5000/api/registro/sessoes/1/amostras.csv
curl localhost:5000/api/registro/comparacao
```

The dashboard has an **Experimento** page with the same flow: start/stop a session, live duration
and clearance, the sessions table with CSV downloads, and the per-condition comparison.

## Retention and robustness

- Samples and events **outside** a session older than `AGV_REGISTRO_RETENCAO_DIAS` (default 7,
  `0` keeps everything) are deleted once per hour; session data is never deleted automatically.
- A corrupted or unreadable database disables only the recorder: the file is preserved and the AGV
  keeps driving, like the learning and mapping databases. Without a database the recorder keeps at
  most one minute of backlog in memory.
- An open session survives a server restart (it is read back from the database on startup).
- `AGV_REGISTRO_ENABLED=0` turns the recorder off.
