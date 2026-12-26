# Bedienung – FotoArchiv Wächter 2.1

© 2026 · Release 26.12.2026

## Benutzer und Rechte

| Funktion | Administrator | Bearbeiter | Betrachter |
|---|---|---|---|
| Ansicht, Bildvergleich, CSV | Ja | Ja | Ja |
| Scan starten/stoppen | Ja | Ja | Nein |
| Eigenes Passwort ändern | Ja | Ja | Ja |
| Benutzer anlegen, sperren, Rollen, vorläufiges Passwort | Ja | Nein | Nein |
| Scanordner, Modus, Updates, Protokoll | Ja | Nein | Nein |
| Quarantäne, Wiederherstellung, Löschen | Ja, bei aktivem Modus | Nein | Nein |

Alle Konten lesen dieselben eingestellten Archivziele; keine privaten Ordner je Anwendungskonto. Neue Konten ändern ihr vorläufiges Passwort beim ersten Login. Rollen-/Passwortänderungen und Sperren beenden alte Sitzungen. Logins sind zeitlich begrenzt und Anmeldeversuche limitiert.

## Scanordner

Einstellungen → Scanordner → Ordner öffnen → „Diesen Ordner auswählen“. Bei Auswahl eines einzelnen Unterordners wird die Standardauswahl „Gesamtes Archiv“ aufgehoben. Mehrere Teilordner lassen sich kombinieren; die Wurzelauswahl und Teilordner sind exklusiv. Unterordner werden rekursiv erfasst. Überlappungen werden automatisch vereinigt. Nur das eingebundene Photos-Verzeichnis, keine symbolischen Links oder internen NAS-Verzeichnisse. Änderung speichern und neu scannen; der Cache bleibt erhalten.

## Ergebnisse und Auswertung

- **Identisch**: exakt gleiche Bytes (SHA-256); Dateiname und Ordner können verschieden sein. Dateitypen inkl. RAW und Video werden bytegenau verglichen. Das Dropdown zeigt vorhandene Endungen der aktuellen Duplikatgruppen. Gruppe und Behalten-Vorschlag bleiben vollständig sichtbar, auch bei gemischten Endungen. Suche und Filter wirken über alle Seiten.
- **Ähnliche Fotos**: perceptual Hashes, Kandidaten müssen manuell geprüft werden. Keine automatische Löschung. Streng/ausgewogen/großzügig regelt die Hashdistanz.
- **Bildqualität**: trainiertes BRISQUE-Modell (technische Qualität, kein ästhetisches Urteil). Unschärfe-Hinweise aus Kantenschärfe, Belichtung und Textur; absichtliches Bokeh, glatte Motive oder Bewegung können zu Fehlbewertungen führen.
- **Original/WhatsApp**: Dateiname, Pfad, EXIF, Auflösung und Qualitätsmerkmale liefern Hinweise; tatsächliche Herkunft kann nicht bewiesen werden. Fehlendes EXIF bedeutet nicht automatisch Kopie.
- **Empfehlung**: kombinierte technische Qualität, Auflösung, Dateigröße, EXIF- und Herkunftshinweise. Manuell bestätigen. Die automatische Empfehlung ist nicht fehlerfrei.
- **Bildvergleich**: Kandidat und Referenz, EXIF, Auflösung, Qualität, Schärfe und Herkunft nebeneinander.
- **Speichergewinn**: bytegenaue Ersparnis getrennt von weiteren visuellen Kandidaten. Quarantäne auf demselben Volume führt nicht zu unmittelbarer Speicherfreigabe. Hardlinks werden nicht als sichere Ersparnis gezählt.
- **Große Bilder**: 108 MP sind zulässig; visuelle Analyse bis 150 MP, JPEG-Decoder reduziert die Auflösung für Merkmale/Vorschau vor dem Dekodieren wenn möglich. Größere Dateien werden separat als Hinweis protokolliert und bleiben beim bytegenauen Vergleich berücksichtigt.

## Warnung und Quarantäne

Jeder Containerstart ist im Nur-Lese-Modus. Beide Dienste laufen in einem Container; der Quarantänemodus wird direkt in den Einstellungen aktiviert oder deaktiviert. Der zusätzliche Schreibmount liegt hinter einer Gruppensperre. Siehe INSTALLATION.md zu Sicherheitsgrenzen. Der Wechsel zu beiden Modi erfordert die erneute Passworteingabe des Administrators. Quarantäne ist nur nach ausdrücklich bestätigtem Backup und Datenverlustwarnung aktiv. Dateien werden erst nach Bestätigung atomar in den separaten Quarantäneordner verschoben (nie überschrieben). Unter Quarantäne lassen sich Dateien endgültig löschen, einzeln oder über **Quarantäne leeren**. Das ist nicht umkehrbar. Für mehrere Dateien zugleich die Kästchen auf den Fotos markieren (oder „Angezeigte auswählen“ je Gruppe bzw. „Alle angezeigten auswählen“ bei identischen Dateien) und unten „In Quarantäne verschieben“ wählen. Die Auswahl bleibt beim Blättern und Suchen erhalten; vor dem Verschieben werden alle gewählten Pfade angezeigt. Die Dateien werden nacheinander einzeln geprüft; nicht verschobene werden mit Grund aufgelistet. Wiederherstellung über Quarantäne → Wiederherstellen. Der ursprüngliche Ordner muss noch existieren, eine vorhandene Datei wird nicht überschrieben; danach neu scannen. Originalpfade werden protokolliert. Im Fall eines Abbruchs das Journal prüfen. Kein Ersatz für externes Backup.

## Protokoll

Als Administrator: Einstellungen → Protokoll. Wähle den Webdienst oder den optionalen Quarantänedienst. Die letzten Meldungen lassen sich filtern, automatisch aktualisieren oder als aktuelle Datei herunterladen. Mit „Testmeldung senden“ entsteht eine Referenz für den Abgleich mit dem DSM-Protokoll. Die Zeitangaben im Protokoll sind UTC. Bei nicht vorhandenem Quarantänedienst gibt es möglicherweise keine Datei. Meldungen des Webdienstes werden auch ohne Scan regelmäßig geschrieben.

## Updates

Einstellungen → Software-Updates. Signiertes Anwendungs-ZIP wählen, bestätigen. Beim Neustart erneut anmelden. Im Fehlerfall kann die vorherige signierte Anwendungsfassung wieder aktiviert werden. Siehe UPDATES.md.

## Design und Aktualisierung

Mit „Menü“ lässt sich die Navigation ein- und ausblenden; mit „Design“ zwischen hellem und dunklem Modus wechseln (lokal im Browser gespeichert). Die Scanordner stehen direkt im Dashboard. Eine neue Scan-Generation oder Änderung am Betriebsmodus aktualisiert die Ergebnisansichten und beendet veraltete Bestätigungsdialoge. Bei einem Konflikt die aktuelle Ansicht erneut öffnen.
