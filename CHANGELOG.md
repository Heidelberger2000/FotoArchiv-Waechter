# FotoArchiv Wächter – neue Release-Linie

## 1.0 · 21.12.2026

- Eigenständiges vollständiges Synology-Source-Release mit neuem Image-/Container-Namen und eigener ABI 100; V3.x-Updates werden nicht geladen.
- Protokoll: explizite getrennte Startmeldungen für STDOUT/STDERR, unbuffered Python und periodische Lebenszeichen.
- Private rotierende Dateiprotokolle pro Dienst, Administratoransicht mit Filter, Aktualisierung, Download und Testreferenz.
- Ganzzahlige CPU-Periode und -Quote statt dezimalem cpus-Eintrag.
- Bewahrte Funktionen: sichere Anmeldung, Rollen, Scanordner, Duplikat- und Qualitätsanalyse, Bildvergleich, Hell-/Dunkelmodus, CSV, optionale Quarantäne und signierte Updates.
- Sichere Migration über separate Datenkopie; neuer Scan erforderlich, Standardstart nur lesend.

### Öffentliche GitHub-Fassung

- Persönliche NAS-Konfiguration durch verpflichtende lokale .env-Werte ersetzt.
- GPL-3.0-only und .gitignore zum Schutz lokaler Daten und Schlüssel ergänzt.

### 1.0 – Synology-Protokollkonfiguration korrigiert

- Entfernt den expliziten logging-Block aus beiden Compose-Dateien, damit der Standardtreiber des Synology Container Managers übernommen wird (häufig `db`).
- Bestehende Container müssen neu erstellt werden. Keine Änderung an der Anwendungsversion, den Daten oder der Fotoanalyse.
- Docker-Aufbewahrung folgt nun dem NAS-Standard; die unabhängige Anwendungsprotokollrotation bleibt unverändert.
