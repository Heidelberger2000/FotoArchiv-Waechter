# docker-compose.yml – alle Optionen

Gilt für FotoArchiv Wächter 2.1 im Ein-Container-Betrieb. Die Angaben zu Umgebungsvariablen und festen Pfaden stammen aus dem Programmcode.

Kennzeichnung:

- **anpassen** – auf deine Umgebung einstellen
- **frei** – darf geändert oder weggelassen werden
- **fest** – nicht ändern, sonst startet die Anwendung nicht oder verliert einen Schutz

## 1. Optionen, die in der Datei stehen

| Option | Vorgabe | Status | Bedeutung und Möglichkeiten |
|---|---|---|---|
| `build` | `.` | frei | Ordner mit dem `Dockerfile`. Bei importiertem Image kann die Zeile entfallen, dann wird nie neu gebaut. |
| `image` | `fotoarchiv-waechter:2.1` | frei | Name und Tag des Images. Muss beim Import zum Namen in der `.tar` passen. |
| `container_name` | `fotoarchiv-waechter` | frei | Name im Container Manager. Muss auf der NAS eindeutig sein. |
| `restart` | `unless-stopped` | frei | `no`, `always`, `on-failure[:n]`, `unless-stopped`. Signierte Updates starten die Anwendung neu; mit `no` bleibt sie danach stehen. |
| `stop_grace_period` | `60s` | frei, nicht unter `60s` | Zeit zum sauberen Beenden. Die Anwendung wartet intern bis zu 45 s auf ihre Prozesse. |
| `tty` | `false` | frei | Terminal zuweisen. Nicht nötig. |
| `stdin_open` | `false` | frei | Eingabekanal offenhalten. Nicht nötig. |
| `ports` | `192.168.1.100:5810:8080` | anpassen | `NAS-IP:Port außen:Port innen`. IP über `FOTO_BIND_IP`, Außenport frei wählbar. **Innen bleibt 8080.** Ohne IP ist der Port auf allen Netzwerkschnittstellen offen. |
| `environment` | siehe Abschnitt 2 | | |
| `volumes` | siehe Abschnitt 3 | | |
| `read_only` | `true` | fest | Dateisystem des Containers ist schreibgeschützt. |
| `tmpfs` | `/tmp:size=256m` | frei (Größe) | Flüchtiger Arbeitsspeicher für `/tmp`. Zählt zum Speicherlimit. |
| `cap_drop` | `[ALL]` | fest | Entzieht alle Linux-Sonderrechte. |
| `cap_add` | `[CHOWN, SETUID, SETGID]` | fest | Genau diese drei braucht der Start. Keine weiteren ergänzen. |
| `security_opt` | `no-new-privileges:true` | fest | Verhindert späteren Rechtegewinn. |
| `mem_limit` | `8g` | anpassen | Obergrenze Arbeitsspeicher für beide Prozesse zusammen, z. B. `4g`. Nicht mehr, als die NAS übrig hat. Zu knapp kann große Scans abbrechen. |
| `cpu_period` | `100000` | frei | Messzeitraum in Mikrosekunden. So lassen. |
| `cpu_quota` | `250000` | anpassen | Rechenzeit je Zeitraum. `quota ÷ period` = Zahl der Kerne: `100000` = 1, `250000` = 2,5, `400000` = 4. |
| `healthcheck.test` | Abruf von `/healthz` | fest | Prüft Datenbank und Fotoordner. |
| `healthcheck.interval` | `30s` | frei | Abstand zwischen Prüfungen. |
| `healthcheck.timeout` | `8s` | frei | Höchstdauer einer Prüfung. |
| `healthcheck.retries` | `3` | frei | Fehlschläge bis „unhealthy“. |
| `healthcheck.start_period` | `90s` | frei, nicht unter `90s` | Schonzeit beim Start. |

## 2. Umgebungsvariablen

### Wirksam

| Variable | Vorgabe | Bedeutung |
|---|---|---|
| `TZ` | `Europe/Berlin` | Zeitzone des Containers. Die Anwendungsprotokolle bleiben in UTC. |
| `RUN_UID` | Besitzer des Fotoordners | Benutzer-ID, unter der die Dienste laufen. Nicht `0`. |
| `RUN_GID` | Gruppe des Fotoordners | Gruppen-ID. Nicht `0` und nicht `60000` (intern reserviert). |
| `PHOTO_COOKIE_SECURE` | `false` | `true` sendet das Anmelde-Cookie nur über HTTPS. Nur setzen, wenn du ausschließlich über einen HTTPS-Reverse-Proxy zugreifst. Sonst schlägt die Anmeldung fehl. |

`RUN_UID` und `RUN_GID` brauchst du nur, wenn der Fotoordner `root` gehört oder die automatische Erkennung nicht passt. Die IDs zeigt `id DEINBENUTZER` per SSH.

### Nur zur Ersetzung in der Datei

