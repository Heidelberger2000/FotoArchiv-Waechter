BRISQUE-Modell (OpenCV)

Standardmäßig lädt der Docker-Build die zwei veröffentlichten BRISQUE-YAML-Dateien
direkt aus einem offiziellen OpenCV-Contrib-Release auf GitHub. Eine Testinferenz
muss erfolgreich sein, bevor das Docker-Image fertiggestellt wird.

Falls der automatische Download im NAS-Netz nicht möglich ist, können die zwei
unveränderten Dateien aus demselben offiziellen Release manuell in diesen Ordner
gelegt werden:

  brisque_model_live.yml
  brisque_range_live.yml

Offizielle Quelle:
https://github.com/opencv/opencv_contrib/tree/4.11.0/modules/quality/samples
Alternative offizielle Version:
https://github.com/opencv/opencv_contrib/tree/4.12.0/modules/quality/samples

Nur Modell-Dateien aus vertrauenswürdiger Quelle verwenden. Keine Modelle aus
unbekannten Downloads einsetzen. Der Docker-Build prüft die Dateien mit OpenCV.
Die eigentliche Bildanalyse benötigt später keinen Internetzugriff.