| Variable | Vorgabe | Bedeutung |
|---|---|---|
| `FOTO_BIND_IP` | `192.168.1.100` | IP-Adresse der NAS in `ports`. |

`FOTO_BIND_IP` kann in einer Datei `.env` neben der `docker-compose.yml` stehen (Vorlage: `.env.example`). Andere Variablen aus `.env` kommen **nicht** von selbst im Container an. Sie gehören unter `environment`.

### Ohne Wirkung in diesem Betrieb

| Variable | Grund |
|---|---|
| `PHOTO_ROOT`, `DATA_ROOT` | Stehen in der Datei, aber der Startprozess verwendet fest `/photos` und `/data`. Ein anderer Wert verlegt nichts. |
| `QUARANTINE_ROOT`, `OWNER_REFERENCE` | Stammen aus dem Betrieb mit getrennten Containern und werden hier nicht gelesen. |

### Intern, nicht setzen

`FOTO_ACTIVE_VERSION`, `FOTO_RESTART_ENABLED` und `FOTO_SINGLE_CONTAINER` setzt die Anwendung selbst. `PYTHONDONTWRITEBYTECODE`, `PYTHONUNBUFFERED`, `OPENBLAS_NUM_THREADS` und `OMP_NUM_THREADS` sind im Image vorbelegt.

## 3. Volumes

Nur den linken Teil (Pfad auf der NAS) anpassen. Der rechte Teil und `:ro`/`:rw` sind fest.

| Eintrag | Bedeutung |
|---|---|
| `/volume1/homes/DEIN_BENUTZER/Photos:/photos:ro` | Fotoarchiv, nur lesbar. |
| `/volume1/homes/DEIN_BENUTZER:/quarantine-private/homearchive:rw` | Das Home, das `Photos` enthält. Nur der Quarantänedienst kommt hier hinein. |
| `./data:/data` | Datenbank, Konten, Protokolle, Updates. Sichern und bei Migration mitnehmen. |

Bedingungen:

- Der linke Pfad des zweiten Eintrags muss der **übergeordnete Ordner** des ersten sein.
- Der Fotoordner muss darin genau `Photos` heißen.
- Die Quarantäne liegt fest unter `FotoArchiv-Quarantaene-V3` im selben Home und wird bei Bedarf angelegt. Sie muss auf demselben Dateisystem liegen wie die Fotos.
- Unterhalb des Fotoordners darf nichts beschreibbar eingehängt sein.

## 4. Zusätzlich verwendbare Optionen

Diese stehen nicht in der Datei. Sie sind übliche Compose-Optionen, die ich für diese Anwendung **nicht getestet** habe.

| Option | Beispiel | Zweck |
|---|---|---|
| `labels` | `{projekt: fotoarchiv}` | Eigene Kennzeichnungen. |
| `pids_limit` | `200` | Höchstzahl an Prozessen und Threads. |
| `networks` | eigenes Netz | Zum Beispiel für einen Reverse-Proxy in Docker. |
| `env_file` | `app.env` | Variablen aus einer Datei an den Container geben. |
| `platform` | `linux/amd64` | Architektur festlegen. Das mitgelieferte Image ist amd64. |

`logging` ist möglich, aber bewusst nicht gesetzt: Die NAS soll ihren Standard-Protokolltreiber verwenden.

## 5. Nicht verwenden

| Option | Folge |
|---|---|
| `privileged: true` | Hebt die Schutzmaßnahmen weitgehend auf. |
| `user:` | Der Start braucht seine begrenzten Root-Rechte und bricht sonst ab. Stattdessen `RUN_UID`/`RUN_GID`. |
| `network_mode: host` | `ports` entfällt, die Anwendung wäre auf allen Schnittstellen unter Port 8080 erreichbar. |
| `/var/run/docker.sock` als Volume | Gäbe dem Container Kontrolle über die NAS. |
| zusätzliche Schreib-Volumes | Vergrößern den Schaden bei einem Fehler. |
| Portweiterleitung im Router | Die Anwendung spricht nur HTTP. |

## 6. Beispiele für Änderungen

Jeweils nur die betroffenen Zeilen ändern.

Anderer Port und andere IP:

```yaml
    ports:
      - "192.168.178.20:8090:8080"
```

Feste Benutzerkennung:

```yaml
    environment:
      TZ: Europe/Berlin
      RUN_UID: "1026"
      RUN_GID: "100"
```

Schwächere Zuteilung (4 GB, 2 Kerne):

```yaml
    mem_limit: 4g
    cpu_period: 100000
    cpu_quota: 200000
```

Importiertes Image verwenden: die Zeile `build: .` löschen, `image:` stehen lassen.

```yaml
    image: fotoarchiv-waechter:2.1
```

Nach jeder Änderung das Projekt im Container Manager neu erstellen. Ein bloßer Neustart übernimmt sie nicht.

Vollständige Referenz aller Compose-Optionen: <https://docs.docker.com/reference/compose-file/services/>
